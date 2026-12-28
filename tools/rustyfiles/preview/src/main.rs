#![forbid(unsafe_code)]
//! ReyOS File Explorer (formerly Box): a Dolphin-style layout (places, one folder view, optional split)
//! over the conservative operations in `operations`.
use gtk::{gio, glib, prelude::*};
use reyos_box_preview::{Item, display_name, drives, listing, operations, trash};
use std::{
    cell::{Cell, RefCell},
    os::unix::fs::{MetadataExt, PermissionsExt},
    path::{Path, PathBuf},
    rc::Rc,
    sync::mpsc::TryRecvError,
    time::Duration,
};

mod pane;
mod theme;

/// Stands for the Trash in a view's path and history. Not a real path, and not
/// absolute, so file operations refuse it.
const TRASH: &str = "trash:/";

fn is_trash(path: &Path) -> bool {
    path == Path::new(TRASH)
}

/// How a finished load changes the view's history.
#[derive(Clone, Copy, PartialEq)]
enum Nav {
    Go,
    Back,
    Forward,
    Stay,
}

struct View {
    path: RefCell<PathBuf>,
    rows: RefCell<Vec<Item>>,
    // Filled instead of rows while the view shows the Trash.
    trashed: RefCell<Vec<trash::Entry>>,
    generation: Cell<u64>,
    // True until the latest load ends: path and rows still describe the old folder.
    loading: Cell<bool>,
    nav: Cell<Nav>,
    // Where a running load goes, so a reload meanwhile doesn't cancel it.
    pending: RefCell<Option<PathBuf>>,
    back: RefCell<Vec<PathBuf>>,
    forward: RefCell<Vec<PathBuf>>,
    query: RefCell<String>,
    hidden: Cell<bool>,
    summary: RefCell<String>,
    list: gtk::ListBox,
    status: gtk::Label,
    frame: gtk::Box,
    on_change: RefCell<Option<Rc<dyn Fn()>>>,
}

#[derive(Clone)]
enum Place {
    Dir(PathBuf),
    Trash,
    // A drive nothing has mounted yet: mounted on click (udisks), then opened.
    Unmounted(String),
}

type Action = Rc<dyn Fn()>;

fn icon(names: &[&str]) -> gtk::Image {
    // The first name the icon theme has wins; the last ones are safe fallbacks.
    let image = gtk::Image::from_gicon(&gio::ThemedIcon::from_names(names));
    image.set_pixel_size(22);
    image
}

fn icon_button(names: &[&str], tooltip: &str) -> gtk::Button {
    let b = gtk::Button::new();
    b.set_child(Some(&icon(names)));
    b.set_size_request(40, 40);
    b.set_tooltip_text(Some(tooltip));
    b
}

fn human_size(size: u64) -> String {
    let units = ["bytes", "KB", "MB", "GB", "TB"];
    let mut value = size as f64;
    let mut unit = 0;
    while value >= 1024.0 && unit < units.len() - 1 {
        value /= 1024.0;
        unit += 1;
    }
    if unit == 0 {
        format!("{size} bytes")
    } else {
        format!("{value:.1} {}", units[unit])
    }
}

fn file_row(name: &str, is_dir: bool, link: bool) -> gtk::Box {
    let row = gtk::Box::new(gtk::Orientation::Horizontal, 10);
    let image = if is_dir {
        icon(&["folder-symbolic"])
    } else {
        // By name only: the file itself is not read.
        let (kind, _) = gio::content_type_guess(Some(name), None::<&[u8]>);
        gtk::Image::from_gicon(&gio::content_type_get_symbolic_icon(&kind))
    };
    // Symbolic icons take the text color, so they work on light and dark themes.
    image.set_pixel_size(24);
    let label = gtk::Label::new(Some(name));
    label.set_xalign(0.0);
    label.set_hexpand(true);
    label.set_ellipsize(gtk::pango::EllipsizeMode::Middle);
    row.append(&image);
    row.append(&label);
    if link {
        let mark = gtk::Label::new(Some("link"));
        mark.add_css_class("dim-label");
        row.append(&mark);
    }
    row
}

fn trash_row(entry: &trash::Entry) -> gtk::Box {
    let row = file_row(&entry.name(), entry.is_dir, false);
    let from = entry.folder().unwrap_or_else(|| "unknown folder".into());
    for (text, width) in [(from.as_str(), 30), (entry.deleted.as_str(), 16)] {
        let label = gtk::Label::new(Some(text));
        label.set_xalign(0.0);
        label.set_width_chars(width);
        label.set_max_width_chars(width);
        label.set_ellipsize(gtk::pango::EllipsizeMode::Middle);
        label.add_css_class("dim-label");
        row.append(&label);
    }
    row
}

enum Loaded {
    Folder(Vec<Item>),
    Trash(Vec<trash::Entry>),
}

fn load(v: &Rc<View>, path: PathBuf) {
    let generation = v.generation.get().wrapping_add(1);
    v.generation.set(generation);
    v.loading.set(true);
    v.status.set_text("Loading…");
    let query = v.query.borrow().clone();
    let hidden = v.hidden.get();
    let requested = path.clone();
    let (tx, rx) = std::sync::mpsc::sync_channel(1);
    std::thread::spawn(move || {
        let _ = tx.send(if is_trash(&requested) {
            trash::list(&trash::home_trash(), &query).map(Loaded::Trash)
        } else {
            listing(&requested, hidden, &query).map(Loaded::Folder)
        });
    });
    let v = v.clone();
    glib::timeout_add_local(Duration::from_millis(30), move || {
        if v.generation.get() != generation {
            return glib::ControlFlow::Break;
        }
        match rx.try_recv() {
            Ok(Ok(loaded)) => {
                while let Some(child) = v.list.first_child() {
                    v.list.remove(&child);
                }
                let (mut rows, mut trashed) = match loaded {
                    Loaded::Folder(rows) => (rows, Vec::new()),
                    Loaded::Trash(trashed) => (Vec::new(), trashed),
                };
                let total = rows.len() + trashed.len();
                // Limit widgets in the preview; a production view must be virtualized.
                rows.truncate(2000);
                trashed.truncate(2000);
                for item in &rows {
                    v.list.append(&file_row(
                        &item.model.name,
                        item.model.is_dir(),
                        item.model.link,
                    ));
                }
                for entry in &trashed {
                    v.list.append(&trash_row(entry));
                }
                let summary = match (rows.len() + trashed.len(), total) {
                    (0, _) if is_trash(&path) && v.query.borrow().is_empty() => {
                        "The Trash is empty".to_string()
                    }
                    (n, t) if n < t => format!("Showing {n} of {t} items"),
                    (1, _) => "1 item".to_string(),
                    (n, _) => format!("{n} items"),
                };
                v.status.set_text(&summary);
                *v.summary.borrow_mut() = summary;
                *v.rows.borrow_mut() = rows;
                *v.trashed.borrow_mut() = trashed;
                let old = v.path.replace(path.clone());
                if old != path {
                    match v.nav.get() {
                        Nav::Go => {
                            v.back.borrow_mut().push(old);
                            v.forward.borrow_mut().clear();
                        }
                        Nav::Back => {
                            v.back.borrow_mut().pop();
                            v.forward.borrow_mut().push(old);
                        }
                        Nav::Forward => {
                            v.forward.borrow_mut().pop();
                            v.back.borrow_mut().push(old);
                        }
                        Nav::Stay => {}
                    }
                }
            }
            Ok(Err(e)) => v.status.set_text(&format!(
                "Cannot open {}: {e}. Still showing the folder before.",
                path.display()
            )),
            Err(TryRecvError::Empty) => return glib::ControlFlow::Continue,
            Err(_) => v.status.set_text("Listing worker stopped"),
        }
        v.nav.set(Nav::Stay);
        *v.pending.borrow_mut() = None;
        v.loading.set(false);
        let changed = v.on_change.borrow().clone();
        if let Some(changed) = changed {
            changed();
        }
        glib::ControlFlow::Break
    });
}

