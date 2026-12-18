// Only add a verified ReyOS entry to the end of the existing order. No
// deletion, BootNext, Secure Boot enrollment, file copy or partition writes.
use crate::{command, invalid, quote};
use std::collections::BTreeMap;
use std::fs;
use std::io::{self, Read};
use std::os::unix::fs::FileTypeExt;
use std::path::{Path, PathBuf};

const TOOL: &str = "/usr/bin/efibootmgr";
const LOADER: &str = r"\EFI\BOOT\BOOTX64.EFI";
const ESP_TYPE: &str = "c12a7328-f81f-11d2-ba4b-00a0c93ec93b";

#[derive(Debug)]
struct Target {
    disk: String,
    partition: u32,
    uuid: String,
}

#[derive(Debug)]
struct Entry {
    active: bool,
    body: String,
}

#[derive(Debug)]
struct State {
    order: Vec<u16>,
    entries: BTreeMap<u16, Entry>,
}

fn guid(text: &str) -> bool {
    text.len() == 36
        && text.bytes().enumerate().all(|(i, b)| {
            if [8, 13, 18, 23].contains(&i) {
                b == b'-'
            } else {
                b.is_ascii_hexdigit()
            }
        })
}

fn parse_id(text: &str) -> io::Result<u16> {
    if text.len() != 4 || !text.bytes().all(|b| b.is_ascii_hexdigit()) {
        return Err(invalid("invalid firmware entry ID"));
    }
    u16::from_str_radix(text, 16).map_err(|_| invalid("invalid firmware entry ID"))
}

fn parse_state(text: &str) -> io::Result<State> {
    let mut found_order = None;
    let mut explicit_no_order = false;
    let mut entries = BTreeMap::new();
    for line in text.lines() {
        if line.starts_with("No BootOrder is set") {
            explicit_no_order = true;
        } else if let Some(raw) = line.strip_prefix("BootOrder:") {
            if found_order.is_some() {
                return Err(invalid("ambiguous firmware boot order"));
            }
            let raw = raw.trim();
            let order = if raw.is_empty() {
                vec![]
            } else {
                raw.split(',')
                    .map(|s| parse_id(s.trim()))
                    .collect::<io::Result<Vec<_>>>()?
            };
            found_order = Some(order);
        } else if let Some(raw) = line.strip_prefix("Boot") {
            let Some(id) = raw
                .get(..4)
                .filter(|id| id.bytes().all(|b| b.is_ascii_hexdigit()))
            else {
                continue;
            };
            let rest = &raw[4..];
            if !rest.starts_with('*') && !rest.starts_with(' ') && !rest.starts_with('\t') {
                continue;
            }
            let active = rest.starts_with('*');
            // ASCII whitespace only: a non-breaking space can be part of a name.
            let body = rest
                .trim_start_matches('*')
                .trim_matches(|c: char| c.is_ascii_whitespace())
                .to_owned();
            if entries
                .insert(parse_id(id)?, Entry { active, body })
                .is_some()
            {
                return Err(invalid("ambiguous firmware entries"));
            }
        }
    }
    // Accept an explicit firmware report of no order; never guess from
    // empty/unrecognized output.
    let order = match found_order {
        Some(order) => order,
        None if explicit_no_order => vec![],
        None => return Err(invalid("firmware BootOrder unavailable")),
    };
    Ok(State { order, entries })
}

