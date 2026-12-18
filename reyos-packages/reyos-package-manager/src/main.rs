#![forbid(unsafe_code)]

use std::collections::BTreeMap;
use std::env;
use std::fs;
use std::io::{self, Read};
use std::path::Path;
use std::process::{Command, Stdio};

const PACMAN: &str = "/usr/bin/pacman";
const FLATPAK: &str = "/usr/bin/flatpak";
const VERCMP: &str = "/usr/bin/vercmp";
const MAX_INPUT: u64 = 2 * 1024 * 1024;

fn invalid(message: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, message)
}

fn quote(value: &str) -> String {
    let mut result = String::from("\"");
    for c in value.chars() {
        match c {
            '"' => result.push_str("\\\""),
            '\\' => result.push_str("\\\\"),
            c if c <= '\u{001f}' => result.push_str(&format!("\\u{:04x}", c as u32)),
            c => result.push(c),
        }
    }
    result.push('"');
    result
}

fn valid_name(name: &str) -> bool {
    !name.is_empty()
        && name.len() <= 255
        && matches!(name.as_bytes()[0], b'a'..=b'z' | b'0'..=b'9' | b'@' | b'_' | b'+')
        && name
            .bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b"@._+-".contains(&b))
}

fn valid_version(version: &str) -> bool {
    !version.is_empty()
        && version.len() <= 255
        && !version.starts_with('-')
        && version.bytes().all(|b| (33..=126).contains(&b))
}

type Inventory = BTreeMap<String, String>;

fn inventory(text: &str) -> io::Result<Inventory> {
    let mut packages = BTreeMap::new();
    for line in text.lines().filter(|line| !line.trim().is_empty()) {
        let mut parts = line.split_whitespace();
        let name = parts.next().ok_or_else(|| invalid("missing package"))?;
        let version = parts.next().ok_or_else(|| invalid("missing version"))?;
        if parts.next().is_some()
            || !valid_name(name)
            || !valid_version(version)
            || packages
                .insert(name.to_owned(), version.to_owned())
                .is_some()
        {
            return Err(invalid("invalid or duplicate package row"));
        }
    }
    Ok(packages)
}

fn output(
    program: &str,
    args: &[&str],
    seconds: &str,
    allow_empty_one: bool,
) -> io::Result<String> {
    let mut child = Command::new("/usr/bin/timeout")
        .args(["--kill-after=1s", seconds, program])
        .args(args)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()?;
    // Read both pipes with a cap while the command runs (never buffer more
    // than MAX_INPUT + 1 bytes); stderr on its own thread so neither pipe
    // can fill up and stall the other. Anything past the cap is discarded.
    let mut stderr = child.stderr.take().ok_or_else(|| invalid("no stderr"))?;
    let errors = std::thread::spawn(move || {
        let mut head = Vec::new();
        let _ = (&mut stderr).take(4096).read_to_end(&mut head);
        let _ = io::copy(&mut stderr, &mut io::sink());
        head
    });
    let mut stdout = child.stdout.take().ok_or_else(|| invalid("no stdout"))?;
    let mut out = Vec::new();
    (&mut stdout).take(MAX_INPUT + 1).read_to_end(&mut out)?;
    let oversized = out.len() as u64 > MAX_INPUT;
    // Discard the rest. Never kill `timeout` itself: it is what enforces the
    // deadline on the real command (and its children).
    let _ = io::copy(&mut stdout, &mut io::sink());
    let status = child.wait()?;
    let err = errors.join().unwrap_or_default();
    if oversized {
        return Err(invalid("oversized package query"));
    }
    // Pacman's orphan query can exit 1 if no packages match.
    if !(status.success()
        || (allow_empty_one && status.code() == Some(1) && out.is_empty() && err.is_empty()))
    {
        return Err(invalid("package query failed"));
    }
    String::from_utf8(out).map_err(|_| invalid("invalid package query encoding"))
}

fn installed() -> io::Result<Inventory> {
    inventory(&output(PACMAN, &["-Q"], "5s", false)?)
}

fn search(packages: &Inventory, query: &str) -> String {
    let query = query.trim().to_lowercase();
    let rows = packages
        .iter()
        .filter(|(name, _)| !query.is_empty() && name.contains(query.as_str()))
        .take(60)
        .map(|(name, version)| {
            format!(
                "{{\"name\":{},\"version\":{}}}",
                quote(name),
                quote(version)
            )
        })
        .collect::<Vec<_>>();
    format!("{{\"schema\":1,\"packages\":[{}]}}", rows.join(","))
}

fn names_json(names: impl Iterator<Item = String>) -> String {
    let values = names.map(|name| quote(&name)).collect::<Vec<_>>();
    format!("{{\"schema\":1,\"names\":[{}]}}", values.join(","))
}

