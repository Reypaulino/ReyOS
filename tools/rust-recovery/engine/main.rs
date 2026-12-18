#![forbid(unsafe_code)]

use std::fs;
use std::io::{self, Write};
use std::os::unix::fs::FileTypeExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

type Result<T> = std::result::Result<T, String>;
const MIB: u64 = 1024 * 1024;
const LINUX: &str = "0fc63daf-8483-4772-8e79-3d69d8477de4";
const ROOT_X64: &str = "4f68bce3-e8cd-4db1-96e7-fbcaf984b709";

fn err<T>(s: &str) -> Result<T> { Err(s.into()) }
fn read(p: impl AsRef<Path>) -> Result<String> {
    fs::read_to_string(p).map_err(|e| e.to_string())
}
fn trim(p: impl AsRef<Path>) -> Result<String> { Ok(read(p)?.trim().into()) }
fn command(bin: &str) -> Command {
    let mut cmd = Command::new(format!("/usr/bin/{bin}"));
    cmd.env_clear().env("PATH", "/usr/bin").env("LC_ALL", "C");
    cmd
}
fn output(bin: &str, args: &[&str]) -> Result<String> {
    let out = command(bin).args(args).output().map_err(|e| e.to_string())?;
    if !out.status.success() {
        return Err(format!("{bin} failed; no further operation: {}", String::from_utf8_lossy(&out.stderr).trim()));
    }
    String::from_utf8(out.stdout).map_err(|e| e.to_string())
}
fn status(bin: &str, args: &[&str]) -> Result<i32> {
    command(bin).args(args).status().map_err(|e| e.to_string())?
        .code().ok_or_else(|| format!("{bin} interrupted"))
}
fn number(s: &str) -> Result<u64> { s.trim().parse::<u64>().map_err(|_| "invalid geometry".into()) }
fn path_str(p: &Path) -> Result<&str> { p.to_str().ok_or_else(|| "invalid device path".into()) }
fn guid(s: &str) -> bool {
    s.len() == 36 && s.bytes().enumerate().all(|(i,b)| {
        if matches!(i,8|13|18|23) { b == b'-' } else { b.is_ascii_hexdigit() }
    })
}

// Only the dedicated RAM initramfs may run write-capable operations.
fn ram_session() -> Result<()> {
    if !read("/proc/cmdline")?.split_whitespace().any(|x| x == "reyos.recovery=1") {
        return err("Not the dedicated ReyOS recovery boot.");
    }
    if !read("/proc/self/status")?.lines().any(|x| x.starts_with("Uid:") && x.split_whitespace().nth(1) == Some("0")) {
        return err("Recovery must run as root inside its boot image.");
    }
    let mounts = read("/proc/self/mountinfo")?;
    let root_is_ram = mounts.lines().any(|x| {
        let Some((left,right)) = x.split_once(" - ") else { return false; };
        left.split_whitespace().nth(4) == Some("/") &&
            matches!(right.split_whitespace().next(), Some("rootfs" | "ramfs" | "tmpfs"))
    });
    if !root_is_ram { return err("Root is not RAM-only; refusing disk operations."); }
    Ok(())
}

#[derive(Debug, Clone, PartialEq, Eq)]
struct Target {
    dev: PathBuf,
    disk: PathBuf,
    id: String,
    disk_id: String,
    partuuid: String,
    uuid: String,
    part_type: String,
    number: u64,
    start: u64, // sysfs 512-byte sectors; resizing allows 512 logical sectors only
    sectors: u64,
}

