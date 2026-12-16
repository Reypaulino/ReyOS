//! Transitional compatibility with the existing ReyOS Screenshot backend.
use std::process::Command;
pub fn launch(mode: &str) -> std::io::Result<()> {
    let args: &[&str] = match mode {
        "full" => &["-f"],
        "monitor" => &["-m"],
        "window" => &["-a"],
        "region" => &["-r"],
        "cursor" => &["-u"],
        "record-region" => &["-R", "region"],
        "record-screen" => &["-R", "screen"],
        "record-window" => &["-R", "window"],
        "open" => &["-l"],
        _ => {
            return Err(std::io::Error::new(
                std::io::ErrorKind::InvalidInput,
                "Unknown capture mode",
            ));
        }
    };
    // Use a fixed executable and arguments, never a shell. Spectacle owns its
    // own capture UI, permission handling and start/stop semantics.
    let mut child = Command::new("/usr/bin/spectacle").args(args).spawn()?;
    std::thread::spawn(move || {
        let _ = child.wait();
    });
    Ok(())
}