fn matches_target(entry: &Entry, target: &Target) -> bool {
    if !entry.active {
        return false;
    }
    let body = entry.body.as_str();
    // efibootmgr usually separates label/device path with a tab; older
    // versions use spaces. Only match the exact label and GPT identity.
    let (label, path) = match body.split_once('\t') {
        Some(parts) => parts,
        None => match body.find(" HD(") {
            Some(i) => (&body[..i], &body[i + 1..]),
            None => return false,
        },
    };
    // Exact label; only ASCII spaces around it are ignored.
    if label.trim_matches(|c: char| c.is_ascii_whitespace()) != "ReyOS" {
        return false;
    }
    // The device path must START with the target's HD() node and be followed
    // directly by the loader, so text elsewhere (optional data, other nodes)
    // can never make an entry match. Both efibootmgr styles are accepted:
    // ".../File(\EFI\BOOT\BOOTX64.EFI)" and ".../\EFI\BOOT\BOOTX64.EFI".
    let path = path
        .trim_start_matches(|c: char| c.is_ascii_whitespace())
        .to_ascii_lowercase();
    let Some(args) = path.strip_prefix("hd(") else {
        return false;
    };
    let Some(close) = args.find(')') else {
        return false;
    };
    let fields: Vec<&str> = args[..close].split(',').map(str::trim).collect();
    if fields.len() < 3
        || fields[0] != target.partition.to_string()
        || fields[1] != "gpt"
        || fields[2] != target.uuid.to_ascii_lowercase()
    {
        return false;
    }
    let rest = &args[close + 1..];
    let loader = LOADER.to_ascii_lowercase();
    let file = rest
        .strip_prefix("/file(")
        .and_then(|r| r.strip_prefix(loader.as_str()))
        .and_then(|r| r.strip_prefix(')'))
        .or_else(|| {
            rest.strip_prefix('/')
                .and_then(|r| r.strip_prefix(loader.as_str()))
        });
    // efibootmgr 18 can print optional data right after the path, and it
    // cannot be told apart from a longer file name (BOOTX64.EFI-old,
    // "BOOTX64.EFI old", "BOOTX64.EFI)x"): unsure means "not ours".
    match file {
        // FAT names may contain spaces and ')', so nothing may follow the
        // loader. An entry with optional data is "not ours"; the worst case
        // is one extra ReyOS entry appended at the end of the order.
        Some(tail) => tail.is_empty(),
        None => false,
    }
}

fn candidate(state: &State, target: &Target) -> Option<u16> {
    // Prefer an existing active matching entry already in the boot order.
    state
        .order
        .iter()
        .copied()
        .find(|id| matches!(state.entries.get(id), Some(e) if matches_target(e, target)))
        .or_else(|| {
            state
                .entries
                .iter()
                .find_map(|(id, e)| matches_target(e, target).then_some(*id))
        })
}

fn append_order(state: &State, id: u16) -> Vec<u16> {
    let mut order = state.order.clone();
    if !order.contains(&id) {
        order.push(id);
    }
    order
}

fn order_text(order: &[u16]) -> String {
    order
        .iter()
        .map(|id| format!("{id:04X}"))
        .collect::<Vec<_>>()
        .join(",")
}

fn one_line(text: String) -> io::Result<String> {
    let value = text.trim();
    if value.is_empty() || value.lines().count() != 1 {
        return Err(invalid("ambiguous target partition"));
    }
    Ok(value.to_owned())
}

fn lsblk(dev: &str, field: &str) -> io::Result<String> {
    one_line(command("/usr/bin/lsblk", &["-dn", "-o", field, "--", dev])?)
}

fn block_device(path: &Path) -> io::Result<PathBuf> {
    let path = fs::canonicalize(path)?;
    if !path.starts_with("/dev") || !fs::metadata(&path)?.file_type().is_block_device() {
        return Err(invalid("target is not a block device"));
    }
    Ok(path)
}

