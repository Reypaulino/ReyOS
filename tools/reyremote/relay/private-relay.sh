#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ "${1:-check}" == stop ]]; then
    # Must work without Tailscale. Compose only needs some value to read the file.
    TAILNET_IP=100.64.0.1 docker compose down
    exit
fi
TAILNET_IP=$(tailscale ip -4)
export TAILNET_IP
python3 - <<'PY'
import ipaddress,os
if ipaddress.ip_address(os.environ['TAILNET_IP']) not in ipaddress.ip_network("100.64.0.0/10"):
    raise SystemExit("Expected the machine's Tailscale IPv4 address")
PY
case "${1:-check}" in
    check) docker compose config --quiet ;;
    start)
        work=$(mktemp -d)
        trap 'rm -rf -- "$work"' EXIT
        docker compose up -d hbbs
        for attempt in {1..25}; do
            if docker compose cp hbbs:/root/id_ed25519.pub "$work/public" 2>/dev/null && [[ -s "$work/public" ]]; then
                docker compose up -d hbbr
                echo "ID server $TAILNET_IP, relay $TAILNET_IP:21117. Public key follows."
                cat "$work/public"; echo
                exit 0
            fi
            sleep 1
        done
        echo "Public key unavailable. Inspect the hbbs container before continuing." >&2
        exit 1 ;;
    *) echo "Usage: bash private-relay.sh [check|start|stop]" >&2; exit 2 ;;
esac
