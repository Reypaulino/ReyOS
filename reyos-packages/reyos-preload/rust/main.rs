//! ReyOS adaptive preload daemon.
//!
//! Watches which regular files (binaries, shared libs, resources) each
//! executable maps into memory every time it runs, builds a per-executable
//! "usual working set" from that history, and — the moment it sees a known
//! executable start again — asks the kernel to start warming those files
//! into the page cache (posix_fadvise WILLNEED) before/while the app finishes
//! starting. Never evicts anything (no DONTNEED calls) and never touches
//! swap/anonymous memory, so a wrong prediction only wastes some disk
//! reads. Those can still compete with the app being started, so each scan is
//! capped and stops as soon as the machine isn't idle.
//!
//! Real `preload` was ruled out for ReyOS: AUR-only, largely unmaintained,
//! and most of its benefit targets mechanical disks. This is a from-scratch,
//! deliberately scoped-down replacement: a per-executable file model, not
//! full continuous-time Markov chains.
//!
//! Rust port (1.1.0) of the original Python daemon (1.0.0): same rules,
//! limits and state file, so a learned state.json carries over both ways.
//! Differences: paths that aren't valid UTF-8 are skipped (Python crashed on
//! them), only regular files are prefetched, a failed save is logged instead
//! of stopping the daemon, SIGTERM ends the wait at once, and files are
//! asked for in readahead-sized pieces (1.0.0 warmed only the first 128 KB).
//!
//! No unsafe code: system calls go through rustix and signal-hook.

#![forbid(unsafe_code)]

use indexmap::IndexMap;
use serde::{Deserialize, Serialize};
use std::collections::HashSet;
use std::fs;
use std::io::{ErrorKind, Read, Write};
use std::num::NonZeroU64;
use std::os::fd::AsRawFd;
use std::os::unix::net::UnixStream;
use std::path::Path;
use std::time::{Duration, Instant};

const STATE_DIR: &str = "/var/lib/reyos-preload";
const STATE_FILE: &str = "state.json";

const SCAN_INTERVAL: Duration = Duration::from_secs(10);
const STATE_SAVE_EVERY_N_SCANS: u32 = 6;

const MAX_TRACKED_EXES: usize = 200;
const MAX_FILES_PER_EXE: usize = 40;

const MIN_LAUNCHES_TO_PREFETCH: u64 = 3;
const MIN_FILE_CONFIDENCE: f64 = 0.6;

const MAX_PREFETCH_FILE_BYTES: u64 = 32 * 1024 * 1024;
const MAX_PREFETCH_BATCH_BYTES: i64 = 64 * 1024 * 1024;
// Bound aggregate requested bytes across all newly seen processes in one scan.
const MAX_PREFETCH_SCAN_BYTES: i64 = 64 * 1024 * 1024;

/// One WILLNEED call reads at most the disk's readahead window
/// (`read_ahead_kb`, 128 KB by default), so a whole file is asked for in
/// pieces of this size. A single whole-file call (what 1.0.0 did) warmed only
/// the first 128 KB of each file.
const PREFETCH_PIECE_BYTES: u64 = 128 * 1024;

const MIN_MEM_AVAILABLE_RATIO: f64 = 0.20;
const MAX_LOADAVG_PER_CPU: f64 = 0.5;

/// What the daemon has learned: {exe_path: {launches, files: {path: seen_count}}}.
/// IndexMap keeps the file's order, so ties sort the way the Python version's
/// dicts did.
#[derive(Debug, Default, Serialize, Deserialize, PartialEq)]
struct State {
    #[serde(default)]
    exe_stats: IndexMap<String, ExeStats>,
}

#[derive(Debug, Default, Clone, Serialize, Deserialize, PartialEq)]
struct ExeStats {
    #[serde(default)]
    launches: u64,
    #[serde(default)]
    files: IndexMap<String, u64>,
}

fn load_state(path: &Path) -> State {
    fs::read(path)
        .ok()
        .and_then(|data| serde_json::from_slice(&data).ok())
        .unwrap_or_default()
}

