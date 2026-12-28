#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")"
bash packaging/build-portable.sh
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
tar -xzf dist/ReyRemote-0.2.2-linux-x86_64.tar.gz -C "$work"
bash "$work/ReyRemote-0.2.2-linux-x86_64/install.sh"
