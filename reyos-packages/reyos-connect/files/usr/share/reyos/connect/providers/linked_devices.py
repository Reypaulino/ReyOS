"""Explicit, user-initiated KDE Connect/Bluetooth links (no automatic pairing)."""
import fcntl
import json
import os
import re
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path

LINKS_PATH = Path.home() / ".config" / "reyos-connect" / "linked-devices.json"


def _read():
    try:
        data = json.loads(LINKS_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict) or not all(isinstance(k, str) and isinstance(v, str)
                                            for k, v in data.items()):
        raise ValueError("Invalid existing device links")
    return data


def _load():
    try:
        return _read()
    except (OSError, ValueError):
        return {}


@contextmanager
def _locked():
    LINKS_PATH.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = LINKS_PATH.with_name(".linked-devices.lock")
    fd = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("Invalid link lock file")
        os.fchmod(fd, 0o600)
        # The Qt UI must not wait on another instance holding the file lock.
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def _save(data):
    fd, temporary = tempfile.mkstemp(prefix=".linked-", dir=LINKS_PATH.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, LINKS_PATH)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def all_links():
    return _load()


def get_linked_mac(kdeconnect_device_id):
    return _load().get(kdeconnect_device_id)


def link(kdeconnect_device_id, bluetooth_mac):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,256}", kdeconnect_device_id):
        raise ValueError("Invalid KDE Connect device ID")
    if not re.fullmatch(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", bluetooth_mac):
        raise ValueError("Invalid Bluetooth address")
    with _locked():
        data = _read()  # Refuse to overwrite a damaged or unreadable file.
        data[kdeconnect_device_id] = bluetooth_mac
        _save(data)


def unlink(kdeconnect_device_id):
    with _locked():
        data = _read()
        if data.pop(kdeconnect_device_id, None) is not None:
            _save(data)
