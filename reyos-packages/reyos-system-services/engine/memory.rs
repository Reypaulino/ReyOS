use crate::quoted;
use std::fs;
use std::io;
use std::path::Path;
use std::time::{SystemTime, UNIX_EPOCH};

fn kib(text: &str, field: &str) -> Option<u64> {
    text.lines().find_map(|line| {
        let (key, value) = line.split_once(':')?;
        if key != field {
            return None;
        }
        let mut fields = value.split_whitespace();
        let number = fields.next()?.parse().ok()?;
        (fields.next()? == "kB").then_some(number)
    })
}

fn optional(value: Option<u64>) -> String {
    value.map_or_else(|| "null".to_owned(), |n| n.to_string())
}

#[derive(Debug)]
struct Process {
    pid: u32,
    name: String,
    rss: u64,
    start_ticks: u64,
}

// The comm field in /proc/PID/stat is parenthesized and may contain spaces
// or closing parens; the final ')' precedes field 3 (state).
fn start_ticks(text: &str) -> Option<u64> {
    text.rsplit_once(')')?
        .1
        .split_whitespace()
        .nth(19)?
        .parse()
        .ok()
}

fn process(root: &Path, pid: u32) -> Option<Process> {
    let path = root.join(pid.to_string());
    let start = start_ticks(&fs::read_to_string(path.join("stat")).ok()?)?;
    let status = fs::read_to_string(path.join("status")).ok()?;
    let name = status
        .lines()
        .find_map(|line| line.strip_prefix("Name:"))?
        .trim()
        .to_owned();
    let rss = kib(&status, "VmRSS")?;
    // PID reuse between reads must not create a mismatched sample.
    if start_ticks(&fs::read_to_string(path.join("stat")).ok()?)? != start {
        return None;
    }
    Some(Process {
        pid,
        name,
        rss,
        start_ticks: start,
    })
}

fn collect(root: &Path, pss: bool) -> io::Result<String> {
    let text = fs::read_to_string(root.join("meminfo"))?;
    let total = kib(&text, "MemTotal").ok_or_else(|| crate::invalid("missing MemTotal"))?;
    let available =
        kib(&text, "MemAvailable").ok_or_else(|| crate::invalid("missing MemAvailable"))?;
    let mut procs = fs::read_dir(root)?
        .filter_map(Result::ok)
        .filter_map(|entry| {
            let pid = entry.file_name().to_str()?.parse().ok()?;
            process(root, pid)
        })
        .collect::<Vec<_>>();
    procs.sort_unstable_by_key(|p| (std::cmp::Reverse(p.rss), p.pid));
    let mut rows = Vec::new();
    for p in procs.into_iter().take(10) {
        let path = root.join(p.pid.to_string());
        let proportional = if pss {
            fs::read_to_string(path.join("smaps_rollup"))
                .ok()
                .and_then(|text| {
                    let amount = kib(&text, "Pss")?;
                    let start = start_ticks(&fs::read_to_string(path.join("stat")).ok()?)?;
                    (start == p.start_ticks).then_some(amount)
                })
        } else {
            None
        };
        rows.push(format!(
            "{{\"pid\":{},\"name\":{},\"startTicks\":{},\"rssKiB\":{},\"pssKiB\":{}}}",
            p.pid,
            quoted(&p.name),
            p.start_ticks,
            p.rss,
            optional(proportional)
        ));
    }
    let timestamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs();
    Ok(format!(
        concat!(
            "{{\"schema\":1,\"timestamp\":{},\"memTotalKiB\":{},\"memAvailableKiB\":{},",
            "\"memUsedKiB\":{},\"cachedKiB\":{},\"buffersKiB\":{},\"reclaimableKiB\":{},",
            "\"shmemKiB\":{},\"swapTotalKiB\":{},\"swapFreeKiB\":{},\"processes\":[{}]}}"
        ),
        timestamp,
        total,
        available,
        total.saturating_sub(available),
        optional(kib(&text, "Cached")),
        optional(kib(&text, "Buffers")),
        optional(kib(&text, "SReclaimable")),
        optional(kib(&text, "Shmem")),
        optional(kib(&text, "SwapTotal")),
        optional(kib(&text, "SwapFree")),
        rows.join(",")
    ))
}

pub fn snapshot(pss: bool) -> io::Result<String> {
    collect(Path::new("/proc"), pss)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn validates_units_and_stat_field() {
        assert_eq!(kib("Cached: 12 kB\nSwapFree: 4 kB", "Cached"), Some(12));
        assert_eq!(kib("Cached: 12 B", "Cached"), None);
        let rest = std::iter::repeat("0")
            .take(18)
            .collect::<Vec<_>>()
            .join(" ");
        assert_eq!(
            start_ticks(&format!("42 (name)) S {rest} 12345 0")),
            Some(12345)
        );
        assert_eq!(start_ticks("broken"), None);
    }
}
