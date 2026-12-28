# ReyOS Remote 0.2.6 • Linux x86-64

> Development branch: see [v0.3 handoff](CLAUDE_HANDOFF_V0.3.md) for native Rust engine, ReyConnect and private connectivity. The runtime described below is still the 0.2.x baseline.

The portable folder includes the native Rust dashboard, the unmodified RustDesk 1.5.5 user-mode host and viewer, a menu installer, licenses and source information. A separate RustDesk or Flatpak installation is unnecessary. This is a packaged integration. Session, password and incoming approval windows still display RustDesk branding.

## Start on ReyOS

Extract the entire archive into your home folder. Open a terminal in the extracted folder and run:

```sh
sha256sum --check --quiet MANIFEST.sha256
./reyremote --check-bundle
./reyremote
```

Optional menu installation: run `bash install.sh` there as your normal user. Open **ReyOS Remote** from KDE. The installation lives at `~/.local/opt/reyremote-0.2.6` and keeps earlier dashboard installations separate. No root privileges, startup service, or firewall changes. Launching the dashboard reads the existing local ID. A blank ID on first run is normal until the host registers.

Requirements: Linux x86-64 with glibc 2.43 or newer, GTK 3, libX11/XCB, XTest, libxkbcommon, systemd runtime libraries, OpenGL, PulseAudio-compatible libraries, GStreamer base plugins, and the usual RustDesk Linux runtime dependencies. On KDE Wayland use a logged-in session with PipeWire, the GStreamer PipeWire plugin and KDE desktop portal. The archive is not an ARM desktop build.

## Receive support from your iPhone or a browser

1. Open ReyOS Remote on your PC. The host (the included RustDesk) starts with it; **Password & security** has a switch to turn that off. On KDE its window is minimized and not in the taskbar; **Open host window** shows it. **Stop host**, or closing that window, ends sharing; **Start host** starts it again. Check for Ready. Wait for registration, then refresh the ID if needed. The ID is not proof of reachability.
2. Choose **Phone & browser**. On iPhone install [RustDesk Remote Desktop](https://apps.apple.com/us/app/rustdesk-remote-desktop/id1581225015). On a trusted remote computer, try [RustDesk Web](https://rustdesk.com/web/). Viewer links do not contain the ID or password.
3. Enter the computer's ID on the other device. Approve the expected connection locally or use the one-time password displayed by the host. On KDE, select the screen when prompted. Do not approve unexpected requests. Use the same ID server on both devices.
4. End the session and select **Stop host** to stop sharing. A separately installed RustDesk system service keeps running until you stop it. Closing the dashboard alone does not stop the host; a notification says so.

**Password & security** opens the included host. Set permanent passwords, adjust one-time password behavior or choose manual approval in the host's Settings > Security. The dashboard does not collect passwords. It does not enable unattended access, start at boot or promise access after logout. Avoid running another RustDesk instance at the same time. The bundled host can reuse an existing native RustDesk profile, ID, authentication settings or running session. Flatpak profiles may differ. Check the ID in the actual host window. No profile is migrated or deleted.

The package uses the engine's normal network settings, which default to RustDesk's public infrastructure for a new profile. Using public infrastructure is subject to its availability and terms. For the optional Pi relay see `relay/README.md` in GitHub. No private server is deployed by this package. Browser support uses an external web viewer, with no server listening for HTTP on this desktop.

## Outgoing connections and files

Use Quick connect or a saved device. Authentication and transfers take place in the included viewer. Tailscale discovery is optional and uses the local CLI. For direct IP, the target must explicitly allow access on its configured private interface and firewall. Do not expose a direct port on the public router. Tailscale availability alone does not mean a RustDesk host is accepting requests.

## Build from source

Use a current stable Rust toolchain, Python 3, curl, dpkg-deb, GNU tar, coreutils and the usual Linux development prerequisites. From the source folder run:

```sh
cargo test --locked --features portable
cargo clippy --locked --features portable --all-targets -- -D warnings
bash packaging/build-portable.sh
```

The script verifies the pinned official Debian asset before extraction, then packages the runtime without running any Debian installation scripts. To use an already downloaded asset, set REYREMOTE_DEB to its absolute path. The normal build without the portable feature retains legacy native/Flatpak detection for developers. The portable build never falls back to a system client. See packaging/SOURCES.txt for upstream source and licensing.

## Remove it

Quit both windows. Remove the versioned application folder, the com.reyos.Remote.desktop application entry and the com.reyos.Remote.svg icon from your user data directory. Existing shortcut data at `~/.config/reyremote` and the RustDesk profile are deliberately retained. Keep any existing credentials private.
