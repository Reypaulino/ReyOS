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
import stat
import struct
import ctypes
import errno
import tempfile

import boot_recovery as boot

CONF = Path("/boot/limine.conf")
LOCK = "/run/reyos-limine.lock"
TOOL = "/usr/share/reyos/bin/reyos-ubuntu-menu"
TITLE = "/Ubuntu (existing EFI loader)"
LOADER = "/EFI/ubuntu/shimx64.efi"
PARTUUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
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


UUID_ARG = r"([0-9A-Fa-f][0-9A-Fa-f-]{3,63})"
GRUB_HINT = r"(?:hd|ahci|nvme)\d+,(?:gpt|msdos)\d+"
# Raw lines exactly as grub-install writes them, matched before any unquoting:
# GRUB keeps '$root' literal inside single quotes, so quoting changes meaning.
GRUB_SEARCH = (re.compile(r"search\.fs_uuid[ \t]+" + UUID_ARG + r"[ \t]+root(?:[ \t]+" + GRUB_HINT + r")?"),
               re.compile(r"search[ \t]+(?:--no-floppy[ \t]+)?--fs-uuid[ \t]+--set=root[ \t]+" + UUID_ARG))
GRUB_PREFIX = re.compile(r"set[ \t]+prefix=\(\$root\)(?:'/(?:@/)?(?:boot/)?grub'|/(?:@/)?(?:boot/)?grub)")
GRUB_CONFIGFILE = re.compile(r"configfile[ \t]+\$prefix/grub\.cfg")


def grub_target(data):
    """Accept only the stub Ubuntu's grub-install writes: one filesystem
    search, the prefix on that filesystem, configfile. Anything else (extra
    commands, a second search, another prefix, other quoting) means the UUID
    may not be the filesystem GRUB really loads from: manual review.
    Not executed or rewritten."""
    unsupported = "Unsupported Ubuntu GRUB stub; review it manually before restoring a menu entry."
    try:
        text = data.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise Refused(unsupported) from exc
    # Only printable ASCII, tabs and LF/CRLF line ends: no Unicode spaces or
    # separators that Python would treat as whitespace and GRUB would not.
    require(re.fullmatch(r"[\x20-\x7e\t\r\n]*", text) and "\r" not in text.replace("\r\n", ""), unsupported)
    lines = [line.removesuffix("\r").strip(" \t") for line in text.split("\n")]
    commands = [line for line in lines if line and not line.startswith("#")]
    require(len(commands) == 3, unsupported)
    search, prefix, configfile = commands
    match = next((m for m in (r.fullmatch(search) for r in GRUB_SEARCH) if m), None)
    require(match is not None and GRUB_PREFIX.fullmatch(prefix) and GRUB_CONFIGFILE.fullmatch(configfile),
            unsupported)
    return match.group(1).lower()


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
    require(any(boot.REYOS_TOP.match(line) for line in entries), "ReyOS entry not recognized.")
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
        # Read it through a private read-only bind of that one mount: nothing
        # read can touch the writable original (not even access times), and a
        # non-recursive bind leaves out anything mounted below it.
        command = ["/usr/bin/mount", "--internal-only", "--no-mtab", "--bind",
                   "-o", "ro,nodev,nosuid,noexec", "--", str(path)]
    else:
        holders = Path("/sys/dev/block") / f"{os.major(device)}:{os.minor(device)}" / "holders"
        require(holders.is_dir() and not any(holders.iterdir()), "EFI partition may be held by another device.")
        command = ["/usr/bin/mount", "--internal-only", "--no-mtab", "-t", "vfat",
                   "-o", "ro,nodev,nosuid,noexec,noatime", "--", name]
    require(_private_namespace(), "Refusing to mount outside the private recovery namespace.")
    directory = Path(tempfile.mkdtemp(prefix="reyos-ubuntu-scan-", dir="/run"))
    mounted = False
    try:
        result = boot._run([*command, str(directory)], timeout=8)
        require(result is not None and result.returncode == 0, "Could not mount an internal EFI partition read-only.")
        mounted = True
        info = boot._findmnt("--mountpoint", str(directory))
        options = str(info.get("options") or "").split(",")
        require(info.get("target") == str(directory) and info.get("fstype") == "vfat" and
                boot._block_id(info.get("source")) == device and
                all(o in options for o in ("ro", "nodev", "nosuid", "noexec")),
                "Temporary EFI mount could not be verified read-only.")
        require(not _mounts_below(directory), "Unexpected mount inside the EFI view; review manually.")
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


