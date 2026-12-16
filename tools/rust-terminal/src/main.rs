#![forbid(unsafe_code)]
mod profile;
use gtk::{gio, glib, prelude::*};
use vte::prelude::*;
use std::{cell::RefCell,rc::Rc};
use profile::{Profile,THEMES};

fn style(term:&vte::Terminal,p:&Profile,accent:Option<&str>){
    let (_,bg,default_accent)=THEMES[p.theme.min(5)];
    let fg=gtk::gdk::RGBA::parse("#e6e2dd").unwrap();
    let bg=gtk::gdk::RGBA::parse(bg).unwrap();
    let cursor=gtk::gdk::RGBA::parse(accent.unwrap_or(default_accent)).unwrap_or(fg);
    term.set_colors(Some(&fg),Some(&bg),&[]);
    term.set_color_cursor(Some(&cursor));
    term.set_scrollback_lines(p.scrollback as i64);
    term.set_font_scale(p.font_scale);
}
fn terminals(widget:&gtk::Widget)->Vec<vte::Terminal>{
    if let Ok(t)=widget.clone().downcast::<vte::Terminal>(){return vec![t];}
    let mut result=Vec::new();
    let mut child=widget.first_child();
    while let Some(w)=child{result.extend(terminals(&w));child=w.next_sibling();}
    result
}
fn active(book:&gtk::Notebook)->Option<vte::Terminal>{
    let page=book.nth_page(book.current_page())?;
    let list=terminals(&page);
    list.iter().find(|t|t.has_focus()).cloned().or_else(||list.first().cloned())
}
fn make_terminal(p:&Profile,accent:Option<&str>)->gtk::ScrolledWindow{
    let term=vte::Terminal::new();
    style(&term,p,accent);
    term.set_scroll_on_output(false);
    term.set_scroll_on_keystroke(true);
    term.set_audible_bell(false);
    let scroll=gtk::ScrolledWindow::builder().hexpand(true).vexpand(true).child(&term).build();
    if let Some(shell)=p.shell.to_str(){
        term.spawn_async(vte::PtyFlags::DEFAULT,None,&[shell],&[],glib::SpawnFlags::DEFAULT,||{},-1,gio::Cancellable::NONE,|term,result|{
            if let Err(e)=result{term.feed(format!("Shell launch failed: {e}\r\n").as_bytes());}
        });
    }else{term.feed(b"Shell path is not UTF-8\r\n");}
    term.connect_child_exited(|t,_|{t.set_input_enabled(false);t.feed(b"\r\nShell exited. Close this tab.\r\n");});
    scroll
}
fn confirm(parent:&gtk::ApplicationWindow,title:&str,detail:&str,action:impl Fn()+'static){
    let dialog=gtk::MessageDialog::builder().transient_for(parent).modal(true).text(title).secondary_text(detail).build();
    dialog.add_button("Cancel",gtk::ResponseType::Cancel);
    dialog.add_button("Continue",gtk::ResponseType::Accept);
    dialog.connect_response(move |d,r|{if r==gtk::ResponseType::Accept{action();}d.close();});
    dialog.present();
}
fn add_tab(book:&gtk::Notebook,p:&Profile,accent:Option<&str>){
    let pane=gtk::Paned::new(gtk::Orientation::Horizontal);
    pane.set_start_child(Some(&make_terminal(p,accent)));
    let page=book.append_page(&pane,Some(&gtk::Label::new(Some("Shell"))));
    book.set_tab_reorderable(&pane,true);book.set_current_page(Some(page));
    if let Some(t)=active(book){t.grab_focus();}
}
fn paste(window:&gtk::ApplicationWindow,term:&vte::Terminal){
    let weak=term.downgrade();let window=window.clone();
    term.clipboard().read_text_async(gio::Cancellable::NONE,move |result|{
        let Ok(Some(text))=result else{return;};
        let Some(term)=weak.upgrade() else{return;};
        if text.len()>1024*1024{return;}
        if profile::needs_paste_confirmation(&text){
            let preview:String=text.chars().take(500).flat_map(|c|c.escape_default()).collect();
            confirm(&window,"Paste potentially executable text?", &preview,move ||term.paste_text(&text));
        }else{term.paste_text(&text);}
    });
}
fn main()->glib::ExitCode{
    let app=gtk::Application::builder().application_id("com.reyos.TerminalPreview").flags(gio::ApplicationFlags::NON_UNIQUE).build();
    app.connect_activate(|app|{
        let config=glib::user_config_dir();
        let kde=std::fs::read_to_string(config.join("kdeglobals")).ok().and_then(|s|profile::accent_from_kde(&s));
        let p=Rc::new(RefCell::new(Profile::default()));
        let root=gtk::Box::new(gtk::Orientation::Vertical,6);
        let bar=gtk::Box::new(gtk::Orientation::Horizontal,6);
        let settings=gtk::Box::new(gtk::Orientation::Horizontal,6);
        let add=gtk::Button::with_label("New tab");
        let split=gtk::Button::with_label("Split");
        let close=gtk::Button::with_label("Close tab");
        let copy=gtk::Button::with_label("Copy");
        let paste_button=gtk::Button::with_label("Paste");
        let zoom_in=gtk::Button::with_label("A+");
        let zoom_out=gtk::Button::with_label("A−");
        let search=gtk::SearchEntry::new();
        search.set_placeholder_text(Some("Find in terminal"));
        let next=gtk::Button::with_label("Next");
        let previous=gtk::Button::with_label("Previous");
        let themes=gtk::DropDown::from_strings(&["Copper","Crimson","Forest","Graphite","Slate","Violet"]);
        let follow=gtk::CheckButton::with_label("Follow KDE accent");follow.set_active(true);
        let shell=gtk::Entry::new();shell.set_text(&p.borrow().shell.to_string_lossy());shell.set_hexpand(true);
        let scrollback=gtk::SpinButton::with_range(100.,100000.,100.);scrollback.set_value(10000.);
        let status=gtk::Label::new(Some("Ready"));status.set_wrap(true);
        for b in [&add,&split,&close,&copy,&paste_button,&zoom_in,&zoom_out,&previous,&next]{bar.append(b);}
        bar.append(&search);
        settings.append(&themes);settings.append(&follow);settings.append(&shell);settings.append(&scrollback);
        let book=gtk::Notebook::new();book.set_vexpand(true);
        root.append(&bar);root.append(&settings);root.append(&book);root.append(&status);
        let window=gtk::ApplicationWindow::builder().application(app).title("ReyOS Terminal — Rust preview").default_width(1100).default_height(650).child(&root).build();
        let (b,pr,k,f)=(book.clone(),p.clone(),kde.clone(),follow.clone());
        add.connect_clicked(move |_|add_tab(&b,&pr.borrow(),if f.is_active(){k.as_deref()}else{None}));
        let (b,pr,k,f)=(book.clone(),p.clone(),kde.clone(),follow.clone());
        split.connect_clicked(move |_|{
            if let Some(pane)=b.nth_page(b.current_page()).and_downcast::<gtk::Paned>(){
                if pane.end_child().is_none(){pane.set_end_child(Some(&make_terminal(&pr.borrow(),if f.is_active(){k.as_deref()}else{None})));}
            }
        });
        let (b,w)=(book.clone(),window.clone());
        close.connect_clicked(move |_|{
            if let Some(page)=b.nth_page(b.current_page()){
                let b=b.clone();
                confirm(&w,"Close terminal tab?","Running commands may be interrupted.",move||{if let Some(i)=b.page_num(&page){b.remove_page(Some(i));}});
            }
        });
        let b=book.clone();copy.connect_clicked(move |_|{if let Some(t)=active(&b){t.copy_clipboard_format(vte::Format::Text);}});
        let (b,w)=(book.clone(),window.clone());paste_button.connect_clicked(move |_|{if let Some(t)=active(&b){paste(&w,&t);}});
        for (btn,delta) in [(&zoom_in,0.1),(&zoom_out,-0.1)]{
            let (b,pr)=(book.clone(),p.clone());
            btn.connect_clicked(move |_|{let mut p=pr.borrow_mut();p.font_scale=(p.font_scale+delta).clamp(0.6,2.5);if let Some(t)=active(&b){t.set_font_scale(p.font_scale);}});
        }
        for (btn,forward) in [(&next,true),(&previous,false)]{
            let (b,s,m)=(book.clone(),search.clone(),status.clone());
            btn.connect_clicked(move |_|{
                let Some(t)=active(&b)else{return;};
                let query=s.text();
                if query.is_empty()||query.len()>512{return;}
                let pattern=glib::regex_escape_string(&query);
                match vte::Regex::for_search(&pattern,0x00080000){
                    Ok(re)=>{t.search_set_regex(Some(&re),0);t.search_set_wrap_around(true);let found=if forward{t.search_find_next()}else{t.search_find_previous()};m.set_text(if found{"Match found"}else{"No match"});}
                    Err(e)=>m.set_text(&format!("Search: {e}")),
                }
            });
        }
        let (pr,m)=(p.clone(),status.clone());shell.connect_activate(move |e|{
            let path=std::path::PathBuf::from(e.text().as_str());
            if profile::valid_shell(&path){pr.borrow_mut().shell=path;m.set_text("Shell changed for new tabs");}else{m.set_text("Invalid executable path");}
        });
        let (b,pr)= (book.clone(),p.clone());scrollback.connect_value_changed(move|s|{
            pr.borrow_mut().scrollback=s.value_as_int() as u32;
            for t in terminals(b.upcast_ref()){t.set_scrollback_lines(s.value_as_int() as i64);}
        });
        let (b,pr,k,f)=(book.clone(),p.clone(),kde.clone(),follow.clone());
        themes.connect_selected_notify(move|t|{pr.borrow_mut().theme=t.selected() as usize;for term in terminals(b.upcast_ref()){style(&term,&pr.borrow(),if f.is_active(){k.as_deref()}else{None});}});
        let (b,pr,k)=(book.clone(),p.clone(),kde.clone());
        follow.connect_toggled(move|f|{for term in terminals(b.upcast_ref()){style(&term,&pr.borrow(),if f.is_active(){k.as_deref()}else{None});}});
        let shortcuts=gtk::EventControllerKey::new();
        shortcuts.connect_key_pressed(move|_,key,_,mods|{
            let required=gtk::gdk::ModifierType::CONTROL_MASK|gtk::gdk::ModifierType::SHIFT_MASK;
            if !mods.contains(required){return glib::Propagation::Proceed;}
            let btn=match key.to_lower(){gtk::gdk::Key::t=>&add,gtk::gdk::Key::w=>&close,gtk::gdk::Key::c=>&copy,gtk::gdk::Key::v=>&paste_button,_=>return glib::Propagation::Proceed};
            btn.emit_clicked();glib::Propagation::Stop
        });
        window.add_controller(shortcuts);
        let b=book.clone();
        window.connect_close_request(move|w|{
            if b.n_pages()==0{return glib::Propagation::Proceed;}
            let weak=w.downgrade();let b=b.clone();
            confirm(w,"Close all terminal tabs?","Running commands may be interrupted.",move||{while b.n_pages()>0{b.remove_page(Some(0));}if let Some(w)=weak.upgrade(){w.close();}});
            glib::Propagation::Stop
        });
        add_tab(&book,&p.borrow(),kde.as_deref());window.present();
    });
    app.run()
}
