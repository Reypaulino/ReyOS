// Read-only recent package changes from pacman's local log. Never expose
// pacman command lines, hooks, arbitrary script output or unrelated log data.
use crate::quoted;
use std::fs::{self, File};
use std::io::{self, Read, Seek, SeekFrom};
use std::path::Path;

const MAX_BYTES: u64 = 1024 * 1024;
const MAX_ROWS: usize = 100;

#[derive(Debug, PartialEq, Eq)]
struct Entry<'a> {
    time: &'a str,
    action: &'a str,
    package: &'a str,
    previous: &'a str,
    version: &'a str,
}

fn version(s: &str) -> bool {
    !s.is_empty()
        && s.len() <= 256
        && s.chars()
            .all(|c| c.is_ascii_graphic() && !matches!(c, '(' | ')'))
}

fn parse(line: &str) -> Option<Entry<'_>> {
    let line = line.strip_prefix('[')?;
    let (time, rest) = line.split_once("] [ALPM] ")?;
    if time.len() < 16
        || time.len() > 40
        || !time
            .bytes()
            .all(|b| b.is_ascii_digit() || b"-:T+Z. ".contains(&b))
    {
        return None;
    }
    let (action, rest) = rest.split_once(' ')?;
    let (package, values) = rest.split_once(" (")?;
    if package.is_empty()
        || package.len() > 256
        || !package
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"@._+-".contains(&b))
    {
        return None;
    }
    let values = values.strip_suffix(')')?;
    let (previous, new) = match action {
        "upgraded" | "downgraded" => values.split_once(" -> ")?,
        "installed" => ("", values),
        "removed" => (values, ""),
        "reinstalled" => (values, values),
        _ => return None,
    };
    if (!previous.is_empty() && !version(previous))
        || (!new.is_empty() && !version(new))
        || (matches!(action, "upgraded" | "downgraded") && (previous.is_empty() || new.is_empty()))
        || values.is_empty()
    {
        return None;
    }
    Some(Entry {
        time,
        action,
        package,
        previous,
        version: new,
    })
}

fn tail(path: &Path) -> io::Result<(String, bool)> {
    if !fs::metadata(path)?.is_file() {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "not a regular log",
        ));
    }
    let mut file = File::open(path)?;
    let len = file.metadata()?.len();
    let offset = len.saturating_sub(MAX_BYTES);
    file.seek(SeekFrom::Start(offset))?;
    let mut bytes = Vec::new();
    file.take(MAX_BYTES).read_to_end(&mut bytes)?;
    // The tail may start in the middle of a row. Do not interpret that row.
    let start = if offset > 0 {
        bytes
            .iter()
            .position(|b| *b == b'\n')
            .map(|i| i + 1)
            .unwrap_or(bytes.len())
    } else {
        0
    };
    // An in-progress write may leave a partial final row; ignore it.
    let end = bytes
        .iter()
        .rposition(|b| *b == b'\n')
        .map(|i| i + 1)
        .unwrap_or(0);
    let text = String::from_utf8_lossy(&bytes[start.min(end)..end]).into_owned();
    Ok((text, offset > 0))
}

fn collect(text: &str) -> (Vec<Entry<'_>>, bool) {
    let mut rows: Vec<_> = text
        .lines()
        .rev()
        .filter_map(parse)
        .take(MAX_ROWS + 1)
        .collect();
    let limited = rows.len() > MAX_ROWS;
    rows.truncate(MAX_ROWS);
    (rows, limited)
}

