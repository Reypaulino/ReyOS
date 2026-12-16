#![forbid(unsafe_code)]
use gtk::{glib, prelude::*};
use std::{cell::RefCell, rc::Rc, time::Duration};
use image::DynamicImage;
use reyos_capture_preview::{screenshot, read_capture, save_new};

fn main() -> glib::ExitCode {
    let app = gtk::Application::builder().application_id("com.reyos.CapturePreview").build();
    app.connect_activate(|app| {
        let root = gtk::Box::new(gtk::Orientation::Vertical, 10);
        root.set_margin_top(16); root.set_margin_bottom(16);
        root.set_margin_start(16); root.set_margin_end(16);
        let toolbar = gtk::Box::new(gtk::Orientation::Horizontal, 8);
        let capture = gtk::Button::with_label("New screenshot");
        let copy = gtk::Button::with_label("Copy image");
        let save = gtk::Button::with_label("Save PNG");
        let path = gtk::Entry::new();
        path.set_placeholder_text(Some("Absolute destination path (.png)"));
        path.set_hexpand(true);
        copy.set_sensitive(false); save.set_sensitive(false);
        toolbar.append(&capture); toolbar.append(&copy); toolbar.append(&save);
        let picture = gtk::Picture::new();
        picture.set_can_shrink(true);
        picture.set_vexpand(true);
        let status = gtk::Label::new(Some("Choose a screenshot through the desktop permission dialog."));
        status.set_wrap(true);
        root.append(&toolbar); root.append(&path); root.append(&picture); root.append(&status);
        let window = gtk::ApplicationWindow::builder().application(app)
            .title("ReyOS Capture — Rust preview").default_width(900).default_height(600)
            .child(&root).build();
        let current: Rc<RefCell<Option<DynamicImage>>> = Rc::new(RefCell::new(None));
        let (win, pic, msg, data, cp, sv) = (window.clone(), picture.clone(), status.clone(), current.clone(), copy.clone(), save.clone());
        capture.connect_clicked(move |button| {
            button.set_sensitive(false);
            cp.set_sensitive(false); sv.set_sensitive(false);
            msg.set_text("Waiting for the desktop capture portal…");
            win.set_visible(false);
            let (tx, rx) = std::sync::mpsc::sync_channel(1);
            std::thread::spawn(move || {
                let result = async_std::task::block_on(screenshot()).and_then(|p| read_capture(&p));
                let _ = tx.send(result);
            });
            let (win,pic,msg,data,cp,sv,button) = (win.clone(),pic.clone(),msg.clone(),data.clone(),cp.clone(),sv.clone(),button.clone());
            glib::timeout_add_local(Duration::from_millis(60),move || {
                match rx.try_recv() {
                    Ok(Ok(img)) => {
                        let rgba = img.to_rgba8();
                        let (w,h) = rgba.dimensions();
                        let bytes = glib::Bytes::from_owned(rgba.into_raw());
                        let texture = gtk::gdk::MemoryTexture::new(w as i32,h as i32,gtk::gdk::MemoryFormat::R8g8b8a8,&bytes,w as usize*4);
                        pic.set_paintable(Some(&texture));
                        *data.borrow_mut() = Some(img);
                        msg.set_text("Screenshot ready. Copy or save to a new PNG file.");
                    }
                    Ok(Err(e)) => msg.set_text(&format!("Capture cancelled or failed: {e}")),
                    Err(std::sync::mpsc::TryRecvError::Empty) => return glib::ControlFlow::Continue,
                    Err(_) => msg.set_text("Capture worker stopped"),
                }
                let ready = data.borrow().is_some();
                cp.set_sensitive(ready); sv.set_sensitive(ready); button.set_sensitive(true);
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
        let data = current.clone(); let msg = status.clone();
        save.connect_clicked(move |_| {
            let destination = std::path::PathBuf::from(path.text().as_str());
            if !destination.is_absolute() || destination.extension().and_then(|s| s.to_str()) != Some("png") {
                msg.set_text("Enter an absolute path ending in .png"); return;
            }
            if let Some(img) = data.borrow().as_ref() {
                match save_new(img,&destination) {
                    Ok(()) => msg.set_text("Saved PNG"),
                    Err(e) => msg.set_text(&format!("Save failed: {e}")),
                }
            }
        });
        window.present();
    });
    app.run()
}
