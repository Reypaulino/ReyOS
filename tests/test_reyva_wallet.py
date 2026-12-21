"""No real password stores, credentials or desktop session are needed."""
import importlib.util
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

BROWSER = Path(__file__).resolve().parents[1] / "reyos-packages/reyos-browser/files/usr/share/reyos/browser"
sys.path.insert(0, str(BROWSER))
from wallet_access import LinuxPasswordVault


class WalletPolicyTests(unittest.TestCase):
    def setUp(self):
        self.bus = Mock(spec=["default_wallet_state", "close_session"])
        self.bus.default_wallet_state.return_value = ("/wallet", "unlocked")
        self.provider = Mock()
        self.provider.dbus_init.side_effect = lambda: Mock()
        self.collection = self.provider.get_collection_by_alias.return_value
        self.collection.is_locked.return_value = False
        self.collection.search_items.return_value = []
        self.vault = LinuxPasswordVault(self.provider, self.bus)
        self.addCleanup(self.vault.close)

    def test_no_session_at_construction_or_missing_probe(self):
        self.provider.dbus_init.assert_not_called()
        self.bus.default_wallet_state.return_value = (None, "missing")
        self.assertTrue(self.vault.wallet_missing())
        self.assertEqual(self.vault.get_credentials("https://example.test"), [])
        self.provider.dbus_init.assert_not_called()
        self.provider.get_default_collection.assert_not_called()
        self.bus.default_wallet_state.assert_called_with(allow_activation=False)

    def test_locked_passive_then_explicit_save(self):
        self.bus.default_wallet_state.return_value = ("/wallet", "locked")
        self.assertEqual(self.vault.list_all_origins(), [])
        self.provider.dbus_init.assert_not_called()
        self.collection.is_locked.side_effect = [True, False]
        self.vault.save_credential("https://example.test", "alice", "test-password")
        self.bus.default_wallet_state.assert_called_with(allow_activation=True)
        self.collection.unlock.assert_called_once()
        self.collection.create_item.assert_called_once()
        self.provider.get_default_collection.assert_not_called()

    def test_explicit_unlock_clears_passive_cooldown(self):
        self.bus.default_wallet_state.return_value = ("/wallet", "locked")
        self.assertEqual(self.vault.wallet_state(), "locked")
        self.assertEqual(self.vault.list_all_origins(), [])
        self.collection.is_locked.side_effect = [True, False]
        self.vault.unlock_existing()
        self.collection.unlock.assert_called_once()
        self.assertEqual(self.vault._retry_at, 0)

    def test_explicit_save_does_not_create_missing_wallet(self):
        self.bus.default_wallet_state.return_value = (None, "missing")
        with self.assertRaises(RuntimeError):
            self.vault.save_credential("https://example.test", "alice", "test-password")
        self.provider.dbus_init.assert_not_called()
        self.provider.get_default_collection.assert_not_called()
        self.collection.create_item.assert_not_called()

    def test_passive_read_never_unlocks_if_wallet_locks_after_probe(self):
        self.collection.is_locked.return_value = True
        self.assertEqual(self.vault.get_credentials("https://example.test"), [])
        self.collection.unlock.assert_not_called()
        self.collection.search_items.assert_not_called()

    def test_dismissed_unlock_never_writes(self):
        self.bus.default_wallet_state.return_value = ("/wallet", "locked")
        self.collection.is_locked.return_value = True
        with self.assertRaises(RuntimeError):
            self.vault.save_credential("https://example.test", "alice", "test-password")
        self.collection.create_item.assert_not_called()

    def test_unlocked_reads_existing_account_and_reuses_session(self):
        item = Mock()
        item.get_attributes.return_value = {"origin": "https://example.test", "username": "alice"}
        item.get_secret.return_value = b"test-password"
        self.collection.search_items.return_value = [item]
        self.assertEqual(self.vault.get_credentials("https://example.test")[0]["username"], "alice")
        self.assertEqual(self.vault.list_all_origins(), ["https://example.test"])
        self.provider.dbus_init.assert_called_once()
        self.collection.unlock.assert_not_called()

    def test_new_alias_closes_old_connection(self):
        self.vault.get_credentials("https://example.test")
        old = next(iter(self.vault._sessions.values()))[1]
        self.bus.default_wallet_state.return_value = ("/different", "unlocked")
        self.vault.get_credentials("https://example.test")
        old.close.assert_called_once()
        self.assertEqual(self.provider.dbus_init.call_count, 2)

    def test_unavailable_passive_cools_down(self):
        self.bus.default_wallet_state.side_effect = TimeoutError
        for _ in range(5):
            self.assertEqual(self.vault.get_credentials("https://example.test"), [])
        self.bus.default_wallet_state.assert_called_once_with(allow_activation=False)
        self.provider.dbus_init.assert_not_called()

    def test_fallback_closes_session_not_shared_bus(self):
        bus = Mock()
        bus.default_wallet_state.return_value = ("/wallet", "unlocked")
        bus.dbus_init.return_value = "/session"
        bus.get_collection_by_alias.return_value = self.collection
        fallback = LinuxPasswordVault(bus, bus)
        fallback.get_credentials("https://example.test")
        fallback.save_credential("https://example.test", "alice", "test-password")
        bus.dbus_init.assert_called_once()  # one shared session for both kinds of access
        fallback.close()
        bus.close_session.assert_called_once_with("/session")

    def test_cooldown_is_not_extended_by_passive_reads(self):
        self.bus.default_wallet_state.return_value = ("/wallet", "locked")
        with patch("wallet_access.time.monotonic", return_value=100.0):
            self.assertEqual(self.vault.get_credentials("https://example.test"), [])
        retry = self.vault._retry_at
        with patch("wallet_access.time.monotonic", return_value=120.0):
            for _ in range(5):
                self.vault.get_credentials("https://example.test")
                self.vault.list_all_origins()
        self.assertEqual(self.vault._retry_at, retry, "reads during the cooldown must not push it back")

    def test_unlocked_state_clears_cooldown(self):
        self.bus.default_wallet_state.return_value = ("/wallet", "locked")
        self.vault.list_all_origins()
        self.assertGreater(self.vault._retry_at, 0)
        self.bus.default_wallet_state.return_value = ("/wallet", "unlocked")
        self.assertEqual(self.vault.wallet_state(), "unlocked")
        item = Mock()
        item.get_attributes.return_value = {"origin": "https://example.test", "username": "alice"}
        self.collection.search_items.return_value = [item]
        self.assertEqual(self.vault.list_all_origins(), ["https://example.test"])

    def test_delete_all_unlocks_and_reports_leftovers(self):
        self.bus.default_wallet_state.return_value = ("/wallet", "locked")
        self.collection.is_locked.side_effect = [True, False]
        item = Mock()
        self.collection.search_items.side_effect = [[item], []]
        self.vault.delete_all()
        self.collection.unlock.assert_called_once()
        item.delete.assert_called_once()
        self.collection.search_items.side_effect = [[item], [item]]
        self.collection.is_locked.side_effect = None
        self.collection.is_locked.return_value = False
        with self.assertRaises(RuntimeError):
            self.vault.delete_all()

    def test_delete_all_with_generator_results(self):
        # python-secretstorage's search_items is a generator.
        item = Mock()
        self.collection.search_items.side_effect = [iter([item]), iter([])]
        self.vault.delete_all()
        item.delete.assert_called_once()
        self.collection.search_items.side_effect = [iter([item]), iter([item])]
        with self.assertRaises(RuntimeError):
            self.vault.delete_all()

    def test_delete_all_fails_loudly_when_wallet_unavailable(self):
        self.bus.default_wallet_state.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.vault.delete_all()

    def test_passive_reads_use_no_autostart_helper_not_secretstorage(self):
        bus = Mock()
        bus.default_wallet_state.return_value = ("/wallet", "unlocked")
        bus.dbus_init.return_value = "/session"
        bus_collection = bus.get_collection_by_alias.return_value
        bus_collection.is_locked.return_value = False
        bus_collection.search_items.return_value = []
        vault = LinuxPasswordVault(self.provider, bus)
        vault.get_credentials("https://example.test")
        vault.list_all_origins()
        self.provider.dbus_init.assert_not_called()
        bus.dbus_init.assert_called_once()
        vault.save_credential("https://example.test", "alice", "test-password")
        self.provider.dbus_init.assert_called_once()
        self.collection.create_item.assert_called_once()
        vault.close()
        bus.close_session.assert_called_once_with("/session")


