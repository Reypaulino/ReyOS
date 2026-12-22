#![forbid(unsafe_code)]
mod profile;
use gtk::{gio, glib, prelude::*};
use profile::{Profile, THEMES};
use std::{cell::RefCell, rc::Rc};
use vte::prelude::*;

// VTE refuses to search without MULTILINE.
const PCRE2_MULTILINE: u32 = 0x0000_0400;
const PCRE2_UTF: u32 = 0x0008_0000;

// VTE's own dark blue can't be read on these backgrounds.
const PALETTE: [&str; 16] = [
    "#2a2a2e", "#e05561", "#5fb573", "#d9a441", "#5c9ded", "#b98ae0", "#45b5b0", "#d0ccc6",
    "#6c6c74", "#ff7a85", "#82d493", "#f2c469", "#86b9ff", "#d3aaf5", "#6fd6d1", "#ffffff",
];

fn style(term: &vte::Terminal, p: &Profile, accent: Option<&str>) {
    let (_, bg, default_accent) = THEMES[p.theme.min(5)];
    let fg = gtk::gdk::RGBA::parse("#e6e2dd").unwrap();
    let bg = gtk::gdk::RGBA::parse(bg).unwrap();
    let cursor = gtk::gdk::RGBA::parse(accent.unwrap_or(default_accent)).unwrap_or(fg);
    let palette = PALETTE.map(|c| gtk::gdk::RGBA::parse(c).unwrap());
    term.set_colors(Some(&fg), Some(&bg), &palette.each_ref());
    term.set_color_cursor(Some(&cursor));
    term.set_scrollback_lines(p.scrollback as i64);
    term.set_font_scale(p.font_scale);
}
fn terminals(widget: &gtk::Widget) -> Vec<vte::Terminal> {
    if let Ok(t) = widget.clone().downcast::<vte::Terminal>() {
        return vec![t];
    }
    let mut result = Vec::new();
    let mut child = widget.first_child();
    while let Some(w) = child {
        result.extend(terminals(&w));
        child = w.next_sibling();
    }
    result
}
thread_local! {
    // Toolbar buttons and the search box take the focus, so the panes in use are
    // remembered, latest last. Each tab then has its own latest pane.
    static USED: RefCell<Vec<glib::WeakRef<vte::Terminal>>> = const { RefCell::new(Vec::new()) };
}
fn recent(list: &[vte::Terminal]) -> Option<vte::Terminal> {
    USED.with_borrow(|used| {
        let mut latest_first = used.iter().rev().filter_map(|t| t.upgrade());
        latest_first.find(|t| list.contains(t))
    })
}
fn active(book: &gtk::Notebook) -> Option<vte::Terminal> {
    let page = book.nth_page(book.current_page())?;
    let list = terminals(&page);
    list.iter()
        .find(|t| t.has_focus())
        .cloned()
        .or_else(|| recent(&list))
        .or_else(|| list.first().cloned())
}
// A tab is named after the pane last used in it.
fn name_tab(term: &vte::Terminal) {
    let Some(pane) = term.ancestor(gtk::Paned::static_type()) else {
        return;
    };
    let book = pane.ancestor(gtk::Notebook::static_type());
    let Some(book) = book.and_downcast::<gtk::Notebook>() else {
        return;
    };
    let list = terminals(&pane);
    let shown = recent(&list).or_else(|| list.first().cloned());
    let title = shown.and_then(|t| t.window_title()).unwrap_or_default();
    if let Some(label) = book.tab_label(&pane).and_downcast::<gtk::Label>() {
        label.set_text(&profile::tab_name(&title));
    }
}
fn make_terminal(p: &Profile, accent: Option<&str>) -> gtk::ScrolledWindow {
    let term = vte::Terminal::new();
    style(&term, p, accent);
    term.set_scroll_on_output(false);
    term.set_scroll_on_keystroke(true);
    term.set_audible_bell(false);
    let focus = gtk::EventControllerFocus::new();
    let weak = term.downgrade();
    focus.connect_enter(move |_| {
        USED.with_borrow_mut(|used| {
            used.retain(|t| t.upgrade().is_some() && *t != weak);
            used.push(weak.clone());
        });
        if let Some(term) = weak.upgrade() {
            name_tab(&term);
        }
    });
    term.add_controller(focus);
    term.connect_window_title_changed(name_tab);
    // VTE's own middle-click paste would skip the confirmation.
    let middle = gtk::GestureClick::builder()
        .button(gtk::gdk::BUTTON_MIDDLE)
        .propagation_phase(gtk::PropagationPhase::Capture)
        .build();
    middle.connect_pressed(|gesture, _, _, _| {
        gesture.set_state(gtk::EventSequenceState::Claimed);
        let Some(term) = gesture.widget().and_downcast::<vte::Terminal>() else {
            return;
        };
        let allowed = gtk::Settings::default().is_none_or(|s| s.is_gtk_enable_primary_paste());
        let window = term.root().and_downcast::<gtk::ApplicationWindow>();
        if let (true, Some(window)) = (allowed, window) {
            term.grab_focus();
            paste(&window, &term, &term.primary_clipboard());
        }
    });
    term.add_controller(middle);
    let scroll = gtk::ScrolledWindow::builder()
        .hexpand(true)
        .vexpand(true)
        .child(&term)
        .build();
    if let Some(shell) = p.shell.to_str() {
        let weak = term.downgrade();
        term.spawn_async(
            vte::PtyFlags::DEFAULT,
            None,
            &[shell],
            &[],
            glib::SpawnFlags::DEFAULT,
            || {},
            -1,
            gio::Cancellable::NONE,
            move |result| {
                if let (Err(e), Some(term)) = (result, weak.upgrade()) {
                    term.feed(format!("Shell launch failed: {e}\r\n").as_bytes());
                }
            },
        );
    } else {
        term.feed(b"Shell path is not UTF-8\r\n");
    }
    term.connect_child_exited(|t, _| {
        t.set_input_enabled(false);
        t.feed(b"\r\nShell exited. Close this tab.\r\n");
    });
    scroll
}
fn confirm(
    parent: &gtk::ApplicationWindow,
    title: &str,
    detail: &str,
    action: impl Fn() + 'static,
) {
    let dialog = gtk::MessageDialog::builder()
        .transient_for(parent)
        .modal(true)
        .text(title)
        .secondary_text(detail)
        .build();
    dialog.add_button("Cancel", gtk::ResponseType::Cancel);
    dialog.add_button("Continue", gtk::ResponseType::Accept);
    dialog.connect_response(move |d, r| {
        if r == gtk::ResponseType::Accept {
            action();
        }
        d.close();
    });
    dialog.present();
}
fn add_tab(book: &gtk::Notebook, p: &Profile, accent: Option<&str>) {
    let pane = gtk::Paned::new(gtk::Orientation::Horizontal);
    pane.set_start_child(Some(&make_terminal(p, accent)));
    let page = book.append_page(&pane, Some(&gtk::Label::new(Some(profile::TAB_NAME))));
    book.set_tab_reorderable(&pane, true);
    book.set_current_page(Some(page));
    if let Some(t) = active(book) {
        t.grab_focus();
    }
}
fn paste(window: &gtk::ApplicationWindow, term: &vte::Terminal, from: &gtk::gdk::Clipboard) {
    let weak = term.downgrade();
    let window = window.clone();
    from.read_text_async(gio::Cancellable::NONE, move |result| {
        let Ok(Some(text)) = result else {
            return;
        };
        let Some(term) = weak.upgrade() else {
            return;
        };
        if text.len() > 1024 * 1024 {
            return;
        }
        if profile::needs_paste_confirmation(&text) {
            let preview: String = text
                .chars()
                .take(500)
                .flat_map(|c| c.escape_default())
                .collect();
            confirm(
                &window,
                "Paste potentially executable text?",
                &preview,
                move || term.paste_text(&text),
            );
        } else {
            term.paste_text(&text);
        }
    });
}
fn main() -> glib::ExitCode {
    let app = gtk::Application::builder()
        .application_id("com.reyos.Terminal")
        .flags(gio::ApplicationFlags::NON_UNIQUE)
        .build();
    app.connect_activate(|app| {
        let config = glib::user_config_dir();
        let kde = std::fs::read_to_string(config.join("kdeglobals"))
            .ok()
            .and_then(|s| profile::accent_from_kde(&s));
        let p = Rc::new(RefCell::new(Profile::default()));
        let root = gtk::Box::new(gtk::Orientation::Vertical, 6);
        let bar = gtk::Box::new(gtk::Orientation::Horizontal, 6);
        let settings = gtk::Box::new(gtk::Orientation::Horizontal, 6);
        let add = gtk::Button::with_label("New tab");
        let split = gtk::Button::with_label("Split");
        let close = gtk::Button::with_label("Close tab");
        let copy = gtk::Button::with_label("Copy");
        let paste_button = gtk::Button::with_label("Paste");
        let zoom_in = gtk::Button::with_label("A+");
        let zoom_out = gtk::Button::with_label("A−");
        let search = gtk::SearchEntry::new();
        search.set_placeholder_text(Some("Find in terminal"));
        let next = gtk::Button::with_label("Next");
        let previous = gtk::Button::with_label("Previous");
        let themes = gtk::DropDown::from_strings(&[
            "Copper", "Crimson", "Forest", "Graphite", "Slate", "Violet",
        ]);
        let follow = gtk::CheckButton::with_label("Follow KDE accent");
        follow.set_active(true);
        let shell = gtk::Entry::new();
        shell.set_text(&p.borrow().shell.to_string_lossy());
        shell.set_hexpand(true);
        let scrollback = gtk::SpinButton::with_range(100., 100000., 100.);
        scrollback.set_value(10000.);
        let status = gtk::Label::new(Some("Ready"));
        status.set_wrap(true);
        for b in [
            &add,
            &split,
            &close,
            &copy,
            &paste_button,
            &zoom_in,
            &zoom_out,
            &previous,
            &next,
        ] {
            // Or Enter after clicking Paste would paste again instead of reaching the shell.
            b.set_focus_on_click(false);
            bar.append(b);
        }
        bar.append(&search);
        settings.append(&themes);
        settings.append(&follow);
        settings.append(&shell);
        settings.append(&scrollback);
        let book = gtk::Notebook::new();
        book.set_vexpand(true);
        // Tab names can be long; many tabs must not widen the window.
        book.set_scrollable(true);
        root.append(&bar);
        root.append(&settings);
        root.append(&book);
        root.append(&status);
        let window = gtk::ApplicationWindow::builder()
            .application(app)
            .title("ReyOS Terminal")
            .default_width(1100)
            .default_height(650)
            .child(&root)
            .build();
        let (b, pr, k, f) = (book.clone(), p.clone(), kde.clone(), follow.clone());
        add.connect_clicked(move |_| {
            add_tab(
                &b,
                &pr.borrow(),
                if f.is_active() { k.as_deref() } else { None },
            )
        });
        let (b, pr, k, f) = (book.clone(), p.clone(), kde.clone(), follow.clone());
        split.connect_clicked(move |_| {
            if let Some(pane) = b.nth_page(b.current_page()).and_downcast::<gtk::Paned>()
                && pane.end_child().is_none()
            {
                let made = make_terminal(
                    &pr.borrow(),
                    if f.is_active() { k.as_deref() } else { None },
                );
                pane.set_end_child(Some(&made));
                if let Some(t) = made.child() {
                    t.grab_focus();
                }
            }
        });
        let (b, w) = (book.clone(), window.clone());
        close.connect_clicked(move |_| {
            if let Some(page) = b.nth_page(b.current_page()) {
                let b = b.clone();
                confirm(
                    &w,
                    "Close terminal tab?",
                    "Running commands may be interrupted.",
                    move || {
                        if let Some(i) = b.page_num(&page) {
                            b.remove_page(Some(i));
                        }
                    },
                );
            }
        });
        let b = book.clone();
        copy.connect_clicked(move |_| {
            if let Some(t) = active(&b) {
                t.copy_clipboard_format(vte::Format::Text);
            }
        });
        let (b, w) = (book.clone(), window.clone());
        paste_button.connect_clicked(move |_| {
            if let Some(t) = active(&b) {
                paste(&w, &t, &t.clipboard());
            }
        });
        for (btn, delta) in [(&zoom_in, 0.1), (&zoom_out, -0.1)] {
            let (b, pr) = (book.clone(), p.clone());
            btn.connect_clicked(move |_| {
                let mut p = pr.borrow_mut();
                p.font_scale = (p.font_scale + delta).clamp(0.6, 2.5);
                if let Some(t) = active(&b) {
                    t.set_font_scale(p.font_scale);
                }
            });
        }
        for (btn, forward) in [(&next, true), (&previous, false)] {
            let (b, s, m) = (book.clone(), search.clone(), status.clone());
            btn.connect_clicked(move |_| {
                let Some(t) = active(&b) else {
                    return;
                };
                let query = s.text();
                if query.is_empty() || query.len() > 512 {
                    return;
                }
                let pattern = profile::regex_literal(&query);
                match vte::Regex::for_search(&pattern, PCRE2_MULTILINE | PCRE2_UTF) {
                    Ok(re) => {
                        t.search_set_regex(Some(&re), 0);
                        t.search_set_wrap_around(true);
                        let found = if forward {
                            t.search_find_next()
                        } else {
                            t.search_find_previous()
                        };
                        m.set_text(if found { "Match found" } else { "No match" });
                    }
                    Err(e) => m.set_text(&format!("Search: {e}")),
                }
            });
        }
        let (pr, m) = (p.clone(), status.clone());
        shell.connect_activate(move |e| {
            let path = std::path::PathBuf::from(e.text().as_str());
            if profile::valid_shell(&path) {
                pr.borrow_mut().shell = path;
                m.set_text("Shell changed for new tabs");
            } else {
                m.set_text("Invalid executable path");
            }
        });
        let (b, pr) = (book.clone(), p.clone());
        scrollback.connect_value_changed(move |s| {
            pr.borrow_mut().scrollback = s.value_as_int() as u32;
            for t in terminals(b.upcast_ref()) {
                t.set_scrollback_lines(s.value_as_int() as i64);
            }
        });
        let (b, pr, k, f) = (book.clone(), p.clone(), kde.clone(), follow.clone());
        themes.connect_selected_notify(move |t| {
            pr.borrow_mut().theme = t.selected() as usize;
            for term in terminals(b.upcast_ref()) {
                style(
                    &term,
                    &pr.borrow(),
                    if f.is_active() { k.as_deref() } else { None },
                );
            }
        });
        let (b, pr, k) = (book.clone(), p.clone(), kde.clone());
        follow.connect_toggled(move |f| {
            for term in terminals(b.upcast_ref()) {
                style(
                    &term,
                    &pr.borrow(),
                    if f.is_active() { k.as_deref() } else { None },
                );
            }
        });
        // GTK focuses a tab's first pane; go back to the one last used there.
        book.connect_switch_page(|_, page, _| {
            if let Some(t) = recent(&terminals(page)) {
                glib::idle_add_local_once(move || {
                    t.grab_focus();
                });
            }
        });
        let shortcuts = gtk::EventControllerKey::new();
        // Before the terminal, which would send Ctrl+Shift+C to the shell as Ctrl+C.
        shortcuts.set_propagation_phase(gtk::PropagationPhase::Capture);
        let (paste_book, paste_window) = (book.clone(), window.clone());
        shortcuts.connect_key_pressed(move |_, key, _, mods| {
            let required =
                gtk::gdk::ModifierType::CONTROL_MASK | gtk::gdk::ModifierType::SHIFT_MASK;
            let insert = matches!(key, gtk::gdk::Key::Insert | gtk::gdk::Key::KP_Insert);
            if insert && mods.contains(gtk::gdk::ModifierType::SHIFT_MASK) {
                // VTE pastes on these by itself, without the confirmation.
                let Some(t) = active(&paste_book).filter(|t| t.has_focus()) else {
                    return glib::Propagation::Proceed;
                };
                let from = if mods.contains(gtk::gdk::ModifierType::CONTROL_MASK) {
                    t.clipboard()
                } else {
                    t.primary_clipboard()
                };
                paste(&paste_window, &t, &from);
                return glib::Propagation::Stop;
            }
            if !mods.contains(required) {
                return glib::Propagation::Proceed;
            }
            let btn = match key.to_lower() {
                gtk::gdk::Key::t => &add,
                gtk::gdk::Key::w => &close,
                gtk::gdk::Key::c => &copy,
                gtk::gdk::Key::v => &paste_button,
                _ => return glib::Propagation::Proceed,
            };
            btn.emit_clicked();
            glib::Propagation::Stop
        });
        window.add_controller(shortcuts);
        let b = book.clone();
        window.connect_close_request(move |w| {
            if b.n_pages() == 0 {
                return glib::Propagation::Proceed;
            }
            let weak = w.downgrade();
            let b = b.clone();
            confirm(
                w,
                "Close all terminal tabs?",
                "Running commands may be interrupted.",
                move || {
                    while b.n_pages() > 0 {
                        b.remove_page(Some(0));
                    }
                    if let Some(w) = weak.upgrade() {
                        w.close();
                    }
                },
            );
            glib::Propagation::Stop
        });
        add_tab(&book, &p.borrow(), kde.as_deref());
        window.present();
    });
    app.run()
}