fn device(id: &str) -> Result<PathBuf> {
    if id.split(':').count() != 2 || !id.split(':').all(|p| !p.is_empty() && p.bytes().all(|x| x.is_ascii_digit())) {
        return err("Invalid device identity.");
    }
    let p = fs::canonicalize(format!("/dev/block/{id}")).map_err(|e| e.to_string())?;
    if !p.starts_with("/dev") || !fs::metadata(&p).map_err(|e| e.to_string())?.file_type().is_block_device() {
        return err("Not a block device.");
    }
    Ok(p)
}
fn probe(dev: &Path) -> Result<String> {
    output("blkid", &["-p", "-o", "export", path_str(dev)?])
}
fn field<'a>(text: &'a str, key: &str) -> Result<&'a str> {
    let mut values = text.lines().filter_map(|line| line.split_once('='))
        .filter(|(k,_)| *k == key).map(|(_,v)| v);
    let value = values.next().ok_or_else(|| format!("Missing {key}"))?;
    if values.next().is_some() { return err("Ambiguous metadata."); }
    Ok(value)
}
fn target(id: &str) -> Result<Target> {
    let sys = fs::canonicalize(format!("/sys/dev/block/{id}")).map_err(|e| e.to_string())?;
    let parent = sys.parent().ok_or("No physical parent")?;
    if !sys.join("partition").is_file() || parent.join("partition").exists() ||
        trim(parent.join("removable"))? != "0" || trim(parent.join("ro"))? != "0" ||
        trim(sys.join("ro"))? != "0" {
        return err("Only writable partitions on non-removable physical disks are supported.");
    }
    // No device-mapper, loop, virtual or RAID parent.
    if parent.to_string_lossy().contains("/virtual/") || !parent.join("device").exists() {
        return err("Stacked/virtual disks are unsupported.");
    }
    let disk_id = trim(parent.join("dev"))?;
    let disk = device(&disk_id)?;
    let dev = device(id)?;
    let p = probe(&dev)?;
    let part_type = field(&p,"PART_ENTRY_TYPE")?.to_ascii_lowercase();
    let partuuid = field(&p,"PART_ENTRY_UUID")?.to_ascii_lowercase();
    let uuid = field(&p,"UUID")?.to_ascii_lowercase();
    if field(&p,"TYPE")? != "ext4" || field(&p,"PART_ENTRY_SCHEME")? != "gpt" ||
        !matches!(part_type.as_str(), LINUX | ROOT_X64) || !guid(&partuuid) || !guid(&uuid) {
        return err("Only ordinary GPT ext4 Linux filesystem partitions are supported.");
    }
    let n = number(&trim(sys.join("partition"))?)?;
    if number(field(&p,"PART_ENTRY_NUMBER")?)? != n { return err("Partition number mismatch."); }
    Ok(Target{dev,disk,id:id.into(),disk_id,partuuid,uuid,part_type,number:n,
        start:number(&trim(sys.join("start"))?)?, sectors:number(&trim(sys.join("size"))?)?})
}

fn idle(t: &Target) -> Result<()> {
    ram_session()?;
    if &target(&t.id)? != t { return err("Target identity or capacity changed. Rescan."); }
    if read("/proc/swaps")?.lines().count() != 1 { return err("Swap active or unknown; refusing writes."); }
    let disk_sys = fs::canonicalize(format!("/sys/dev/block/{}",t.disk_id)).map_err(|e| e.to_string())?;
    let mut devices = vec![(disk_sys.clone(),t.disk_id.clone())];
    for x in fs::read_dir(&disk_sys).map_err(|e| e.to_string())? {
        let p = x.map_err(|e| e.to_string())?.path();
        if p.join("partition").is_file() { devices.push((p.clone(),trim(p.join("dev"))?)); }
    }
    let mounts = read("/proc/self/mountinfo")?;
    for (p,id) in devices {
        if mounts.lines().any(|l| l.split_whitespace().nth(2) == Some(id.as_str())) ||
            fs::read_dir(p.join("holders")).map_err(|e| e.to_string())?.next().is_some() {
            return err("Disk or a sibling partition is mounted or has an active holder.");
        }
    }
    Ok(())
}

