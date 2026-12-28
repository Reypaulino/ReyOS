# Optional private relay for the Pi 5

For native clients only. No web gateway, public port forwarding, Pi installation or network changes are part of the desktop build. The version-pinned image supports Linux ARM64. This configuration still needs a live test.

Use an authorized Pi with Docker Compose v2, Python 3 and a connected Tailscale client. Restrict Tailscale access and the host firewall to trusted users/devices on the Pi's Tailscale address for TCP 21115–21117 and UDP 21116. Review Docker's port publishing rules on your host. Do not publish this service to the Internet. Review the compose configuration first.

Run `bash private-relay.sh check` to validate. When ready, run `bash private-relay.sh start`. The helper uses the Pi's actual tailnet IP, initializes the ID server first, then starts the relay. Keep the named volume and its private key confidential and backed up. On your computer and phone configure the same ID server and relay in RustDesk network settings and enter only the printed public key. The phone needs access to your tailnet. Test registration, approval, then relay on your own devices. Shut down using `bash private-relay.sh stop` before disconnecting Tailscale. No automatic restart is configured.

The public browser viewer cannot be assumed to work with this private relay. A separate HTTPS/WSS gateway and compatible web client are needed. This template intentionally publishes neither WebSocket port.
