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

fn count_packages(program: &str, args: &[&str], pacman: bool) -> Option<usize> {
    // coreutils timeout bounds the login check, including network stalls.
    // Neither invocation installs, upgrades or syncs the pacman database.
    let result = Command::new("/usr/bin/timeout")
        .args(["--kill-after=2s", "10s", program])
        .args(args)
        .env("LC_ALL", "C")
        .output()
        .ok()?;
    // pacman -Qu can return 1 for an empty result; errors with stderr are
    // treated as unknown. Never convert a timeout to "nothing pending".
    if !(result.status.success()
        || (pacman && result.status.code() == Some(1)
            && result.stdout.is_empty() && result.stderr.is_empty()))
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
        return "Could not complete all update checks. Open Control Center to check manually.".into();
    }
    match days {
        None => "No record of a recent update — check for new ones?".into(),
        Some(n) => format!("No updates found in the available metadata. Last recorded update: {n} day(s) ago."),
    }
}

pub fn message() -> io::Result<Option<String>> {
    let home = env::var_os("HOME").ok_or_else(|| invalid("HOME not set"))?;
    let days = age_days(&Path::new(&home).join(".last_pkg_update"), SystemTime::now());
    if matches!(days, Some(n) if n < INTERVAL_DAYS) {
        return Ok(None);
    }
    let system = count_packages("/usr/bin/pacman", &["-Qu"], true);
    let flatpak = count_packages("/usr/bin/flatpak", &["remote-ls", "--cached", "--updates", "--columns=ref"], false);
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
    fn missing_and_future_stamp() {
        assert_eq!(age_days(Path::new("/not-a-real-stamp"), SystemTime::now()), None);
        assert_eq!(age_days(Path::new("/proc/self"), SystemTime::UNIX_EPOCH), Some(0));
    }
}
