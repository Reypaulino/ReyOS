"""Narrow Ubuntu EFI chainload restoration for an installed ReyOS Limine menu.

The privileged caller uses a private mount namespace. No filesystem repair,
GRUB install, partition editing, EFI binary replacement or NVRAM changes.
"""
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import stat
import struct
import tempfile

import boot_recovery as boot

CONF = Path("/boot/limine.conf")
LOCK = "/run/reyos-limine.lock"
TOOL = "/usr/share/reyos/bin/reyos-ubuntu-menu"
TITLE = "/Ubuntu (existing EFI loader)"
LOADER = "/EFI/ubuntu/shimx64.efi"
PARTUUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
FSUUID = re.compile(r"[0-9a-fA-F-]{4,64}")
TOKEN = re.compile(r"[0-9a-f]{64}")
MAX_CONFIG = 1024 * 1024
MAX_PE = 64 * 1024 * 1024
RESERVE = 32 * 1024 * 1024


class Refused(Exception):
    pass


def require(ok, message):
    if not ok:
        raise Refused(message)


def read_small(path, cap=MAX_CONFIG):
    """Never open a block device or follow a last-component symlink."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= cap, "Expected bounded regular file: " + path.name)
        data = stream.read(cap + 1)
        require(len(data) == info.st_size and len(data) <= cap, "File changed or exceeds limit: " + path.name)
    return data


def pe_digest(path):
    """Check the PE/COFF shape of an x64 EFI application; NOT signature verification."""
    data = read_small(path, MAX_PE)
    require(len(data) >= 512 and data[:2] == b"MZ", "Invalid EFI executable: " + path.name)
    offset = struct.unpack_from("<I", data, 0x3C)[0]
    require(64 <= offset <= len(data) - 94 and data[offset:offset + 4] == b"PE\x00\x00",
            "Invalid PE header: " + path.name)
    machine = struct.unpack_from("<H", data, offset + 4)[0]
    optional_size = struct.unpack_from("<H", data, offset + 20)[0]
    optional = offset + 24
    require(machine == 0x8664 and optional_size >= 70 and optional + optional_size <= len(data)
            and struct.unpack_from("<H", data, optional)[0] == 0x20B
            and struct.unpack_from("<H", data, optional + 68)[0] == 10,
            "Not an x86-64 EFI application: " + path.name)
    return hashlib.sha256(data).hexdigest()


def grub_target(data):
    """Recognize Ubuntu's common EFI GRUB stub; do not execute or rewrite it."""
    targets = set()
    for line in data.decode("utf-8", errors="strict").splitlines():
        try:
            args = shlex.split(line, comments=True)
        except ValueError as exc:
            raise Refused("Ubuntu GRUB stub cannot be parsed safely.") from exc
        if not args:
            continue
        if args[0] == "search.fs_uuid" and len(args) >= 2 and FSUUID.fullmatch(args[1]):
            targets.add(args[1].lower())
        elif args[0] == "search" and "--fs-uuid" in args:
            # Common form: search --no-floppy --fs-uuid --set=root UUID.
            ids = [arg.lower() for arg in args[1:] if FSUUID.fullmatch(arg)]
            if len(ids) == 1:
                targets.add(ids[0])
    require(len(targets) == 1, "Could not identify one referenced filesystem UUID in Ubuntu's EFI GRUB stub.")
    return next(iter(targets))


