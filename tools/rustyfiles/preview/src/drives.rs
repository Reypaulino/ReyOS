//! Drives that are plugged in but not mounted, for the Devices list.
//!
//! The sidebar showed only folders under /run/media/<user>, so a drive
//! appeared only after another program (Dolphin) had mounted it. This lists
//! block devices with a filesystem that nothing has mounted (from `lsblk`),
//! and mounts one through udisks (`udisksctl`, the service Dolphin uses), so
//! the desktop's password prompt appears when the system asks for one.
use std::process::{Command, Stdio};

/// A filesystem on a block device that isn't mounted anywhere.
#[derive(Debug, Clone, PartialEq)]
pub struct Drive {
    /// Device node, e.g. /dev/sda1.
    pub device: String,
    /// The filesystem label, or the size when there is none ("14.5 GB drive").
    pub name: String,
    /// Plugged in through USB or a card reader.
    pub removable: bool,
}

// Filesystems a person browses; swap, encrypted containers, LVM and RAID
// members are left out (Dolphin unlocks those; this preview doesn't).
const BROWSABLE: &[&str] = &[
    "ext2", "ext3", "ext4", "btrfs", "xfs", "f2fs", "vfat", "exfat", "ntfs", "ntfs3", "iso9660",
    "udf", "hfsplus",
];

/// Unmounted drives, from `lsblk`. Empty when lsblk can't run.
pub fn unmounted() -> Vec<Drive> {
    let child = Command::new("lsblk")
        .args([
            "-P",
            "-b",
            "-o",
            "PATH,FSTYPE,LABEL,SIZE,TYPE,MOUNTPOINTS,HOTPLUG",
        ])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn();
    let Ok(mut child) = child else {
        return Vec::new();
    };
    // A hung lsblk (a dying drive) must not stop later scans: give up after 10 s.
    let mut stdout = child.stdout.take();
    let reader = std::thread::spawn(move || {
        let mut text = Vec::new();
        if let Some(out) = stdout.as_mut() {
            let _ = std::io::Read::read_to_end(out, &mut text);
        }
        text
    });
    let deadline = std::time::Instant::now() + std::time::Duration::from_secs(10);
    let status = loop {
        match child.try_wait() {
            Ok(Some(status)) => break Some(status),
            Ok(None) if std::time::Instant::now() < deadline => {
                std::thread::sleep(std::time::Duration::from_millis(20))
            }
            _ => {
                // Neither wait for it nor join the reader: a process stuck in
                // the kernel can't be killed, and waiting would hang here too.
                let _ = child.kill();
                std::thread::spawn(move || child.wait());
                break None;
            }
        }
    };
    match status {
        Some(s) if s.success() => {
            parse(&String::from_utf8_lossy(&reader.join().unwrap_or_default()))
        }
        _ => Vec::new(),
    }
}

/// Parses `lsblk -P -b -o PATH,FSTYPE,LABEL,SIZE,TYPE,MOUNTPOINTS,HOTPLUG`.
pub fn parse(text: &str) -> Vec<Drive> {
    let mut drives = Vec::new();
    for line in text.lines() {
        let fields = pairs(line);
        let get = |key: &str| {
            fields
                .iter()
                .find(|(k, _)| k == key)
                .map(|(_, v)| v.as_str())
                .unwrap_or("")
        };
        let (device, fstype, kind) = (get("PATH"), get("FSTYPE"), get("TYPE"));
        // A record without MOUNTPOINTS is incomplete: never call it unmounted.
        let complete = fields.iter().any(|(k, _)| k == "MOUNTPOINTS");
        if !complete
            || !device.starts_with("/dev/")
            || device.contains("/..")
            || !BROWSABLE.contains(&fstype)
            || !matches!(kind, "part" | "disk" | "rom")
            || !get("MOUNTPOINTS").is_empty()
        {
            continue;
        }
        let label = get("LABEL").replace('\0', "");
        let label = label.trim();
        let name = if label.is_empty() {
            format!("{} drive", size_text(get("SIZE").parse().unwrap_or(0)))
        } else {
            label.to_string()
        };
        drives.push(Drive {
            device: device.to_string(),
            name,
            removable: get("HOTPLUG") == "1",
        });
    }
    drives
}