// sfdisk's dump is also the backup. Parse only simple GPT, 512-byte logical
// sectors; retain the complete dump and compare the post-write table.
#[derive(Debug, Clone, PartialEq, Eq)]
struct Part {
    dev: String, start: u64, size: u64, uuid: String, kind: String,
    // Everything after size (type, uuid, name, attrs) verbatim, so a changed
    // name or attribute fails post-write verification too.
    meta: String,
}
#[derive(Debug, Clone, PartialEq, Eq)]
struct Table { first: u64, last: u64, disk_uuid: String, parts: Vec<Part> }
fn property<'a>(line: &'a str, key: &str) -> Result<&'a str> {
    // Geometry/type/UUID precede optional quoted name and attrs in sfdisk dump.
    let value = line.split(',').filter_map(|x| x.trim().split_once('='))
        .find(|(k,_)| k.trim() == key).map(|(_,v)| v.trim())
        .ok_or_else(|| format!("Missing {key} in partition table"))?;
    Ok(value)
}
fn parse_table(dump: &str) -> Result<Table> {
    let header = |key: &str| -> Result<&str> {
        dump.lines().find_map(|l| l.strip_prefix(key)).map(str::trim)
            .ok_or_else(|| format!("Missing {key}"))
    };
    if header("label:")? != "gpt" || header("unit:")? != "sectors" || header("sector-size:")? != "512" {
        return err("Only standard GPT disks with 512-byte logical sectors support preview resize.");
    }
    let disk_uuid = header("label-id:")?.to_ascii_lowercase();
    if !guid(&disk_uuid) { return err("Invalid disk GUID."); }
    let last = number(header("last-lba:")?)?;
    let first = number(header("first-lba:")?)?;
    let mut parts = Vec::new();
    for line in dump.lines().filter(|l| l.starts_with("/dev/")) {
        let (dev, p) = line.split_once(" : ").ok_or("Invalid partition table row")?;
        let uuid = property(p,"uuid")?.to_ascii_lowercase();
        if !guid(&uuid) || parts.iter().any(|x: &Part| x.uuid == uuid || x.dev == dev.trim()) { return err("Duplicate or invalid partition identity."); }
        let start = number(property(p,"start")?)?;
        let size = number(property(p,"size")?)?;
        let end = start.checked_add(size).ok_or("Geometry overflow")?;
        if size == 0 || start < first || end.saturating_sub(1) > last { return err("Partition outside usable disk area."); }
        let kind = property(p,"type")?.to_ascii_lowercase();
        if !guid(&kind) { return err("Invalid partition type."); }
        let meta = p.split_once("size=").and_then(|(_,r)| r.split_once(','))
            .map(|(_,m)| m.trim().to_owned()).ok_or("Missing partition metadata")?;
        parts.push(Part {dev:dev.trim().into(),start,size,uuid,kind,meta});
    }
    parts.sort_by_key(|p| p.start);
    if parts.is_empty() || parts.windows(2).any(|w| w[0].start + w[0].size > w[1].start) {
        return err("Overlapping or empty partition table.");
    }
    Ok(Table{first,last,disk_uuid,parts})
}
fn range(table: &Table, t: &Target) -> Result<u64> {
    let i = table.parts.iter().position(|p| p.uuid == t.partuuid && Path::new(&p.dev) == t.dev.as_path())
        .ok_or("Selected partition not in GPT dump")?;
    let p = &table.parts[i];
    if p.start != t.start || p.size != t.sectors || p.kind != t.part_type { return err("Kernel and GPT geometry disagree."); }
    let end = match table.parts.get(i+1) { Some(next) => next.start, None => table.last.checked_add(1).ok_or("Overflow")? };
    Ok(end - p.start)
}
fn requested_size(mib: u64, max: u64) -> Result<u64> {
    let n = mib.checked_mul(MIB / 512).ok_or("Size overflow")?;
    if mib < 512 || n > max { return err("Size outside supported range (minimum 512 MiB; no moving partition starts)."); }
    Ok(n)
}
fn fs_used_bytes(t: &Target) -> Result<u64> {
    let h = output("dumpe2fs", &["-h",path_str(&t.dev)?])?;
    let num = |key: &str| { number(h.lines().find_map(|x| x.strip_prefix(key)).ok_or("Missing ext4 geometry")?) };
    let used = num("Block count:")?.checked_sub(num("Free blocks:")?).ok_or("Inconsistent ext4 geometry")?;
    used.checked_mul(num("Block size:")?).ok_or_else(|| "Filesystem size overflow".into())
}
#[cfg_attr(not(feature = "experimental-writes"), allow(dead_code))]
fn fs_bytes(t: &Target) -> Result<u64> {
    let h = output("dumpe2fs", &["-h",path_str(&t.dev)?])?;
    let num = |key: &str| { number(h.lines().find_map(|x| x.strip_prefix(key)).ok_or("Missing ext4 geometry")?) };
    num("Block count:")?.checked_mul(num("Block size:")?).ok_or_else(|| "Filesystem size overflow".into())
}
fn check(t: &Target, repair: bool) -> Result<()> {
    idle(t)?;
    if repair && cfg!(not(feature = "experimental-writes")) {
        return err("This recovery image cannot write to disks.");
    }
    let code = status("e2fsck", &[if repair {"-p"} else {"-n"},"-f",path_str(&t.dev)?])?;
    if code == 0 || (repair && code == 1) { Ok(()) } else {
        Err(format!("Filesystem check exit {code}; stopped. Do not assume the disk is repaired."))
    }
}