@unittest.skipUnless(importlib.util.find_spec("jeepney"), "Jeepney not installed outside target runtime")
class JeepneyTests(unittest.TestCase):
    def setUp(self):
        import linux_dbus
        self.dbus = linux_dbus
        self.addCleanup(setattr, self.dbus, "_ss_stalled_until", 0)
        self.dbus._ss_stalled_until = 0

    def test_message_no_auto_start_and_explicit_activation(self):
        from jeepney import MessageFlag
        connection = Mock()
        with patch.object(self.dbus, "_bus", return_value=connection), patch.object(self.dbus, "unwrap_msg", return_value=("ok",)):
            self.dbus._call(self.dbus.SS_PATH, self.dbus.SS_SERVICE, "ReadAlias", "s", ("default",))
            passive = connection.send_and_get_reply.call_args.args[0]
            self.assertTrue(passive.header.flags & MessageFlag.no_auto_start)
            self.dbus._call(self.dbus.SS_PATH, self.dbus.SS_SERVICE, "ReadAlias", "s", ("default",), allow_activation=True)
            explicit = connection.send_and_get_reply.call_args.args[0]
            self.assertFalse(explicit.header.flags & MessageFlag.no_auto_start)

    def test_close_session_runs_during_stall_without_waiting(self):
        from jeepney import MessageFlag
        connection = Mock()
        self.dbus._ss_stalled_until = 10**12
        with patch.object(self.dbus, "_bus", return_value=connection):
            self.dbus.close_session("/org/freedesktop/secrets/session/s1")
        connection.send_and_get_reply.assert_not_called()
        message = connection.send.call_args.args[0]
        self.assertTrue(message.header.flags & MessageFlag.no_reply_expected)
        self.assertTrue(message.header.flags & MessageFlag.no_auto_start)

    def test_missing_alias_no_session_or_create(self):
        with patch.object(self.dbus, "_call", return_value=("/",)) as call:
            self.assertEqual(self.dbus.default_wallet_state(), (None, "missing"))
            self.assertEqual(call.call_args.args[2], "ReadAlias")
            with self.assertRaises(RuntimeError):
                self.dbus.get_collection_by_alias("/session", "default")

    def test_prompt_match_removed_success_and_timeout(self):
        from jeepney import HeaderFields
        for timeout in (False, True):
            connection = MagicMock()
            connection.recv_until_filtered.return_value.body = (False, {})
            if timeout:
                connection.recv_until_filtered.side_effect = TimeoutError
            with patch.object(self.dbus, "_bus", return_value=connection), patch.object(self.dbus, "unwrap_msg"), patch.object(self.dbus, "_call"):
                if timeout:
                    with self.assertRaises(TimeoutError):
                        self.dbus._run_prompt("/org/freedesktop/secrets/prompt/example")
                else:
                    self.assertTrue(self.dbus._run_prompt("/org/freedesktop/secrets/prompt/example"))
                methods = [c.args[0].header.fields[HeaderFields.member]
                           for c in connection.send_and_get_reply.call_args_list]
                self.assertEqual(methods, ["AddMatch", "RemoveMatch"])


if __name__ == "__main__":
    unittest.main()
