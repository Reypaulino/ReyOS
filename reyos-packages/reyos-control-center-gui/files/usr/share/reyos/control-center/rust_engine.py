"""Opt-in read-only Rust backend. Never run a shell or request privileges."""
import json
import logging
import os
import subprocess
from pathlib import Path

ENGINE = "/usr/bin/reyos-control-center-engine"
ENABLED = os.environ.get("REYOS_RUST_CONTROL_CENTER") == "1"
_LOG = logging.getLogger(__name__)
_failed = set()


def _call(command, *args, timeout, validate, max_output=4096):
    if not ENABLED or command in _failed:
        return None
    try:
        result = subprocess.run(
            [ENGINE, command, *map(str, args)],
            check=True, capture_output=True, text=True, timeout=timeout,
        )
        if len(result.stdout) > max_output:
            raise ValueError("oversized response")
        payload = json.loads(result.stdout)
        if (not isinstance(payload, dict) or type(payload.get("schema")) is not int
                or payload["schema"] != 1 or not validate(payload)):
            raise ValueError("unexpected engine response")
        del payload["schema"]
        return payload
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, OverflowError):
        # A failed capability stays on the known-good implementation until
        # restart. Do not keep respawning a missing or incompatible helper.
        _failed.add(command)
        _LOG.warning("Rust Control Center %s unavailable; using Python fallback", command)
        return None


def _integer(value, maximum):
    return type(value) is int and 0 <= value <= maximum


def _valid_stats(p):
    limits = {
        "memUsed": 2**53 - 1, "memTotal": 2**53 - 1, "memPct": 100,
        "swapUsed": 2**53 - 1, "swapTotal": 2**53 - 1, "swappiness": 200,
    }
    expected = set(limits) | {"schema", "cpu", "governor", "swapStatus", "uptime"}
    if set(p) != expected:
        return False
    if not all(_integer(p.get(k), cap) for k, cap in limits.items()):
        return False
    if p["memUsed"] > p["memTotal"] or p["swapUsed"] > p["swapTotal"]:
        return False
    cpu = p["cpu"]
    return (type(cpu) in (int, float) and 0 <= cpu <= 100
            and p["swapStatus"] in ("ON", "OFF")
            and all(isinstance(p.get(k), str) and len(p[k]) <= 120
                    for k in ("governor", "uptime")))


def sample_stats():
    # The native sample sleeps for 200 ms. Keep shutdown bounded.
    return _call("stats", timeout=0.6, validate=_valid_stats)


def flatpak_bytes(user, system):
    payload = _call(
        "disk-usage", Path(user).absolute(), Path(system).absolute(),
        timeout=30,
        validate=lambda p: set(p) == {"schema", "bytes"}
        and _integer(p["bytes"], 2**64 - 1),
    )
    return None if payload is None else payload["bytes"]


def _bounded_string(value, maximum=1024):
    return isinstance(value, str) and len(value) <= maximum


def _valid_network(p):
    def rows(value, keys):
        return (isinstance(value, list) and len(value) <= 2048
                and all(isinstance(row, dict) and set(row) == keys
                        and all(_bounded_string(v) for v in row.values()) for row in value))
    return (set(p) == {"schema", "addresses", "gateway", "ports"}
            and _bounded_string(p["gateway"])
            and rows(p["addresses"], {"iface", "address"})
            and rows(p["ports"], {"proto", "address"}))


def network_info():
    return _call("network", timeout=3, validate=_valid_network, max_output=262144)


def about_info():
    keys = {"osName", "kernel", "arch", "hostname", "cpuModel", "gpuModel"}
    return _call("about", timeout=3,
                 validate=lambda p: set(p) == keys | {"schema"}
                 and all(_bounded_string(p[k]) for k in keys),
                 max_output=8192)