/// Written to a temporary file and swapped in, so a crash or a full disk
/// never leaves a half-written state.json.
fn save_state(dir: &Path, state: &State) -> std::io::Result<()> {
    fs::create_dir_all(dir)?;
    let path = dir.join(STATE_FILE);
    let tmp = dir.join(format!("{STATE_FILE}.tmp"));
    let mut out = std::io::BufWriter::new(fs::File::create(&tmp)?);
    serde_json::to_writer(&mut out, state)?;
    out.flush()?;
    drop(out);
    fs::rename(&tmp, &path)
}

fn prune_state(state: &mut State) {
    let exe_stats = &mut state.exe_stats;
    if exe_stats.len() > MAX_TRACKED_EXES {
        let mut by_launches: Vec<(&String, u64)> =
            exe_stats.iter().map(|(k, v)| (k, v.launches)).collect();
        by_launches.sort_by_key(|&(_, launches)| launches); // stable, like Python's sorted()
        let drop: HashSet<String> = by_launches[..exe_stats.len() - MAX_TRACKED_EXES]
            .iter()
            .map(|(k, _)| (*k).clone())
            .collect();
        exe_stats.retain(|k, _| !drop.contains(k));
    }
    for stats in exe_stats.values_mut() {
        if stats.files.len() > MAX_FILES_PER_EXE {
            let mut keep: Vec<(String, u64)> = stats.files.drain(..).collect();
            keep.sort_by_key(|a| std::cmp::Reverse(a.1)); // stable
            keep.truncate(MAX_FILES_PER_EXE);
            stats.files = keep.into_iter().collect();
        }
    }
}

fn list_pids() -> HashSet<u32> {
    let Ok(entries) = fs::read_dir("/proc") else {
        return HashSet::new();
    };
    entries
        .flatten()
        .filter_map(|e| e.file_name().to_str().and_then(|n| n.parse::<u32>().ok()))
        .collect()
}

fn exe_path_for_pid(pid: u32) -> Option<String> {
    let path = fs::read_link(format!("/proc/{pid}/exe")).ok()?;
    path.into_os_string().into_string().ok()
}

/// The path column of one /proc/<pid>/maps line, the way Python's
/// `line.split(None, 5)[5].strip()` reads it: five whitespace-separated
/// fields, then the rest of the line (a path may contain spaces).
fn maps_line_path(line: &[u8]) -> Option<&[u8]> {
    let mut rest = line;
    for _ in 0..5 {
        let start = rest.iter().position(|b| !b.is_ascii_whitespace())?;
        rest = &rest[start..];
        let end = rest.iter().position(|b| b.is_ascii_whitespace())?;
        rest = &rest[end..];
    }
    let start = rest.iter().position(|b| !b.is_ascii_whitespace())?;
    let end = rest.iter().rposition(|b| !b.is_ascii_whitespace())?;
    let path = &rest[start..=end];
    if path.first() == Some(&b'[') {
        return None;
    }
    Some(path)
}

/// Each file a process has mapped, once, in the order /proc lists them.
fn parse_maps(data: &[u8]) -> Vec<String> {
    let mut seen = HashSet::new();
    let mut files = Vec::new();
    for line in data.split(|&b| b == b'\n') {
        let Some(path) = maps_line_path(line) else {
            continue;
        };
        let Ok(path) = std::str::from_utf8(path) else {
            continue;
        };
        if seen.insert(path) {
            files.push(path.to_owned());
        }
    }
    files
}

fn mapped_files_for_pid(pid: u32) -> Vec<String> {
    fs::read(format!("/proc/{pid}/maps"))
        .map(|d| parse_maps(&d))
        .unwrap_or_default()
}

