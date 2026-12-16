#![forbid(unsafe_code)]
use gtk::{gio, glib, prelude::*};
use vte::prelude::*;

fn shell() -> std::path::PathBuf {
    // Never interpret SHELL as a command line.
    std::env::var_os("SHELL").map(std::path::PathBuf::from)
        .filter(|p| p.is_absolute() && p.is_file())
        .unwrap_or_else(|| "/bin/bash".into())
}

fn add_tab(book: &gtk::Notebook) {
    let terminal = vte::Terminal::new();
    terminal.set_scrollback_lines(10000);
    terminal.set_scroll_on_output(false);
    terminal.set_scroll_on_keystroke(true);
    terminal.set_audible_bell(false);
    let fg = gtk::gdk::RGBA::parse("#e6e2dd").unwrap();
    let bg = gtk::gdk::RGBA::parse("#171719").unwrap();
    terminal.set_colors(Some(&fg), Some(&bg), &[]);
    let scroll = gtk::ScrolledWindow::builder().hexpand(true).vexpand(true).child(&terminal).build();
    let title = gtk::Label::new(Some("Shell"));
    let tab = gtk::Box::new(gtk::Orientation::Horizontal, 6);
    let close = gtk::Button::with_label("×");
    tab.append(&title); tab.append(&close);
    let page = book.append_page(&scroll, Some(&tab));
    book.set_tab_reorderable(&scroll,true);
    book.set_current_page(Some(page));
    let weak_book = book.downgrade();
    let weak_scroll = scroll.downgrade();
    close.connect_clicked(move |_| {
        if let (Some(book),Some(scroll))=(weak_book.upgrade(),weak_scroll.upgrade()) {
            // No forced kill or silent tab closure: ask the shell to exit.
            if let Some(page)=book.page_num(&scroll) {book.set_current_page(Some(page));}
            if let Some(term)=scroll.child().and_downcast::<vte::Terminal>() {term.grab_focus();}
        }
    });
    let weak_book=book.downgrade();
    let weak_scroll=scroll.downgrade();
    terminal.connect_child_exited(move |_,_| {
        if let (Some(book),Some(scroll))=(weak_book.upgrade(),weak_scroll.upgrade()){
            if let Some(page)=book.page_num(&scroll){book.remove_page(Some(page));}
        }
    });
    let path=shell();
    let Some(shell)=path.to_str() else {terminal.feed(b"Shell path is not UTF-8\r\n");return;};
    let argv=[shell];
    terminal.spawn_async(vte::PtyFlags::DEFAULT,None,&argv,&[],glib::SpawnFlags::DEFAULT,||{},-1,gio::Cancellable::NONE,|term,result|{
        if let Err(e)=result {term.feed(format!("Shell launch failed: {e}\r\n").as_bytes());}
    });
    terminal.grab_focus();
}

fn main() -> glib::ExitCode {
    let app=gtk::Application::builder().application_id("com.reyos.TerminalPreview").flags(gio::ApplicationFlags::NON_UNIQUE).build();
    app.connect_activate(|app|{
        let root=gtk::Box::new(gtk::Orientation::Vertical,6);
        let bar=gtk::Box::new(gtk::Orientation::Horizontal,8);
        let add=gtk::Button::with_label("New tab");
        let copy=gtk::Button::with_label("Copy selection");
        let note=gtk::Label::new(Some("Type exit to close a shell safely."));
        bar.append(&add);bar.append(&copy);bar.append(&note);
        let book=gtk::Notebook::new();
        book.set_vexpand(true);root.append(&bar);root.append(&book);
        let window=gtk::ApplicationWindow::builder().application(app).title("ReyOS Terminal — Rust preview").default_width(950).default_height(580).child(&root).build();
        let b=book.clone();add.connect_clicked(move |_|add_tab(&b));
        let b=book.clone();copy.connect_clicked(move |_|{
            if let Some(term)=b.current_page().and_then(|p|b.nth_page(Some(p))).and_downcast::<gtk::ScrolledWindow>().and_then(|s|s.child()).and_downcast::<vte::Terminal>() {
                term.copy_clipboard_format(vte::Format::Text);
            }
        });
        // Closing the window with active shells requires explicit exit.
        let b=book.clone();window.connect_close_request(move |_|{
            if b.n_pages()>0 {glib::Propagation::Stop} else {glib::Propagation::Proceed}
        });
        add_tab(&book);window.present();
    });
    app.run()
}
