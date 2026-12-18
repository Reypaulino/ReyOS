#![forbid(unsafe_code)]

use std::collections::{HashMap, HashSet};
use std::env;
use std::fs;
use std::io;
use std::os::unix::fs::MetadataExt;
use std::path::PathBuf;
use std::thread;
use std::time::Duration;

fn invalid(message: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, message)
}

// Match the existing Control Center: user through softirq, idle alone.
fn cpu_times(text: &str) -> io::Result<[u64; 7]> {
    let mut parts = text.lines().next().unwrap_or("").split_whitespace();
    if parts.next() != Some("cpu") {
        return Err(invalid("missing aggregate CPU counters"));
    }
    let mut out = [0; 7];
    for v in &mut out {
        *v = parts
            .next()
            .and_then(|s| s.parse().ok())
            .ok_or_else(|| invalid("invalid CPU counter"))?;
    }
    Ok(out)
}

fn cpu_percent(before: [u64; 7], after: [u64; 7]) -> io::Result<f64> {
    let mut delta = [0; 7];
    for i in 0..7 {
        delta[i] = after[i]
            .checked_sub(before[i])
            .ok_or_else(|| invalid("CPU counters went backwards"))?;
    }
    let total: u128 = delta.iter().map(|v| u128::from(*v)).sum();
    if total == 0 {
        return Ok(0.0);
    }
    Ok(((1.0 - delta[3] as f64 / total as f64) * 1000.0).round() / 10.0)
}

#[derive(Debug, PartialEq, Eq)]
struct Memory {
    total: u64,
    used: u64,
    percent: u64,
    swap_total: u64,
    swap_used: u64,
}

// Round percentages to nearest integer, ties to even (Python round).
fn ratio_percent(used: u64, total: u64) -> u64 {
    if total == 0 {
        return 0;
    }
    let n = u128::from(used) * 100;
    let d = u128::from(total);
    let q = n / d;
    let r = n % d;
    (q + if r * 2 > d || (r * 2 == d && q % 2 == 1) { 1 } else { 0 }) as u64
}

fn memory(text: &str) -> io::Result<Memory> {
    let fields: HashMap<_, _> = text
        .lines()
        .filter_map(|line| {
            let (key, rest) = line.split_once(':')?;
            let value = rest.split_whitespace().next()?.parse::<u64>().ok()?;
            Some((key, value))
        })
        .collect();
    let required = |name| {
        fields
            .get(name)
            .copied()
            .ok_or_else(|| invalid("missing memory field"))
    };
    let total = required("MemTotal")?;
    let available = match fields.get("MemAvailable") {
        Some(value) => *value,
        None => required("MemFree")?,
    };
    let swap = fields.get("SwapTotal").copied().unwrap_or(0);
    let swap_free = fields.get("SwapFree").copied().unwrap_or(0);
    let used = total.saturating_sub(available) / 1024;
    let total = total / 1024;
    Ok(Memory {
        total,
        used,
        percent: ratio_percent(used, total),
        swap_total: swap / 1024,
        swap_used: swap.saturating_sub(swap_free) / 1024,
    })
}

fn pretty_uptime(text: &str) -> io::Result<String> {
    let seconds: f64 = text
        .split_whitespace()
        .next()
        .and_then(|s| s.parse().ok())
        .filter(|s: &f64| (0.0..u64::MAX as f64).contains(s))
        .ok_or_else(|| invalid("invalid uptime"))?;
    let mut minutes = seconds as u64 / 60;
    let mut parts = Vec::new();
    for (name, size) in [("week", 10080), ("day", 1440), ("hour", 60), ("minute", 1)] {
        let count = minutes / size;
        minutes %= size;
        if count > 0 || (name == "minute" && parts.is_empty()) {
            let suffix = if count == 1 { "" } else { "s" };
            parts.push(format!("{count} {name}{suffix}"));
        }
    }
    Ok(parts.join(", "))
}

