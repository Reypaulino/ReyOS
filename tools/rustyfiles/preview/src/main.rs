#![forbid(unsafe_code)]
use gtk::{gio, glib, prelude::*};
use reyos_box_preview::{Item, display_name, listing, operations};
use std::{
    cell::{Cell, RefCell},
    path::PathBuf,
    rc::Rc,
    time::Duration,
};

struct Pane {
    path: RefCell<PathBuf>,
    rows: RefCell<Vec<Item>>,
    generation: Cell<u64>,
    // True until the latest load ends: path and rows still describe the old folder.
    loading: Cell<bool>,
    list: gtk::ListBox,
    location: gtk::Label,
    status: gtk::Label,
    search: gtk::SearchEntry,
    hidden: gtk::CheckButton,
}

fn load(p: &Rc<Pane>, path: PathBuf) {
    let generation = p.generation.get().wrapping_add(1);
    p.generation.set(generation);
    p.loading.set(true);
    p.status.set_text("Loading…");
    let query = p.search.text().to_string();
    let hidden = p.hidden.is_active();
    let requested = path.clone();
    let (tx, rx) = std::sync::mpsc::sync_channel(1);
    std::thread::spawn(move || {
        let _ = tx.send(listing(&requested, hidden, &query));
    });
    let p = p.clone();
    glib::timeout_add_local(Duration::from_millis(30), move || {
        if p.generation.get() != generation {
            return glib::ControlFlow::Break;
        }
        match rx.try_recv() {
            Ok(Ok(rows)) => {
                while let Some(child) = p.list.first_child() {
                    p.list.remove(&child);
                }
                let total = rows.len();
                // Limit widgets in the preview; a production view must be virtualized.
                let shown: Vec<_> = rows.into_iter().take(2000).collect();
                for item in &shown {
                    let mark = if item.model.is_dir() { "📁" } else { "▤" };
                    let link = if item.model.link { " ↗" } else { "" };
                    let label =
                        gtk::Label::new(Some(&format!("{mark}  {}{link}", item.model.name)));
                    label.set_xalign(0.0);
                    label.set_margin_top(5);
                    label.set_margin_bottom(5);
                    p.list.append(&label);
                }
                p.status
                    .set_text(&format!("Showing {} of {total} items", shown.len()));
                *p.rows.borrow_mut() = shown;
                *p.path.borrow_mut() = path.clone();
                p.location.set_text(&path.to_string_lossy());
            }
            Ok(Err(e)) => p.status.set_text(&format!(
                "Cannot open {}: {e}. Still showing the folder above.",
                path.display()
            )),
            Err(std::sync::mpsc::TryRecvError::Empty) => return glib::ControlFlow::Continue,
            Err(_) => p.status.set_text("Listing worker stopped"),
        }
        p.loading.set(false);
        glib::ControlFlow::Break
    });
}

fn selected(p: &Pane) -> Option<PathBuf> {
    if p.loading.get() {
        return None;
    }
    let row = p.list.selected_row()?;
    p.rows
        .borrow()
        .get(row.index() as usize)
        .map(|i| i.path.clone())
}

// Run mutations off the UI thread. No shell interpolation or automatic overwrite.
// Both panes reload: either may show the changed folder.
fn run_operation(
    p: &Rc<Pane>,
    other: &Rc<Pane>,
    work: impl FnOnce() -> Result<(), String> + Send + 'static,
) {
    let (tx, rx) = std::sync::mpsc::sync_channel(1);
    p.status.set_text("Working…");
    std::thread::spawn(move || {
        let _ = tx.send(work());
    });
    let (p, other) = (p.clone(), other.clone());
    glib::timeout_add_local(Duration::from_millis(50), move || {
        match rx.try_recv() {
            Ok(Ok(())) => {
                for pane in [&p, &other] {
                    let path = pane.path.borrow().clone();
                    load(pane, path);
                }
            }
            Ok(Err(e)) => p.status.set_text(&e),
            Err(std::sync::mpsc::TryRecvError::Empty) => return glib::ControlFlow::Continue,
            Err(_) => p.status.set_text("Operation worker stopped"),
        }
        glib::ControlFlow::Break
    });
}