def probe_loader(mount, row, all_rows, running_root_id, block_id=None):
    block_id = block_id or boot._block_id
    directory = mount / "EFI" / "ubuntu"
    if not directory.exists():
        return None
    require(directory.is_dir() and not directory.is_symlink() and not directory.parent.is_symlink(),
            "Ubuntu EFI directory is not an ordinary directory.")
    shim = pe_digest(directory / "shimx64.efi")
    grub = pe_digest(directory / "grubx64.efi")
    stub = read_small(directory / "grub.cfg", 65536)
    uuid = grub_target(stub)
    targets = [r for r in all_rows if str(r.get("uuid") or "").lower() == uuid]
    require(len(targets) == 1, "Ubuntu's GRUB filesystem UUID is missing or ambiguous; restore of the menu alone is unsafe.")
    target = targets[0]
    target_id = block_id(target.get("name"))
    parent_name = target.get("pkname")
    if isinstance(parent_name, str) and not parent_name.startswith("/dev/"):
        parent_name = "/dev/" + parent_name
    parent = next((r for r in all_rows if r.get("name") == parent_name), {})
    require(target.get("type") == "part" and parent.get("type") == "disk" and
            all(_false(r.get(k)) for r in (target, parent) for k in ("rm", "hotplug")) and
            target_id is not None and target_id != running_root_id and
            target.get("fstype") in ("ext2", "ext3", "ext4", "btrfs", "xfs"),
            "Referenced GRUB filesystem is not a verified separate supported filesystem.")
    return {"partuuid": str(row["partuuid"]).lower(), "device": row["name"],
            "rootUuid": uuid, "rootDevice": target["name"], "shimDigest": shim,
            "grubDigest": grub, "stubDigest": hashlib.sha256(stub).hexdigest()}


def menu_plan(original, candidate):
    """Append one top-level entry; never rewrite existing content/defaults."""
    require(len(original) < MAX_CONFIG - 512, "Limine config is too large.")
    text = original.decode("utf-8", errors="strict")
    require("\x00" not in text and "\r" not in text.replace("\r\n", ""),
            "Unexpected Limine config encoding.")
    # An existing hand-written Ubuntu entry is not ours to replace.
    if re.search(r"(?im)^/+\+?[^\r\n]*ubuntu|efi[/\\\\]ubuntu[/\\\\]", text):
        return None
    require(not re.search(r"(?im)^\s*include:|^\s*default_entry:\s*(?:-|last|0\b)", text),
            "Custom default/menu configuration requires review.")
    defaults = re.findall(r"(?im)^\s*default_entry:\s*(\S+)\s*$", text)
    entries = re.findall(r"(?m)^/[^\r\n]+", text)
    require(len(defaults) <= 1 and (not defaults or
            (defaults[0].isdigit() and 1 <= int(defaults[0]) <= len(entries))),
            "Unexpected Limine default entry; no automatic change.")
    require(any(line.startswith("/ReyOS") for line in entries), "ReyOS entry not recognized.")
    part = candidate["partuuid"]
    require(PARTUUID.fullmatch(part), "Invalid EFI partition identity.")
    line = "\r\n" if b"\r\n" in original else "\n"
    # guid() selects the actual GPT partition, robust across drive numbering.
    block = line.join([TITLE, "    protocol: efi_chainload",
                       "    image_path: guid(" + part + "):" + LOADER, ""])
    prefix = b"" if original.endswith(b"\n") else line.encode()
    return original + prefix + line.encode() + block.encode()


