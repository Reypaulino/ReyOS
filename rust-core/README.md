# ReyOS Rust learning and migration

Experimental, read-only CLI. Existing Python/PySide6/QML applications and packages are unchanged.

## Lesson 1
Install Rust using https://rustup.rs/ or your distribution's Rust packages. From this directory run cargo run, cargo check and cargo test. No root needed. The program reads /etc/os-release, reports architecture and available logical CPU parallelism (not necessarily total installed cores). Learn let, fn, Result, ?, borrowing and println!. Exercise: add the OS kernel version from /proc/sys/kernel/osrelease, trimming whitespace.

## Migration gates
Next implement fixture-tested /proc/meminfo and /proc/stat parsers, CPU delta sampling and GPU enumeration. Compare current Control Center output, latency, CPU and RSS on Ubuntu and ReyOS. Keep QML and existing fallback; choose integration only after testing. Do not migrate privileged actions or publish packages during lessons. No production deployment.