// KEY="value" pairs; lsblk writes unusual bytes as \xNN.
fn pairs(line: &str) -> Vec<(String, String)> {
    let mut out = Vec::new();
    let mut rest = line.trim();
    while let Some(eq) = rest.find("=\"") {
        let key = rest[..eq].trim().to_string();
        let after = &rest[eq + 2..];
        let Some(end) = after.find('"') else { break };
        out.push((key, unescape(&after[..end])));
        rest = &after[end + 1..];
    }
    out
}

fn unescape(value: &str) -> String {
    let bytes = value.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'\\' && i + 3 < bytes.len() && bytes[i + 1] == b'x' {
            let digits = &bytes[i + 2..i + 4];
            let hex = digits
                .iter()
                .all(u8::is_ascii_hexdigit)
                .then(|| std::str::from_utf8(digits).ok())
                .flatten();
            if let Some(b) = hex.and_then(|h| u8::from_str_radix(h, 16).ok()) {
                out.push(b);
                i += 4;
                continue;
            }
        }
        out.push(bytes[i]);
        i += 1;
    }
    String::from_utf8_lossy(&out).into_owned()
}

fn size_text(bytes: u64) -> String {
    const GB: f64 = 1_000_000_000.0;
    let b = bytes as f64;
    if b >= 1000.0 * GB {
        format!("{:.1} TB", b / (1000.0 * GB))
    } else if b >= GB {
        format!("{:.1} GB", b / GB)
    } else {
        format!("{} MB", (b / 1_000_000.0).round() as u64)
    }
}

/// Mounts `device` with udisks. Ok(mount folder) or Err(reason for the status line).
/// Blocks (it may wait for the password prompt): call it off the UI thread.
pub fn mount(device: &str) -> Result<String, String> {
    if !device.starts_with("/dev/") {
        return Err("Not a drive".into());
    }
    let out = Command::new("udisksctl")
        .args(["mount", "-b", device])
        .stdin(Stdio::null())
        .output()
        .map_err(|e| format!("Cannot run udisksctl: {e}"))?;
    let stdout = String::from_utf8_lossy(&out.stdout);
    if out.status.success() {
        if let Some(path) = mounted_at(&stdout) {
            return Ok(path);
        }
        return Err("The drive was mounted, but udisks didn't say where".into());
    }
    let err = String::from_utf8_lossy(&out.stderr);
    let reason = err
        .lines()
        .map(str::trim)
        .find(|l| !l.is_empty())
        .unwrap_or("udisks refused");
    Err(format!("Cannot open the drive: {reason}"))
}

