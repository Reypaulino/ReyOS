"""Independent, bounded connection checks; no phone data access on page open."""
import logging
import re
import subprocess

log = logging.getLogger("reyos-connect.diagnostics")


def firewall_status():
    result = subprocess.run(
        ["sudo", "-n", "/usr/share/reyos/bin/reyos-admin", "firewall", "status"],
        capture_output=True, text=True, timeout=10,
    )
    if result.returncode:
        return None
    output = result.stdout
    if "status: inactive" in output.lower():
        return True
    return kde_connect_allowed(output)


def kde_connect_allowed(output):
    """True if `ufw status` lists incoming allow rules for KDE Connect, TCP and UDP."""
    allowed = set()
    for line in output.splitlines():
        rule = re.match(r"(KDE ?Connect|1714:1764(?:/(tcp|udp))?)( \(v6\))?\s+(\w+)( OUT| FWD)?\s", line)
        if not rule or rule[3] or rule[5]:  # IPv4 incoming only, what a home network uses
            continue
        if rule[4] in ("DENY", "REJECT"):
            return False
        if rule[4] in ("ALLOW", "LIMIT"):
            allowed |= {rule[2]} if rule[2] else {"tcp", "udp"}
    return allowed == {"tcp", "udp"}


def collect(kde_running, bluetooth, vpn, ssh_status, check_firewall=firewall_status):
    """Return rows even if an individual provider is unavailable or raises.

    A successful VPN status does not establish reachability of a remote
    desktop host. Contacts/messages/calls are explicit device tests only.
    """
    rows = []

    def add(check, result, detail):
        rows.append({"check": check, "result": result, "detail": detail})

    def status(check, ok, yes, no):
        add(check, "PASS" if ok else "FAIL", yes if ok else no)

    def attempt(check, fn):
        try:
            return fn()
        except Exception as exc:
            # Do not expose addresses, credentials or raw command output.
            log.warning("%s check failed (%s)", check, type(exc).__name__)
            add(check, "ERROR", "Could not complete this check. Retry after checking the service.")
            return None

    def kde():
        status("KDE Connect", kde_running(), "Daemon is running.", "Daemon is not running.")

    attempt("KDE Connect", kde)

    def adapter_check():
        adapter = bluetooth.adapter_status(strict=True)
        available, present, powered = (
            bool(adapter["available"]), bool(adapter["hasAdapter"]), bool(adapter["powered"])
        )
        status("BlueZ", available, "Bluetooth service is reachable.", "Bluetooth service is unavailable.")
        if not available:
            add("Bluetooth adapter", "NOT_TESTED", "Start or troubleshoot Bluetooth in System Settings.")
        elif not present:
            add("Bluetooth adapter", "FAIL", "No Bluetooth adapter found.")
        else:
            status("Bluetooth adapter", powered, "Adapter is powered on.", "Adapter is powered off. Open Bluetooth Settings.")
        return available and present

    adapter_present = attempt("Bluetooth adapter / BlueZ", adapter_check)

    def pairing():
        devices = bluetooth.list_paired_devices(strict=True)
        if not isinstance(devices, list):
            raise TypeError("Expected a device list")
        add("Bluetooth pairing", "PASS" if devices else "NOT_TESTED",
            f"{len(devices)} paired device(s)." if devices else "No paired devices. Use Bluetooth → Pair new device.")
        iphone = any("iphone" in str(d.get("name", "")).lower() for d in devices)
        add("iPhone pairing", "PASS" if iphone else "NOT_TESTED",
            "A paired device reports an iPhone name." if iphone else "No paired device identified by an iPhone name.")

    if adapter_present:
        attempt("Bluetooth pairing", pairing)
    else:
        add("Bluetooth pairing", "NOT_TESTED", "Bluetooth adapter status must be available first.")
        add("iPhone pairing", "NOT_TESTED", "Pair a phone in Bluetooth Settings first.")

    backends = attempt("VPN discovery", vpn.detect_backends)
    if isinstance(backends, dict):
        for name, key, getter, connected_key in (
            ("Tailscale", "tailscale", vpn.tailscale_status, "connected"),
            ("WireGuard", "wireguard", vpn.wireguard_status, "active"),
        ):
            if not backends.get(key):
                add(name, "NOT_TESTED", "Backend not detected.")
                continue

            def vpn_check():
                state = getter()
                if state.get("serviceActive") and not state.get("backendState"):
                    # Tailscale runs but gave no usable answer: not the same as "off".
                    raise RuntimeError("no status")
                connected = bool(state[connected_key])
                # Both VPNs are optional: switched off is a choice, not a fault.
                add(name, "PASS" if connected else "NOT_CONNECTED",
                    "VPN is connected." if connected else "VPN is not connected or not set up.")

            attempt(name, vpn_check)
    add("Remote route", "NOT_TESTED",
        "Use the VPN page's connection test with the intended device. A connected VPN alone is not proof of remote access.")

    for capability in ("Contacts", "Messages", "Calls"):
        add(capability, "NOT_TESTED", "Use Test Phone Capabilities on a paired device; diagnostic refresh does not access phone data.")

    def ssh():
        active = bool(ssh_status()["active"])
        add("SSH", "PASS" if active else "NOT_TESTED",
            "SSH server is running." if active else "SSH server is not enabled.")

    attempt("SSH", ssh)

    def firewall():
        opened = check_firewall()
        add("Firewall", "NOT_TESTED" if opened is None else "PASS" if opened else "FAIL",
            "Firewall status could not be read without prompting." if opened is None
            else "KDE Connect ports appear allowed or firewall is inactive." if opened
            else "KDE Connect ports may be blocked.")

    attempt("Firewall", firewall)
    return rows
