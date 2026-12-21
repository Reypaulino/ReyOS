"""Linux password-vault access policy, separate from the Qt UI.

Passive password reads never create a collection or request an unlock.
Explicit password operations may unlock an existing wallet, not create one.
"""
import time


class LinuxPasswordVault:
    def __init__(self, provider, bus) -> None:
        self._provider = provider
        self._bus = bus
        self._connection = None
        self._collection = None
        self._wallet_path = None
        self._retry_at = 0.0

    def _state(self, interactive=False):
        if self._provider is None or self._bus is None:
            raise RuntimeError("No Secret Service provider is available.")
        return self._bus.default_wallet_state(allow_activation=interactive)

    def _get_collection(self, allow_unlock=False):
        if not allow_unlock and time.monotonic() < self._retry_at:
            raise RuntimeError("Password wallet is not available for passive access.")
        try:
            path, state = self._state(interactive=allow_unlock)
            if state == "missing":
                raise RuntimeError("No wallet at /org/freedesktop/secrets/aliases/default.")
            if state == "locked" and not allow_unlock:
                raise RuntimeError("Password wallet is locked.")
            if state not in ("locked", "unlocked"):
                raise RuntimeError("Password wallet is unavailable.")
            if self._wallet_path is not None and self._wallet_path != path:
                self.close()
            if self._connection is None:
                self._connection = self._provider.dbus_init()
            # get_default_collection in python-secretstorage CREATES a wallet
            # if absent. Alias lookup is strictly a lookup, even for Save.
            if self._collection is None:
                self._collection = self._provider.get_collection_by_alias(self._connection, "default")
                self._wallet_path = path
            if self._collection.is_locked():
                if not allow_unlock:
                    raise RuntimeError("Password wallet is locked.")
                self._collection.unlock()
                if self._collection.is_locked():
                    raise RuntimeError("Password wallet was not unlocked.")
            self._retry_at = 0.0
            return self._collection
        except Exception:
            self._retry_at = time.monotonic() + 30
            self.close()
            raise

    def wallet_state(self):
        # No session is opened and no service is started just to draw a note.
        try:
            return self._state()[1]
        except Exception:
            return "unavailable"

    def wallet_missing(self) -> bool:
        return self.wallet_state() == "missing"

    def unlock_existing(self):
        self._get_collection(allow_unlock=True)

    def close(self):
        self._collection = None
        self._wallet_path = None
        connection, self._connection = self._connection, None
        if connection is not None:
            try:
                if self._provider is self._bus:
                    self._bus.close_session(connection)
                else:
                    connection.close()
            except Exception:
                pass

    def save_credential(self, origin, username, password):
        collection = self._get_collection(allow_unlock=True)
        collection.create_item(
            f"Reyva: {origin} ({username})",
            {"application": "reyos-browser", "origin": origin, "username": username},
            password.encode("utf-8"),
            replace=True,
        )

    def get_credentials(self, origin):
        try:
            collection = self._get_collection()
            credentials = []
            for item in collection.search_items({"application": "reyos-browser", "origin": origin}):
                username = item.get_attributes().get("username", "").strip()
                if username:
                    credentials.append({"origin": origin, "username": username,
                                        "password": item.get_secret().decode("utf-8", errors="replace")})
            return sorted(credentials, key=lambda entry: entry["username"].lower())
        except Exception:
            # The wallet can lock or restart between the preflight and read.
            self._retry_at = time.monotonic() + 30
            self.close()
            return []

    def delete_credential(self, origin, username):
        collection = self._get_collection(allow_unlock=True)
        for item in collection.search_items(
            {"application": "reyos-browser", "origin": origin, "username": username}
        ):
            item.delete()

    def list_all_origins(self):
        try:
            collection = self._get_collection()
            origins = {item.get_attributes().get("origin", "").strip()
                       for item in collection.search_items({"application": "reyos-browser"})}
            return sorted(origin for origin in origins if origin)
        except Exception:
            self._retry_at = time.monotonic() + 30
            self.close()
            return []
