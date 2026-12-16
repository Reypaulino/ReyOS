"""Experimental Rust integration. No credentials or privileged operations."""
import json
import logging
import os
import subprocess

ENGINE = "/usr/bin/reyos-connect-engine"
log = logging.getLogger("reyos-connect.rust")

def call(command, payload=None):
    if os.environ.get("REYOS_RUST_CONNECT") != "1":
        return None
    try:
        request = json.dumps(payload) if payload is not None else ""
        if len(request.encode("utf-8")) > 4 * 1024 * 1024:
            return None
        result = subprocess.run([ENGINE, command], input=request, text=True,
                                capture_output=True, timeout=4, check=True)
        if len(result.stdout) > 4 * 1024 * 1024:
            return None
        return json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError, UnicodeError):
        log.warning("Rust helper unavailable for %s; retaining legacy behavior", command)
        return None