fn orphans(text: &str) -> io::Result<String> {
    let names: Vec<_> = text.split_whitespace().collect();
    if names.iter().any(|name| !valid_name(name)) {
        return Err(invalid("invalid orphan row"));
    }
    Ok(names_json(names.into_iter().map(str::to_owned)))
}

// Preserve Pacman's exact epoch/pkgver/pkgrel semantics through vercmp. Rust
// decides which remote/installed rows must be compared; no transaction occurs.
fn update_plan<F>(local: &Inventory, remote: &Inventory, mut newer: F) -> io::Result<String>
where
    F: FnMut(&str, &str) -> io::Result<bool>,
{
    let mut rows = Vec::new();
    for (name, version) in remote {
        if let Some(current) = local.get(name) {
            if current != version && newer(version, current)? {
                rows.push(format!(
                    "{{\"package\":{},\"installed\":{},\"version\":{}}}",
                    quote(name),
                    quote(current),
                    quote(version)
                ));
            }
        }
    }
    Ok(format!("{{\"schema\":1,\"updates\":[{}]}}", rows.join(",")))
}

fn vercmp(remote: &str, local: &str) -> io::Result<bool> {
    let comparison = output(VERCMP, &[remote, local], "2s", false)?;
    let value: i32 = comparison
        .trim()
        .parse()
        .map_err(|_| invalid("invalid vercmp result"))?;
    Ok(value > 0)
}

fn read_remote() -> io::Result<Inventory> {
    let mut raw = String::new();
    io::stdin().take(MAX_INPUT + 1).read_to_string(&mut raw)?;
    if raw.len() as u64 > MAX_INPUT {
        return Err(invalid("remote inventory too large"));
    }
    let parsed = inventory(&raw)?;
    if parsed.len() > 4096 {
        return Err(invalid("too many remote packages"));
    }
    Ok(parsed)
}

fn cache_bytes(root: &Path) -> io::Result<u64> {
    let mut sum = 0_u64;
    for entry in fs::read_dir(root)? {
        let Ok(entry) = entry else { continue };
        if entry.file_name().to_string_lossy().contains(".pkg.tar") {
            if let Ok(meta) = entry.path().metadata() {
                sum = sum
                    .checked_add(meta.len())
                    .ok_or_else(|| invalid("cache size overflow"))?;
            }
        }
    }
    Ok(sum)
}

#[derive(Debug, PartialEq, Eq)]
struct Flatpak {
    name: String,
    version: String,
    scope: &'static str,
}

fn flatpak_rows(
    apps: &mut BTreeMap<String, Flatpak>,
    text: &str,
    scope: &'static str,
) -> io::Result<()> {
    for line in text.lines().filter(|row| !row.trim().is_empty()) {
        let mut cols = line.split('\t');
        let id = cols.next().unwrap_or("");
        if id.is_empty()
            || id.len() > 255
            || !id
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
        {
            return Err(invalid("invalid Flatpak id"));
        }
        let name = cols.next().unwrap_or(id);
        let version = cols.next().unwrap_or("");
        if cols.next().is_some() || name.len() > 1024 || version.len() > 255 {
            return Err(invalid("invalid Flatpak row"));
        }
        apps.entry(id.to_owned()).or_insert_with(|| Flatpak {
            name: name.to_owned(),
            version: version.to_owned(),
            scope,
        });
    }
    Ok(())
}

fn flatpaks_json(apps: &BTreeMap<String, Flatpak>) -> String {
    let rows = apps
        .iter()
        .map(|(id, info)| {
            format!(
                "{{\"appId\":{},\"name\":{},\"version\":{},\"scope\":{}}}",
                quote(id),
                quote(&info.name),
                quote(&info.version),
                quote(info.scope)
            )
        })
        .collect::<Vec<_>>();
    format!("{{\"schema\":1,\"apps\":[{}]}}", rows.join(","))
}

fn flatpaks() -> io::Result<String> {
    let mut apps = BTreeMap::new();
    for (flag, scope) in [("--user", "user"), ("--system", "system")] {
        let text = output(
            FLATPAK,
            &["list", flag, "--app", "--columns=application,name,version"],
            "8s",
            false,
        )?;
        flatpak_rows(&mut apps, &text, scope)?;
    }
    Ok(flatpaks_json(&apps))
}

