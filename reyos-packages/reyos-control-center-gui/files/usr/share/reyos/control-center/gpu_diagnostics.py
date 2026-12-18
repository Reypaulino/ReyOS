"""Read-only NVIDIA package/active-driver classification for Drivers page."""
import os
import subprocess

LEGACY = ("nvidia-580xx-dkms", "nvidia-580xx-utils")
OPEN = ("nvidia-open-dkms", "nvidia-utils")
KNOWN = (*LEGACY, *OPEN, "nvidia-dkms")


def _query(argv):
    try:
        return subprocess.run(argv, check=False, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None


def classify(gpus, query=_query, kernel=None):
    nv = [g for g in gpus if g["vendor"] == "nvidia"]
    hybrid = any(g["vendor"] in ("intel", "amd") for g in gpus)
    info = {"gpus": gpus, "needsNvidiaDriver": False, "nvidiaLegacy": False,
            "hybrid": hybrid, "nvidiaRestartNeeded": False,
            "nvidiaDriverState": "none", "nvidiaDriverDetail": ""}
    if not nv:
        return info
    legacy = all(g["nvidiaLegacySupported"] for g in nv)
    modern = all(g["nvidiaOpenSupported"] for g in nv)
    if not (legacy or modern):
        info.update(nvidiaDriverState="unsupported",
                    nvidiaDriverDetail="No single supported NVIDIA driver family detected. Keep the existing graphics configuration and review the PCI IDs.")
        return info
    expected = LEGACY if legacy else OPEN
    info["nvidiaLegacy"] = legacy
    result = query(["pacman", "-Qq"])
    if result is None or result.returncode != 0:
        info.update(nvidiaDriverState="unknown", nvidiaDriverDetail="Could not check installed driver packages. Refresh or review the package manager.")
        return info
    found = set(result.stdout.split()) & set(KNOWN)
    missing = set(expected) - found
    # On modern GPUs, nvidia-utils is expected. Do not confuse another
    # pinned/closed DKMS package with a verified open-DKMS install.
    unexpected = found - set(expected)
    if unexpected:
        info.update(nvidiaDriverState="review", nvidiaDriverDetail=(
            "Different NVIDIA driver packages detected (" + ", ".join(sorted(unexpected))
            + "). Expected " + " and ".join(expected)
            + ". Review before changing drivers; no automatic removal."))
        return info
    if not missing:
        active = all(g["driver"] == "nvidia" for g in nv)
        if active:
            info.update(nvidiaDriverState="active", nvidiaDriverDetail="Expected driver packages are installed and NVIDIA is the active kernel driver.")
            return info
        module = query(["modinfo", "-k", kernel or os.uname().release, "nvidia"])
        if module is None:
            info.update(nvidiaDriverState="unknown", nvidiaDriverDetail="Driver packages are installed, but running-kernel module status could not be verified.")
        elif module.returncode == 0:
            info.update(nvidiaDriverState="restart", nvidiaRestartNeeded=True,
                        nvidiaDriverDetail="The expected packages and running-kernel module are present, but NVIDIA is not bound. Save work and restart once; if still unbound, inspect DKMS and kernel logs.")
        else:
            info.update(nvidiaDriverState="review",
                        nvidiaDriverDetail="Expected packages are installed, but no NVIDIA module was found for the running kernel. Check whether a kernel update awaits reboot, and review DKMS and matching kernel headers.")
        return info
    if found:
        info.update(nvidiaDriverState="review", nvidiaDriverDetail="Only part of the expected NVIDIA driver family is installed. Review missing packages: " + ", ".join(sorted(missing)) + ".")
        return info
    if all(g["driver"] in ("nouveau", "") for g in nv):
        info.update(needsNvidiaDriver=True, nvidiaDriverState="missing",
                    nvidiaDriverDetail=("The installer intentionally leaves hybrid laptops on the open-source graphics stack. " if hybrid else "")
                    + "Install the supported " + ("580xx legacy" if legacy else "open") + " driver family if desired.")
    else:
        info.update(nvidiaDriverState="review", nvidiaDriverDetail="An NVIDIA driver appears active but the expected packages could not be found. Verify before installing another driver.")
    return info
