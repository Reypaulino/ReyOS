//! The preview pane beside the folder view.
use crate::{human_size, icon_button};
use gtk::{gdk, glib, prelude::*};
use reyos_box_preview::{
    display_name,
    preview::{self, Content, Pixels, Preview},
};
use std::{
    cell::{Cell, RefCell},
    path::{Path, PathBuf},
    rc::Rc,
    sync::{
        Arc,
        atomic::{AtomicBool, AtomicUsize, Ordering},
        mpsc::TryRecvError,
    },
    time::{Duration, Instant},
};

/// A read from a disconnected network folder may never end, nor can it be ended.
/// After this long the next file no longer waits for it, up to this many reads.
const PATIENCE: Duration = Duration::from_secs(1);
const READS: usize = 4;

/// Counts a read for as long as its thread lives.
struct Reading(Arc<AtomicUsize>);
impl Reading {
    fn new(count: &Arc<AtomicUsize>) -> Self {
        count.fetch_add(1, Ordering::Relaxed);
        Self(count.clone())
    }
}
impl Drop for Reading {
    fn drop(&mut self) {
        self.0.fetch_sub(1, Ordering::Relaxed);
    }
}

const ZOOMS: [f64; 5] = [1.0, 1.5, 2.0, 3.0, 4.0];

pub struct Pane {
    pub frame: gtk::Box,
    pub open: gtk::Button,
    pub close: gtk::Button,
    name: gtk::Label,
    details: gtk::Label,
    stack: gtk::Stack,
    text: gtk::TextView,
    scroll: gtk::ScrolledWindow,
    picture: gtk::Picture,
    note: gtk::Label,
    tools: gtk::Box,
    pager: gtk::Box,
    previous: gtk::Button,
    next: gtk::Button,
    page_label: gtk::Label,
    path: RefCell<Option<PathBuf>>,
    page: Cell<u32>,
    zoom: Cell<usize>,
    // One file is read at a time; only the latest wish is kept.
    busy: Cell<bool>,
    wanted: RefCell<Option<(PathBuf, u32)>>,
    stop: RefCell<Arc<AtomicBool>>,
    reads: Arc<AtomicUsize>,
}

