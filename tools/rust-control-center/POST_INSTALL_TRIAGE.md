# Fresh-install regression report — Dec 17, 2026 (owner report)

Reynaldo reported three observations after reinstalling ReyOS and applying
system updates: Reyva could not install/open when KDE Wallet prompted;
memory usage jumped; NVIDIA driver appeared not to install. Treat them as
separate issues. Owner confirmed the wallet prompt appeared during install/update,
and the GPU is his GeForce 940MX; no driver error was noticed. No real laptop
diagnostic data or exact wallet dialog has been captured yet.

## 1. Reyva / KDE Wallet

Observed in code: the Arch package is a Flatpak launcher. Its first launch
does `flatpak install --user -y --noninteractive <public Reyva flatpakref>`
and then starts Flatpak. The launcher itself never requests wallet
credentials. Need establish whether the prompt is during Flatpak install,
first browser launch, or first website/password save. Flatpak exit status,
exact dialog title/text (redact credentials), installed Reyva version,
ReyOS package version and login type are needed.

Reyva uses Secret Service/KWallet for saved passwords. SDDM package 1.0.3-19
depends on kwallet-pam and is intended to create/unlock the wallet on normal
password login; autologin, an existing wallet with a different password,
provider startup error, cancel, or a different session can prevent this.
Prior Reyva 0.1.16 fixed unbounded wallet timeouts, but it doesn't prove this
new issue is the same. Canceling wallet setup should never prevent basic
browsing. Do not disable KWallet, delete encrypted wallets, save plaintext
passwords or modify PAM blindly.

Claude reproduction: fresh VM install; update through normal channels;
standard password login vs autologin; click Reyva. Separate Flatpak install
exit status from application launch. Verify browsing with wallet canceled,
saved passwords disabled gracefully, and optional secure login save/unlock.
Check that Flatpak installation logs identify failures without exposing
secrets. Fix the stage that actually fails, not the encryption.

## 2. Memory jumping

A jump in total used RAM alone doesn't establish a leak. Control Center
reports `MemTotal - MemAvailable`; reclaimable filesystem cache and process
startup/exit affect this number. The experimental Rust helper is one-shot
and opt-in, not enabled in the released GUI by default. Use the same build,
kernel, test workload and tabs before/after with KDE System Monitor.

Claude: reproduce at clean idle after login (settle 5 minutes), then measure
15–30 minutes of idle and repeated open/close Reyva/Control Center, with
active and inactive monitoring pages. Record available RAM, swap used,
and per-process PSS (proportional set size), especially QtWebEngineProcess,
plasmashell, kwin_wayland, Reyva Python and Control Center. Distinguish
cache from persistent process growth; inspect process counts, not just RSS
of shared WebEngine processes. Repeat a scenario; do not claim leak fixed
without before/after measurements.

## 3. NVIDIA not installed after reinstall/update

Confirmed installer code: `reyos-gpu-detect --packages` automatically
selects nvidia-open only for NVIDIA-only Turing+ systems. Hybrid Intel/AMD
+ NVIDIA and older NVIDIA stay on the open-source stack by design, with
manual install on Control Center > Drivers. If this is the GeForce 940MX
Maxwell laptop, ReyOS offers the legacy 580xx family, not nvidia-open.
Do not automatically switch the hybrid laptop or change boot graphics.
The current branch includes a clearer read-only driver diagnosis for
expected package family, running kernel module presence, and active driver.

The prior Drivers page considered ANY installed NVIDIA DKMS package a
successful install awaiting restart, including wrong-family or missing
kernel module cases. The UI now reports those as uncertain or needing
review, without automatically replacing packages. Check `lspci -nnk`,
matching package version, `dkms status`, `modinfo -k "$(uname -r)" nvidia`,
kernel headers, `nvidia-smi` and if any reboot is pending. Do not paste
private full logs. Also check the second reyos-local GitHub release server
for legacy driver downloads; repo base install script intends to add it.
Test on live laptop: desktop remains on Intel, NVIDIA offload works, LTS
kernel module and matching Flatpak GL extension are present, suspend/resume
passes. Do not force remove working drivers; prior admin code removes
conflicts via -Rdd, which deserves a separate transaction safety review.