def plan_token(original, candidate):
    return hashlib.sha256(original + b"\0" + json.dumps(candidate, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _false(value):
    return value is False or type(value) is int and value == 0 or value == "0"


def esp_rows(rows):
    require(isinstance(rows, list) and rows and len(rows) <= 256, "Block-device inventory unavailable or too large.")
    by_name = {r.get("name"): r for r in rows if isinstance(r, dict) and isinstance(r.get("name"), str)}
    require(len(by_name) == len(rows), "Duplicate or malformed device inventory.")
    output = []
    for row in rows:
        if str(row.get("parttype") or "").lower() != boot.ESP_GUID:
            continue
        name = row["name"]
        parent_name = row.get("pkname")
        if isinstance(parent_name, str) and not parent_name.startswith("/dev/"):
            parent_name = "/dev/" + parent_name
        parent = by_name.get(parent_name, {})
        # No removable, hot-plug, virtual, layered or unrecognized disks.
        if (row.get("type") != "part" or parent.get("type") != "disk"
                or not all(_false(r.get(k)) for r in (row, parent) for k in ("rm", "hotplug"))):
            continue
        require(name.startswith("/dev/") and row.get("fstype") == "vfat" and
                PARTUUID.fullmatch(str(row.get("partuuid") or "").lower()), "Internal EFI partition has unexpected metadata.")
        pid = row["partuuid"].lower()
        require(sum(str(r.get("partuuid") or "").lower() == pid for r in rows) == 1,
                "Duplicate GPT partition UUID detected.")
        output.append(row)
    require(0 < len(output) <= 8, "No supported internal GPT EFI partitions, or too many to scan safely.")
    return output


def lsblk_rows():
    data = boot._json(["/usr/bin/lsblk", "--json", "--list", "--paths", "--output",
                      "NAME,TYPE,PKNAME,PARTTYPE,PARTUUID,FSTYPE,UUID,RO,RM,HOTPLUG,MOUNTPOINTS"])
    return data.get("blockdevices", [])


def _private_namespace():
    try:
        if os.readlink("/proc/self/ns/mnt") == os.readlink("/proc/1/ns/mnt"):
            return False
        info = Path("/proc/self/mountinfo").read_text()
        # A distinct namespace alone can still have shared mount propagation.
        return bool(info) and all(not any(v.startswith(("shared:", "master:", "propagate_from:"))
                   for v in line.split(" - ", 1)[0].split()[6:]) for line in info.splitlines())
    except OSError:
        return False


@contextlib.contextmanager
def esp_view(row):
    """Use a verified existing boot mount or a temporary private RO vfat mount."""
    name = row["name"]
    device = boot._block_id(name)
    require(device is not None, "EFI partition no longer exists.")
    points = row.get("mountpoints")
    require(isinstance(points, list), "EFI mount status unavailable.")
    points = [p for p in points if p]
    if points:
        require(len(points) == 1 and points[0] in ("/boot", "/boot/efi", "/efi"),
                "An EFI partition is mounted outside supported boot paths; review manually.")
        path = Path(points[0])
        require(path.resolve() == path, "Unexpected symbolic boot mount.")
        info = boot._findmnt("--mountpoint", str(path))
        require(info.get("target") == str(path) and info.get("fstype") == "vfat" and
                boot._block_id(info.get("source")) == device, "EFI mount identity changed.")
        yield path
        return
    require(_private_namespace(), "Refusing to mount outside the private recovery namespace.")
    holders = Path("/sys/dev/block") / f"{os.major(device)}:{os.minor(device)}" / "holders"
    require(holders.is_dir() and not any(holders.iterdir()), "EFI partition may be held by another device.")
    directory = Path(tempfile.mkdtemp(prefix="reyos-ubuntu-scan-", dir="/run"))
    mounted = False
    try:
        result = boot._run(["/usr/bin/mount", "--internal-only", "--no-mtab", "-t", "vfat",
                            "-o", "ro,nodev,nosuid,noexec", "--", name, str(directory)], timeout=8)
        require(result is not None and result.returncode == 0, "Could not mount an internal EFI partition read-only.")
        mounted = True
        info = boot._findmnt("--mountpoint", str(directory))
        options = str(info.get("options") or "").split(",")
        require(info.get("target") == str(directory) and info.get("fstype") == "vfat" and
                boot._block_id(info.get("source")) == device and
                all(o in options for o in ("ro", "nodev", "nosuid", "noexec")),
                "Temporary EFI mount could not be verified read-only.")
        yield directory
    finally:
        if mounted:
            result = boot._run(["/usr/bin/umount", "--internal-only", "--no-mtab", "--", str(directory)], timeout=8)
            require(result is not None and result.returncode == 0, "Could not cleanly unmount temporary EFI view; no menu changes.")
        # Never recursively remove a directory that may contain a mounted FS.
        try:
            directory.rmdir()
        except OSError:
            pass


def secure_boot_off():
    try:
        var = Path("/sys/firmware/efi/efivars/SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c")
        data = var.read_bytes()
        return len(data) == 5 and data[4] == 0
    except OSError:
        return False


def scan():
    ok, reason = boot.repair_preflight()
    require(ok, reason)
    require(secure_boot_off(), "Secure Boot is enabled or could not be verified off; do not alter the Limine configuration.")
    # The standard ReyOS writer uses /boot/limine.conf. A higher-priority
    # alternate config on the same ESP could shadow it; do not guess.
    for relative in ("EFI/BOOT/limine.conf", "EFI/limine/limine.conf", "EFI/ReyOS/limine.conf",
                     "boot/limine/limine.conf", "boot/limine.conf", "limine/limine.conf"):
        require(not (CONF.parent / relative).exists(), "Alternate Limine config detected; review the active boot menu manually.")
    original = read_small(CONF)
    root = boot._findmnt("--mountpoint", "/")
    root_id = boot._block_id(str(root.get("source") or "").split("[", 1)[0])
    require(root_id is not None, "Running ReyOS root could not be verified.")
    rows = lsblk_rows()
    candidates = []
    for row in esp_rows(rows):
        with esp_view(row) as path:
            candidate = probe_loader(path, row, rows, root_id)
            if candidate:
                candidates.append(candidate)
    require(len(candidates) == 1, "Expected exactly one complete Ubuntu EFI loader with a matching GRUB filesystem. Found " + str(len(candidates)) + ".")
    candidate = candidates[0]
    new = menu_plan(original, candidate)
    if new is None:
        return {"state": "present", "message": "An Ubuntu entry already exists in this Limine configuration. It was not replaced. Review why it is hidden or not booting.",
                "device": candidate["device"], "rootDevice": candidate["rootDevice"]}, original, None
    token = plan_token(original, candidate)
    return {"state": "ready", "message": "One existing Ubuntu EFI loader and its referenced GRUB filesystem were found. Restore a separate menu entry; Ubuntu bootability remains unverified.",
            "device": candidate["device"], "rootDevice": candidate["rootDevice"], "token": token}, original, new


def _sync_dir(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def publish(conf, before, after, token, verify):
    """Write an exact unique backup, fsync, then atomically append-only update."""
    require(after.startswith(before) and after != before, "Only append-only menu updates are allowed.")
    require(TOKEN.fullmatch(token), "Invalid recovery token.")
    require(read_small(conf) == before, "Limine menu changed after scan; scan again.")
    usage = os.statvfs(conf.parent)
    require(usage.f_bavail * usage.f_frsize >= RESERVE + len(before) + len(after),
            "Not enough EFI space to preserve the kernel-update reserve and backup.")
    backup = conf.with_name("limine.conf.reyos-ubuntu-" + token[:16] + ".bak")
    try:
        fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    except FileExistsError:
        require(read_small(backup) == before, "Existing backup does not match; no overwrite.")
    else:
        with os.fdopen(fd, "wb") as stream:
            stream.write(before)
            stream.flush()
            os.fsync(stream.fileno())
    _sync_dir(conf.parent)
    fd, tmp = tempfile.mkstemp(prefix=".reyos-ubuntu-menu-", dir=conf.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(after)
            stream.flush()
            os.fsync(stream.fileno())
        verify()
        require(read_small(conf) == before, "Limine menu changed before publication; scan again.")
        os.replace(tmp, conf)
        try:
            _sync_dir(conf.parent)
        except OSError as exc:
            raise Refused("Menu entry was written, but EFI directory sync failed. Backup retained; review before reboot.") from exc
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
    require(read_small(conf) == after, "Menu write could not be verified; backup retained.")
    return backup.name


def execute(action, token=None):
    """Root helper entrypoint. Both scan and restoration repeat current checks."""
    require(os.geteuid() == 0 and _private_namespace(), "Authenticated private recovery namespace required.")
    fd = os.open(LOCK, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    with os.fdopen(fd, "a") as lock:
        st = os.fstat(lock.fileno())
        require(stat.S_ISREG(st.st_mode) and st.st_uid == 0, "Invalid Limine lock.")
        os.fchmod(lock.fileno(), 0o600)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise Refused("Boot menu is busy. Wait until the update or recovery operation completes.") from exc
        report, before, after = scan()
        if action == "scan":
            return report
        require(action == "restore" and report.get("state") == "ready" and report.get("token") == token,
                "Ubuntu loader or Limine configuration changed; scan again before restoring.")
        def verify():
            # Same installed ESP/root and current kernel validity immediately
            # before replacing the menu. The token bound the inspected loader.
            ok, reason = boot.repair_preflight()
            require(ok and secure_boot_off(), reason if not ok else "Secure Boot state changed.")
        backup = publish(CONF, before, after, token, verify)
        return {"state": "restored", "message": "Ubuntu menu entry added and verified in limine.conf. ReyOS default and all existing entries were preserved. Reboot manually and select Ubuntu; actual Ubuntu boot is not yet verified.",
                "backup": "/boot/" + backup, "device": report["device"], "rootDevice": report["rootDevice"]}
