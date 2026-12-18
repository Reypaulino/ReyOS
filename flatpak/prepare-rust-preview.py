#!/usr/bin/env python3
"""Generate an unpublished local preview manifest; never touch the release pin."""
from pathlib import Path

HERE = Path(__file__).resolve().parent


def preview_manifest(text: str) -> str:
    marker = "  - name: reyva\n"
    head, tail = text.split(marker, 1)
    # Only the last (Reyva) module should point at this checkout.
    commands, _release_source = tail.split("    sources:\n", 1)
    extension = "sdk-extensions:\n  - org.freedesktop.Sdk.Extension.rust-stable\n"
    head = head.replace("command: com.reyapps.Reyva\n", "command: com.reyapps.Reyva\n" + extension, 1)
    commands = commands.replace(
        "    build-commands:\n",
        "    build-options:\n"
        "      append-path: /usr/lib/sdk/rust-stable/bin\n"
        "    build-commands:\n", 1,
    )
    commands += (
        "      - cargo build --manifest-path tools/rust-reyva/Cargo.toml --release --locked --offline\n"
        "      - install -Dm755 tools/rust-reyva/target/release/reyva-shields-engine "
        "${FLATPAK_DEST}/share/reyos/browser/reyva-shields-engine\n"
    )
    return head + marker + commands + (
        "    sources:\n"
        "      - type: dir\n"
        "        path: ..\n"
        "        skip: [flatpak/.flatpak-builder, flatpak/build-dir, flatpak/repo, tools/rust-reyva/target, .git]\n"
    )


if __name__ == "__main__":
    dest = HERE / "local-rust-preview.yaml"
    if dest.exists():
        raise SystemExit(f"Refusing to overwrite {dest}; remove the old generated manifest first.")
    dest.write_text(preview_manifest((HERE / "com.reyapps.Reyva.yaml").read_text()))
    print(dest)