/// Prefetching only when the machine has room for it: load average at most
/// half a CPU per CPU, and at least 20% of memory available.
fn idle_from(load1: f64, cpu_count: u64, meminfo: &str) -> bool {
    if load1 > cpu_count.max(1) as f64 * MAX_LOADAVG_PER_CPU {
        return false;
    }
    let field = |name: &str| -> Option<u64> {
        meminfo
            .lines()
            .find(|l| l.starts_with(name))
            .and_then(|l| l.split_whitespace().nth(1))
            .and_then(|v| v.parse().ok())
    };
    match (field("MemTotal:"), field("MemAvailable:")) {
        (Some(total), Some(available)) if total > 0 => {
            available as f64 / total as f64 >= MIN_MEM_AVAILABLE_RATIO
        }
        _ => false,
    }
}

/// The 1-minute load average, the first field of /proc/loadavg (what
/// getloadavg() returns).
fn load1_from(loadavg: &str) -> Option<f64> {
    loadavg.split_whitespace().next()?.parse().ok()
}

/// Online CPUs from /sys/devices/system/cpu/online ("0-7", "0,2-3"): the
/// count Python's os.cpu_count() gives.
fn cpus_from(online: &str) -> Option<u64> {
    let mut count = 0;
    for part in online.trim().split(',').filter(|p| !p.is_empty()) {
        count += match part.split_once('-') {
            Some((a, b)) => b.parse::<u64>().ok()?.checked_sub(a.parse().ok()?)? + 1,
            None => {
                part.parse::<u64>().ok()?;
                1
            }
        };
    }
    (count > 0).then_some(count)
}

fn system_is_idle() -> bool {
    let Some(load1) = fs::read_to_string("/proc/loadavg")
        .ok()
        .as_deref()
        .and_then(load1_from)
    else {
        return false;
    };
    let cpus = fs::read_to_string("/sys/devices/system/cpu/online")
        .ok()
        .as_deref()
        .and_then(cpus_from)
        .or_else(|| {
            std::thread::available_parallelism()
                .ok()
                .map(|n| n.get() as u64)
        })
        .unwrap_or(1);
    let Ok(meminfo) = fs::read_to_string("/proc/meminfo") else {
        return false;
    };
    idle_from(load1, cpus, &meminfo)
}

/// Opens a learned path for reading, but only if it's a regular file. The path
/// came from a process's maps, so its owner can swap it for something else at
/// any moment, and opening a device or a FIFO as root has side effects.
/// O_PATH gets hold of the file without opening it; once that handle is known
/// to be a regular file, /proc/self/fd reopens the same file, not the path.
fn open_regular(path: &str) -> Option<(fs::File, u64)> {
    use rustix::fs::{Mode, OFlags};
    let handle = rustix::fs::open(path, OFlags::PATH | OFlags::CLOEXEC, Mode::empty()).ok()?;
    let handle = fs::File::from(handle);
    let meta = handle.metadata().ok()?;
    if !meta.is_file() {
        return None;
    }
    let file = fs::File::open(format!("/proc/self/fd/{}", handle.as_raw_fd())).ok()?;
    Some((file, meta.len()))
}

/// Asks the kernel to read one file into the page cache. Returns the bytes
/// requested, or 0 when the file was skipped.
fn prefetch_file(path: &str, budget_remaining: i64) -> u64 {
    let Some((file, size)) = open_regular(path) else {
        return 0;
    };
    if size == 0 || size > MAX_PREFETCH_FILE_BYTES || size as i64 > budget_remaining {
        return 0;
    }
    let mut offset = 0;
    while offset < size {
        let len = PREFETCH_PIECE_BYTES.min(size - offset);
        // WILLNEED only schedules readahead; it never evicts anything.
        if rustix::fs::fadvise(
            &file,
            offset,
            NonZeroU64::new(len),
            rustix::fs::Advice::WillNeed,
        )
        .is_err()
        {
            return offset;
        }
        offset += len;
    }
    size
}

/// What one scan may still prefetch, over all the processes it found. Files
/// already asked for in this scan are skipped for free: a browser's ten
/// processes, or two apps sharing libraries, don't use up the budget twice.
struct ScanBudget {
    remaining: i64,
    asked: HashSet<String>,
}