fn edit_table(t: &Target, old: &str, new_sectors: u64, dry: bool) -> Result<()> {
    idle(t)?;
    if output("sfdisk", &["--dump",path_str(&t.disk)?])? != old { return err("GPT changed during the operation."); }
    if !dry && cfg!(not(feature = "experimental-writes")) {
        return err("This recovery image cannot write to disks.");
    }
    let mut cmd = command("sfdisk");
    cmd.arg("--lock=yes");
    if dry || cfg!(not(feature = "experimental-writes")) { cmd.arg("--no-act"); }
    cmd.args(["-N",&t.number.to_string(),path_str(&t.disk)?]).stdin(Stdio::piped());
    let mut child = cmd.spawn().map_err(|e| e.to_string())?;
    // -N changes one existing partition; explicit old start and new size.
    let line = format!("start={}, size={}\n",t.start,new_sectors);
    let written = child.stdin.take().ok_or("Missing stdin")?.write_all(line.as_bytes());
    let result = child.wait().map_err(|e| e.to_string())?;
    written.map_err(|e| e.to_string())?;
    if !result.success() { return err("Partition tool refused or failed; inspect before attempting anything further."); }
    Ok(())
}

fn resize(t: &Target) -> Result<()> {
    idle(t)?;
    let disk = path_str(&t.disk)?;
    let dump = output("sfdisk", &["--dump",disk])?;
    let table = parse_table(&dump)?;
    let max = range(&table,t)?;
    output("sfdisk", &["--verify",disk])?;
    println!("Current size: {} MiB. Maximum without moving its start: {} MiB.",t.sectors/2048,max/2048);
    println!("Shrinking only frees space AFTER this partition. No partition will be moved.");
    let mib = number(&ask("New partition size (MiB; blank cancels): ")?)?;
    let new_sectors = requested_size(mib,max)?;
    if new_sectors == t.sectors { return err("Size is unchanged."); }
    check(t,false)?;
    // Data already in the filesystem can't fit in less space: refuse an
    // obviously impossible shrink before calling the preview feasible.
    let used = fs_used_bytes(t)?;
    if new_sectors < t.sectors &&
        new_sectors.checked_mul(512).ok_or("Size overflow")? < used.saturating_add(used / 10).saturating_add(64*MIB) {
        return err("Too small: the filesystem holds more data than fits (keep at least 10% + 64 MiB spare).");
    }
    edit_table(t,&dump,new_sectors,true)?;
    println!("PREVIEW: {} UUID={} {} -> {} MiB. Partition geometry dry run succeeded; the filesystem's exact minimum is only checked by the shrink itself.",t.dev.display(),t.partuuid,t.sectors/2048,mib);
    #[cfg(not(feature = "experimental-writes"))]
    { err("Resize preview only. This recovery image cannot write to disks.") }
    #[cfg(feature = "experimental-writes")]
    { writer::resize(t, &dump, &table, new_sectors) }
}

