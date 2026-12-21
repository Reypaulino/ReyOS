"""Session-bus helpers built on jeepney (pure Python, no compiled deps).

Used where python-secretstorage (which needs `cryptography`) and notify-send
aren't available -- in practice, the Flatpak build. Exposes the small subset of
secretstorage's API that PasswordVault uses, over a "plain" Secret Service
session: the secret travels unencrypted, but only over the local session bus,
the same channel the D-Bus daemon already trusts.

Also wraps the DynamicLauncher portal, which is how the Flatpak adds web-app
launchers to the host's app menu.
"""

import os
import time

from jeepney import DBusAddress, MatchRule, MessageFlag, message_bus, new_method_call
from jeepney.io.blocking import Proxy, open_dbus_connection
from jeepney.wrappers import DBusErrorResponse, unwrap_msg

SS_BUS = "org.freedesktop.secrets"
SS_PATH = "/org/freedesktop/secrets"
SS_SERVICE = "org.freedesktop.Secret.Service"
SS_COLLECTION = "org.freedesktop.Secret.Collection"
SS_ITEM = "org.freedesktop.Secret.Item"
SS_PROMPT = "org.freedesktop.Secret.Prompt"
PROPS = "org.freedesktop.DBus.Properties"
PROMPT_TIMEOUT = 120

_connection = None


def _bus():
    global _connection
    if _connection is None:
        _connection = open_dbus_connection(bus="SESSION")
    return _connection


# Reyva calls the Secret Service on its UI thread (autofill on every page
# load, Saved Passwords). With no limit, a wallet service that stops answering
# (KWallet's ksecretd after a failed wallet-open on ReyOS, 2026-12-04) froze
# Reyva until it was killed. After one timeout it isn't asked again for a
# minute, so every page doesn't wait the full limit.
SS_CALL_TIMEOUT = 10
SS_RETRY_AFTER = 60
_ss_stalled_until = 0.0


def _call(path: str, interface: str, method: str, signature: str = "", body: tuple = (),
          *, allow_activation: bool = False):
    global _ss_stalled_until
    if time.monotonic() < _ss_stalled_until:
        raise TimeoutError("The password wallet didn't answer; not asking again yet.")
    address = DBusAddress(path, bus_name=SS_BUS, interface=interface)
    try:
        message = new_method_call(address, method, signature, body)
        if not allow_activation:
            message.header.flags |= MessageFlag.no_auto_start
        reply = _bus().send_and_get_reply(message, timeout=SS_CALL_TIMEOUT)
    except TimeoutError:
        _ss_stalled_until = time.monotonic() + SS_RETRY_AFTER
        raise
    return unwrap_msg(reply)


def _get_property(path: str, interface: str, name: str):
    return _call(path, PROPS, "Get", "ss", (interface, name))[0][1]


def _run_prompt(prompt_path: str) -> bool:
    """Show a Secret Service prompt (e.g. wallet unlock) and wait for it."""
    if prompt_path == "/":
        return True
    connection = _bus()
    rule = MatchRule(type="signal", interface=SS_PROMPT, member="Completed", path=prompt_path)
    # A shared session connection must not accumulate match rules after
    # repeated password prompts (success, cancel, error or timeout).
    unwrap_msg(connection.send_and_get_reply(message_bus.AddMatch(rule), timeout=SS_CALL_TIMEOUT))
    try:
        with connection.filter(rule) as queue:
            _call(prompt_path, SS_PROMPT, "Prompt", "s", ("",))
            dismissed, _result = connection.recv_until_filtered(queue, timeout=PROMPT_TIMEOUT).body
        return not dismissed
    finally:
        try:
            unwrap_msg(connection.send_and_get_reply(message_bus.RemoveMatch(rule), timeout=SS_CALL_TIMEOUT))
        except (DBusErrorResponse, OSError, TimeoutError):
            pass



class Item:
    def __init__(self, session: str, path: str) -> None:
        self._session = session
        self._path = path

    def get_attributes(self) -> dict:
        return dict(_get_property(self._path, SS_ITEM, "Attributes"))

    def get_secret(self) -> bytes:
        return bytes(_call(self._path, SS_ITEM, "GetSecret", "o", (self._session,))[0][2])

    def delete(self) -> None:
        _run_prompt(_call(self._path, SS_ITEM, "Delete")[0])


