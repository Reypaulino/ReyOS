# ReyOS File Explorer — layout fixes and Quick Preview roadmap
**Claude first-read handoff — 2026-12-28; Codex review.**

**Status 2026-12-28:** Gate 1 built, tested and released with the in-app Trash as 0.4.0-1 (owner approved the update). Results in `tools/rustyfiles/preview/TEST-RESULTS.md`. Gate 2 part 1 (text, pictures, PDF) released as 0.5.0-1; Office files and Gate 3 not started.

## Baseline and issue
User reports address bar too long and touching Hide/Split icons, small toolbar/file icons, narrow Places and Devices. Wants to see documents without opening LibreOffice. Base is main `e4874613d5226dd0861f8b79d7d2616fd13f49b3` (current packaged File Explorer 0.3.0-2 in `tools/rustyfiles/preview/packaging/PKGBUILD`; README/test notes still describe earlier previews, so check installed version on owner's desktop). This candidate uses existing native Rust/GTK4 and ReyOS theme sync, not a replacement file manager or web shell.

Confirmed source findings: header Entry CSS minimum width 360px plus navigation, dropdown, split/hidden and window controls; list file icons 18px and Places icons 16px; sidebar default divider 210px, small header typography. Text preview already exists, first 64 KiB; non-text documents launch an associated app. There is no native Office or PDF preview in current source. No real desktop reproduction in this sandbox.

## Gate 1 — layout candidate (implemented here)
Branch `fix/reyos-file-explorer-layout-preview`; proposed package `reyos-file-explorer 0.3.0-3`. 
- Separate editable location from header controls, place it beside compact folder filter in a dedicated content row; remove fixed 360px CSS minimum. Keep Ctrl+L, Enter, Alt navigation and active split behavior; path input must still retain full path including long names. Header uses short label; appearance dropdown in a compact popover; Hide and Split remain separate controls. 
- File icons 24px, Places/Devices icons 22px, toolbar icons 22px, 40px minimum action target. Sidebar starts at 260px and min content 185px, still draggable, full long labels via tooltip; larger rows and section headings. Preserve real drive selection/mount logic and name handling.
- Reuse existing theme palette, live theme watcher and override choices; no changes to MIME/defaults, navigation backend, filesystem operations or privileges.
- Local verification: Rustfmt 2024 formatting/parser on changed .rs files and Bash syntax check for PKGBUILD pass. GTK4 development libraries not installed in workspace; no actual cargo build, GTK run or real screenshot. This is unverified visual candidate, not shipped yet.

Claude: inspect current installed package, build on ReyOS with lockfile (`cargo fmt --check`, `cargo test --locked`, `cargo clippy --locked --all-targets -- -D warnings`, release build, makepkg). Test toolbar/address at 720/900/1150/1440 px, maximized, 100/150/200% scale, narrow single view and split; long paths, non-UTF-8 names (display only), Ctrl+L & Ctrl+F, toggle hidden/split, forward/back/up and window controls. Confirm no clipping/overlap and minimum window width sensible; revise if GTK minimum allocations still prevent proper resizing. Check light/dark plus all six ReyOS Looks, long drive labels, live mounting, sidebar divider interaction, text and icon contrast, keyboard navigation. No real filesystem operations on important files. Capture screenshots with fixture names. 
Do not claim tested until actual GTK desktop and package run. Keep installed previous signed package for rollback. No main merge, publication, default-handler change or ISO rebuild without owner approval.

## Gate 2 — Quick Preview (new feature; not implemented)
Goal: select file, see read-only preview inside File Explorer or press Space for Quick Look-style preview window. Suggested toggle in toolbar, right-hand resizable preview pane (default hidden to preserve view width), keyboard Space/Esc only when file list focused, Close/Next/Previous and explicit Open in default application. Preview must never launch LibreOffice or open a file externally just from selecting it. Preserve existing double-click behavior or let owner approve a change. Add file type, size and modified metadata; placeholders for unsupported/encrypted/corrupt/too-large files. Do not block main UI or misrepresent thumbnails as complete previews.

Proposed order and fidelity:
| Format | Native preview target |
|---|---|
| TXT/Markdown/JSON/log/source | Existing bounded UTF-8 reader, read-only, selectable and safe escape; improve navigation, preserve raw names |
| Images (PNG/JPEG/WebP, reviewed supported formats) | Thumbnail/fit/zoom, decoded with conservative pixel/size limits |
| PDF | Read-only page rendering and navigation; evaluate existing ReyOS Reader or reviewed Poppler-based helper, no executable/autoplay/JavaScript |
| DOCX/ODT | Text, headings, tables and basic formatting using safe ZIP + XML parser in Rust; not guaranteed exact layout |
| XLSX/ODS/CSV | Sheet/cell preview and row/column limits, no formulas/macros evaluated, no external data fetching |
| PPTX/ODP | Slide list and text/basic visual preview where supported; not full slideshow fidelity |
| Legacy .doc/.xls/.ppt and encrypted files | Clearly unsupported until reviewed safe renderer available |

Do not require LibreOffice for native summary previews. Optional high-fidelity document-to-PDF conversion with isolated, time-limited headless LibreOffice would be a later user choice (no LibreOffice window, but it would still be a dependency); do not install/enable it automatically. Begin with PDF/images/text; office parsers after dependency/license and security review. Use representative authored fixture docs with special characters, large/malformed archives, malformed XML/PDF, encrypted docs, no extension, content mismatch and empty files. No downloaded protected material or private documents in tests.

### Preview architecture / safety
- Keep implementation in native Rust and GTK. Add a bounded preview worker or sandboxed restricted helper, small typed response (metadata/text/raster) and generation ID. Only current selected file in active pane may update preview; cancel/fail gracefully on navigation/selection change, close, unplug, timeout. Bound concurrent requests, input/output, archive decompressed bytes/count, XML depth, pages, image dimensions and cache memory. Evict cache; no persistent private thumbnail by default without opt-in. No code or macros executed, external entity resolution/network loading, hyperlinks followed, archive extraction to arbitrary paths or app launch.
- Detect file type from content in addition to extension, prefer regular files; do not follow unsafe symlinks or read FIFOs/devices/sockets. Verify selected file identity/mtime and handle races. Sandbox renderer as least privileged/no network/read-only where supported; no credentials or private text logs. User explicitly opens external app only if desired. 
- Test no frozen UI, no stale preview from previous selection, no file alteration, no macro evaluation, no network and no external app on merely selecting; visually inspect PDF multi-page navigation, text truncation, image limits, office summaries and failure state. Verify cancellation and split-view active selection; accessibility and performance on older ReyOS hardware. Pin and review dependencies, check licenses, cargo.lock, build and tests.

## Gate 3 — Modern file manager features (roadmap)
1. Adjustable file icon zoom/density and grid/list/details views; thumbnail toggle (respect privacy), per-folder view prefs, sort Name/Date/Size/Type; implement virtualized list for large folders before removing current 2000-widget limit. Persist sidebar width/window/view preferences safely, keep themes.
2. Breadcrumb navigation + editable path Ctrl+L, scroll/ellipsis/ancestor overflow for deep paths, Back/Forward/Up, bookmarks/favorites, tabs, split panes, recent folders without tracking sensitive files by default. Keep raw PathBuf, escape display strings, prevent invalid path/URI interpretation. Support xdg-open and FileManager1 integration as applicable without forcing another default.
3. Robust device view: actual mounted/unmounted state, storage usage/free from filesystem stats, removable drive actions/unmount/eject via authorized UDisks2, progress and clear failures; no blanket root permissions. Network shares SMB/SFTP through existing supported client integration, opt-in with safe credential storage; not automatic scanning.
4. File workflows: context menu, multi-select, native desktop clipboard/drag-and-drop, recursive file copy/move with cancellation/queue/progress, conflict policy and safe directory/symlink handling, verify destination before deleting source on cross-drive move, native trash/list/restore and undo, archive browse/extract with traversal bounds, glob/search in selected folder or explicit recursive scope, safe bulk rename preview. Existing preview has only regular-file/link operations in some paths; audit and preserve before extending. Test fixtures and failure injection; no destructive actions by default.
5. Measure startup, idle RAM/CPU, preview latency, listing 1k/10k/100k, long copy and responsiveness on user's laptop. Compare current File Explorer vs candidate under same workload. No speed claims before measurement; don't replace Dolphin or other integration unless all required gates pass and owner approves.

## Release workflow
One gate at a time, report changed files, exact commit/branch, checks and actual pass/fail/not-tested with screenshot evidence, remaining limitations, benchmark and rollback. Resist combining unverified UI/preview with unrelated migration work. Deliver through regular ReyOS package update only after owner approval; no new ISO. Gate 1 code is the only implementation in this commit, Gate 2/3 are planned.
