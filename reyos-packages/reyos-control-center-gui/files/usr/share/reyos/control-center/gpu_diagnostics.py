"""Read-only NVIDIA package/active-driver classification for Drivers page."""
import json
import os
import re
import subprocess
from pathlib import Path

LEGACY = ("nvidia-580xx-dkms", "nvidia-580xx-utils")
OPEN = ("nvidia-open-dkms", "nvidia-utils")
# Every NVIDIA kernel-module package (DKMS and prebuilt); any not in the
# expected family means manual review, never a second driver install.
KNOWN = (*LEGACY, *OPEN, "lib32-nvidia-utils", "lib32-nvidia-580xx-utils", "nvidia-dkms", "nvidia", "nvidia-lts", "nvidia-open", "nvidia-open-lts",
         "nvidia-beta-dkms", "nvidia-open-beta-dkms", "nvidia-470xx-dkms", "nvidia-390xx-dkms")


def _query(argv):
    try:
        return subprocess.run(argv, check=False, capture_output=True, text=True, errors="replace", timeout=5, env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.SubprocessError):
        return None


NATIVE = Path("/usr/bin/reyos-system-services")
SLOT = re.compile(r"^(?:[0-9a-f]{4}:)?[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]$")
PCI_ID = re.compile(r"^[0-9a-f]{4}$")
VENDORS = {"8086": "intel", "1002": "amd", "10de": "nvidia"}


def _legacy_inventory(output):
    """Parse numerical class IDs and PCI IDs, not translated marketing names."""
    rows = []
    current = None
    for line in output.splitlines():
        if line and not line[0].isspace():
            current = None
            # lspci -Dnnk includes the domain and class as [03xx].
            match = re.match(r"^(\S+)\s+.*?\[([0-9a-f]{4})\]:\s+(.*)$", line, re.I)
            if not match:
                raise ValueError("Incomplete PCI inventory")
            slot, cls, description = match.groups()
            if not cls.lower().startswith("03"):
                continue
            ids = re.search(r"\[([0-9a-f]{4}):([0-9a-f]{4})\]", description, re.I)
            if not ids or not SLOT.fullmatch(slot.lower()):
                raise ValueError("Incomplete display PCI inventory")
            vendor_id, device_id = (x.lower() for x in ids.groups())
            device = int(device_id, 16)
            current = {"slot": slot.lower(), "vendor": VENDORS.get(vendor_id, "other"),
                       "vendorId": vendor_id, "deviceId": device_id,
                       "model": description, "driver": "",
                       "nvidiaOpenSupported": vendor_id == "10de" and device >= 0x1e00,
                       "nvidiaLegacySupported": vendor_id == "10de" and 0x1340 <= device < 0x1e00}
            rows.append(current)
        elif current is not None and line.strip().startswith("Kernel driver in use:"):
            current["driver"] = line.partition(":")[2].strip()
    return rows


def _native_inventory(query):
    result = query([str(NATIVE), "gpu-inventory"])
    if result is None or result.returncode != 0:
        raise ValueError("Native PCI inventory unavailable")
    data = json.loads(result.stdout)
    if not isinstance(data, dict) or data.get("schema") != 1 or not isinstance(data.get("gpus"), list):
        raise ValueError("Invalid PCI inventory")
    rows = data["gpus"]
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or not all(isinstance(row.get(key), str) for key in ("slot", "vendorId", "deviceId", "driver", "vendor")):
            raise ValueError("Invalid graphics record")
        if not SLOT.fullmatch(row["slot"]) or row["slot"] in seen or not PCI_ID.fullmatch(row["vendorId"]) or not PCI_ID.fullmatch(row["deviceId"]):
            raise ValueError("Invalid graphics ID")
        if row["vendor"] != VENDORS.get(row["vendorId"], "other"):
            raise ValueError("Invalid graphics vendor")
        device = int(row["deviceId"], 16)
        for key, expected in (("nvidiaLegacySupported", row["vendorId"] == "10de" and 0x1340 <= device < 0x1e00),
                              ("nvidiaOpenSupported", row["vendorId"] == "10de" and device >= 0x1e00)):
            if row.get(key) is not expected:
                raise ValueError("Inconsistent driver policy")
        seen.add(row["slot"])
        row["model"] = f'{row["vendor"].upper()} GPU [{row["vendorId"]}:{row["deviceId"]}]'
    # Friendly names are optional; use only exact slot and vendor/device matches.
    listing = query(["/usr/bin/lspci", "-Dnnk"])
    if listing is not None and listing.returncode == 0:
        try:
            names = {r["slot"]: r for r in _legacy_inventory(listing.stdout)}
            for row in rows:
                name = names.get(row["slot"])
                if name and (name["vendorId"], name["deviceId"]) == (row["vendorId"], row["deviceId"]):
                    row["model"] = name["model"]
        except ValueError:
            pass
    return rows


def probe(query=_query, native_available=None):
    if native_available is None:
        native_available = NATIVE.is_file()
    try:
        if native_available:
            gpus = _native_inventory(query)
        else:
            listing = query(["/usr/bin/lspci", "-Dnnk"])
            if listing is None or listing.returncode != 0:
                raise ValueError("PCI inventory unavailable")
            gpus = _legacy_inventory(listing.stdout)
        return classify(gpus, query)
    except (ValueError, KeyError, TypeError, OSError):
        info = classify([])
        info.update(nvidiaDriverState="unknown", nvidiaDriverDetail="Graphics detection could not be completed. No driver installation offered; refresh or review System Health.")
        return info


