"""Experimental read-only bridge; Python results remain authoritative."""
import json
import os
import subprocess
import logging
from pathlib import Path

ENGINE = "/usr/bin/reyos-gaming-engine"

def compare_scan(roots, extensions, legacy):
    if os.environ.get("REYOS_RUST_GAMING_SHADOW") != "1":
        return
    try:
        request = {"roots": [str(p) for p in roots if p.is_dir()], "extensions": extensions}
        result = subprocess.run([ENGINE, "scan"], input=json.dumps(request),
                                text=True, capture_output=True, timeout=10, check=True)
        if len(result.stdout) > 32 * 1024 * 1024:
            raise ValueError("oversize response")
        data = json.loads(result.stdout)
        match = data.get("complete") is True and data.get("paths") == [str(p) for p in legacy]
        logging.info("Rust gaming scan parity: %s (%d legacy paths)", match, len(legacy))
    except (OSError, ValueError, subprocess.SubprocessError, UnicodeError):
        logging.warning("Rust gaming shadow scan unavailable; retaining Python results")
