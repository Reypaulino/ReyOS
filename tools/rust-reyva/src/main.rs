#![forbid(unsafe_code)]

use std::collections::BTreeSet;
use std::io::{self, Read, Write};

const MAX_BYTES: u64 = 32 * 1024 * 1024;
const EXCLUDED: [&str; 4] = ["localhost", "localhost.localdomain", "local", "broadcasthost"];

fn parse(text: &str) -> io::Result<BTreeSet<String>> {
    // Python's Unicode splitlines, whitespace and case-folding are subtly
    // different from Rust's. Let the established implementation handle any
    // non-ASCII or unusual control characters rather than losing a rule.
    if !text.bytes().all(|b| matches!(b, b'\t' | b'\r' | b'\n' | 32..=126)) {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "unsupported list encoding"));
    }
    let mut domains = BTreeSet::new();
    for line in text.split(['\r', '\n']) {
        let line = line.split('#').next().unwrap_or("").trim();
        if line.is_empty() {
            continue;
        }
        let mut parts = line.split_whitespace();
        let first = parts.next().unwrap_or("");
        let second = parts.next();
        // Match the Python hosts regex, not a broader interpretation of a
        // hosts file. A multi-host entry was not accepted in that parser.
        let domain = match second {
            Some(host) if matches!(first, "0.0.0.0" | "127.0.0.1")
                && parts.next().is_none()
                && host.bytes().all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'-')) => host,
            _ => line,
        };
        let normalized = domain.trim_end_matches('.').to_ascii_lowercase();
        if !normalized.is_empty() && !normalized.contains([' ', '\t'])
            && !EXCLUDED.contains(&normalized.as_str()) {
            domains.insert(normalized);
        }
    }
    Ok(domains)
}

fn run() -> io::Result<()> {
    let mut args = std::env::args().skip(1);
    if args.next().as_deref() != Some("parse-v1") || args.next().is_some() {
        return Err(io::Error::new(io::ErrorKind::InvalidInput, "expected parse-v1"));
    }
    let mut bytes = Vec::new();
    io::stdin().take(MAX_BYTES + 1).read_to_end(&mut bytes)?;
    if bytes.len() as u64 > MAX_BYTES {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "list too large"));
    }
    let text = std::str::from_utf8(&bytes)
        .map_err(|_| io::Error::new(io::ErrorKind::InvalidData, "invalid UTF-8"))?;
    let domains = parse(text)?;
    let mut out = io::BufWriter::new(io::stdout().lock());
    writeln!(out, "REYVA-SHIELDS-1")?;
    for domain in domains {
        writeln!(out, "{domain}")?;
    }
    out.flush()
}

fn main() -> std::process::ExitCode {
    match run() {
        Ok(()) => std::process::ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("reyva-shields-engine: {error}");
            std::process::ExitCode::FAILURE
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn normalizes_hosts_comments_duplicates_and_exclusions() {
        let out = parse("# comment\r\n0.0.0.0 Ads.Example. # note\n127.0.0.1\tads.example\n\
            tracker.test.\rLOCALHOST\n127.0.0.1 local\n0.0.0.0 two.test three.test\n").unwrap();
        assert_eq!(out.into_iter().collect::<Vec<_>>(), ["ads.example", "tracker.test"]);
    }

    #[test]
    fn preserves_legacy_edge_cases_and_rejects_unsupported_characters() {
        assert_eq!(parse("bad_host.test\n0.0.0.0 bad_host.test\n0.0.0.0\n").unwrap()
            .into_iter().collect::<Vec<_>>(), ["0.0.0.0", "bad_host.test"]);
        assert!(parse("éxample.test").is_err());
        assert!(parse("hello\u{001c}world").is_err());
    }
}
