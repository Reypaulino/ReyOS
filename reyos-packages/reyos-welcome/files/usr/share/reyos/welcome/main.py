#!/usr/bin/env python3
import configparser
import json
import os
import re
import sys
import subprocess
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot, QThread, QUrl, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QIcon
from PySide6.QtQml import QQmlApplicationEngine

APP_DIR = Path(__file__).resolve().parent
LOG_FILE = Path.home() / ".cache" / "reyos-welcome.log"
REYOS_ADMIN = "/usr/share/reyos/bin/reyos-admin"  # from reyos-control-center-gui
CONTROL_CENTER = Path("/usr/share/reyos/control-center")
LOOKS_DIR = Path("/usr/share/reyos/looks")
LOOK_ID_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")
NVIDIA_FIRSTBOOT_DONE = Path("/var/lib/reyos/nvidia-firstboot.done")
LOG_FILE.parent.mkdir(parents=True, exist_ok=True)


def _reyos_accent_color():
    # ReyOSStyle.qml's accent used to be hardcoded to the copper default,
    # so switching Looks (Control Center) never updated this app. kdeglobals
    # only carries real Colors:Selection values after plasma-apply-colorscheme
    # has run at least once; the copper default covers the pre-branding case.
    try:
        out = subprocess.run(
            ["kreadconfig6", "--file", "kdeglobals", "--group", "Colors:Selection", "--key", "DecorationFocus"],
            capture_output=True, text=True, timeout=2,
        ).stdout.strip()
        r, g, b = (int(x) for x in out.split(","))
        return QColor(r, g, b)
    except Exception:
        return QColor("#C97932")

# Per-app, not per-category — each checkbox in SoftwarePage.qml installs
# exactly one of these, not a whole bundle. IDs here must match the "id"
# fields in SoftwarePage.qml's groups model.
APP_PACMAN = {
    "reyos-reader": "reyos-reader",
    "steam": "steam",
    "lutris": "lutris",
    "retroarch": "retroarch",
    "perf-tools": "gamemode lib32-gamemode mangohud lib32-mangohud",
    "wine": "wine wine-mono wine-gecko winetricks",
    "docker": "docker",
    "neovim": "neovim",
    "base-devel": "base-devel",
    # Optional Alpha app from ReyOS's own repo (installed via install-reyos).
    "reyos-device-preview": "reyos-device-preview",
    # Chrome itself is AUR-only (proprietary, not on Flathub or official repos) —
    # Chromium is the closest official-repo equivalent, same engine.
    "chromium": "chromium",
    "gimp": "gimp",
    "krita": "krita",
    "obs-studio": "obs-studio",
    # okular/gwenview (PDF+image viewing) already ship in the base image —
    # LibreOffice is the one genuinely heavy piece worth keeping opt-in.
    "libreoffice": "libreoffice-fresh",
    "btop": "btop",
    "partitionmanager": "partitionmanager",
    "fwupd": "fwupd",
    "filelight": "filelight",
    "bleachbit": "bleachbit",
}
APP_FLATPAK = {
    "vscode": "com.visualstudio.code",
    "brave": "com.brave.Browser",
    # Opera GX specifically is AUR-only (not on Flathub); regular Opera stands in for it.
    "opera": "com.opera.Opera",
    # Remote help. AnyDesk can't share a Wayland screen yet; RustDesk can.
    "rustdesk": "com.rustdesk.RustDesk",
    "anydesk": "com.anydesk.Anydesk",
}


def _rgb_hex(value, fallback):
    try:
        r, g, b = (int(x) for x in value.split(",")[:3])
        return f"#{r:02x}{g:02x}{b:02x}"
    except (ValueError, AttributeError):
        return fallback