def _mount_points():
    points = []
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        fields = line.split(" - ", 1)[0].split()
        if len(fields) > 4:
            # mountinfo escapes space, tab, newline and backslash as octal.
            points.append(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), fields[4]))
    return points


def _mounts_below(directory):
    prefix = str(directory).rstrip("/") + "/"
    return [p for p in _mount_points() if p.startswith(prefix)]


def destination_safe(conf=None):
    """The menu is written only into a root-owned ESP directory nobody else
    can write, with nothing mounted below it. On FAT, ownership and modes
    come from the mount options, so this is what other users can really do."""
    conf = conf or CONF
    directory = conf.parent
    info = os.lstat(directory)
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022,
            "The boot directory can be changed by non-administrators; review its mount options.")
    entry = os.lstat(conf)
    require(stat.S_ISREG(entry.st_mode) and entry.st_uid == 0 and not entry.st_mode & 0o022,
            "limine.conf can be changed by non-administrators; review the boot partition.")
    require(not _mounts_below(directory), "Something is mounted inside the boot directory; review manually.")
    return {"bootDevice": info.st_dev, "bootInode": info.st_ino}


def secure_boot_off():
    try:
        var = Path("/sys/firmware/efi/efivars/SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c")
        data = var.read_bytes()
        return len(data) == 5 and data[4] == 0
    except OSError:
        return False


def _row_identity(rows, source):
    """Persistent identity of a mounted block device: PARTUUID + filesystem UUID."""
    device = boot._block_id(source)
    matches = [r for r in rows if isinstance(r, dict) and boot._block_id(r.get("name")) == device]
    require(device is not None and len(matches) == 1, "Mounted device identity could not be verified.")
    row = matches[0]
    return {"partuuid": str(row.get("partuuid") or "").lower(), "uuid": str(row.get("uuid") or "").lower()}


def scan():
    # The destination is checked first: nothing below reads /boot until it
    # is root-only, has nothing mounted inside it and the menu is bounded.
    destination = destination_safe()
    original = read_small(CONF)
    ok, reason = boot.repair_preflight()
    require(ok, reason)
    require(secure_boot_off(), "Secure Boot is enabled or could not be verified off; do not alter the Limine configuration.")
    # The standard ReyOS writer uses /boot/limine.conf. A higher-priority
    # alternate config on the same ESP could shadow it; do not guess.
    for relative in ("EFI/BOOT/limine.conf", "EFI/limine/limine.conf", "EFI/ReyOS/limine.conf",
                     "boot/limine/limine.conf", "boot/limine.conf", "limine/limine.conf"):
        require(not (CONF.parent / relative).exists(), "Alternate Limine config detected; review the active boot menu manually.")
    require(destination_safe() == destination and read_small(CONF) == original,
            "Boot partition changed during checks; scan again.")
    root = boot._findmnt("--mountpoint", "/")
    root_source = str(root.get("source") or "")
    root_device, _, subvolume = root_source.partition("[")
    root_id = boot._block_id(root_device)
    require(root_id is not None, "Running ReyOS root could not be verified.")
    boot_mount = boot._findmnt("--mountpoint", str(CONF.parent))
    rows = lsblk_rows()
    destination = dict(destination, esp=_row_identity(rows, boot_mount.get("source")))
    require(PARTUUID.fullmatch(destination["esp"]["partuuid"]) and destination["esp"]["uuid"],
            "ReyOS EFI partition identity could not be verified.")
    running = dict(_row_identity(rows, root_device), device=root_id, subvolume=subvolume.removesuffix("]"))
    require(running["uuid"], "Running ReyOS root filesystem identity could not be verified.")
    candidates = []
    for row in esp_rows(rows):
        with esp_view(row) as path:
            candidate = probe_loader(path, row, rows, root_id)
            if candidate:
                candidates.append(candidate)
    require(len(candidates) == 1, "Expected exactly one complete Ubuntu EFI loader with a matching GRUB filesystem. Found " + str(len(candidates)) + ".")
    candidate = dict(candidates[0], destination=destination, runningRoot=running,
                     rootId=boot._block_id(candidates[0]["rootDevice"]))
    new = menu_plan(original, candidate)
    if new is None:
        return {"state": "present", "message": "An Ubuntu entry already exists in this Limine configuration. It was not replaced. Review why it is hidden or not booting.",
                "device": candidate["device"], "rootDevice": candidate["rootDevice"]}, original, None
    token = plan_token(original, candidate)
    return {"state": "ready", "message": "One existing Ubuntu EFI loader and its referenced GRUB filesystem were found. Restore a separate menu entry; Ubuntu bootability remains unverified.",
            "device": candidate["device"], "rootDevice": candidate["rootDevice"], "token": token}, original, new


