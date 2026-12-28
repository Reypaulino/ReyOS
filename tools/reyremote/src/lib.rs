//! Original ReyRemote launcher. Remote authentication, transport and capture remain in RustDesk.
use serde::{Deserialize, Serialize};
use std::{
    collections::BTreeMap,
    env, fs,
    io::{self, BufRead, Read, Write},
    net::Ipv4Addr,
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::mpsc,
    thread,
    time::{Duration, Instant},
};

pub const DIRECT_PORT: u16 = 21118;
pub const FLATPAK_APP: &str = "com.rustdesk.RustDesk";
const LOCK_WAIT: Duration = Duration::from_secs(1);
const MAX_JSON: usize = 2 * 1024 * 1024;

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "type", content = "value", rename_all = "snake_case")]
pub enum Target {
    RustDeskId(String),
    PrivateIp(Ipv4Addr),
}
impl Target {
    pub fn parse(value: &str) -> Result<Self, &'static str> {
        let value = value.trim();
        if let Ok(ip) = value.parse::<Ipv4Addr>() {
            return if (ip.is_private() || is_tailnet(ip)) && !ip.is_unspecified() {
                Ok(Self::PrivateIp(ip))
            } else {
                Err("Direct IP must be a private LAN or Tailscale IPv4 address.")
            };
        }
        let id = value.replace(' ', "");
        if (6..=32).contains(&id.len())
            && id
                .bytes()
                .all(|c| c.is_ascii_alphanumeric() || c == b'_' || c == b'-')
            && id.as_bytes()[0].is_ascii_alphanumeric()
            && id.bytes().any(|c| c.is_ascii_digit())
        {
            Ok(Self::RustDeskId(id))
        } else {
            Err("Enter a RustDesk ID or private IPv4 address (no URLs, ports or passwords).")
        }
    }
    pub fn value(&self) -> String {
        match self {
            Self::RustDeskId(id) => id.clone(),
            Self::PrivateIp(ip) => ip.to_string(),
        }
    }
    pub fn route(&self) -> &'static str {
        match self {
            Self::RustDeskId(_) => "RustDesk ID",
            Self::PrivateIp(ip) if is_tailnet(*ip) => "Tailscale IPv4",
            Self::PrivateIp(_) => "Private LAN IPv4",
        }
    }
    pub fn is_valid(&self) -> bool {
        Self::parse(&self.value()).as_ref() == Ok(self)
    }
}
pub fn is_tailnet(ip: Ipv4Addr) -> bool {
    let [a, b, _, _] = ip.octets();
    a == 100 && (64..=127).contains(&b)
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Device {
    pub name: String,
    pub target: Target,
    #[serde(default)]
    pub favorite: bool,
    #[serde(default)]
    pub group: String,
    #[serde(default)]
    pub last_requested: Option<u64>,
}
#[derive(Clone, Debug, Default, Serialize, Deserialize)]
#[serde(default)]
pub struct Store {
    pub devices: Vec<Device>,
}
impl Store {
    pub fn add(&mut self, name: &str, group: &str, target: Target) -> Result<(), &'static str> {
        let name = name.trim();
        let group = group.trim();
        if name.is_empty()
            || name.chars().count() > 80
            || name.chars().any(char::is_control)
            || group.chars().count() > 50
            || group.chars().any(char::is_control)
        {
            return Err(
                "Enter a device name (1–80 characters) and a group of up to 50 characters.",
            );
        }
        if !target.is_valid() {
            return Err("Invalid connection target.");
        }
        if self.devices.len() >= 500 {
            return Err("Saved device limit reached.");
        }
        if self.devices.iter().any(|d| d.target == target) {
            return Err("This device is already saved.");
        }
        self.devices.push(Device {
            name: name.into(),
            group: group.into(),
            target,
            favorite: false,
            last_requested: None,
        });
        Ok(())
    }
    pub fn load(path: &Path) -> io::Result<Self> {
        let f = match fs::File::open(path) {
            Ok(f) => f,
            Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(Self::default()),
            Err(e) => return Err(e),
        };
        let mut bytes = Vec::new();
        f.take((MAX_JSON + 1) as u64).read_to_end(&mut bytes)?;
        if bytes.len() > MAX_JSON {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "Device file too large",
            ));
        }
        let s: Self = serde_json::from_slice(&bytes).map_err(io::Error::other)?;
        let mut validated = Self::default();
        for d in s.devices {
            validated
                .add(&d.name, &d.group, d.target.clone())
                .map_err(|e| io::Error::new(io::ErrorKind::InvalidData, e))?;
            let entry = validated.devices.last_mut().unwrap();
            entry.favorite = d.favorite;
            entry.last_requested = d.last_requested;
        }
        Ok(validated)
    }
    /// Changes the saved file under a lock, starting from what is on disk, so
    /// two open windows don't undo each other's changes. Returns the new state.
    pub fn update(
        path: &Path,
        change: impl FnOnce(&mut Self) -> Result<(), &'static str>,
    ) -> Result<Self, String> {
        let failed = |e: io::Error| format!("Could not save devices: {e}");
        if let Some(dir) = path.parent() {
            fs::create_dir_all(dir).map_err(failed)?;
        }
        let lock = fs::OpenOptions::new()
            .create(true)
            .truncate(false)
            .write(true)
            .open(path.with_extension("lock"))
            .map_err(failed)?;
        // Released when `lock` is dropped. Bounded: this runs on the window's thread.
        let start = Instant::now();
        while let Err(e) = lock.try_lock() {
            match e {
                fs::TryLockError::WouldBlock if start.elapsed() < LOCK_WAIT => {
                    thread::sleep(Duration::from_millis(20))
                }
                fs::TryLockError::WouldBlock => {
                    return Err("Another ReyOS Remote window is busy saving. Try again.".into())
                }
                fs::TryLockError::Error(e) => return Err(failed(e)),
            }
        }
        let mut store = Self::load(path).map_err(failed)?;
        change(&mut store)?;
        store.save(path).map_err(failed)?;
        Ok(store)
    }
    pub fn save(&self, path: &Path) -> io::Result<()> {
        let dir = path
            .parent()
            .ok_or_else(|| io::Error::other("Missing parent directory"))?;
        fs::create_dir_all(dir)?;
        let temp = dir.join(format!(
            ".devices-{}-{}.tmp",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap_or_default()
                .as_nanos()
        ));
        let mut opts = fs::OpenOptions::new();
        opts.write(true).create_new(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            opts.mode(0o600);
        }
        let result = (|| {
            let mut file = opts.open(&temp)?;
            serde_json::to_writer_pretty(&mut file, self).map_err(io::Error::other)?;
            file.write_all(b"\n")?;
            file.sync_all()?;
            fs::rename(&temp, path)?;
            Ok(())
        })();
        if result.is_err() {
            let _ = fs::remove_file(&temp);
        }
        result
    }
}
pub fn store_path() -> io::Result<PathBuf> {
    let base = env::var_os("XDG_CONFIG_HOME")
        .map(PathBuf::from)
        .filter(|p| p.is_absolute())
        .or_else(|| {
            env::var_os("HOME")
                .map(PathBuf::from)
                .filter(|p| p.is_absolute())
                .map(|p| p.join(".config"))
        })
        .ok_or_else(|| io::Error::other("No user configuration directory"))?;
    Ok(base.join("reyremote/devices.json"))
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Peer {
    pub name: String,
    pub ip: Ipv4Addr,
    pub os: String,
    pub online: bool,
}
#[derive(Deserialize)]
#[serde(rename_all = "PascalCase")]
struct Status {
    #[serde(default)]
    backend_state: String,
    #[serde(default)]
    peer: Option<BTreeMap<String, PeerWire>>,
}
#[derive(Deserialize)]
#[serde(rename_all = "PascalCase")]
struct PeerWire {
    #[serde(default)]
    host_name: String,
    #[serde(default, rename = "DNSName")]
    dns_name: String,
    #[serde(default, rename = "OS")]
    os: String,
    #[serde(default, rename = "TailscaleIPs")]
    tailscale_ips: Option<Vec<String>>,
    #[serde(default)]
    online: bool,
}
pub fn parse_tailnet(bytes: &[u8]) -> Result<Vec<Peer>, String> {
    if bytes.len() > MAX_JSON {
        return Err("Tailscale status exceeds size limit".into());
    }
    let status: Status = serde_json::from_slice(bytes)
        .map_err(|_| "Invalid Tailscale status response".to_string())?;
    if status.backend_state != "Running" {
        return Err(format!(
            "Tailscale is not running ({})",
            status.backend_state
        ));
    }
    let mut peers = Vec::new();
    for p in status.peer.unwrap_or_default().into_values() {
        if let Some(ip) = p
            .tailscale_ips
            .unwrap_or_default()
            .iter()
            .filter_map(|s| s.parse::<Ipv4Addr>().ok())
            .find(|ip| is_tailnet(*ip))
        {
            let raw = if p.host_name.is_empty() {
                p.dns_name.trim_end_matches('.').to_string()
            } else {
                p.host_name
            };
            let name: String = raw.chars().filter(|c| !c.is_control()).take(80).collect();
            peers.push(Peer {
                name: if name.is_empty() {
                    ip.to_string()
                } else {
                    name
                },
                ip,
                os: p.os.chars().filter(|c| !c.is_control()).take(32).collect(),
                online: p.online,
            });
        }
    }
    peers.sort_by(|a, b| {
        b.online
            .cmp(&a.online)
            .then(a.name.to_lowercase().cmp(&b.name.to_lowercase()))
            .then(a.ip.cmp(&b.ip))
    });
    peers.dedup_by_key(|p| p.ip);
    Ok(peers)
}

/// Bounded local child process. No shell, no login, no remote settings changes.
pub fn read_command(program: &Path, args: &[&str], timeout: Duration) -> Result<Vec<u8>, String> {
    let mut command = Command::new(program);
    command.args(args);
    read_command_output(command, timeout)
}

fn read_command_output(mut command: Command, timeout: Duration) -> Result<Vec<u8>, String> {
    let mut child = command
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|e| e.to_string())?;
    let pipe = child.stdout.take().ok_or("No output pipe")?;
    let (tx, rx) = mpsc::channel();
    thread::spawn(move || {
        let mut bytes = Vec::new();
        let result = pipe
            .take((MAX_JSON + 1) as u64)
            .read_to_end(&mut bytes)
            .map(|_| bytes);
        let _ = tx.send(result);
    });
    let start = Instant::now();
    loop {
        match child.try_wait() {
            Ok(Some(status)) => {
                if !status.success() {
                    return Err(format!("Command failed ({status})"));
                }
                let bytes = rx
                    .recv_timeout(Duration::from_secs(1))
                    .map_err(|_| "Command output timed out")?
                    .map_err(|e| e.to_string())?;
                if bytes.len() > MAX_JSON {
                    return Err("Command output too large".into());
                }
                return Ok(bytes);
            }
            Ok(None) if start.elapsed() < timeout => thread::sleep(Duration::from_millis(30)),
            Ok(None) => {
                let _ = child.kill();
                let _ = child.wait();
                return Err("Command timed out".into());
            }
            Err(e) => {
                let _ = child.kill();
                let _ = child.wait();
                return Err(e.to_string());
            }
        }
    }
}
pub fn find_program(name: &str) -> Option<PathBuf> {
    env::var_os("PATH")
        .into_iter()
        .flat_map(|v| env::split_paths(&v).collect::<Vec<_>>())
        .filter(|p| p.is_absolute())
        .map(|p| p.join(name))
        .find(|p| {
            let Ok(meta) = p.metadata() else { return false };
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                meta.is_file() && meta.permissions().mode() & 0o111 != 0
            }
            #[cfg(not(unix))]
            {
                meta.is_file()
            }
        })
}
pub fn discover() -> Result<Vec<Peer>, String> {
    let path = find_program("tailscale").ok_or("Tailscale CLI not installed")?;
    parse_tailnet(&read_command(
        &path,
        &["status", "--json"],
        Duration::from_secs(5),
    )?)
}
/// The portable distribution uses its own pinned runtime. Source builds may use an installed engine.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Engine {
    Bundled(PathBuf),
    Native(PathBuf),
    /// Path of the `flatpak` program; only `FLATPAK_APP` is ever run with it.
    Flatpak(PathBuf),
}
impl Engine {
    pub fn label(&self) -> &'static str {
        match self {
            Self::Bundled(_) => "Included • RustDesk 1.5.5",
            Self::Native(_) => "Installed",
            Self::Flatpak(_) => "Installed (Flatpak)",
        }
    }
    /// RustDesk's own settings file for this kind of installation.
    fn config_file(&self) -> Option<PathBuf> {
        let home = env::var_os("HOME")
            .map(PathBuf::from)
            .filter(|p| p.is_absolute());
        let config = match self {
            Self::Flatpak(_) => home?.join(".var/app").join(FLATPAK_APP).join("config"),
            _ => env::var_os("XDG_CONFIG_HOME")
                .map(PathBuf::from)
                .filter(|p| p.is_absolute())
                .or_else(|| home.map(|p| p.join(".config")))?,
        };
        Some(config.join("rustdesk/RustDesk.toml"))
    }
    fn command(&self) -> Command {
        match self {
            Self::Bundled(program) => {
                // Never inherit a path to another Flutter engine.
                let mut cmd = Command::new(program);
                cmd.env(
                    "LD_LIBRARY_PATH",
                    program.parent().expect("bundled directory").join("lib"),
                );
                cmd
            }
            Self::Native(program) => Command::new(program),
            Self::Flatpak(flatpak) => {
                let mut command = Command::new(flatpak);
                command.args(["run", FLATPAK_APP]);
                command
            }
        }
    }
}
/// Prefers a native client. `installations` are Flatpak installation folders.
pub fn select_engine(
    native: Option<PathBuf>,
    flatpak: Option<PathBuf>,
    installations: &[PathBuf],
) -> Option<Engine> {
    native.map(Engine::Native).or_else(|| {
        let installed = installations.iter().any(|dir| {
            dir.join("app")
                .join(FLATPAK_APP)
                .join("current/active/metadata")
                .is_file()
        });
        flatpak.filter(|_| installed).map(Engine::Flatpak)
    })
}
pub const ENGINE_VERSION: &str = "1.5.5";
pub const WEB_VIEWER: &str = "https://rustdesk.com/web/";
pub const IPHONE_VIEWER: &str =
    "https://apps.apple.com/us/app/rustdesk-remote-desktop/id1581225015";