fn target(root: &Path) -> io::Result<Target> {
    if !root.is_absolute() || root == Path::new("/") {
        return Err(invalid(
            "installer requires an explicit mounted target root",
        ));
    }
    let root = fs::canonicalize(root)?;
    if root == Path::new("/") {
        return Err(invalid("refusing live root"));
    }
    let boot = root.join("boot");
    if fs::canonicalize(&boot)? != boot {
        return Err(invalid("target boot is not a real directory"));
    }
    let boot_text = boot
        .to_str()
        .ok_or_else(|| invalid("invalid target path"))?;
    // --mountpoint is exact: a parent/root mount is not sufficient.
    let source = one_line(command(
        "/usr/bin/findmnt",
        &["-nr", "-o", "SOURCE", "--mountpoint", boot_text],
    )?)?;
    let fs_type = one_line(command(
        "/usr/bin/findmnt",
        &["-nr", "-o", "FSTYPE", "--mountpoint", boot_text],
    )?)?;
    if fs_type != "vfat" {
        return Err(invalid("target /boot is not a FAT EFI system partition"));
    }
    let device = block_device(Path::new(&source))?;
    let dev = device
        .to_str()
        .ok_or_else(|| invalid("invalid block device"))?;
    if lsblk(dev, "TYPE")? != "part" || !lsblk(dev, "PARTTYPE")?.eq_ignore_ascii_case(ESP_TYPE) {
        return Err(invalid("target is not a GPT EFI system partition"));
    }
    let uuid = lsblk(dev, "PARTUUID")?;
    if !guid(&uuid) {
        return Err(invalid("invalid EFI partition UUID"));
    }
    let name = device
        .file_name()
        .and_then(|name| name.to_str())
        .ok_or_else(|| invalid("invalid block name"))?;
    let partition: u32 =
        fs::read_to_string(Path::new("/sys/class/block").join(name).join("partition"))?
            .trim()
            .parse()
            .map_err(|_| invalid("invalid partition number"))?;
    if partition == 0 {
        return Err(invalid("invalid partition number"));
    }
    let parent = lsblk(dev, "PKNAME")?;
    if parent.contains('/') || parent == "." || parent == ".." {
        return Err(invalid("invalid parent disk"));
    }
    let disk = block_device(&Path::new("/dev").join(parent))?;
    let disk = disk
        .to_str()
        .ok_or_else(|| invalid("invalid disk path"))?
        .to_owned();
    if lsblk(&disk, "TYPE")? != "disk" {
        return Err(invalid("unsupported EFI parent device"));
    }
    let loader = boot.join("EFI/BOOT/BOOTX64.EFI");
    if !fs::canonicalize(&loader)?.starts_with(&boot) || !fs::metadata(&loader)?.is_file() {
        return Err(invalid("missing target EFI loader"));
    }
    let mut magic = [0; 2];
    fs::File::open(&loader)?.read_exact(&mut magic)?;
    if &magic != b"MZ" {
        return Err(invalid("invalid EFI executable header"));
    }
    // On a shared ESP the fallback path may hold another OS's loader (Ubuntu's
    // shim, Windows). Only register it if it is byte-identical to the Limine
    // loader the target system ships, which is what the installer copied there.
    same_loader(&loader, &root.join("usr/share/limine/BOOTX64.EFI"))?;
    Ok(Target {
        disk,
        partition,
        uuid,
    })
}

// Checks that must pass before any firmware write; also used by the preview,
// so efi-plan reports what efi-register would actually do.
fn preflight(state: &State, existing: Option<u16>) -> io::Result<()> {
    // With no usable order, writing one would make ReyOS the only (default)
    // entry even though other systems are installed.
    if state.order.is_empty()
        && state
            .entries
            .iter()
            .any(|(id, e)| e.active && Some(*id) != existing)
    {
        return Err(invalid(
            "firmware has other boot entries but no BootOrder; inspect manually",
        ));
    }
    // A BootOrder ID with no entry could be reused by --create-only and put
    // ReyOS ahead of the existing default.
    if existing.is_none() && state.order.iter().any(|id| !state.entries.contains_key(id)) {
        return Err(invalid(
            "firmware BootOrder lists missing entries; inspect manually",
        ));
    }
    Ok(())
}

fn same_loader(installed: &Path, packaged: &Path) -> io::Result<()> {
    if fs::read(installed)? != fs::read(packaged)? {
        return Err(invalid(
            "EFI fallback loader is not ReyOS's Limine loader; not registering",
        ));
    }
    Ok(())
}