class Collection:
    def __init__(self, session: str, path: str) -> None:
        self._session = session
        self._path = path

    def is_locked(self) -> bool:
        return bool(_get_property(self._path, SS_COLLECTION, "Locked"))

    def unlock(self) -> None:
        unlocked, prompt = _call(SS_PATH, SS_SERVICE, "Unlock", "ao", ([self._path],))
        if self._path not in unlocked and not _run_prompt(prompt):
            raise RuntimeError("Password wallet unlock was dismissed.")

    def create_item(self, label: str, attributes: dict, secret: bytes, replace: bool = False) -> Item:
        properties = {
            f"{SS_ITEM}.Label": ("s", label),
            f"{SS_ITEM}.Attributes": ("a{ss}", attributes),
        }
        item_path, prompt = _call(
            self._path, SS_COLLECTION, "CreateItem", "a{sv}(oayays)b",
            (properties, (self._session, b"", secret, "text/plain"), replace),
        )
        if item_path == "/":
            _run_prompt(prompt)
            matches = self.search_items(attributes)
            if not matches:
                raise RuntimeError("Password wallet refused to store the item.")
            return matches[0]
        return Item(self._session, item_path)

    def search_items(self, attributes: dict) -> list[Item]:
        paths = _call(self._path, SS_COLLECTION, "SearchItems", "a{ss}", (attributes,))[0]
        return [Item(self._session, path) for path in paths]


def dbus_init():
    try:
        _output, session = _call(SS_PATH, SS_SERVICE, "OpenSession", "sv", ("plain", ("s", "")))
    except (DBusErrorResponse, OSError, KeyError) as error:
        raise RuntimeError(f"No Secret Service provider is available in this session ({error}).") from error
    return session


def check_service_availability(session) -> bool:
    return bool(session)


def _alias_path(alias="default", *, allow_activation=False):
    path = _call(SS_PATH, SS_SERVICE, "ReadAlias", "s", (alias,),
                 allow_activation=allow_activation)[0]
    if path == "/":
        return None
    if not isinstance(path, str) or not path.startswith(SS_PATH + "/"):
        raise RuntimeError("Invalid password wallet alias.")
    return path


def default_wallet_state(*, allow_activation=False):
    """Inspect the existing wallet only; never create or unlock it."""
    path = _alias_path(allow_activation=allow_activation)
    if path is None:
        return None, "missing"
    return path, ("locked" if _get_property(path, SS_COLLECTION, "Locked") else "unlocked")


def get_collection_by_alias(session, alias) -> Collection:
    path = _alias_path(alias)
    if path is None:
        raise RuntimeError("No wallet at /org/freedesktop/secrets/aliases/default.")
    return Collection(session, path)


def get_default_collection(session) -> Collection:
    # Compatibility with callers of the old helper, but never create.
    return get_collection_by_alias(session, "default")


def close_session(session):
    """Fire-and-forget: also runs while the service is in its no-answer
    cooldown, so a timed-out read doesn't leave its session open."""
    if not session or session == "/":
        return
    address = DBusAddress(session, bus_name=SS_BUS, interface="org.freedesktop.Secret.Session")
    message = new_method_call(address, "Close")
    message.header.flags |= MessageFlag.no_auto_start | MessageFlag.no_reply_expected
    _bus().send(message)


def notify(app_name: str, icon: str, title: str, message: str) -> None:
    address = DBusAddress(
        "/org/freedesktop/Notifications",
        bus_name="org.freedesktop.Notifications",
        interface="org.freedesktop.Notifications",
    )
    _bus().send(new_method_call(
        address, "Notify", "susssasa{sv}i",
        (app_name, 0, icon, title, message, [], {}, -1),
    ))


PORTAL_BUS = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
DYNAMIC_LAUNCHER = "org.freedesktop.portal.DynamicLauncher"
PORTAL_REQUEST = "org.freedesktop.portal.Request"
LAUNCHER_TYPE_WEBAPP = 2
INSTALL_DIALOG_TIMEOUT = 600


# A locked-up portal never answers (xdg-desktop-portal 1.22.1 on ReyOS,
# 2026-11-17); without a limit Reyva waited forever, at start-up too.
PORTAL_CALL_TIMEOUT = 20


def _portal_call(connection, method: str, signature: str, body: tuple, timeout: float = PORTAL_CALL_TIMEOUT):
    address = DBusAddress(PORTAL_PATH, bus_name=PORTAL_BUS, interface=DYNAMIC_LAUNCHER)
    return unwrap_msg(connection.send_and_get_reply(new_method_call(address, method, signature, body), timeout=timeout))


# How long start-up waits for the portal before telling the person about it.
PORTAL_PROBE_TIMEOUT = 3


def warn_if_portal_stuck() -> bool:
    """Call before QApplication. Qt asks the portal for settings while it
    starts, with its own long timeouts, so a locked-up portal means about three
    minutes without a window (ReyOS, 2026-12-11). Reyva can't shorten that, but
    it can say why. True if the portal didn't answer."""
    # Not Peer.Ping: GDBus answers that from its own thread even while the
    # portal's main thread is locked up.
    address = DBusAddress(PORTAL_PATH, bus_name=PORTAL_BUS, interface=PROPS)
    try:
        _bus().send_and_get_reply(
            new_method_call(address, "Get", "ss", ("org.freedesktop.portal.Settings", "version")), timeout=PORTAL_PROBE_TIMEOUT)
        return False  # any reply, even an error, means it isn't stuck
    except TimeoutError:
        pass
    except Exception:
        return False  # no session bus: nothing to wait for
    try:
        notify("Reyva", "com.reyapps.Reyva", "Reyva is starting slowly",
               "A desktop service Reyva needs isn't answering, so its window can take a few minutes. "
               "To fix it, log out and back in.")
    except Exception:
        pass
    return True