impl Pane {
    pub fn new() -> Rc<Self> {
        let label = |class: &str| {
            let label = gtk::Label::new(None);
            label.set_xalign(0.0);
            label.add_css_class(class);
            label
        };
        let name = label("preview-name");
        name.set_ellipsize(gtk::pango::EllipsizeMode::Middle);
        name.set_hexpand(true);
        let details = label("dim-label");
        details.set_wrap(true);
        let open = gtk::Button::with_label("Open");
        open.set_tooltip_text(Some("Open in its own app"));
        let close = icon_button(&["window-close-symbolic"], "Close the preview (Space)");
        let top = gtk::Box::new(gtk::Orientation::Horizontal, 6);
        top.append(&name);
        top.append(&open);
        top.append(&close);

        let text = gtk::TextView::new();
        text.set_editable(false);
        text.set_cursor_visible(false);
        text.set_monospace(true);
        text.set_wrap_mode(gtk::WrapMode::WordChar);
        let text_scroll = gtk::ScrolledWindow::builder().child(&text).build();
        let picture = gtk::Picture::new();
        picture.set_content_fit(gtk::ContentFit::ScaleDown);
        let scroll = gtk::ScrolledWindow::builder().child(&picture).build();
        let note = gtk::Label::new(None);
        note.set_wrap(true);
        note.set_justify(gtk::Justification::Center);
        note.set_max_width_chars(30);
        note.add_css_class("dim-label");
        let stack = gtk::Stack::new();
        stack.set_vexpand(true);
        stack.add_named(&note, Some("note"));
        stack.add_named(&text_scroll, Some("text"));
        stack.add_named(&scroll, Some("picture"));

        let previous = icon_button(&["go-previous-symbolic"], "Previous page");
        let next = icon_button(&["go-next-symbolic"], "Next page");
        let page_label = gtk::Label::new(None);
        let pager = gtk::Box::new(gtk::Orientation::Horizontal, 6);
        pager.append(&previous);
        pager.append(&page_label);
        pager.append(&next);
        let smaller = icon_button(&["zoom-out-symbolic"], "Smaller");
        let larger = icon_button(&["zoom-in-symbolic"], "Larger");
        let space = gtk::Box::new(gtk::Orientation::Horizontal, 0);
        space.set_hexpand(true);
        let tools = gtk::Box::new(gtk::Orientation::Horizontal, 6);
        tools.append(&pager);
        tools.append(&space);
        tools.append(&smaller);
        tools.append(&larger);

        let frame = gtk::Box::new(gtk::Orientation::Vertical, 8);
        frame.add_css_class("preview");
        frame.set_size_request(280, -1);
        frame.set_visible(false);
        frame.append(&top);
        frame.append(&details);
        frame.append(&stack);
        frame.append(&tools);

        let pane = Rc::new(Self {
            frame,
            open,
            close,
            name,
            details,
            stack,
            text,
            scroll,
            picture,
            note,
            tools,
            pager,
            previous,
            next,
            page_label,
            path: RefCell::default(),
            page: Cell::new(1),
            zoom: Cell::new(0),
            busy: Cell::new(false),
            wanted: RefCell::default(),
            stop: RefCell::default(),
            reads: Arc::default(),
        });
        // Weak: the pane owns these buttons.
        for (button, step) in [(&pane.previous, -1i64), (&pane.next, 1)] {
            let weak = Rc::downgrade(&pane);
            button.connect_clicked(move |_| {
                let Some(pane) = weak.upgrade() else { return };
                let path = pane.path.borrow().clone();
                if let Some(path) = path {
                    let page = (i64::from(pane.page.get()) + step).max(1) as u32;
                    pane.ask(path, page);
                }
            });
        }
        for (button, larger) in [(&smaller, false), (&larger, true)] {
            let weak = Rc::downgrade(&pane);
            button.connect_clicked(move |_| {
                let Some(pane) = weak.upgrade() else { return };
                let zoom = pane.zoom.get();
                pane.zoom.set(if larger {
                    (zoom + 1).min(ZOOMS.len() - 1)
                } else {
                    zoom.saturating_sub(1)
                });
                pane.apply_zoom();
            });
        }
        pane.say("");
        pane
    }

    pub fn path(&self) -> Option<PathBuf> {
        self.path.borrow().clone()
    }

    /// Show this file, or nothing. Does nothing while the pane is closed.
    pub fn show(self: &Rc<Self>, path: Option<&Path>) {
        if !self.frame.is_visible() || (path.is_some() && self.path.borrow().as_deref() == path) {
            return;
        }
        self.clear();
        let Some(path) = path else {
            self.say("Select a file to preview it");
            return;
        };
        let name = display_name(path.file_name().unwrap_or_default());
        self.name.set_text(&name);
        self.name.set_tooltip_text(Some(&name));
        self.open.set_sensitive(true);
        *self.path.borrow_mut() = Some(path.to_path_buf());
        self.say("Loading…");
        self.ask(path.to_path_buf(), 1);
    }

    /// Forgets the file, and ends reading it.
    pub fn clear(&self) {
        self.stop.borrow().store(true, Ordering::Relaxed);
        *self.wanted.borrow_mut() = None;
        *self.path.borrow_mut() = None;
        self.name.set_text("");
        self.name.set_tooltip_text(None);
        self.details.set_text("");
        self.text.buffer().set_text("");
        self.picture.set_paintable(gdk::Paintable::NONE);
        self.zoom.set(0);
        self.open.set_sensitive(false);
        self.say("");
    }

    fn say(&self, text: &str) {
        self.note.set_text(text);
        self.stack.set_visible_child_name("note");
        self.tools.set_visible(false);
    }

    fn ask(self: &Rc<Self>, path: PathBuf, page: u32) {
        self.stop.borrow().store(true, Ordering::Relaxed);
        *self.wanted.borrow_mut() = Some((path, page));
        if !self.busy.get() {
            self.start();
        }
    }

