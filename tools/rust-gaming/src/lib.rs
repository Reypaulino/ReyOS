#![forbid(unsafe_code)]
pub mod benchmark;
pub mod compatibility;
pub mod launch;
pub mod profile;
use serde::{Deserialize, Serialize};
use std::{
    collections::HashSet,
    fs, io,
    path::{Path, PathBuf},
};
#[derive(Debug, Deserialize)]
pub struct ScanRequest {
    pub roots: Vec<PathBuf>,
    pub extensions: Vec<String>,
}
#[derive(Debug, Serialize)]
pub struct ScanResult {
    pub paths: Vec<PathBuf>,
    pub warnings: Vec<String>,
    pub complete: bool,
}

// Preserve root precedence and lexical order, skip hidden trees, deduplicate
// symlinked files by canonical target. Never recurse into directory symlinks.
pub fn scan(req: &ScanRequest) -> ScanResult {
    let mut result = ScanResult {
        paths: vec![],
        warnings: vec![],
        complete: true,
    };
    let mut seen = HashSet::new();
    let extensions: HashSet<_> = req
        .extensions
        .iter()
        .map(|s| s.to_ascii_lowercase())
        .collect();
    let mut visited = 0usize;
    for root in &req.roots {
        let mut pending = vec![root.clone()];
        while let Some(path) = pending.pop() {
            visited += 1;
            if visited > 250000 {
                result.complete = false;
                return result;
            }
            if path != *root
                && path
                    .file_name()
                    .is_some_and(|n| n.to_string_lossy().starts_with('.'))
            {
                continue;
            }
            let meta = match fs::symlink_metadata(&path) {
                Ok(m) => m,
                Err(e) => {
                    if result.warnings.len() < 32 {
                        result.warnings.push(format!("{}: {e}", path.display()));
                    }
                    result.complete = false;
                    continue;
                }
            };
            if meta.is_dir() || (path == *root && path.is_dir()) {
                match fs::read_dir(&path) {
                    Ok(entries) => {
                        let mut children = Vec::new();
                        for entry in entries {
                            match entry {
                                Ok(e) => children.push(e.path()),
                                Err(_) => result.complete = false,
                            }
                            if children.len() + pending.len() > 250000 {
                                result.complete = false;
                                return result;
                            }
                        }
                        children.sort();
                        pending.extend(children.into_iter().rev());
                    }
                    Err(e) => {
                        result.complete = false;
                        if result.warnings.len() < 32 {
                            result.warnings.push(format!("{}: {e}", path.display()));
                        }
                    }
                }
            } else if path.is_file() {
                let ext = path
                    .extension()
                    .and_then(|s| s.to_str())
                    .map(|s| format!(".{}", s.to_ascii_lowercase()));
                if ext.as_ref().is_some_and(|s| extensions.contains(s)) {
                    if path.to_str().is_none() {
                        result.complete = false;
                        continue;
                    }
                    match fs::canonicalize(&path) {
                        Ok(real) => {
                            if seen.insert(real) {
                                result.paths.push(path);
                            }
                        }
                        Err(_) => result.complete = false,
                    }
                }
            }
        }
    }
    result
}
#[derive(Debug, Serialize)]
pub struct Gpu {
    pub card: String,
    pub vendor: String,
    pub device: String,
    pub driver: Option<String>,
    pub boot_vga: Option<bool>,
    pub vram_bytes: Option<u64>,
    pub busy_percent: Option<u64>,
    pub temperature_millidegrees: Option<i64>,
}
pub fn gpus(root: &Path) -> io::Result<Vec<Gpu>> {
    let mut out = Vec::new();
    for e in fs::read_dir(root)? {
        let e = e?;
        let name = e.file_name().to_string_lossy().into_owned();
        if !name
            .strip_prefix("card")
            .is_some_and(|s| !s.is_empty() && s.bytes().all(|b| b.is_ascii_digit()))
        {
            continue;
        }
        let d = e.path().join("device");
        let read = |n: &str| {
            fs::read_to_string(d.join(n))
                .ok()
                .map(|s| s.trim().to_owned())
        };
        let (Some(vendor), Some(device)) = (read("vendor"), read("device")) else {
            continue;
        };
        let driver = fs::read_link(d.join("driver"))
            .ok()
            .and_then(|p| p.file_name().map(|s| s.to_string_lossy().into_owned()));
        out.push(Gpu {
            card: name,
            vendor,
            device,
            driver,
            boot_vga: read("boot_vga").and_then(|s| match s.as_str() {
                "0" => Some(false),
                "1" => Some(true),
                _ => None,
            }),
            vram_bytes: read("mem_info_vram_total").and_then(|s| s.parse().ok()),
            busy_percent: read("gpu_busy_percent")
                .and_then(|s| s.parse::<u64>().ok())
                .filter(|v| *v <= 100),
            temperature_millidegrees: None,
        });
    }
    out.sort_by(|a, b| a.card.cmp(&b.card));
    Ok(out)
}
#[derive(Debug, Serialize)]
pub struct Metrics {
    pub cpu_total_ticks: u64,
    pub cpu_idle_ticks: u64,
    pub memory_total_kib: u64,
    pub memory_available_kib: u64,
}
pub fn metrics(stat: &str, mem: &str) -> Option<Metrics> {
    let mut fields = stat.lines().next()?.split_whitespace();
    if fields.next()? != "cpu" {
        return None;
    }
    let values: Vec<u64> = fields
        .take(8)
        .map(str::parse)
        .collect::<Result<_, _>>()
        .ok()?;
    if values.len() < 4 {
        return None;
    }
    let total = values.iter().try_fold(0u64, |a, b| a.checked_add(*b))?;
    let idle = values[3].checked_add(values.get(4).copied().unwrap_or(0))?;
    let field = |key: &str| {
        mem.lines().find_map(|l| {
            let (k, v) = l.split_once(':')?;
            if k == key {
                v.split_whitespace().next()?.parse::<u64>().ok()
            } else {
                None
            }
        })
    };
    let memory_total_kib = field("MemTotal")?;
    let memory_available_kib = field("MemAvailable")?;
    if memory_available_kib > memory_total_kib {
        return None;
    }
    Some(Metrics {
        cpu_total_ticks: total,
        cpu_idle_ticks: idle,
        memory_total_kib,
        memory_available_kib,
    })
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn library_dedup_hidden() {
        let t = tempfile::tempdir().unwrap();
        let root = t.path();
        fs::write(root.join("A.ISO"), b"fixture").unwrap();
        fs::create_dir(root.join(".adding")).unwrap();
        fs::write(root.join(".adding/unfinished.iso"), b"fixture").unwrap();
        std::os::unix::fs::symlink(root.join("A.ISO"), root.join("B.iso")).unwrap();
        std::os::unix::fs::symlink(root, root.join("loop")).unwrap();
        let r = scan(&ScanRequest {
            roots: vec![root.into()],
            extensions: vec![".iso".into()],
        });
        assert!(r.complete);
        assert_eq!(r.paths, vec![root.join("A.ISO")]);
    }
    #[test]
    fn cpu_excludes_guest_double_count() {
        let m = metrics(
            "cpu 100 0 50 800 10 0 0 5 20 0",
            "MemTotal: 1000 kB\nMemAvailable: 400 kB",
        )
        .unwrap();
        assert_eq!(m.cpu_total_ticks, 965);
        assert_eq!(m.cpu_idle_ticks, 810);
        assert_eq!(m.memory_available_kib, 400);
    }
}