pub fn bundled_engine(dir: &Path) -> Option<Engine> {
    // The folder ends up in LD_LIBRARY_PATH, where these characters separate or
    // expand paths and could load libraries from somewhere else.
    if !dir.is_absolute() || dir.to_str().is_none_or(|p| p.contains([':', ';', '$'])) {
        return None;
    }
    let root = dir.join("engine");
    for file in [
        "rustdesk",
        "lib/librustdesk.so",
        "lib/libflutter_linux_gtk.so",
        "lib/libapp.so",
        "data/icudtl.dat",
        "data/flutter_assets/NOTICES.Z",
    ] {
        let path = root.join(file);
        if !path.is_file()
            || !path
                .canonicalize()
                .ok()?
                .starts_with(dir.canonicalize().ok()?)
        {
            return None;
        }
    }
    Some(Engine::Bundled(root.join("rustdesk")))
}
pub fn verify_bundle() -> Result<String, String> {
    let exe = env::current_exe().map_err(|e| e.to_string())?;
    let dir = exe.parent().ok_or("Application folder missing")?;
    let engine =
        bundled_engine(dir).ok_or("Incomplete ReyOS Remote package. Extract the whole archive.")?;
    let mut cmd = engine.command();
    cmd.arg("--version");
    let result = read_command_output(cmd, Duration::from_secs(10))?;
    if String::from_utf8_lossy(&result).trim() != ENGINE_VERSION {
        return Err("Unexpected engine version".into());
    }
    Ok(format!(
        "ReyOS Remote {} / bundled RustDesk {} ready",
        env!("CARGO_PKG_VERSION"),
        ENGINE_VERSION
    ))
}
pub fn find_engine() -> Option<Engine> {
    let exe = env::current_exe().ok()?;
    let dir = exe.parent()?;
    if dir.join("engine").exists()
        || dir.join("MANIFEST.sha256").exists()
        || cfg!(feature = "portable")
    {
        return bundled_engine(dir);
    }
    let user = env::var_os("XDG_DATA_HOME")
        .map(PathBuf::from)
        .filter(|p| p.is_absolute())
        .or_else(|| {
            env::var_os("HOME")
                .map(PathBuf::from)
                .filter(|p| p.is_absolute())
                .map(|p| p.join(".local/share"))
        })
        .map(|p| p.join("flatpak"));
    let installations: Vec<_> = user
        .into_iter()
        .chain([PathBuf::from("/var/lib/flatpak")])
        .collect();
    select_engine(
        find_program("rustdesk"),
        find_program("flatpak"),
        &installations,
    )
}
/// Interpret the ID response only, never echo unrecognized command output.
fn parse_local_id(bytes: &[u8]) -> Result<String, String> {
    let id = std::str::from_utf8(bytes)
        .map_err(|_| "RustDesk returned an invalid ID")?
        .trim();
    // A single valid ID is expected. Reject spaces, other lines, IP addresses,
    // and messages instead of treating arbitrary CLI output as a device ID.
    match Target::parse(id) {
        Ok(Target::RustDeskId(parsed)) if parsed == id && !id.bytes().all(|b| b == b'0') => {
            Ok(parsed)
        }
        _ => Err("Start receiving access and wait for the host to register, then refresh.".into()),
    }
}
pub const OTHER_HOST: &str = "Another RustDesk is already running, with its own ID. Quit it, then select “Open host window”.";
pub const ID_NOT_CONFIRMED: &str =
    "No confirmed ID yet. Open the host window and wait for its Ready status.";