impl ScanBudget {
    fn new() -> Self {
        ScanBudget {
            remaining: MAX_PREFETCH_SCAN_BYTES,
            asked: HashSet::new(),
        }
    }

    fn prefetch(
        &mut self,
        path: &str,
        budget: i64,
        idle: impl FnOnce() -> bool,
        read: impl FnOnce(&str, i64) -> u64,
    ) -> u64 {
        if self.remaining <= 0 || self.asked.contains(path) || !idle() {
            return 0;
        }
        let requested = read(path, budget.min(self.remaining));
        if requested > 0 {
            self.remaining -= requested as i64;
            self.asked.insert(path.to_owned());
        }
        requested
    }
}

/// The files of this executable's usual working set, most often seen first:
/// only after MIN_LAUNCHES_TO_PREFETCH launches, only files seen in at least
/// MIN_FILE_CONFIDENCE of them, within MAX_PREFETCH_BATCH_BYTES.
fn prefetch_for_exe(stats: &ExeStats, prefetch: &mut dyn FnMut(&str, i64) -> u64) {
    let launches = stats.launches;
    if launches < MIN_LAUNCHES_TO_PREFETCH {
        return;
    }
    let mut files: Vec<(&String, u64)> = stats.files.iter().map(|(k, v)| (k, *v)).collect();
    files.sort_by_key(|a| std::cmp::Reverse(a.1)); // stable: ties keep the state's order
    let mut budget_remaining = MAX_PREFETCH_BATCH_BYTES;
    for (path, seen_count) in files {
        if budget_remaining <= 0 {
            break;
        }
        if (seen_count as f64 / launches as f64) < MIN_FILE_CONFIDENCE {
            continue;
        }
        budget_remaining -= prefetch(path, budget_remaining) as i64;
    }
}

/// One newly seen process: count the launch, prefetch what this executable
/// usually needs (when idle), then learn what it has mapped this time.
fn record_launch(
    state: &mut State,
    exe_path: String,
    mapped: Vec<String>,
    idle: bool,
    prefetch: &mut dyn FnMut(&str, i64) -> u64,
) {
    let stats = state.exe_stats.entry(exe_path).or_default();
    stats.launches += 1;
    if idle {
        prefetch_for_exe(stats, prefetch);
    }
    for path in mapped {
        *stats.files.entry(path).or_insert(0) += 1;
    }
}

/// SIGTERM and SIGINT each write a byte to this socket, so wait() can sleep
/// on it and wake at once when asked to stop.
fn stop_signals() -> std::io::Result<UnixStream> {
    let (read, write) = UnixStream::pair()?;
    signal_hook::low_level::pipe::register(signal_hook::consts::SIGTERM, write.try_clone()?)?;
    signal_hook::low_level::pipe::register(signal_hook::consts::SIGINT, write)?;
    Ok(read)
}

/// Sleeps one scan interval. Returns true when asked to stop.
fn wait(signals: &mut UnixStream, interval: Duration) -> bool {
    let deadline = Instant::now() + interval;
    let mut byte = [0u8; 1];
    loop {
        let left = deadline.saturating_duration_since(Instant::now());
        if left.is_zero() || signals.set_read_timeout(Some(left)).is_err() {
            return false;
        }
        match signals.read(&mut byte) {
            Ok(n) if n > 0 => return true,
            Err(e) if e.kind() == ErrorKind::Interrupted => continue,
            Err(e) if matches!(e.kind(), ErrorKind::WouldBlock | ErrorKind::TimedOut) => {
                return false
            }
            // The other end is gone: nothing can ask to stop any more, so
            // keep the plain interval.
            _ => {
                std::thread::sleep(left);
                return false;
            }
        }
    }
}

