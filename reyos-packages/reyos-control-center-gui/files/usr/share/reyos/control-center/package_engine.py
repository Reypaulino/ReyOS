"""Optional native read-only package manager; privileged actions stay unchanged."""
import json
import os
from pathlib import Path
import re
import subprocess

ENGINE = Path("/usr/bin/reyos-package-manager")
MAX_OUTPUT = 2 * 1024 * 1024
NAME_RE = re.compile(r"[a-z0-9@_+][a-z0-9@._+-]{0,254}\Z")


def valid_name(value):
    return isinstance(value, str) and NAME_RE.fullmatch(value) is not None


def valid_version(value):
    return (isinstance(value, str) and 0 < len(value) <= 255
            and not value.startswith("-") and all(33 <= ord(c) <= 126 for c in value))


def run_bounded(cmd, input_bytes=b"", limit=MAX_OUTPUT, timeout=8):
    """stdout of cmd, read with a cap while it runs (never more than limit
    bytes buffered); stderr discarded. Raises on timeout, oversize or a
    non-zero exit, and the process is always killed and reaped."""
    import selectors
    import tempfile
    import time
    with tempfile.TemporaryFile() as stdin:
        stdin.write(input_bytes)
        stdin.seek(0)
        proc = subprocess.Popen(cmd, stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        out, size = [], 0
        deadline = time.monotonic() + timeout
        try:
            with selectors.DefaultSelector() as sel:
                sel.register(proc.stdout, selectors.EVENT_READ)
                while True:
                    left = deadline - time.monotonic()
                    if left <= 0:
                        raise subprocess.TimeoutExpired(cmd, timeout)
                    if not sel.select(left):
                        continue
                    chunk = os.read(proc.stdout.fileno(), 65536)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > limit:
                        raise ValueError("oversized output")
                    out.append(chunk)
            if proc.wait(max(0.1, deadline - time.monotonic())) != 0:
                raise subprocess.CalledProcessError(proc.returncode, cmd)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            proc.stdout.close()
    return b"".join(out)


def _call(command, *args, input_text=None, timeout=8, validate):
    if os.environ.get("REYOS_PACKAGE_MANAGER_LEGACY") == "1" or not ENGINE.is_file():
        return None
    try:
        stdout = run_bounded([str(ENGINE), command, *args],
                             (input_text or "").encode("utf-8"), MAX_OUTPUT, timeout)
        payload = json.loads(stdout.decode("utf-8"))
        if (not isinstance(payload, dict) or type(payload.get("schema")) is not int
                or payload["schema"] != 1 or not validate(payload)):
            return None
        return payload
    except (OSError, ValueError, subprocess.SubprocessError, TypeError, UnicodeDecodeError,
            RecursionError):
        return None


def _list(p, key, limit, validate):
    return (set(p) == {"schema", key} and isinstance(p[key], list)
            and len(p[key]) <= limit and all(validate(item) for item in p[key]))


def search(query):
    if not isinstance(query, str) or len(query.encode("utf-8")) > 1024:
        return None
    def row(item):
        return (isinstance(item, dict) and set(item) == {"name", "version"}
                and valid_name(item["name"]) and valid_version(item["version"]))
    p = _call("search", query, validate=lambda p: _list(p, "packages", 60, row))
    return None if p is None else p["packages"]


def _names(command):
    p = _call(command, validate=lambda p: _list(p, "names", 50000, valid_name))
    return None if p is None else p["names"]


def installed_names():
    return _names("installed-names")


def orphan_names():
    # Display only. The privileged remove-orphans action recomputes its own
    # candidates and applies its existing protected-package rules.
    return _names("orphans")


def cache_bytes():
    p = _call("cache", validate=lambda p: set(p) == {"schema", "bytes"}
              and type(p["bytes"]) is int and 0 <= p["bytes"] < 2**64)
    return None if p is None else p["bytes"]


def installed_flatpaks():
    def row(item):
        return (isinstance(item, dict) and set(item) == {"appId", "name", "version", "scope"}
                and isinstance(item["appId"], str) and 0 < len(item["appId"]) <= 255
                and all(isinstance(item[k], str) and len(item[k]) <= limit
                        for k, limit in (("name", 1024), ("version", 255)))
                and item["scope"] in ("user", "system"))
    p = _call("flatpaks", timeout=22, validate=lambda p: _list(p, "apps", 10000, row))
    if p is None:
        return None
    apps = {}
    for item in p["apps"]:
        if item["appId"] in apps:
            return None
        apps[item["appId"]] = {k: item[k] for k in ("name", "version", "scope")}
    return apps


def plan_updates(remote):
    """Use exact Arch vercmp via native planner; return None on any failure."""
    if len(remote) > 4096 or not all(valid_name(n) and valid_version(v) for n, v in remote.items()):
        return None
    raw = "".join(f"{n}\t{v}\n" for n, v in remote.items())
    if len(raw.encode("utf-8")) > MAX_OUTPUT:
        return None
    def row(item):
        return (isinstance(item, dict) and set(item) == {"package", "installed", "version"}
                and valid_name(item["package"]) and valid_version(item["installed"])
                and valid_version(item["version"])
                and remote.get(item["package"]) == item["version"]
                and item["installed"] != item["version"])
    p = _call("plan-updates", input_text=raw, timeout=35,
              validate=lambda p: _list(p, "updates", len(remote), row))
    if p is None:
        return None
    by_name = {u["package"]: u for u in p["updates"]}
    if len(by_name) != len(p["updates"]):
        return None
    # Preserve the order of the existing repository input.
    return [by_name[name] for name in remote if name in by_name]