/// The RustDesk ID, once the ID server has accepted it.
///
/// A new RustDesk profile starts with an ID made from the machine, so it can be
/// the ID of another RustDesk on this computer. The server refuses that one and
/// RustDesk picks a new ID; until then the first one must not be shown.
pub fn local_id() -> Result<String, String> {
    let engine =
        find_engine().ok_or("Missing engine. Extract the complete ReyOS Remote package.")?;
    // The ID of the profile here would lead to a host that isn't running.
    if matches!(current_host(), Some((RunningHost::Other, _))) {
        return Err(OTHER_HOST.into());
    }
    // Before and after, in case RustDesk changes its ID in between.
    if !confirmed_by_server(&engine)? {
        return Err(ID_NOT_CONFIRMED.into());
    }
    let id = local_id_with(&engine)?;
    if !confirmed_by_server(&engine)? {
        return Err(ID_NOT_CONFIRMED.into());
    }
    Ok(id)
}
fn confirmed_by_server(engine: &Engine) -> Result<bool, String> {
    let path = engine
        .config_file()
        .ok_or("No user configuration directory")?;
    match fs::File::open(path) {
        Ok(file) => id_confirmed(io::BufReader::new(file.take(MAX_JSON as u64))),
        Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(false), // never started
        Err(e) => Err(e),
    }
    .map_err(|e| format!("Could not read RustDesk's settings: {e}"))
}
/// Looks for RustDesk's top-level `key_confirmed = true`. Nothing else in the
/// file (it also holds keys) is kept.
pub fn id_confirmed(config: impl BufRead) -> io::Result<bool> {
    for line in config.lines() {
        let line = line?;
        // The first [section]. Lines of a multi-line list also start with "[".
        if line
            .strip_prefix('[')
            .is_some_and(|rest| rest.starts_with(|c: char| c.is_ascii_alphabetic() || c == '_'))
        {
            break;
        }
        if let Some((key, value)) = line.split_once('=') {
            if key.trim() == "key_confirmed" {
                return Ok(value.trim() == "true");
            }
        }
    }
    Ok(false)
}
pub fn local_id_with(engine: &Engine) -> Result<String, String> {
    let mut command = engine.command();
    command.arg("--get-id");
    parse_local_id(&read_command_output(command, Duration::from_secs(8))?)
}
/// The host starts with the dashboard unless this file exists. Not part of the
/// saved devices: an older version that saves those would drop the choice.
fn host_switch(devices: &Path) -> PathBuf {
    devices.with_file_name("host-by-hand")
}
/// Off as well when it can't be told.
pub fn auto_host(devices: &Path) -> bool {
    matches!(host_switch(devices).try_exists(), Ok(false))
}
pub fn set_auto_host(devices: &Path, on: bool) -> Result<(), String> {
    let file = host_switch(devices);
    let result = if on {
        fs::remove_file(&file).or_else(|e| match e.kind() {
            io::ErrorKind::NotFound => Ok(()),
            _ => Err(e),
        })
    } else {
        file.parent()
            .map_or(Ok(()), fs::create_dir_all)
            .and_then(|()| fs::write(&file, ""))
    };
    result.map_err(|e| format!("The choice could not be saved: {e}"))
}
/// A RustDesk that already accepts connections for this user.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum RunningHost {
    /// It shares the profile, and so the ID, of the engine used here.
    Ours,
    /// The separate Flatpak app or, for a source build using that, a native one.
    Other,
}
/// Looks through `/proc` (passed in for tests). RustDesk's helpers (`--tray`, `--cm`)
/// and outgoing sessions (`--connect`) don't count: they don't accept connections.
/// Also gives the process id.
pub fn running_host(proc: &Path, uid: u32, engine: &Engine) -> Option<(RunningHost, u32)> {
    use std::os::unix::fs::MetadataExt;
    let mut found = None;
    for entry in fs::read_dir(proc).ok()?.flatten() {
        let name = entry.file_name();
        let Some(pid) = name.to_str().and_then(|n| n.parse().ok()) else {
            continue;
        };
        if !entry.metadata().is_ok_and(|m| m.uid() == uid) {
            continue;
        }
        let dir = entry.path();
        let Ok(line) = fs::read(dir.join("cmdline")) else {
            continue; // ended meanwhile
        };
        let mut args = line.split(|b| *b == 0).filter(|a| !a.is_empty());
        let program = args.next().unwrap_or_default();
        if program.rsplit(|b| *b == b'/').next() != Some(b"rustdesk")
            || !matches!(args.next(), None | Some(b"--server" | b"--quick_support"))
        {
            continue;
        }
        let flatpak = fs::read_to_string(dir.join("cgroup"))
            .is_ok_and(|c| c.contains(&format!("flatpak-{FLATPAK_APP}-")))
            || fs::read_link(dir.join("exe")).is_ok_and(|exe| exe.starts_with("/app"));
        if flatpak == matches!(engine, Engine::Flatpak(_)) {
            return Some((RunningHost::Ours, pid));
        }
        found = Some((RunningHost::Other, pid));
    }
    found
}
/// The host that is running now, if any.
pub fn current_host() -> Option<(RunningHost, u32)> {
    use std::os::unix::fs::MetadataExt;
    let uid = fs::metadata("/proc/self").ok()?.uid();
    running_host(Path::new("/proc"), uid, &find_engine()?)
}
/// Calls KDE's window manager. A program can't minimize or raise another program's
/// window on Wayland itself.
fn kwin_scripting(args: &[&str]) -> Result<Vec<u8>, String> {
    session_call(
        &["org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting"],
        args,
    )
}
fn session_call(object: &[&str], args: &[&str]) -> Result<Vec<u8>, String> {
    let busctl = find_program("busctl").ok_or("busctl is missing")?;
    let mut all = vec!["--user", "--json=short", "--timeout=2", "call"];
    all.extend(object);
    all.extend(args);
    read_command(&busctl, &all, Duration::from_secs(3))
}
/// Runs a script there and unloads it after `keep`. If this program ends before that, the
/// script stays loaded until logout, so it must stop doing anything by itself.
fn kwin_script(name: &str, script: &str, keep: Duration) -> Result<(), String> {
    use std::os::unix::fs::OpenOptionsExt;
    let stamp = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap_or_default()
        .as_nanos();
    let file = env::var_os("XDG_RUNTIME_DIR")
        .map(PathBuf::from)
        .filter(|p| p.is_absolute())
        .ok_or("XDG_RUNTIME_DIR is missing")?
        .join(format!("{name}-{stamp}.js"));
    let path = file.to_str().ok_or("Unusable XDG_RUNTIME_DIR")?;
    fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(&file)
        .and_then(|mut f| f.write_all(script.as_bytes()))
        .map_err(|e| e.to_string())?;
    let result = kwin_scripting(&["loadScript", "ss", path, name]).and_then(|reply| {
        let reply: serde_json::Value = serde_json::from_slice(&reply).unwrap_or_default();
        reply["data"][0].as_u64().ok_or("KWin refused the script")?;
        // Runs what was loaded and not yet run. Not by that number: KWin gives it out
        // again while an older script still has it.
        kwin_scripting(&["start"])
    });
    // KWin reads the file just after it answered.
    if result.is_ok() {
        thread::sleep(Duration::from_secs(1));
    }
    let _ = fs::remove_file(&file);
    if result.is_ok() {
        thread::sleep(keep);
    }
    let _ = kwin_scripting(&["unloadScript", "s", name]);
    result.map(|_| ())
}
fn hide_script(pid: u32) -> String {
    format!("reyos-remote-hide-{pid}")
}
/// Keeps the window of the host that was just started out of the taskbar, and minimized
/// unless `show`. Without KDE it is a normal window. Not for the window's thread.
pub fn tuck_away_new_host(show: bool) -> Result<(), String> {
    // With Flatpak the host isn't the started process, and takes a moment to appear.
    let start = Instant::now();
    let pid = loop {
        match current_host() {
            Some((RunningHost::Ours, pid)) => break pid,
            _ if start.elapsed() > Duration::from_secs(5) => return Err("No host".into()),
            _ => thread::sleep(Duration::from_millis(50)),
        }
    };
    // Only the first window: later ones are sessions the user opened. RustDesk shows its
    // window again about a second after it appeared.
    let script = r"const until = Date.now() + 20000;
let found = false;
function hide(w) {
    if (found || !w || w.pid !== PID || !w.normalWindow || Date.now() > until) return;
    found = true;
    const settled = Date.now() + 5000;
    const tuck = () => { w.skipTaskbar = w.skipPager = w.skipSwitcher = true; };
    // On X11 the program sets this again itself.
    const tuckAgain = new QTimer();
    tuckAgain.singleShot = true;
    tuckAgain.interval = 150;
    tuckAgain.timeout.connect(tuck);
    w.skipTaskbarChanged.connect(() => {
        if (!w.skipTaskbar && Date.now() < settled) tuckAgain.start();
    });
    tuck();
    if (SHOW) return;
    const again = new QTimer();
    again.singleShot = true;
    again.interval = 150;
    again.timeout.connect(() => { w.minimized = true; });
    w.minimizedChanged.connect(() => {
        if (!w.minimized && Date.now() < settled) again.start();
    });
    w.minimized = true;
}
workspace.windowList().forEach(hide);
workspace.windowAdded.connect(hide);
"
    .replace("PID", &pid.to_string())
    .replace("SHOW", if show { "true" } else { "false" });
    kwin_script(&hide_script(pid), &script, Duration::from_secs(25))
}
/// Does `action` with `w`, the main window of a running host.
fn with_host_window(pid: u32, name: &str, action: &str) -> Result<(), String> {
    // A background host (`--server`) has no window of its own.
    let line = fs::read(format!("/proc/{pid}/cmdline")).map_err(|e| e.to_string())?;
    if line.split(|b| *b == 0).filter(|a| !a.is_empty()).count() > 1 {
        return Err("No window".into());
    }
    // A window that is still to come then stays open.
    kwin_scripting(&["unloadScript", "s", &hide_script(pid)])?;
    // Sessions opened from here can be windows of the same process.
    let script = r"const all = workspace.windowList().filter(w => w.pid === PID && w.normalWindow);
const w = all.find(w => w.caption === 'RustDesk') || all[0];
if (w) { ACTION }
"
    .replace("PID", &pid.to_string())
    .replace("ACTION", action);
    let name = format!("reyos-remote-{name}-{pid}");
    let _ = kwin_scripting(&["unloadScript", "s", &name]); // a second click
    kwin_script(&name, &script, Duration::ZERO)
}
/// Brings the window of a running host to the front. Not for the window's thread.
pub fn show_host(pid: u32) -> Result<(), String> {
    with_host_window(
        pid,
        "show",
        "w.minimized = false; workspace.activeWindow = w;",
    )
}
/// Closes the window of a running host, which ends it. An error if it still runs then.
/// Not for the window's thread.
pub fn stop_host(pid: u32) -> Result<(), String> {
    with_host_window(
        pid,
        "stop",
        "if (w.caption === 'RustDesk') w.closeWindow();",
    )?;
    let start = Instant::now();
    while current_host().is_some_and(|(_, now)| now == pid) {
        if start.elapsed() > Duration::from_secs(4) {
            return Err("The host is still running".into());
        }
        thread::sleep(Duration::from_millis(100));
    }
    Ok(())
}
/// Says that the host still runs: nothing else shows it once the dashboard is gone. If that
/// can't be said, the host's window goes back into the taskbar.
pub fn leave_host_running(app: &str, pid: u32) -> Result<(), String> {
    notify_still_running(app).or_else(|_| {
        with_host_window(
            pid,
            "taskbar",
            "w.skipTaskbar = w.skipPager = w.skipSwitcher = false;",
        )
    })
}
const NOTIFICATIONS: [&str; 3] = [
    "org.freedesktop.Notifications",
    "/org/freedesktop/Notifications",
    "org.freedesktop.Notifications",
];
/// Holds the number of the notification that is shown, until logout.
fn notification_file() -> Option<PathBuf> {
    env::var_os("XDG_RUNTIME_DIR")
        .map(PathBuf::from)
        .filter(|p| p.is_absolute())
        .map(|p| p.join("reyos-remote-notification"))
}
fn notify_still_running(app: &str) -> Result<(), String> {
    dismiss_notification(); // of another dashboard window
    let mut args = vec!["Notify", "susssasa{sv}i", "ReyOS Remote", "0", app];
    args.push("The remote access host is still running");
    args.push("Other devices may still connect to this PC. To stop it, open ReyOS Remote and select “Stop host”.");
    // The last 0: it stays until it is dismissed.
    args.extend(["0", "1", "desktop-entry", "s", app, "0"]);
    let reply = session_call(&NOTIFICATIONS, &args)?;
    let reply: serde_json::Value = serde_json::from_slice(&reply).unwrap_or_default();
    if let (Some(id), Some(file)) = (reply["data"][0].as_u64(), notification_file()) {
        let _ = fs::write(file, id.to_string());
    }
    Ok(())
}
/// Takes the notification away: the dashboard is open and shows the state itself.
pub fn dismiss_notification() {
    let Some(file) = notification_file() else {
        return;
    };
    let id = fs::read_to_string(&file)
        .ok()
        .and_then(|id| id.parse::<u32>().ok());
    if let Some(id) = id {
        let _ = fs::remove_file(&file);
        let _ = session_call(&NOTIFICATIONS, &["CloseNotification", "u", &id.to_string()]);
    }
}
/// Open RustDesk's own UI for incoming permissions and temporary password.
pub fn open_rustdesk() -> Result<Child, String> {
    let engine =
        find_engine().ok_or("Missing engine. Extract the complete ReyOS Remote package.")?;
    engine
        .command()
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|e| e.to_string())
}

