// Read-only, on-demand diagnostics. Never opens a block device, repairs a
// filesystem, changes a package database, or invokes an elevated command.
use crate::quoted;
use std::fs;
use std::io;
use std::path::Path;
use std::process::{Command, Stdio};

fn check(id: &str, state: &str, detail: &str) -> String {
    format!(
        "{{\"id\":{},\"state\":{},\"detail\":{}}}",
        quoted(id),
        quoted(state),
        quoted(detail)
    )
}

#[derive(Debug, PartialEq, Eq)]
struct Mount<'a> {
    point: &'a str,
    kind: &'a str,
    readonly: bool,
}

fn mounts(text: &str) -> Vec<Mount<'_>> {
    text.lines()
        .filter_map(|line| {
            let (left, right) = line.split_once(" - ")?;
            let fields: Vec<_> = left.split_whitespace().collect();
            let point = *fields.get(4)?;
            if !matches!(point, "/" | "/boot" | "/boot/efi" | "/efi") {
                return None;
            }
            let kind = right.split_whitespace().next()?;
            let readonly = fields.get(5)?.split(',').any(|x| x == "ro")
                || right
                    .split_whitespace()
                    .nth(2)?
                    .split(',')
                    .any(|x| x == "ro");
            Some(Mount {
                point,
                kind,
                readonly,
            })
        })
        .collect()
}

fn parse_df(output: &str) -> Option<(u64, u64)> {
    let mut lines = output.lines();
    lines.next()?;
    let mut values = lines.next()?.split_whitespace();
    let total: u64 = values.next()?.parse().ok()?;
    let available: u64 = values.next()?.parse().ok()?;
    (total > 0 && available <= total && values.next().is_none() && lines.next().is_none())
        .then_some((total, available))
}

fn root_space() -> Option<(u64, u64)> {
    let result = Command::new("/usr/bin/timeout")
        .args([
            "--kill-after=1s",
            "3s",
            "/usr/bin/df",
            "-k",
            "--output=size,avail",
            "--",
            "/",
        ])
        .env("LC_ALL", "C")
        .output()
        .ok()?;
    if !result.status.success() {
        return None;
    }
    parse_df(std::str::from_utf8(&result.stdout).ok()?)
}

fn present(path: &Path) -> Option<bool> {
    match fs::symlink_metadata(path) {
        Ok(_) => Some(true),
        Err(e) if e.kind() == io::ErrorKind::NotFound => Some(false),
        Err(_) => None,
    }
}

fn package_check() -> String {
    // Use the configured DBPath, not an assumed default, and never remove a lock.
    let config = Command::new("/usr/bin/timeout")
        .args(["--kill-after=1s", "2s", "/usr/bin/pacman-conf", "DBPath"])
        .env("LC_ALL", "C")
        .output();
    let path = config.ok().filter(|x| x.status.success()).and_then(|x| {
        let value = String::from_utf8(x.stdout).ok()?;
        let value = value.trim();
        (value.starts_with('/') && !value.contains('\n')).then(|| Path::new(value).join("db.lck"))
    });
    let Some(lock) = path else {
        return check("packages", "unknown", "Package database path unavailable.");
    };
    if present(&lock) != Some(false) {
        return check(
            "packages",
            "review",
            "Package database may be busy. Wait for any update; no lock was removed.",
        );
    }
    // -Dk checks local database consistency/dependencies; no sync or installs.
    // Discard raw output so paths and arbitrary package metadata never enter the report.
    let result = Command::new("/usr/bin/timeout")
        .args(["--kill-after=1s", "8s", "/usr/bin/pacman", "-Dkq"])
        .env("LC_ALL", "C")
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status();
    if present(&lock) != Some(false) {
        return check(
            "packages",
            "unknown",
            "Package database changed or became busy during the scan; retry later.",
        );
    }
    match result.ok().and_then(|status| status.code()) {
        Some(0) => check("packages", "ok", "Local package database consistency check passed (not a file hash audit)."),
        Some(1) => check("packages", "review", "Package database check returned an error. Review package dependencies and permissions."),
        _ => check("packages", "unknown", "Package database check unavailable or timed out."),
    }
}