def _read_at(dfd, name, cap=MAX_CONFIG):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=dfd)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_size <= cap, "Expected bounded regular file: " + name)
        return stream.read(cap + 1)


RENAME_NOREPLACE = 1


def _rename_noreplace(dfd, source, target):
    """renameat2(RENAME_NOREPLACE): the kernel refuses if the target exists,
    closing the gap between checking for the backup and renaming onto it."""
    libc = ctypes.CDLL(None, use_errno=True)
    function = getattr(libc, "renameat2", None)
    require(function is not None, "This system cannot rename without overwriting; no changes made.")
    function.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    function.restype = ctypes.c_int
    if function(dfd, os.fsencode(source), dfd, os.fsencode(target), RENAME_NOREPLACE) != 0:
        error = ctypes.get_errno()
        if error == errno.EEXIST:
            raise Refused("Backup appeared during recovery; no overwrite.")
        raise Refused("Could not create the menu backup (" + os.strerror(error) + "); no changes made.")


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
    backup = "limine.conf.reyos-ubuntu-" + token[:16] + ".bak"
    # Every name below is resolved relative to this one verified directory.
    dfd = os.open(conf.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    staged = []
    try:
        pinned = os.fstat(dfd)

        def same_directory():
            now = os.stat(conf.parent, follow_symlinks=False)
            require((now.st_dev, now.st_ino) == (pinned.st_dev, pinned.st_ino), "Boot directory changed; scan again.")

        def stage(data, prefix):
            name = prefix + os.urandom(8).hex()
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=dfd)
            staged.append(name)
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            require(_read_at(dfd, name) == data, "Staged file could not be verified.")
            return name

        def existing(name):
            try:
                return _read_at(dfd, name)
            except FileNotFoundError:
                return None

        # Backup: written and synced under a temporary name first, so an
        # interrupted attempt never leaves a partial file with the final name.
        current = existing(backup)
        if current is None:
            name = stage(before, ".reyos-ubuntu-backup-")
            _rename_noreplace(dfd, name, backup)
            staged.remove(name)
        else:
            require(current == before, "Existing backup does not match; no overwrite.")
            fd = os.open(backup, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=dfd)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        os.fsync(dfd)
        require(existing(backup) == before, "Backup could not be verified; no changes made.")
        tmp = stage(after, ".reyos-ubuntu-menu-")
        verify()
        same_directory()
        require(_read_at(dfd, conf.name) == before, "Limine menu changed before publication; scan again.")
        require(_read_at(dfd, tmp) == after, "Staged menu changed; no changes made.")
        os.replace(tmp, conf.name, src_dir_fd=dfd, dst_dir_fd=dfd)
        staged.remove(tmp)
        try:
            os.fsync(dfd)
        except OSError as exc:
            raise Refused("Menu entry was written, but EFI directory sync failed. Backup retained; review before reboot.") from exc
        require(_read_at(dfd, conf.name) == after, "Menu write could not be verified; backup retained.")
    finally:
        for name in staged:
            try:
                os.unlink(name, dir_fd=dfd)
            except FileNotFoundError:
                pass
        os.close(dfd)
    return backup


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
            # Immediately before replacing the menu: the whole scan again
            # (installed ReyOS, Secure Boot, destination, Ubuntu loader files
            # and filesystem identities). Any difference changes the token.
            again, _before, again_after = scan()
            require(again.get("state") == "ready" and again.get("token") == token and again_after == after,
                    "Ubuntu loader, boot partition or Limine configuration changed; scan again.")
        backup = publish(CONF, before, after, token, verify)
        return {"state": "restored", "message": "Ubuntu menu entry added and verified in limine.conf. ReyOS default and all existing entries were preserved. Reboot manually and select Ubuntu; actual Ubuntu boot is not yet verified.",
                "backup": "/boot/" + backup, "device": report["device"], "rootDevice": report["rootDevice"]}
