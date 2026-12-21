"""Qt-free Flatpak update helpers: which installed apps have a newer version
on their remote (what Discover shows), and a readable reason when
`flatpak update` fails."""
import os
import platform
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import package_engine
import rust_engine

SCOPES = {
    "user": Path.home() / ".local" / "share" / "flatpak",
    "system": Path("/var/lib/flatpak"),
}
LOW_SPACE_BYTES = 1024 ** 3


def _columns(cmd, timeout=90):
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return [line.split("\t") for line in out.splitlines() if line.strip()]


def installed_apps():
    """{app_id: {"name", "version", "scope"}} for user and system installs."""
    native = package_engine.installed_flatpaks()
    if native is not None:
        return native
    apps = {}
    for scope in SCOPES:
        for row in _columns(["flatpak", "list", "--" + scope, "--app", "--columns=application,name,version"]):
            apps.setdefault(row[0], {
                "name": row[1] if len(row) > 1 else row[0],
                "version": row[2] if len(row) > 2 else "",
                "scope": scope,
            })
    return apps


def _appstream_version(scope, origin, app_id):
    # `remote-ls --version` is empty when a remote's summary doesn't carry it
    # (the Reyva repo); Discover reads the remote's AppStream catalog instead,
    # whose first <release> is the newest.
    path = SCOPES[scope] / "appstream" / origin / platform.machine() / "active" / "appstream.xml"
    if not path.is_file():
        return ""
    try:
        for _, elem in ET.iterparse(path):
            if elem.tag == "component":
                if elem.findtext("id") in (app_id, app_id + ".desktop"):
                    release = elem.find("releases/release")
                    return release.get("version", "") if release is not None else ""
                elem.clear()
    except (OSError, ET.ParseError):
        pass
    return ""


def _is_newer(new, old):
    """Compares dotted versions number by number; unknown formats count as
    newer unless they're identical."""
    if not old:
        return True
    parts = lambda v: [int(n) for n in re.findall(r"\d+", v)]
    a, b = parts(new), parts(old)
    if a and b:
        return a > b
    return new != old


def available_updates():
    """Apps with a newer commit on their remote, user and system installs:
    [{"appId", "name", "installed", "version", "scope"}]."""
    installed = installed_apps()
    found = []
    for scope in SCOPES:
        rows = _columns(["flatpak", "remote-ls", "--" + scope, "--updates", "--app",
                         "--columns=application,version,origin"])
        if not rows:
            continue
        if any(len(r) < 2 or not r[1] for r in rows):
            # Refreshes the remotes' catalogs so the fallback below sees the
            # new release. Needs no password for system remotes either
            # (Flatpak's polkit rule allows appstream updates); without it a
            # system install showed the catalog's stale "0.1.6 → 0.1.3".
            _columns(["flatpak", "update", "--" + scope, "--appstream", "--noninteractive"])
            # remote-ls then knows the version too (seen with the Reyva repo).
            rows = _columns(["flatpak", "remote-ls", "--" + scope, "--updates", "--app",
                             "--columns=application,version,origin"]) or rows
        for row in rows:
            app_id = row[0]
            version = row[1] if len(row) > 1 else ""
            if not version and len(row) > 2 and row[2]:
                version = _appstream_version(scope, row[2], app_id)
            info = installed.get(app_id, {})
            if version and not _is_newer(version, info.get("version", "")):
                version = ""  # rebuilt release, or a stale catalog: no "1.0 → 1.0" / "0.1.6 → 0.1.3"
            found.append({
                "appId": app_id,
                "name": info.get("name", app_id),
                "installed": info.get("version", ""),
                "version": version,
                "scope": scope,
            })
    return found


def describe(update):
    old, new = update["installed"], update["version"]
    if old and new:
        return f"{update['name']} {old} → {new}"
    if new:
        return f"{update['name']} → {new}"
    return f"{update['name']} (new build)"


def free_space():
    try:
        return shutil.disk_usage(SCOPES["user"] if SCOPES["user"].exists() else Path.home()).free
    except OSError:
        return None


def human(n):
    return f"{n / 1024 ** 3:.1f} GB" if n >= 1024 ** 3 else f"{n // 1024 ** 2} MB"


def low_space_warning():
    free = free_space()
    if free is not None and free < LOW_SPACE_BYTES:
        return f"Only {human(free)} free on your disk -- Flatpak updates may not fit. Free some space first."
    return ""


def explain_failure(output_lines):
    """One-line reason for a failed `flatpak update`, from its output."""
    text = "\n".join(output_lines)
    if re.search(r"not enough disk space|no space left on device", text, re.I):
        free = free_space()
        where = f" (only {human(free)} free)" if free is not None else ""
        return f"Flatpak update failed: not enough disk space{where}. Free some space and try again."
    for line in reversed(output_lines):
        m = re.match(r"\s*(?:error|Error):\s*(.+)", line)
        if m:
            return "Flatpak update failed: " + m.group(1).strip()
    return "Flatpak update failed -- see the log."


# A deploy Flatpak gave up on (e.g. "No space left on device") stays behind as
# <app|runtime>/<id>/<arch>/<branch>/.<64-hex commit>-<6 chars>; Flatpak never
# deletes it, and on the laptop one was 800 MB (2026-12-04).
FAILED_DEPLOY_RE = re.compile(r"\.[0-9a-f]{64}-[A-Za-z0-9]{6}")


def failed_deploys(root, min_age=3600, now=None):
    """Leftover folders of updates that failed while being put in place,
    older than min_age seconds (so a running update's own folder is safe)."""
    import time
    now = time.time() if now is None else now
    found = []
    for kind in ("app", "runtime"):
        for d in sorted(Path(root, kind).glob("*/*/*/.*")):
            try:
                if (FAILED_DEPLOY_RE.fullmatch(d.name) and not d.is_symlink() and d.is_dir()
                        and now - d.lstat().st_mtime > min_age):
                    found.append(d)
            except OSError:
                pass
    return found


def used_bytes():
    """Disk space the user and system Flatpak installs take (files that are
    hard links of each other, as in Flatpak's repo, counted once)."""
    native = rust_engine.flatpak_bytes(SCOPES["user"], SCOPES["system"])
    if native is not None:
        return native
    seen, total = set(), 0
    for root in (SCOPES["user"], SCOPES["system"]):
        for top, dirs, files in os.walk(root):
            for name in dirs + files:
                try:
                    st = os.lstat(os.path.join(top, name))
                except OSError:
                    continue
                if (st.st_dev, st.st_ino) not in seen:
                    seen.add((st.st_dev, st.st_ino))
                    total += st.st_blocks * 512
    return total


def remove_unused_user(run, emit):
    """Deletes failed-update leftovers in the user install, then the runtimes
    and extensions no installed app uses (`flatpak uninstall --unused`; pinned
    ones such as the NVIDIA driver runtime stay). `run(cmd)` returns the exit
    code, `emit(line)` logs. Returns True when it worked."""
    for d in failed_deploys(SCOPES["user"]):
        emit(f"Deleting what's left of a Flatpak update that didn't finish: {d}")
        shutil.rmtree(d, ignore_errors=True)
    if not SCOPES["user"].exists():
        return True
    return run(["flatpak", "uninstall", "--user", "--unused", "-y", "--noninteractive"]) == 0