fn mount_checks(info: Option<&str>, uefi: Option<bool>) -> Vec<String> {
    let Some(info) = info else {
        return vec![
            check("root", "unknown", "Root mount information unavailable."),
            check("boot", "unknown", "Boot mount information unavailable."),
        ];
    };
    let entries = mounts(info);
    let roots: Vec<_> = entries.iter().filter(|m| m.point == "/").collect();
    let root = match roots.as_slice() {
        [m] if m.readonly => check(
            "root",
            "review",
            "Root filesystem is mounted read-only. Review Boot & Recovery; no repair attempted.",
        ),
        [m] => check(
            "root",
            "ok",
            &format!(
                "Root filesystem: {} (read-write). This is not a filesystem integrity check.",
                m.kind
            ),
        ),
        _ => check("root", "unknown", "Could not identify a single root mount."),
    };
    let boot = match uefi {
        Some(true) if entries.iter().any(|m| m.point != "/" && matches!(m.kind, "vfat" | "msdos")) =>
            check("boot", "ok", "UEFI detected with a FAT mount at a common boot path. Bootloader integrity was not verified."),
        Some(true) => check("boot", "review", "UEFI detected, but no FAT mount at /boot, /boot/efi or /efi. Review Boot & Recovery; custom layouts may be valid."),
        Some(false) => check("boot", "unknown", "UEFI not exposed; legacy boot or a restricted environment is possible."),
        None => check("boot", "unknown", "Firmware mode unavailable."),
    };
    vec![root, boot]
}

fn kernel_check() -> String {
    let release = fs::read_to_string("/proc/sys/kernel/osrelease").ok();
    let Some(release) = release
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty() && *s != "." && *s != ".." && !s.contains('/'))
    else {
        return check("kernel", "unknown", "Running kernel version unavailable.");
    };
    let modules = Path::new("/usr/lib/modules");
    if !modules.is_dir() {
        return check(
            "kernel",
            "unknown",
            "Installed kernel module directory unavailable.",
        );
    }
    match present(&modules.join(release).join("modules.dep")) {
        Some(true) => check("kernel", "ok", &format!("Running kernel {release}: module dependency index present.")),
        Some(false) => check("kernel", "review", &format!("Running kernel {release}: module dependency index missing. A kernel update may need a restart; review Drivers.")),
        None => check("kernel", "unknown", "Could not inspect the running kernel's module index."),
    }
}

pub fn snapshot() -> String {
    let memory = crate::memory::snapshot(true).unwrap_or_else(|_| "null".to_owned());
    let mountinfo = fs::read_to_string("/proc/self/mountinfo").ok();
    let mut checks = mount_checks(
        mountinfo.as_deref(),
        present(Path::new("/sys/firmware/efi")),
    );
    checks.push(match root_space() {
        Some((total, available)) => check(
            "space",
            if available < 5 * 1024 * 1024 {
                "review"
            } else {
                "ok"
            },
            &format!(
                "{:.1} GiB available of {:.1} GiB on /. Updates may need additional space.",
                available as f64 / 1048576.0,
                total as f64 / 1048576.0
            ),
        ),
        None => check(
            "space",
            "unknown",
            "Root filesystem free space unavailable.",
        ),
    });
    checks.push(kernel_check());
    checks.push(package_check());
    format!(
        "{{\"schema\":1,\"memory\":{memory},\"checks\":[{}]}}",
        checks.join(",")
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn mount_flags_and_uefi_evidence() {
        let text = "35 1 8:2 /@ / ro,relatime - btrfs /dev/sda2 rw\n36 35 8:1 / /boot/efi rw - vfat /dev/sda1 rw\n";
        let m = mounts(text);
        assert!(m[0].readonly);
        assert_eq!(m[1].point, "/boot/efi");
        let checks = mount_checks(Some(text), Some(true));
        assert!(checks[0].contains("\"review\""));
        assert!(checks[1].contains("\"ok\""));
        assert!(mount_checks(Some(""), Some(true))[1].contains("\"review\""));
        assert!(mount_checks(None, None)[0].contains("\"unknown\""));
        assert!(
            mount_checks(Some("35 1 8:2 / / rw - ext4 /dev/sda2 ro"), Some(false))[0]
                .contains("\"review\"")
        );
    }

    #[test]
    fn df_output_is_validated() {
        assert_eq!(
            parse_df("1K-blocks Avail\n 2000 1000\n"),
            Some((2000, 1000))
        );
        assert_eq!(parse_df("1K-blocks Avail\n 100 -5\n"), None);
        assert_eq!(parse_df("1K-blocks Avail\n 100 101\n"), None);
        assert_eq!(parse_df("1K-blocks Avail\n 0 0\n"), None);
        assert_eq!(parse_df("error"), None);
    }
}