fn make_pane(home: PathBuf) -> (gtk::Box, Rc<Pane>) {
    let panel = gtk::Box::new(gtk::Orientation::Vertical, 8);
    panel.set_hexpand(true);
    let toolbar = gtk::Box::new(gtk::Orientation::Horizontal, 6);
    let up = gtk::Button::with_label("Up");
    let refresh = gtk::Button::with_label("Refresh");
    let location = gtk::Label::new(None);
    location.set_xalign(0.0);
    location.set_ellipsize(gtk::pango::EllipsizeMode::Middle);
    location.set_hexpand(true);
    toolbar.append(&up);
    toolbar.append(&refresh);
    toolbar.append(&location);
    let address = gtk::Entry::new();
    address.set_placeholder_text(Some("Absolute folder path or mounted drive"));
    panel.append(&toolbar);
    panel.append(&address);
    let search = gtk::SearchEntry::new();
    let hidden = gtk::CheckButton::with_label("Show hidden files");
    let list = gtk::ListBox::new();
    let status = gtk::Label::new(None);
    // A long error must not push the pane out of the window.
    status.set_wrap(true);
    status.set_wrap_mode(gtk::pango::WrapMode::WordChar);
    let scroll = gtk::ScrolledWindow::builder()
        .vexpand(true)
        .hexpand(true)
        .child(&list)
        .build();
    panel.append(&search);
    panel.append(&hidden);
    panel.append(&scroll);
    panel.append(&status);
    let p = Rc::new(Pane {
        path: RefCell::new(home.clone()),
        rows: RefCell::new(Vec::new()),
        generation: Cell::new(0),
        loading: Cell::new(false),
        list,
        location,
        status,
        search,
        hidden,
    });
    let q = p.clone();
    address.connect_activate(move |entry| {
        let path = PathBuf::from(entry.text().as_str());
        if path.is_absolute() {
            // The label above always names the folder really shown.
            entry.set_text("");
            load(&q, path);
        } else {
            q.status.set_text("Enter an absolute local path");
        }
    });
    let q = p.clone();
    up.connect_clicked(move |_| {
        let path = q.path.borrow().parent().map(|x| x.to_path_buf());
        if let Some(path) = path {
            load(&q, path);
        }
    });
    let q = p.clone();
    refresh.connect_clicked(move |_| {
        let path = q.path.borrow().clone();
        load(&q, path);
    });
    let q = p.clone();
    p.search.connect_activate(move |_| {
        let path = q.path.borrow().clone();
        load(&q, path);
    });
    let q = p.clone();
    p.hidden.connect_toggled(move |_| {
        let path = q.path.borrow().clone();
        load(&q, path);
    });
    let q = p.clone();
    p.list.connect_row_activated(move |_, row| {
        if q.loading.get() {
            return;
        }
        let selected = q
            .rows
            .borrow()
            .get(row.index() as usize)
            .map(|i| (i.path.clone(), i.model.is_dir(), i.openable));
        if let Some((path, is_dir, openable)) = selected {
            if is_dir {
                load(&q, path);
            } else if openable {
                let (tx, rx) = std::sync::mpsc::sync_channel(1);
                std::thread::spawn(move || {
                    let _ = tx.send(operations::text_preview(&path));
                });
                let q = q.clone();
                glib::timeout_add_local(Duration::from_millis(50), move || {
                    match rx.try_recv() {
                        Ok(Ok(text)) => {
                            let view = gtk::TextView::new();
                            view.set_editable(false);
                            view.buffer().set_text(&text);
                            let scroll = gtk::ScrolledWindow::builder().child(&view).build();
                            let win = gtk::Window::builder()
                                .title("Text preview (first 64 KiB)")
                                .default_width(650)
                                .default_height(450)
                                .child(&scroll)
                                .build();
                            win.present();
                        }
                        Ok(Err(e)) => q.status.set_text(&format!("Preview: {e}")),
                        Err(std::sync::mpsc::TryRecvError::Empty) => {
                            return glib::ControlFlow::Continue;
                        }
                        Err(_) => q.status.set_text("Preview worker stopped"),
                    }
                    glib::ControlFlow::Break
                });
            } else {
                q.status.set_text("Special or unavailable file");
            }
        }
    });
    load(&p, home);
    (panel, p)
}

