"""Qt-free privileged-operation-free adapter for the native health report."""
import json
import os
import subprocess
import time

import gpu_diagnostics

ENGINE = "/usr/bin/reyos-system-services"
CHECKS = ("root", "boot", "space", "kernel", "packages")
STATES = {"ok", "review", "unknown"}


def _unavailable(message):
    return {"schema": 1, "memory": None, "checks": [
        {"id": key, "state": "unknown", "detail": message} for key in CHECKS
    ]}


# The whole scan (native report plus graphics checks) finishes within this,
# so closing Control Center mid-scan never waits longer.
SCAN_BUDGET = 24
NATIVE_SHARE = 18  # the rest is kept for the graphics checks


def _native(timeout=NATIVE_SHARE):
    # Native commands also have per-check deadlines. No shell, sudo, or writes.
    return subprocess.run([ENGINE, "health"], capture_output=True, text=True,
                          errors="replace", timeout=timeout, env={**os.environ, "LC_ALL": "C"})


def _deadline_query(deadline, clock=time.monotonic):
    """gpu_diagnostics' query with the scan's remaining time; once that is
    used up, every further check reports itself unavailable (None)."""
    def query(argv):
        left = deadline - clock()
        if left < 0.5:
            return None
        try:
            return subprocess.run(argv, check=False, capture_output=True, text=True, errors="replace",
                                  timeout=min(5, left), env={**os.environ, "LC_ALL": "C"})
        except (OSError, subprocess.SubprocessError):
            return None
    return query


def _count(value):
    return type(value) is int and 0 <= value < 2**53


def _memory_valid(mem):
    if not isinstance(mem, dict) or mem.get("schema") != 1:
        return False
    if not all(_count(mem.get(k)) for k in ("timestamp", "memTotalKiB", "memAvailableKiB", "memUsedKiB")):
        return False
    if mem["memTotalKiB"] <= 0 or mem["memAvailableKiB"] > mem["memTotalKiB"] or mem["memUsedKiB"] != mem["memTotalKiB"] - mem["memAvailableKiB"]:
        return False
    procs = mem.get("processes")
    return isinstance(procs, list) and len(procs) <= 10 and all(
        isinstance(p, dict) and isinstance(p.get("name"), str)
        and all(_count(p.get(k)) for k in ("pid", "startTicks", "rssKiB"))
        and (p.get("pssKiB") is None or _count(p["pssKiB"]))
        for p in procs
    )


def validate(result):
    if result.returncode != 0 or len(result.stdout) > 65536:
        raise ValueError("Native health check failed")
    data = json.loads(result.stdout)
    if not isinstance(data, dict) or data.get("schema") != 1 or not isinstance(data.get("checks"), list):
        raise ValueError("Unsupported health report")
    checked = {}
    for row in data["checks"]:
        if not isinstance(row, dict) or row.get("id") not in CHECKS or row["id"] in checked or row.get("state") not in STATES or not isinstance(row.get("detail"), str):
            raise ValueError("Invalid health check")
        checked[row["id"]] = {"id": row["id"], "state": row["state"], "detail": row["detail"][:512]}
    if set(checked) != set(CHECKS):
        raise ValueError("Incomplete health report")
    memory = data.get("memory")
    if memory is not None and not _memory_valid(memory):
        memory = None
    return {"schema": 1, "memory": memory, "checks": [checked[key] for key in CHECKS]}


def compare_memory(previous, current):
    """Only match PID + start ticks. RSS can share memory; growth isn't a leak."""
    if not _memory_valid(previous) or not _memory_valid(current):
        return []
    if not 0 < current["timestamp"] - previous["timestamp"] <= 3600:
        return []
    old = {(p["pid"], p["startTicks"]): p for p in previous["processes"]}
    changes = []
    for p in current["processes"]:
        before = old.get((p["pid"], p["startTicks"]))
        if not before:
            continue
        key = "pssKiB" if p.get("pssKiB") is not None and before.get("pssKiB") is not None else "rssKiB"
        delta = p[key] - before[key]
        if delta > 0:
            changes.append({"name": p["name"], "pid": p["pid"], "deltaKiB": delta, "metric": key[:3].upper()})
    return sorted(changes, key=lambda p: -p["deltaKiB"])


def collect(previous=None, run=None, gpu_probe=None, clock=time.monotonic):
    deadline = clock() + SCAN_BUDGET
    if run is None:
        run = lambda: _native(timeout=min(NATIVE_SHARE, max(0.5, deadline - clock())))
    if gpu_probe is None:
        gpu_probe = lambda: gpu_diagnostics.probe(query=_deadline_query(deadline, clock))
    try:
        report = validate(run())
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError):
        report = _unavailable("Native System Health is unavailable or timed out. Verify the matching system-services package.")
    report["growth"] = compare_memory(previous, report["memory"])
    try:
        driver = gpu_probe()
        state = driver["nvidiaDriverState"]
        category = ("ok" if state == "active" or (state == "none" and driver["gpus"])
                    else "unknown" if state in ("unknown", "none") else "review")
        report["checks"].append({"id": "graphics", "state": category,
                                 "detail": driver["nvidiaDriverDetail"] or
                                 ("No NVIDIA GPU detected; no NVIDIA package required." if driver["gpus"] else "No PCI graphics device detected.")})
        # PCI IDs and active kernel driver only; no serials or host identity.
        report["graphics"] = [{k: g.get(k, "") for k in ("vendorId", "deviceId", "driver")} for g in driver["gpus"]]
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError):
        report["checks"].append({"id": "graphics", "state": "unknown",
                                 "detail": "Graphics status unavailable."})
        report["graphics"] = []
    return report


SHARED_MEMORY_FIELDS = ("schema", "timestamp", "memTotalKiB", "memAvailableKiB", "memUsedKiB", "cachedKiB",
                        "buffersKiB", "reclaimableKiB", "shmemKiB", "swapTotalKiB", "swapFreeKiB")


def share_text(report):
    """Explicit clipboard export: omit process names, PIDs, and per-process data."""
    mem = report.get("memory")
    return json.dumps({"schema": 1, "checks": report.get("checks", []),
                       "graphics": report.get("graphics", []),
                       # Allowlist: a future field in the native report isn't exported unseen.
                       "memory": {k: mem[k] for k in SHARED_MEMORY_FIELDS if k in mem} if mem else None},
                      ensure_ascii=True, indent=2)