def _current_look_id():
    try:
        out = subprocess.run(["kreadconfig6", "--file", "kdeglobals", "--group", "ReyOS", "--key", "Look"],
                             capture_output=True, text=True, timeout=2).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        out = ""
    return out if LOOK_ID_RE.fullmatch(out) and (LOOKS_DIR / out / "colors.colors").is_file() else "copper"


def looks_info():
    """The Looks ReyOS ships (reyos-looks), for the Look step's swatches."""
    looks = []
    if not LOOKS_DIR.is_dir():
        return looks
    current = _current_look_id()
    for look_dir in sorted(LOOKS_DIR.iterdir()):
        colors = look_dir / "colors.colors"
        if not LOOK_ID_RE.fullmatch(look_dir.name) or not colors.is_file():
            continue
        parser = configparser.ConfigParser(strict=False, interpolation=None)
        try:
            parser.read(colors)
        except configparser.Error:
            continue
        name = parser.get("General", "Name", fallback=look_dir.name.capitalize())
        looks.append({
            "id": look_dir.name,
            "name": name.removeprefix("ReyOS ").strip() or look_dir.name.capitalize(),
            "accent": _rgb_hex(parser.get("Colors:Button", "DecorationFocus", fallback=""), "#c97932"),
            "background": _rgb_hex(parser.get("Colors:Window", "BackgroundNormal", fallback=""), "#15110e"),
            "current": look_dir.name == current,
        })
    # Copper (the ReyOS default) first, the rest alphabetical.
    looks.sort(key=lambda l: (l["id"] != "copper", l["id"]))
    return looks


FIRSTBOOT_UNITS = ("reyos-nvidia-firstboot.timer", "reyos-nvidia-firstboot.service")
SYSTEMD_UNIT_DIRS = (Path("/etc/systemd/system"), Path("/run/systemd/system"), Path("/usr/lib/systemd/system"))


def _firstboot_state():
    """reyos-nvidia-firstboot (enabled by the installer on NVIDIA-only
    Turing+ machines) installs the driver on its own a couple of minutes after
    the first boot. Returns "none", "pending" (timer still due) or "running".
    Only a confirmed answer counts as "none": Welcome must never start a
    second driver install next to it."""
    if NVIDIA_FIRSTBOOT_DONE.exists():
        return "none"
    if not any((d / unit).exists() for d in SYSTEMD_UNIT_DIRS for unit in FIRSTBOOT_UNITS):
        return "none"  # not installed on this system at all
    def state(*args):
        r = subprocess.run(["systemctl", *args], capture_output=True, text=True, timeout=5)
        return r.stdout.strip()
    try:
        service = state("is-active", "reyos-nvidia-firstboot.service")
        if service in ("active", "activating", "deactivating", "reloading", "refreshing"):
            return "running"
        enabled = state("is-enabled", "reyos-nvidia-firstboot.timer")
        timer = state("is-active", "reyos-nvidia-firstboot.timer")
    except (OSError, subprocess.SubprocessError):
        return "pending"
    # Units present: only an explicit "not enabled and not armed" is safe.
    if (service in ("inactive", "failed") and enabled in ("disabled", "masked", "masked-runtime")
            and timer in ("inactive", "failed")):
        return "none"
    return "pending"


def _firstboot_driver_pending():
    return _firstboot_state() != "none"


def _installed_nvidia_lib32():
    """The 32-bit NVIDIA library matching the installed NVIDIA userspace
    driver, or None (same rule as Control Center's Steam install)."""
    for nv, lib32 in (("nvidia-580xx-utils", "lib32-nvidia-580xx-utils"),
                      ("nvidia-utils", "lib32-nvidia-utils")):
        r = subprocess.run(["pacman", "-Qq", "--", nv], capture_output=True, text=True)
        if r.stdout.split() == [nv]:
            return lib32
    return None


def _gpu_diagnostics():
    # Control Center's read-only driver classifier (reyos-control-center-gui,
    # a dependency): the same rules its Drivers page uses.
    if str(CONTROL_CENTER) not in sys.path:
        sys.path.append(str(CONTROL_CENTER))
    import gpu_diagnostics
    return gpu_diagnostics


