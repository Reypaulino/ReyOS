use crate::invalid;
use std::env;
use std::fs;
use std::io;
use std::path::Path;
use std::process::Command;
use std::time::SystemTime;

const INTERVAL_DAYS: u64 = 3;

fn age_days(path: &Path, now: SystemTime) -> Option<u64> {
    let modified = fs::metadata(path).ok()?.modified().ok()?;
    Some(now.duration_since(modified).unwrap_or_default().as_secs() / 86_400)
}

/// Whether a stamp this old (whole days; None = no stamp) needs a check.
fn due(days: Option<u64>) -> bool {
    !matches!(days, Some(n) if n < INTERVAL_DAYS)
}

fn count_packages(program: &str, args: &[&str], pacman: bool) -> Option<usize> {
    count_packages_within(program, args, pacman, "10s")
}

fn count_packages_within(program: &str, args: &[&str], pacman: bool, limit: &str) -> Option<usize> {
    // coreutils timeout bounds the login check, including network stalls.
    // Neither invocation installs, upgrades or syncs the pacman database.
    let result = Command::new("/usr/bin/timeout")
        .args(["--kill-after=2s", limit, program])
        .args(args)
        .env("LC_ALL", "C")
        .output()
        .ok()?;
    // pacman -Qu can return 1 for an empty result; errors with stderr are
    // treated as unknown. Never convert a timeout to "nothing pending".
    if !(result.status.success()
        || (pacman
            && result.status.code() == Some(1)
            && result.stdout.is_empty()
            && result.stderr.is_empty()))
    {
        return None;
    }
    let text = std::str::from_utf8(&result.stdout).ok()?;
    Some(text.lines().filter(|line| !line.trim().is_empty()).count())
}

fn describe(days: Option<u64>, system: Option<usize>, flatpak: Option<usize>) -> String {
    let mut parts = Vec::new();
    if let Some(n) = system.filter(|n| *n > 0) {
        parts.push(format!("{n} system package(s)"));
    }
    if let Some(n) = flatpak.filter(|n| *n > 0) {
        parts.push(format!("{n} Flatpak app/runtime ref(s)"));
    }
    if !parts.is_empty() {
        let suffix = if system.is_none() || flatpak.is_none() {
            " Some update checks were unavailable."
        } else {
            ""
        };
        return format!("Updates available: {}.{suffix}", parts.join(", "));
    }
    if system.is_none() || flatpak.is_none() {
        return "Could not complete all update checks. Open Control Center to check manually."
            .into();
    }
    match days {
        None => "No record of a recent update — check for new ones?".into(),
        Some(n) => format!(
            "No updates found in the available metadata. Last recorded update: {n} day(s) ago."
        ),
    }
}

pub fn message() -> io::Result<Option<String>> {
    let home = env::var_os("HOME").ok_or_else(|| invalid("HOME not set"))?;
    let days = age_days(
        &Path::new(&home).join(".last_pkg_update"),
        SystemTime::now(),
    );
    if !due(days) {
        return Ok(None);
    }
    let system = count_packages("/usr/bin/pacman", &["-Qu"], true);
    let flatpak = count_packages(
        "/usr/bin/flatpak",
        &["remote-ls", "--cached", "--updates", "--columns=ref"],
        false,
    );
    Ok(Some(describe(days, system, flatpak)))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn message_distinguishes_unknown_from_empty() {
        assert!(describe(Some(5), Some(2), Some(1)).contains("2 system package(s), 1 Flatpak"));
        assert!(describe(Some(3), None, Some(0)).contains("Could not complete"));
        assert!(describe(None, Some(4), None).contains("Some update checks were unavailable"));
        assert!(describe(None, Some(0), Some(0)).contains("No record"));
        assert!(describe(Some(7), Some(0), Some(0)).contains("available metadata"));
    }

    #[test]
    fn three_day_boundary_and_stale_stamps() {
        let dir = private_dir("stamp");
        let stamp = dir.join("stamp");
        fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&stamp)
            .unwrap();
        let modified = fs::metadata(&stamp).unwrap().modified().unwrap();
        let day = std::time::Duration::from_secs(86_400);
        let at = |d: std::time::Duration| age_days(&stamp, modified + d);
        assert!(!due(at(day * 3 - std::time::Duration::from_secs(1))));
        assert!(due(at(day * 3)));
        assert!(due(at(day * 400)));
        assert!(due(None));
        fs::remove_dir_all(&dir).unwrap();
    }

    /// A fresh 0700 directory; creation fails rather than reuse an existing
    /// (possibly someone else's) path.
    fn private_dir(tag: &str) -> std::path::PathBuf {
        use std::os::unix::fs::DirBuilderExt;
        let nanos = SystemTime::now()
            .duration_since(SystemTime::UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let dir = std::env::temp_dir().join(format!("reyos-{tag}-{}-{nanos}", std::process::id()));
        fs::DirBuilder::new().mode(0o700).create(&dir).unwrap();
        dir
    }

    fn script(dir: &Path, name: &str, body: &str) -> String {
        use std::io::Write;
        use std::os::unix::fs::OpenOptionsExt;
        let path = dir.join(name);
        let mut file = fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o700)
            .open(&path)
            .unwrap();
        file.write_all(format!("#!/bin/sh\n{body}\n").as_bytes())
            .unwrap();
        drop(file);
        path.to_string_lossy().into_owned()
    }

    #[test]
    fn command_results_map_to_counts_or_unknown() {
        let dir = private_dir("upd");
        let script = |name: &str, body: &str| script(&dir, name, body);
        let lines = script("lines", "printf 'a 1 -> 2\\n\\nb 1 -> 2\\n'");
        assert_eq!(count_packages(&lines, &[], true), Some(2));
        let empty_one = script("empty1", "exit 1");
        assert_eq!(count_packages(&empty_one, &[], true), Some(0));
        assert_eq!(count_packages(&empty_one, &[], false), None);
        let failed = script("failed", "echo 'error: db locked' >&2; exit 1");
        assert_eq!(count_packages(&failed, &[], true), None);
        assert_eq!(count_packages("/not-a-real-program", &[], true), None);
        let slow = script("slow", "exec sleep 30");
        let started = std::time::Instant::now();
        assert_eq!(count_packages_within(&slow, &[], true, "1s"), None);
        assert!(started.elapsed() < std::time::Duration::from_secs(10));
        let binary = script("binary", "printf '\\377\\n'");
        assert_eq!(count_packages(&binary, &[], false), None);
        fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn missing_and_future_stamp() {
        assert_eq!(
            age_days(Path::new("/not-a-real-stamp"), SystemTime::now()),
            None
        );
        assert_eq!(
            age_days(Path::new("/proc/self"), SystemTime::UNIX_EPOCH),
            Some(0)
        );
    }
}