/// The folder in udisksctl's "Mounted /dev/sda1 at /run/media/u/USB". Older
/// udisks versions end the line with a period: it is dropped only when the
/// folder without it exists and the folder with it doesn't (a name may end in ".").
pub fn mounted_at(stdout: &str) -> Option<String> {
    let line = stdout.lines().find(|l| l.starts_with("Mounted "))?;
    let path = line.split_once(" at ")?.1.trim_end_matches(['\r', '\n']);
    if !path.starts_with('/') {
        return None;
    }
    if let Some(short) = path.strip_suffix('.')
        && !std::path::Path::new(path).exists()
        && std::path::Path::new(short).is_dir()
    {
        return Some(short.to_string());
    }
    Some(path.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    const SAMPLE: &str = r#"PATH="/dev/sda" FSTYPE="" LABEL="" SIZE="15518924800" TYPE="disk" MOUNTPOINTS="" HOTPLUG="1"
PATH="/dev/sda1" FSTYPE="exfat" LABEL="VENTOY" SIZE="15482224640" TYPE="part" MOUNTPOINTS="" HOTPLUG="1"
PATH="/dev/sda2" FSTYPE="vfat" LABEL="" SIZE="33554432" TYPE="part" MOUNTPOINTS="" HOTPLUG="1"
PATH="/dev/mmcblk0p1" FSTYPE="ext4" LABEL="ReyGames" SIZE="63864569856" TYPE="part" MOUNTPOINTS="/run/media/u/ReyGames" HOTPLUG="1"
PATH="/dev/zram0" FSTYPE="swap" LABEL="zram0" SIZE="4294967296" TYPE="disk" MOUNTPOINTS="[SWAP]" HOTPLUG="0"
PATH="/dev/nvme0n1p1" FSTYPE="ext4" LABEL="" SIZE="61203283968" TYPE="part" MOUNTPOINTS="/" HOTPLUG="0"
PATH="/dev/nvme0n1p2" FSTYPE="ext4" LABEL="My\x20Files" SIZE="193596817408" TYPE="part" MOUNTPOINTS="" HOTPLUG="0"
PATH="/dev/nvme0n1p4" FSTYPE="crypto_LUKS" LABEL="" SIZE="1000" TYPE="part" MOUNTPOINTS="" HOTPLUG="0"
PATH="/dev/loop0" FSTYPE="squashfs" LABEL="" SIZE="1000" TYPE="loop" MOUNTPOINTS="" HOTPLUG="0""#;

    #[test]
    fn lists_only_unmounted_browsable_filesystems() {
        let d = parse(SAMPLE);
        let devices: Vec<_> = d.iter().map(|d| d.device.as_str()).collect();
        assert_eq!(devices, ["/dev/sda1", "/dev/sda2", "/dev/nvme0n1p2"]);
        assert_eq!(d[0].name, "VENTOY");
        assert!(d[0].removable);
        assert_eq!(d[1].name, "34 MB drive");
        assert_eq!(d[2].name, "My Files");
        assert!(!d[2].removable);
    }

    #[test]
    fn reads_udisksctl_output() {
        assert_eq!(
            mounted_at("Mounted /dev/sda1 at /run/media/u/VENTOY\n").as_deref(),
            Some("/run/media/u/VENTOY")
        );
        // A trailing period stays unless only the folder without it exists.
        assert_eq!(
            mounted_at("Mounted /dev/sda1 at /nonexistent/My Disk.\n").as_deref(),
            Some("/nonexistent/My Disk.")
        );
        assert_eq!(
            mounted_at("Mounted /dev/sda1 at /tmp.\n").as_deref(),
            Some("/tmp")
        );
        assert_eq!(mounted_at("Error mounting\n"), None);
    }

    #[test]
    fn strict_escapes_and_incomplete_records() {
        let d = parse(
            "PATH=\"/dev/sdb1\" FSTYPE=\"vfat\" LABEL=\"a\\x+1\\x22b\\x00\" SIZE=\"1\" TYPE=\"part\" MOUNTPOINTS=\"\" HOTPLUG=\"1\"\n\
             PATH=\"/dev/sdc1\" FSTYPE=\"vfat\" LABEL=\"\" SIZE=\"1\" TYPE=\"part\" HOTPLUG=\"1\"\n\
             PATH=\"/dev/../tmp/x\" FSTYPE=\"vfat\" LABEL=\"\" SIZE=\"1\" TYPE=\"part\" MOUNTPOINTS=\"\" HOTPLUG=\"1\"",
        );
        assert_eq!(d.len(), 1);
        assert_eq!(d[0].name, "a\\x+1\"b");
    }

    #[test]
    fn refuses_non_devices() {
        assert!(mount("sda1").is_err());
    }

    #[test]
    fn sizes() {
        assert_eq!(size_text(15_518_924_800), "15.5 GB");
        assert_eq!(size_text(2_000_000_000_000), "2.0 TB");
    }
}