def driver_status():
    """What the Drivers step shows. offer=True only when Control Center's
    Drivers page would offer the same install."""
    try:
        gd = _gpu_diagnostics()
        info = gd.probe()
    except Exception as exc:  # missing/older Control Center: show, don't offer
        return {"state": "unknown", "offer": False, "gpus": [], "detail": f"Graphics detection is unavailable ({exc.__class__.__name__}). Use Control Center > Drivers later."}
    gpus = []
    for g in info.get("gpus", []):
        vendor = {"nvidia": "NVIDIA", "amd": "AMD", "intel": "Intel"}.get(g.get("vendor"), "Other")
        model = g.get("model") or ""
        gpus.append({"vendor": vendor, "model": model})
    state = info.get("nvidiaDriverState", "none")
    offer = bool(info.get("needsNvidiaDriver"))
    if offer and _firstboot_driver_pending():
        return {"state": "auto", "offer": False, "gpus": gpus, "hybrid": bool(info.get("hybrid")),
                "detail": "ReyOS is installing the NVIDIA driver for you in the background. It is used after your next restart."}
    return {"state": state, "offer": offer, "gpus": gpus, "hybrid": bool(info.get("hybrid")),
            "detail": info.get("nvidiaDriverDetail", "")}


def nvidia_install_plan():
    """Package list for the NVIDIA driver, re-checked at install time."""
    gd = _gpu_diagnostics()
    info = gd.probe()
    if not info.get("needsNvidiaDriver"):
        raise ValueError(info.get("nvidiaDriverDetail") or "No supported missing NVIDIA driver detected.")
    if _firstboot_driver_pending():
        raise ValueError("ReyOS is already installing the NVIDIA driver in the background.")
    return list(gd.install_plan(info))


def backup_status():
    """Automatic snapshots (reyos-base's reyos-snapshots) and the root
    filesystem: btrfs installs get them automatically, ext4 needs Timeshift."""
    fstype = ""
    try:
        fstype = subprocess.run(["findmnt", "-no", "FSTYPE", "/"], capture_output=True,
                                text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    status = {}
    try:
        out = subprocess.run(["/usr/share/reyos/bin/reyos-snapshots", "status"],
                             capture_output=True, text=True, timeout=10).stdout
        status = json.loads(out.strip().splitlines()[-1])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        status = {}
    # Timeshift set up by hand (rsync mode, e.g. an ext4 install): snapshots
    # still happen before updates, just not the automatic btrfs kind.
    timeshift = False
    try:
        timeshift = bool(json.loads(Path("/etc/timeshift/timeshift.json").read_text()).get("backup_device_uuid"))
    except (OSError, ValueError, AttributeError):
        pass
    return {"on": bool(status.get("on")), "keep": int(status.get("keep", 0) or 0),
            "btrfs": fstype == "btrfs", "fstype": fstype, "timeshift": timeshift}


class InfoWorker(QThread):
    ready = Signal("QVariantMap")

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        self.ready.emit(self.fn())


def _look_to_apply(chosen):
    """The Look to re-apply after branding, or "". Branding sets the Copper
    color scheme, so a non-Copper Look must be re-applied even when nothing
    was picked (Skip, or Welcome reopened)."""
    current = _current_look_id()
    look = chosen if LOOK_ID_RE.fullmatch(chosen or "") else current
    if (look == "copper" and current == "copper") or not (LOOKS_DIR / look / "colors.colors").is_file():
        return ""
    return look


def _branding_command(look):
    """Branding, the optional KDE customization, then the Look through
    Control Center's own code -- one sequence, so nothing that runs after
    it (Check for Updates) can race the Look."""
    branding = "/usr/share/reyos/bin/reyos-apply-branding.sh"
    custom = (Path.home() / ".config" / "reyos-kde-customization-requested").exists()
    if not custom and not look:
        return [branding]
    chain = branding
    if custom:
        chain += (" && /usr/share/reyos/kde/reyos-apply-customization.sh"
                  " && rm -f ~/.config/reyos-kde-customization-requested")
    if not look:
        return ["/bin/bash", "-c", chain]
    # The Look id travels as a positional argument ($1), never inside the script.
    script = ("{ " + chain + "; }; rc=$?; "
              "echo \"=== applying Look $1 ===\"; "
              f"/usr/bin/python3 {CONTROL_CENTER / 'main.py'} --apply-look \"$1\" || {{ [ $rc -eq 0 ] && rc=1; }}; "
              "exit $rc")
    return ["/bin/bash", "-c", script, "reyos-welcome-branding", look]


class BrandingWorker(QThread):
    """Runs the same branding command apply_branding_on_exit used to fire
    detached — but synchronously, so the UI can show real progress instead
    of quitting instantly and leaving the user staring at a panel-less
    desktop for up to ~90s with no indication anything is happening."""
    finished_ok = Signal(bool, str)

    def __init__(self, look=""):
        super().__init__()
        self.look = look

    def run(self):
        try:
            command = _branding_command(self.look)
            log_path = Path.home() / ".cache" / "reyos" / "welcome-branding.log"
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with log_path.open("a") as log:
                log.write(f"\n=== branding requested {datetime.now().isoformat(timespec='seconds')} ===\n")
                log.flush()
                rc = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT).returncode
        except OSError:
            rc = -1  # couldn't start or log: show the warning, don't hang
        self.finished_ok.emit(rc == 0, "" if rc == 0 else "Desktop setup finished with warnings.")


