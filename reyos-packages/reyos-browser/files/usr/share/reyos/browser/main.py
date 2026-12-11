#!/usr/bin/env python3
import csv
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

# Reyva's own version, shown in Settings. Bump it with every release (and the
# Flatpak metainfo <release>); the .deb/Windows package numbers are separate.
APP_VERSION = "0.1.18"

IS_WINDOWS = sys.platform == "win32"
IS_FLATPAK = os.path.exists("/.flatpak-info")

try:
    import secretstorage
except ModuleNotFoundError:
    secretstorage = None

import reyva_core

try:
    import linux_dbus
except ImportError:
    linux_dbus = None
if secretstorage is None and linux_dbus is not None:
    secretstorage = linux_dbus

try:
    import keyring
except ModuleNotFoundError:
    keyring = None

try:
    import setproctitle
except ModuleNotFoundError:
    setproctitle = None

from PySide6.QtCore import QBuffer, QByteArray, QFile, QIODevice, QObject, Property, QRectF, QSize, Qt, QThread, QTimer, QUrl, QUrlQuery, Signal, Slot
from PySide6.QtGui import QDesktopServices, QIcon, QImage, QPainter, QPixmap
from PySide6.QtQml import QQmlApplicationEngine, QQmlImageProviderBase
from PySide6.QtQuick import QQuickImageProvider
from PySide6.QtWebEngineCore import QWebEngineUrlRequestInfo, QWebEngineUrlRequestInterceptor
from PySide6.QtWebEngineQuick import QQuickWebEngineProfile, QtWebEngineQuick
from PySide6.QtWidgets import QApplication, QFileDialog, QLineEdit, QSystemTrayIcon

APP_DIR = Path(__file__).resolve().parent
if IS_WINDOWS:
    BROWSER_STATE_DIR = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "Reyva"
else:
    # Flatpak points XDG_DATA_HOME into the app's own sandboxed data dir.
    BROWSER_STATE_DIR = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "reyos-browser"
PASSWORD_BLOCKLIST_PATH = BROWSER_STATE_DIR / "password-blocklist.json"
# Shown when the Secret Service has no default wallet (a fresh KDE install
# creates none), instead of the raw "No such object path .../aliases/default".
WALLET_SETUP_NOTE = (
    "Reyva keeps passwords in KDE Wallet, and it isn't set up yet. "
    "Open KWalletManager from the app menu, choose File \u2192 New Wallet, name it kdewallet, "
    "pick Blowfish encryption and create a password for it (your login password works well). Then try again."
)
SETTINGS_PATH = BROWSER_STATE_DIR / "settings.json"
PASSWORD_AUTOFILL_SCRIPT_PATH = APP_DIR / "password-autofill.js"
FINGERPRINT_PROTECTION_SCRIPT_PATH = APP_DIR / "fingerprint-protection.js"
WEBAPPS_DESKTOP_DIR = Path.home() / ".local" / "share" / "applications"
WEBAPPS_ICON_DIR = Path.home() / ".local" / "share" / "icons" / "hicolor" / "256x256" / "apps"
if IS_WINDOWS or IS_FLATPAK:
    # Windows uses Start menu shortcuts; the Flatpak asks the DynamicLauncher
    # portal, and only writes WEBAPPS_DESKTOP_DIR itself when the portal
    # refuses (see _install_flatpak_file_webapp). Either way Reyva keeps its
    # own list of what it installed.
    WEBAPPS_ICON_DIR = BROWSER_STATE_DIR / "webapps"
    WEBAPPS_INDEX_PATH = WEBAPPS_ICON_DIR / "index.json"
if IS_WINDOWS:
    WEBAPPS_SHORTCUT_DIR = (
        Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Reyva Web Apps"
    )
APP_ICON_ICO = APP_DIR / "assets" / "reyos-browser.ico"
QWEBCHANNEL_JS_PATHS = (
    Path("/usr/share/qt6/webchannel/qwebchannel.js"),
    APP_DIR / "qwebchannel.js",
)

# Two actively-maintained, permissively-licensed, plain ad/tracking hosts
# lists -- no opinionated content categories (gambling/social/etc. variants
# some of these projects also offer are deliberately not used here, since
# that would silently change what a user can reach, not just what tracks
# them). StevenBlack's is itself already a merge of several well-known
# lists; Dan Pollock's someonewhocares.org list is added as a second,
# independently-maintained source for coverage that alone might miss.
# Picked over bundling a single static snapshot forever (the old v1
# behavior) so Shields' domain coverage doesn't silently go stale --
# still an explicit, user-triggered fetch, never automatic/background, to
# keep with the "nothing happens without you asking" design elsewhere in
# this browser.
SHIELDS_LIST_URLS = [
    "https://raw.githubusercontent.com/StevenBlack/hosts/master/hosts",
    "https://someonewhocares.org/hosts/zero/hosts",
]
SHIELDS_STATE_DIR = BROWSER_STATE_DIR
SHIELDS_CACHE_PATH = SHIELDS_STATE_DIR / "shields-blocklist-cache.txt"
SHIELDS_META_PATH = SHIELDS_STATE_DIR / "shields-meta.json"
SHIELDS_FIRST_CHECK_DELAY_MS = 5_000
SHIELDS_RECHECK_INTERVAL_MS = 6 * 60 * 60 * 1000
# Lifetime blocked-request total, persisted once per session (on quit, not
# per-block -- writing a file on every single ad/tracker hit would be real
# I/O overhead for no benefit) so something outside this one running
# process -- namely Control Center's Security dashboard -- has a real,
# durable number to show instead of nothing. The in-memory per-session
# count (blockedRequestCount) was never written anywhere before this.
SHIELDS_STATS_PATH = SHIELDS_STATE_DIR / "shields-stats.json"
_HOSTS_LINE_RE = re.compile(r"^(?:0\.0\.0\.0|127\.0\.0\.1)\s+([a-z0-9.-]+)\s*$", re.IGNORECASE)
PASSWORD_IMPORT_MAX_BYTES = 5 * 1024 * 1024
_PASSWORD_CSV_ORIGIN_HEADERS = {"origin", "url", "website", "loginuri", "hostname", "formactionorigin"}
_PASSWORD_CSV_USERNAME_HEADERS = {"username", "usernamevalue", "user", "email", "loginusername"}
_PASSWORD_CSV_PASSWORD_HEADERS = {"password", "passwordvalue", "pass", "loginpassword"}


ROOT_BOOKMARK_FOLDERS = {
    "bookmarks bar", "bookmarks toolbar", "other bookmarks", "bookmarks menu",
    "mobile bookmarks", "favorites bar", "favourites bar", "speed dial", "bookmarks",
}


class BookmarkImportParser(HTMLParser):
    """Read standard Netscape bookmark-export HTML without executing it."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.entries: list[tuple[str, str, str]] = []
        self._href = ""
        self._text: list[str] = []
        self._folder_stack: list[str] = []
        self._pending_folder_name: str | None = None
        self._pending_is_root = False
        self._in_h3 = False

    def _flush_link(self) -> None:
        # A link whose </A> never came (hand-edited or damaged files) is
        # kept when the next entry starts instead of being dropped.
        if self._href:
            parts = [part for part in self._folder_stack if part]
            self.entries.append((self._href, "".join(self._text).strip(), "/".join(parts)))
        self._href = ""
        self._text = []

    def close(self) -> None:
        super().close()
        self._flush_link()

    def handle_starttag(self, tag, attrs) -> None:
        tag = tag.lower()
        if tag in ("a", "dt", "h3", "dl") and self._href:
            self._flush_link()
        if tag == "a":
            self._href = dict(attrs).get("href", "") or ""
            self._text = []
        elif tag == "h3":
            self._in_h3 = True
            self._text = []
            # Chrome/Edge/Opera mark the bookmarks bar, Firefox the toolbar
            # and "Other bookmarks" folders, with these attributes.
            names = {name.lower() for name, _ in attrs}
            self._pending_is_root = bool(names & {"personal_toolbar_folder", "unfiled_bookmarks_folder"})
        elif tag == "dl":
            name = self._pending_folder_name or ""
            # A browser's own container (Bookmarks bar, Other bookmarks...)
            # isn't a folder the user made: keep its bookmarks at the top.
            if self._pending_is_root or (len([p for p in self._folder_stack if p]) == 0 and name.lower() in ROOT_BOOKMARK_FOLDERS):
                name = ""
            self._folder_stack.append(name)
            self._pending_folder_name = None
            self._pending_is_root = False

    def handle_data(self, data) -> None:
        if self._href or self._in_h3:
            self._text.append(data)

    def handle_endtag(self, tag) -> None:
        tag = tag.lower()
        if tag == "a" and self._href:
            # Root containers were blanked when their list opened (above), so
            # every name left is a folder the user made. It used to drop the
            # first name always, which lost top-level folders like "Gaming".
            parts = [part for part in self._folder_stack if part]
            folder = "/".join(parts)
            self.entries.append((self._href, "".join(self._text).strip(), folder))
            self._href = ""
            self._text = []
        elif tag == "h3":
            self._in_h3 = False
            self._pending_folder_name = "".join(self._text).strip()
            self._text = []
        elif tag == "dl":
            if self._folder_stack:
                self._folder_stack.pop()


TRACKING_QUERY_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "utm_id", "utm_name",
    "fbclid", "gclid", "gclsrc", "dclid", "msclkid", "twclid", "yclid", "igshid",
    "mc_eid", "mc_cid", "ref_src", "vero_id", "mkt_tok", "_hsenc", "_hsmi", "oly_anon_id", "oly_enc_id",
}


def _strip_tracking_params(url: QUrl) -> QUrl | None:
    if not url.hasQuery():
        return None
    query = QUrlQuery(url)
    items = query.queryItems(QUrl.ComponentFormattingOption.FullyDecoded)
    kept = [(key, value) for key, value in items if key.lower() not in TRACKING_QUERY_PARAMS]
    if len(kept) == len(items):
        return None
    cleaned_query = QUrlQuery()
    cleaned_query.setQueryItems(kept)
    cleaned_url = QUrl(url)
    cleaned_url.setQuery(cleaned_query)
    return cleaned_url


class ShieldsInterceptor(QWebEngineUrlRequestInterceptor):
    blocked = Signal(str)

    def __init__(self, blocked_domains: set[str]) -> None:
        super().__init__()
        self.blocked_domains = blocked_domains
        self.enabled = True
        self._disabled_first_party_hosts: set[str] = set()
        # Sites the user chose to open over plain HTTP this session (their
        # HTTPS didn't answer), and main-frame hosts Reyva upgraded, so the
        # page can offer that choice when an upgraded load fails.
        self.http_allowed_hosts: set[str] = set()
        self.upgraded_hosts: set[str] = set()

    def site_enabled(self, host: str) -> bool:
        return host not in self._disabled_first_party_hosts

    def toggle_site(self, host: str) -> None:
        if host in self._disabled_first_party_hosts:
            self._disabled_first_party_hosts.remove(host)
        else:
            self._disabled_first_party_hosts.add(host)

    def interceptRequest(self, info) -> None:
        first_party = info.firstPartyUrl().host().lower().rstrip(".")
        if not self.enabled or not self.site_enabled(first_party):
            return

        request_url = info.requestUrl()
        host = request_url.host().lower().rstrip(".")
        if reyva_core.host_blocked(host, self.blocked_domains):
            info.block(True)
            self.blocked.emit(first_party)
            return

        target_url = request_url
        main_frame = info.resourceType() == QWebEngineUrlRequestInfo.ResourceType.ResourceTypeMainFrame
        # Not for routers, printers, local servers or IP addresses: they
        # rarely have HTTPS, and upgrading made them unreachable.
        if target_url.scheme() == "http" and reyva_core.should_upgrade_to_https(host, self.http_allowed_hosts):
            target_url = QUrl(target_url)
            target_url.setScheme("https")
            if main_frame:
                self.upgraded_hosts.add(host)

        if main_frame:
            stripped = _strip_tracking_params(target_url)
            if stripped is not None:
                target_url = stripped

        if target_url != request_url:
            info.redirect(target_url)


class _LinuxPasswordVault:
    def __init__(self) -> None:
        self._connection = None
        self._collection = None

    def _get_collection(self, allow_unlock: bool = False):
        if secretstorage is None:
            raise RuntimeError("python-secretstorage is not installed.")
        if self._connection is None:
            self._connection = secretstorage.dbus_init()
        if not secretstorage.check_service_availability(self._connection):
            raise RuntimeError("No Secret Service provider is available in this session.")
        if self._collection is None:
            self._collection = secretstorage.get_default_collection(self._connection)
        if self._collection.is_locked():
            if not allow_unlock:
                raise RuntimeError("Password wallet is locked.")
            self._collection.unlock()
        return self._collection

    def wallet_missing(self) -> bool:
        # No default collection: secretstorage and linux_dbus both end up
        # asking for /org/freedesktop/secrets/aliases/default, which doesn't
        # exist. A locked wallet is not "missing" -- it just prompts.
        try:
            self._get_collection()
        except Exception as error:
            self._collection = None
            text = str(error)
            return "aliases/default" in text or "No such object" in text
        return False

    def save_credential(self, origin: str, username: str, password: str) -> None:
        collection = self._get_collection(allow_unlock=True)
        collection.create_item(
            f"Reyva: {origin} ({username})",
            {
                "application": "reyos-browser",
                "origin": origin,
                "username": username,
            },
            password.encode("utf-8"),
            replace=True,
        )

    def get_credentials(self, origin: str) -> list[dict]:
        try:
            collection = self._get_collection(allow_unlock=False)
        except RuntimeError:
            return []
        credentials = []
        for item in collection.search_items({"application": "reyos-browser", "origin": origin}):
            attributes = item.get_attributes()
            username = attributes.get("username", "").strip()
            if not username:
                continue
            credentials.append(
                {
                    "origin": origin,
                    "username": username,
                    "password": item.get_secret().decode("utf-8", errors="replace"),
                }
            )
        credentials.sort(key=lambda entry: entry["username"].lower())
        return credentials

    def delete_credential(self, origin: str, username: str) -> None:
        collection = self._get_collection(allow_unlock=True)
        for item in collection.search_items(
            {"application": "reyos-browser", "origin": origin, "username": username}
        ):
            item.delete()

    def list_all_origins(self) -> list[str]:
        try:
            collection = self._get_collection(allow_unlock=False)
        except RuntimeError:
            return []
        origins = {
            item.get_attributes().get("origin", "").strip()
            for item in collection.search_items({"application": "reyos-browser"})
        }
        return sorted(origin for origin in origins if origin)


class _WindowsPasswordVault:
    """Stores secrets in Windows Credential Manager via `keyring`.

    `keyring` only supports one password per (service, username) pair, so it
    can't answer "list every saved login for this origin" on its own. A small
    local index (origin -> usernames, no secrets) fills that gap; the actual
    passwords never leave Credential Manager.
    """

    def __init__(self) -> None:
        self._index_path = BROWSER_STATE_DIR / "password-index.json"

    @staticmethod
    def _service_name(origin: str) -> str:
        return f"reyos-browser:{origin}"

    def _require_keyring(self) -> None:
        if keyring is None:
            raise RuntimeError("The keyring package is not installed.")

    def _load_index(self) -> dict[str, list[str]]:
        try:
            data = json.loads(self._index_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save_index(self, index: dict[str, list[str]]) -> None:
        self._index_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = self._index_path.with_suffix(".tmp")
        with temp_path.open("w", encoding="utf-8") as handle:
            json.dump(index, handle, ensure_ascii=False, indent=2)
        os.replace(temp_path, self._index_path)

    def save_credential(self, origin: str, username: str, password: str) -> None:
        self._require_keyring()
        keyring.set_password(self._service_name(origin), username, password)
        index = self._load_index()
        usernames = index.setdefault(origin, [])
        if username not in usernames:
            usernames.append(username)
            self._save_index(index)

    def get_credentials(self, origin: str) -> list[dict]:
        if keyring is None:
            return []
        index = self._load_index()
        credentials = []
        for username in index.get(origin, []):
            password = keyring.get_password(self._service_name(origin), username)
            if password is None:
                continue
            credentials.append({"origin": origin, "username": username, "password": password})
        credentials.sort(key=lambda entry: entry["username"].lower())
        return credentials

    def delete_credential(self, origin: str, username: str) -> None:
        self._require_keyring()
        try:
            keyring.delete_password(self._service_name(origin), username)
        except keyring.errors.PasswordDeleteError:
            pass
        index = self._load_index()
        usernames = index.get(origin, [])
        if username in usernames:
            usernames.remove(username)
            if usernames:
                index[origin] = usernames
            else:
                index.pop(origin, None)
            self._save_index(index)

    def list_all_origins(self) -> list[str]:
        index = self._load_index()
        return sorted(origin for origin, usernames in index.items() if usernames)


PasswordVault = _WindowsPasswordVault if IS_WINDOWS else _LinuxPasswordVault


def normalize_origin(value: str) -> str:
    parsed = QUrl(value)
    scheme = parsed.scheme().lower()
    host = parsed.host().lower().rstrip(".")
    if scheme not in {"http", "https"} or not host:
        return ""
    port = parsed.port()
    if port != -1 and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        return f"{scheme}://{host}:{port}"
    return f"{scheme}://{host}"


MAX_SHORTCUTS = 12


def normalize_shortcut_url(value: str) -> str:
    text = value.strip()
    if text and "://" not in text:
        text = "https://" + text
    parsed = QUrl(text)
    host = parsed.host()
    if (
        parsed.scheme().lower() not in {"http", "https"}
        or not host
        or " " in text
        or ("." not in host and host != "localhost")
    ):
        return ""
    return parsed.toString()


def _webapp_id(url: str, title: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", (title or "").strip().lower()).strip("-")
    if not base:
        base = re.sub(r"[^a-z0-9]+", "-", QUrl(url).host().lower()).strip("-") or "webapp"
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:8]
    return f"reyos-webapp-{base[:40]}-{digest}"


def _portal_launcher_id(app_id: str) -> str:
    """Desktop file ID for a web app installed through the portal: it must start
    with the Flatpak's own app ID. Also the web app window's Wayland app_id, so
    the dock shows the launcher's icon for it."""
    return "com.reyapps.Reyva." + app_id.replace("-", "_")


