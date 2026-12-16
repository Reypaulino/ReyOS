//! Supervise argv assembled by the existing trusted ReyOS backend.
//! No shell interpolation, elevation, game installation or config writes.
use serde::{Deserialize, Serialize};
use std::{
    fs::OpenOptions,
    io,
    os::unix::{fs::OpenOptionsExt, process::CommandExt},
    path::PathBuf,
    process::{Command, Stdio},
    time::Instant,
};
#[derive(Deserialize)]
pub struct Request {
    pub argv: Vec<String>,
    pub log: PathBuf,
}
#[derive(Serialize)]
pub struct Outcome {
    pub pid: u32,
    pub exit_code: Option<i32>,
    pub elapsed_ms: u128,
}
pub fn supervise(r: Request) -> io::Result<Outcome> {
    let bad = || io::Error::new(io::ErrorKind::InvalidInput, "Invalid launch request");
    if r.argv.is_empty()
        || r.argv.len() > 512
        || r.argv.iter().any(|s| s.len() > 65536)
        || !r.log.is_absolute()
    {
        return Err(bad());
    }
    // Accept only existing emulator wrappers; no arbitrary executables from JSON.
    if !["gamemoderun", "mangohud", "retroarch", "flatpak"].contains(&r.argv[0].as_str()) {
        return Err(bad());
    }
    // Unique caller-selected log; existing files/symlinks never overwritten.
    let log = OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(&r.log)?;
    let mut child = Command::new(&r.argv[0])
        .args(&r.argv[1..])
        .stdin(Stdio::null())
        .stdout(Stdio::from(log.try_clone()?))
        .stderr(Stdio::from(log))
        .process_group(0)
        .spawn()?;
    let pid = child.id();
    let start = Instant::now();
    // Emit startup separately so callers can report failures without waiting for gameplay.
    println!("{{\"pid\":{pid},\"event\":\"spawned\"}}");
    use std::io::Write;
    io::stdout().flush()?;
    let status = child.wait()?;
    Ok(Outcome {
        pid,
        exit_code: status.code(),
        elapsed_ms: start.elapsed().as_millis(),
    })
}