class InstallWorker(QThread):
    progress = Signal(str)
    # status: "ok", "partial" (done, but something was left for later) or "failed"
    finished_ok = Signal(str, str)

    def __init__(self, pacman_groups, flatpak_ids, nvidia=False):
        super().__init__()
        self.pacman_groups = pacman_groups
        self.flatpak_ids = flatpak_ids
        self.nvidia = nvidia

    def _run(self, cmd):
        self.progress.emit("$ " + " ".join(cmd))
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1,
        )
        with LOG_FILE.open("a") as log:
            for line in proc.stdout:
                self.progress.emit(line.rstrip())
                log.write(line)
        return proc.wait()

    def run(self):
        try:
            with LOG_FILE.open("a") as log:
                log.write(f"\n=== ReyOS Welcome install run ===\n")

            driver_pkgs, driver_note = [], ""
            if self.nvidia:
                driver_pkgs, driver_note = self._driver_plan()

            if self.pacman_groups or driver_pkgs:
                joined = " ".join(self.pacman_groups + driver_pkgs)
                if "wine" in joined or "steam" in joined or "lib32-" in joined:
                    self._ensure_multilib()
                pkgs = joined.split()
                # Final driver check, after multilib is settled (the plan's
                # 32-bit part depends on it) and right before the privileged
                # transaction: the first-boot install may have started.
                waited = self._wait_for_firstboot()
                if waited == "timeout":
                    self.finished_ok.emit("failed", "ReyOS's automatic NVIDIA driver install is still running, so nothing was installed. Restart later and open ReyOS Welcome again.")
                    return
                if driver_pkgs:
                    pkgs = [p for p in pkgs if p not in driver_pkgs]
                    driver_pkgs, driver_note = self._driver_plan(after_wait=waited == "done")
                    pkgs += driver_pkgs
                if "steam" in pkgs:
                    # Steam needs a 32-bit Vulkan driver. Without one pacman
                    # picks a provider itself and has pulled in nvidia-utils
                    # on non-NVIDIA machines, so ask for the matching one.
                    try:
                        detect = subprocess.run(["/usr/share/reyos/bin/reyos-gpu-detect", "--lib32-vulkan"],
                                                capture_output=True, text=True, timeout=30)
                        vk = detect.stdout.strip() if detect.returncode == 0 else ""
                    except (OSError, subprocess.SubprocessError):
                        vk = ""
                    if not vk:
                        # Unknown GPU or detection failed: name a provider
                        # anyway (software Vulkan) so pacman never picks one.
                        vk = "lib32-vulkan-swrast"
                    elif vk.startswith("lib32-nvidia"):
                        # NVIDIA's 32-bit library pulls in NVIDIA's userspace
                        # driver, which switches nouveau off: only take it
                        # with a driver that's installed or in this request,
                        # and always from that driver's own family.
                        installed = _installed_nvidia_lib32()
                        if driver_pkgs:
                            vk = ""  # the driver plan holds the matching one
                        elif installed:
                            vk = installed
                        else:
                            vk = "lib32-vulkan-nouveau"
                    if vk:
                        pkgs.insert(0, vk)
                # reyos-admin installs them together with the system's
                # pending updates in one transaction. The old `pacman -Sy`
                # followed by `pacman -S <app>` was a partial upgrade, which
                # Arch doesn't support (the app could need newer libraries
                # than the installed system had).
                pkgs = list(dict.fromkeys(pkgs))
                reyos_pkgs = [p for p in pkgs if p.startswith("reyos-")]
                app_pkgs = [p for p in pkgs if not p.startswith("reyos-")]
                self.progress.emit("Installing " + ", ".join(pkgs) + " with any waiting system updates...")
                for action, group in (("install-apps", app_pkgs), ("install-reyos", reyos_pkgs)):
                    if not group:
                        continue
                    rc = self._run(["sudo", "-n", REYOS_ADMIN, action] + group)
                    if rc != 0:
                        self.finished_ok.emit("failed", f"Package install failed ({' '.join(group)}) — see log.")
                        return
                if "wine" in joined:
                    self._run(["sudo", "-n", "systemctl", "restart", "systemd-binfmt"])

            if self.flatpak_ids:
                # A fresh user has no --user-scoped flathub remote yet, even
                # if flatpak itself is installed system-wide — confirmed bug:
                # "install --user flathub ..." fails outright with "No remote
                # refs found for 'flathub'" on a brand-new account. Each user
                # needs their own --user remote added once.
                self._run(["flatpak", "remote-add", "--user", "--if-not-exists",
                           "flathub", "https://flathub.org/repo/flathub.flatpakrepo"])
                self.progress.emit(f"Installing (Flatpak): {self.flatpak_ids}")
                rc = self._run(["flatpak", "install", "-y", "--user", "flathub"] + self.flatpak_ids.split())
                if rc != 0:
                    self.finished_ok.emit("failed", "Flatpak install failed — see log.")
                    return

            if driver_pkgs:
                self.finished_ok.emit("ok", "All done! Restart once so the NVIDIA driver takes over.")
            elif driver_note == "installed-by-firstboot":
                self.finished_ok.emit("ok", "All done! ReyOS installed the NVIDIA driver automatically. Restart once so it takes over.")
            elif driver_note == "background":
                done = "Your apps are installed. " if (self.pacman_groups or self.flatpak_ids) else ""
                self.finished_ok.emit("partial", done + "ReyOS's automatic NVIDIA driver setup hasn't finished yet, so Welcome left the driver to it. Restart later; if Control Center > Drivers still shows it missing, install it there.")
            elif driver_note:
                done = "Your apps were installed, but the" if (self.pacman_groups or self.flatpak_ids) else "The"
                status = "partial" if (self.pacman_groups or self.flatpak_ids) else "failed"
                self.finished_ok.emit(status, f"{done} NVIDIA driver was not installed: {driver_note}. You can install it from Control Center > Drivers.")
            else:
                self.finished_ok.emit("ok", "All done!")
        except Exception as e:
            self.finished_ok.emit("failed", str(e))

    def _driver_plan(self, after_wait=False):
        if _firstboot_driver_pending():
            return [], "background"
        try:
            return nvidia_install_plan(), ""
        except Exception as exc:
            # Right after the first-boot service finished, "nothing missing"
            # means it installed the driver; any other refusal stays an error.
            if after_wait:
                try:
                    # Packages alone aren't proof: the kernel module must be
                    # active, or present and waiting for a restart.
                    if _gpu_diagnostics().probe().get("nvidiaDriverState") in ("active", "restart"):
                        return [], "installed-by-firstboot"
                except Exception:
                    pass
            return [], str(exc).rstrip(".")

    # reyos-nvidia-firstboot.service allows itself 3 hours.
    FIRSTBOOT_WAIT = 3 * 3600 + 600

    def _wait_for_firstboot(self):
        """Both installs take pacman's lock; if the first-boot driver
        install is running, let it finish instead of failing on the lock.
        Returns "none" (wasn't running), "done" or "timeout"."""
        waited = 0
        while _firstboot_state() == "running":
            if waited >= self.FIRSTBOOT_WAIT:
                return "timeout"
            if waited == 0:
                self.progress.emit("Waiting for ReyOS to finish installing the NVIDIA driver...")
            time.sleep(5)
            waited += 5
        return "done" if waited else "none"

    def _ensure_multilib(self):
        conf = Path("/etc/pacman.conf").read_text()
        if "#[multilib]" in conf:
            self.progress.emit("Enabling multilib repository...")
            # Calls a fixed helper script (no arguments) instead of a raw
            # sed one-liner, since sed's own regex escaping plus sudoers'
            # glob metacharacters both fighting over the same `[`/`]`
            # characters made a hand-escaped sudoers rule too risky to get
            # right blind -- a wrong rule here breaks `visudo -c` for the
            # whole sudoers file, not just this one line.
            subprocess.run(
                ["sudo", "-n", "/usr/share/reyos/welcome/enable-multilib.sh"],
                check=False,
            )
            # The unconditional -Sy right after this call in run() picks up
            # the newly-enabled repo, so no separate sync needed here.