fn go(v: &Rc<View>, path: PathBuf, nav: Nav) {
    v.nav.set(nav);
    *v.pending.borrow_mut() = Some(path.clone());
    load(v, path);
}

fn reload(v: &Rc<View>) {
    let pending = v.pending.borrow().clone();
    if let Some(path) = pending {
        return load(v, path);
    }
    let path = v.path.borrow().clone();
    go(v, path, Nav::Stay);
}

fn selected_trash(v: &View) -> Option<trash::Entry> {
    if v.loading.get() {
        return None;
    }
    let row = v.list.selected_row()?;
    v.trashed.borrow().get(row.index() as usize).cloned()
}

fn selected(v: &View) -> Option<PathBuf> {
    if v.loading.get() {
        return None;
    }
    let row = v.list.selected_row()?;
    v.rows
        .borrow()
        .get(row.index() as usize)
        .map(|i| i.path.clone())
}

// Run mutations off the UI thread. No shell interpolation or automatic overwrite.
// Both views reload: either may show the changed folder.
fn run_operation(
    v: &Rc<View>,
    other: &Rc<View>,
    done: String,
    work: impl FnOnce() -> Result<(), String> + Send + 'static,
) {
    let (tx, rx) = std::sync::mpsc::sync_channel(1);
    v.status.set_text("Working…");
    std::thread::spawn(move || {
        let _ = tx.send(work());
    });
    let (v, other) = (v.clone(), other.clone());
    glib::timeout_add_local(Duration::from_millis(50), move || {
        match rx.try_recv() {
            // After a failure too: part of it can be done.
            Ok(result) => {
                reload(&v);
                reload(&other);
                let v = v.clone();
                let done = result.err().unwrap_or_else(|| done.clone());
                // Shown after the reload's item count.
                glib::timeout_add_local_once(Duration::from_millis(400), move || {
                    v.status.set_text(&done);
                });
            }
            Err(TryRecvError::Empty) => return glib::ControlFlow::Continue,
            Err(_) => v.status.set_text("Operation worker stopped"),
        }
        glib::ControlFlow::Break
    });
}

fn make_view(home: &Path) -> Rc<View> {
    let list = gtk::ListBox::new();
    // One click selects, two open: picking a file to copy must not open it.
    list.set_activate_on_single_click(false);
    let status = gtk::Label::new(None);
    // A long error must not push the view out of the window.
    status.set_wrap(true);
    status.set_wrap_mode(gtk::pango::WrapMode::WordChar);
    status.set_xalign(0.0);
    status.add_css_class("dim-label");
    status.add_css_class("status");
    let scroll = gtk::ScrolledWindow::builder()
        .vexpand(true)
        .hexpand(true)
        .child(&list)
        .build();
    let frame = gtk::Box::new(gtk::Orientation::Vertical, 0);
    frame.add_css_class("view");
    frame.set_overflow(gtk::Overflow::Hidden);
    frame.append(&scroll);
    frame.append(&status);
    let v = Rc::new(View {
        path: RefCell::new(home.to_path_buf()),
        rows: RefCell::new(Vec::new()),
        trashed: RefCell::new(Vec::new()),
        generation: Cell::new(0),
        loading: Cell::new(false),
        nav: Cell::new(Nav::Stay),
        pending: RefCell::new(None),
        back: RefCell::new(Vec::new()),
        forward: RefCell::new(Vec::new()),
        query: RefCell::new(String::new()),
        hidden: Cell::new(false),
        summary: RefCell::new(String::new()),
        list,
        status,
        frame,
        on_change: RefCell::new(None),
    });
    let w = v.clone();
    v.list.connect_row_selected(move |_, row| {
        let text = row
            .and_then(|row| {
                if let Some(entry) = w.trashed.borrow().get(row.index() as usize) {
                    let size = if entry.is_dir {
                        "folder".to_string()
                    } else {
                        human_size(entry.size)
                    };
                    let from = entry.folder();
                    return Some(format!(
                        "{} ({size}), {}",
                        entry.name(),
                        from.map_or(
                            "original folder unknown: Restore puts it in Home".into(),
                            |f| { format!("from {f}") }
                        )
                    ));
                }
                let rows = w.rows.borrow();
                let item = rows.get(row.index() as usize)?;
                Some(if item.model.is_dir() {
                    format!("{} (folder)", item.model.name)
                } else {
                    format!("{}, {}", item.model.name, human_size(item.model.size))
                })
            })
            .unwrap_or_else(|| w.summary.borrow().clone());
        w.status.set_text(&text);
    });
    load(&v, home.to_path_buf());
    v
}

fn preview_text(v: &Rc<View>, path: PathBuf, parent: Option<gtk::Window>) {
    let (tx, rx) = std::sync::mpsc::sync_channel(1);
    std::thread::spawn(move || {
        let _ = tx.send(operations::text_preview(&path));
    });
    let v = v.clone();
    glib::timeout_add_local(Duration::from_millis(50), move || {
        match rx.try_recv() {
            Ok(Ok(text)) => {
                let view = gtk::TextView::new();
                view.set_editable(false);
                view.set_monospace(true);
                view.buffer().set_text(&text);
                let scroll = gtk::ScrolledWindow::builder().child(&view).build();
                let win = gtk::Window::builder()
                    .title("Text preview (first 64 KiB)")
                    .default_width(650)
                    .default_height(450)
                    .child(&scroll)
                    .build();
                win.set_transient_for(parent.as_ref());
                win.present();
            }
            Ok(Err(e)) => v.status.set_text(&format!("Preview: {e}")),
            Err(TryRecvError::Empty) => return glib::ControlFlow::Continue,
            Err(_) => v.status.set_text("Preview worker stopped"),
        }
        glib::ControlFlow::Break
    });
}

fn open_file(v: &Rc<View>, path: PathBuf, window: &gtk::ApplicationWindow) {
    // Inspect the file off the UI thread: stat and a 4 KB read can block on
    // slow network or FUSE mounts.
    let (tx, rx) = std::sync::mpsc::sync_channel(1);
    let probe = path.clone();
    std::thread::spawn(move || {
        let _ = tx.send(inspect(&probe));
    });
    let (v, window) = (v.clone(), window.clone());
    v.status.set_text("Opening…");
    // Navigating away while the file is inspected drops the result.
    let generation = v.generation.get();
    glib::timeout_add_local(Duration::from_millis(30), move || match rx.try_recv() {
        _ if v.generation.get() != generation => glib::ControlFlow::Break,
        Ok(found) => {
            open_inspected(&v, path.clone(), &window, found);
            glib::ControlFlow::Break
        }
        Err(std::sync::mpsc::TryRecvError::Empty) => glib::ControlFlow::Continue,
        Err(_) => glib::ControlFlow::Break,
    });
}

