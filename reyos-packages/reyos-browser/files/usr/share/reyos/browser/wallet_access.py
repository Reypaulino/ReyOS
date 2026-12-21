"""Linux password-vault access policy, separate from the Qt UI.

Passive password reads never create a collection or request an unlock.
Explicit password operations may unlock an existing wallet, not create one.
"""
import time

PASSIVE_RETRY_AFTER = 30


class WalletCoolingDown(RuntimeError):
    """A passive read was skipped because the last one failed moments ago."""


class LinuxPasswordVault:
    def __init__(self, provider, bus) -> None:
        self._provider = provider
        self._bus = bus
        # One open session per backend: {id(backend): [backend, connection, collection, path]}
        self._sessions = {}
        self._retry_at = 0.0

    # Passive reads use the Jeepney helper whenever it exists: every one of
    # its calls carries no_auto_start, so a Secret Service that stopped after
    # the preflight is never started again by autofill. python-secretstorage
    # (when installed) is kept for explicit actions, which may activate it.
    def _backend(self, interactive):
        if not interactive and self._bus is not None and hasattr(self._bus, "get_collection_by_alias"):
            return self._bus
        return self._provider

    def _state(self, interactive=False):
        if self._provider is None or self._bus is None:
            raise RuntimeError("No Secret Service provider is available.")
        return self._bus.default_wallet_state(allow_activation=interactive)

    def _get_collection(self, allow_unlock=False):
        if not allow_unlock and time.monotonic() < self._retry_at:
            raise WalletCoolingDown("Password wallet is not available for passive access.")
        backend = self._backend(allow_unlock)
        try:
            path, state = self._state(interactive=allow_unlock)
            if state == "missing":
                raise RuntimeError("No wallet at /org/freedesktop/secrets/aliases/default.")
            if state == "locked" and not allow_unlock:
                raise RuntimeError("Password wallet is locked.")
            if state not in ("locked", "unlocked"):
                raise RuntimeError("Password wallet is unavailable.")
            session = self._sessions.get(id(backend))
            if session is not None and session[3] != path:
                self._close_session(session)
                session = None
            if session is None:
                # get_default_collection in python-secretstorage CREATES a
                # wallet if absent. Alias lookup is strictly a lookup.
                connection = backend.dbus_init()
                session = [backend, connection, None, path]
                self._sessions[id(backend)] = session
                session[2] = backend.get_collection_by_alias(connection, "default")
            collection = session[2]
            if collection.is_locked():
                if not allow_unlock:
                    raise RuntimeError("Password wallet is locked.")
                collection.unlock()
                if collection.is_locked():
                    raise RuntimeError("Password wallet was not unlocked.")
            self._retry_at = 0.0
            return collection
        except Exception:
            self._passive_failed()
            raise

    def _passive_failed(self):
        self._retry_at = time.monotonic() + PASSIVE_RETRY_AFTER
        self.close()

    def wallet_state(self):
        # No session is opened and no service is started just to draw a note.
        try:
            state = self._state()[1]
        except Exception:
            return "unavailable"
        if state == "unlocked":
            # Unlocked elsewhere (wallet manager, another app): reads can resume.
            self._retry_at = 0.0
        return state

    def wallet_missing(self) -> bool:
        return self.wallet_state() == "missing"

    def unlock_existing(self):
        self._get_collection(allow_unlock=True)

    def _close_session(self, session):
        backend, connection = session[0], session[1]
        self._sessions.pop(id(backend), None)
        if connection is None:
            return
        try:
            if backend is self._bus:
                self._bus.close_session(connection)
            else:
                connection.close()
        except Exception:
            pass

    def close(self):
        for session in list(self._sessions.values()):
            self._close_session(session)

    def save_credential(self, origin, username, password):
        collection = self._get_collection(allow_unlock=True)
        collection.create_item(
            f"Reyva: {origin} ({username})",
            {"application": "reyos-browser", "origin": origin, "username": username},
            password.encode("utf-8"),
            replace=True,
        )

    def _read_credentials(self, collection, origin):
        credentials = []
        for item in collection.search_items({"application": "reyos-browser", "origin": origin}):
            username = item.get_attributes().get("username", "").strip()
            if username:
                credentials.append({"origin": origin, "username": username,
                                    "password": item.get_secret().decode("utf-8", errors="replace")})
        return sorted(credentials, key=lambda entry: entry["username"].lower())

    def _read_origins(self, collection):
        origins = {item.get_attributes().get("origin", "").strip()
                   for item in collection.search_items({"application": "reyos-browser"})}
        return sorted(origin for origin in origins if origin)

    def get_credentials(self, origin):
        try:
            return self._read_credentials(self._get_collection(), origin)
        except WalletCoolingDown:
            return []  # don't push the retry further out on every page
        except Exception:
            # The wallet can lock or restart between the preflight and read.
            self._passive_failed()
            return []

    def delete_credential(self, origin, username):
        collection = self._get_collection(allow_unlock=True)
        for item in list(collection.search_items(
            {"application": "reyos-browser", "origin": origin, "username": username}
        )):
            item.delete()

    def delete_all(self):
        """Explicit: unlock an existing wallet, delete every Reyva entry, and
        raise if any is left, so the person isn't told it worked when it didn't."""
        collection = self._get_collection(allow_unlock=True)
        # python-secretstorage returns a generator: take the full list first.
        for item in list(collection.search_items({"application": "reyos-browser"})):
            item.delete()
        left = sum(1 for _ in collection.search_items({"application": "reyos-browser"}))
        if left:
            raise RuntimeError(f"{left} saved password(s) could not be deleted.")

    def list_all_origins(self):
        try:
            return self._read_origins(self._get_collection())
        except WalletCoolingDown:
            return []
        except Exception:
            self._passive_failed()
            return []