// Everything that writes to a disk. Compiled only into a separately built
// test image (cargo --features experimental-writes) for disposable VMs.
#[cfg(feature = "experimental-writes")]
mod writer {
    use super::*;
    const WRITE_MARKER: &str = "/run/reyos-recovery-write-in-progress";
    fn begin_write() -> Result<()> {
        fs::OpenOptions::new().write(true).create_new(true).open(WRITE_MARKER)
            .map_err(|e| format!("A previous write did not finish; stop: {e}"))?;
        Ok(())
    }
    fn end_write() -> Result<()> {
        fs::remove_file(WRITE_MARKER).map_err(|e| e.to_string())
    }
    fn write_enabled() -> Result<bool> {
        if Path::new(WRITE_MARKER).exists() { return Ok(false); }
        Ok(read("/proc/cmdline")?.split_whitespace().any(|x| x == "reyos.recovery_writes=1"))
    }
    fn confirm(uuid: &str) -> Result<bool> {
        println!("Independent backup required. Power loss can cause data loss. Connect AC power.");
        println!("Target PARTUUID: {uuid}");
        Ok(ask("Type the full PARTUUID to confirm your backup and proceed, or Enter to cancel: ")? == uuid)
    }
    pub(super) fn repair(t: &Target) -> Result<()> {
        if !write_enabled()? { return err("Repair writes disabled in this test image."); }
        if !confirm(&t.partuuid)? { return err("Cancelled."); }
        begin_write()?;
        check(t,true)?;
        check(t,false)?;
        end_write()
    }
    pub(super) fn resize(t: &Target, dump: &str, table: &Table, new_sectors: u64) -> Result<()> {
        let disk = path_str(&t.disk)?;
        if !write_enabled()? {
            return err("Resize preview only. Disk writes require reyos.recovery_writes=1 in this test image.");
        }
        if !confirm(&t.partuuid)? { return err("Cancelled."); }
        // Partition table backup in RAM (diagnostic only; does not survive power loss).
        fs::write("/run/reyos-recovery-gpt-before.txt",dump).map_err(|e| e.to_string())?;
        begin_write()?;
        check(t,true)?;
        let new_bytes = new_sectors.checked_mul(512).ok_or("Size overflow")?;
        if new_sectors < t.sectors {
            // Shrink filesystem first and verify actual geometry before GPT write.
            let fs_target = (new_bytes - 8*MIB)/MIB;
            if status("resize2fs",&[path_str(&t.dev)?,&format!("{fs_target}M")])? != 0 {
                return err("Filesystem shrink failed; partition table unchanged. Inspect filesystem.");
            }
            check(t,false)?;
            if fs_bytes(t)? > new_bytes { return err("Filesystem still larger than requested partition; GPT unchanged."); }
        }
        edit_table(t,dump,new_sectors,false)?;
        let new_table = parse_table(&output("sfdisk",&["--dump",disk])?)?;
        if expected_after(table,&t.partuuid,new_sectors)? != new_table {
            return err("Unexpected GPT after edit. Stop and use recovery backup.");
        }
        let mut new_target = t.clone();
        new_target.sectors = new_sectors;
        idle(&new_target)?;
        if fs_bytes(&new_target)? > new_bytes { return err("Filesystem larger than current partition; stop."); }
        // Fill new geometry; if this fails, do not try to roll back blindly.
        if status("resize2fs",&[path_str(&t.dev)?])? != 0 { return err("Partition resized but filesystem expansion failed; stop and inspect."); }
        check(&new_target,false)?;
        end_write()?;
        println!("Resize completed and ext4 check passed. Verify files after reboot.");
        Ok(())
    }
}

/// The table expected after resizing one partition: identical in every
/// field (names, attributes, types, UUIDs, other partitions) except its size.
#[cfg_attr(not(feature = "experimental-writes"), allow(dead_code))]
fn expected_after(table: &Table, partuuid: &str, new_sectors: u64) -> Result<Table> {
    let mut expected = table.clone();
    expected.parts.iter_mut().find(|p| p.uuid == partuuid).ok_or("Missing selected partition")?.size = new_sectors;
    Ok(expected)
}
fn ask(prompt: &str) -> Result<String> {
    print!("{prompt}");
    io::stdout().flush().map_err(|e| e.to_string())?;
    let mut line = String::new();
    if io::stdin().read_line(&mut line).map_err(|e| e.to_string())? == 0 { return err("No interactive input."); }
    Ok(line.trim().into())
}
fn candidates() -> Result<Vec<Target>> {
    let mut v = Vec::new();
    let mut ids = fs::read_dir("/sys/dev/block").map_err(|e| e.to_string())?
        .filter_map(|x| x.ok()).map(|x| x.file_name().to_string_lossy().into_owned()).collect::<Vec<_>>();
    ids.sort();
    for id in ids {
        if let Ok(t) = target(&id) { v.push(t); }
    }
    Ok(v)
}
fn menu() -> Result<()> {
    ram_session()?;
    loop {
        println!("\n=== ReyOS Recovery (RAM only) ===");
        println!("1  Show all disks and filesystems\n2  Check ext4 (read only)\n3  Repair ext4 ({})\n4  Resize ext4 partition (preview only{})\n5  Restart into ReyOS",
            if cfg!(feature = "experimental-writes") { "test image" } else { "not in this image" },
            if cfg!(feature = "experimental-writes") { "; test image can write" } else { "" });
        let choice = ask("Select a number: ")?;
        if choice == "5" { return Ok(()); }
        if choice == "1" {
            let _ = status("lsblk",&["-o","NAME,SIZE,TYPE,FSTYPE,PARTUUID,MOUNTPOINTS"]);
            continue;
        }
        if !matches!(choice.as_str(),"2"|"3"|"4") { continue; }
        let list = candidates()?;
        if list.is_empty() { println!("No supported ext4 partitions found."); continue; }
        for (i,t) in list.iter().enumerate() {
            println!("{}: {} ({} MiB) UUID={}",i+1,t.dev.display(),t.sectors/2048,t.partuuid);
        }
        let selection = ask("Choose partition number (Enter cancels): ")?;
        let Some(t) = selection.parse::<usize>().ok().and_then(|n| n.checked_sub(1)).and_then(|i| list.get(i)) else { continue; };
        let result = match choice.as_str() {
            "2" => check(t,false),
            #[cfg(feature = "experimental-writes")]
            "3" => writer::repair(t),
            #[cfg(not(feature = "experimental-writes"))]
            "3" => err("This recovery image cannot write to disks; use an external recovery USB to repair."),
            "4" => resize(t),
            _ => unreachable!(),
        };
        match result { Ok(()) => println!("Operation completed."), Err(e) => println!("Stopped: {e}") }
    }
}
fn main() {
    if let Err(e) = menu() { eprintln!("Recovery stopped: {e}"); std::process::exit(1); }
}

