#![forbid(unsafe_code)]

use std::io;
use std::path::Path;
use std::process::Command;

mod eac;
mod efi;
mod partitions;

fn invalid(message: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, message)
}

fn quote(value: &str) -> String {
    let mut result = String::from("\"");
    for c in value.chars() {
        match c {
            '"' => result.push_str("\\\""),
            '\\' => result.push_str("\\\\"),
            c if c <= '\u{001f}' => result.push_str(&format!("\\u{:04x}", c as u32)),
            c => result.push(c),
        }
    }
    result.push('"');
    result
}

fn command(program: &str, args: &[&str]) -> io::Result<String> {
    let result = Command::new("/usr/bin/timeout")
        .args(["--kill-after=1s", "5s", program])
        .args(args)
        .env("LC_ALL", "C")
        .output()?;
    if !result.status.success() {
        return Err(invalid("diagnostic or EFI command failed"));
    }
    if result.stdout.len() > 2 * 1024 * 1024 {
        return Err(invalid("oversized command output"));
    }
    String::from_utf8(result.stdout).map_err(|_| invalid("invalid command output encoding"))
}

fn run() -> io::Result<String> {
    // args_os: a non-UTF-8 argument is an error, not a panic.
    let args = std::env::args_os()
        .skip(1)
        .map(|a| {
            a.into_string()
                .map_err(|_| invalid("arguments must be valid UTF-8"))
        })
        .collect::<io::Result<Vec<_>>>()?;
    let args = args.iter().map(String::as_str).collect::<Vec<_>>();
    match args.as_slice() {
        ["partitions"] => partitions::report(),
        ["eac-readiness"] => Ok(eac::report()),
        ["efi-plan", root] => efi::register(Path::new(root), false),
        ["efi-register", root, "--apply"] => efi::register(Path::new(root), true),
        ["--version"] => Ok(format!("reyos-installer-engine {}", env!("CARGO_PKG_VERSION"))),
        _ => Err(invalid("usage: reyos-installer-engine partitions | eac-readiness | efi-plan TARGET_ROOT | efi-register TARGET_ROOT --apply | --version")),
    }
}

fn main() -> std::process::ExitCode {
    match run() {
        Ok(result) => {
            println!("{result}");
            std::process::ExitCode::SUCCESS
        }
        Err(err) => {
            eprintln!("reyos-installer-engine: {err}");
            std::process::ExitCode::FAILURE
        }
    }
}
