#![forbid(unsafe_code)]
use gtk::{glib, prelude::*};
use image::DynamicImage;
use reyos_capture_preview::{read_capture, save_new, screenshot};
use std::{cell::RefCell, rc::Rc, time::Duration};

fn show_image(pic: &gtk::Picture, img: &DynamicImage) {
    let rgba = img.to_rgba8();
    let (w, h) = rgba.dimensions();
    let bytes = glib::Bytes::from_owned(rgba.into_raw());
    let texture = gtk::gdk::MemoryTexture::new(
        w as i32,
        h as i32,
        gtk::gdk::MemoryFormat::R8g8b8a8,
        &bytes,
        w as usize * 4,
    );
    pic.set_paintable(Some(&texture));
}

fn main() -> glib::ExitCode {
    let args: Vec<_> = std::env::args().collect();
    if args.len() == 3 && args[1] == "--legacy-mode" {
        return match reyos_capture_preview::legacy_modes::launch(&args[2]) {
            Ok(()) => glib::ExitCode::SUCCESS,
            Err(e) => {
                eprintln!("{e}");
                glib::ExitCode::FAILURE
            }
        };
    }
    let app = gtk::Application::builder()
        .application_id("com.reyos.CapturePreview")
        .build();
    app.connect_activate(|app| {
        let root = gtk::Box::new(gtk::Orientation::Vertical, 10);
        root.set_margin_top(16);
        root.set_margin_bottom(16);
        root.set_margin_start(16);
        root.set_margin_end(16);
        let toolbar = gtk::Box::new(gtk::Orientation::Horizontal, 8);
        let capture = gtk::Button::with_label("New screenshot");
        let copy = gtk::Button::with_label("Copy image");
        let save = gtk::Button::with_label("Save PNG");
        let path = gtk::Entry::new();
        path.set_placeholder_text(Some("Absolute destination path (.png)"));
        path.set_hexpand(true);
        copy.set_sensitive(false);
        save.set_sensitive(false);
        toolbar.append(&capture);
        toolbar.append(&copy);
        toolbar.append(&save);
        let picture = gtk::Picture::new();
        picture.set_can_shrink(true);
        picture.set_vexpand(true);
        let status = gtk::Label::new(Some(
            "Choose a screenshot through the desktop permission dialog.",
        ));
        status.set_wrap(true);
        root.append(&toolbar);
        root.append(&path);
        root.append(&picture);
        root.append(&status);
        let window = gtk::ApplicationWindow::builder()
            .application(app)
            .title("ReyOS Capture — Rust preview")
            .default_width(900)
            .default_height(600)
            .child(&root)
            .build();
        let current: Rc<RefCell<Option<DynamicImage>>> = Rc::new(RefCell::new(None));
        let undo: Rc<RefCell<Option<DynamicImage>>> = Rc::new(RefCell::new(None));
        let edit_bar = gtk::Box::new(gtk::Orientation::Horizontal, 6);
        let mode = gtk::DropDown::from_strings(&[
            "Crop",
            "Black redact",
            "Rectangle",
            "Arrow",
            "Blur",
            "Text",
        ]);
        let coords = gtk::Entry::new();
        coords.set_placeholder_text(Some("x1,y1,x2,y2 (image pixels)"));
        coords.set_hexpand(true);
        let annotation = gtk::Entry::new();
        annotation.set_placeholder_text(Some("Text annotation"));
        edit_bar.append(&annotation);
        let apply = gtk::Button::with_label("Apply edit");
        let back = gtk::Button::with_label("Undo");
        edit_bar.append(&mode);
        edit_bar.append(&coords);
        edit_bar.append(&apply);
        edit_bar.append(&back);
        root.insert_child_after(&edit_bar, Some(&toolbar));
        let (d, u, p, m) = (
            current.clone(),
            undo.clone(),
            picture.clone(),
            status.clone(),
        );
        apply.connect_clicked(move |_| {
            let v: Result<Vec<u32>, _> =
                coords.text().split(',').map(|s| s.trim().parse()).collect();
            let Ok(v) = v else {
                m.set_text("Enter four pixel coordinates");
                return;
            };
            if v.len() != 4 {
                m.set_text("Enter four pixel coordinates");
                return;
            }
            let mut data = d.borrow_mut();
            let Some(img) = data.as_ref() else {
                return;
            };
            use reyos_capture_preview::edit::{Edit, apply};
            let kind = match mode.selected() {
                0 => Edit::Crop,
                1 => Edit::Redact,
                2 => Edit::Rectangle,
                4 => Edit::Blur,
                _ => Edit::Arrow,
            };
            let result = if mode.selected() == 5 {
                reyos_capture_preview::edit::text(img, (v[0], v[1]), annotation.text().as_str())
            } else {
                apply(img, kind, (v[0], v[1]), (v[2], v[3]))
            };
            match result {
                Ok(result) => {
                    show_image(&p, &result);
                    *u.borrow_mut() = data.replace(result);
                    m.set_text("Edit applied; export saves the edited image.");
                }
                Err(e) => m.set_text(&e.to_string()),
            }
        });
        let (d, u, p, m) = (
            current.clone(),
            undo.clone(),
            picture.clone(),
            status.clone(),
        );
        back.connect_clicked(move |_| {
            if let Some(img) = u.borrow_mut().take() {
                show_image(&p, &img);
                *d.borrow_mut() = Some(img);
                m.set_text("Edit undone");
            }
        });
        let themes = gtk::DropDown::from_strings(&[
            "Copper", "Crimson", "Forest", "Graphite", "Slate", "Violet",
        ]);
        let css = gtk::CssProvider::new();
        if let Some(display) = gtk::gdk::Display::default() {
            gtk::style_context_add_provider_for_display(
                &display,
                &css,
                gtk::STYLE_PROVIDER_PRIORITY_APPLICATION,
            );
        }
        let set_theme = move |i: u32| {
            let c = [
                "#ad7041", "#b34556", "#387d58", "#555963", "#56758b", "#8262ad",
            ]
            .get(i as usize)
            .copied()
            .unwrap_or("#ad7041");
            css.load_from_data(&format!("button {{ border-bottom: 2px solid {c}; }}"));
        };
        let cfg = glib::user_config_dir()
            .join("reyos-capture-preview")
            .join("theme");
        let saved = std::fs::read_to_string(&cfg)
            .ok()
            .and_then(|s| s.trim().parse::<u32>().ok())
            .filter(|i| *i < 6)
            .unwrap_or(0);
        themes.set_selected(saved);
        set_theme(saved);
        themes.connect_selected_notify(move |t| {
            set_theme(t.selected());
            if let Some(parent) = cfg.parent() {
                let _ = std::fs::create_dir_all(parent);
            }
            let _ = std::fs::write(&cfg, t.selected().to_string());
        });
        root.prepend(&themes);
        let shortcuts = gtk::EventControllerKey::new();
        let (cap, cp_button, save_button) = (capture.clone(), copy.clone(), save.clone());
        shortcuts.connect_key_pressed(move |_, key, _, mods| {
            if !mods.contains(gtk::gdk::ModifierType::CONTROL_MASK) {
                return glib::Propagation::Proceed;
            }
            let button = match key {
                gtk::gdk::Key::n => &cap,
                gtk::gdk::Key::c => &cp_button,
                gtk::gdk::Key::s => &save_button,
                _ => return glib::Propagation::Proceed,
            };
            if button.is_sensitive() {
                button.emit_clicked();
            }
            glib::Propagation::Stop
        });
        window.add_controller(shortcuts);
        let (win, pic, msg, data, cp, sv) = (
            window.clone(),
            picture.clone(),
            status.clone(),
            current.clone(),
            copy.clone(),
            save.clone(),
        );
        capture.connect_clicked(move |button| {
            edit_bar.set_sensitive(false);
            let editor = edit_bar.clone();
            let undo = undo.clone();
            button.set_sensitive(false);
            cp.set_sensitive(false);
            sv.set_sensitive(false);
            msg.set_text("Waiting for the desktop capture portal…");
            win.set_visible(false);
            let (tx, rx) = std::sync::mpsc::sync_channel(1);
            std::thread::spawn(move || {
                let result = async_std::task::block_on(screenshot())
                    .and_then(|p| Ok((read_capture(&p)?, p)));
                let _ = tx.send(result);
            });
            let (win, pic, msg, data, cp, sv, button) = (
                win.clone(),
                pic.clone(),
                msg.clone(),
                data.clone(),
                cp.clone(),
                sv.clone(),
                button.clone(),
            );
            glib::timeout_add_local(Duration::from_millis(60), move || {
                match rx.try_recv() {
                    Ok(Ok((img, original))) => {
                        let rgba = img.to_rgba8();
                        let (w, h) = rgba.dimensions();
                        let bytes = glib::Bytes::from_owned(rgba.into_raw());
                        let texture = gtk::gdk::MemoryTexture::new(
                            w as i32,
                            h as i32,
                            gtk::gdk::MemoryFormat::R8g8b8a8,
                            &bytes,
                            w as usize * 4,
                        );
                        pic.set_paintable(Some(&texture));
                        // Only a new screenshot replaces the old one; cancelling keeps it.
                        *data.borrow_mut() = Some(img);
                        undo.borrow_mut().take();
                        // The portal keeps its own file: redacting here doesn't change it.
                        msg.set_text(&format!(
                            "Screenshot ready. The unedited original stays in {}",
                            original.display()
                        ));
                    }
                    Ok(Err(e)) => msg.set_text(&format!("Capture cancelled or failed: {e}")),
                    Err(std::sync::mpsc::TryRecvError::Empty) => {
                        return glib::ControlFlow::Continue;
                    }
                    Err(_) => msg.set_text("Capture worker stopped"),
                }
                let ready = data.borrow().is_some();
                cp.set_sensitive(ready);
                sv.set_sensitive(ready);
                button.set_sensitive(true);
                editor.set_sensitive(ready);
                win.present();
                glib::ControlFlow::Break
            });
        });
        let pic = picture.clone();
        copy.connect_clicked(move |_| {
            if let Some(texture) = pic.paintable().and_downcast::<gtk::gdk::Texture>() {
                pic.clipboard().set_texture(&texture);
            }
        });
        let data = current.clone();
        let msg = status.clone();
        save.connect_clicked(move |_| {
            let destination = std::path::PathBuf::from(path.text().as_str());
            if !destination.is_absolute()
                || destination.extension().and_then(|s| s.to_str()) != Some("png")
            {
                msg.set_text("Enter an absolute path ending in .png");
                return;
            }
            if let Some(img) = data.borrow().as_ref() {
                match save_new(img, &destination) {
                    Ok(()) => msg.set_text("Saved PNG"),
                    Err(e) => msg.set_text(&format!("Save failed: {e}")),
                }
            }
        });
        let record_bar = gtk::Box::new(gtk::Orientation::Horizontal, 6);
        let source = gtk::DropDown::from_strings(&["Choose monitor/window", "Monitor", "Window"]);
        let microphone = gtk::CheckButton::with_label("Microphone");
        let hardware = gtk::CheckButton::with_label("Prefer hardware");
        let monitor = gtk::Entry::new();
        monitor.set_placeholder_text(Some("Optional system audio .monitor source"));
        monitor.set_hexpand(true);
        let output = gtk::Entry::new();
        output.set_placeholder_text(Some("Absolute .mkv destination"));
        output.set_hexpand(true);
        let start = gtk::Button::with_label("Start recording");
        let stop = gtk::Button::with_label("Stop");
        stop.set_sensitive(false);
        // Set when the window is closed during a recording: it closes once that has ended.
        let closing = Rc::new(std::cell::Cell::new(false));
        let active = Rc::new(RefCell::new(
            None::<std::sync::Arc<std::sync::atomic::AtomicBool>>,
        ));
        let rec_status = gtk::Label::new(Some("Recording idle; audio is off unless selected."));
        rec_status.set_wrap(true);
        record_bar.append(&source);
        record_bar.append(&microphone);
        record_bar.append(&hardware);
        record_bar.append(&monitor);
        record_bar.append(&output);
        record_bar.append(&start);
        record_bar.append(&stop);
        root.append(&record_bar);
        root.append(&rec_status);
        let a = active.clone();
        stop.connect_clicked(move |_| {
            if let Some(flag) = a.borrow().as_ref() {
                flag.store(true, std::sync::atomic::Ordering::Release);
            }
        });
        let (a, stop_button, msg, cap) = (
            active.clone(),
            stop.clone(),
            rec_status.clone(),
            capture.clone(),
        );
        let (closing_rec, win_rec) = (closing.clone(), window.downgrade());
        start.connect_clicked(move |button| {
            if a.borrow().is_some() {
                return;
            }
            let dest = std::path::PathBuf::from(output.text().as_str());
            if !dest.is_absolute() || dest.extension().and_then(|s| s.to_str()) != Some("mkv") {
                msg.set_text("Enter an absolute .mkv path");
                return;
            }
            use reyos_capture_preview::native_record::{Options, Source, record};
            let src = match source.selected() {
                1 => Source::Monitor,
                2 => Source::Window,
                _ => Source::Choose,
            };
            let mon = monitor.text().trim().to_owned();
            if !mon.is_empty() && !mon.ends_with(".monitor") {
                msg.set_text("Use an explicit .monitor source");
                return;
            }
            let options = Options {
                microphone: microphone.is_active(),
                monitor_source: (!mon.is_empty()).then_some(mon),
                prefer_hardware: hardware.is_active(),
            };
            let flag = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false));
            *a.borrow_mut() = Some(flag.clone());
            button.set_sensitive(false);
            stop_button.set_sensitive(true);
            cap.set_sensitive(false);
            msg.set_text("Waiting for desktop sharing consent…");
            let (tx, rx) = std::sync::mpsc::channel();
            let (done, finished) = std::sync::mpsc::sync_channel(1);
            std::thread::spawn(move || {
                let result = async_std::task::block_on(record(&dest, src, options, flag, tx));
                let _ = done.send(result);
            });
            let (a, b, s, m, c) = (
                a.clone(),
                button.clone(),
                stop_button.clone(),
                msg.clone(),
                cap.clone(),
            );
            let (closing, win) = (closing_rec.clone(), win_rec.clone());
            glib::timeout_add_local(Duration::from_millis(100), move || {
                for text in rx.try_iter() {
                    m.set_text(&text);
                }
                let mut ended_well = true;
                match finished.try_recv() {
                    Err(std::sync::mpsc::TryRecvError::Empty) => {
                        return glib::ControlFlow::Continue;
                    }
                    Ok(Ok(())) => m.set_text("Recording saved"),
                    Ok(Err(e)) => {
                        ended_well = e.to_string().starts_with("Recording cancelled");
                        m.set_text(&format!("Recording failed or cancelled: {e}"));
                    }
                    Err(_) => m.set_text("Recording worker stopped"),
                }
                a.borrow_mut().take();
                b.set_sensitive(true);
                s.set_sensitive(false);
                c.set_sensitive(true);
                // After a failure the window stays, so the message can be read.
                if closing.replace(false)
                    && ended_well
                    && let Some(win) = win.upgrade()
                {
                    win.close();
                }
                glib::ControlFlow::Break
            });
        });
        let a = active.clone();
        window.connect_close_request(move |_| {
            if let Some(flag) = a.borrow().as_ref() {
                flag.store(true, std::sync::atomic::Ordering::Release);
                closing.set(true);
                return glib::Propagation::Stop;
            }
            glib::Propagation::Proceed
        });
        let legacy = gtk::Box::new(gtk::Orientation::Horizontal, 6);
        for (label, mode) in [
            ("Entire desktop", "full"),
            ("Current monitor", "monitor"),
            ("Active window", "window"),
            ("Region", "region"),
            ("Under cursor", "cursor"),
            ("Record region (legacy)", "record-region"),
        ] {
            let b = gtk::Button::with_label(label);
            let msg = rec_status.clone();
            b.connect_clicked(move |_| {
                if let Err(e) = reyos_capture_preview::legacy_modes::launch(mode) {
                    msg.set_text(&format!("Compatibility mode failed: {e}"));
                }
            });
            legacy.append(&b);
        }
        root.append(&legacy);
        window.present();
    });
    app.run()
}
