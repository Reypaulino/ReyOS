"""Explicit, user-initiated KDE-Connect-device <-> Bluetooth-device links.

Never auto-merged on a name-similarity guess (spec: "if identity matching
is uncertain, do not automatically merge devices incorrectly"). A link only
exists here once the user has explicitly chosen it in the "Link Devices"
workflow.
"""
import json
import os
import tempfile
from pathlib import Path

LINKS_PATH = Path.home() / ".config" / "reyos-connect" / "linked-devices.json"


def _load():
    try:
        return json.loads(LINKS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _save(data):
    LINKS_PATH.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Same format, private atomic replacement. Do not erase corrupt input.
    if LINKS_PATH.exists():
        previous = json.loads(LINKS_PATH.read_text(encoding="utf-8"))
        if not isinstance(previous, dict):
            raise ValueError("Invalid existing device links")
    from providers.rust_engine import call
    if call("validate-links", data) is False:
        raise ValueError("Invalid device link")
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
    data = _load()
    data[kdeconnect_device_id] = bluetooth_mac
    _save(data)


def unlink(kdeconnect_device_id):
    data = _load()
    if data.pop(kdeconnect_device_id, None) is not None:
        _save(data)
