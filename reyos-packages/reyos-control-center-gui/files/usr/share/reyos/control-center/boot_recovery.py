"""Boot/partition diagnostics; never mount, format, resize, or repair a filesystem."""
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess

ESP_GUID = "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"
LIMINE_TOOL = "/usr/share/reyos/bin/reyos-limine-entries"
REPAIR_TOOL = "/usr/share/reyos/bin/reyos-boot-menu-repair"
ENV = {"PATH": "/usr/bin:/usr/sbin", "LC_ALL": "C"}


def _run(args, timeout=5):
    try:
        return subprocess.run(args, capture_output=True, text=True,
                              errors="replace", timeout=timeout, env=ENV)
    except (OSError, subprocess.SubprocessError):
        return None


def _json(args):
    result = _run(args)
    try:
        data = json.loads(result.stdout) if result and result.returncode == 0 else None
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def _read(path):
    try:
        return Path(path).read_text(errors="replace")
    except OSError:
        return ""


def kernel_image_ok(path):
    """A complete x86 bzImage: boot-protocol header present and the file at
    least as long as the header says (setup sectors + protected-mode code).
    Catches a truncated or empty vmlinuz from an interrupted write."""
    try:
        with open(path, "rb") as f:
            head = f.read(0x210)
            size = os.fstat(f.fileno()).st_size
    except OSError:
        return False
    if len(head) < 0x210 or head[0x202:0x206] != b"HdrS":
        return False
    setup_sects = head[0x1F1] or 4
    syssize = int.from_bytes(head[0x1F4:0x1F8], "little")
    return syssize > 0 and size >= (setup_sects + 1) * 512 + syssize * 16


def kernel_release(path):
    """The release string a bzImage declares (boot protocol kernel_version
    pointer), e.g. '7.3.8-arch1-1'; '' when unreadable."""
    try:
        with open(path, "rb") as f:
            head = f.read(0x210)
            if len(head) < 0x210 or head[0x202:0x206] != b"HdrS":
                return ""
            f.seek(int.from_bytes(head[0x20E:0x210], "little") + 0x200)
            text = f.read(256).split(b"\0", 1)[0].decode("ascii", "replace")
    except OSError:
        return ""
    release = text.split(" ", 1)[0]
    return release if re.fullmatch(r"[A-Za-z0-9._+-]+", release) else ""


