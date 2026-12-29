#![forbid(unsafe_code)]

use std::env;
use std::io::{self, Write};
use std::path::PathBuf;

mod gpu;
mod health;
mod history;
mod memory;
mod updates;

fn invalid(message: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidInput, message)
}

fn quoted(value: &str) -> String {
    let mut out = String::from("\"");
    for c in value.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            c if c <= '\u{001f}' => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

fn run() -> io::Result<()> {
    let args = env::args_os()
        .skip(1)
        .map(|arg| {
            arg.into_string()
                .map_err(|_| invalid("arguments must be valid UTF-8"))
        })
        .collect::<io::Result<Vec<String>>>()?;
    let args: Vec<&str> = args.iter().map(String::as_str).collect();
    let mut out = io::BufWriter::new(io::stdout().lock());
    match args.as_slice() {
        ["gpu"] | ["gpu", "--json"] | ["gpu", "--packages"] | ["gpu", "--lib32-vulkan"] => {
            let root = env::var_os("REYOS_GPU_SYSFS")
                .map(PathBuf::from)
                .unwrap_or_else(|| "/sys/bus/pci/devices".into());
            let gpus = gpu::detect(&root)?;
            let value = match args.get(1).copied().unwrap_or("--json") {
                "--packages" => gpu::packages(&gpus).to_owned(),
                "--lib32-vulkan" => gpu::vulkan(&gpus).to_owned(),
                _ => gpu::json(&gpus),
            };
            writeln!(out, "{value}")?;
        }
        ["update-history"] | ["update-history", "--text"] => {
            writeln!(out, "{}", history::report(args.len() == 2))?;
        }
        ["update-message"] => {
            if let Some(message) = updates::message()? {
                writeln!(out, "{message}")?;
            }
        }
        ["gpu-inventory"] => writeln!(out, "{}", gpu::inventory(std::path::Path::new("/sys/bus/pci/devices"))?)?,
        ["health"] => writeln!(out, "{}", health::snapshot())?,
        ["memory"] | ["memory", "--pss"] => {
            writeln!(out, "{}", memory::snapshot(args.len() == 2)?)?;
        }
        ["memory-watch", samples, seconds] | ["memory-watch", samples, seconds, "--pss"] => {
            let samples: u32 = samples.parse().map_err(|_| invalid("invalid sample count"))?;
            let seconds: u64 = seconds.parse().map_err(|_| invalid("invalid sample interval"))?;
            if !(1..=720).contains(&samples) || !(10..=3600).contains(&seconds) {
                return Err(invalid("samples must be 1-720; interval 10-3600 seconds"));
            }
            for index in 0..samples {
                writeln!(out, "{}", memory::snapshot(args.len() == 4)?)?;
                out.flush()?;
                if index + 1 < samples {
                    std::thread::sleep(std::time::Duration::from_secs(seconds));
                }
            }
        }
        ["--version"] => writeln!(out, "reyos-system-services {}", env!("CARGO_PKG_VERSION"))?,
        _ => return Err(invalid("usage: reyos-system-services gpu [--json|--packages|--lib32-vulkan] | update-message | update-history [--text] | gpu-inventory | health | memory [--pss] | memory-watch SAMPLES SECONDS [--pss] | --version")),
    }
    out.flush()
}

fn main() -> std::process::ExitCode {
    match run() {
        Ok(()) => std::process::ExitCode::SUCCESS,
        Err(err) => {
            eprintln!("reyos-system-services: {err}");
            std::process::ExitCode::FAILURE
        }
    }
}