#[cfg(test)]
mod tests {
    use super::*;
    const DUMP: &str = "label: gpt\nlabel-id: dddddddd-dddd-dddd-dddd-dddddddddddd\nunit: sectors\nfirst-lba: 34\nlast-lba: 10000000\nsector-size: 512\n/dev/sda1 : start= 2048, size= 2097152, type=0fc63daf-8483-4772-8e79-3d69d8477de4, uuid=aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa\n/dev/sda2 : start= 4194304, size= 2097152, type=0fc63daf-8483-4772-8e79-3d69d8477de4, uuid=bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb\n";
    fn sample() -> Target { Target {dev:"/dev/sda1".into(),disk:"/dev/sda".into(),id:"8:1".into(),disk_id:"8:0".into(),partuuid:"aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa".into(),uuid:"cccccccc-cccc-cccc-cccc-cccccccccccc".into(),part_type:LINUX.into(),number:1,start:2048,sectors:2097152} }
    #[test] fn geometry() { let t=parse_table(DUMP).unwrap(); assert_eq!(range(&t,&sample()).unwrap(),4194304-2048); assert!(requested_size(3000,range(&t,&sample()).unwrap()).is_err()); assert_eq!(requested_size(512,2097152).unwrap(),1048576); }
    #[test] fn refuse_overlap_and_non_gpt() { assert!(parse_table(&DUMP.replace("4194304","2097152")).is_err()); assert!(parse_table(&DUMP.replace("gpt","dos")).is_err()); assert!(parse_table(&DUMP.replace("sector-size: 512","sector-size: 4096")).is_err()); }
    #[test] fn gpt_names_and_attrs_are_verified() {
        let named = DUMP.replace("uuid=bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb", "uuid=bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb, name=\"data, two\", attrs=\"RequiredPartition\"");
        let before = parse_table(&named).unwrap();
        let resized = named.replace("size= 2097152, type=0fc63daf-8483-4772-8e79-3d69d8477de4, uuid=aaaa", "size= 1048576, type=0fc63daf-8483-4772-8e79-3d69d8477de4, uuid=aaaa");
        let want = expected_after(&before, "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", 1048576).unwrap();
        assert_eq!(want, parse_table(&resized).unwrap());
        assert_ne!(want, parse_table(&resized.replace("RequiredPartition", "LegacyBIOSBootable")).unwrap());
        assert_ne!(want, parse_table(&resized.replace("data, two", "data")).unwrap());
    }
    #[test] fn identity_and_bounds() { let t=parse_table(DUMP).unwrap(); let mut s=sample(); s.start+=1; assert!(range(&t,&s).is_err()); assert!(requested_size(u64::MAX,u64::MAX).is_err()); assert!(requested_size(1,u64::MAX).is_err()); }
}