def initramfs_ok(path, release=None):
    """mkinitcpio writes in place when the ESP is tight, so an interrupted
    update can leave a truncated archive: list the whole of it. With a
    release, it must also hold that kernel's modules (an interrupted upgrade
    can leave a new kernel beside an old initramfs)."""
    try:
        r = subprocess.run(["lsinitcpio", "-l", str(path)], capture_output=True, text=True,
                           errors="replace", env=ENV, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return False
    if r.returncode != 0:
        return False
    if release is None:
        return True
    prefix = f"usr/lib/modules/{release}/"
    return any(line.strip().lstrip("/").removeprefix("./").startswith(prefix) for line in r.stdout.splitlines())


def _is_reyos():
    return bool(re.search(r'^ID=(?:"reyos"|reyos)$', _read("/etc/os-release"), re.M))


def _live():
    cmdline = _read("/proc/cmdline")
    return not cmdline or "archisobasedir=" in cmdline or "archisolabel=" in cmdline


def _findmnt(*args):
    result = _json(["/usr/bin/findmnt", "--json", *args,
                    "--output", "SOURCE,TARGET,FSTYPE,OPTIONS"])
    rows = result.get("filesystems", [])
    return rows[0] if isinstance(rows, list) and len(rows) == 1 else {}


def _disk_rows(nodes, parent=""):
    for node in nodes:
        if not isinstance(node, dict):
            continue
        name = str(node.get("name") or "")
        points = node.get("mountpoints") or []
        if not isinstance(points, list):
            points = [points]
        mounts = [str(p) for p in points if p]
        fstype = str(node.get("fstype") or "")
        esp = str(node.get("parttype") or "").lower() == ESP_GUID
        kind = str(node.get("type") or "")
        readonly = node.get("ro") in (True, 1, "1")
        if mounts or fstype == "swap":
            state = "In use — do not resize or repair"
        elif readonly:
            state = "Read-only"
        elif node.get("children"):
            state = "Contains other devices — inspect children"
        else:
            state = "Not mounted in this session; verify before repair"
        if name and kind not in ("loop", "rom"):
            yield {"device": name, "parent": parent, "kind": kind,
                   "size": str(node.get("size") or "Unknown"),
                   "filesystem": fstype or "Unknown", "mounted": ", ".join(mounts) or "None reported",
                   "esp": esp, "state": state}
        yield from _disk_rows(node.get("children") or [], name)


def _block_id(path):
    try:
        info = os.stat(path)
        if stat.S_ISBLK(info.st_mode):
            return info.st_rdev
    except (OSError, TypeError):
        pass
    return None


# Same entry recognition as reyos-limine-entries (snapshots included), so the
# entry checked here is the one the generator copies its command line from.
REYOS_TOP = re.compile(r"^/\+?ReyOS(\s*$| \(| snapshot \()")
SNAPSHOT_TITLE = re.compile(r"^/ReyOS snapshot \(")
GENERATOR_SUBVOL = re.compile(r"(rootflags=\S*?subvol=)[^,\s]+")   # reyos-limine-entries' ROOT_SUBVOL
SNAPSHOT_FILES = re.compile(r"boot\(\):/reyos-snapshots/([\w.-]+)/vmlinuz-linux\n"
                            r"boot\(\):/reyos-snapshots/\1/initramfs-linux.img")
# Title -> (kernel, initramfs) exactly as the installer and reyos-limine-entries write them.
MANAGED_ENTRIES = {
    "/+ReyOS": {("boot():/vmlinuz-linux", "boot():/initramfs-linux.img")},
    "/ReyOS": {("boot():/vmlinuz-linux", "boot():/initramfs-linux.img")},
    "/ReyOS (LTS kernel, backup)": {("boot():/vmlinuz-linux-lts", "boot():/initramfs-linux-lts.img")},
    "/ReyOS (fallback initramfs)": {("boot():/vmlinuz-linux", "boot():/initramfs-linux-fallback.img")},
}
SNAPSHOT_SUBVOL = re.compile(r"/?timeshift-btrfs/snapshots/([\w.-]+)/@")
ROOT_LINKS = (("UUID=", "/dev/disk/by-uuid/"), ("PARTUUID=", "/dev/disk/by-partuuid/"),
              ("LABEL=", "/dev/disk/by-label/"))


def _reyos_cmdline(conf):
    """Kernel command line of the first ReyOS entry: the normal kernel's,
    which reyos-limine-entries copies into every ReyOS entry it writes."""
    lines = conf.splitlines()
    start = next((i for i, line in enumerate(lines) if REYOS_TOP.match(line)), None)
    if start is None or " snapshot (" in lines[start]:
        return None     # no entry, or a snapshot first: ambiguous, refuse
    for line in lines[start + 1:]:
        if re.match(r"^/(?!/)", line):      # next top-level entry
            break
        text = line.strip()
        if text.startswith("cmdline:"):
            return text.split(":", 1)[1].strip()
    return None


def _root_device_matches(cmdline, root_id):
    """Whether cmdline's single root= resolves to the running root device."""
    roots = [a[len("root="):] for a in cmdline.split() if a.startswith("root=")]
    if len(roots) != 1 or root_id is None:
        return False
    spec = roots[0]
    for prefix, directory in ROOT_LINKS:
        if spec.startswith(prefix):
            path = directory + spec[len(prefix):]
            break
    else:
        if not spec.startswith("/dev/"):
            return False
        path = spec
    return _block_id(path) == root_id


def _subvol_selectors(cmdline):
    """Every btrfs subvolume selector in cmdline's rootflags= options;
    None when there is a subvolid= (which can't be checked by name)."""
    rootflags = [a[len("rootflags="):] for a in cmdline.split() if a.startswith("rootflags=")]
    if len(rootflags) > 1:
        return None                     # the initramfs may use only the last one
    options = [o for o in (rootflags[0].split(",") if rootflags else []) if o]
    if any(o.startswith("subvolid=") for o in options):
        return None
    return [o[len("subvol="):] for o in options if o.startswith("subvol=")]


def _root_matches(cmdline, root_source, root_id):
    """Whether cmdline's root= (and btrfs subvol=) is the running root."""
    if not _root_device_matches(cmdline, root_id):
        return False
    subvols = _subvol_selectors(cmdline)
    if subvols is None or len(subvols) > 1:
        return False                    # conflicting or unnamed selectors
    args = cmdline.split()
    mounted = root_source.split("[", 1)[1].rstrip("]") if "[" in root_source else ""
    flags = ",".join(a[len("rootflags="):] for a in args if a.startswith("rootflags="))
    subvols = re.findall(r"(?:^|,)subvol=([^,]+)", flags)
    return mounted.strip("/") == (subvols[-1].strip("/") if subvols else "")


def _section_is_ours(conf, root_source, root_id):
    """Every entry reyos-limine-entries would replace must belong to this
    installation. Section bounds and the copied command line are computed
    exactly as its find_section()/main() do: normal entries must match by
    device and subvolume, snapshot entries by device, and the command line
    the generator copies (the first in the section) must be a normal entry's.
    Another install sharing the ESP, a snapshot first (nested or not), an
    entry without exactly one command line, or option lines the generator
    would leave behind all refuse."""
    lines = conf.split("\n")
    start = next((i for i, line in enumerate(lines) if REYOS_TOP.match(line)), None)
    if start is None:
        return False
    raw_end = len(lines)
    for j in range(start + 1, len(lines)):
        if re.match(r"^/(?!/)", lines[j]) and not REYOS_TOP.match(lines[j]):
            raw_end = j
            break
    end = raw_end
    while end > start + 1 and (lines[end - 1].strip() == ""
                               or not lines[end - 1].startswith(("\t", " ", "/"))):
        end -= 1
    # The generator leaves trimmed unindented lines in place after its new
    # section; only blank lines and comments are unambiguous there.
    if any(l.strip() and not l.startswith("comment:") for l in lines[end:raw_end]):
        return False
    # Only entries ReyOS itself writes (the installer's "/+ReyOS" and the
    # generator's kernel and snapshot entries) with exactly their options:
    # a custom entry (own kernel, extra module, nested child) would be
    # discarded by the generator, so refuse.
    blocks = []
    for line in lines[start:end]:
        if line.startswith("/"):
            if line.startswith("//"):
                return False
            blocks.append([line.rstrip(), []])
        elif line.strip() and not line.strip().startswith("comment:"):
            if not blocks:
                return False
            blocks[-1][1].append(line.strip())
    if not blocks or SNAPSHOT_TITLE.match(blocks[0][0]):
        return False
    first_cmdline = None
    for title, option_lines in blocks:
        options = {}
        for text in option_lines:
            key, sep, value = text.partition(":")
            key = "path" if key == "kernel_path" else key
            if not sep or key in options or key not in ("protocol", "path", "module_path", "cmdline"):
                return False
            options[key] = value.strip()
        if set(options) != {"protocol", "path", "module_path", "cmdline"} or options["protocol"] != "linux":
            return False
        # The generator copies the first command line into every entry (with
        # only the subvolume swapped for snapshots): any other difference,
        # such as an entry-specific nomodeset, would be lost, so refuse.
        if first_cmdline is None:
            first_cmdline = options["cmdline"]
        if SNAPSHOT_TITLE.match(title):
            files = SNAPSHOT_FILES.fullmatch(options["path"] + "\n" + options["module_path"])
            subvols = _subvol_selectors(options["cmdline"])
            snapshot = SNAPSHOT_SUBVOL.fullmatch(subvols[0]) if subvols and len(subvols) == 1 else None
            # reyos-snapshots stores <ESP>/reyos-snapshots/<name>/ for the
            # Timeshift snapshot /timeshift-btrfs/snapshots/<name>/@: the
            # kernel copy and the subvolume must be the same snapshot.
            ok = (bool(files) and bool(snapshot) and files.group(1) == snapshot.group(1)
                  and _root_device_matches(options["cmdline"], root_id)
                  and GENERATOR_SUBVOL.sub(lambda m: m.group(1) + subvols[0], first_cmdline, count=1)
                  == options["cmdline"])
        elif options["cmdline"] != first_cmdline:
            ok = False
        else:
            ok = ((options["path"], options["module_path"]) in MANAGED_ENTRIES.get(title, ())
                  and _root_matches(options["cmdline"], root_source, root_id))
        if not ok:
            return False
    return True


def _boot_is_installed_esp(require_rw=False):
    """/boot is mounted from the EFI device in this installation's fstab
    and that device is a GPT EFI System Partition."""
    current = _findmnt("--mountpoint", "/boot")
    expected = _findmnt("--fstab", "--evaluate", "--mountpoint", "/boot")
    source = current.get("source")
    current_id = _block_id(source)
    if (current.get("target") != "/boot" or current.get("fstype") != "vfat"
            or (require_rw and "rw" not in str(current.get("options", "")).split(","))
            or current_id is None or current_id != _block_id(expected.get("source"))):
        return False, "The mounted, writable /boot must match ReyOS's fstab EFI device."
    part = _run(["/usr/bin/lsblk", "--nodeps", "--noheadings",
                 "--output", "PARTTYPE", source])
    if not part or part.returncode or part.stdout.strip().lower() != ESP_GUID:
        return False, "Could not verify that /boot is a GPT EFI System Partition."
    return True, ""


def repair_preflight():
    """Strict allowlist: installed ReyOS, its expected mounted /boot ESP,
    an existing recognized Limine config and bootable normal kernel.
    Re-run as root before executing the installed ReyOS generator.
    """
    if not _is_reyos() or _live():
        return False, "Boot-menu refresh is only supported in an installed ReyOS session."
    if not Path("/sys/firmware/efi").is_dir():
        return False, "The current session is not confirmed as UEFI."
    if Path("/var/lib/pacman/db.lck").exists():
        return False, "A package operation may be in progress. Wait and refresh."
    root = _findmnt("--mountpoint", "/")
    root_source = str(root.get("source") or "")
    root_id = _block_id(root_source.split("[", 1)[0])
    if (root.get("fstype") not in ("ext4", "btrfs")
            or root_id is None
            or "snapshot" in root_source.lower()
            or "snapshot" in _read("/proc/cmdline").lower()):
        return False, "Use a normal installed ReyOS session, not a recovery snapshot."
    defaults = _read("/etc/default/limine")
    for line in defaults.splitlines():
        if line.startswith("ESP_PATH=") and line not in ('ESP_PATH=/boot', 'ESP_PATH="/boot"'):
            return False, "Custom Limine EFI paths need manual review."
    ok, why = _boot_is_installed_esp(require_rw=True)
    if not ok:
        return False, why
    conf = _read("/boot/limine.conf")
    if not re.search(r"^/\+?ReyOS(?:\s*$| \()", conf, re.M) or "root=" not in conf:
        return False, "No readable existing ReyOS Limine entry; use offline recovery."
    # A shared ESP may hold another ReyOS install's entry: only refresh the
    # menu when its root device (and btrfs subvolume) is this running system.
    if not _section_is_ours(conf, root_source, root_id):
        return False, ("A ReyOS boot entry doesn't point at this running installation (another "
                       "install may share this EFI partition); use offline recovery.")
    try:
        images_present = all(Path("/boot", f).is_file() and Path("/boot", f).stat().st_size > 0
                             for f in ("vmlinuz-linux", "initramfs-linux.img"))
    except OSError:
        images_present = False
    if not images_present:
        return False, "Normal kernel or initramfs missing; use interrupted-update/offline recovery."
    # Contents too, where readable (an admin-only ESP is checked again when the
    # privileged helper re-runs this preflight as root).
    kernel, initramfs = Path("/boot/vmlinuz-linux"), Path("/boot/initramfs-linux.img")
    if os.access(kernel, os.R_OK) and os.access(initramfs, os.R_OK):
        release = kernel_release(kernel)
        if not kernel_image_ok(kernel) or not release or not initramfs_ok(initramfs, release):
            return False, ("Normal kernel or initramfs is damaged or from different kernel versions; "
                           "use interrupted-update/offline recovery.")
    elif os.geteuid() == 0:
        return False, "Can't read the normal kernel or initramfs; use offline recovery."
    if not all(os.access(p, os.X_OK) for p in (LIMINE_TOOL, REPAIR_TOOL, "/usr/bin/pkexec")):
        return False, "Install the reviewed recovery package and existing ReyOS boot tools first."
    return True, "Refreshes existing ReyOS Limine menu entries only. Other EFI loaders are not reinstalled."


def repair_preview_allowed():
    if os.environ.get("REYOS_ENABLE_BOOT_REPAIR") != "1":
        return False, ("Menu refresh is experimental. Enable REYOS_ENABLE_BOOT_REPAIR=1 only "
                       "in a backed-up test installation. Diagnostics remain available.")
    return repair_preflight()


PREPARE_RECOVERY = "/usr/share/reyos/bin/reyos-prepare-recovery"


def _boot_unreadable(path="/boot/limine.conf"):
    """True when /boot is administrator-only (e.g. umask=0077): recovery
    files may well exist; an unprivileged scan just can't see them."""
    try:
        with open(path, "rb"):
            return False
    except PermissionError:
        return True
    except OSError:
        return False


RECOVERY_TITLE = "/ReyOS Recovery"
RECOVERY_ENTRY = re.compile(
    r"/ReyOS Recovery\r?\n[ \t]+protocol: linux\r?\n"
    r"[ \t]+(?:path|kernel_path): boot\(\):/(reyos-recovery-[0-9a-f]{16})/vmlinuz\r?\n"
    r"[ \t]+module_path: boot\(\):/\1/initramfs.img\r?\n"
    r"[ \t]+cmdline: reyos.recovery=1( reyos.recovery_writes=1)?(?:\r?\n)?")


def recovery_entry(text):
    """The one managed recovery entry, validated whole (up to the next menu
    line): (generation, start, end, writes) with line indices, or None when
    there is none. ValueError for duplicates or anything not exactly the
    entry reyos-prepare-recovery writes. Shared by preparation and status."""
    lines = text.splitlines(keepends=True)
    found = [i for i, line in enumerate(lines) if line.rstrip("\r\n") == RECOVERY_TITLE]
    if not found:
        return None
    if len(found) > 1:
        raise ValueError("Multiple recovery entries; refusing")
    i = found[0]
    j = next((k for k in range(i + 1, len(lines)) if lines[k].startswith("/")), len(lines))
    # Checked before trimming blank lines: a // child after a blank line is
    # still a child of this entry in Limine.
    nested_child = j < len(lines) and lines[j].startswith("//")
    while j > i + 1 and not lines[j - 1].strip():
        j -= 1
    match = RECOVERY_ENTRY.fullmatch("".join(lines[i:j]))
    if j != i + 5 or not match or nested_child:
        raise ValueError("Existing recovery entry not managed by this tool")
    return match.group(1), i, j, bool(match.group(2))


def internal_recovery_status():
    present = os.access(PREPARE_RECOVERY, os.X_OK) and not _live() and _is_reyos()
    if present and _boot_unreadable():
        return {"available": True, "ready": False, "unverified": True, "writes": False,
                "message": ("The EFI partition is readable only by administrators, so this scan "
                            "can't confirm recovery. If you prepared it, restart and choose "
                            "\"ReyOS Recovery\" in the boot menu; preparing again verifies it.")}
    try:
        entry = recovery_entry(_read("/boot/limine.conf"))
    except ValueError:
        entry = None
    ready = False
    # Only files on this installation's own mounted ESP count: not stale
    # files under an unmounted /boot, nor another disk's ESP.
    if present and entry and _boot_is_installed_esp()[0]:
        try:
            directory = Path("/boot") / entry[0]
            ready = all((directory / f).is_file() and (directory / f).stat().st_size > 0
                        for f in ("vmlinuz", "initramfs.img"))
        except OSError:
            pass
    return {"available": present, "ready": ready, "unverified": False,
            "writes": bool(ready and entry[3]),
            "message": ("Recovery entry and files detected; bootability still needs testing." if ready
                        else "Install the optional ReyOS Recovery package and prepare its RAM image."
                        if not present else "Prepare or rebuild internal recovery. No partition is modified.")}


def diagnostics():
    live = _live()
    uefi = Path("/sys/firmware/efi").is_dir()
    installed = _is_reyos() and not live
    devices = _json(["/usr/bin/lsblk", "--json", "--paths", "--output",
                     "NAME,TYPE,SIZE,FSTYPE,MOUNTPOINTS,PARTTYPE,RO"])
    rows = list(_disk_rows(devices.get("blockdevices", [])))
    root = _findmnt("--mountpoint", "/")
    efis = []
    for mount in ("/boot", "/boot/efi", "/efi"):
        data = _findmnt("--mountpoint", mount)
        if data:
            efis.append(f"{mount}: {data.get('source', 'Unknown')} ({data.get('fstype', 'Unknown')})")
    efi = _run(["/usr/bin/efibootmgr", "-v"]) if uefi else None
    entries = (efi.stdout[:16000] if efi and efi.returncode == 0
               else "Firmware entries unavailable; this is not proof the bootloader is broken.")
    verify = _run(["/usr/bin/findmnt", "--verify"])
    fstab = ("No issues reported" if verify and verify.returncode == 0
             else "Verification reported issues or could not run; review fstab from the correct installed system.")
    eligible, why = repair_preview_allowed()
    notes = []
    if live:
        notes.append("Live/recovery session: the running root is not necessarily the installed ReyOS or Ubuntu partition.")
    if not rows:
        notes.append("Block-device information is unavailable. Do not guess a partition from its name.")
    elif uefi and not any(row["esp"] for row in rows):
        notes.append("No GPT EFI partition reported. Legacy/MBR or unavailable partition metadata is possible.")
    if any(row["mounted"] != "None reported" for row in rows):
        notes.append("Mounted or active partitions can report target busy. Never force unmount, resize, or run repair on a running system.")
    if installed:
        notes.append("ReyOS uses Limine; Ubuntu commonly uses GRUB. Their boot files and entries must be treated separately.")
    return {"mode": "UEFI" if uefi else "Legacy BIOS or EFI unavailable",
            "session": "Live / recovery" if live else ("Installed ReyOS" if installed else "Other or unknown Linux"),
            "root": str(root.get("source") or "Unknown"),
            "mounts": "\n".join(efis) or "No separate boot mount detected",
            "fstab": fstab, "entries": entries, "devices": rows, "notes": notes,
            "repairEligible": eligible, "repairReason": why,
            "partitionManager": bool(shutil.which("partitionmanager", path=ENV["PATH"])),
            "internalRecovery": internal_recovery_status()}


def open_partition_manager():
    # Let the existing KDE tool handle explicit user decisions and authorization.
    executable = shutil.which("partitionmanager", path=ENV["PATH"])
    if not executable:
        return False, "KDE Partition Manager is not installed. Use it from a trusted live USB."
    try:
        subprocess.Popen([executable], start_new_session=True)
        return True, "Partition Manager opened. Verify the target and back up before applying changes."
    except OSError as exc:
        return False, f"Could not open Partition Manager: {exc}"