enum Found {
    Missing,
    Special,
    File { kind: String, program: bool },
}

fn inspect(path: &Path) -> Found {
    let Ok(meta) = std::fs::metadata(path) else {
        return Found::Missing;
    };
    if !meta.is_file() {
        return Found::Special;
    }
    // Guess from the name and the first bytes, so a program renamed to
    // something.pdf is still recognised as a program.
    let mut head = Vec::new();
    if let Ok(f) = std::fs::File::open(path) {
        use std::io::Read;
        let _ = f.take(4096).read_to_end(&mut head);
    }
    let (kind, _) = gio::content_type_guess(Some(path), Some(&head[..]));
    let (by_data, _) = gio::content_type_guess(None::<&Path>, Some(&head[..]));
    // GIO calls every text type "can be executable", so the data-only guess
    // only counts when it is a real binary program format, not text.
    let binary_program = gio::content_type_can_be_executable(&by_data)
        && !gio::content_type_is_a(&by_data, "text/plain");
    // Text (scripts included) opens in the read-only preview unless its
    // bytes are really a binary program.
    let program = if gio::content_type_is_a(&kind, "text/plain") {
        binary_program
    } else {
        meta.permissions().mode() & 0o111 != 0
            || kind == "application/x-desktop"
            || gio::content_type_can_be_executable(&kind)
            || binary_program
    };
    let kind = kind.to_string();
    Found::File { kind, program }
}

// Text opens in Box's own read-only preview; other files in their default app,
// as in Dolphin. Box never starts programs or .desktop launchers.
fn open_inspected(v: &Rc<View>, path: PathBuf, window: &gtk::ApplicationWindow, found: Found) {
    let name = display_name(path.file_name().unwrap_or_default()).into_owned();
    match found {
        Found::Missing => v.status.set_text("This file is no longer there"),
        Found::Special => v.status.set_text("Special or unavailable file"),
        Found::File { program: true, .. } => v.status.set_text(&format!(
            "{name} is a program. File Explorer doesn't start programs; use Dolphin or a terminal."
        )),
        Found::File { kind, .. } if gio::content_type_is_a(&kind, "text/plain") => {
            v.status.set_text("");
            preview_text(v, path, Some(window.clone().upcast()));
        }
        Found::File { .. } => {
            let context = gtk::prelude::WidgetExt::display(window).app_launch_context();
            match gio::AppInfo::launch_default_for_uri(
                &gio::File::for_path(&path).uri(),
                Some(&context),
            ) {
                Ok(()) => v.status.set_text(&format!("Opening {name}…")),
                Err(e) => v.status.set_text(&format!("Cannot open {name}: {e}")),
            }
        }
    }
}

fn place_row(names: &[&str], label: &str) -> gtk::Box {
    let row = gtk::Box::new(gtk::Orientation::Horizontal, 10);
    let image = icon(names);
    image.set_pixel_size(22);
    let text = gtk::Label::new(Some(label));
    text.set_xalign(0.0);
    text.set_hexpand(true);
    text.set_ellipsize(gtk::pango::EllipsizeMode::End);
    text.set_tooltip_text(Some(label));
    row.append(&image);
    row.append(&text);
    row
}

type Places = Rc<RefCell<Vec<Option<Place>>>>;

// Drive scans (lsblk) run off the UI thread, at most one at a time, with
// bursts of plug/mount events folded into one scan.
#[derive(Default)]
struct DriveScan {
    scheduled: Cell<bool>,
    running: Cell<bool>,
    again: Cell<bool>,
}

fn rescan(list: &gtk::ListBox, places: &Places, home: &Path, scan: &Rc<DriveScan>) {
    if scan.scheduled.replace(true) {
        return;
    }
    let (list, places, home, scan) = (
        list.clone(),
        places.clone(),
        home.to_path_buf(),
        scan.clone(),
    );
    glib::timeout_add_local_once(Duration::from_millis(200), move || {
        scan.scheduled.set(false);
        if scan.running.replace(true) {
            scan.again.set(true);
            return;
        }
        let (tx, rx) = std::sync::mpsc::sync_channel(1);
        std::thread::spawn(move || {
            let _ = tx.send(drives::unmounted());
        });
        glib::timeout_add_local(Duration::from_millis(50), move || {
            let found = match rx.try_recv() {
                Err(TryRecvError::Empty) => return glib::ControlFlow::Continue,
                Ok(found) => found,
                Err(TryRecvError::Disconnected) => Vec::new(),
            };
            fill_places(&list, &places, &home, &found);
            scan.running.set(false);
            if scan.again.replace(false) {
                rescan(&list, &places, &home, &scan);
            }
            glib::ControlFlow::Break
        });
    });
}

fn fill_places(
    list: &gtk::ListBox,
    places: &RefCell<Vec<Option<Place>>>,
    home: &Path,
    unmounted: &[drives::Drive],
) {
    while let Some(child) = list.first_child() {
        list.remove(&child);
    }
    let mut entries: Vec<Option<Place>> = Vec::new();
    let header = |text: &str, entries: &mut Vec<Option<Place>>| {
        let label = gtk::Label::new(Some(text));
        label.set_xalign(0.0);
        label.add_css_class("place-header");
        list.append(&label);
        if let Some(row) = list.last_child().and_downcast::<gtk::ListBoxRow>() {
            row.set_selectable(false);
            row.set_activatable(false);
        }
        entries.push(None);
    };
    header("Places", &mut entries);
    list.append(&place_row(
        &["user-home-symbolic", "folder-symbolic"],
        "Home",
    ));
    entries.push(Some(Place::Dir(home.to_path_buf())));
    for (dir, label, names) in [
        (
            glib::UserDirectory::Desktop,
            "Desktop",
            "user-desktop-symbolic",
        ),
        (
            glib::UserDirectory::Documents,
            "Documents",
            "folder-documents-symbolic",
        ),
        (
            glib::UserDirectory::Downloads,
            "Downloads",
            "folder-download-symbolic",
        ),
        (glib::UserDirectory::Music, "Music", "folder-music-symbolic"),
        (
            glib::UserDirectory::Pictures,
            "Pictures",
            "folder-pictures-symbolic",
        ),
        (
            glib::UserDirectory::Videos,
            "Videos",
            "folder-videos-symbolic",
        ),
    ] {
        if let Some(path) = glib::user_special_dir(dir).filter(|p| p.is_dir() && p != home) {
            list.append(&place_row(&[names, "folder-symbolic"], label));
            entries.push(Some(Place::Dir(path)));
        }
    }
    list.append(&place_row(&["user-trash-symbolic"], "Trash"));
    entries.push(Some(Place::Trash));
    header("Devices", &mut entries);
    list.append(&place_row(
        &["drive-harddisk-symbolic", "folder-symbolic"],
        "Computer",
    ));
    entries.push(Some(Place::Dir(PathBuf::from("/"))));
    let mut drives: Vec<PathBuf> = std::fs::read_dir(media_dir())
        .map(|dir| {
            dir.filter_map(|e| e.ok().map(|e| e.path()))
                .filter(|p| p.is_dir())
                .collect()
        })
        .unwrap_or_default();
    drives.sort();
    for path in drives {
        let name = display_name(path.file_name().unwrap_or_default()).into_owned();
        list.append(&place_row(
            &["drive-removable-media-symbolic", "drive-harddisk-symbolic"],
            &name,
        ));
        entries.push(Some(Place::Dir(path)));
    }
    for drive in unmounted {
        list.append(&place_row(
            if drive.removable {
                &["drive-removable-media-symbolic", "drive-harddisk-symbolic"]
            } else {
                &["drive-harddisk-symbolic", "folder-symbolic"]
            },
            &drive.name,
        ));
        if let Some(row) = list.last_child().and_downcast::<gtk::ListBoxRow>() {
            row.set_tooltip_text(Some(&format!(
                "{} (not mounted yet; opens on click)",
                drive.device
            )));
        }
        entries.push(Some(Place::Unmounted(drive.device.clone())));
    }
    *places.borrow_mut() = entries;
}