fn main() {
    let mut signals = match stop_signals() {
        Ok(signals) => signals,
        Err(err) => {
            eprintln!("reyos-preloadd: can't watch for stop signals: {err}");
            std::process::exit(1);
        }
    };
    let dir = Path::new(STATE_DIR);
    let mut state = load_state(&dir.join(STATE_FILE));

    let mut known_pids: HashSet<u32> = HashSet::new();
    let mut scan_count = 0;

    let save = |state: &mut State| {
        prune_state(state);
        if let Err(err) = save_state(dir, state) {
            eprintln!(
                "reyos-preloadd: couldn't save {}: {err}",
                dir.join(STATE_FILE).display()
            );
        }
    };

    while !wait(&mut signals, SCAN_INTERVAL) {
        let current_pids = list_pids();
        let mut new_pids: Vec<u32> = current_pids.difference(&known_pids).copied().collect();
        new_pids.sort_unstable();
        known_pids = current_pids;

        let idle = system_is_idle();
        let mut scan_budget = ScanBudget::new();
        let mut prefetch = |path: &str, budget: i64| {
            scan_budget.prefetch(path, budget, system_is_idle, prefetch_file)
        };

        for pid in new_pids {
            let Some(exe_path) = exe_path_for_pid(pid) else {
                continue;
            };
            if !exe_path.starts_with('/') {
                continue;
            }
            let mapped = mapped_files_for_pid(pid);
            record_launch(&mut state, exe_path, mapped, idle, &mut prefetch);
        }

        scan_count += 1;
        if scan_count >= STATE_SAVE_EVERY_N_SCANS {
            scan_count = 0;
            save(&mut state);
        }
    }

    save(&mut state);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn maps_paths() {
        let data = b"55d0c0a00000-55d0c0a28000 r--p 00000000 103:02 1311 /usr/bin/bash\n\
7f1a2b000000-7f1a2b021000 rw-p 00000000 00:00 0 \n\
7f1a2b200000-7f1a2b228000 r--p 00000000 103:02 2222 /usr/lib/libc.so.6\n\
7f1a2b228000-7f1a2b3bd000 r-xp 00028000 103:02 2222 /usr/lib/libc.so.6\n\
7ffd1000-7ffd2000 rw-p 00000000 00:00 0                          [stack]\n\
7f00-7f01 r--p 00000000 103:02 3333                     /home/rey/My Games/data file.pak\n\
7f02-7f03 r--p 00000000 00:01 4444 /memfd:wayland-shm (deleted)\n\
7f04-7f05 r--p 00000000 103:02 5555 /opt/caf\xe9/bad-utf8.so\n";
        assert_eq!(
            parse_maps(data),
            vec![
                "/usr/bin/bash",
                "/usr/lib/libc.so.6",
                "/home/rey/My Games/data file.pak",
                "/memfd:wayland-shm (deleted)"
            ]
        );
    }

    #[test]
    fn reads_python_written_state() {
        // json.dump()'s own format: spaces, \u escapes for non-ASCII.
        let text = r#"{"exe_stats": {"/usr/bin/café": {"launches": 4, "files": {"/usr/lib/a.so": 4, "/usr/lib/b.so": 1}}, "/usr/bin/x": {"launches": 1, "files": {}}}}"#;
        let dir = std::env::temp_dir().join(format!("reyos-preload-test-{}", std::process::id()));
        fs::create_dir_all(&dir).unwrap();
        fs::write(dir.join(STATE_FILE), text).unwrap();
        let state = load_state(&dir.join(STATE_FILE));
        assert_eq!(state.exe_stats.len(), 2);
        let cafe = &state.exe_stats["/usr/bin/café"];
        assert_eq!(cafe.launches, 4);
        assert_eq!(
            cafe.files.keys().collect::<Vec<_>>(),
            vec!["/usr/lib/a.so", "/usr/lib/b.so"]
        );
        save_state(&dir, &state).unwrap();
        assert_eq!(load_state(&dir.join(STATE_FILE)), state);
        assert!(!dir.join("state.json.tmp").exists());
        fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn bad_state_starts_fresh() {
        let dir = std::env::temp_dir().join(format!("reyos-preload-bad-{}", std::process::id()));
        fs::create_dir_all(&dir).unwrap();
        for text in [
            "",
            "{not json",
            "[]",
            r#"{"exe_stats": {"/x": {"launches": "many"}}}"#,
        ] {
            fs::write(dir.join(STATE_FILE), text).unwrap();
            assert_eq!(
                load_state(&dir.join(STATE_FILE)),
                State::default(),
                "{text}"
            );
        }
        assert_eq!(load_state(&dir.join("missing.json")), State::default());
        fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn prune_keeps_most_launched_and_most_seen() {
        let mut state = State::default();
        for i in 0..205u64 {
            // launches 0..204, plus a tie at the bottom (i=1 and i=0 both
            // have few launches): the lowest five go.
            state.exe_stats.insert(
                format!("/e{i}"),
                ExeStats {
                    launches: i,
                    files: IndexMap::new(),
                },
            );
        }
        let big = &mut state.exe_stats["/e100"];
        for f in 0..45u64 {
            big.files.insert(format!("/f{f}"), f % 7);
        }
        prune_state(&mut state);
        assert_eq!(state.exe_stats.len(), 200);
        assert!(!state.exe_stats.contains_key("/e4") && state.exe_stats.contains_key("/e5"));
        assert_eq!(state.exe_stats.keys().next().unwrap(), "/e5"); // order kept
        let files = &state.exe_stats["/e100"].files;
        assert_eq!(files.len(), 40);
        let counts: Vec<u64> = files.values().copied().collect();
        assert!(
            counts.windows(2).all(|w| w[0] >= w[1]),
            "sorted most-seen first"
        );
        // Seven files were seen 0 times; the two that stay are the earliest
        // (a stable sort, like Python's sorted(reverse=True)).
        let zeros: Vec<&String> = files
            .iter()
            .filter(|(_, &c)| c == 0)
            .map(|(k, _)| k)
            .collect();
        assert_eq!(zeros, vec!["/f0", "/f7"]);
    }

    #[test]
    fn ties_in_prune_drop_the_earliest_entry() {
        let mut state = State::default();
        for i in 0..201 {
            state.exe_stats.insert(
                format!("/e{i}"),
                ExeStats {
                    launches: 1,
                    files: IndexMap::new(),
                },
            );
        }
        prune_state(&mut state);
        assert!(!state.exe_stats.contains_key("/e0"));
        assert!(state.exe_stats.contains_key("/e1") && state.exe_stats.contains_key("/e200"));
    }

    fn stats(launches: u64, files: &[(&str, u64)]) -> ExeStats {
        ExeStats {
            launches,
            files: files.iter().map(|(p, c)| (p.to_string(), *c)).collect(),
        }
    }

    fn asked_for(stats: &ExeStats) -> Vec<String> {
        let mut asked = Vec::new();
        prefetch_for_exe(stats, &mut |path: &str, _budget: i64| {
            asked.push(path.to_string());
            1000
        });
        asked
    }

    #[test]
    fn prefetch_rules() {
        // Fewer than 3 launches: nothing.
        assert!(asked_for(&stats(2, &[("/a", 2)])).is_empty());
        // 5 launches: 3/5 = 0.6 passes, 2/5 doesn't; most seen first.
        assert_eq!(
            asked_for(&stats(5, &[("/rare", 2), ("/half", 3), ("/always", 5)])),
            vec!["/always", "/half"]
        );
    }

    #[test]
    fn prefetch_budget() {
        let mut budgets = Vec::new();
        let mut fake = |_path: &str, budget: i64| {
            budgets.push(budget);
            40 * 1024 * 1024
        };
        prefetch_for_exe(&stats(3, &[("/a", 3), ("/b", 3), ("/c", 3)]), &mut fake);
        // 64 MB: first file 40 MB, second sees 24 MB left and (in this fake)
        // takes 40 more, so the budget is spent and the third isn't asked.
        assert_eq!(budgets, vec![64 * 1024 * 1024, 24 * 1024 * 1024]);
    }

    #[test]
    fn prefetch_file_limits() {
        let dir = std::env::temp_dir().join(format!("reyos-preload-pf-{}", std::process::id()));
        fs::create_dir_all(&dir).unwrap();
        let small = dir.join("small.bin");
        fs::write(&small, vec![1u8; 4096]).unwrap();
        let empty = dir.join("empty.bin");
        fs::write(&empty, b"").unwrap();
        let s = small.to_str().unwrap();
        assert_eq!(prefetch_file(s, 1 << 30), 4096);
        assert_eq!(prefetch_file(s, 100), 0, "bigger than the budget left");
        assert_eq!(prefetch_file(empty.to_str().unwrap(), 1 << 30), 0);
        assert_eq!(prefetch_file(dir.to_str().unwrap(), 1 << 30), 0, "a folder");
        assert_eq!(prefetch_file("/dev/null", 1 << 30), 0);
        assert_eq!(
            prefetch_file(dir.join("gone").to_str().unwrap(), 1 << 30),
            0
        );
        fs::remove_dir_all(&dir).unwrap();
    }

    /// A learned path that became a FIFO, a device, a folder or a link to one
    /// is never opened for reading (opening a FIFO would hang here).
    #[test]
    fn only_regular_files_are_opened() {
        let dir = std::env::temp_dir().join(format!("reyos-preload-open-{}", std::process::id()));
        fs::create_dir_all(&dir).unwrap();
        let path = |name: &str| dir.join(name).to_str().unwrap().to_owned();
        fs::write(path("file"), vec![1u8; 5000]).unwrap();
        assert!(std::process::Command::new("mkfifo")
            .arg(path("fifo"))
            .status()
            .unwrap()
            .success());
        for (link, target) in [
            ("to_file", path("file")),
            ("to_fifo", path("fifo")),
            ("to_device", "/dev/zero".into()),
            ("broken", path("gone")),
        ] {
            std::os::unix::fs::symlink(target, path(link)).unwrap();
        }
        for name in ["fifo", "to_fifo", "to_device", "broken"] {
            assert!(open_regular(&path(name)).is_none(), "{name}");
            assert_eq!(prefetch_file(&path(name), 1 << 30), 0, "{name}");
        }
        assert_eq!(prefetch_file(&path("to_file"), 1 << 30), 5000);
        let (mut file, size) = open_regular(&path("file")).unwrap();
        let mut data = Vec::new();
        file.read_to_end(&mut data).unwrap();
        assert_eq!((size, data.len()), (5000, 5000), "a readable file");
        fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn scan_budget_covers_every_launch_in_the_scan() {
        const MB: u64 = 1024 * 1024;
        let mut scan = ScanBudget::new();
        let mut read = Vec::new();
        let mut launch = |scan: &mut ScanBudget, files: &[(&str, u64)]| {
            prefetch_for_exe(&stats(3, files), &mut |path: &str, budget: i64| {
                scan.prefetch(
                    path,
                    budget,
                    || true,
                    |p, left| {
                        read.push((p.to_owned(), left));
                        if 30 * MB as i64 > left {
                            0
                        } else {
                            30 * MB
                        }
                    },
                )
            });
        };
        launch(&mut scan, &[("/a", 3)]);
        launch(&mut scan, &[("/a", 3), ("/b", 3)]); // /a again: free
        launch(&mut scan, &[("/c", 3)]); // only 4 MB left: too big
        let left = |mb: u64| (mb * MB) as i64;
        assert_eq!(
            read,
            vec![
                ("/a".to_owned(), left(64)),
                ("/b".to_owned(), left(34)),
                ("/c".to_owned(), left(4))
            ]
        );
        assert_eq!(scan.remaining, left(4));
    }

    #[test]
    fn scan_budget_stops_when_busy_and_counts_partial_reads() {
        let mut scan = ScanBudget::new();
        let no_read = |_: &str, _: i64| -> u64 { panic!("read while busy") };
        assert_eq!(scan.prefetch("/a", 100, || false, no_read), 0);
        assert_eq!(scan.prefetch("/a", 100, || true, |_, _| 40), 40);
        assert_eq!(scan.remaining, MAX_PREFETCH_SCAN_BYTES - 40);
        scan.remaining = 0;
        assert_eq!(scan.prefetch("/b", 100, || true, no_read), 0);
    }

    #[test]
    fn launch_counts_then_learns() {
        let mut state = State::default();
        let asked = std::cell::RefCell::new(Vec::new());
        let mut fake = |path: &str, _b: i64| {
            asked.borrow_mut().push(path.to_string());
            1
        };
        for _ in 0..3 {
            record_launch(
                &mut state,
                "/usr/bin/app".into(),
                vec!["/lib/x.so".into()],
                true,
                &mut fake,
            );
        }
        // The 3rd launch is counted before prefetching, but x.so was only
        // learned twice by then: 2/3 = 0.67 passes.
        assert_eq!(*asked.borrow(), vec!["/lib/x.so"]);
        record_launch(&mut state, "/usr/bin/app".into(), vec![], false, &mut fake);
        assert_eq!(asked.borrow().len(), 1, "not idle: no prefetch");
        assert_eq!(
            state.exe_stats["/usr/bin/app"],
            stats(4, &[("/lib/x.so", 3)])
        );
    }

    /// Comparison with the Python daemon (run on request):
    /// PRELOAD_PARITY_IN=state.json PRELOAD_PARITY_OUT=dir cargo test parity -- --ignored
    /// loads, prunes and saves; the prefetch order for every executable goes
    /// to dir/prefetch.txt.
    #[test]
    #[ignore]
    fn parity() {
        let input = std::env::var("PRELOAD_PARITY_IN").unwrap();
        let out = std::path::PathBuf::from(std::env::var("PRELOAD_PARITY_OUT").unwrap());
        let mut state = load_state(Path::new(&input));
        prune_state(&mut state);
        save_state(&out, &state).unwrap();
        let mut lines = String::new();
        for (exe, s) in &state.exe_stats {
            let asked = asked_for(s);
            lines.push_str(&format!("{exe}\t{}\n", asked.join("\t")));
        }
        fs::write(out.join("prefetch.txt"), lines).unwrap();
    }

    #[test]
    fn proc_and_sys_parsing() {
        assert_eq!(load1_from("0.52 0.58 0.59 2/1012 12345\n"), Some(0.52));
        assert_eq!(load1_from(""), None);
        assert_eq!(cpus_from("0-7\n"), Some(8));
        assert_eq!(cpus_from("0,2-3,6"), Some(4));
        assert_eq!(cpus_from("0"), Some(1));
        assert_eq!(cpus_from(""), None);
        assert_eq!(cpus_from("3-1"), None);
        assert_eq!(cpus_from("x"), None);
    }

    #[test]
    fn wait_times_out_and_stops_on_a_signal_byte() {
        let (mut read, mut write) = UnixStream::pair().unwrap();
        let t = Instant::now();
        assert!(!wait(&mut read, Duration::from_millis(200)));
        assert!(t.elapsed() >= Duration::from_millis(190));
        write.write_all(&[1]).unwrap();
        let t = Instant::now();
        assert!(wait(&mut read, Duration::from_secs(10)));
        assert!(t.elapsed() < Duration::from_secs(1));
    }

    #[test]
    fn idle_rules() {
        let mem = |total: u64, avail: u64| {
            format!("MemTotal:       {total} kB\nMemFree:  1 kB\nMemAvailable:   {avail} kB\n")
        };
        assert!(idle_from(1.0, 4, &mem(1000, 200)));
        assert!(
            !idle_from(2.1, 4, &mem(1000, 900)),
            "load above half a CPU per CPU"
        );
        assert!(!idle_from(0.1, 4, &mem(1000, 199)), "under 20% available");
        assert!(!idle_from(0.1, 4, "MemTotal: 1000 kB\n"), "no MemAvailable");
        assert!(!idle_from(0.1, 4, "MemTotal: 0 kB\nMemAvailable: 0 kB\n"));
    }
}