fn read_state() -> io::Result<State> {
    parse_state(&command(TOOL, &["-v"])?)
}

// Injectable command/read boundary lets us test every decision with fixture
// states and capture writes without accessing firmware.
fn register_entry<R, W>(
    target: &Target,
    apply: bool,
    mut read: R,
    mut write: W,
) -> io::Result<String>
where
    R: FnMut() -> io::Result<State>,
    W: FnMut(&[&str]) -> io::Result<()>,
{
    let before = read()?;
    let existing = candidate(&before, target);
    let blocked = preflight(&before, existing).err();
    if !apply {
        let action = match existing {
            _ if blocked.is_some() => "refused",
            Some(id) if before.order.contains(&id) => "already-registered",
            Some(_) => "append-existing",
            None => "create-and-append",
        };
        if let Some(e) = blocked {
            return Ok(format!("{{\"schema\":1,\"action\":{},\"reason\":{},\"disk\":{},\"partition\":{},\"partuuid\":{},\"bootOrder\":{}}}",
                quote(action), quote(&e.to_string()), quote(&target.disk), target.partition, quote(&target.uuid), quote(&order_text(&before.order))));
        }
        return Ok(format!("{{\"schema\":1,\"action\":{},\"disk\":{},\"partition\":{},\"partuuid\":{},\"bootOrder\":{}}}",
            quote(action), quote(&target.disk), target.partition, quote(&target.uuid), quote(&order_text(&before.order))));
    }
    if let Some(id) = existing {
        if before.order.contains(&id) {
            return Ok("ReyOS EFI entry already registered; boot order unchanged.".into());
        }
    }
    if let Some(e) = blocked {
        return Err(e);
    }
    let id = if let Some(id) = existing {
        id
    } else {
        let part = target.partition.to_string();
        // --create-only leaves existing BootOrder in place even if the
        // subsequent verification or append fails.
        write(&[
            "--create-only",
            "--disk",
            &target.disk,
            "--part",
            &part,
            "--label",
            "ReyOS",
            "--loader",
            LOADER,
        ])?;
        let after = read()?;
        if after.order != before.order {
            return Err(invalid(
                "firmware boot order changed unexpectedly; inspect manually",
            ));
        }
        let added = after
            .entries
            .iter()
            .filter(|(id, e)| !before.entries.contains_key(*id) && matches_target(e, target))
            .map(|(id, _)| *id)
            .collect::<Vec<_>>();
        if added.len() != 1 {
            return Err(invalid(
                "could not identify exactly one new EFI entry; inspect manually",
            ));
        }
        added[0]
    };
    if before.order.contains(&id) && existing.is_none() {
        return Err(invalid("new entry reused a BootOrder ID; inspect manually"));
    }
    let fresh = read()?;
    if fresh.order != before.order
        || !matches!(fresh.entries.get(&id), Some(e) if matches_target(e, target))
    {
        return Err(invalid(
            "firmware changed during registration; leaving entries untouched",
        ));
    }
    // With no usable order, writing one would make ReyOS the only (default)
    // entry even though other systems are installed.
    if fresh.order.is_empty()
        && fresh
            .entries
            .iter()
            .any(|(other, e)| *other != id && e.active)
    {
        return Err(invalid(
            "firmware has other boot entries but no BootOrder; inspect manually",
        ));
    }
    let order = append_order(&fresh, id);
    write(&["--bootorder", &order_text(&order)])?;
    if read()?.order != order {
        return Err(invalid(
            "firmware did not retain requested boot order; inspect manually",
        ));
    }
    Ok("ReyOS added to firmware boot order; previous entries and default preserved.".into())
}