def _webapp_window_id(app_id: str) -> str:
    """Desktop file ID (and StartupWMClass) of a web app's launcher."""
    return _portal_launcher_id(app_id) if IS_FLATPAK else app_id


def _qt_arguments(argv: list[str]) -> list[str]:
    """argv for QApplication. On X11 a window is matched to its launcher by
    WM_CLASS, which Qt fills with "main.py" and the app's title; neither is the
    launcher's StartupWMClass, so GNOME's dock showed web apps as Reyva. Qt's
    -name sets the first part, which fixes launchers already installed too."""
    values = dict(arg.split("=", 1) for arg in argv[1:] if arg.startswith(("--app-url=", "--app-title=")))
    url = values.get("--app-url", "")
    if IS_WINDOWS or not url:
        return list(argv)
    return [argv[0], "-name", _webapp_window_id(_webapp_id(url, values.get("--app-title", ""))), *argv[1:]]


def _desktop_exec_safe(value: str) -> str:
    """Drop characters that need escaping in a desktop entry Exec line (the
    portal re-parses it); a literal % must be written as %%."""
    return re.sub(r'[\\"`$]', "", value).replace("%", "%%")


def _flatpak_launcher_dir_writable() -> bool:
    """The Flatpak's fallback for desktops whose DynamicLauncher portal can't
    add launchers (stock Ubuntu 24.04: AppArmor stops the portal's icon check)
    or have none: the manifest grants xdg-data/applications:create. False if
    that permission was taken away (e.g. with Flatseal)."""
    if not IS_FLATPAK:
        return False
    try:
        WEBAPPS_DESKTOP_DIR.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    return os.access(WEBAPPS_DESKTOP_DIR, os.W_OK)


def _flatpak_file_launcher_path(launcher_id: str) -> Path:
    return WEBAPPS_DESKTOP_DIR / f"{launcher_id}.desktop"


def _square_png_bytes(image: QImage, size: int = 256) -> bytes:
    """PNG bytes of an image centred on a transparent square, as the portal
    only accepts square icons of at most 512 px."""
    canvas = QImage(size, size, QImage.Format.Format_ARGB32)
    canvas.fill(Qt.GlobalColor.transparent)
    if not image.isNull():
        scaled = image.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        painter = QPainter(canvas)
        painter.drawImage((size - scaled.width()) // 2, (size - scaled.height()) // 2, scaled)
        painter.end()
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.WriteOnly)
    canvas.save(buffer, "PNG")
    buffer.close()
    return bytes(data)


