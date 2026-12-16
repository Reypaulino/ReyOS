#![forbid(unsafe_code)]
use gtk::{gio, glib, prelude::*};
use std::{cell::{Cell, RefCell}, path::PathBuf, rc::Rc, time::Duration};
use reyos_box_preview::{listing, Item};

struct Pane {
    path: RefCell<PathBuf>,
    rows: RefCell<Vec<Item>>,
    generation: Cell<u64>,
    list: gtk::ListBox,
    location: gtk::Label,
    status: gtk::Label,
    search: gtk::SearchEntry,
    hidden: gtk::CheckButton,
}

fn load(p: &Rc<Pane>, path: PathBuf) {
    let generation = p.generation.get().wrapping_add(1);
    p.generation.set(generation);
    p.status.set_text("Loading…");
    let query = p.search.text().to_string();
    let hidden = p.hidden.is_active();
    let requested = path.clone();
    let (tx, rx) = std::sync::mpsc::sync_channel(1);
    std::thread::spawn(move || { let _ = tx.send(listing(&requested, hidden, &query)); });
    let p = p.clone();
    glib::timeout_add_local(Duration::from_millis(30), move || {
        if p.generation.get() != generation { return glib::ControlFlow::Break; }
        match rx.try_recv() {
            Ok(Ok(rows)) => {
                while let Some(child) = p.list.first_child() { p.list.remove(&child); }
                let total = rows.len();
                // Limit widgets in the preview; a production view must be virtualized.
                let shown: Vec<_> = rows.into_iter().take(2000).collect();
                for item in &shown {
                    let mark = if item.model.is_dir() { "📁" } else { "▤" };
                    let link = if item.model.link { " ↗" } else { "" };
                    let label = gtk::Label::new(Some(&format!("{mark}  {}{link}", item.model.name)));
                    label.set_xalign(0.0);
                    label.set_margin_top(5);
                    label.set_margin_bottom(5);
                    p.list.append(&label);
                }
                p.status.set_text(&format!("Showing {} of {total} items", shown.len()));
                *p.rows.borrow_mut() = shown;
                *p.path.borrow_mut() = path.clone();
                p.location.set_text(&path.to_string_lossy());
            }
            Ok(Err(e)) => p.status.set_text(&format!("Cannot open folder: {e}")),
            Err(std::sync::mpsc::TryRecvError::Empty) => return glib::ControlFlow::Continue,
            Err(_) => p.status.set_text("Listing worker stopped"),
        }
        glib::ControlFlow::Break
    });
}

fn make_pane(home: PathBuf) -> gtk::Box {
    let panel = gtk::Box::new(gtk::Orientation::Vertical, 8);
    panel.set_hexpand(true);
    let toolbar = gtk::Box::new(gtk::Orientation::Horizontal, 6);
    let up = gtk::Button::with_label("Up");
    let refresh = gtk::Button::with_label("Refresh");
    let location = gtk::Label::new(None);
    location.set_xalign(0.0);
    location.set_ellipsize(gtk::pango::EllipsizeMode::Middle);
    location.set_hexpand(true);
    toolbar.append(&up); toolbar.append(&refresh); toolbar.append(&location);
    let search = gtk::SearchEntry::new();
    let hidden = gtk::CheckButton::with_label("Show hidden files");
    let list = gtk::ListBox::new();
    let status = gtk::Label::new(None);
    let scroll = gtk::ScrolledWindow::builder().vexpand(true).hexpand(true).child(&list).build();
    panel.append(&toolbar); panel.append(&search); panel.append(&hidden); panel.append(&scroll); panel.append(&status);
    let p = Rc::new(Pane { path: RefCell::new(home.clone()), rows: RefCell::new(Vec::new()), generation: Cell::new(0), list, location, status, search, hidden });
    let q = p.clone();
    up.connect_clicked(move |_| { let path = q.path.borrow().parent().map(|x| x.to_path_buf()); if let Some(path) = path { load(&q, path); } });
    let q = p.clone();
    refresh.connect_clicked(move |_| { let path = q.path.borrow().clone(); load(&q, path); });
    let q = p.clone();
    p.search.connect_activate(move |_| { let path = q.path.borrow().clone(); load(&q, path); });
    let q = p.clone();
    p.hidden.connect_toggled(move |_| { let path = q.path.borrow().clone(); load(&q, path); });
    let q = p.clone();
    p.list.connect_row_activated(move |_, row| {
        let selected = q.rows.borrow().get(row.index() as usize).map(|i| (i.path.clone(), i.model.is_dir(), i.openable));
        if let Some((path, is_dir, openable)) = selected {
            if is_dir { load(&q, path); }
            else if openable { q.status.set_text("Read-only preview: file launching is disabled"); }
            else { q.status.set_text("Special or unavailable file"); }
        }
    });
    load(&p, home);
    panel
}

fn main() -> glib::ExitCode {
    let home = std::env::var_os("HOME").map(PathBuf::from).unwrap_or_else(|| PathBuf::from("/"));
    let app = gtk::Application::builder().application_id("com.reyos.BoxPreview").flags(gio::ApplicationFlags::NON_UNIQUE).build();
    app.connect_activate(move |app| {
        let layout = gtk::Paned::new(gtk::Orientation::Horizontal);
        layout.set_start_child(Some(&make_pane(home.clone())));
        layout.set_end_child(Some(&make_pane(home.clone())));
        layout.set_position(500);
        let window = gtk::ApplicationWindow::builder().application(app).title("ReyOS Box — Rust preview").default_width(1000).default_height(650).child(&layout).build();
        window.present();
    });
    app.run()
}