pub fn launch(target: &Target, mode: Mode) -> Result<Child, String> {
    let engine =
        find_engine().ok_or("Missing engine. Extract the complete ReyOS Remote package.")?;
    launch_with(&engine, target, mode)
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Mode {
    Desktop,
    Files,
}
pub fn launch_with(engine: &Engine, target: &Target, mode: Mode) -> Result<Child, String> {
    if !target.is_valid() {
        return Err("Invalid connection target".into());
    }
    let verb = match mode {
        Mode::Desktop => "--connect",
        Mode::Files => "--file-transfer",
    };
    engine
        .command()
        .arg(verb)
        .arg(target.value())
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|e| e.to_string())
}
const PERMISSIONS: [&str; 3] = [
    "org.freedesktop.impl.portal.PermissionStore",
    "/org/freedesktop/impl/portal/PermissionStore",
    "org.freedesktop.impl.portal.PermissionStore",
];
fn permission_store(method: &[&str]) -> Result<Vec<u8>, String> {
    let busctl = find_program("busctl").ok_or("busctl is missing")?;
    let mut args = vec!["--user", "--json=short", "--timeout=2", "call"];
    args.extend(PERMISSIONS);
    args.extend(method);
    read_command(&busctl, &args, Duration::from_secs(3))
}
/// Whether the answer to a `Lookup` lets `app` share without asking.
pub fn parse_screen_approval(reply: &[u8], app: &str) -> bool {
    let reply: serde_json::Value = serde_json::from_slice(reply).unwrap_or_default();
    reply["data"][0][app]
        .as_array()
        .is_some_and(|list| list.iter().any(|p| p == "yes"))
}
/// Whether the answer to a `List` has an entry for remote control. None: not an answer.
pub fn lists_remote_desktop(reply: &[u8]) -> Option<bool> {
    let reply: serde_json::Value = serde_json::from_slice(reply).ok()?;
    let ids = reply["data"][0].as_array()?;
    Some(ids.iter().any(|id| id == "remote-desktop"))
}
/// KDE's own list of apps that may share and control the screen without its question
/// (`isAppMegaAuthorized` in xdg-desktop-portal-kde). None when that can't be told: another
/// desktop, no answer, or RustDesk from Flatpak, which KDE knows by its own name.
pub fn screen_approval(app: &str) -> Option<bool> {
    let desktop = env::var("XDG_CURRENT_DESKTOP").unwrap_or_default();
    if !desktop.split(':').any(|d| d == "KDE")
        || matches!(find_engine(), None | Some(Engine::Flatpak(_)))
    {
        return None;
    }
    // Lookup fails when nothing was ever saved; the list tells that from a real failure.
    let saved = permission_store(&["List", "s", "kde-authorized"]).ok()?;
    if !lists_remote_desktop(&saved)? {
        return Some(false);
    }
    let reply = permission_store(&["Lookup", "ss", "kde-authorized", "remote-desktop"]).ok()?;
    Some(parse_screen_approval(&reply, app))
}
/// Changes the entry of `app` only.
pub fn set_screen_approval(app: &str, remember: bool) -> Result<(), String> {
    let table = ["kde-authorized", "remote-desktop"];
    let result = if remember {
        permission_store(&[
            "SetPermission",
            "sbssas",
            table[0],
            "true",
            table[1],
            app,
            "1",
            "yes",
        ])
    } else {
        permission_store(&["DeletePermission", "sss", table[0], table[1], app])
    };
    result
        .map(|_| ())
        .map_err(|e| format!("KDE's setting could not be changed: {e}"))
}
pub fn diagnostics() -> Vec<(String, String)> {
    let session = env::var("XDG_SESSION_TYPE").unwrap_or_else(|_| {
        if env::var_os("WAYLAND_DISPLAY").is_some() {
            "wayland".into()
        } else if env::var_os("DISPLAY").is_some() {
            "x11".into()
        } else {
            "unknown".into()
        }
    });
    let mut result = vec![
        ("Desktop session".into(), session),
        (
            "RustDesk engine".into(),
            find_engine().map_or("Not found", |e| e.label()).into(),
        ),
        (
            "Tailscale CLI".into(),
            find_program("tailscale")
                .map(|_| "Installed".into())
                .unwrap_or("Not found".into()),
        ),
    ];
    for (label, path) in [
        ("PipeWire socket", "pipewire-0"),
        ("Session D-Bus socket", "bus"),
    ] {
        let exists = env::var_os("XDG_RUNTIME_DIR")
            .map(PathBuf::from)
            .is_some_and(|p| p.join(path).exists());
        result.push((
            label.into(),
            if exists { "Detected" } else { "Not detected" }.into(),
        ));
    }
    if !matches!(find_engine(), None | Some(Engine::Flatpak(_))) {
        // The Flathub app brings its own copy.
        let found = [
            "/usr/lib/gstreamer-1.0",
            "/usr/lib64/gstreamer-1.0",
            "/usr/lib/x86_64-linux-gnu/gstreamer-1.0",
        ]
        .iter()
        .any(|dir| Path::new(dir).join("libgstpipewire.so").is_file());
        result.push((
            "Wayland screen sharing plugin".into(),
            if found {
                "Found"
            } else {
                "Missing (gst-plugin-pipewire on ReyOS)"
            }
            .into(),
        ));
    }
    let mut gpu = Vec::new();
    if let Ok(entries) = fs::read_dir("/sys/class/drm") {
        for ent in entries.flatten() {
            let p = ent.path();
            let name = ent.file_name().to_string_lossy().to_string();
            if !name.starts_with("card") || name.contains('-') {
                continue;
            }
            if let Ok(v) = fs::read_to_string(p.join("device/vendor")) {
                let vendor = match v.trim() {
                    "0x10de" => "NVIDIA",
                    "0x1002" => "AMD",
                    "0x8086" => "Intel",
                    _ => "Other",
                };
                gpu.push(format!("{name}: {vendor}"));
            }
        }
    }
    gpu.sort();
    result.push((
        "Graphics adapters".into(),
        if gpu.is_empty() {
            "Not detected".into()
        } else {
            gpu.join(", ")
        },
    ));
    result
}
