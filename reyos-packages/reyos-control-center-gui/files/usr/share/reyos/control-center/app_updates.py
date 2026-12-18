"""Qt-free check for the "Updates are ready" dialog Control Center shows when
it opens: ReyOS's own packages with a newer version in the reyos-local repo,
plus Flatpak apps (Reyva, emulators) with a newer version on their remote.
Reads the repo database over HTTPS like reyos-check-updates (the login
notifier) does, so it needs no password and doesn't touch pacman's own sync
databases. "Update all" then installs everything through the update channel
in one transaction."""
import io
import re
import subprocess
import tarfile
import urllib.error
import urllib.request
from pathlib import Path

import flatpak_updates
import package_engine

PACMAN_CONF = Path("/etc/pacman.conf")
MAX_REPO_BYTES = 16 * 1024 * 1024
MAX_TAR_BYTES = 128 * 1024 * 1024
MAX_DESC_BYTES = 128 * 1024
DEFAULT_SERVER = "https://reypaulino.github.io/ReyOS/"
FRIENDLY = {
    "reyos-control-center-gui": "Control Center",
    "reyos-control-center": "Control Center tools",
    "reyos-browser": "Reyva launcher",
    "reyos-reader": "ReyOS Reader",
    "reyos-welcome": "Welcome",
    "reyos-calamares": "Installer settings",
    "reyos-connect": "ReyOS Connect",
    "reyos-update-channel": "Stable update channel",
}


def _repo_db_url():
    try:
        text = PACMAN_CONF.read_text()
    except OSError:
        text = ""
    m = re.search(r"^\[reyos-local\][^\[]*?^Server\s*=\s*(\S+)", text, re.M | re.S)
    server = m.group(1) if m else DEFAULT_SERVER
    if not server.startswith("https://"):
        return None
    return server.rstrip("/") + "/reyos-local.db.tar.gz"


def repo_versions():
    url = _repo_db_url()
    if not url:
        return {}
    try:
        with urllib.request.urlopen(url, timeout=15) as resp:
            data = resp.read(MAX_REPO_BYTES + 1)
            if len(data) > MAX_REPO_BYTES:
                return {}
    except (urllib.error.URLError, OSError):
        return {}
    versions = {}
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r|gz") as tar:
            expanded = 0
            for index, member in enumerate(tar):
                expanded += member.size
                if index >= 50_000 or expanded > MAX_TAR_BYTES:
                    return {}
                if not member.name.endswith("/desc") or not member.isfile():
                    continue
                if member.size > MAX_DESC_BYTES:
                    return {}
                desc = tar.extractfile(member)
                if desc is None:
                    continue
                lines = desc.read().decode(errors="ignore").splitlines()
                fields = {lines[i]: lines[i + 1] for i in range(len(lines) - 1) if lines[i].startswith("%")}
                name, version = fields.get("%NAME%"), fields.get("%VERSION%")
                if package_engine.valid_name(name) and package_engine.valid_version(version):
                    versions[name] = version
    except (tarfile.TarError, OSError, EOFError, ValueError):
        return {}
    return versions


def _newer(remote, local):
    try:
        out = subprocess.run(["vercmp", remote, local], capture_output=True, text=True, timeout=3).stdout.strip()
        return int(out) > 0
    except (ValueError, OSError, subprocess.SubprocessError):
        return False


def reyos_updates(remote=None):
    """[{"package", "name", "installed", "version"}] for installed reyos-*
    packages the repo has a newer version of."""
    remote = repo_versions() if remote is None else remote
    remote = {name: version for name, version in remote.items()
              if package_engine.valid_name(name) and package_engine.valid_version(version)}
    if not remote:
        return []
    native = package_engine.plan_updates(remote)
    if native is not None:
        return [dict(u, name=FRIENDLY.get(u["package"], u["package"])) for u in native]
    out = subprocess.run(["pacman", "-Q", "--", *remote], capture_output=True, text=True).stdout
    found = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] in remote and _newer(remote[parts[0]], parts[1]):
            found.append({"package": parts[0], "name": FRIENDLY.get(parts[0], parts[0]),
                          "installed": parts[1], "version": remote[parts[0]]})
    return found


def system_update_count():
    """Waiting updates for the rest of the system (not reyos-*), from
    `checkupdates`, which syncs into a temporary database: pacman's own sync
    databases stay untouched, so this can never set up a partial upgrade."""
    try:
        out = subprocess.run(["checkupdates"], capture_output=True, text=True, timeout=120).stdout
    except (OSError, subprocess.SubprocessError):
        return 0
    return sum(1 for line in out.splitlines() if line.strip() and not line.startswith("reyos-"))


def check():
    """What the dialog lists: {"reyos": [...], "flatpaks": [...], "system": N},
    each item with a "text" line ready to show."""
    reyos = reyos_updates()
    for u in reyos:
        u["text"] = f"{u['name']} {u['installed']} → {u['version']}"
    flatpaks = flatpak_updates.available_updates()
    for u in flatpaks:
        u["text"] = flatpak_updates.describe(u)
    return {"reyos": reyos, "flatpaks": flatpaks, "system": system_update_count()}