fn main() -> glib::ExitCode {
    let home = std::env::var_os("HOME")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("/"));
    let app = gtk::Application::builder()
        .application_id("com.reyos.BoxPreview")
        .flags(gio::ApplicationFlags::NON_UNIQUE)
        .build();
    app.connect_activate(move |app| {
        let layout = gtk::Paned::new(gtk::Orientation::Horizontal);
        let (left, lp) = make_pane(home.clone());
        let (right, rp) = make_pane(home.clone());
        layout.set_start_child(Some(&left));
        layout.set_end_child(Some(&right));
        let outer = gtk::Box::new(gtk::Orientation::Vertical, 6);
        let actions = gtk::Box::new(gtk::Orientation::Horizontal, 6);
        for (label, from, to, moving) in [
            ("Copy →", lp.clone(), rp.clone(), false),
            ("← Copy", rp.clone(), lp.clone(), false),
            ("Move →", lp.clone(), rp.clone(), true),
            ("← Move", rp.clone(), lp.clone(), true),
        ] {
            let b = gtk::Button::with_label(label);
            b.connect_clicked(move |_| {
if to.loading.get() { from.status.set_text("The other folder is still loading; try again"); return; }
                if let Some(src) = selected(&from) {
                    let Some(name) = src.file_name() else { return };
                    let dst = to.path.borrow().join(name);
                    run_operation(&from, &to, move || operations::transfer(&src, &dst, moving));
                }
            });
            actions.append(&b);
        }
        for (label, pane, other) in [("Rename left", lp.clone(), rp.clone()), ("Rename right", rp.clone(), lp.clone())] {
            let b = gtk::Button::with_label(label);
            b.connect_clicked(move |b| {
                let Some(src) = selected(&pane) else { return };
                let Some(parent) = src.parent().map(|p| p.to_path_buf()) else { return };
                let dialog = gtk::Dialog::builder().title("Rename selected file").modal(true).build();
                dialog.set_transient_for(b.root().and_downcast::<gtk::Window>().as_ref());
                let entry = gtk::Entry::new();
                dialog.content_area().append(&entry);
                dialog.add_button("Cancel", gtk::ResponseType::Cancel);
                dialog.add_button("Rename", gtk::ResponseType::Accept);
                let (pane, other) = (pane.clone(), other.clone());
                dialog.connect_response(move |d, response| {
                    if response == gtk::ResponseType::Accept {
                        match operations::child(&parent, entry.text().as_str()) {
                            Ok(dst) => { let src = src.clone(); run_operation(&pane, &other, move || operations::transfer(&src, &dst, true)); }
                            Err(e) => pane.status.set_text(&e.to_string()),
                        }
                    }
                    d.close();
                });
                dialog.present();
            });
            actions.append(&b);
        }
        for (label, pane, other) in [("Trash left", lp.clone(), rp.clone()), ("Trash right", rp.clone(), lp.clone())] {
            let b = gtk::Button::with_label(label);
            b.connect_clicked(move |b| {
                let Some(src) = selected(&pane) else { return };
                let dialog = gtk::Dialog::builder().title("Move selected item to Trash?").modal(true).build();
                dialog.set_transient_for(b.root().and_downcast::<gtk::Window>().as_ref());
                dialog.content_area().append(&gtk::Label::new(Some(&display_name(src.as_os_str()))));
                dialog.add_button("Cancel", gtk::ResponseType::Cancel);
                dialog.add_button("Trash", gtk::ResponseType::Accept);
                let (pane, other) = (pane.clone(), other.clone());
                dialog.connect_response(move |d, response| {
                    if response == gtk::ResponseType::Accept {
                        let src = src.clone();
                        run_operation(&pane, &other, move || operations::trash(&src));
                    }
                    d.close();
                });
                dialog.present();
            });
            actions.append(&b);
        }
        let restore = gtk::Button::with_label("Desktop Trash");
        let p = lp.clone();
        restore.connect_clicked(move |_| {
            if let Err(e) = operations::restore_trash() { p.status.set_text(&e); }
        });
        actions.append(&restore);
        outer.append(&actions);
        outer.append(&layout);
        layout.set_vexpand(true);
        let themes = gtk::DropDown::from_strings(&["Copper", "Crimson", "Forest", "Graphite", "Slate", "Violet"]);
        let provider = gtk::CssProvider::new();
        if let Some(display) = gtk::gdk::Display::default() {
            gtk::style_context_add_provider_for_display(&display, &provider, gtk::STYLE_PROVIDER_PRIORITY_APPLICATION);
        }
        let apply = move |index: u32| {
            let color = ["#ad7041","#b34556","#387d58","#555963","#56758b","#8262ad"].get(index as usize).copied().unwrap_or("#ad7041");
            provider.load_from_data(&format!("button {{ border-bottom: 2px solid {color}; }} row:selected {{ background-color: {color}; color: white; }}"));
        };
        apply(0);
        themes.connect_selected_notify(move |t| apply(t.selected()));
        outer.prepend(&themes);
        layout.set_position(500);
        let window = gtk::ApplicationWindow::builder().application(app).title("ReyOS Box — Rust preview").default_width(1000).default_height(650).child(&outer).build();
        window.present();
    });
    app.run()
}