def classify(gpus, query=_query, kernel=None):
    nv = [g for g in gpus if g["vendor"] == "nvidia"]
    hybrid = any(g["vendor"] in ("intel", "amd") for g in gpus)
    info = {"gpus": gpus, "needsNvidiaDriver": False, "nvidiaLegacy": False,
            "hybrid": hybrid, "nvidiaRestartNeeded": False,
            "nvidiaDriverState": "none", "nvidiaDriverDetail": "", "expectedPackagesPresent": False}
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
    matching_lib32 = "lib32-nvidia-580xx-utils" if legacy else "lib32-nvidia-utils"
    unexpected = found - set(expected) - {matching_lib32}
    if unexpected:
        info.update(nvidiaDriverState="review", nvidiaDriverDetail=(
            "Different NVIDIA driver packages detected (" + ", ".join(sorted(unexpected))
            + "). Expected " + " and ".join(expected)
            + ". Review before changing drivers; no automatic removal."))
        return info
    if not missing:
        info["expectedPackagesPresent"] = True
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
    not_active = all(g["driver"] in ("nouveau", "") for g in nv)
    if found and not_active:
        # Part of the right family (e.g. nvidia-utils alone) and no NVIDIA
        # kernel driver: installing completes the same family, so offer it.
        info.update(needsNvidiaDriver=True, nvidiaDriverState="partial",
                    nvidiaDriverDetail="Only part of the supported " + ("580xx legacy" if legacy else "open")
                    + " NVIDIA driver is installed (missing " + ", ".join(sorted(missing))
                    + "). Install to complete it.")
        return info
    if found:
        info.update(nvidiaDriverState="review", nvidiaDriverDetail="Only part of the expected NVIDIA driver family is installed. Review missing packages: " + ", ".join(sorted(missing)) + ".")
        return info
    if not_active:
        info.update(needsNvidiaDriver=True, nvidiaDriverState="missing",
                    nvidiaDriverDetail=("The installer intentionally leaves hybrid laptops on the open-source graphics stack. " if hybrid else "")
                    + "Install the supported " + ("580xx legacy" if legacy else "open") + " driver family if desired.")
    else:
        info.update(nvidiaDriverState="review", nvidiaDriverDetail="An NVIDIA driver appears active but the expected packages could not be found. Verify before installing another driver.")
    return info


KERNEL_RELEASE = {"linux": re.compile(r"^\d+\.\d+(\.\d+)?-arch\d+-\d+$"),
                  "linux-lts": re.compile(r"^\d+\.\d+(\.\d+)?-\d+-lts$")}


def running_kernel_package(query=_query, release=None):
    """The package that provides the running kernel: "linux", "linux-lts",
    something else, or None if it can't be told."""
    release = release or os.uname().release
    if not re.fullmatch(r"[0-9A-Za-z._+-]{1,64}", release) or release in (".", ".."):
        return None
    owner = query(["/usr/bin/pacman", "-Qqo", "/usr/lib/modules/" + release + "/vmlinuz"])
    if owner is not None and owner.returncode == 0 and owner.stdout.strip():
        return owner.stdout.split()[0]
    # Kernel updated but not restarted yet: its module folder is gone. Arch's
    # own release naming tells the standard and LTS kernels apart.
    if owner is not None and not Path("/usr/lib/modules/" + release).exists():
        for name, pattern in KERNEL_RELEASE.items():
            if pattern.match(release):
                return name
    return None


def install_plan(info, query=_query, release=None):
    """Only existing supported package families; use effective repo/kernel data."""
    if not info.get("needsNvidiaDriver"):
        raise ValueError(info.get("nvidiaDriverDetail") or "No supported missing NVIDIA driver detected.")
    repos = query(["/usr/bin/pacman-conf", "--repo-list"])
    installed = query(["/usr/bin/pacman", "-Qq"])
    if repos is None or repos.returncode != 0 or installed is None or installed.returncode != 0:
        raise ValueError("Could not verify package repositories or installed kernels; no installation started.")
    names = set(installed.stdout.split())
    kernels = [name for name in ("linux", "linux-lts") if name in names]
    if not kernels:
        raise ValueError("No supported ReyOS standard/LTS kernel package found; review kernel headers before installing NVIDIA.")
    running = running_kernel_package(query, release)
    if running not in kernels:
        raise ValueError("The running kernel (" + (release or os.uname().release)
                         + ") is not ReyOS's standard or LTS kernel, so a driver module for it can't be "
                         "guaranteed. Start ReyOS with the standard or LTS kernel, then install; no installation started.")
    legacy = info["nvidiaLegacy"]
    pkgs = list(LEGACY if legacy else OPEN)
    if "multilib" in repos.stdout.split():
        pkgs.append("lib32-nvidia-580xx-utils" if legacy else "lib32-nvidia-utils")
    if info["hybrid"]:
        pkgs.append("nvidia-prime")
    pkgs.extend(name + "-headers" for name in kernels)
    return pkgs