pub fn register(root: &Path, apply: bool) -> io::Result<String> {
    if !Path::new("/sys/firmware/efi").is_dir() {
        return Err(invalid("not booted in UEFI mode"));
    }
    let target = target(root)?;
    register_entry(&target, apply, read_state, |args| {
        command(TOOL, args)?;
        Ok(())
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    fn tgt() -> Target {
        Target {
            disk: "/dev/nvme0n1".into(),
            partition: 2,
            uuid: "12345678-1234-1234-1234-123456789abc".into(),
        }
    }
    fn state(order: &str, extra: &str) -> State {
        parse_state(&format!("BootCurrent: 0001\nBootOrder: {order}\nBoot0001* ubuntu\tHD(1,GPT,aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa,0,0)/File(\\EFI\\ubuntu\\shimx64.efi)\nBoot0002* ReyOS\tHD(2,GPT,bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb,0,0)/File(\\EFI\\BOOT\\BOOTX64.EFI)\n{extra}")).unwrap()
    }
    const NEW: &str = "Boot0003* ReyOS\tHD(2,GPT,12345678-1234-1234-1234-123456789abc,0,0)/File(\\EFI\\BOOT\\BOOTX64.EFI)\n";
    #[test]
    fn exact_partition_and_default_preserved() {
        let mut states = [
            state("0001,0002", ""),
            state("0001,0002", NEW),
            state("0001,0002", NEW),
            state("0001,0002,0003", NEW),
        ]
        .into_iter();
        let mut writes: Vec<Vec<String>> = vec![];
        register_entry(
            &tgt(),
            true,
            || Ok(states.next().unwrap()),
            |args| {
                writes.push(args.iter().map(|s| s.to_string()).collect());
                Ok(())
            },
        )
        .unwrap();
        assert_eq!(writes[0][0], "--create-only");
        assert_eq!(writes[1], ["--bootorder", "0001,0002,0003"]);
        assert_eq!(writes.len(), 2);
    }
    #[test]
    fn no_write_for_existing_or_preview() {
        register_entry(
            &tgt(),
            true,
            || Ok(state("0001,0003", NEW)),
            |_| panic!("write"),
        )
        .unwrap();
        let result = register_entry(
            &tgt(),
            false,
            || Ok(state("0001,0002", "")),
            |_| panic!("write"),
        )
        .unwrap();
        assert!(result.contains("create-and-append"));
    }
    #[test]
    fn create_failure_or_changed_order_never_appends() {
        let mut states = [state("0001,0002", ""), state("0002,0001", NEW)].into_iter();
        let mut count = 0;
        assert!(register_entry(
            &tgt(),
            true,
            || Ok(states.next().unwrap()),
            |_| {
                count += 1;
                Ok(())
            }
        )
        .is_err());
        assert_eq!(count, 1);
        let mut count = 0;
        assert!(register_entry(
            &tgt(),
            true,
            || Ok(state("0001,0002", "")),
            |_| {
                count += 1;
                Err(invalid("write failed"))
            }
        )
        .is_err());
        assert_eq!(count, 1);
        assert!(parse_state("Boot0001* Windows").is_err());
    }
    #[test]
    fn stale_boot_order_id_refused() {
        // 0003 is in BootOrder but has no entry: creating could reuse it.
        let mut count = 0;
        let r = register_entry(
            &tgt(),
            true,
            || Ok(state("0003,0001", "")),
            |_| {
                count += 1;
                Ok(())
            },
        );
        assert!(r.is_err());
        assert_eq!(count, 0);
    }
    #[test]
    fn missing_boot_order_with_other_systems_refused() {
        let no_order = "No BootOrder is set; firmware will attempt recovery\nBoot0001* Windows Boot Manager\tHD(1,GPT,aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa,0,0)/File(\\EFI\\Microsoft\\Boot\\bootmgfw.efi)\n";
        let mut states = [
            parse_state(no_order).unwrap(),
            parse_state(&format!("{no_order}{NEW}")).unwrap(),
            parse_state(&format!("{no_order}{NEW}")).unwrap(),
        ]
        .into_iter();
        let mut writes: Vec<String> = vec![];
        let r = register_entry(
            &tgt(),
            true,
            || Ok(states.next().unwrap()),
            |a| {
                writes.push(a[0].to_string());
                Ok(())
            },
        );
        assert!(r.is_err());
        assert!(writes.is_empty(), "no firmware write at all: {writes:?}");
        // The preview reports the same refusal.
        let plan = register_entry(
            &tgt(),
            false,
            || Ok(parse_state(no_order).unwrap()),
            |_| panic!("write"),
        )
        .unwrap();
        assert!(plan.contains("\"refused\""), "{plan}");
    }
    #[test]
    fn preview_and_apply_agree_with_existing_entry_and_no_order() {
        let text = format!("No BootOrder is set\nBoot0001* Windows Boot Manager\tHD(1,GPT,aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa,0,0)/File(\\EFI\\Microsoft\\Boot\\bootmgfw.efi)\n{NEW}");
        let plan = register_entry(
            &tgt(),
            false,
            || Ok(parse_state(&text).unwrap()),
            |_| panic!("write"),
        )
        .unwrap();
        assert!(plan.contains("\"refused\""), "{plan}");
        let r = register_entry(
            &tgt(),
            true,
            || Ok(parse_state(&text).unwrap()),
            |_| panic!("write"),
        );
        assert!(r.is_err());
        // Only ReyOS present and no order: appending it is fine.
        let only = format!("No BootOrder is set\n{NEW}");
        let plan = register_entry(
            &tgt(),
            false,
            || Ok(parse_state(&only).unwrap()),
            |_| panic!("write"),
        )
        .unwrap();
        assert!(plan.contains("append-existing"), "{plan}");
    }
    #[test]
    fn loader_must_end_the_device_path() {
        let t = tgt();
        let e = |body: &str| Entry {
            active: true,
            body: body.into(),
        };
        assert!(!matches_target(&e("ReyOS\tHD(2,GPT,12345678-1234-1234-1234-123456789abc,0,0)/File(\\EFI\\BOOT\\BOOTX64.EFI)RC"), &t));
        assert!(!matches_target(&e("ReyOS\tHD(2,GPT,12345678-1234-1234-1234-123456789abc,0,0)/File(\\EFI\\BOOT\\BOOTX64.EFI)old.efi)"), &t));
        // Parsed from firmware output: a trailing non-breaking space is kept.
        let nbsp = parse_state("BootOrder: 0002\nBoot0002* ReyOS\tHD(2,GPT,12345678-1234-1234-1234-123456789abc,0,0)/\\EFI\\BOOT\\BOOTX64.EFI\u{a0}\n").unwrap();
        assert!(!matches_target(&nbsp.entries[&2], &t));
        let plain = parse_state("BootOrder: 0002\nBoot0002* ReyOS\tHD(2,GPT,12345678-1234-1234-1234-123456789abc,0,0)/\\EFI\\BOOT\\BOOTX64.EFI  \n").unwrap();
        assert!(matches_target(&plain.entries[&2], &t));
        // A bare path with anything glued on is ambiguous, so it is not ours.
        assert!(!matches_target(&e("ReyOS\tHD(2,GPT,12345678-1234-1234-1234-123456789abc,0,0)/\\EFI\\BOOT\\BOOTX64.EFIRC"), &t));
        assert!(!matches_target(&e("ReyOS\tHD(2,GPT,12345678-1234-1234-1234-123456789abc,0,0)/\\EFI\\BOOT\\BOOTX64.EFI-old"), &t));
        assert!(!matches_target(&e("ReyOS\tHD(2,GPT,12345678-1234-1234-1234-123456789abc,0,0)/\\EFI\\BOOT\\BOOTX64.EFI old"), &t));
        assert!(!matches_target(&e("ReyOS\tHD(2,GPT,12345678-1234-1234-1234-123456789abc,0,0)/File(\\EFI\\BOOT\\BOOTX64.EFI)/File(\\other.efi)"), &t));
        assert!(!matches_target(&e("ReyOS\tHD(2,GPT,12345678-1234-1234-1234-123456789abc,0,0)/\\EFI\\BOOT\\BOOTX64.EFI.bak"), &t));
    }
    #[test]
    fn loader_must_be_the_packaged_limine_binary() {
        let dir = std::env::temp_dir().join(format!("reyos-efi-test-{}", std::process::id()));
        fs::create_dir_all(&dir).unwrap();
        let (installed, packaged, other) =
            (dir.join("a.efi"), dir.join("b.efi"), dir.join("c.efi"));
        fs::write(&installed, b"MZlimine").unwrap();
        fs::write(&packaged, b"MZlimine").unwrap();
        fs::write(&other, b"MZshim").unwrap();
        assert!(same_loader(&installed, &packaged).is_ok());
        assert!(same_loader(&other, &packaged).is_err());
        assert!(same_loader(&installed, &dir.join("missing.efi")).is_err());
        fs::remove_dir_all(&dir).unwrap();
    }
    #[test]
    fn misleading_device_paths_do_not_match() {
        let t = tgt();
        let e = |body: &str| Entry {
            active: true,
            body: body.into(),
        };
        // Right HD node but a different loader, with the real loader only in optional data.
        assert!(!matches_target(&e("ReyOS\tHD(2,GPT,12345678-1234-1234-1234-123456789abc,0,0)/File(\\EFI\\ubuntu\\shimx64.efi) File(\\EFI\\BOOT\\BOOTX64.EFI)"), &t));
        // Target HD text appears only after another node.
        assert!(!matches_target(&e("ReyOS\tPciRoot(0x0)/HD(2,GPT,12345678-1234-1234-1234-123456789abc,0,0)/File(\\EFI\\BOOT\\BOOTX64.EFI)"), &t));
        // Wrong partition number.
        assert!(!matches_target(&e("ReyOS\tHD(3,GPT,12345678-1234-1234-1234-123456789abc,0,0)/File(\\EFI\\BOOT\\BOOTX64.EFI)"), &t));
        // Multi-byte spaces around the label: no match and no panic.
        assert!(!matches_target(&e("\u{2003}\u{2003}ReyOS\tHD(2,GPT,12345678-1234-1234-1234-123456789abc,0,0)/File(\\EFI\\BOOT\\BOOTX64.EFI)"), &t));
        assert!(!matches_target(&e("\u{2003}\u{2003}ReyOS HD(2,GPT,12345678-1234-1234-1234-123456789abc,0,0)/File(\\EFI\\BOOT\\BOOTX64.EFI)"), &t));
        // Older space-separated style still matches.
        assert!(matches_target(&e("ReyOS HD(2,GPT,12345678-1234-1234-1234-123456789abc,0,0)/File(\\EFI\\BOOT\\BOOTX64.EFI)"), &t));
        // Label must be exact.
        assert!(!matches_target(&e("ReyOS old\tHD(2,GPT,12345678-1234-1234-1234-123456789abc,0,0)/File(\\EFI\\BOOT\\BOOTX64.EFI)"), &t));
        // Both efibootmgr output styles match.
        assert!(matches_target(&e("ReyOS\tHD(2,GPT,12345678-1234-1234-1234-123456789abc,0,0)/File(\\EFI\\BOOT\\BOOTX64.EFI)"), &t));
        assert!(matches_target(&e("ReyOS\tHD(2,GPT,12345678-1234-1234-1234-123456789ABC,0x800,0x100000)/\\EFI\\BOOT\\BOOTX64.EFI"), &t));
    }
    #[test]
    fn malformed_firmware_output_rejected() {
        assert!(parse_state("").is_err());
        assert!(parse_state("BootOrder: 0001,zz\n").is_err());
        assert!(parse_state("BootOrder: 0001\nBootOrder: 0002\n").is_err());
    }
}