fn run() -> io::Result<String> {
    // args_os: a non-UTF-8 argument is an error, not a panic.
    let args: Vec<String> = env::args_os()
        .skip(1)
        .map(|a| {
            a.into_string()
                .map_err(|_| invalid("arguments must be valid UTF-8"))
        })
        .collect::<io::Result<_>>()?;
    let args: Vec<&str> = args.iter().map(String::as_str).collect();
    match args.as_slice() {
        ["search", query] if query.len() <= 1024 => Ok(search(&installed()?, query)),
        ["installed-names"] => Ok(names_json(installed()?.into_keys())),
        ["orphans"] => orphans(&output(PACMAN, &["-Qtdq"], "5s", true)?),
        ["plan-updates"] => update_plan(&installed()?, &read_remote()?, vercmp),
        ["cache"] => Ok(format!("{{\"schema\":1,\"bytes\":{}}}", cache_bytes(Path::new("/var/cache/pacman/pkg"))?)),
        ["flatpaks"] => flatpaks(),
        ["--version"] => Ok(format!("reyos-package-manager {}", env!("CARGO_PKG_VERSION"))),
        _ => Err(invalid("usage: reyos-package-manager search QUERY | installed-names | orphans | plan-updates | cache | flatpaks | --version")),
    }
}

fn main() -> std::process::ExitCode {
    match run() {
        Ok(result) => {
            println!("{result}");
            std::process::ExitCode::SUCCESS
        }
        Err(error) => {
            eprintln!("reyos-package-manager: {error}");
            std::process::ExitCode::FAILURE
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn search_is_sorted_and_limited() {
        let data = (0..80)
            .rev()
            .map(|n| format!("app{n:02} 1.0-1\n"))
            .collect::<String>();
        let packages = inventory(&data).unwrap();
        let found = search(&packages, " APP");
        assert_eq!(found.matches("\"name\":").count(), 60);
        assert!(found.contains("app00"));
        assert!(found.contains("app59"));
        assert!(!found.contains("app60"));
        assert!(inventory("bad --option").is_err());
        assert!(inventory("a 1\na 2").is_err());
    }

    #[test]
    fn planning_only_compares_installed_changed_packages() {
        let local = inventory("reyos-a 1:1.0-1\nreyos-b 2\nreyos-c 3\n").unwrap();
        let remote = inventory("reyos-a 1:1.1-1\nreyos-b 2\nreyos-d 4\nreyos-c 2\n").unwrap();
        let mut comparisons = Vec::new();
        let plan = update_plan(&local, &remote, |new, old| {
            comparisons.push((new.to_owned(), old.to_owned()));
            Ok(new == "1:1.1-1")
        })
        .unwrap();
        assert_eq!(comparisons.len(), 2);
        assert_eq!(
            plan,
            r#"{"schema":1,"updates":[{"package":"reyos-a","installed":"1:1.0-1","version":"1:1.1-1"}]}"#
        );
        assert!(update_plan(&local, &remote, |_, _| Err(invalid("vercmp failed"))).is_err());
    }

    #[test]
    fn flatpak_user_precedence_and_unicode() {
        let mut apps = BTreeMap::new();
        flatpak_rows(&mut apps, "com.test.App\tCafé\t1.0\n", "user").unwrap();
        flatpak_rows(
            &mut apps,
            "com.test.App\tSystem\t2.0\ncom.test.Other\tOther\t\n",
            "system",
        )
        .unwrap();
        assert_eq!(apps["com.test.App"].scope, "user");
        assert!(flatpaks_json(&apps).contains("Café"));
        assert_eq!(apps["com.test.Other"].version, "");
        assert!(flatpak_rows(&mut apps, "\tBad", "user").is_err());
    }

    #[test]
    fn orphan_query_and_cache_count() {
        assert_eq!(
            orphans("one\ntwo\n").unwrap(),
            r#"{"schema":1,"names":["one","two"]}"#
        );
        assert!(orphans("--ignore").is_err());
        let id = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let temp = env::temp_dir().join(format!("reyos-pkg-{}-{id}", std::process::id()));
        fs::create_dir(&temp).unwrap();
        struct Cleanup(std::path::PathBuf);
        impl Drop for Cleanup {
            fn drop(&mut self) {
                let _ = fs::remove_dir_all(&self.0);
            }
        }
        let _cleanup = Cleanup(temp.clone());
        fs::write(temp.join("a.pkg.tar.zst"), [0; 123]).unwrap();
        fs::write(temp.join("b.pkg.tar.zst.sig"), [0; 50]).unwrap();
        fs::write(temp.join("ignored"), [0; 900]).unwrap();
        // pathlib.Path.glob includes dotfiles; native cache should too.
        fs::write(temp.join(".partial.pkg.tar.zst"), [0; 2]).unwrap();
        assert_eq!(cache_bytes(&temp).unwrap(), 175);
    }

    #[test]
    fn cache_does_not_write() {
        assert!(cache_bytes(Path::new("/not-a-real-package-cache")).is_err());
    }
}