def _browser_launch_command() -> list[str]:
    """The command that starts this browser: the installed exe on Windows, the
    reyos-browser wrapper on Linux, or python + main.py when run from source."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    if IS_WINDOWS:
        return [sys.executable, str(Path(__file__).resolve())]
    return ["reyos-browser"]


def _self_launch_command() -> list[str]:
    """Starts another Reyva process the way this one was started: the
    installed exe on Windows, else this Python with this main.py (inside the
    Flatpak or the .deb's venv, with the environment its launcher set)."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    return [sys.executable, str(Path(__file__).resolve())]


def _load_webapp_index() -> list[dict]:
    try:
        data = json.loads(WEBAPPS_INDEX_PATH.read_text(encoding="utf-8"))
        return [entry for entry in data if isinstance(entry, dict) and isinstance(entry.get("id"), str)]
    except (OSError, json.JSONDecodeError, TypeError):
        return []


def _save_webapp_index(apps: list[dict]) -> None:
    WEBAPPS_INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
    temp_path = WEBAPPS_INDEX_PATH.with_suffix(".tmp")
    temp_path.write_text(json.dumps(apps, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temp_path, WEBAPPS_INDEX_PATH)


def _create_windows_shortcut(link_path: Path, target: str, arguments: str, icon: str, description: str) -> None:
    # Values go through environment variables so a page title can't break out
    # of the PowerShell script.
    script = (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:RB_LNK);"
        "$s.TargetPath = $env:RB_TARGET; $s.Arguments = $env:RB_ARGS;"
        "$s.IconLocation = $env:RB_ICON; $s.Description = $env:RB_DESC; $s.Save()"
    )
    env = dict(os.environ, RB_LNK=str(link_path), RB_TARGET=target, RB_ARGS=arguments, RB_ICON=icon, RB_DESC=description)
    subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
        env=env,
        check=True,
        capture_output=True,
        timeout=20,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


_quote_desktop_exec_arg = reyva_core.quote_desktop_exec_arg


def _dimmed_icon(icon: QIcon) -> QIcon:
    """A faded copy of an icon, used as the taskbar icon while an app window
    is frozen/discarded under Low Memory Mode, so the low-resource state is
    visible at a glance without having to check the window title."""
    source = icon.pixmap(256, 256)
    dimmed = QPixmap(source.size())
    dimmed.fill(Qt.GlobalColor.transparent)
    painter = QPainter(dimmed)
    painter.setOpacity(0.35)
    painter.drawPixmap(0, 0, source)
    painter.end()
    return QIcon(dimmed)


def _normalized_csv_header(value: str) -> str:
    return value.strip().lower().replace(" ", "").replace("_", "")


def _csv_row_value(row: dict, candidate_headers: set[str]) -> str:
    for key, value in row.items():
        if isinstance(key, str) and _normalized_csv_header(key) in candidate_headers:
            return value.strip() if isinstance(value, str) else ""
    return ""


def choose_open_file(start_dir: Path, title: str, filters: list[tuple[str, list[str]]]) -> str:
    dialog = QFileDialog()
    dialog.setWindowTitle(title)
    dialog.setDirectory(str(start_dir))
    dialog.setFileMode(QFileDialog.ExistingFile)
    # In Flatpak the native dialog is the file-chooser portal, the only way to
    # reach files outside the sandbox.
    dialog.setOption(QFileDialog.DontUseNativeDialog, not IS_FLATPAK)
    dialog.setNameFilters([f"{label} ({' '.join(patterns)})" for label, patterns in filters])
    if not dialog.exec():
        return ""
    selected = dialog.selectedFiles()
    return selected[0].strip() if selected else ""


class PasswordBridge(QObject):
    savePromptRequested = Signal(str, str, str)

    def __init__(self, backend: "BrowserBackend") -> None:
        super().__init__()
        self._backend = backend
        self.setObjectName("passwordBridge")

    @Slot(str, str, str, str)
    def reportFormSubmit(self, origin: str, username: str, password: str, page_url: str) -> None:
        normalized_origin = normalize_origin(origin)
        cleaned_username = username.strip()
        if (
            not normalized_origin
            or normalized_origin != normalize_origin(page_url)
            or not cleaned_username
            or not password
            or self._backend.isPasswordSaveBlocked(normalized_origin)
            or self._backend.hasSavedPassword(normalized_origin, cleaned_username, password)
        ):
            return
        self.savePromptRequested.emit(normalized_origin, cleaned_username, password)

    # page_url is the tab's real address, supplied by QML, never by the page:
    # a page asking for another site's origin gets nothing.
    @Slot(str, str, result="QVariantList")
    def credentialsFor(self, origin: str, page_url: str):
        normalized_origin = normalize_origin(origin)
        if not normalized_origin or normalized_origin != normalize_origin(page_url):
            return []
        return self._backend.getPasswordsForOrigin(normalized_origin)


class BrowserBackend(QObject):
    shieldsChanged = Signal()
    lowMemoryChanged = Signal()
    askDownloadLocationChanged = Signal()
    downloadMoved = Signal(int, str, str, bool)
    blockedRequestCountChanged = Signal()
    currentSiteChanged = Signal()
    currentSiteShieldsChanged = Signal()
    searchEngineChanged = Signal()
    bookmarksChanged = Signal()
    shortcutsChanged = Signal()
    installedWebAppsChanged = Signal()
    portalInstallFinished = Signal(str, str, str)
    passwordsChanged = Signal()
    bookmarkImportFinished = Signal(int, str)
    passwordImportFinished = Signal(int, str)
    shieldsUpdateFinished = Signal(bool, str)
    shieldsListInfoChanged = Signal()
    crashRecoveryChanged = Signal()
    onboardingChanged = Signal()
    tabLayoutChanged = Signal()

    def __init__(
        self,
        interceptor: ShieldsInterceptor,
        password_vault: PasswordVault,
        password_script_source: str,
    ) -> None:
        super().__init__()
        self._interceptor = interceptor
        self._password_vault = password_vault
        self._password_script_source = password_script_source
        self._fingerprint_script_source = load_fingerprint_protection_script_source(secrets.token_hex(16))
        self._password_bridge = PasswordBridge(self)
        self._low_memory_mode = load_low_memory_mode()
        # On by default: with it off every download lands in ~/Downloads and
        # people expect to pick the folder (Rey, 10-28).
        self._ask_download_location = load_setting("askDownloadLocation", True)
        self._blocked_request_count = 0
        self._current_site = ""
        self._print_files: set[str] = set()
        self._search_engine = load_setting("searchEngine", "DuckDuckGo", {"DuckDuckGo", "Startpage"})
        self._bookmarks_path = BROWSER_STATE_DIR / "bookmarks.json"
        self._password_blocklist_path = PASSWORD_BLOCKLIST_PATH
        self._bookmarks = self._load_bookmarks()
        self._shortcuts_path = BROWSER_STATE_DIR / "shortcuts.json"
        self._shortcuts = self._load_shortcuts()
        self._password_blocklist = self._load_password_blocklist()
        interceptor.blocked.connect(self._record_blocked)
        self._shields_update_worker = None
        self._shields_updating = False
        self._shields_meta = load_shields_meta()
        # On by default (owner, 2026-11-17): a new install downloads the full
        # list right away instead of running on the small built-in one, then
        # refreshes it weekly. Settings › Privacy & Shields turns it off.
        self._shields_auto_update = load_setting("shieldsAutoUpdate", True)
        self._shields_auto_timer = None
        self._portal_launcher_version = linux_dbus.dynamic_launcher_version() if IS_FLATPAK and linux_dbus is not None else 0
        self._web_apps_supported = not IS_FLATPAK or self._portal_launcher_version >= 1 or _flatpak_launcher_dir_writable()
        self._pending_portal_installs = {}
        self._pending_portal_fallback = {}
        self.portalInstallFinished.connect(self._finish_portal_install)
        self._blocked_by_site: dict[str, int] = {}
        # installedWebApps is read by several QML bindings; reading it used to
        # scan ~/.local/share/applications (or ask the portal over D-Bus once
        # per app) every time. Cached until an install/uninstall or refresh.
        self._web_apps_cache = None
        self.installedWebAppsChanged.connect(self._drop_web_apps_cache)
        # Opt-in crash recovery (off by default): see reyva_core.RecoveryStore.
        self._crash_recovery = load_setting("crashRecovery", False)
        self._recovery = reyva_core.RecoveryStore(BROWSER_STATE_DIR / "recovery")
        self._pending_recovery = None
        self._tab_layout = load_setting("tabLayout", "horizontal", {"horizontal", "vertical"})
        self._side_tabs_collapsed = load_setting("sideTabsCollapsed", False)
        self._onboarding_completed = load_setting("onboardingCompleted", False)
        if not self._onboarding_completed and existing_user_data():
            # People who already use Reyva aren't sent through the welcome.
            self._onboarding_completed = True
            save_setting("onboardingCompleted", True)

    @Property(QObject, constant=True)
    def passwordBridge(self) -> QObject:
        return self._password_bridge

    @Property(str, constant=True)
    def passwordScriptSource(self) -> str:
        return self._password_script_source

    @Property(str, constant=True)
    def fingerprintScriptSource(self) -> str:
        return self._fingerprint_script_source

    @Property(bool, notify=shieldsListInfoChanged)
    def shieldsUpdating(self) -> bool:
        return self._shields_updating

    @Property(str, notify=shieldsListInfoChanged)
    def shieldsLastUpdated(self) -> str:
        raw = self._shields_meta.get("lastUpdated")
        if not raw:
            return "Never (using the built-in list bundled with Reyva)"
        try:
            when = datetime.fromisoformat(raw)
            return when.astimezone().strftime("%Y-%m-%d %H:%M")
        except ValueError:
            return raw

    @Property(int, notify=shieldsListInfoChanged)
    def shieldsDomainCount(self) -> int:
        count = self._shields_meta.get("domainCount")
        return count if isinstance(count, int) else len(self._interceptor.blocked_domains)

    @Property(bool, notify=shieldsListInfoChanged)
    def shieldsAutoUpdate(self) -> bool:
        return self._shields_auto_update

    @Slot()
    def toggleShieldsAutoUpdate(self) -> None:
        self._shields_auto_update = not self._shields_auto_update
        save_setting("shieldsAutoUpdate", self._shields_auto_update)
        self.shieldsListInfoChanged.emit()
        if self._shields_auto_update:
            self._check_shields_auto_update()

    def start_shields_auto_update(self) -> None:
        """Main window only (web-app windows use whatever list was saved):
        check a few seconds after start, then every few hours for long
        sessions. Downloads only when the list is missing or a week old."""
        QTimer.singleShot(SHIELDS_FIRST_CHECK_DELAY_MS, self._check_shields_auto_update)
        self._shields_auto_timer = QTimer(self)
        self._shields_auto_timer.setInterval(SHIELDS_RECHECK_INTERVAL_MS)
        self._shields_auto_timer.timeout.connect(self._check_shields_auto_update)
        self._shields_auto_timer.start()

    @Slot()
    def _check_shields_auto_update(self) -> None:
        if not self._shields_auto_update or self._shields_updating:
            return
        # The cache file is what load_blocked_domains() uses; without it the
        # meta date means nothing (e.g. a deleted cache).
        last = self._shields_meta.get("lastUpdated") if SHIELDS_CACHE_PATH.exists() else None
        if reyva_core.shields_update_due(last):
            self.updateShieldsFilterList()

    @Slot()
    def updateShieldsFilterList(self) -> None:
        if self._shields_updating:
            return
        self._shields_updating = True
        self.shieldsListInfoChanged.emit()
        self._shields_update_worker = ShieldsUpdateWorker()
        self._shields_update_worker.finished_ok.connect(self._on_shields_update_finished)
        self._shields_update_worker.start()

    @Slot(bool, str, int)
    def _on_shields_update_finished(self, ok: bool, message: str, domain_count: int) -> None:
        self._shields_updating = False
        if ok:
            worker = self._shields_update_worker
            # The worker already parsed the list; re-reading the saved file
            # here would parse ~150k lines again on the UI thread.
            self._interceptor.blocked_domains = worker.domains if worker is not None and worker.domains else _parse_domain_lines(
                SHIELDS_CACHE_PATH.read_text(encoding="utf-8")
            )
            self._shields_meta = load_shields_meta()
        self.shieldsListInfoChanged.emit()
        self.shieldsUpdateFinished.emit(ok, message)

    def _load_bookmarks(self) -> list[dict]:
        try:
            data = json.loads(self._bookmarks_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return [
                    entry
                    for entry in data
                    if isinstance(entry, dict) and isinstance(entry.get("url"), str)
                ]
        except (OSError, json.JSONDecodeError):
            pass
        return []

    def _save_bookmarks(self) -> None:
        self._bookmarks_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temp_path = self._bookmarks_path.with_suffix(".tmp")
        with open(temp_path, "w", encoding="utf-8") as handle:
            json.dump(self._bookmarks, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.chmod(temp_path, 0o600)
        os.replace(temp_path, self._bookmarks_path)

    def _load_shortcuts(self) -> list[dict]:
        try:
            data = json.loads(self._shortcuts_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return [
                    {"title": str(entry.get("title", "")), "url": entry["url"]}
                    for entry in data
                    if isinstance(entry, dict) and isinstance(entry.get("url"), str)
                ][:MAX_SHORTCUTS]
        except (OSError, json.JSONDecodeError):
            pass
        return []

    def _save_shortcuts(self) -> None:
        self._shortcuts_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temp_path = self._shortcuts_path.with_suffix(".tmp")
        with open(temp_path, "w", encoding="utf-8") as handle:
            json.dump(self._shortcuts, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.chmod(temp_path, 0o600)
        os.replace(temp_path, self._shortcuts_path)
        self.shortcutsChanged.emit()

    def _load_password_blocklist(self) -> list[str]:
        try:
            data = json.loads(self._password_blocklist_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                origins = {
                    origin
                    for origin in (
                        normalize_origin(entry) for entry in data if isinstance(entry, str)
                    )
                    if origin
                }
                return sorted(origins)
        except (OSError, json.JSONDecodeError):
            pass
        return []

    def _save_password_blocklist(self) -> None:
        self._password_blocklist_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temp_path = self._password_blocklist_path.with_suffix(".tmp")
        with open(temp_path, "w", encoding="utf-8") as handle:
            json.dump(self._password_blocklist, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.chmod(temp_path, 0o600)
        os.replace(temp_path, self._password_blocklist_path)

    def isPasswordSaveBlocked(self, origin: str) -> bool:
        return normalize_origin(origin) in self._password_blocklist

    def hasSavedPassword(self, origin: str, username: str, password: str) -> bool:
        normalized_origin = normalize_origin(origin)
        cleaned_username = username.strip()
        if not normalized_origin or not cleaned_username or not password:
            return False
        try:
            for credential in self._password_vault.get_credentials(normalized_origin):
                if (
                    credential.get("username") == cleaned_username
                    and credential.get("password") == password
                ):
                    return True
        except Exception:
            return False
        return False

    @Property("QVariantList", notify=bookmarksChanged)
    def bookmarks(self):
        return self._bookmarks

    @Property(int, notify=bookmarksChanged)
    def bookmarksVersion(self) -> int:
        return len(self._bookmarks)

    @Property("QVariantList", notify=shortcutsChanged)
    def shortcuts(self):
        return self._shortcuts

    @Slot(str, str, result=bool)
    def addShortcut(self, title: str, url: str) -> bool:
        return self.updateShortcut(-1, title, url)

    # index -1 appends; returns False when the address isn't a usable web address.
    @Slot(int, str, str, result=bool)
    def updateShortcut(self, index: int, title: str, url: str) -> bool:
        cleaned = normalize_shortcut_url(url)
        if not cleaned:
            return False
        entry = {"title": (title.strip() or QUrl(cleaned).host())[:60], "url": cleaned}
        if index < 0:
            if len(self._shortcuts) >= MAX_SHORTCUTS:
                return False
            self._shortcuts.append(entry)
        elif index < len(self._shortcuts):
            self._shortcuts[index] = entry
        else:
            return False
        self._save_shortcuts()
        return True

    @Slot(int)
    def removeShortcut(self, index: int) -> None:
        if 0 <= index < len(self._shortcuts):
            del self._shortcuts[index]
            self._save_shortcuts()

    @Property("QVariantList", notify=passwordsChanged)
    def passwordOrigins(self):
        try:
            return self._password_vault.list_all_origins()
        except Exception:
            return []

    @Slot(str, result=bool)
    def isBookmarked(self, url: str) -> bool:
        return any(item.get("url") == url for item in self._bookmarks)

    @Slot(str, str)
    def addBookmark(self, url: str, title: str) -> None:
        parsed = QUrl(url)
        if parsed.scheme() not in {"http", "https"} or not parsed.host() or self.isBookmarked(url):
            return
        self._bookmarks.append({"url": url, "title": (title or parsed.host()).strip()[:240], "folder": ""})
        self._save_bookmarks()
        self.bookmarksChanged.emit()

    @Slot(str)
    def removeBookmark(self, url: str) -> None:
        updated = [item for item in self._bookmarks if item.get("url") != url]
        if len(updated) == len(self._bookmarks):
            return
        self._bookmarks = updated
        self._save_bookmarks()
        self.bookmarksChanged.emit()

    @Slot()
    def resetBookmarks(self) -> None:
        if not self._bookmarks:
            return
        self._bookmarks = []
        self._save_bookmarks()
        self.bookmarksChanged.emit()

    @Slot()
    def chooseBookmarkImport(self) -> None:
        try:
            path = choose_open_file(
                Path.home(),
                "Import Bookmarks",
                [("Bookmark HTML", ["*.html", "*.htm"]), ("All files", ["*"])],
            )
        except RuntimeError as error:
            self.bookmarkImportFinished.emit(0, f"Could not open bookmark picker: {error}")
            return
        if path:
            self.importBookmarks(path)

    @Slot(str)
    def importBookmarks(self, path: str) -> None:
        try:
            bookmark_file = Path(path)
            if bookmark_file.stat().st_size > 5 * 1024 * 1024:
                raise ValueError("The bookmark file is too large.")
            parser = BookmarkImportParser()
            parser.feed(bookmark_file.read_text(encoding="utf-8", errors="replace"))
            parser.close()
            by_url = {item.get("url"): item for item in self._bookmarks}
            added = 0
            updated = 0
            for url, title, folder in parser.entries:
                parsed = QUrl(url)
                if parsed.scheme() not in {"http", "https"} or not parsed.host():
                    continue
                folder = folder[:240]
                existing_item = by_url.get(url)
                if existing_item is None:
                    new_item = {
                        "url": url,
                        "title": (title or parsed.host()).strip()[:240],
                        "folder": folder,
                    }
                    self._bookmarks.append(new_item)
                    by_url[url] = new_item
                    added += 1
                elif folder and not existing_item.get("folder"):
                    existing_item["folder"] = folder
                    updated += 1
            if added or updated:
                self._save_bookmarks()
                self.bookmarksChanged.emit()
            parts = []
            if added:
                parts.append("imported {} bookmark{}".format(added, "s" if added != 1 else ""))
            if updated:
                parts.append("added folders to {} existing bookmark{}".format(updated, "s" if updated != 1 else ""))
            message = (", ".join(parts) + ".").capitalize() if parts else "No new bookmarks or folders found."
            self.bookmarkImportFinished.emit(added + updated, message)
        except (OSError, ValueError) as error:
            self.bookmarkImportFinished.emit(0, f"Could not import bookmarks: {error}")

    @Slot()
    def choosePasswordImport(self) -> None:
        try:
            path = choose_open_file(
                Path.home() / "Downloads",
                "Import Passwords",
                [("Password CSV", ["*.csv", "*.CSV"]), ("All files", ["*"])],
            )
        except RuntimeError as error:
            self.passwordImportFinished.emit(0, f"Could not open password picker: {error}")
            return
        if path:
            self.importPasswords(path)

    @Slot(str)
    def importPasswords(self, path: str) -> None:
        imported = 0
        skipped = 0
        try:
            password_file = Path(path)
            if password_file.stat().st_size > PASSWORD_IMPORT_MAX_BYTES:
                raise ValueError("The password file is too large.")
            with open(password_file, "r", encoding="utf-8-sig", errors="replace", newline="") as handle:
                reader = csv.DictReader(handle)
                if not reader.fieldnames:
                    raise ValueError("The password file has no header row.")
                normalized_headers = {
                    _normalized_csv_header(name)
                    for name in reader.fieldnames
                    if isinstance(name, str)
                }
                if not normalized_headers & _PASSWORD_CSV_ORIGIN_HEADERS:
                    raise ValueError("The password file is missing a URL/origin column.")
                if not normalized_headers & _PASSWORD_CSV_USERNAME_HEADERS:
                    raise ValueError("The password file is missing a username column.")
                if not normalized_headers & _PASSWORD_CSV_PASSWORD_HEADERS:
                    raise ValueError("The password file is missing a password column.")
                for row in reader:
                    if not isinstance(row, dict):
                        skipped += 1
                        continue
                    raw_origin = _csv_row_value(row, _PASSWORD_CSV_ORIGIN_HEADERS)
                    normalized_origin = normalize_origin(raw_origin)
                    if (
                        not normalized_origin
                        and raw_origin
                        and "://" not in raw_origin
                        and "." in raw_origin
                        and " " not in raw_origin
                    ):
                        normalized_origin = normalize_origin("https://" + raw_origin)
                    username = _csv_row_value(row, _PASSWORD_CSV_USERNAME_HEADERS).strip()
                    password = _csv_row_value(row, _PASSWORD_CSV_PASSWORD_HEADERS)
                    if not normalized_origin or not username or not password:
                        skipped += 1
                        continue
                    if self.hasSavedPassword(normalized_origin, username, password):
                        skipped += 1
                        continue
                    self._password_vault.save_credential(normalized_origin, username, password)
                    imported += 1
        except (OSError, ValueError, csv.Error) as error:
            self.passwordImportFinished.emit(0, f"Could not import passwords: {error}")
            return
        except Exception as error:
            if self.passwordWalletMissing():
                self.passwordImportFinished.emit(0, WALLET_SETUP_NOTE)
            else:
                self.passwordImportFinished.emit(0, f"Could not import passwords: {error}")
            return

        self.passwordsChanged.emit()
        if imported == 1 and skipped == 0:
            message = "Imported 1 password."
        elif imported > 0 and skipped == 0:
            message = f"Imported {imported} passwords."
        elif imported > 0:
            message = f"Imported {imported} passwords, skipped {skipped} rows."
        elif skipped > 0:
            message = f"No passwords imported. Skipped {skipped} rows."
        else:
            message = "No passwords found in the file."
        self.passwordImportFinished.emit(imported, message)

    @Slot(result=bool)
    def passwordWalletMissing(self) -> bool:
        check = getattr(self._password_vault, "wallet_missing", None)
        return bool(check and check())

    @Slot(result=str)
    def passwordWalletSetupNote(self) -> str:
        return WALLET_SETUP_NOTE

    @Slot(str, str, str)
    def savePassword(self, origin: str, username: str, password: str) -> None:
        normalized_origin = normalize_origin(origin)
        cleaned_username = username.strip()
        if not normalized_origin or not cleaned_username or not password:
            return
        try:
            self._password_vault.save_credential(normalized_origin, cleaned_username, password)
        except Exception as error:
            self.notify("Passwords unavailable", WALLET_SETUP_NOTE if self.passwordWalletMissing() else str(error))
            return
        self.passwordsChanged.emit()

    @Slot(str, result="QVariantList")
    def getPasswordsForOrigin(self, origin: str):
        normalized_origin = normalize_origin(origin)
        if not normalized_origin:
            return []
        try:
            return self._password_vault.get_credentials(normalized_origin)
        except Exception:
            return []

    # Saved Passwords > Show / Copy: one account's password, asked for only
    # when the person clicks, never kept in the dialog's list.
    @Slot(str, str, result=str)
    def savedPassword(self, origin: str, username: str) -> str:
        for entry in self.getPasswordsForOrigin(origin):
            if entry.get("username") == username:
                return entry.get("password", "")
        return ""

    @Slot(str, str, result=bool)
    def copySavedPassword(self, origin: str, username: str) -> bool:
        password = self.savedPassword(origin, username)
        if not password:
            return False
        QApplication.clipboard().setText(password)
        return True

    @Slot(str, str)
    def deletePassword(self, origin: str, username: str) -> None:
        normalized_origin = normalize_origin(origin)
        cleaned_username = username.strip()
        if not normalized_origin or not cleaned_username:
            return
        try:
            self._password_vault.delete_credential(normalized_origin, cleaned_username)
        except Exception as error:
            self.notify("Passwords unavailable", str(error))
            return
        self.passwordsChanged.emit()

    @Slot()
    def resetPasswords(self) -> None:
        try:
            origins = self._password_vault.list_all_origins()
            for origin in origins:
                for credential in self._password_vault.get_credentials(origin):
                    username = credential.get("username", "")
                    if username:
                        self._password_vault.delete_credential(origin, username)
        except Exception as error:
            self.notify("Passwords unavailable", str(error))
            return
        self.passwordsChanged.emit()

    @Slot(str)
    def blockPasswordSaveForOrigin(self, origin: str) -> None:
        normalized_origin = normalize_origin(origin)
        if not normalized_origin or normalized_origin in self._password_blocklist:
            return
        self._password_blocklist.append(normalized_origin)
        self._password_blocklist.sort()
        self._save_password_blocklist()

    @Property(bool, notify=shieldsChanged)
    def shieldsEnabled(self) -> bool:
        return self._interceptor.enabled

    @Slot()
    def toggleShields(self) -> None:
        self._interceptor.enabled = not self._interceptor.enabled
        self.shieldsChanged.emit()

    @Property(int, notify=blockedRequestCountChanged)
    def blockedRequestCount(self) -> int:
        return self._blocked_request_count

    @Property(str, notify=currentSiteChanged)
    def currentSite(self) -> str:
        return self._current_site

    @Property(bool, notify=currentSiteShieldsChanged)
    def currentSiteShieldsEnabled(self) -> bool:
        return bool(self._current_site) and self._interceptor.site_enabled(self._current_site)

    @Slot(str)
    def setCurrentSite(self, url: str) -> None:
        host = QUrl(url).host().lower().rstrip(".")
        if host != self._current_site:
            self._current_site = host
            self.currentSiteChanged.emit()
            self.currentSiteShieldsChanged.emit()

    @Slot()
    def toggleCurrentSiteShields(self) -> None:
        if not self._current_site:
            return
        self._interceptor.toggle_site(self._current_site)
        self.currentSiteShieldsChanged.emit()

    @Slot(str)
    def _record_blocked(self, first_party: str) -> None:
        self._blocked_request_count += 1
        self._blocked_by_site[first_party] = self._blocked_by_site.get(first_party, 0) + 1
        self.blockedRequestCountChanged.emit()

    @Property(int, notify=blockedRequestCountChanged)
    def currentSiteBlockedCount(self) -> int:
        return self._blocked_by_site.get(self._current_site, 0)

    # HTTPS upgrade fallback. Reyva asks for https:// whenever a page is
    # requested over http://; a site with no working HTTPS then failed with a
    # bare connection error. The page now says so and offers HTTP.
    @Slot(str, result=bool)
    def httpsUpgradeFailed(self, url: str) -> bool:
        parsed = QUrl(url)
        host = parsed.host().lower().rstrip(".")
        return (parsed.scheme() == "https" and host in self._interceptor.upgraded_hosts
                and host not in self._interceptor.http_allowed_hosts)

    @Slot(str, result=str)
    def allowInsecureSite(self, url: str) -> str:
        """Opens this site over plain HTTP for the rest of the session; returns
        the http:// address to load."""
        parsed = QUrl(url)
        host = parsed.host().lower().rstrip(".")
        if parsed.scheme() not in {"http", "https"} or not host:
            return ""
        self._interceptor.http_allowed_hosts.add(host)
        parsed.setScheme("http")
        return parsed.toString()

    @Slot()
    def persistShieldsStats(self) -> None:
        # Called once, on app quit -- rolls this session's in-memory count
        # into the durable lifetime total rather than replacing it, since
        # this method fires exactly once per session close, not per block.
        if self._blocked_request_count == 0:
            return
        try:
            existing = json.loads(SHIELDS_STATS_PATH.read_text(encoding="utf-8"))
            lifetime = existing.get("lifetimeBlocked", 0)
            if not isinstance(lifetime, int):
                lifetime = 0
        except (OSError, json.JSONDecodeError):
            lifetime = 0
        try:
            SHIELDS_STATE_DIR.mkdir(parents=True, exist_ok=True)
            SHIELDS_STATS_PATH.write_text(
                json.dumps({"lifetimeBlocked": lifetime + self._blocked_request_count}),
                encoding="utf-8",
            )
        except OSError:
            pass

    @Property(str, notify=searchEngineChanged)
    def searchEngine(self) -> str:
        return self._search_engine

    @Property(str, notify=searchEngineChanged)
    def searchBase(self) -> str:
        if self._search_engine == "DuckDuckGo":
            return "https://duckduckgo.com/?q="
        return "https://www.startpage.com/do/dsearch?query="

    @Slot(str)
    def setSearchEngine(self, engine: str) -> None:
        if engine in {"DuckDuckGo", "Startpage"} and engine != self._search_engine:
            self._search_engine = engine
            save_setting("searchEngine", engine)
            self.searchEngineChanged.emit()

    @Property(str, constant=True)
    def appVersion(self) -> str:
        return APP_VERSION

    # New Tab dashboard: local matches only (open tabs come from QML's own
    # tab list; nothing typed here is sent anywhere until Enter searches).
    @Slot(str, "QVariantList", str, result="QVariantList")
    def dashboardResults(self, query: str, tabs, kind: str) -> list:
        return reyva_core.dashboard_results(query, tabs or [], self._bookmarks,
                                            self.installedWebApps if self._web_apps_supported else [], kind or "all")

    # ---- Opt-in crash recovery (Settings > Restore tabs after a crash).
    @Property(bool, notify=crashRecoveryChanged)
    def crashRecovery(self) -> bool:
        return self._crash_recovery

    @Slot()
    def toggleCrashRecovery(self) -> None:
        self._crash_recovery = not self._crash_recovery
        save_setting("crashRecovery", self._crash_recovery)
        if not self._crash_recovery:
            # Off means nothing is kept, including leftovers of a crash.
            self._recovery.discard_all()
            self._pending_recovery = None
        self.crashRecoveryChanged.emit()

    def check_unclean_shutdown(self) -> None:
        """At start-up: tabs of an earlier Reyva that crashed, if recovery is on."""
        if self._crash_recovery:
            self._pending_recovery = self._recovery.unclean_sessions()
        else:
            # Recovery off: never keep or offer anything.
            self._recovery.discard_unclean()

    @Slot(result="QVariantMap")
    def pendingRecovery(self) -> dict:
        return self._pending_recovery or {}

    @Slot()
    def finishRecovery(self) -> None:
        """After Restore or Discard: the earlier session's file is deleted."""
        self._pending_recovery = None
        self._recovery.discard_unclean()

    @Slot("QVariantList", int)
    def saveSession(self, tabs, current: int) -> None:
        if self._crash_recovery:
            self._recovery.save(tabs or [], current)

    @Slot()
    def endSession(self) -> None:
        """Clean exit: this session's recovery file is removed."""
        self._recovery.stop()

    # ---- First-run welcome.
    @Property(bool, notify=onboardingChanged)
    def onboardingCompleted(self) -> bool:
        return self._onboarding_completed

    @Slot(bool)
    def setOnboardingCompleted(self, done: bool) -> None:
        if done != self._onboarding_completed:
            self._onboarding_completed = done
            save_setting("onboardingCompleted", done)
            self.onboardingChanged.emit()

    # ---- Tabs along the top (default) or in a sidebar.
    @Property(str, notify=tabLayoutChanged)
    def tabLayout(self) -> str:
        return self._tab_layout

    @Property(bool, notify=tabLayoutChanged)
    def sideTabsCollapsed(self) -> bool:
        return self._side_tabs_collapsed

    @Slot(bool)
    def setSideTabsCollapsed(self, collapsed: bool) -> None:
        if collapsed != self._side_tabs_collapsed:
            self._side_tabs_collapsed = collapsed
            save_setting("sideTabsCollapsed", collapsed)
            self.tabLayoutChanged.emit()

    @Slot(str)
    def setTabLayout(self, layout: str) -> None:
        if layout in {"horizontal", "vertical"} and layout != self._tab_layout:
            self._tab_layout = layout
            save_setting("tabLayout", layout)
            self.tabLayoutChanged.emit()

    @Property(str, constant=True)
    def installKind(self) -> str:
        if IS_FLATPAK:
            return "Flatpak"
        if IS_WINDOWS:
            return "Windows"
        if str(APP_DIR).startswith("/opt/reyos-browser"):
            return "Ubuntu/Debian package"
        return "Run from source"

    @Property(str, constant=True)
    def engineVersion(self) -> str:
        from PySide6 import QtWebEngineCore

        chromium = getattr(QtWebEngineCore, "qWebEngineChromiumVersion", lambda: "")()
        patches = getattr(QtWebEngineCore, "qWebEngineChromiumSecurityPatchVersion", lambda: "")()
        qt = getattr(QtWebEngineCore, "qWebEngineVersion", lambda: "")()
        text = f"Chromium {chromium}" if chromium else "Chromium"
        if patches:
            text += f" (security patches {patches})"
        return f"{text}\nQt WebEngine {qt}" if qt else text

    @Property(bool, constant=True)
    def sandboxed(self) -> bool:
        """True in the Flatpak build, where launchers can't be written to the host
        and host apps (KWallet Manager) can't be started."""
        return IS_FLATPAK

    @Property(bool, constant=True)
    def webAppsSupported(self) -> bool:
        """Install as App works everywhere except a Flatpak on a desktop
        without the DynamicLauncher portal."""
        return self._web_apps_supported

    @Property(bool, notify=lowMemoryChanged)
    def lowMemoryMode(self) -> bool:
        return self._low_memory_mode

    @Slot()
    def toggleLowMemoryMode(self) -> None:
        self._low_memory_mode = not self._low_memory_mode
        save_low_memory_mode(self._low_memory_mode)
        self.lowMemoryChanged.emit()

    # Downloads can go somewhere other than Downloads. A download goes
    # straight into the picked folder whenever Reyva can write there
    # (Downloads, and in the Flatpak also /run/media and /media: USB sticks
    # and other partitions). Downloading to Downloads first and moving it
    # afterwards filled a 20 GB system drive with two PS2 games, so that is
    # only the fallback for a folder the sandbox can't reach (the portal
    # then grants write access to exactly the picked file, and Chromium
    # can't create its temporary .download file next to it).
    @Property(bool, notify=askDownloadLocationChanged)
    def askDownloadLocation(self) -> bool:
        return self._ask_download_location

    @Slot()
    def toggleAskDownloadLocation(self) -> None:
        self._ask_download_location = not self._ask_download_location
        save_setting("askDownloadLocation", self._ask_download_location)
        self.askDownloadLocationChanged.emit()

    @Slot(str, result=str)
    def chooseDownloadLocation(self, name: str) -> str:
        """Where to save a download: a path, or "" when cancelled."""
        downloads = Path.home() / "Downloads"
        dialog = QFileDialog()
        dialog.setWindowTitle("Save download as")
        dialog.setAcceptMode(QFileDialog.AcceptSave)
        dialog.setDirectory(str(downloads if downloads.is_dir() else Path.home()))
        dialog.selectFile(safe_file_name(name))
        # Same as choose_open_file: in Flatpak the native dialog is the portal.
        dialog.setOption(QFileDialog.DontUseNativeDialog, not IS_FLATPAK)
        if not dialog.exec() or not dialog.selectedFiles():
            return ""
        picked = dialog.selectedFiles()[0]
        picked = os.path.join(os.path.dirname(picked), safe_file_name(os.path.basename(picked)))
        # In the Flatpak the portal hands back /run/user/<uid>/doc/<id>/<name>
        # even for a folder Reyva may write to (a USB stick under /run/media).
        # Use the real path when its folder is writable here, so the download
        # can go straight there (see canDownloadInto).
        real = host_path(picked)
        if real != picked and os.access(os.path.dirname(real), os.W_OK):
            return real
        return picked

    @Slot(str, result=bool)
    def canDownloadInto(self, target: str) -> bool:
        """True when Chromium can write straight into the picked file's folder."""
        folder = os.path.dirname(target)
        if re.match(r"^/run/user/\d+/doc/", folder):
            return False
        return os.path.isdir(folder) and os.access(folder, os.W_OK)

    @Slot(int, str, str)
    def moveDownload(self, download_id: int, source: str, target: str) -> None:
        """Moves a finished download to the chosen place, off the UI thread
        (a game or an ISO can be gigabytes). downloadMoved(id, path, ok)."""
        def work():
            try:
                if os.path.abspath(source) != os.path.abspath(target):
                    try:
                        os.replace(source, target)
                    except OSError:
                        # Another drive, or a portal path: copy, then remove.
                        shutil.copyfile(source, target)
                        os.remove(source)
                self.downloadMoved.emit(download_id, target, host_path(target), True)
            except OSError:
                self.downloadMoved.emit(download_id, source, host_path(source), False)
        threading.Thread(target=work, daemon=True).start()

    # Printing: QML renders the tab with WebEngineView.printToPdf() into a
    # temp file, then hands it here. Never print a single frame: printing the
    # PDF viewer's inner frame crashes QtWebEngine 6.11.
    @Slot(result=str)
    def newPrintFile(self) -> str:
        fd, path = tempfile.mkstemp(prefix="reyva-print-", suffix=".pdf")
        os.close(fd)
        self._print_files.add(path)
        return path

    @Slot()
    def removePrintFiles(self) -> None:
        """At quit: temp PDFs of a print preview that was still open."""
        for path in self._print_files:
            Path(path).unlink(missing_ok=True)
        self._print_files.clear()

    @Slot(result=int)
    def printPageSizeId(self) -> int:
        # The default printer's paper (Letter in the US); A4 if none is known.
        from PySide6.QtPrintSupport import QPrinter

        return QPrinter().pageLayout().pageSize().id().value

    @Slot(str, str, bool, str)
    def finishPrintJob(self, pdf_path: str, title: str, success: bool, mode: str) -> None:
        try:
            if not success or not os.path.getsize(pdf_path):
                self.notify("Couldn't print", "This page couldn't be turned into a printable document.")
            elif mode == "save":
                self._save_pdf_copy(pdf_path, title)
            else:
                self._print_pdf(pdf_path, title)
        except Exception as error:
            self.notify("Couldn't print", str(error))
        finally:
            Path(pdf_path).unlink(missing_ok=True)
            self._print_files.discard(pdf_path)

    @staticmethod
    def _suggested_pdf_path(title: str) -> Path:
        downloads = Path.home() / "Downloads"
        name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", title or "").strip()[:120] or "Page"
        return (downloads if downloads.is_dir() else Path.home()) / f"{name}.pdf"

    def _save_pdf_copy(self, pdf_path: str, title: str) -> None:
        suggested = self._suggested_pdf_path(title)
        dialog = QFileDialog()
        dialog.setWindowTitle("Save Page as PDF")
        dialog.setAcceptMode(QFileDialog.AcceptSave)
        dialog.setDirectory(str(suggested.parent))
        dialog.selectFile(suggested.name)
        dialog.setDefaultSuffix("pdf")
        # Same as choose_open_file: in Flatpak the native dialog is the portal.
        dialog.setOption(QFileDialog.DontUseNativeDialog, not IS_FLATPAK)
        dialog.setNameFilters(["PDF documents (*.pdf)"])
        if not dialog.exec() or not dialog.selectedFiles():
            return
        target = dialog.selectedFiles()[0]
        shutil.copyfile(pdf_path, target)
        self.notify("Saved as PDF", Path(target).name)

    def _print_pdf(self, pdf_path: str, title: str) -> None:
        from PySide6.QtPdf import QPdfDocument
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter

        document = QPdfDocument()
        document.load(pdf_path)
        page_count = document.pageCount()
        if page_count <= 0:
            self.notify("Couldn't print", "This page couldn't be turned into a printable document.")
            return

        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setDocName(title or "Reyva")
        printer.setFromTo(1, page_count)
        dialog = QPrintDialog(printer)
        dialog.setWindowTitle("Print")
        dialog.setMinMax(1, page_count)
        # Qt's own dialog leaves "Print to File" without a file name on Wayland
        # (only the home folder), and the Flatpak can only write to Downloads.
        file_field = dialog.findChild(QLineEdit, "filename")
        if file_field is not None:
            file_field.setText(str(self._suggested_pdf_path(title)))
        if not dialog.exec():
            return

        pages = list(range(page_count))
        if printer.printRange() == QPrinter.PrintRange.PageRange:
            ranges = printer.pageRanges()
            pages = [page for page in pages if ranges.contains(page + 1)]
        if not pages:
            return

        # "Print to File (PDF)" with nothing to cut out: keep Chromium's vector
        # PDF (sharp, searchable text) instead of re-drawing it as images.
        output_file = printer.outputFileName()
        to_file = printer.outputFormat() == QPrinter.OutputFormat.PdfFormat and bool(output_file)
        cant_write = "Reyva couldn't write that file. Save it in Downloads, or use Save Page as PDF to pick another folder."
        if to_file and len(pages) == page_count and printer.copyCount() == 1:
            try:
                shutil.copyfile(pdf_path, output_file)
            except OSError:
                self.notify("Couldn't save the PDF", cant_write)
                return
            self.notify("Saved as PDF", Path(output_file).name)
            return

        if not draw_pdf_pages(document, printer, pages):
            if to_file:
                self.notify("Couldn't save the PDF", cant_write)
            else:
                self.notify("Couldn't print", "The printer could not be opened.")

    # Print preview (qml/components/PrintPreview.qml): the same temp PDF stays
    # open while the user changes settings; QML deletes it with discardPrintFile.
    @Slot(result="QVariantList")
    def printDestinations(self) -> list:
        from PySide6.QtPrintSupport import QPrinterInfo

        default = QPrinterInfo.defaultPrinterName()
        names = sorted((info.printerName() for info in QPrinterInfo.availablePrinters()), key=lambda name: (name != default, name.lower()))
        return [{"name": name, "label": f"{name} (default)" if name == default else name} for name in names]

    @Slot(result="QVariantList")
    def paperSizes(self) -> list:
        from PySide6.QtGui import QPageSize

        ids = [QPageSize.PageSizeId.Letter, QPageSize.PageSizeId.Legal, QPageSize.PageSizeId.Tabloid, QPageSize.PageSizeId.A3, QPageSize.PageSizeId.A4, QPageSize.PageSizeId.A5]
        return [{"name": QPageSize.name(size_id), "id": size_id.value} for size_id in ids]

    @Slot(str, result="QVariantMap")
    def loadPrintPreview(self, pdf_path: str) -> dict:
        pages, aspect = self.print_preview_images.load(pdf_path)
        return {"pages": pages, "aspect": aspect}

    @Slot(str, int, result="QVariantList")
    def selectedPages(self, spec: str, page_count: int) -> list:
        return [page + 1 for page in parse_page_ranges(spec, page_count)]

    @Slot(str)
    def discardPrintFile(self, pdf_path: str) -> None:
        self.print_preview_images.unload(pdf_path)
        if pdf_path:
            Path(pdf_path).unlink(missing_ok=True)
            self._print_files.discard(pdf_path)

    @Slot(str, str, str, str, int, bool, bool, int, bool, result=str)
    def printFromPreview(self, pdf_path: str, title: str, printer_name: str, spec: str, copies: int, color: bool, two_sided: bool, paper_id: int, landscape: bool) -> str:
        from PySide6.QtGui import QPageLayout, QPageSize
        from PySide6.QtPdf import QPdfDocument
        from PySide6.QtPrintSupport import QPrinter

        document = QPdfDocument()
        document.load(pdf_path)
        pages = parse_page_ranges(spec, document.pageCount())
        if not pages:
            return "Enter pages like 1-3, 5."
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setPrinterName(printer_name)
        if not printer.isValid():
            return f"The printer {printer_name} isn't available."
        printer.setDocName(title or "Reyva")
        printer.setCopyCount(max(1, copies))
        printer.setColorMode(QPrinter.ColorMode.Color if color else QPrinter.ColorMode.GrayScale)
        printer.setDuplex(QPrinter.DuplexMode.DuplexLongSide if two_sided else QPrinter.DuplexMode.DuplexNone)
        printer.setPageSize(QPageSize(QPageSize.PageSizeId(paper_id)))
        printer.setPageOrientation(QPageLayout.Orientation.Landscape if landscape else QPageLayout.Orientation.Portrait)
        if not draw_pdf_pages(document, printer, pages):
            return "The printer could not be opened."
        self.notify("Sent to printer", f"{title or 'Page'} → {printer_name}")
        return ""

    @Slot(str, str, str, result=str)
    def savePreviewAsPdf(self, pdf_path: str, title: str, spec: str) -> str:
        from PySide6.QtPdf import QPdfDocument
        from PySide6.QtPrintSupport import QPrinter

        document = QPdfDocument()
        document.load(pdf_path)
        pages = parse_page_ranges(spec, document.pageCount())
        if not pages:
            return "Enter pages like 1-3, 5."
        suggested = self._suggested_pdf_path(title)
        dialog = QFileDialog()
        dialog.setWindowTitle("Save as PDF")
        dialog.setAcceptMode(QFileDialog.AcceptSave)
        dialog.setDirectory(str(suggested.parent))
        dialog.selectFile(suggested.name)
        dialog.setDefaultSuffix("pdf")
        dialog.setOption(QFileDialog.DontUseNativeDialog, not IS_FLATPAK)
        dialog.setNameFilters(["PDF documents (*.pdf)"])
        if not dialog.exec() or not dialog.selectedFiles():
            return "cancelled"
        target = dialog.selectedFiles()[0]
        try:
            if len(pages) == document.pageCount():
                # Keep Chromium's vector PDF (sharp, searchable text).
                shutil.copyfile(pdf_path, target)
            else:
                printer = QPrinter(QPrinter.PrinterMode.HighResolution)
                printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
                printer.setOutputFileName(target)
                if not draw_pdf_pages(document, printer, pages):
                    raise OSError("can't write the file")
        except OSError:
            return "Reyva couldn't write that file. Save it in Downloads, or pick another folder."
        self.notify("Saved as PDF", Path(target).name)
        return ""

    @Slot(str, str)
    def printWithSystemDialog(self, pdf_path: str, title: str) -> None:
        try:
            self._print_pdf(pdf_path, title)
        except Exception as error:
            self.notify("Couldn't print", str(error))

    @Slot(str)
    def showInFolder(self, path: str) -> None:
        """Opens the file manager at a downloaded file (selected) or, for a
        folder, at the folder itself. Qt's openUrl on a folder goes through
        the portal's OpenFile in the Flatpak, which opened nothing on a real
        ReyOS install; the file manager's own D-Bus service (FileManager1,
        what Dolphin and Nautilus implement) opens it and selects the file."""
        is_dir = os.path.isdir(path)
        if not is_dir and not os.path.exists(path):
            path, is_dir = os.path.dirname(path), True
        if IS_WINDOWS:
            target = os.path.normpath(path)
            subprocess.Popen(["explorer", target] if is_dir else f'explorer /select,"{target}"')
            return
        try:
            from PySide6.QtDBus import QDBusConnection, QDBusInterface, QDBusMessage

            manager = QDBusInterface("org.freedesktop.FileManager1", "/org/freedesktop/FileManager1",
                                     "org.freedesktop.FileManager1", QDBusConnection.sessionBus())
            reply = manager.call("ShowFolders" if is_dir else "ShowItems", [QUrl.fromLocalFile(path).toString()], "")
            if reply.type() != QDBusMessage.MessageType.ErrorMessage:
                return
        except Exception:
            pass
        QDesktopServices.openUrl(QUrl.fromLocalFile(path if is_dir else os.path.dirname(path)))

    @Slot(str, str)
    def notify(self, title: str, message: str) -> None:
        """Send a desktop notification without retaining session data."""
        if IS_WINDOWS:
            self._windows_toast(title, message)
            return
        if shutil.which("notify-send") is None and linux_dbus is not None:
            try:
                linux_dbus.notify("Reyva", "com.reyapps.Reyva" if IS_FLATPAK else "reyos-browser", title, message)
            except Exception:
                pass
            return
        try:
            subprocess.Popen(
                ["notify-send", "-a", "Reyva", "-i", "reyos-browser", title, message],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            pass

    def _windows_toast(self, title: str, message: str) -> None:
        # Windows shows a balloon/toast only from a visible tray icon, so it's
        # shown for the message and hidden again afterwards.
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = getattr(self, "_tray", None)
        if tray is None:
            tray = QSystemTrayIcon(QIcon(str(APP_ICON_ICO)), self)
            tray.setToolTip("Reyva")
            self._tray = tray
            self._tray_hide_timer = QTimer(self)
            self._tray_hide_timer.setSingleShot(True)
            self._tray_hide_timer.timeout.connect(tray.hide)
        tray.show()
        tray.showMessage(title, message, QSystemTrayIcon.MessageIcon.Information, 5000)
        self._tray_hide_timer.start(8000)

    @staticmethod
    def _fetch_icon_image(icon_url: str) -> QImage | None:
        """Download a page's own declared icon link directly, bypassing Chromium's
        internal favicon cache -- that cache silently downsamples icons for its own
        tab-icon bookkeeping (confirmed live: a site's real 1024x1024 icon.png came
        back as a soft, blurry image via WebEngineView.icon/grabToImage, while
        fetching the same declared <link rel="icon"> URL directly was pixel-perfect).
        """
        try:
            request = urllib.request.Request(icon_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(request, timeout=5) as response:
                data = response.read(8 * 1024 * 1024)
        except (urllib.error.URLError, ValueError, OSError):
            return None
        image = QImage()
        if not image.loadFromData(data) or image.isNull():
            return None
        return image

    @Slot(str, str, str, str, result=bool)
    def installAsApp(self, url: str, title: str, icon_path: str, icon_url: str) -> bool:
        """Add a launcher (.desktop on Linux, Start menu shortcut on Windows) that
        reopens this page in its own chromeless window."""
        clean_url = re.sub(r"[\r\n]+", "", url or "")
        normalized = normalize_origin(clean_url)
        if not normalized:
            self.notify("Can't install this page", "Only regular http/https pages can be installed as an app.")
            return False
        display_title = re.sub(r"[\r\n]+", " ", title or "").strip()[:80] or QUrl(clean_url).host()
        app_id = _webapp_id(clean_url, display_title)
        icon_value = str(APP_DIR / "assets" / "reyos-browser-logo.png")
        try:
            if not IS_WINDOWS and not IS_FLATPAK:
                WEBAPPS_DESKTOP_DIR.mkdir(parents=True, exist_ok=True)
            fetched_icon = self._fetch_icon_image(icon_url) if icon_url else None
            if fetched_icon is not None:
                WEBAPPS_ICON_DIR.mkdir(parents=True, exist_ok=True)
                dest_icon = WEBAPPS_ICON_DIR / f"{app_id}.png"
                if fetched_icon.save(str(dest_icon), "PNG"):
                    icon_value = str(dest_icon)
            source_icon = Path(icon_path) if icon_path else None
            if icon_value == str(APP_DIR / "assets" / "reyos-browser-logo.png") and source_icon is not None and source_icon.is_file() and source_icon.stat().st_size > 0:
                WEBAPPS_ICON_DIR.mkdir(parents=True, exist_ok=True)
                dest_icon = WEBAPPS_ICON_DIR / f"{app_id}.png"
                shutil.copyfile(source_icon, dest_icon)
                icon_value = str(dest_icon)
            if source_icon is not None and source_icon.is_file():
                try:
                    source_icon.unlink()
                except OSError:
                    pass
            if IS_WINDOWS:
                return self._install_windows_webapp(app_id, clean_url, display_title, normalized, icon_value)
            if IS_FLATPAK:
                return self._install_portal_webapp(app_id, clean_url, display_title, normalized, icon_value)
            exec_value = " ".join(
                _quote_desktop_exec_arg(part)
                for part in (
                    "reyos-browser",
                    f"--app-url={clean_url}",
                    f"--app-title={display_title}",
                    f"--app-icon={icon_value}",
                )
            )
            entry = (
                "[Desktop Entry]\n"
                "Version=1.0\n"
                "Type=Application\n"
                f"Name={display_title}\n"
                f"Comment=Installed from {normalized} with Reyva\n"
                f"Exec={exec_value}\n"
                f"Icon={icon_value}\n"
                "Terminal=false\n"
                "Categories=Network;WebBrowser;\n"
                "StartupNotify=true\n"
                f"StartupWMClass={app_id}\n"
            )
            desktop_path = WEBAPPS_DESKTOP_DIR / f"{app_id}.desktop"
            temp_path = desktop_path.with_suffix(".tmp")
            temp_path.write_text(entry, encoding="utf-8")
            os.replace(temp_path, desktop_path)
            os.chmod(desktop_path, 0o644)
        except OSError as error:
            self.notify("Couldn't install app", f"{display_title}: {error}")
            return False
        try:
            subprocess.Popen(
                ["update-desktop-database", str(WEBAPPS_DESKTOP_DIR)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            pass
        self.notify("App installed", f"{display_title} was added to your app launcher.")
        self.installedWebAppsChanged.emit()
        return True

    def _install_windows_webapp(self, app_id: str, url: str, title: str, origin: str, png_icon: str) -> bool:
        WEBAPPS_ICON_DIR.mkdir(parents=True, exist_ok=True)
        ico_path = WEBAPPS_ICON_DIR / f"{app_id}.ico"
        image = QImage(png_icon)
        if image.isNull() or not image.scaled(256, 256, Qt.KeepAspectRatio, Qt.SmoothTransformation).save(str(ico_path), "ICO"):
            ico_path = APP_ICON_ICO
        command = _browser_launch_command()
        arguments = subprocess.list2cmdline([*command[1:], f"--app-url={url}", f"--app-title={title}", f"--app-icon={ico_path}"])
        safe_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", title).strip(" .") or app_id
        link_path = WEBAPPS_SHORTCUT_DIR / f"{safe_name}.lnk"
        try:
            WEBAPPS_SHORTCUT_DIR.mkdir(parents=True, exist_ok=True)
            _create_windows_shortcut(link_path, command[0], arguments, str(ico_path), f"Installed from {origin} with Reyva")
            apps = [entry for entry in _load_webapp_index() if entry["id"] != app_id]
            apps.append({
                "id": app_id,
                "name": title,
                "icon": str(ico_path),
                "comment": f"Installed from {origin} with Reyva",
                "shortcut": str(link_path),
                "url": url,
            })
            _save_webapp_index(apps)
        except (OSError, subprocess.SubprocessError) as error:
            self.notify("Couldn't install app", f"{title}: {error}")
            return False
        self.notify("App installed", f"{title} was added to the Start menu under Reyva Web Apps.")
        self.installedWebAppsChanged.emit()
        return True

    def _install_flatpak_file_webapp(self, app_id: str, url: str, title: str, origin: str, png_icon: str) -> bool:
        """The Flatpak writes the launcher itself, in the same form the
        DynamicLauncher portal would, when the portal can't do it."""
        launcher_id = _portal_launcher_id(app_id)
        # The bundled logo lives in /app, which the host can't see; the
        # Flatpak's exported icon name works there instead.
        icon_path = Path(png_icon)
        host_icon = str(icon_path) if icon_path.parent == WEBAPPS_ICON_DIR and icon_path.is_file() else "com.reyapps.Reyva"
        exec_value = " ".join(
            _quote_desktop_exec_arg(part)
            for part in (
                "flatpak", "run", "com.reyapps.Reyva",
                f"--app-url={url}",
                f"--app-title={title}",
                f"--app-icon={png_icon}",
            )
        )
        safe_name = re.sub(r"[\r\n]+", " ", title)
        entry = (
            "[Desktop Entry]\n"
            "Version=1.0\n"
            "Type=Application\n"
            f"Name={safe_name}\n"
            f"Comment=Installed from {origin} with Reyva\n"
            f"Exec={exec_value}\n"
            f"Icon={host_icon}\n"
            "Terminal=false\n"
            "Categories=Network;WebBrowser;\n"
            "StartupNotify=true\n"
            f"StartupWMClass={launcher_id}\n"
            "X-Reyva-WebApp=true\n"
        )
        desktop_path = _flatpak_file_launcher_path(launcher_id)
        try:
            WEBAPPS_DESKTOP_DIR.mkdir(parents=True, exist_ok=True)
            temp_path = desktop_path.with_suffix(".tmp")
            temp_path.write_text(entry, encoding="utf-8")
            os.replace(temp_path, desktop_path)
            os.chmod(desktop_path, 0o644)
            apps = [item for item in _load_webapp_index() if item.get("id") != app_id]
            apps.append({
                "id": app_id,
                "name": title,
                "launcher": launcher_id,
                "icon": png_icon,
                "comment": f"Installed from {origin} with Reyva",
                "url": url,
                "file": True,
            })
            _save_webapp_index(apps)
        except OSError as error:
            self.notify("Couldn't install app", f"{title}: {error}")
            return False
        self.notify("App installed", f"{title} was added to your app launcher.")
        self.installedWebAppsChanged.emit()
        return True

    def _install_portal_webapp(self, app_id: str, url: str, title: str, origin: str, png_icon: str) -> bool:
        if not self._web_apps_supported:
            self.notify("Can't install app", "This desktop doesn't support adding apps from Flatpak apps.")
            return False
        if app_id in self._pending_portal_installs:
            return False
        launcher_id = _portal_launcher_id(app_id)
        # QML hands over a display URL (%20 shown as a space); the launcher
        # needs the exact encoded form.
        url = QUrl(url).toString(QUrl.ComponentFormattingOption.FullyEncoded)
        # Write the launcher directly whenever that's allowed. Asking the portal
        # (PrepareInstall) can lock up xdg-desktop-portal 1.22.1 for every app
        # until it's restarted (ReyOS, 2026-12-04 and 2026-12-11), and the
        # person already confirmed in Reyva's own dialog.
        if self._portal_launcher_version < 1 or _flatpak_launcher_dir_writable():
            return self._install_flatpak_file_webapp(app_id, url, title, origin, png_icon)
        icon = _square_png_bytes(QImage(png_icon))
        exec_value = " ".join(
            f'"{_desktop_exec_safe(part)}"'
            for part in (
                "com.reyapps.Reyva",
                f"--app-url={url}",
                f"--app-title={title}",
                f"--app-icon={png_icon}",
            )
        )

        def build_entry(name: str) -> str:
            safe_name = re.sub(r"[\r\n]+", " ", name)
            return (
                "[Desktop Entry]\n"
                "Version=1.0\n"
                "Type=Application\n"
                f"Name={safe_name}\n"
                f"Comment=Installed from {origin} with Reyva\n"
                f"Exec={exec_value}\n"
                "Terminal=false\n"
                "Categories=Network;WebBrowser;\n"
                "StartupNotify=true\n"
                f"StartupWMClass={launcher_id}\n"
            )

        def worker() -> None:
            try:
                chosen = linux_dbus.install_launcher(title, icon, f"{launcher_id}.desktop", build_entry, url)
            except Exception as error:  # surfaced to the user, never fatal
                self.portalInstallFinished.emit(app_id, "", str(error) or error.__class__.__name__)
                return
            self.portalInstallFinished.emit(app_id, chosen or "", "" if chosen else "cancelled")

        self._pending_portal_installs[app_id] = {
            "launcher": launcher_id,
            "icon": png_icon,
            "comment": f"Installed from {origin} with Reyva",
            "url": url,
        }
        self._pending_portal_fallback[app_id] = (title, origin)
        threading.Thread(target=worker, daemon=True).start()
        return True

    @Slot(str, str, str)
    def _finish_portal_install(self, app_id: str, name: str, error: str) -> None:
        pending = self._pending_portal_installs.pop(app_id, None)
        fallback = self._pending_portal_fallback.pop(app_id, None)
        if pending is None:
            return
        if error:
            portal_refused = "icon failed validation" in error.lower()
            if error != "cancelled" and fallback is not None and _flatpak_launcher_dir_writable():
                # The portal failed without the person saying no. Seen: Ubuntu
                # 24.04's AppArmor default stops the portal's sandboxed icon
                # check (every Flatpak launcher refused); xdg-desktop-portal
                # 1.22.1 on ReyOS locked up after an icon check (no dialog,
                # no answer). The person already confirmed in Reyva's dialog.
                self._install_flatpak_file_webapp(app_id, pending["url"], fallback[0], fallback[1], pending["icon"])
                return
            icon_path = Path(pending["icon"])
            if icon_path.parent == WEBAPPS_ICON_DIR and icon_path.is_file():
                try:
                    icon_path.unlink()
                except OSError:
                    pass
            if portal_refused:
                self.notify(
                    "Couldn't install app",
                    "Your system's app launcher service couldn't check the icon (a known Ubuntu 24.04 "
                    "issue), and Reyva isn't allowed to add the launcher itself. Allow Reyva access to "
                    "~/.local/share/applications (e.g. in Flatseal), or use the Reyva .deb.",
                )
            elif error != "cancelled":
                self.notify("Couldn't install app", error)
            return
        apps = [entry for entry in _load_webapp_index() if entry.get("id") != app_id]
        apps.append({"id": app_id, "name": name, **pending})
        try:
            _save_webapp_index(apps)
        except OSError:
            pass
        self.notify("App installed", f"{name} was added to your app launcher.")
        self.installedWebAppsChanged.emit()

    @staticmethod
    def _read_desktop_field(text: str, field: str) -> str:
        prefix = f"{field}="
        for line in text.splitlines():
            if line.startswith(prefix):
                return line[len(prefix):]
        return ""

    @Slot()
    def _drop_web_apps_cache(self) -> None:
        self._web_apps_cache = None

    @Slot()
    def refreshWebApps(self) -> None:
        """Re-reads the installed apps (e.g. when the list is opened, in case
        a launcher was removed from the desktop side)."""
        self.installedWebAppsChanged.emit()

    def _scan_web_apps(self) -> list[dict]:
        if IS_WINDOWS:
            entries = [dict(entry) for entry in _load_webapp_index()]
        elif IS_FLATPAK:
            entries = []
            learned_urls = {}
            for entry in _load_webapp_index():
                # Launchers removed from the desktop side (e.g. GNOME's app
                # grid) drop out of the list too.
                if entry.get("file"):
                    try:
                        if not reyva_core.valid_webapp_id(entry.get("id")):
                            raise OSError("bad id")
                        desktop = _flatpak_file_launcher_path(_portal_launcher_id(entry["id"])).read_text(encoding="utf-8")
                    except OSError:
                        desktop = None
                elif linux_dbus is None:
                    desktop = None
                else:
                    try:
                        desktop = linux_dbus.launcher_state(f"{entry.get('launcher', '')}.desktop")
                    except linux_dbus.PortalUnavailable:
                        # The portal not answering doesn't mean the launcher
                        # was removed: keep the app (its saved address, if any).
                        entries.append(dict(entry))
                        continue
                if desktop is None:
                    continue
                entry = dict(entry)
                launch = reyva_core.parse_webapp_launch(reyva_core.desktop_entry_value(desktop, "Exec"))
                if launch:
                    if entry.get("url") != launch["url"]:
                        learned_urls[entry["id"]] = launch["url"]
                    entry["url"] = launch["url"]
                entries.append(entry)
            # Kept in the index, so the app still opens from Reyva when the
            # portal isn't answering.
            if learned_urls:
                index = _load_webapp_index()
                for item in index:
                    if item.get("id") in learned_urls:
                        item["url"] = learned_urls[item["id"]]
                _save_webapp_index(index)
        else:
            entries = []
            if WEBAPPS_DESKTOP_DIR.is_dir():
                for desktop_path in sorted(WEBAPPS_DESKTOP_DIR.glob("reyos-webapp-*.desktop")):
                    try:
                        text = desktop_path.read_text(encoding="utf-8")
                    except OSError:
                        continue
                    launch = reyva_core.parse_webapp_launch(reyva_core.desktop_entry_value(text, "Exec"))
                    entries.append({
                        "id": desktop_path.stem,
                        "name": reyva_core.desktop_entry_value(text, "Name") or desktop_path.stem,
                        "icon": reyva_core.desktop_entry_value(text, "Icon"),
                        "comment": reyva_core.desktop_entry_value(text, "Comment"),
                        "url": launch["url"] if launch else "",
                    })
        for entry in entries:
            icon = str(entry.get("icon") or "")
            # A real file URL (spaces, #, non-ASCII) instead of "file://" + path.
            entry["iconUrl"] = QUrl.fromLocalFile(icon).toString() if icon and Path(icon).is_file() else ""
        return entries

    def _web_app_entries(self) -> list[dict]:
        if self._web_apps_cache is None:
            self._web_apps_cache = self._scan_web_apps()
        return self._web_apps_cache

    @Property("QVariantList", notify=installedWebAppsChanged)
    def installedWebApps(self):
        return [{key: entry.get(key, "") for key in ("id", "name", "icon", "iconUrl", "comment")}
                for entry in self._web_app_entries()]

    @Slot(str, result=bool)
    def launchInstalledWebApp(self, app_id: str) -> bool:
        """Opens an installed web app in its own window, with its own saved
        sign-in, exactly as its launcher does. Only ids from the installed
        list are accepted, and only the address/title/icon are taken from the
        launcher, never its command."""
        if not reyva_core.valid_webapp_id(app_id):
            return False
        entry = next((item for item in self._web_app_entries() if item.get("id") == app_id), None)
        if entry is None:
            self.installedWebAppsChanged.emit()
            self.notify("Can't open the app", "It isn't installed anymore.")
            return False
        if IS_WINDOWS:
            shortcut = Path(entry.get("shortcut") or "")
            if shortcut.is_file() and shortcut.parent == WEBAPPS_SHORTCUT_DIR:
                try:
                    os.startfile(str(shortcut))  # noqa: the Start menu shortcut Reyva made
                    return True
                except OSError:
                    pass
        url, title, icon = entry.get("url") or "", entry.get("name") or "", entry.get("icon") or ""
        if not IS_WINDOWS and not IS_FLATPAK:
            try:
                text = (WEBAPPS_DESKTOP_DIR / f"{app_id}.desktop").read_text(encoding="utf-8")
                launch = reyva_core.parse_webapp_launch(reyva_core.desktop_entry_value(text, "Exec"))
            except OSError:
                launch = None
            if launch:
                url, title, icon = launch["url"], launch["title"] or title, launch["icon"] or icon
        if not reyva_core.parse_webapp_launch(f'"--app-url={url}"'):
            if IS_FLATPAK and not entry.get("file") and not url:
                self.notify("Can't open the app right now",
                            "Your desktop's launcher service isn't answering. Open the app from the app menu, or try again in a minute.")
                return False
            self.installedWebAppsChanged.emit()
            self.notify("Can't open the app", "Its launcher is missing or damaged. Remove it in Web Apps and install the site again.")
            return False
        command = [*_self_launch_command(), f"--app-url={url}", f"--app-title={title}"]
        if icon and Path(icon).is_file():
            command.append(f"--app-icon={icon}")
        try:
            subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=not IS_WINDOWS)
        except OSError as error:
            self.notify("Can't open the app", str(error))
            return False
        return True

    @Slot(str, result=bool)
    def uninstallWebApp(self, app_id: str) -> bool:
        if not re.fullmatch(r"reyos-webapp-[a-z0-9-]+", app_id or ""):
            return False
        if IS_WINDOWS:
            apps = _load_webapp_index()
            for entry in apps:
                if entry["id"] != app_id:
                    continue
                for key in ("shortcut", "icon"):
                    target = Path(entry.get(key) or "")
                    if target.is_file() and target != APP_ICON_ICO and target.parent in (WEBAPPS_SHORTCUT_DIR, WEBAPPS_ICON_DIR):
                        try:
                            target.unlink()
                        except OSError:
                            pass
            _save_webapp_index([entry for entry in apps if entry["id"] != app_id])
            self.installedWebAppsChanged.emit()
            self.notify("App removed", "The installed app was removed from the Start menu.")
            return True
        if IS_FLATPAK:
            apps = _load_webapp_index()
            for entry in apps:
                if entry.get("id") != app_id:
                    continue
                if entry.get("file"):
                    launcher_path = _flatpak_file_launcher_path(_portal_launcher_id(app_id))
                    try:
                        launcher_path.unlink(missing_ok=True)
                    except OSError as error:
                        self.notify("Couldn't remove app", str(error))
                        return False
                else:
                    try:
                        linux_dbus.uninstall_launcher(f"{entry.get('launcher', '')}.desktop")
                    except linux_dbus.DBusErrorResponse:
                        pass  # already gone on the desktop side
                    except OSError as error:
                        self.notify("Couldn't remove app", str(error))
                        return False
                icon_path = Path(entry.get("icon") or "")
                if icon_path.parent == WEBAPPS_ICON_DIR and icon_path.is_file():
                    try:
                        icon_path.unlink()
                    except OSError:
                        pass
            _save_webapp_index([entry for entry in apps if entry.get("id") != app_id])
            self.installedWebAppsChanged.emit()
            self.notify("App removed", "The installed app was removed from your app launcher.")
            return True
        desktop_path = WEBAPPS_DESKTOP_DIR / f"{app_id}.desktop"
        icon_path = None
        if desktop_path.is_file():
            try:
                icon_value = self._read_desktop_field(desktop_path.read_text(encoding="utf-8"), "Icon")
                candidate = Path(icon_value) if icon_value else None
                if candidate is not None and candidate.name.startswith("reyos-webapp-"):
                    icon_path = candidate
            except OSError:
                pass
            try:
                desktop_path.unlink()
            except OSError as error:
                self.notify("Couldn't remove app", f"{app_id}: {error}")
                return False
        if icon_path is not None and icon_path.is_file():
            try:
                icon_path.unlink()
            except OSError:
                pass
        self.installedWebAppsChanged.emit()
        self.notify("App removed", "The installed app was removed from your app launcher.")
        return True

    @Slot(result=bool)
    def openSystemPasswordManager(self) -> bool:
        if IS_WINDOWS:
            try:
                subprocess.Popen(["control.exe", "/name", "Microsoft.CredentialManager"])
                return True
            except OSError:
                self.notify(
                    "Password manager unavailable",
                    "Couldn't open Windows Credential Manager. Use Passwords in the browser menu instead.",
                )
                return False
        launch_commands = (
            ["kwalletmanager6"],
            ["kwalletmanager5"],
            ["kwalletmanager"],
            ["seahorse"],
            ["gtk-launch", "org.kde.kwalletmanager.desktop"],
            ["gtk-launch", "kwalletmanager5-kwalletd.desktop"],
        )
        for command in launch_commands:
            executable = shutil.which(command[0])
            if not executable:
                continue
            try:
                subprocess.Popen(
                    [executable, *command[1:]],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except OSError:
                continue
            return True
        self.notify(
            "Password manager unavailable",
            "No supported system password manager is installed. Use Passwords in the browser menu, or install KWallet Manager.",
        )
        return False


def _parse_domain_lines(text: str) -> set[str]:
    domains = set()
    for line in text.splitlines():
        # Hosts files put comments after the entry too ("0.0.0.0 a.com # note");
        # kept whole, such a line never matched any request.
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        hosts_match = _HOSTS_LINE_RE.match(line)
        domain = hosts_match.group(1) if hosts_match else line
        domain = domain.lower().rstrip(".")
        if domain and " " not in domain and "\t" not in domain and domain not in ("localhost", "localhost.localdomain", "local", "broadcasthost"):
            domains.add(domain)
    return domains


def load_blocked_domains() -> set[str]:
    # Prefer a previously-fetched maintained list over the bundled
    # snapshot -- the bundled shields-blocklist.txt is only the
    # fallback for a fresh install that hasn't run an update yet.
    if SHIELDS_CACHE_PATH.exists():
        try:
            domains = _parse_domain_lines(
                SHIELDS_CACHE_PATH.read_text(encoding="utf-8", errors="replace")
            )
            if domains:
                return domains
        except OSError:
            pass
    blocklist = APP_DIR / "shields-blocklist.txt"
    return {line.strip().lower() for line in blocklist.read_text().splitlines() if line and not line.startswith("#")}


def load_shields_meta() -> dict:
    try:
        return json.loads(SHIELDS_META_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def parse_page_ranges(spec: str, page_count: int) -> list[int]:
    """'1-3, 5' -> [0, 1, 2, 4] (0-based); empty means every page; [] if invalid."""
    if page_count <= 0:
        return []
    spec = spec.strip()
    if not spec:
        return list(range(page_count))
    pages = set()
    for part in spec.split(","):
        part = part.strip()
        match = re.fullmatch(r"(\d+)\s*(?:-\s*(\d+))?", part)
        if not match:
            return []
        first = int(match.group(1))
        last = int(match.group(2) or first)
        if first < 1 or last > page_count or first > last:
            return []
        pages.update(range(first - 1, last))
    return sorted(pages)


def draw_pdf_pages(document, printer, pages: list[int]) -> bool:
    """Draws the PDF's pages onto the printer, each scaled to fit its page."""
    from PySide6.QtPrintSupport import QPrinter

    painter = QPainter()
    if not painter.begin(printer):
        return False
    try:
        target = printer.pageRect(QPrinter.Unit.DevicePixel)
        dpi = min(printer.resolution(), 300)
        for position, page in enumerate(pages):
            if position:
                printer.newPage()
            source = document.pagePointSize(page)
            if source.width() <= 0 or source.height() <= 0:
                continue
            scale = min(target.width() / source.width(), target.height() / source.height())
            width, height = source.width() * scale, source.height() * scale
            image = document.render(page, QSize(round(source.width() * dpi / 72), round(source.height() * dpi / 72)))
            painter.drawImage(QRectF((target.width() - width) / 2, 0, width, height), image)
    finally:
        painter.end()
    return True


class PrintPreviewImages(QQuickImageProvider):
    """Print preview pages for QML, rendered on demand off the GUI thread:
    image://reyvaprint/<generation>/<page>."""

    def __init__(self) -> None:
        super().__init__(QQmlImageProviderBase.ImageType.Image, QQmlImageProviderBase.Flag.ForceAsynchronousImageLoading)
        self._lock = threading.Lock()
        self._document = None
        self._path = ""

    def load(self, pdf_path: str) -> tuple[int, float]:
        from PySide6.QtPdf import QPdfDocument

        document = QPdfDocument()
        document.load(pdf_path)
        count = document.pageCount()
        with self._lock:
            self._document = document if count > 0 else None
            self._path = pdf_path
        if count <= 0:
            return 0, 1.414
        size = document.pagePointSize(0)
        return count, (size.height() / size.width()) if size.width() > 0 else 1.414

    def unload(self, pdf_path: str) -> None:
        with self._lock:
            if not pdf_path or pdf_path == self._path:
                self._document = None
                self._path = ""

    def requestImage(self, image_id: str, size, requested_size) -> QImage:
        try:
            page = int(image_id.rsplit("/", 1)[-1])
        except ValueError:
            return QImage()
        width = requested_size.width() if requested_size.width() > 0 else 720
        with self._lock:
            document = self._document
            if document is None or page >= document.pageCount():
                return QImage()
            source = document.pagePointSize(page)
            height = round(width * source.height() / source.width()) if source.width() > 0 else width
            rendered = document.render(page, QSize(width, height))
        page_image = QImage(rendered.size(), QImage.Format.Format_RGB32)
        page_image.fill(Qt.GlobalColor.white)
        painter = QPainter(page_image)
        painter.drawImage(0, 0, rendered)
        painter.end()
        return page_image


# Reyva's colors are one accent plus shades of it. On ReyOS they follow the
# Look the user picked (Control Center > Looks). The Arch package used to get
# them by having looks.py rewrite Main.qml, which can't reach the Flatpak's
# read-only copy, so Reyva now reads the accent itself at start-up. Same
# (saturation %, lightness %) targets as looks.py's ROLE_HSL, measured from
# the original copper palette.
LOOK_SHADES = {
    "accentBorder": (51.1, 36.9),
    "accentSurfaceHover": (35.6, 17.1),
    "accentSurfaceRaised": (35.2, 13.9),
    "accentSurfaceBase": (32.0, 9.8),
    "accentSurfaceToolbar": (30.9, 10.8),
    "accentSurfaceWindow": (20.0, 6.9),
    "accentHoverStrong": (39.6, 20.8),
    "accentGlow": (81.7, 67.8),
}
# Copper's accent, which the targets were measured on.
LOOK_SHADES_BASE_RGB = (201, 121, 50)


def safe_file_name(name: str) -> str:
    """A file name every drive accepts. USB sticks and SD cards (exFAT/FAT)
    and NTFS refuse : * ? " < > | \\ -- a game called "Need for Speed: Most
    Wanted" saved to a Ventoy stick sat at 0 B forever (Chromium gets
    EINVAL creating the file and never reports it)."""
    name = name.replace(": ", " - ").replace(":", "-")
    name = re.sub(r'[*?"<>|\\]', "_", name).rstrip(" .")
    return name or "download"


def host_path(path: str) -> str:
    """The real location of a file the Flatpak got through the file-chooser
    portal. The portal hands Reyva /run/user/<uid>/doc/<id>/<name> (which
    Reyva can read and write); the file manager and the user need the real
    folder, which the document portal's GetHostPaths gives. Other paths are
    returned unchanged."""
    match = re.match(r"/run/user/\d+/doc/([^/]+)/", path or "")
    if not match or IS_WINDOWS:
        return path
    try:
        # jeepney (bundled for saved passwords): QtDBus returns this a{say}
        # reply as an opaque QDBusArgument in PySide.
        from jeepney import DBusAddress, new_method_call
        from jeepney.io.blocking import open_dbus_connection

        documents = DBusAddress("/org/freedesktop/portal/documents", bus_name="org.freedesktop.portal.Documents",
                                interface="org.freedesktop.portal.Documents")
        with open_dbus_connection(bus="SESSION") as connection:
            reply = connection.send_and_get_reply(
                new_method_call(documents, "GetHostPaths", "as", ([match.group(1)],)), timeout=3)
        host = reply.body[0].get(match.group(1), b"").rstrip(b"\0").decode()
        if host:
            return host
    except Exception:
        pass
    return path


def look_palette() -> dict:
    """The ReyOS Look's accent and Reyva's shades of it, or {} (copper, the
    built-in default) anywhere else: Windows, Ubuntu, other KDE desktops."""
    if IS_WINDOWS:
        return {}
    import colorsys
    import configparser

    parser = configparser.ConfigParser(strict=False, interpolation=None)
    # The host's ~/.config/kdeglobals (the Flatpak has xdg-config/kdeglobals:ro).
    for path in (Path.home() / ".config" / "kdeglobals",
                 Path(os.environ.get("XDG_CONFIG_HOME", "")) / "kdeglobals"):
        try:
            if path.is_file():
                parser.read(path)
                break
        except (OSError, configparser.Error):
            return {}
    is_reyos = parser.has_option("ReyOS", "Look") or \
        parser.get("General", "ColorScheme", fallback="").startswith("ReyOS")
    accent = parser.get("Colors:Button", "DecorationFocus", fallback="")
    try:
        rgb = tuple(int(c) for c in accent.split(","))[:3]
    except ValueError:
        return {}
    if not is_reyos or len(rgb) != 3:
        return {}
    hue, _light, saturation = colorsys.rgb_to_hls(*(c / 255 for c in rgb))
    # The targets were measured on copper (saturation 0.60). A greyer accent
    # gets proportionally greyer shades: with the targets as they are,
    # Graphite's grey (150,150,158) came out blue-purple and Forest neon.
    base_saturation = colorsys.rgb_to_hls(*(c / 255 for c in LOOK_SHADES_BASE_RGB))[2]
    scale = min(1.0, saturation / base_saturation)
    palette = {"accentColor": "#" + "".join(f"{c:02X}" for c in rgb)}
    for name, (sat, light) in LOOK_SHADES.items():
        shade = colorsys.hls_to_rgb(hue, light / 100, sat * scale / 100)
        palette[name] = "#" + "".join(f"{round(c * 255):02X}" for c in shade)
    return palette


def load_setting(key: str, default, allowed=None):
    """One value from settings.json, or default if it's missing or invalid."""
    try:
        data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict) and key in data:
            value = data[key]
            if isinstance(value, type(default)) and (allowed is None or value in allowed):
                return value
    except (OSError, json.JSONDecodeError):
        pass
    return default


def save_setting(key: str, value) -> None:
    try:
        SETTINGS_PATH.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        data = {}
        try:
            existing = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            if isinstance(existing, dict):
                data = existing
        except (OSError, json.JSONDecodeError):
            pass
        data[key] = value
        temp_path = SETTINGS_PATH.with_suffix(".tmp")
        temp_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        os.chmod(temp_path, 0o600)
        os.replace(temp_path, SETTINGS_PATH)
    except OSError:
        pass


def existing_user_data() -> bool:
    """True when this profile was used before: Reyva has saved anything at all
    (settings, bookmarks, shortcuts, Shields stats, web apps...). The welcome
    is only for brand-new profiles, so upgrades never show it."""
    try:
        return any(entry.name != "recovery" for entry in BROWSER_STATE_DIR.iterdir())
    except OSError:
        return False


def load_low_memory_mode() -> bool:
    """Shared default across the main browser and every installed-app process --
    each runs as its own OS process with its own BrowserBackend, so this file is
    the only thing that keeps "Low Memory Mode" feeling like one setting instead
    of a dozen independent ones. Toggling it anywhere updates this file; other
    already-open windows pick up the change the next time they launch, not live."""
    return load_setting("lowMemoryMode", True)


def save_low_memory_mode(enabled: bool) -> None:
    save_setting("lowMemoryMode", enabled)


def load_password_script_source() -> str:
    qwebchannel_source = ""
    resource = QFile(":/qtwebchannel/qwebchannel.js")
    if resource.exists() and resource.open(QIODevice.ReadOnly | QIODevice.Text):
        qwebchannel_source = bytes(resource.readAll()).decode("utf-8", errors="replace")
        resource.close()
    if not qwebchannel_source:
        for path in QWEBCHANNEL_JS_PATHS:
            try:
                qwebchannel_source = path.read_text(encoding="utf-8")
            except OSError:
                continue
            if qwebchannel_source:
                break
    autofill_source = PASSWORD_AUTOFILL_SCRIPT_PATH.read_text(encoding="utf-8")
    if qwebchannel_source:
        return qwebchannel_source + "\n\n" + autofill_source
    return (
        "window.console && console.warn('Reyva: qwebchannel.js could not be loaded; password autofill is disabled.');\n\n"
        + autofill_source
    )


def load_fingerprint_protection_script_source(session_key: str) -> str:
    source = FINGERPRINT_PROTECTION_SCRIPT_PATH.read_text(encoding="utf-8")
    return source.replace("%%SESSION_KEY%%", session_key)


class ShieldsUpdateWorker(QThread):
    finished_ok = Signal(bool, str, int)

    def __init__(self) -> None:
        super().__init__()
        self.domains: set[str] = set()

    def run(self) -> None:
        domains: set[str] = set()
        fetched_sources = []
        for url in SHIELDS_LIST_URLS:
            try:
                request = urllib.request.Request(url, headers={"User-Agent": "ReyOS-Browser-Shields"})
                with urllib.request.urlopen(request, timeout=20) as response:
                    raw = response.read().decode("utf-8", errors="replace")
            except (urllib.error.URLError, OSError, TimeoutError):
                # One source being unreachable shouldn't sink the whole
                # update -- merge whatever else succeeds, report only if
                # every source fails.
                continue
            parsed = _parse_domain_lines(raw)
            if len(parsed) < 500:
                # A genuine fetch of any of these lists is thousands of
                # domains -- a short/empty result means something upstream
                # broke (redirect to an HTML error page, truncated
                # response, wrong URL), not a real, safe-to-use list.
                continue
            domains |= parsed
            fetched_sources.append(url)

        if not fetched_sources:
            self.finished_ok.emit(
                False,
                "Could not reach any filter list server, or every response looked invalid -- kept the previous list.",
                0,
            )
            return

        try:
            SHIELDS_STATE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
            temp_path = SHIELDS_CACHE_PATH.with_suffix(".tmp")
            temp_path.write_text("\n".join(sorted(domains)) + "\n", encoding="utf-8")
            os.replace(temp_path, SHIELDS_CACHE_PATH)
            meta = {
                "source": ", ".join(fetched_sources),
                "lastUpdated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "domainCount": len(domains),
            }
            SHIELDS_META_PATH.write_text(json.dumps(meta), encoding="utf-8")
        except OSError as error:
            self.finished_ok.emit(False, f"Downloaded the list but could not save it: {error}", 0)
            return

        self.domains = domains
        skipped = len(SHIELDS_LIST_URLS) - len(fetched_sources)
        note = (
            f" ({skipped} source{'s' if skipped != 1 else ''} unreachable, merged the rest)"
            if skipped
            else ""
        )
        self.finished_ok.emit(True, f"Filter list updated: {len(domains)} domains{note}.", len(domains))


def _enable_page_gc_flag():
    # Exposes V8's gc() to pages so fingerprint-protection.js's memory-cleanup
    # hook can run a full collection after each load (it removes gc() from
    # the page before any site script runs) -- see that file for the measured
    # renderer growth this fixes. Merged into an existing --js-flags value if
    # the launcher/user already set one, since Chromium keeps only the last.
    flags = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
    if "--expose-gc" in flags:
        return
    match = re.search(r'--js-flags=(?:"([^"]*)"|(\S*))', flags)
    if match:
        merged = f'--js-flags="{match.group(1) or match.group(2)} --expose-gc"'
        flags = flags[:match.start()] + merged + flags[match.end():]
    else:
        flags = f"{flags} --js-flags=--expose-gc".strip()
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = flags


def _disable_hardware_video_decode_flag():
    # GPU-decoded (VA-API) video frames can't be imported for drawing in the
    # Flatpak's QtWebEngine on Intel (HD 630 + nouveau laptop, Plasma Wayland):
    # "Could not find SharedImageBackingFactory ... MailboxVideoFrameConverter",
    # the GPU context is lost and 812 of 816 frames of a 720p video never drew
    # (sound and clock kept running). CPU decoding showed all 834 frames.
    # Small videos are CPU-decoded anyway, so only 720p and up were affected.
    if IS_WINDOWS:
        return
    flags = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
    if "--disable-accelerated-video-decode" not in flags:
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = f"{flags} --disable-accelerated-video-decode".strip()


def _app_icon() -> QIcon:
    if IS_WINDOWS:
        return QIcon(str(APP_ICON_ICO))
    return QIcon.fromTheme("com.reyapps.Reyva" if IS_FLATPAK else "reyos-browser", QIcon(str(APP_DIR / "assets" / "reyos-browser-logo.png")))


def _set_windows_app_id(app_id: str) -> None:
    # Without an explicit AppUserModelID the taskbar groups every window under
    # the launching exe, so installed web apps would stack onto the browser.
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except (AttributeError, OSError):
        pass


def main():
    _enable_page_gc_flag()
    _disable_hardware_video_decode_flag()
    # Under Plasma, Qt picks KDE's org.kde.desktop controls style, which looks
    # icons up by theme name: the toolbar's own SVG icons came out blank and
    # the tab strip collapsed (real install, Forest look, 2026-10-01). Fusion
    # draws icon.source files as-is and is what Ubuntu/Windows already use, so
    # the browser looks the same everywhere. Set through the environment because
    # Plasma's platform theme overrides QQuickStyle.setStyle() but honours this.
    os.environ["QT_QUICK_CONTROLS_STYLE"] = "Fusion"
    if IS_FLATPAK and linux_dbus is not None:
        linux_dbus.warn_if_portal_stuck()
    QtWebEngineQuick.initialize()
    app = QApplication(_qt_arguments(sys.argv))
    app.setOrganizationName("ReyOS")

    app_url = ""
    app_title = ""
    app_icon = ""
    start_urls = []
    for arg in sys.argv[1:]:
        if arg.startswith("--app-url="):
            app_url = arg.split("=", 1)[1]
        elif arg.startswith("--app-title="):
            app_title = arg.split("=", 1)[1]
        elif arg.startswith("--app-icon="):
            app_icon = arg.split("=", 1)[1]
        elif not arg.startswith("-"):
            # Links opened from other apps (desktop file Exec=... %U).
            url = QUrl.fromUserInput(arg, os.getcwd())
            if url.isValid() and url.scheme() in {"http", "https", "file"}:
                start_urls.append(url.toString())

    if setproctitle is not None:
        # ps/top/htop/GNOME System Monitor all read the OS-level process name
        # (/proc/PID/comm and argv[0]), not any Qt-side applicationName -- with
        # every reyos-browser process launched as plain "python3 main.py",
        # they were all indistinguishable from each other (and from unrelated
        # reyos-* apps) in every system resource monitor. Confirmed live via
        # `ps aux` before this fix: reyos-browser, every installed web app, and
        # even unrelated reyos-reader all showed up as just "python3"/"python".
        setproctitle.setproctitle(f"reyos-browser: {app_title}" if app_title else "reyos-browser")

    interceptor = ShieldsInterceptor(load_blocked_domains())
    backend = BrowserBackend(interceptor, PasswordVault(), load_password_script_source())
    engine = QQmlApplicationEngine()
    backend.print_preview_images = PrintPreviewImages()
    app.aboutToQuit.connect(backend.removePrintFiles)
    engine.addImageProvider("reyvaprint", backend.print_preview_images)
    engine.rootContext().setContextProperty("browserBackend", backend)
    engine.rootContext().setContextProperty("lookPalette", look_palette())

    if app_url:
        app_id = _webapp_id(app_url, app_title)
        if IS_WINDOWS:
            _set_windows_app_id(f"ReyApps.Reyva.{app_id}")
        app.setApplicationName(app_title or "ReyOS Web App")
        app.setDesktopFileName(_webapp_window_id(app_id))
        engine.rootContext().setContextProperty("appUrl", app_url)
        engine.rootContext().setContextProperty("appTitle", app_title or app_url)
        engine.rootContext().setContextProperty("appStorageName", app_id)
        engine.load(QUrl.fromLocalFile(str(APP_DIR / "qml" / "AppWindow.qml")))
        if not engine.rootObjects():
            return 1
        window = engine.rootObjects()[0]
        profile = window.findChild(QQuickWebEngineProfile, "appProfile")
        if profile is not None:
            profile.setUrlRequestInterceptor(interceptor)
        fallback_icon = _app_icon()
        active_icon = QIcon(app_icon) if app_icon and Path(app_icon).is_file() else fallback_icon
        inactive_icon = _dimmed_icon(active_icon)
        window.setIcon(active_icon)
        window.lifecycleActiveChanged.connect(lambda active: window.setIcon(active_icon if active else inactive_icon))
        return app.exec()

    app.setApplicationName("Reyva")
    app.setDesktopFileName("com.reyapps.Reyva" if IS_FLATPAK else "reyos-browser")
    if IS_WINDOWS:
        _set_windows_app_id("ReyApps.Reyva")
    app.aboutToQuit.connect(backend.persistShieldsStats)
    app.aboutToQuit.connect(backend.endSession)
    backend.start_shields_auto_update()
    backend.check_unclean_shutdown()
    engine.rootContext().setContextProperty("passwordBridge", backend.passwordBridge)
    engine.load(QUrl.fromLocalFile(str(APP_DIR / "qml" / "Main.qml")))
    if not engine.rootObjects():
        return 1
    window = engine.rootObjects()[0]
    profile = window.findChild(QQuickWebEngineProfile, "privateProfile")
    if profile is None:
        return 1
    profile.setUrlRequestInterceptor(interceptor)
    window.initializeFirstTab(start_urls)
    window.setIcon(_app_icon())
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