fn json_rows(rows: &[Entry<'_>], limited: bool) -> String {
    let items = rows
        .iter()
        .map(|e| {
            format!(
                r#"{{"time":{},"action":{},"package":{},"previous":{},"version":{}}}"#,
                quoted(e.time),
                quoted(e.action),
                quoted(e.package),
                quoted(e.previous),
                quoted(e.version)
            )
        })
        .collect::<Vec<_>>()
        .join(",");
    format!(r#"{{"schema":1,"available":true,"limited":{limited},"entries":[{items}]}}"#)
}

pub fn report(as_text: bool) -> String {
    let (text, tail_limited) = match tail(Path::new("/var/log/pacman.log")) {
        Ok(value) => value,
        Err(_) => {
            return if as_text {
                "Package history is unavailable (pacman log missing or unreadable).".into()
            } else {
                r#"{"schema":1,"available":false,"limited":false,"entries":[]}"#.into()
            }
        }
    };
    let (rows, row_limited) = collect(&text);
    let limited = row_limited || tail_limited;
    if !as_text {
        return json_rows(&rows, limited);
    }
    let mut lines =
        vec!["Recent pacman package changes (newest first; not transaction results).".to_owned()];
    if rows.is_empty() {
        lines.push("No package changes found in the available log.".into());
    }
    for e in rows {
        let change = if e.previous.is_empty() {
            e.version.to_owned()
        } else if e.version.is_empty() || e.previous == e.version {
            e.previous.to_owned()
        } else {
            format!("{} -> {}", e.previous, e.version)
        };
        lines.push(format!(
            "{}  {}  {}  {}",
            e.time, e.action, e.package, change
        ));
    }
    if limited {
        lines.push("Showing up to 100 changes from the latest 1 MiB of the log.".into());
    }
    lines.join("\n")
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn package_operations_only() {
        let logs = concat!(
            "[2026-12-28T01:00:00-0600] [PACMAN] Running 'pacman -Syu'\n",
            "[2026-12-28T01:00:01-0600] [ALPM] upgraded reyos-connect (1.0-24 -> 1.0-25)\n",
            "[2026-12-28T01:00:02-0600] [ALPM] installed dependency (1:2.0-1)\n",
            "[2026-12-28T01:00:03-0600] [ALPM] removed old (1-5)\n",
            "[2026-12-28T01:00:04-0600] [ALPM] reinstalled app (1-1)\n",
            "[2026-12-28T01:00:05-0600] [ALPM] downgraded linux (7.1 -> 7.0)\n",
            "[2026-12-28T01:00:06-0600] [ALPM-SCRIPTLET] upgraded fake (a -> b)\n",
            "[2026-12-28T01:00:07-0600] [ALPM] transaction completed\n"
        );
        let (rows, limited) = collect(logs);
        assert_eq!(rows.len(), 5);
        assert!(!limited);
        assert_eq!(rows[0].action, "downgraded");
        assert_eq!(rows[2].previous, "1-5");
        assert_eq!(rows[2].version, "");
        assert_eq!(rows[3].previous, "");
        assert_eq!(rows[4].version, "1.0-25");
        let json = json_rows(&rows, false);
        assert!(!json.contains("PACMAN"));
        assert!(!json.contains("fake"));
    }
    #[test]
    fn reject_bad_records_and_escape_sequences() {
        for line in [
            "[2026-12-28T01:00:00] [ALPM] upgraded bad name (1 -> 2)",
            "[2026-12-28T01:00:00] [ALPM] upgraded app ( -> 2)",
            "[2026-12-28T01:00:00] [ALPM] upgraded app (1 -> 2\x1b[2J)",
            "[2026-12-28T01:00:00] [ALPM] installed app (1) extra",
            "[bad] [ALPM] upgraded app (1 -> 2)",
        ] {
            assert!(parse(line).is_none(), "{line}");
        }
    }
    #[test]
    fn bounded_results() {
        let log = "[2026-12-28T01:00:00] [ALPM] installed app (1)\n".repeat(MAX_ROWS + 20);
        let (rows, limited) = collect(&log);
        assert_eq!(rows.len(), MAX_ROWS);
        assert!(limited);
    }
    #[test]
    fn tail_skips_partial_records_and_handles_missing() {
        use std::io::Write;
        let dir = std::env::temp_dir().join(format!(
            "reyos-history-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        fs::create_dir(&dir).unwrap();
        let path = dir.join("log");
        let mut file = File::create(&path).unwrap();
        file.write_all(&vec![b'x'; MAX_BYTES as usize]).unwrap();
        file.write_all(b"partial\n[2026-12-28T01:00:00] [ALPM] installed app (1)\n[unfinished")
            .unwrap();
        drop(file);
        let (contents, limited) = tail(&path).unwrap();
        assert!(limited);
        assert_eq!(collect(&contents).0.len(), 1);
        assert!(!contents.contains("unfinished"));
        assert!(tail(&dir).is_err());
        assert!(tail(&dir.join("absent")).is_err());
        fs::remove_dir_all(dir).unwrap();
    }
}
