#!/usr/bin/env bash
# Developer-only probe; never installs or changes desktop defaults.
set -euo pipefail
src=${1:?Usage: bash tools/rustyfiles/check-linux-port.sh /path/to/rustyfiles}
cd "$src"
test -f crates/rf-linux/Cargo.toml
git rev-parse HEAD
rustc --version
cargo --version
cargo metadata --locked --no-deps --format-version 1 | python3 -c 'import json,sys; d=json.load(sys.stdin); p=next(p for p in d["packages"] if p["name"]=="rf-linux"); print("Linux targets:", [(t["name"],t["kind"]) for t in p["targets"]])'
cargo check --locked -p rf-linux
cargo test --locked -p rf-linux
echo "Platform crate checks passed; this does NOT establish desktop UI readiness."