class Backend(QObject):
    progressLine = Signal(str)
    installFinished = Signal(str, str)   # status ("ok", "partial", "failed"), message
    brandingFinished = Signal(bool, str)
    driverStatusReady = Signal("QVariantMap")
    backupStatusReady = Signal("QVariantMap")

    def __init__(self):
        super().__init__()
        self._worker = None
        self._branding_worker = None
        self._driver_worker = None
        self._backup_worker = None
        self.branding_started = False
        self.chosen_look = ""

    def shutdown(self):
        # A QThread destroyed while running aborts the process. Every worker
        # ends on its own (probes have subprocess timeouts; install and
        # branding run to completion), so wait for them after the window is
        # gone rather than cut them off.
        for worker in (self._driver_worker, self._backup_worker, self._worker, self._branding_worker):
            if worker is not None and worker.isRunning():
                worker.wait()

    @Slot(result=bool)
    def installing(self):
        return self._worker is not None and self._worker.isRunning()

    @Slot(result="QVariantList")
    def looks(self):
        return looks_info()

    @Slot(str)
    def chooseLook(self, look_id):
        # Applied after branding (which resets the color scheme to Copper),
        # by Control Center's own Look code -- see applyChosenLook().
        self.chosen_look = look_id if LOOK_ID_RE.fullmatch(look_id or "") else ""

    @Slot()
    def refreshDriverStatus(self):
        if self._driver_worker is not None and self._driver_worker.isRunning():
            return
        self._driver_worker = InfoWorker(driver_status)
        self._driver_worker.ready.connect(self.driverStatusReady.emit)
        self._driver_worker.start()

    @Slot()
    def refreshBackupStatus(self):
        if self._backup_worker is not None and self._backup_worker.isRunning():
            return
        self._backup_worker = InfoWorker(backup_status)
        self._backup_worker.ready.connect(self.backupStatusReady.emit)
        self._backup_worker.start()

    @Slot()
    def openTimeshift(self):
        try:
            subprocess.Popen(["setsid", "timeshift-launcher"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass

    @Slot()
    def startBranding(self):
        # Idempotent -- both DonePage buttons call this, and the
        # aboutToQuit fallback (for someone who closes the window via the
        # X button instead) checks this flag before running its own
        # detached copy, so branding never runs twice.
        if self.branding_started:
            return
        self.branding_started = True
        self._branding_worker = BrandingWorker(_look_to_apply(self.chosen_look))
        self._branding_worker.finished_ok.connect(self.brandingFinished.emit)
        self._branding_worker.start()

    @Slot()
    def openDiscover(self):
        subprocess.Popen(["setsid", "plasma-discover"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    @Slot()
    def openControlCenterUpdates(self):
        env = os.environ.copy()
        env["REYOS_CC_INITIAL_PAGE"] = "UpdatesPage.qml"
        # Avoid presenting a stale Control Center window when this action is used repeatedly.
        # Anchored: only a plain Control Center window, never a running
        # `main.py --apply-look`.
        subprocess.run(["pkill", "-f", "^python3 /usr/share/reyos/control-center/main.py$"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.Popen(
            ["setsid", "python3", "/usr/share/reyos/control-center/main.py"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env,
        )

    @Slot(bool)
    def setKdeCustomization(self, enabled):
        request = Path.home() / ".config" / "reyos-kde-customization-requested"
        if enabled:
            request.parent.mkdir(parents=True, exist_ok=True)
            request.touch()
        else:
            request.unlink(missing_ok=True)

    @Slot(bool)
    def setPanelEditing(self, enabled):
        """Persist the user's explicit panel-editing choice for branding."""
        request = Path.home() / ".config" / "reyos-panel-editing-requested"
        if enabled:
            request.parent.mkdir(parents=True, exist_ok=True)
            request.touch()
        else:
            request.unlink(missing_ok=True)

    @Slot("QVariantList", bool)
    def startInstall(self, appIds, installNvidia=False):
        # Kept as one group per selected app (not joined into a single
        # combined pacman call) so each `pacman -S` invocation's argv
        # matches one of the fixed, individually-listed NOPASSWD sudoers
        # lines Calamares writes for this user -- see
        # shellprocess_sudoers_reyos_menu.conf. A combined multi-app call
        # would produce an unpredictable argv sudoers could never match.
        pacman_groups = [APP_PACMAN[a] for a in appIds if a in APP_PACMAN]
        flatpak_ids = " ".join(APP_FLATPAK[a] for a in appIds if a in APP_FLATPAK)

        if not pacman_groups and not flatpak_ids and not installNvidia:
            self.installFinished.emit("ok", "Nothing selected — skipped.")
            return

        self._worker = InstallWorker(pacman_groups, flatpak_ids, bool(installNvidia))
        self._worker.progress.connect(self.progressLine.emit)
        self._worker.finished_ok.connect(self.installFinished.emit)
        self._worker.start()


def hide_panels_on_start():
    # The default panel Plasma's own bootstrap created is still on screen
    # while Welcome runs (our real ReyOS panel only gets built by
    # apply_branding_on_exit) -- autohide it for a cleaner first-boot-into-
    # setup-wizard feel. No cleanup needed on exit: apply_panel_layout
    # unconditionally strips and replaces every panel containment anyway,
    # so whatever hiding state this leaves behind is discarded with it.
    subprocess.Popen(
        ["qdbus6", "org.kde.plasmashell", "/PlasmaShell",
         "org.kde.PlasmaShell.evaluateScript",
         'var p = panelIds(); for (i = 0; i < p.length; i++) { panelById(p[i]).hiding = "autohide"; }'],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def apply_branding_on_exit(backend):
    # Fallback only, for a window closed via the X button (or anything else
    # that skips DonePage's buttons) rather than the normal Finish/Check-
    # for-Updates flow, which already runs branding synchronously with real
    # progress UI via Backend.startBranding(). Guarded by branding_started
    # so it never runs a second time on top of that.
    if backend.branding_started:
        return
    backend.branding_started = True
    command = _branding_command(_look_to_apply(backend.chosen_look))
    log_path = Path.home() / ".cache" / "reyos" / "welcome-branding.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a") as log:
        log.write(f"\n=== branding requested {datetime.now().isoformat(timespec='seconds')} ===\n")
        log.flush()
        subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT,
                         stdin=subprocess.DEVNULL, start_new_session=True)

def _is_live_session():
    # /run/archiso/airootfs no longer exists on current archiso builds --
    # confirmed live (2026-08-31). Same fix as reyos-control-center-gui's
    # main.py: check the kernel cmdline's archiso parameters instead, the
    # actual stable marker mkarchiso sets for a live boot.
    try:
        cmdline = Path("/proc/cmdline").read_text()
    except OSError:
        return False
    return "archisobasedir=" in cmdline or "archisolabel=" in cmdline


def main():
    # The live ISO opens Calamares only; Welcome is for the installed desktop.
    if _is_live_session():
        return

    # Only runs automatically once — after this, it's launched manually from the app menu.
    autostart_file = Path.home() / ".config" / "autostart" / "reyos-welcome-autostart.desktop"
    autostart_file.unlink(missing_ok=True)
    hide_panels_on_start()

    app = QGuiApplication(sys.argv)
    app.setApplicationName("ReyOS Welcome")
    app.setDesktopFileName("reyos-welcome")
    engine = QQmlApplicationEngine()

    backend = Backend()
    engine.rootContext().setContextProperty("backend", backend)
    engine.rootContext().setContextProperty("reyosAccentColor", _reyos_accent_color())
    # Was previously a separate autostart entry racing against this app for
    # the same Plasma config file — confirmed source of the panel/shortcuts
    # clobbering bugs. Triggering it only once Welcome actually closes
    # removes the concurrency instead of surviving it. The normal Finish/
    # Check-for-Updates path already starts branding itself (with progress
    # UI) before quitting; this is just the fallback for an abrupt close.
    app.aboutToQuit.connect(lambda: apply_branding_on_exit(backend))
    app.aboutToQuit.connect(backend.shutdown)

    qml_file = APP_DIR / "qml" / "Main.qml"
    engine.load(QUrl.fromLocalFile(str(qml_file)))

    if not engine.rootObjects():
        sys.exit(1)

    # Launched via autostart with no window focus — the first click on any
    # window in that state gets consumed by the compositor just to raise/
    # focus it, never reaching the button underneath (reported as "have to
    # click Next twice"). An immediate requestActivate() right after load()
    # didn't fix it — plausibly too early (window not yet mapped by the
    # compositor) and/or Wayland's activation-token model blocking
    # self-activation for apps not launched through a token-granting path
    # (systemd autostart units don't grant one). Retry a few times on a
    # short delay via QTimer so the loop is running and the window has had
    # a chance to actually map before each attempt.
    window = engine.rootObjects()[0]
    # Kirigami.ApplicationWindow has no assignable "icon" property in QML
    # (confirmed: "Cannot assign to non-existent property" at load time) --
    # setting it via the underlying QWindow API works instead.
    window.setIcon(QIcon.fromTheme("reyos-welcome", QIcon.fromTheme("reyos-logo")))

    def try_activate(remaining=6):
        window.raise_()
        window.requestActivate()
        if remaining > 0:
            QTimer.singleShot(300, lambda: try_activate(remaining - 1))

    QTimer.singleShot(200, try_activate)

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
