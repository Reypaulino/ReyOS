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

// Process names can hold any bytes (and the kernel may cut a multibyte
// name mid-character): read /proc files as bytes so such a process is
// still counted, with its name decoded lossily.
fn read_lossy(path: &Path) -> Option<String> {
    fs::read(path)
        .ok()
        .map(|bytes| String::from_utf8_lossy(&bytes).into_owned())
}

fn process(root: &Path, pid: u32) -> Option<Process> {
    let path = root.join(pid.to_string());
    let start = start_ticks(&read_lossy(&path.join("stat"))?)?;
    let status = read_lossy(&path.join("status"))?;
    let name = status
        .lines()
        .find_map(|line| line.strip_prefix("Name:"))?
        .trim()
        .to_owned();
    let rss = kib(&status, "VmRSS")?;
    // PID reuse between reads must not create a mismatched sample.
    if start_ticks(&read_lossy(&path.join("stat"))?)? != start {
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
            read_lossy(&path.join("smaps_rollup")).and_then(|text| {
                let amount = kib(&text, "Pss")?;
                let start = start_ticks(&read_lossy(&path.join("stat"))?)?;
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

    #[test]
    fn non_utf8_process_name_still_counted() {
        use std::os::unix::fs::DirBuilderExt;
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let root = std::env::temp_dir().join(format!("reyos-proc-{}-{nanos}", std::process::id()));
        fs::DirBuilder::new().mode(0o700).create(&root).unwrap();
        fs::write(
            root.join("meminfo"),
            "MemTotal: 1000 kB\nMemAvailable: 400 kB\n",
        )
        .unwrap();
        let rest = std::iter::repeat("0")
            .take(18)
            .collect::<Vec<_>>()
            .join(" ");
        let proc_dir = root.join("77");
        fs::create_dir(&proc_dir).unwrap();
        let mut stat = b"77 (big\xe2\x82) S ".to_vec();
        stat.extend(format!("{rest} 555 0").as_bytes());
        fs::write(proc_dir.join("stat"), stat).unwrap();
        fs::write(
            proc_dir.join("status"),
            b"Name:\tbig\xe2\x82\nVmRSS:\t32768 kB\n",
        )
        .unwrap();
        let json = collect(&root, false).unwrap();
        fs::remove_dir_all(&root).unwrap();
        assert!(json.contains("\"pid\":77"), "{json}");
        assert!(json.contains("\"rssKiB\":32768"), "{json}");
    }
}