fn json_string(s: &str) -> String {
    let mut out = String::from("\"");
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            c if c.is_control() => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

fn stats() -> io::Result<String> {
    let before = cpu_times(&fs::read_to_string("/proc/stat")?)?;
    thread::sleep(Duration::from_millis(200));
    let after = cpu_times(&fs::read_to_string("/proc/stat")?)?;
    let cpu = cpu_percent(before, after)?;
    let mem = memory(&fs::read_to_string("/proc/meminfo")?)?;
    let governor = fs::read_to_string("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor")
        .map(|s| s.trim().to_owned())
        .unwrap_or_else(|_| "N/A".into());
    let swappiness = fs::read_to_string("/proc/sys/vm/swappiness")
        .ok()
        .and_then(|s| s.trim().parse::<u64>().ok())
        .unwrap_or(0);
    let swap_status = if fs::read_to_string("/proc/swaps")
        .map(|s| s.lines().count() > 1)
        .unwrap_or(false)
    {
        "ON"
    } else {
        "OFF"
    };
    let uptime = fs::read_to_string("/proc/uptime")
        .and_then(|s| pretty_uptime(&s))
        .unwrap_or_else(|_| "N/A".into());
    Ok(format!(
        concat!(
            "{{\"schema\":1,\"cpu\":{:.1},\"memUsed\":{},\"memTotal\":{},\"memPct\":{},",
            "\"swapUsed\":{},\"swapTotal\":{},\"swapStatus\":{},",
            "\"governor\":{},\"swappiness\":{},\"uptime\":{}}}"
        ),
        cpu,
        mem.used,
        mem.total,
        mem.percent,
        mem.swap_used,
        mem.swap_total,
        json_string(swap_status),
        json_string(&governor),
        swappiness,
        json_string(&uptime)
    ))
}

// Match os.walk/lstat: allocated blocks, not apparent size; count every
// inode once across both installations, including symlinks, never recurse
// into a symlink. Missing/inaccessible entries are skipped as in Python.
fn used_bytes(roots: &[PathBuf]) -> io::Result<u64> {
    let mut seen = HashSet::new();
    let mut total = 0_u64;
    for root in roots {
        // Like os.walk, a symlink used as the root itself is traversed.
        let mut pending = vec![root.clone()];
        while let Some(dir) = pending.pop() {
            let Ok(entries) = fs::read_dir(dir) else {
                continue;
            };
            for entry in entries.flatten() {
                let path = entry.path();
                let Ok(st) = fs::symlink_metadata(&path) else {
                    continue;
                };
                if seen.insert((st.dev(), st.ino())) {
                    total = total
                        .checked_add(
                            st.blocks()
                                .checked_mul(512)
                                .ok_or_else(|| invalid("disk usage overflow"))?,
                        )
                        .ok_or_else(|| invalid("disk usage overflow"))?;
                    if st.is_dir() {
                        pending.push(path);
                    }
                }
            }
        }
    }
    Ok(total)
}

fn run() -> io::Result<String> {
    let mut args = env::args_os().skip(1);
    let command = args.next();
    match command.as_deref().and_then(|s| s.to_str()) {
        Some("stats") if args.next().is_none() => stats(),
        Some("disk-usage") => {
            let roots: Vec<_> = args.take(3).map(PathBuf::from).collect();
            if roots.len() != 2 || roots.iter().any(|p| !p.is_absolute()) {
                return Err(invalid("disk-usage expects two absolute Flatpak roots"));
            }
            Ok(format!("{{\"schema\":1,\"bytes\":{}}}", used_bytes(&roots)?))
        }
        Some("--version") if args.next().is_none() => {
            Ok(format!("reyos-control-center-engine {}", env!("CARGO_PKG_VERSION")))
        }
        _ => Err(invalid("usage: reyos-control-center-engine stats | disk-usage USER SYSTEM | --version")),
    }
}

fn main() -> std::process::ExitCode {
    match run() {
        Ok(output) => {
            println!("{output}");
            std::process::ExitCode::SUCCESS
        }
        Err(error) => {
            eprintln!("reyos-control-center-engine: {error}");
            std::process::ExitCode::FAILURE
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::symlink;
    use std::time::{SystemTime, UNIX_EPOCH};

    #[test]
    fn cpu_matches_legacy_and_handles_reset() {
        let before = cpu_times("cpu 10 0 10 80 0 0 0 99\ncpu0 1").unwrap();
        let after = cpu_times("cpu 30 0 20 150 0 0 0 999").unwrap();
        assert_eq!(cpu_percent(before, after).unwrap(), 30.0);
        assert_eq!(cpu_percent(after, after).unwrap(), 0.0);
        assert!(cpu_percent(after, before).is_err());
        assert!(cpu_times("cpu 1 2").is_err());
    }

    #[test]
    fn memory_matches_mib_and_rounding() {
        let m = memory("MemTotal: 4096 kB\nMemAvailable: 1024 kB\nSwapTotal: 2048 kB\nSwapFree: 1024 kB").unwrap();
        assert_eq!(m, Memory { total: 4, used: 3, percent: 75, swap_total: 2, swap_used: 1 });
        assert_eq!(ratio_percent(1, 8), 12);
        assert_eq!(ratio_percent(3, 8), 38);
        assert_eq!(memory("MemTotal: 1024\nMemFree: 0").unwrap().percent, 100);
        assert!(memory("MemTotal: invalid").is_err());
    }

    #[test]
    fn uptime_and_json_escape() {
        assert_eq!(pretty_uptime("0.1 0").unwrap(), "0 minutes");
        assert_eq!(pretty_uptime("694861.3 20").unwrap(), "1 week, 1 day, 1 hour, 1 minute");
        assert!(pretty_uptime("NaN").is_err());
        assert_eq!(json_string("a\"\\\n"), "\"a\\\"\\\\\\u000a\"");
    }

    #[test]
    fn disk_usage_deduplicates_links_without_following_symlinks() {
        let id = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos();
        let temp = env::temp_dir().join(format!("reyos-cc-{}-{id}", std::process::id()));
        fs::create_dir(&temp).unwrap();
        struct Cleanup(PathBuf);
        impl Drop for Cleanup {
            fn drop(&mut self) {
                let _ = fs::remove_dir_all(&self.0);
            }
        }
        let _cleanup = Cleanup(temp.clone());
        let a = temp.join("a");
        let b = temp.join("b");
        let outside = temp.join("outside");
        for dir in [&a, &b, &outside] {
            fs::create_dir(dir).unwrap();
        }
        fs::write(a.join("file"), vec![0; 8192]).unwrap();
        fs::hard_link(a.join("file"), b.join("link")).unwrap();
        fs::write(outside.join("not-counted"), vec![0; 32768]).unwrap();
        symlink(&outside, a.join("symlink")).unwrap();
        let expected = (fs::symlink_metadata(a.join("file")).unwrap().blocks()
            + fs::symlink_metadata(a.join("symlink")).unwrap().blocks()) * 512;
        assert_eq!(used_bytes(&[a, b]).unwrap(), expected);
    }
}