fn media_dir() -> PathBuf {
    Path::new("/run/media").join(glib::user_name())
}

fn add_shortcut(controller: &gtk::ShortcutController, accel: &str, action: &Action) {
    let action = action.clone();
    controller.add_shortcut(gtk::Shortcut::new(
        gtk::ShortcutTrigger::parse_string(accel),
        Some(gtk::CallbackAction::new(move |_, _| {
            action();
            glib::Propagation::Stop
        })),
    ));
}

fn build(app: &gtk::Application, home: &Path) {
    let views = [make_view(home), make_view(home)];
    let active = Rc::new(Cell::new(0usize));
    // What Copy or Cut picked: (file, is a cut).
    let clipboard: Rc<RefCell<Option<(PathBuf, bool)>>> = Rc::default();

    // Header: navigation and view options. Keep the editable path in its
    // own content row so long paths never push Split/Hidden into the edges.
    let header = gtk::HeaderBar::new();
    let back = icon_button(&["go-previous-symbolic"], "Back (Alt+Left)");
    let forward = icon_button(&["go-next-symbolic"], "Forward (Alt+Right)");
    let up = icon_button(&["go-up-symbolic"], "Parent folder (Alt+Up)");
    let nav = gtk::Box::new(gtk::Orientation::Horizontal, 4);
    nav.append(&back);
    nav.append(&forward);
    nav.append(&up);
    header.pack_start(&nav);
    let location = gtk::Entry::new();
    location.set_hexpand(true);
    location.set_tooltip_text(Some("Type a folder and press Enter (Ctrl+L)"));
    location.add_css_class("location");
    location.set_width_chars(8);
    location.set_max_width_chars(48);
    let title = gtk::Label::new(Some("File Explorer"));
    title.set_ellipsize(gtk::pango::EllipsizeMode::End);
    title.set_max_width_chars(20);
    header.set_title_widget(Some(&title));
    let themes = gtk::DropDown::from_strings(&[
        "ReyOS", "Copper", "Crimson", "Forest", "Graphite", "Slate", "Violet",
    ]);
    themes.set_tooltip_text(Some("Accent color"));
    let appearance = gtk::MenuButton::new();
    appearance.set_child(Some(&icon(&[
        "color-fill-symbolic",
        "preferences-desktop-theme-symbolic",
        "applications-graphics-symbolic",
    ])));
    appearance.set_tooltip_text(Some("Appearance"));
    appearance.set_size_request(40, 40);
    let appearance_menu = gtk::Popover::new();
    let appearance_content = gtk::Box::new(gtk::Orientation::Vertical, 8);
    appearance_content.set_margin_top(12);
    appearance_content.set_margin_bottom(12);
    appearance_content.set_margin_start(12);
    appearance_content.set_margin_end(12);
    appearance_content.append(&gtk::Label::new(Some("Accent color")));
    appearance_content.append(&themes);
    appearance_menu.set_child(Some(&appearance_content));
    appearance.set_popover(Some(&appearance_menu));
    let split = gtk::ToggleButton::new();
    split.set_child(Some(&icon(&[
        "view-split-left-right-symbolic",
        "view-split-left-right",
        "view-dual-symbolic",
    ])));
    split.set_tooltip_text(Some("Split: show two folders (F3)"));
    split.set_size_request(40, 40);
    let hidden = gtk::ToggleButton::new();
    hidden.set_child(Some(&icon(&[
        "view-hidden-symbolic",
        "view-hidden",
        "view-reveal-symbolic",
    ])));
    hidden.set_tooltip_text(Some("Show hidden files (Ctrl+H)"));
    hidden.set_size_request(40, 40);
    header.pack_end(&appearance);
    header.pack_end(&split);
    header.pack_end(&hidden);
    let preview = gtk::ToggleButton::new();
    preview.set_child(Some(&icon(&[
        "view-preview-symbolic",
        "document-preview-symbolic",
        "view-right-pane-symbolic",
    ])));
    preview.set_tooltip_text(Some("Preview the selected file (Space)"));
    preview.set_size_request(40, 40);
    header.pack_end(&preview);

    // Toolbar over the folder view.
    let copy_b = icon_button(&["edit-copy-symbolic"], "Copy (Ctrl+C)");
    let cut_b = icon_button(&["edit-cut-symbolic"], "Cut (Ctrl+X)");
    let paste_b = icon_button(&["edit-paste-symbolic"], "Paste here (Ctrl+V)");
    let rename_b = icon_button(
        &["edit-rename-symbolic", "document-edit-symbolic"],
        "Rename (F2)",
    );
    let trash_b = icon_button(
        &["edit-delete-symbolic", "user-trash-symbolic"],
        "Move to Trash (Delete)",
    );
    let refresh_b = icon_button(&["view-refresh-symbolic"], "Refresh (F5)");
    let filter = gtk::SearchEntry::new();
    filter.set_placeholder_text(Some("Filter this folder"));
    filter.set_width_chars(12);
    let pathbar = gtk::Box::new(gtk::Orientation::Horizontal, 8);
    pathbar.add_css_class("pathbar");
    pathbar.append(&location);
    pathbar.append(&filter);
    let toolbar = gtk::Box::new(gtk::Orientation::Horizontal, 6);
    toolbar.add_css_class("toolbar");
    for b in [&copy_b, &cut_b, &paste_b] {
        toolbar.append(b);
    }
    let line = gtk::Separator::new(gtk::Orientation::Vertical);
    toolbar.append(&line);
    for b in [&rename_b, &trash_b] {
        toolbar.append(b);
    }
    // Instead of the buttons above while the Trash is shown.
    let restore_b = gtk::Button::with_label("Restore");
    restore_b.set_tooltip_text(Some("Put the selected item back where it was"));
    let empty_b = gtk::Button::with_label("Empty Trash…");
    empty_b.set_tooltip_text(Some("Delete everything in the Trash for good"));
    let drives_b = gtk::Button::with_label("Other drives…");
    drives_b.set_tooltip_text(Some(
        "Files deleted on USB sticks and other drives stay on them. Dolphin shows those.",
    ));
    for b in [&restore_b, &empty_b, &drives_b] {
        b.set_visible(false);
        toolbar.append(b);
    }
    toolbar.append(&gtk::Separator::new(gtk::Orientation::Vertical));
    toolbar.append(&refresh_b);

    // Folder views: the second one only in split mode.
    let pair = gtk::Paned::new(gtk::Orientation::Horizontal);
    pair.set_start_child(Some(&views[0].frame));
    pair.set_end_child(Some(&views[1].frame));
    let pane = pane::Pane::new();
    let body = gtk::Paned::new(gtk::Orientation::Horizontal);
    body.set_start_child(Some(&pair));
    body.set_end_child(Some(&pane.frame));
    body.set_resize_end_child(false);
    body.set_shrink_start_child(false);
    body.set_shrink_end_child(false);
    body.set_vexpand(true);
    body.add_css_class("views");
    pair.add_css_class("pair");
    views[1].frame.set_visible(false);
    let content = gtk::Box::new(gtk::Orientation::Vertical, 0);
    content.append(&pathbar);
    content.append(&toolbar);
    content.append(&body);

    // Places sidebar.
    let places_list = gtk::ListBox::new();
    places_list.add_css_class("places");
    let places: Places = Rc::default();
    let scan: Rc<DriveScan> = Rc::default();
    // Devices that are being mounted: a second click doesn't start another mount.
    let mounting: Rc<RefCell<std::collections::HashSet<String>>> = Rc::default();
    fill_places(&places_list, &places, home, &[]);
    rescan(&places_list, &places, home, &scan);
    let sidebar = gtk::ScrolledWindow::builder()
        .hscrollbar_policy(gtk::PolicyType::Never)
        .min_content_width(185)
        .child(&places_list)
        .build();
    sidebar.add_css_class("sidebar");
    let main = gtk::Paned::new(gtk::Orientation::Horizontal);
    main.set_start_child(Some(&sidebar));
    main.set_end_child(Some(&content));
    main.set_resize_start_child(false);
    main.set_shrink_start_child(false);
    // The window gets no narrower than its tools instead of cutting them off.
    main.set_shrink_end_child(false);
    pair.set_shrink_start_child(false);
    pair.set_shrink_end_child(false);
    main.set_position(260);

    let window = gtk::ApplicationWindow::builder()
        .application(app)
        .title("ReyOS File Explorer")
        .default_width(1150)
        .default_height(720)
        .child(&main)
        .build();
    window.set_titlebar(Some(&header));

    let cur: Rc<dyn Fn() -> Rc<View>> = {
        let (views, active) = (views.clone(), active.clone());
        Rc::new(move || views[active.get()].clone())
    };
    let other: Rc<dyn Fn() -> Rc<View>> = {
        let (views, active) = (views.clone(), active.clone());
        Rc::new(move || views[1 - active.get()].clone())
    };

    // Keeps the header and toolbar in step with the active view.
    let update: Action = {
        let (cur, clipboard, location) = (cur.clone(), clipboard.clone(), location.clone());
        let (back, forward, up, paste_b) =
            (back.clone(), forward.clone(), up.clone(), paste_b.clone());
        let (filter, window, pane) = (filter.clone(), window.clone(), pane.clone());
        let file_tools: Vec<gtk::Widget> = vec![
            copy_b.clone().upcast(),
            cut_b.clone().upcast(),
            paste_b.clone().upcast(),
            line.clone().upcast(),
            rename_b.clone().upcast(),
            trash_b.clone().upcast(),
        ];
        let trash_tools = [restore_b.clone(), empty_b.clone(), drives_b.clone()];
        Rc::new(move || {
            let v = cur();
            let path = v.path.borrow().clone();
            let in_trash = is_trash(&path);
            for tool in &file_tools {
                tool.set_visible(!in_trash);
            }
            for tool in &trash_tools {
                tool.set_visible(in_trash);
            }
            let some = !v.trashed.borrow().is_empty();
            trash_tools[0].set_sensitive(some);
            if !location.has_focus() {
                location.set_text(&path.to_string_lossy());
                // A long path shows its end: the folder you are in.
                location.set_position(-1);
            }
            back.set_sensitive(!v.back.borrow().is_empty());
            forward.set_sensitive(!v.forward.borrow().is_empty());
            up.set_sensitive(!in_trash && path.parent().is_some());
            paste_b.set_sensitive(clipboard.borrow().is_some());
            let query = v.query.borrow().clone();
            if filter.text() != query {
                filter.set_text(&query);
            }
            let name = match path.file_name() {
                _ if in_trash => "Trash".into(),
                Some(name) => display_name(name).into_owned(),
                None => "/".into(),
            };
            window.set_title(Some(&format!("{name} — ReyOS File Explorer")));
            pane.show(selected(&v).as_deref());
        })
    };
    for v in &views {
        *v.on_change.borrow_mut() = Some(update.clone());
    }

    let set_active: Rc<dyn Fn(usize)> = {
        let (views, active, split, update) =
            (views.clone(), active.clone(), split.clone(), update.clone());
        Rc::new(move |i: usize| {
            active.set(i);
            for (n, v) in views.iter().enumerate() {
                if split.is_active() && n == i {
                    v.frame.add_css_class("active");
                } else {
                    v.frame.remove_css_class("active");
                }
            }
            update();
        })
    };
    for (i, v) in views.iter().enumerate() {
        let click = gtk::GestureClick::new();
        click.set_propagation_phase(gtk::PropagationPhase::Capture);
        let s = set_active.clone();
        click.connect_pressed(move |_, _, _, _| s(i));
        v.frame.add_controller(click);
        let focus = gtk::EventControllerFocus::new();
        let s = set_active.clone();
        focus.connect_enter(move |_| s(i));
        v.frame.add_controller(focus);
        // The preview follows the selection of the active view.
        let (view, act, side) = (Rc::downgrade(v), active.clone(), pane.clone());
        v.list.connect_row_selected(move |_, _| {
            if let Some(view) = view.upgrade().filter(|_| act.get() == i) {
                side.show(selected(&view).as_deref());
            }
        });
        let keys = gtk::EventControllerKey::new();
        let toggle = preview.clone();
        keys.connect_key_pressed(move |_, key, _, held| {
            let plain = !held.intersects(
                gtk::gdk::ModifierType::CONTROL_MASK
                    | gtk::gdk::ModifierType::ALT_MASK
                    | gtk::gdk::ModifierType::SHIFT_MASK,
            );
            if plain
                && (key == gtk::gdk::Key::space
                    || key == gtk::gdk::Key::Escape && toggle.is_active())
            {
                toggle.set_active(!toggle.is_active());
                return glib::Propagation::Stop;
            }
            glib::Propagation::Proceed
        });
        v.list.add_controller(keys);
        let w = window.clone();
        let view = v.clone();
        v.list.connect_row_activated(move |_, row| {
            if view.loading.get() {
                return;
            }
            if let Some(entry) = view.trashed.borrow().get(row.index() as usize) {
                view.status
                    .set_text(&format!("Restore {} first to open it", entry.name()));
                return;
            }
            let picked = view
                .rows
                .borrow()
                .get(row.index() as usize)
                .map(|i| (i.path.clone(), i.model.is_dir()));
            match picked {
                Some((path, true)) => go(&view, path, Nav::Go),
                Some((path, false)) => open_file(&view, path, &w),
                None => {}
            }
        });
    }

    // Actions, shared by buttons and shortcuts.
    let back_act: Action = {
        let cur = cur.clone();
        Rc::new(move || {
            let v = cur();
            let target = v.back.borrow().last().cloned();
            if let Some(path) = target {
                go(&v, path, Nav::Back);
            }
        })
    };
    let forward_act: Action = {
        let cur = cur.clone();
        Rc::new(move || {
            let v = cur();
            let target = v.forward.borrow().last().cloned();
            if let Some(path) = target {
                go(&v, path, Nav::Forward);
            }
        })
    };
    let up_act: Action = {
        let cur = cur.clone();
        Rc::new(move || {
            let v = cur();
            let path = v.path.borrow().clone();
            let parent = path.parent().filter(|_| !is_trash(&path));
            if let Some(path) = parent.map(Path::to_path_buf) {
                go(&v, path, Nav::Go);
            }
        })
    };
    let refresh_act: Action = {
        let cur = cur.clone();
        Rc::new(move || reload(&cur()))
    };
    let pick = |cut: bool| -> Action {
        let (cur, clipboard, update) = (cur.clone(), clipboard.clone(), update.clone());
        Rc::new(move || {
            let v = cur();
            let Some(path) = selected(&v) else {
                v.status.set_text("Select a file first");
                return;
            };
            if std::fs::symlink_metadata(&path).is_ok_and(|m| m.is_dir()) {
                v.status
                    .set_text("Copying or moving folders isn't supported yet; files only");
                return;
            }
            let name = display_name(path.file_name().unwrap_or_default()).into_owned();
            *clipboard.borrow_mut() = Some((path, cut));
            let verb = if cut { "Cut" } else { "Copied" };
            v.status.set_text(&format!(
                "{verb} {name}. Open the folder you want and Paste (Ctrl+V)."
            ));
            update();
        })
    };
    let copy_act = pick(false);
    let cut_act = pick(true);
    let paste_act: Action = {
        let (cur, other, clipboard, update) = (
            cur.clone(),
            other.clone(),
            clipboard.clone(),
            update.clone(),
        );
        Rc::new(move || {
            let v = cur();
            let Some((src, cut)) = clipboard.borrow().clone() else {
                v.status
                    .set_text("Nothing to paste: Copy or Cut a file first");
                return;
            };
            if v.loading.get() {
                v.status.set_text("The folder is still loading; try again");
                return;
            }
            let Some(name) = src.file_name() else { return };
            let shown = display_name(name).into_owned();
            let dir = v.path.borrow().clone();
            let dst = dir.join(name);
            if std::fs::symlink_metadata(&dst).is_ok() {
                v.status.set_text(&format!(
                    "{shown} already exists here. Nothing was replaced."
                ));
                return;
            }
            if cut {
                let same_drive = match (std::fs::symlink_metadata(&src), std::fs::metadata(&dir)) {
                    (Ok(a), Ok(b)) => a.dev() == b.dev(),
                    _ => false,
                };
                if !same_drive {
                    v.status.set_text(
                        "Moving to another drive isn't supported yet: Copy, then Trash the original",
                    );
                    return;
                }
                // A cut file can be pasted once.
                *clipboard.borrow_mut() = None;
                update();
            }
            let verb = if cut { "Moved" } else { "Copied" };
            run_operation(&v, &other(), format!("{verb} {shown} here"), move || {
                operations::transfer(&src, &dst, cut)
            });
        })
    };
    let rename_act: Action = {
        let (cur, other, window) = (cur.clone(), other.clone(), window.clone());
        Rc::new(move || {
            let v = cur();
            let Some(src) = selected(&v) else {
                v.status.set_text("Select a file first");
                return;
            };
            let Some(parent) = src.parent().map(Path::to_path_buf) else {
                return;
            };
            let dialog = gtk::Dialog::builder().title("Rename").modal(true).build();
            dialog.set_transient_for(Some(&window));
            let entry = gtk::Entry::new();
            let old = display_name(src.file_name().unwrap_or_default()).into_owned();
            entry.set_text(&old);
            entry.set_activates_default(true);
            // Select the name without its extension, as Dolphin does.
            let stem = old.rfind('.').filter(|&i| i > 0).unwrap_or(old.len());
            entry.select_region(0, old[..stem].chars().count() as i32);
            entry.set_margin_top(12);
            entry.set_margin_bottom(12);
            entry.set_margin_start(12);
            entry.set_margin_end(12);
            entry.set_width_chars(40);
            dialog.content_area().append(&entry);
            dialog.add_button("Cancel", gtk::ResponseType::Cancel);
            dialog.add_button("Rename", gtk::ResponseType::Accept);
            dialog.set_default_response(gtk::ResponseType::Accept);
            let (v, other) = (v.clone(), other());
            dialog.connect_response(move |d, response| {
                // An unchanged name is a no-op; renaming it would also turn a
                // non-UTF-8 name into its escaped display form.
                if response == gtk::ResponseType::Accept && entry.text() != old {
                    match operations::child(&parent, entry.text().as_str()) {
                        Ok(dst) => {
                            let src = src.clone();
                            let done = format!("Renamed to {}", entry.text());
                            run_operation(&v, &other, done, move || {
                                operations::transfer(&src, &dst, true)
                            });
                        }
                        Err(e) => v.status.set_text(&e.to_string()),
                    }
                }
                d.close();
            });
            dialog.present();
        })
    };
    let trash_act: Action = {
        let (cur, other, window) = (cur.clone(), other.clone(), window.clone());
        Rc::new(move || {
            let v = cur();
            let Some(src) = selected(&v) else {
                v.status.set_text("Select a file first");
                return;
            };
            let name = display_name(src.file_name().unwrap_or_default()).into_owned();
            let dialog = gtk::Dialog::builder()
                .title("Move to Trash?")
                .modal(true)
                .build();
            dialog.set_transient_for(Some(&window));
            let label = gtk::Label::new(Some(&name));
            label.set_margin_top(12);
            label.set_margin_bottom(12);
            label.set_margin_start(12);
            label.set_margin_end(12);
            dialog.content_area().append(&label);
            dialog.add_button("Cancel", gtk::ResponseType::Cancel);
            dialog.add_button("Move to Trash", gtk::ResponseType::Accept);
            let (v, other) = (v.clone(), other());
            dialog.connect_response(move |d, response| {
                if response == gtk::ResponseType::Accept {
                    let src = src.clone();
                    let done = format!("Moved {name} to the Trash");
                    run_operation(&v, &other, done, move || operations::trash(&src));
                }
                d.close();
            });
            dialog.present();
        })
    };
    // The shortcuts of the file tools do nothing to the Trash.
    let files_only = |action: Action| -> Action {
        let cur = cur.clone();
        Rc::new(move || {
            let v = cur();
            if is_trash(&v.path.borrow()) {
                v.status
                    .set_text("In the Trash you can Restore an item or Empty the Trash");
                return;
            }
            action();
        })
    };
    let copy_act = files_only(copy_act);
    let cut_act = files_only(cut_act);
    let paste_act = files_only(paste_act);
    let rename_act = files_only(rename_act);
    let trash_act = files_only(trash_act);
    let restore_act: Action = {
        let (cur, other, home) = (cur.clone(), other.clone(), home.to_path_buf());
        Rc::new(move || {
            let v = cur();
            let Some(entry) = selected_trash(&v) else {
                v.status.set_text("Select an item first");
                return;
            };
            let folder = entry.folder().unwrap_or_else(|| "Home".into());
            let done = format!("Restored {} to {folder}", entry.name());
            let home = home.clone();
            run_operation(&v, &other(), done, move || {
                trash::restore(&trash::home_trash(), &entry, &home).map(|_| ())
            });
        })
    };
    let empty_act: Action = {
        // One question at a time.
        let asking = Rc::new(Cell::new(false));
        let ask: Rc<dyn Fn(Rc<View>, Vec<trash::Entry>)> = {
            let (views, window, asking) = (views.clone(), window.clone(), asking.clone());
            Rc::new(move |v, entries| {
                let items = match entries.len() {
                    1 => "1 item".to_string(),
                    n => format!("{n} items"),
                };
                let hidden = if entries.iter().any(|e| !v.trashed.borrow().contains(e)) {
                    "\nThat includes items the list doesn't show now."
                } else {
                    ""
                };
                let dialog = gtk::Dialog::builder()
                    .title("Empty the Trash?")
                    .modal(true)
                    .build();
                dialog.set_transient_for(Some(&window));
                let label = gtk::Label::new(Some(&format!(
                    "{items} will be deleted for good. This can't be undone.{hidden}"
                )));
                label.set_margin_top(12);
                label.set_margin_bottom(12);
                label.set_margin_start(12);
                label.set_margin_end(12);
                dialog.content_area().append(&label);
                dialog.add_button("Cancel", gtk::ResponseType::Cancel);
                dialog.add_button("Delete for good", gtk::ResponseType::Accept);
                // Enter must not delete.
                dialog.set_default_response(gtk::ResponseType::Cancel);
                let other = views[usize::from(Rc::ptr_eq(&views[0], &v))].clone();
                let asking = asking.clone();
                dialog.connect_response(move |d, response| {
                    asking.set(false);
                    if response == gtk::ResponseType::Accept {
                        let entries = entries.clone();
                        let done = format!("Deleted {items} for good");
                        run_operation(&v, &other, done, move || {
                            trash::delete(&trash::home_trash(), &entries)
                        });
                    }
                    d.close();
                });
                dialog.present();
            })
        };
        let cur = cur.clone();
        Rc::new(move || {
            if asking.replace(true) {
                return;
            }
            let v = cur();
            // Everything, also what the filter or the row limit doesn't show. Exactly
            // these are deleted: something trashed while the question is open stays.
            let (tx, rx) = std::sync::mpsc::sync_channel(1);
            std::thread::spawn(move || {
                let _ = tx.send(trash::list(&trash::home_trash(), ""));
            });
            let (ask, asking) = (ask.clone(), asking.clone());
            glib::timeout_add_local(Duration::from_millis(30), move || {
                let found = rx.try_recv();
                if matches!(found, Err(TryRecvError::Empty)) {
                    return glib::ControlFlow::Continue;
                }
                match found {
                    Ok(Ok(entries)) if entries.is_empty() => {
                        v.status.set_text("The Trash is empty");
                    }
                    Ok(Ok(entries)) => {
                        ask(v.clone(), entries);
                        return glib::ControlFlow::Break;
                    }
                    Ok(Err(e)) => v.status.set_text(&format!("Cannot read the Trash: {e}")),
                    Err(_) => v.status.set_text("Trash worker stopped"),
                }
                asking.set(false);
                glib::ControlFlow::Break
            });
        })
    };
    let drives_act: Action = {
        let cur = cur.clone();
        Rc::new(move || {
            let text = operations::open_desktop_trash().err();
            cur()
                .status
                .set_text(&text.unwrap_or_else(|| "Opening Dolphin's Trash…".into()));
        })
    };
    let hidden_act: Action = {
        let hidden = hidden.clone();
        Rc::new(move || hidden.set_active(!hidden.is_active()))
    };
    let split_act: Action = {
        let split = split.clone();
        Rc::new(move || split.set_active(!split.is_active()))
    };
    let location_act: Action = {
        let location = location.clone();
        Rc::new(move || {
            location.grab_focus();
            location.select_region(0, -1);
        })
    };
    let filter_act: Action = {
        let filter = filter.clone();
        Rc::new(move || {
            filter.grab_focus();
        })
    };

    for (button, action) in [
        (&back, &back_act),
        (&forward, &forward_act),
        (&up, &up_act),
        (&refresh_b, &refresh_act),
        (&copy_b, &copy_act),
        (&cut_b, &cut_act),
        (&paste_b, &paste_act),
        (&rename_b, &rename_act),
        (&trash_b, &trash_act),
        (&restore_b, &restore_act),
        (&empty_b, &empty_act),
        (&drives_b, &drives_act),
    ] {
        let action = action.clone();
        button.connect_clicked(move |_| action());
    }
    // Entries get keys first, so Ctrl+C or Delete still edit text when typing.
    let keys = gtk::ShortcutController::new();
    for (accel, action) in [
        ("<Control>c", &copy_act),
        ("<Control>x", &cut_act),
        ("<Control>v", &paste_act),
        ("F2", &rename_act),
        ("Delete", &trash_act),
        ("<Alt>Left", &back_act),
        ("BackSpace", &back_act),
        ("<Alt>Right", &forward_act),
        ("<Alt>Up", &up_act),
        ("F5", &refresh_act),
        ("<Control>h", &hidden_act),
        ("F3", &split_act),
        ("<Control>l", &location_act),
        ("<Control>f", &filter_act),
    ] {
        add_shortcut(&keys, accel, action);
    }
    window.add_controller(keys);

    {
        let (cur, home) = (cur.clone(), home.to_path_buf());
        location.connect_activate(move |entry| {
            let text = entry.text().trim().to_string();
            let path = match text.strip_prefix('~') {
                Some(rest) => home.join(rest.trim_start_matches('/')),
                None => PathBuf::from(&text),
            };
            let v = cur();
            if is_trash(&path) || (path.is_absolute() && path.is_dir()) {
                go(&v, path, Nav::Go);
                v.list.grab_focus();
            } else {
                v.status.set_text(&format!(
                    "{text} is not a folder. Type a full path like /home"
                ));
            }
        });
    }
    {
        let cur = cur.clone();
        filter.connect_search_changed(move |f| {
            let v = cur();
            let text = f.text().to_string();
            if *v.query.borrow() != text {
                *v.query.borrow_mut() = text;
                reload(&v);
            }
        });
    }
    {
        let views = views.clone();
        hidden.connect_toggled(move |b| {
            for v in &views {
                v.hidden.set(b.is_active());
                reload(v);
            }
        });
    }
    {
        let (views, set_active, pair) = (views.clone(), set_active.clone(), pair.clone());
        split.connect_toggled(move |b| {
            if b.is_active() {
                // Like Dolphin: the new side starts in the same folder.
                let path = views[0].path.borrow().clone();
                go(&views[1], path, Nav::Go);
                views[1].frame.set_visible(true);
                pair.set_position(pair.width() / 2);
                set_active(1);
            } else {
                views[1].frame.set_visible(false);
                set_active(0);
            }
        });
    }
    {
        // The handler gets its list as an argument: capturing places_list (or
        // the window) here would make the list own a reference to itself.
        let (cur, places_c) = (cur.clone(), places.clone());
        let (home_c, scan_c, mounting_c) = (home.to_path_buf(), scan.clone(), mounting.clone());
        places_list.connect_row_activated(move |list_c, row| {
            let v = cur();
            let place = places_c
                .borrow()
                .get(row.index() as usize)
                .cloned()
                .flatten();
            match place {
                Some(Place::Dir(path)) => {
                    go(&v, path, Nav::Go);
                    v.list.grab_focus();
                }
                Some(Place::Trash) => {
                    go(&v, PathBuf::from(TRASH), Nav::Go);
                    v.list.grab_focus();
                }
                Some(Place::Unmounted(device)) => {
                    if !mounting_c.borrow_mut().insert(device.clone()) {
                        v.status.set_text("Already opening this drive…");
                        return;
                    }
                    v.status.set_text("Opening the drive…");
                    let (tx, rx) = std::sync::mpsc::sync_channel(1);
                    {
                        let device = device.clone();
                        std::thread::spawn(move || {
                            let _ = tx.send(drives::mount(&device));
                        });
                    }
                    let v = v.clone();
                    let (list, places, home, scan, mounting) = (
                        list_c.clone(),
                        places_c.clone(),
                        home_c.clone(),
                        scan_c.clone(),
                        mounting_c.clone(),
                    );
                    glib::timeout_add_local(Duration::from_millis(100), move || {
                        let result = rx.try_recv();
                        if matches!(result, Err(TryRecvError::Empty)) {
                            return glib::ControlFlow::Continue;
                        }
                        mounting.borrow_mut().remove(&device);
                        rescan(&list, &places, &home, &scan);
                        match result {
                            Ok(Ok(path)) => {
                                go(&v, PathBuf::from(path), Nav::Go);
                                v.list.grab_focus();
                            }
                            Ok(Err(e)) => v.status.set_text(&e),
                            Err(_) => v.status.set_text("Mount worker stopped"),
                        }
                        glib::ControlFlow::Break
                    });
                }
                _ => {}
            }
        });
    }

    {
        let (cur, pane, body) = (cur.clone(), pane.clone(), body.clone());
        preview.connect_toggled(move |b| {
            pane.frame.set_visible(b.is_active());
            if b.is_active() {
                body.set_position(body.width() * 55 / 100);
                pane.show(selected(&cur()).as_deref());
            } else {
                pane.clear();
            }
        });
    }
    {
        let (preview, cur) = (preview.clone(), cur.clone());
        pane.close.connect_clicked(move |_| {
            preview.set_active(false);
            cur().list.grab_focus();
        });
    }
    {
        let (cur, window, side) = (cur.clone(), window.clone(), Rc::downgrade(&pane));
        pane.open.connect_clicked(move |_| {
            if let Some(path) = side.upgrade().and_then(|p| p.path()) {
                let v = cur();
                if path.is_dir() {
                    go(&v, path, Nav::Go);
                } else {
                    open_file(&v, path, &window);
                }
            }
        });
    }

    // Colors follow the desktop theme, live.
    let provider = gtk::CssProvider::new();
    gtk::style_context_add_provider_for_display(
        &gtk::prelude::WidgetExt::display(&window),
        &provider,
        gtk::STYLE_PROVIDER_PRIORITY_APPLICATION,
    );
    let palette = Rc::new(RefCell::new(theme::Palette::load(home)));
    let apply: Rc<dyn Fn(u32)> = {
        let palette = palette.clone();
        Rc::new(move |index: u32| {
            let palette = palette.borrow();
            if let Some(settings) = gtk::Settings::default() {
                settings.set_gtk_application_prefer_dark_theme(palette.is_dark());
            }
            let accent = (index as usize).checked_sub(1).and_then(|i| {
                [
                    "#ad7041", "#b34556", "#387d58", "#555963", "#56758b", "#8262ad",
                ]
                .get(i)
                .copied()
            });
            provider.load_from_data(&palette.css(accent));
        })
    };
    apply(0);
    let a = apply.clone();
    themes.connect_selected_notify(move |t| a(t.selected()));
    // Looks and System Settings rewrite kdeglobals when the theme changes.
    let theme_monitor = gio::File::for_path(theme::Palette::path(home))
        .monitor_file(gio::FileMonitorFlags::WATCH_MOVES, gio::Cancellable::NONE)
        .ok();
    if let Some(monitor) = &theme_monitor {
        let pending = Rc::new(Cell::new(false));
        let (themes, home) = (themes.clone(), home.to_path_buf());
        monitor.connect_changed(move |_, _, _, _| {
            // One theme change writes the file several times: reload once.
            if pending.replace(true) {
                return;
            }
            let (pending, themes, home) = (pending.clone(), themes.clone(), home.clone());
            let (palette, apply) = (palette.clone(), apply.clone());
            glib::timeout_add_local_once(Duration::from_millis(300), move || {
                pending.set(false);
                *palette.borrow_mut() = theme::Palette::load(&home);
                apply(themes.selected());
            });
        });
    }
    // Drives appear and disappear in the sidebar as they are mounted.
    let drive_monitor = gio::File::for_path(media_dir())
        .monitor_directory(gio::FileMonitorFlags::WATCH_MOVES, gio::Cancellable::NONE)
        .ok();
    if let Some(monitor) = &drive_monitor {
        let (list, places, home, scan) = (
            places_list.clone(),
            places.clone(),
            home.to_path_buf(),
            scan.clone(),
        );
        monitor.connect_changed(move |_, _, _, _| rescan(&list, &places, &home, &scan));
    }
    // Drives plugged in or removed (mounted or not) change /dev/disk/by-uuid.
    let plug_monitor = gio::File::for_path("/dev/disk/by-uuid")
        .monitor_directory(gio::FileMonitorFlags::WATCH_MOVES, gio::Cancellable::NONE)
        .ok();
    if let Some(monitor) = &plug_monitor {
        let (list, places, home, scan) = (
            places_list.clone(),
            places.clone(),
            home.to_path_buf(),
            scan.clone(),
        );
        monitor.connect_changed(move |_, _, _, _| rescan(&list, &places, &home, &scan));
    }
    // Monitors stop when dropped: keep them for the window's lifetime.
    window.connect_close_request(move |_| {
        let _ = (&theme_monitor, &drive_monitor, &plug_monitor);
        glib::Propagation::Proceed
    });

    set_active(0);
    window.present();
    views[0].list.grab_focus();
}

fn main() -> glib::ExitCode {
    let home = std::env::var_os("HOME")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("/"));
    let app = gtk::Application::builder()
        .application_id("com.reyos.FileExplorer")
        .flags(gio::ApplicationFlags::NON_UNIQUE)
        .build();
    app.connect_activate(move |app| build(app, &home));
    app.run()
}
