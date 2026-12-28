"""Qt-free check for the "Updates are ready" dialog Control Center shows when
it opens: ReyOS's own packages with a newer version in the reyos-local repo,
plus Flatpak apps (Reyva, emulators) with a newer version on their remote.
Reads the repo database over HTTPS like reyos-check-updates (the login
notifier) does, so it needs no password and doesn't touch pacman's own sync
databases. "Update all" then installs everything through the update channel
in one transaction."""
import gzip
import http.client
import io
import re
import subprocess
import urllib.error
import urllib.request
import zlib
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
    except (urllib.error.URLError, OSError, http.client.HTTPException):
        return {}
    versions = {}
    try:
        # Decompress with a cap, then read the archive with a strict ustar
        # reader: repo-add writes only plain files and directories, so any
        # other header (PAX, GNU long names, links) means a damaged or hostile
        # database and nothing from it is trusted.
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as gz:
            plain = gz.read(MAX_TAR_BYTES + 1)
        if len(plain) > MAX_TAR_BYTES:
            return {}
        for desc in _ustar_descs(plain):
            # Strict decoding: a malformed record rejects the database rather
            # than turning into a different, valid-looking name.
            lines = desc.decode("utf-8").splitlines()
            fields = {lines[i]: lines[i + 1] for i in range(len(lines) - 1) if lines[i].startswith("%")}
            name, version = fields.get("%NAME%"), fields.get("%VERSION%")
            # Every record must be complete: silently skipping one would hide
            # that package's update and report it as current.
            if not (package_engine.valid_name(name) and package_engine.valid_version(version)):
                return {}
            versions[name] = version
    except (OSError, EOFError, ValueError, gzip.BadGzipFile, zlib.error):
        return {}
    return versions


def _ustar_descs(plain):
    """The contents of each */desc file in a plain ustar archive. Raises
    ValueError on anything else: other entry types, bad checksums, a cut-off
    archive or a missing end-of-archive marker."""
    offset = entries = 0
    while True:
        header = plain[offset:offset + 512]
        if len(header) < 512:
            raise ValueError("truncated archive")
        if header == b"\0" * 512:
            rest = plain[offset:]
            if len(rest) < 1024 or rest.strip(b"\0"):
                raise ValueError("bad end of archive")
            return
        if header[257:262] != b"ustar":
            raise ValueError("not ustar")
        checksum = header[148:156].strip(b"\0 ")
        if not re.fullmatch(rb"[0-7]+", checksum) or int(checksum, 8) != sum(header[:148]) + 8 * 32 + sum(header[156:]):
            raise ValueError("bad header checksum")
        kind = header[156:157]
        size_field = header[124:136].strip(b"\0 ") or b"0"
        if not re.fullmatch(rb"[0-7]+", size_field):   # int() would take "-1"
            raise ValueError("bad entry size")
        size = int(size_field, 8)
        if kind not in (b"0", b"\0", b"5") or (kind == b"5" and size):
            raise ValueError("unexpected entry type")
        entries += 1
        if entries > 100_000:
            raise ValueError("too many entries")
        name = header[:100].rstrip(b"\0").decode("ascii")
        prefix = header[345:500].rstrip(b"\0").decode("ascii")
        if prefix:
            name = prefix + "/" + name
        data = offset + 512
        if data + size > len(plain):
            raise ValueError("truncated entry")
        if kind != b"5" and name.endswith("/desc"):
            if size > MAX_DESC_BYTES:
                raise ValueError("oversized desc")
            yield plain[data:data + size]
        offset = data + (size + 511) // 512 * 512


class VersionCheckError(RuntimeError):
    """Versions couldn't be compared: an update check error, never "current"."""


def _newer(remote, local):
    try:
        out = subprocess.run(["vercmp", remote, local], capture_output=True, text=True,
                             timeout=3, check=True).stdout.strip()
        return int(out) > 0
    except (ValueError, OSError, subprocess.SubprocessError) as e:
        raise VersionCheckError(f"couldn't compare {remote} with {local}") from e


def reyos_updates(remote=None):
    """[{"package", "name", "installed", "version"}] for installed reyos-*
    packages the repo has a newer version of."""
    if remote is None:
        remote = repo_versions()
        # The repo always holds ReyOS packages: an empty answer means it
        # couldn't be read (network, corrupt or oversized database), which
        # must surface as an error, never as "everything is current".
        if not remote:
            raise VersionCheckError("couldn't read the ReyOS package repository")
    remote = {name: version for name, version in remote.items()
              if package_engine.valid_name(name) and package_engine.valid_version(version)}
    if not remote:
        return []
    native = package_engine.plan_updates(remote)
    if native is not None:
        return [dict(u, name=FRIENDLY.get(u["package"], u["package"])) for u in native]
    # One bounded query of everything installed (not one argument per repo
    # package: a big repo would pass the argument-size limit).
    out = package_engine.run_bounded(["pacman", "-Q"], b"", 8 * 1024 * 1024, 15).decode("utf-8", "replace")
    found = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] in remote and _newer(remote[parts[0]], parts[1]):
            found.append({"package": parts[0], "name": FRIENDLY.get(parts[0], parts[0]),
                          "installed": parts[1], "version": remote[parts[0]]})
    return found


def system_update_count(listed=()):
    """Waiting updates for the rest of the system (not reyos-* or `listed`), from
    `checkupdates`, which syncs into a temporary database: pacman's own sync
    databases stay untouched, so this can never set up a partial upgrade."""
    try:
        out = subprocess.run(["checkupdates"], capture_output=True, text=True, timeout=120).stdout
    except (OSError, subprocess.SubprocessError):
        return 0
    return sum(1 for line in out.splitlines() if line.strip() and not line.startswith("reyos-") and line.split()[0] not in listed)


def check():
    """What the dialog lists: {"reyos": [...], "flatpaks": [...], "system": N},
    each item with a "text" line ready to show."""
    # The background offer only lists what it knows; a failed version check
    # offers nothing (and says so) rather than claiming everything is current.
    try:
        reyos, reyos_error = reyos_updates(), False
    except (VersionCheckError, OSError, ValueError, subprocess.SubprocessError):
        reyos, reyos_error = [], True
    for u in reyos:
        u["text"] = f"{u['name']} {u['installed']} → {u['version']}"
    flatpaks = flatpak_updates.available_updates()
    for u in flatpaks:
        u["text"] = flatpak_updates.describe(u)
    return {"reyos": reyos, "reyosError": reyos_error, "flatpaks": flatpaks, "system": system_update_count({u["package"] for u in reyos})}