    fn start(self: &Rc<Self>) {
        let Some((path, page)) = self.wanted.borrow_mut().take() else {
            return;
        };
        self.busy.set(true);
        let stop = Arc::new(AtomicBool::new(false));
        *self.stop.borrow_mut() = stop.clone();
        let (tx, rx) = std::sync::mpsc::sync_channel(1);
        let (file, stopped) = (path.clone(), stop.clone());
        let reading = Reading::new(&self.reads);
        std::thread::spawn(move || {
            let result = preview::load(&file, page, &stopped);
            drop(reading);
            let _ = tx.send(result);
        });
        let pane = self.clone();
        let mut unwanted: Option<Instant> = None;
        glib::timeout_add_local(Duration::from_millis(30), move || {
            let result = match rx.try_recv() {
                Err(TryRecvError::Empty) => {
                    let stuck = stop.load(Ordering::Relaxed)
                        && unwanted.get_or_insert_with(Instant::now).elapsed() > PATIENCE
                        && pane.reads.load(Ordering::Relaxed) < READS;
                    if !stuck {
                        return glib::ControlFlow::Continue;
                    }
                    pane.busy.set(false);
                    pane.start();
                    return glib::ControlFlow::Break;
                }
                Ok(result) => result,
                // Never seen; a decoder that gave up must not leave "Loading…".
                Err(_) => Err("This file can't be shown.".into()),
            };
            pane.busy.set(false);
            // Meanwhile another file or page was chosen, or the pane closed.
            if !stop.load(Ordering::Relaxed) {
                match result {
                    Ok(preview) => pane.fill(preview),
                    Err(e) => pane.say(&e),
                }
            }
            pane.start();
            glib::ControlFlow::Break
        });
    }

    fn fill(&self, preview: Preview) {
        let mut details = vec![preview.kind];
        if let Some((width, height)) = preview.dimensions {
            details.push(format!("{width} × {height}"));
        }
        if preview.size > 0 {
            details.push(human_size(preview.size));
        }
        details.push(preview.modified);
        if matches!(preview.content, Content::Text { cut: true, .. }) {
            details.push("only the first 64 KB are shown".into());
        }
        self.details.set_text(&details.join(" · "));
        match preview.content {
            Content::Text { text, .. } => {
                // GTK's text ends at a NUL, and there is none in it.
                self.text.buffer().set_text(&text);
                self.stack.set_visible_child_name("text");
                self.tools.set_visible(false);
            }
            Content::Picture(pixels) => {
                self.pager.set_visible(false);
                self.draw(pixels);
            }
            Content::Page {
                pixels,
                page,
                pages,
            } => {
                self.page.set(page);
                self.pager.set_visible(pages > 1);
                self.page_label.set_text(&format!("{page} of {pages}"));
                self.previous.set_sensitive(page > 1);
                self.next.set_sensitive(page < pages);
                self.draw(pixels);
            }
            Content::Nothing(why) => self.say(&why),
        }
    }

    fn draw(&self, pixels: Pixels) {
        let texture = gdk::MemoryTexture::new(
            pixels.width as i32,
            pixels.height as i32,
            gdk::MemoryFormat::R8g8b8a8,
            &glib::Bytes::from_owned(pixels.rgba),
            pixels.width as usize * 4,
        );
        self.picture.set_paintable(Some(&texture));
        self.stack.set_visible_child_name("picture");
        self.tools.set_visible(true);
        self.scroll.vadjustment().set_value(0.0);
        self.apply_zoom();
    }

    // 1 fits the pane; more is that many times as wide as the pane, with scrolling.
    fn apply_zoom(&self) {
        let zoom = ZOOMS[self.zoom.get()];
        let Some(shown) = self.picture.paintable().filter(|_| zoom > 1.0) else {
            self.picture.set_content_fit(gtk::ContentFit::ScaleDown);
            self.picture.set_size_request(-1, -1);
            return;
        };
        let width = f64::from(self.stack.width().max(200)) * zoom;
        let height =
            width * f64::from(shown.intrinsic_height()) / f64::from(shown.intrinsic_width().max(1));
        self.picture.set_content_fit(gtk::ContentFit::Contain);
        self.picture.set_size_request(width as i32, height as i32);
    }
}