def dynamic_launcher_version() -> int:
    """Version of the DynamicLauncher portal, 0 if the desktop doesn't offer it."""
    address = DBusAddress(PORTAL_PATH, bus_name=PORTAL_BUS, interface=PROPS)
    try:
        reply = _bus().send_and_get_reply(new_method_call(address, "Get", "ss", (DYNAMIC_LAUNCHER, "version")), timeout=5)
        return int(unwrap_msg(reply)[0][1])
    except (DBusErrorResponse, OSError, ValueError, TypeError, IndexError, TimeoutError):
        return 0


def install_launcher(name: str, png_icon: bytes, desktop_file_id: str, build_entry, url: str) -> str | None:
    """Ask the desktop to add a web-app launcher. Blocks while its confirmation
    dialog is up, so call it off the UI thread. Returns the name the user
    confirmed, or None if they cancelled. `build_entry(name)` gives the
    .desktop contents; the portal rewrites Exec to run inside this Flatpak."""
    connection = open_dbus_connection(bus="SESSION")
    try:
        token = "reyva" + os.urandom(8).hex()
        sender = connection.unique_name.lstrip(":").replace(".", "_")
        request_path = f"{PORTAL_PATH}/request/{sender}/{token}"
        rule = MatchRule(type="signal", interface=PORTAL_REQUEST, member="Response", path=request_path)
        Proxy(message_bus, connection).AddMatch(rule)
        icon = ("(sv)", ("bytes", ("ay", png_icon)))
        options = {
            "handle_token": ("s", token),
            "launcher_type": ("u", LAUNCHER_TYPE_WEBAPP),
            "target": ("s", url),
            "modal": ("b", True),
        }
        with connection.filter(rule) as queue:
            _portal_call(connection, "PrepareInstall", "ssva{sv}", ("", name, icon, options))
            response, results = connection.recv_until_filtered(queue, timeout=INSTALL_DIALOG_TIMEOUT).body
        if response != 0:
            return None
        chosen = results.get("name", ("s", name))[1] or name
        _portal_call(connection, "Install", "sssa{sv}", (results["token"][1], desktop_file_id, build_entry(chosen), {}))
        return chosen
    finally:
        connection.close()


def uninstall_launcher(desktop_file_id: str) -> None:
    _portal_call(_bus(), "Uninstall", "sa{sv}", (desktop_file_id, {}))


class PortalUnavailable(Exception):
    """The portal didn't answer: the launcher may or may not still exist."""


# A locked-up portal (2026-11-17 and 2026-12-04 on ReyOS) made every web app
# vanish from Reyva's list, and Reyva froze 5 s per app each time it built it.
LAUNCHER_CHECK_TIMEOUT = 3
PORTAL_RETRY_AFTER = 60
_portal_stalled_until = 0.0


def launcher_state(desktop_file_id: str) -> str | None:
    """The desktop entry the portal stored for a launcher, None if the portal
    says it's gone. Raises PortalUnavailable when the portal doesn't answer."""
    global _portal_stalled_until
    if time.monotonic() < _portal_stalled_until:
        raise PortalUnavailable("portal didn't answer a moment ago")
    try:
        return str(_portal_call(_bus(), "GetDesktopEntry", "s", (desktop_file_id,), timeout=LAUNCHER_CHECK_TIMEOUT)[0])
    except DBusErrorResponse:
        return None
    except (TimeoutError, OSError) as error:
        _portal_stalled_until = time.monotonic() + PORTAL_RETRY_AFTER
        raise PortalUnavailable(str(error)) from error
    except IndexError:
        return None


def launcher_entry(desktop_file_id: str) -> str | None:
    """The desktop entry the portal stored for a launcher, or None if it's gone
    or the portal didn't answer."""
    try:
        return launcher_state(desktop_file_id)
    except PortalUnavailable:
        return None


def launcher_exists(desktop_file_id: str) -> bool:
    return launcher_entry(desktop_file_id) is not None


__all__ = [
    "DBusErrorResponse",
    "check_service_availability",
    "close_session",
    "default_wallet_state",
    "get_collection_by_alias",
    "dbus_init",
    "dynamic_launcher_version",
    "get_default_collection",
    "install_launcher",
    "PortalUnavailable",
    "launcher_entry",
    "launcher_exists",
    "launcher_state",
    "notify",
    "uninstall_launcher",
    "warn_if_portal_stuck",
]
