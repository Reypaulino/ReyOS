use eframe::egui::{self, Align, Color32, Layout, RichText, Stroke, Vec2};
use reyremote::{Device, Mode, Peer, RunningHost, Store, Target};
use std::{
    path::PathBuf,
    process::Child,
    sync::mpsc::{self, Receiver},
    time::{Duration, SystemTime, UNIX_EPOCH},
};

const COPPER: Color32 = Color32::from_rgb(224, 151, 102);
const INK: Color32 = Color32::from_rgb(18, 20, 24);
const SURFACE: Color32 = Color32::from_rgb(29, 32, 38);
const MUTED: Color32 = Color32::from_rgb(151, 158, 170);
const GREEN: Color32 = Color32::from_rgb(128, 211, 161);
const LINE: Color32 = Color32::from_rgb(51, 55, 63);

// Must match the name of the installed .desktop file: Wayland takes the taskbar and
// title bar icon from there.
const APP_ID: &str = "com.reyos.Remote";
// Rendered from assets/reyremote.svg: rsvg-convert -w 256 -h 256
const LOGO: &[u8] = include_bytes!("../assets/reyremote.png");

// Room kept free for the buttons on the right of a card.
const DEVICE_BUTTONS: f32 = 300.;
// A peer list older than this is shown as stale and can't be connected to.
const TAILNET_FRESH_FOR: Duration = Duration::from_secs(60);
const PEER_BUTTONS: f32 = 190.;

/// Answers when the last Stop host is done.
static STOPPING: std::sync::Mutex<Option<Receiver<()>>> = std::sync::Mutex::new(None);

#[derive(Clone, Copy, PartialEq, Eq)]
enum View {
    Devices,
    Favorites,
    Tailnet,
    Security,
    Remote,
    Diagnostics,
    About,
}
struct Editor {
    name: String,
    group: String,
    address: String,
}
/// Peers and when they were read.
type Discovery = Result<(Vec<Peer>, SystemTime), String>;
struct App {
    logo: egui::TextureHandle,
    view: View,
    store: Store,
    path: Option<PathBuf>,
    storage_issue: Option<String>,
    query: String,
    quick: String,
    own_id: Option<String>,
    register_until: Option<std::time::Instant>,
    retry_id_at: Option<std::time::Instant>,
    own_id_note: String,
    own_id_request: Option<Receiver<Result<String, String>>>,
    editor: Option<Editor>,
    delete: Option<Target>,
    peers: Vec<Peer>,
    discovery: Option<Receiver<Discovery>>,
    tailnet_note: String,
    tailnet_fresh: bool,
    /// Wall clock, so time spent suspended counts too.
    tailnet_read: SystemTime,
    messages: Vec<(bool, String)>,
    children: Vec<Child>,
    diagnostic: Vec<(String, String)>,
    host: Option<(RunningHost, u32)>,
    host_checked: std::time::Instant,
    /// The user selected Stop host; if it still runs then, that is reported.
    stop_until: Option<std::time::Instant>,
    host_request: Option<Receiver<Option<(RunningHost, u32)>>>,
    /// Start the host when the dashboard opens.
    auto_host: bool,
    /// KDE lets this app share the screen without asking. None: not known.
    screen_approval: Option<bool>,
}
impl App {
    fn new(cc: &eframe::CreationContext<'_>) -> Self {
        let (path, store, storage_issue) = match reyremote::store_path() {
            Ok(path) => match Store::load(&path) {
                Ok(s) => (Some(path), s, None),
                Err(e) => (
                    Some(path),
                    Store::default(),
                    Some(format!(
                        "Saved devices could not be read. Original file left unchanged: {e}"
                    )),
                ),
            },
            Err(e) => (None, Store::default(), Some(e.to_string())),
        };
        let mut app = Self::from_store(&cc.egui_ctx, path, store, storage_issue);
        std::thread::spawn(reyremote::dismiss_notification);
        app.auto_start_host(&cc.egui_ctx);
        app.screen_approval = reyremote::screen_approval(APP_ID);
        app
    }
    fn from_store(
        ctx: &egui::Context,
        path: Option<PathBuf>,
        store: Store,
        storage_issue: Option<String>,
    ) -> Self {
        let mut visuals = egui::Visuals::dark();
        visuals.panel_fill = INK;
        visuals.window_fill = SURFACE;
        visuals.extreme_bg_color = Color32::from_rgb(12, 14, 17);
        visuals.widgets.inactive.bg_fill = SURFACE;
        visuals.widgets.hovered.bg_fill = Color32::from_rgb(54, 59, 69);
        visuals.widgets.active.bg_fill = Color32::from_rgb(73, 57, 49);
        visuals.selection.bg_fill = Color32::from_rgb(96, 63, 43);
        visuals.selection.stroke = Stroke::new(1_f32, COPPER);
        ctx.set_visuals(visuals);
        let mut style = (*ctx.style()).clone();
        style.spacing.item_spacing = Vec2::new(10., 10.);
        style.spacing.button_padding = Vec2::new(14., 8.);
        ctx.set_style(style);
        let logo = logo();
        let logo = ctx.load_texture(
            "logo",
            egui::ColorImage::from_rgba_unmultiplied(
                [logo.width as usize, logo.height as usize],
                &logo.rgba,
            ),
            egui::TextureOptions::LINEAR.with_mipmap_mode(Some(egui::TextureFilter::Linear)),
        );
        let auto_host = path.as_deref().is_some_and(reyremote::auto_host);
        Self {
            logo,
            view: View::Devices,
            store,
            path,
            storage_issue,
            query: String::new(),
            quick: String::new(),
            own_id: None,
            register_until: None,
            retry_id_at: None,
            own_id_note: "Refresh to read your existing ID from RustDesk.".into(),
            own_id_request: None,
            editor: None,
            delete: None,
            peers: vec![],
            discovery: None,
            tailnet_note: "Refresh to list devices from your own Tailscale network.".into(),
            tailnet_fresh: false,
            tailnet_read: UNIX_EPOCH,
            messages: vec![],
            children: vec![],
            diagnostic: reyremote::diagnostics(),
            host: reyremote::current_host(),
            host_checked: std::time::Instant::now(),
            host_request: None,
            stop_until: None,
            auto_host,
            screen_approval: None,
        }
    }
    fn message(&mut self, ok: bool, msg: impl Into<String>) {
        self.messages.push((ok, msg.into()));
        if self.messages.len() > 5 {
            self.messages.remove(0);
        }
    }
    /// Returns whether the change was saved.
    fn change(&mut self, f: impl FnOnce(&mut Store) -> Result<(), &'static str>) -> bool {
        if self.storage_issue.is_some() {
            self.message(
                false,
                "Saved-device storage is read-only until the configuration issue is resolved.",
            );
            return false;
        }
        let Some(path) = &self.path else {
            self.message(false, "No saved-device path");
            return false;
        };
        match Store::update(path, f) {
            Ok(store) => {
                self.store = store;
                self.message(true, "Saved devices updated.");
                true
            }
            Err(e) => {
                self.message(false, e);
                false
            }
        }
    }
    fn connect(&mut self, target: Target, mode: Mode) {
        match reyremote::launch(&target, mode) {
            Ok(child) => {
                self.children.push(child);
                self.message(true,format!("{} request opened in RustDesk. Complete authentication in RustDesk; session status is not tracked here.",target.route()));
                self.record_request(&target);
            }
            Err(e) => self.message(false, e),
        }
    }
    /// Remembers when a saved device was last opened. A failed save is reported
    /// after the launch message, so it isn't hidden by it.
    fn record_request(&mut self, target: &Target) {
        if self.storage_issue.is_some() || !self.store.devices.iter().any(|d| &d.target == target) {
            return;
        }
        let Some(path) = &self.path else { return };
        let now = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default()
            .as_secs();
        let updated = Store::update(path, |s| {
            if let Some(d) = s.devices.iter_mut().find(|d| &d.target == target) {
                d.last_requested = Some(now);
            }
            Ok(())
        });
        match updated {
            Ok(store) => self.store = store,
            Err(e) => self.message(false, e),
        }
    }
    fn quick_connect(&mut self) {
        match Target::parse(&self.quick) {
            Ok(target) => self.connect(target, Mode::Desktop),
            Err(e) => self.message(false, e),
        }
    }
    fn refresh(&mut self, ctx: &egui::Context) {
        if self.discovery.is_some() {
            return;
        }
        let (tx, rx) = mpsc::channel();
        let ctx = ctx.clone();
        self.discovery = Some(rx);
        self.tailnet_fresh = false;
        self.tailnet_note = "Reading local Tailscale status…".into();
        std::thread::spawn(move || {
            let _ = tx.send(reyremote::discover().map(|peers| (peers, SystemTime::now())));
            ctx.request_repaint();
        });
    }
    fn refresh_own_id(&mut self, ctx: &egui::Context) {
        if self.own_id_request.is_some() {
            return;
        }
        // The shown ID stays while it is read again, and goes if that fails.
        if self.own_id.is_none() && self.register_until.is_none() {
            self.own_id_note = "Reading your RustDesk ID…".into();
        }
        let (tx, rx) = mpsc::channel();
        self.own_id_request = Some(rx);
        let ctx = ctx.clone();
        std::thread::spawn(move || {
            let _ = tx.send(reyremote::local_id());
            ctx.request_repaint();
        });
    }
    fn poll_own_id(&mut self) {
        match self.own_id_request.as_ref().map(|rx| rx.try_recv()) {
            Some(Ok(Ok(id))) => {
                self.own_id = Some(id);
                self.own_id_note = "Enter this ID on your phone or other computer. If that fails, check for Ready in the host window.".into();
                self.own_id_request = None;
            }
            Some(Ok(Err(err))) => {
                self.own_id = None;
                self.own_id_note =
                    if self.register_until.is_some() && err == reyremote::ID_NOT_CONFIRMED {
                        "Waiting for the host to register…".into()
                    } else {
                        err
                    };
                self.own_id_request = None;
            }
            Some(Err(mpsc::TryRecvError::Disconnected)) => {
                self.own_id = None;
                self.own_id_note = "ID lookup stopped. Refresh to try again.".into();
                self.own_id_request = None;
            }
            _ => {}
        }
    }
    /// When the dashboard opens: the host accepts connections without another click.
    fn auto_start_host(&mut self, ctx: &egui::Context) {
        match self.host {
            Some((RunningHost::Other, _)) => self.message(false, reyremote::OTHER_HOST),
            None if self.auto_host => {
                self.start_host(ctx, false);
                return;
            }
            _ => {}
        }
        self.refresh_own_id(ctx);
    }
    /// The window of the host, which is started if needed.
    fn open_host_window(&mut self, ctx: &egui::Context) {
        self.host = reyremote::current_host();
        let pid = match self.host {
            Some((RunningHost::Ours, pid)) => pid,
            Some((RunningHost::Other, _)) => {
                self.message(false, reyremote::OTHER_HOST);
                return;
            }
            None => {
                self.start_host(ctx, true);
                return;
            }
        };
        std::thread::spawn(move || {
            if reyremote::show_host(pid).is_err() {
                // Not KDE: a second start asks the running one to show itself.
                if let Ok(mut child) = reyremote::open_rustdesk() {
                    let _ = child.wait();
                }
            }
        });
    }
    fn stop_host(&mut self) {
        let Some((RunningHost::Ours, pid)) = self.host else {
            return;
        };
        self.stop_until = Some(std::time::Instant::now() + Duration::from_secs(8));
        self.message(true, "Stopping the host…");
        let (done, wait) = mpsc::channel();
        if let Ok(mut stopping) = STOPPING.lock() {
            *stopping = Some(wait);
        }
        std::thread::spawn(move || {
            // Its window then shows what is still open, or lets the user quit it.
            let stopped = reyremote::stop_host(pid);
            let _ = done.send(());
            if stopped.is_err()
                && reyremote::current_host().is_some_and(|(_, now)| now == pid)
                && reyremote::show_host(pid).is_err()
            {
                if let Ok(mut child) = reyremote::open_rustdesk() {
                    let _ = child.wait();
                }
            }
        });
    }
    /// Notices when the host ends: closing its window is enough for that.
    fn poll_host(&mut self, ctx: &egui::Context) {
        const EVERY: Duration = Duration::from_secs(2);
        if let Some(answer) = self.host_request.as_ref().map(|rx| rx.try_recv()) {
            match answer {
                Ok(host) => {
                    self.host_request = None;
                    self.set_host(host);
                }
                Err(mpsc::TryRecvError::Disconnected) => self.host_request = None,
                Err(mpsc::TryRecvError::Empty) => {}
            }
        }
        if self.host_request.is_none() && self.host_checked.elapsed() >= EVERY {
            self.host_checked = std::time::Instant::now();
            let (tx, rx) = mpsc::channel();
            self.host_request = Some(rx);
            let ctx = ctx.clone();
            std::thread::spawn(move || {
                let _ = tx.send(reyremote::current_host());
                ctx.request_repaint();
            });
        }
        ctx.request_repaint_after(EVERY);
    }
    fn set_host(&mut self, host: Option<(RunningHost, u32)>) {
        let before = std::mem::replace(&mut self.host, host);
        if host.is_none() && before.is_some() {
            // Another dashboard window, closed before, may have left it.
            std::thread::spawn(reyremote::dismiss_notification);
        }
        if matches!(host, Some((RunningHost::Other, _))) && self.own_id.take().is_some() {
            self.own_id_note = reyremote::OTHER_HOST.into(); // it has another ID
        }
        if host.is_none() && self.stop_until.take().is_some() {
            self.message(
                true,
                "Host stopped. Other devices can’t connect to this PC.",
            );
            return;
        }
        if host.is_some()
            && self
                .stop_until
                .is_some_and(|end| std::time::Instant::now() >= end)
        {
            self.stop_until = None;
            self.message(false, "The host is still running. Close the RustDesk window, and any session window, to stop it.");
        }
        if host.is_none() && matches!(before, Some((RunningHost::Ours, _))) {
            self.message(false, "The host was stopped, so other devices can’t connect to this PC. Select “Start host” to share it again.");
        }
    }
    fn start_host(&mut self, ctx: &egui::Context, show: bool) {
        // The shown state can be two seconds old.
        if let Some(running) = reyremote::current_host() {
            self.set_host(Some(running));
            if running.0 == RunningHost::Other {
                self.message(false, reyremote::OTHER_HOST);
            }
            return;
        }
        match reyremote::open_rustdesk() {
            Ok(child) => {
                std::thread::spawn(move || reyremote::tuck_away_new_host(show));
                self.host_request = None; // an answer from before the start
                self.stop_until = None;
                self.host = reyremote::current_host();
                self.host_checked = std::time::Instant::now();
                self.children.push(child);
                self.own_id_request = None; // an answer from before the host started
                self.register_until = Some(std::time::Instant::now() + Duration::from_secs(32));
                self.retry_id_at = Some(std::time::Instant::now() + Duration::from_secs(2));
                self.own_id = None;
                self.own_id_note = "Waiting for the host to register…".into();
                self.message(
                    true,
                    "Host started. It keeps running until you select “Stop host” or close its window.",
                );
                ctx.request_repaint_after(Duration::from_secs(2));
            }
            Err(err) => self.message(false, err),
        }
    }
    fn remote_viewers(&mut self, ui: &mut egui::Ui, ctx: &egui::Context) {
        heading(
            ui,
            "Phone & browser",
            "Control this PC from another device.",
        );
        self.local_access_card(ui, ctx);
        ui.add_space(8.);
        for (title,info,url,action) in [
            ("iPhone or iPad","Install RustDesk Remote Desktop from the App Store. Enter this computer’s ID and request a connection.",reyremote::IPHONE_VIEWER,"App Store"),
            ("Web browser","On your other device, visit the official web viewer and enter this computer’s ID. Use a trusted browser and close the session when done.",reyremote::WEB_VIEWER,"Open web viewer")
        ] {
            egui::Frame::new().fill(SURFACE).stroke(Stroke::new(1_f32,LINE)).inner_margin(egui::Margin::same(16)).corner_radius(12.).show(ui,|ui|{
                ui.set_min_width(ui.available_width());
                ui.label(RichText::new(title).strong().size(18.));
                ui.label(info);
                ui.horizontal_wrapped(|ui|{
                    ui.hyperlink_to(action,url);
                    if ui.button("Copy link").clicked(){ctx.copy_text(url.into());self.message(true,"Viewer link copied without the ID or password.");}
                });
                if url==reyremote::WEB_VIEWER {ui.monospace(url);}
            });
        }
        ui.label("Approve the incoming request on this PC or use the host’s one-time password. On KDE Wayland, select the display when prompted. Keep the host window available.");
        ui.label(RichText::new("Both ends must use the same ID server. A private web deployment needs secure WebSockets.").color(MUTED));
    }
    fn local_access_card(&mut self, ui: &mut egui::Ui, ctx: &egui::Context) {
        egui::Frame::new().fill(SURFACE).stroke(Stroke::new(1_f32,LINE)).corner_radius(12.).inner_margin(egui::Margin::same(18)).show(ui, |ui| {
            ui.set_min_width(ui.available_width());
            ui.horizontal_wrapped(|ui|{
                ui.label(RichText::new("Your ID").strong().size(17.));
                ui.label(RichText::new(self.own_id.as_deref().unwrap_or("Waiting for host")).size(25.).strong().color(COPPER));
                if ui.add_enabled(self.own_id.is_some(),egui::Button::new("Copy ID")).clicked(){
                    if let Some(id)=&self.own_id {ctx.copy_text(id.clone());self.message(true,"ID copied. Share only with a trusted person.");}
                }
                if ui.add_enabled(self.own_id_request.is_none(),egui::Button::new("Refresh")).clicked(){self.refresh_own_id(ctx);}
                if self.own_id_request.is_some(){ui.spinner();}
            });
            ui.horizontal_wrapped(|ui|{
                let (color,text)=match self.host {
                    Some((RunningHost::Ours,_))=>(GREEN,"Host running"),
                    Some((RunningHost::Other,_))=>(COPPER,"Another RustDesk is running"),
                    None=>(COPPER,"Host stopped: other devices can’t connect to this PC"),
                };
                dot(ui,color);
                ui.label(RichText::new(text).strong());
            });
            let stopped = self.host.is_none() && (self.own_id.is_some() || self.register_until.is_some());
            ui.label(RichText::new(if stopped {"Start the host to use this PC’s ID."} else {&self.own_id_note}).color(MUTED));
            ui.horizontal_wrapped(|ui|{
                if self.host.is_none() && ui.add(primary("Start host")).clicked(){self.start_host(ctx,false);}
                if ui.button("Open host window").clicked(){self.open_host_window(ctx);}
                if matches!(self.host,Some((RunningHost::Ours,_))) && ui.button("Stop host").clicked(){self.stop_host();}
                if ui.button("Password & security").clicked(){self.view=View::Security;}
                if self.view!=View::Remote && ui.button("Phone & browser").clicked(){self.view=View::Remote;}
            });
            ui.label(RichText::new("The host is the RustDesk included in ReyOS Remote; nothing else to install. It uses RustDesk’s network by default. It keeps running after ReyOS Remote is closed, until you stop it.").small().color(MUTED));
        });
    }
    fn about(&mut self, ui: &mut egui::Ui) {
        ui.image((self.logo.id(), Vec2::splat(112.)));
        heading(
            ui,
            concat!("ReyOS Remote ", env!("CARGO_PKG_VERSION")),
            "Remote desktop for ReyOS.",
        );
        ui.label("The ReyOS Remote dashboard is licensed under MPL-2.0.");
        ui.label(format!(
            "It includes RustDesk {}, unmodified, licensed under AGPL-3.0. RustDesk makes the connection and shows its own windows and tray icon.",
            reyremote::ENGINE_VERSION
        ));
        ui.label(
            RichText::new(
                "License texts and source links are in the licenses folder next to the program.",
            )
            .color(MUTED),
        );
    }
    fn security_settings(&mut self, ui: &mut egui::Ui) {
        heading(
            ui,
            "Password & security",
            "The included RustDesk host handles password entry and incoming approvals.",
        );
        for (title,description) in [
            ("One-time password","Open the host to see or refresh the one-time password. Share it only with someone you trust."),
            ("Permanent password","In the host, choose Settings > Security > Password. Unlock settings if required, then set a strong, unique password. Use only on your own computer."),
            ("Approval & permissions","In Settings > Security, review the approval mode, clipboard, input and file transfer. Choose manual approval when you are present.")
        ]{
            egui::Frame::new().fill(SURFACE).stroke(Stroke::new(1_f32, LINE)).corner_radius(10.).inner_margin(egui::Margin::same(16)).show(ui,|ui|{
                ui.set_min_width(ui.available_width());
                ui.label(RichText::new(title).strong().size(18.));
                ui.label(description);
                if ui.button("Open host window").clicked(){self.open_host_window(ui.ctx());}
            });
        }
        egui::Frame::new().fill(SURFACE).stroke(Stroke::new(1_f32, LINE)).corner_radius(10.).inner_margin(egui::Margin::same(16)).show(ui,|ui|{
            ui.set_min_width(ui.available_width());
            ui.label(RichText::new("Start the host automatically").strong().size(18.));
            ui.label("This PC can receive connections as soon as ReyOS Remote opens. They still need your password or approval. Turn it off if you only control other computers.");
            // The box has the card's own color otherwise.
            ui.visuals_mut().widgets.inactive.bg_stroke = Stroke::new(1_f32, MUTED);
            let mut auto = self.auto_host;
            if ui.add_enabled(self.path.is_some(), egui::Checkbox::new(&mut auto, "Start the host when ReyOS Remote opens")).changed() {
                let saved = self.path.as_deref().map(|p| reyremote::set_auto_host(p, auto));
                match saved {
                    Some(Err(e)) => self.message(false, e),
                    _ => self.message(true, if auto { "The host starts the next time ReyOS Remote opens." } else { "The host no longer starts by itself. One that is running keeps running." }),
                }
                self.auto_host = self.path.as_deref().is_some_and(reyremote::auto_host);
            }
        });
        if let Some(on) = self.screen_approval {
            egui::Frame::new().fill(SURFACE).stroke(Stroke::new(1_f32, LINE)).corner_radius(10.).inner_margin(egui::Margin::same(16)).show(ui,|ui|{
                ui.set_min_width(ui.available_width());
                ui.label(RichText::new("Remember screen approval").strong().size(18.));
                ui.label("KDE asks on this PC each time before its screen is shared. When remembered, it only shows a notification. Someone with your ID and permanent password can then connect while you are away and logged in, so use a strong password.");
                // The box has the card's own color otherwise.
                ui.visuals_mut().widgets.inactive.bg_stroke = Stroke::new(1_f32, MUTED);
                let mut remember = on;
                if ui.checkbox(&mut remember, "Don’t ask again on this PC").changed() {
                    match reyremote::set_screen_approval(APP_ID, remember) {
                        Ok(()) => self.message(true, if remember {
                            "Screen approval remembered. Turn it off here at any time."
                        } else {
                            "KDE asks again before the screen is shared."
                        }),
                        Err(e) => self.message(false, e),
                    }
                    self.screen_approval = reyremote::screen_approval(APP_ID);
                }
            });
        }
        ui.label("ReyOS Remote does not install a boot service. Stay logged in, and keep the host running: “Stop host” or closing the RustDesk window stops access to this PC. If you also installed RustDesk’s own system service, that keeps accepting connections until you stop it.");
    }
    fn poll(&mut self, ctx: &egui::Context) {
        self.poll_own_id();
        self.poll_host(ctx);
        if let Some(at) = self.retry_id_at {
            let now = std::time::Instant::now();
            // Keeps reading for the whole time: the host may still change its ID.
            if self.register_until.is_none_or(|end| now >= end) {
                self.retry_id_at = None;
                self.register_until = None;
                if self.own_id.is_none() && self.own_id_request.is_none() {
                    self.refresh_own_id(ctx); // says why there is still no ID
                }
            } else if now >= at && self.own_id_request.is_none() {
                self.retry_id_at = Some(now + Duration::from_secs(3));
                self.refresh_own_id(ctx);
            } else {
                ctx.request_repaint_after(
                    at.saturating_duration_since(now)
                        .max(Duration::from_millis(200)),
                );
            }
        }
        let event = self.discovery.as_ref().map(|rx| rx.try_recv());
        match event {
            Some(Ok(Ok((peers, read_at)))) => {
                self.discovery = None;
                self.tailnet_note = format!(
                    "{} devices reported by Tailscale. Online status is not RustDesk reachability.",
                    peers.len()
                );
                self.peers = peers;
                self.tailnet_fresh = true;
                self.tailnet_read = read_at;
            }
            Some(Ok(Err(e))) => {
                self.discovery = None;
                self.tailnet_note = format!("Refresh failed: {e}");
                self.tailnet_fresh = false;
            }
            Some(Err(mpsc::TryRecvError::Disconnected)) => {
                self.discovery = None;
                self.tailnet_note = "Discovery stopped unexpectedly.".into();
                self.tailnet_fresh = false;
            }
            _ => {}
        }
        if self.tailnet_fresh {
            // An error means the clock went back: treat the list as old.
            let age = self.tailnet_read.elapsed().unwrap_or(TAILNET_FRESH_FOR);
            if age >= TAILNET_FRESH_FOR {
                self.tailnet_fresh = false;
                self.tailnet_note = "This list is out of date. Refresh before connecting.".into();
            } else {
                ctx.request_repaint_after(TAILNET_FRESH_FOR - age);
            }
        }
        let mut index = 0;
        while index < self.children.len() {
            match self.children[index].try_wait() {
                Ok(None) => index += 1,
                Ok(Some(status)) => {
                    let mut child = self.children.swap_remove(index);
                    let _ = child.wait();
                    if !status.success() {
                        self.message(
                            false,
                            format!("RustDesk exited with {status}. Check its window or logs."),
                        );
                    }
                }
                Err(e) => {
                    // Stop tracking only: it may be the host of a live session.
                    drop(self.children.swap_remove(index));
                    self.message(false, format!("Unable to track launched process: {e}"));
                }
            }
        }
        if self.own_id_request.is_some() || self.discovery.is_some() || !self.children.is_empty() {
            ctx.request_repaint_after(Duration::from_millis(200));
        }
    }
    fn nav(&mut self, ui: &mut egui::Ui, label: &str, view: View) {
        if ui
            .add_sized(
                [ui.available_width(), 35.],
                egui::Button::new(RichText::new(label).size(15.)).selected(self.view == view),
            )
            .clicked()
        {
            self.view = view;
            self.query.clear();
        }
    }
    fn device_card(&mut self, ui: &mut egui::Ui, d: Device) {
        egui::Frame::new()
            .fill(SURFACE)
            .stroke(Stroke::new(1_f32, LINE))
            .corner_radius(10.)
            .inner_margin(egui::Margin::same(14))
            .show(ui, |ui| {
                ui.horizontal(|ui| {
                    ui.label(RichText::new("▣").size(25.).color(COPPER));
                    ui.vertical(|ui| {
                        // Long names end in "…" (full text on hover), not under the buttons.
                        ui.set_max_width((ui.available_width() - DEVICE_BUTTONS).max(80.));
                        ui.style_mut().wrap_mode = Some(egui::TextWrapMode::Truncate);
                        ui.label(RichText::new(&d.name).size(17.).strong());
                        ui.label(
                            RichText::new(format!("{}  ·  {}", d.target.route(), d.target.value()))
                                .color(MUTED),
                        );
                        if !d.group.is_empty() {
                            ui.label(RichText::new(&d.group).small().color(MUTED));
                        }
                        if d.last_requested.is_some() {
                            ui.label(RichText::new("Previously requested").small().color(MUTED));
                        }
                    });
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        if ui.small_button("Remove").clicked() {
                            self.delete = Some(d.target.clone());
                        }
                        if ui
                            .small_button(if d.favorite { "★" } else { "☆" })
                            .on_hover_text("Toggle favorite")
                            .clicked()
                        {
                            self.change(|s| {
                                if let Some(item) =
                                    s.devices.iter_mut().find(|item| item.target == d.target)
                                {
                                    item.favorite = !d.favorite;
                                }
                                Ok(())
                            });
                        }
                        if ui.button("Files").clicked() {
                            self.connect(d.target.clone(), Mode::Files);
                        }
                        if ui.add(primary("Connect")).clicked() {
                            self.connect(d.target, Mode::Desktop);
                        }
                    });
                });
            });
    }
    fn peer_card(&mut self, ui: &mut egui::Ui, p: Peer) {
        egui::Frame::new()
            .fill(SURFACE)
            .stroke(Stroke::new(1_f32, LINE))
            .corner_radius(10.)
            .inner_margin(egui::Margin::same(14))
            .show(ui, |ui| {
                ui.horizontal(|ui| {
                    dot(
                        ui,
                        if p.online && self.tailnet_fresh {
                            GREEN
                        } else {
                            MUTED
                        },
                    );
                    ui.vertical(|ui| {
                        ui.set_max_width((ui.available_width() - PEER_BUTTONS).max(80.));
                        ui.style_mut().wrap_mode = Some(egui::TextWrapMode::Truncate);
                        ui.label(RichText::new(&p.name).size(17.).strong());
                        ui.label(
                            RichText::new(format!(
                                "{}  ·  {}  ·  {}",
                                p.ip,
                                p.os,
                                if !self.tailnet_fresh {
                                    "Stale"
                                } else if p.online {
                                    "Online on tailnet"
                                } else {
                                    "Offline on tailnet"
                                }
                            ))
                            .color(MUTED),
                        );
                    });
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        let target = Target::PrivateIp(p.ip);
                        if ui
                            .add_enabled(
                                self.tailnet_fresh
                                    && !self.store.devices.iter().any(|d| d.target == target),
                                egui::Button::new("Save"),
                            )
                            .clicked()
                        {
                            self.editor = Some(Editor {
                                name: p.name.clone(),
                                group: "Tailscale".into(),
                                address: p.ip.to_string(),
                            });
                        }
                        if ui
                            .add_enabled(self.tailnet_fresh && p.online, primary("Connect"))
                            .clicked()
                        {
                            self.connect(target, Mode::Desktop);
                        }
                    });
                });
            });
    }
    fn editor_window(&mut self, ctx: &egui::Context) {
        if let Some(mut e) = self.editor.take() {
            let mut open = true;
            let mut save = false;
            let mut cancel = false;
            egui::Window::new("Save a device")
                .open(&mut open)
                .collapsible(false)
                .resizable(false)
                .default_width(380.)
                .anchor(egui::Align2::CENTER_CENTER, Vec2::ZERO)
                .show(ctx, |ui| {
                    ui.label("Device name");
                    ui.text_edit_singleline(&mut e.name);
                    ui.label("RustDesk ID or private IPv4");
                    ui.text_edit_singleline(&mut e.address);
                    ui.label("Group (optional)");
                    ui.text_edit_singleline(&mut e.group);
                    ui.label(
                        RichText::new("Passwords and approvals stay in RustDesk.")
                            .color(MUTED)
                            .small(),
                    );
                    ui.horizontal(|ui| {
                        cancel = ui.button("Cancel").clicked();
                        save = ui.add(primary("Save device")).clicked();
                    });
                });
            if save {
                match Target::parse(&e.address) {
                    Ok(t) => {
                        if !self.change(|s| s.add(&e.name, &e.group, t)) {
                            self.editor = Some(e);
                        }
                    }
                    Err(err) => {
                        self.message(false, err);
                        self.editor = Some(e);
                    }
                }
            } else if open && !cancel {
                self.editor = Some(e);
            }
        }
        if let Some(target) = self.delete.take() {
            let mut open = true;
            let mut confirm = false;
            let mut cancel = false;
            egui::Window::new("Remove saved device?")
                .open(&mut open)
                .collapsible(false)
                .resizable(false)
                .anchor(egui::Align2::CENTER_CENTER, Vec2::ZERO)
                .show(ctx, |ui| {
                    ui.label(
                        "This removes only the local shortcut. The remote computer is unchanged.",
                    );
                    ui.horizontal(|ui| {
                        cancel = ui.button("Cancel").clicked();
                        confirm = ui.button("Remove").clicked();
                    });
                });
            if confirm {
                self.change(|s| {
                    s.devices.retain(|d| d.target != target);
                    Ok(())
                });
            } else if open && !cancel {
                self.delete = Some(target);
            }
        }
    }
}
fn logo() -> egui::IconData {
    eframe::icon_data::from_png_bytes(LOGO).expect("the built-in logo is a valid PNG")
}
fn primary(label: &str) -> egui::Button<'_> {
    egui::Button::new(RichText::new(label).strong().color(INK)).fill(COPPER)
}
/// Drawn, because the built-in fonts have no "●".
fn dot(ui: &mut egui::Ui, color: Color32) {
    let (rect, _) = ui.allocate_exact_size(Vec2::splat(12.), egui::Sense::hover());
    ui.painter().circle_filled(rect.center(), 4.5, color);
}
fn heading(ui: &mut egui::Ui, title: &str, desc: &str) {
    ui.label(RichText::new(title).size(29.).strong());
    ui.label(RichText::new(desc).color(MUTED).size(14.));
    ui.add_space(10.);
}
impl App {
    fn render(&mut self, ctx: &egui::Context) {
        self.poll(ctx);
        egui::SidePanel::left("sidebar")
            .exact_width(205.)
            .frame(
                egui::Frame::new()
                    .fill(SURFACE)
                    .inner_margin(egui::Margin::same(17)),
            )
            .show(ctx, |ui| {
                ui.horizontal(|ui| {
                    ui.image((self.logo.id(), Vec2::splat(34.)));
                    ui.label(RichText::new("ReyOS Remote").size(18.).strong());
                });
                ui.label(
                    RichText::new("Control and share computers")
                        .color(MUTED)
                        .small(),
                );
                ui.add_space(24.);
                self.nav(ui, "Devices", View::Devices);
                self.nav(ui, "Favorites", View::Favorites);
                self.nav(ui, "Tailscale network", View::Tailnet);
                self.nav(ui, "Phone & browser", View::Remote);
                self.nav(ui, "Security", View::Security);
                self.nav(ui, "Diagnostics", View::Diagnostics);
                self.nav(ui, "About", View::About);
                ui.with_layout(Layout::bottom_up(Align::LEFT), |ui| {
                    ui.label(
                        RichText::new(concat!("v", env!("CARGO_PKG_VERSION")))
                            .color(MUTED)
                            .small(),
                    );
                    ui.separator();
                    ui.label(RichText::new("Powered by RustDesk").color(MUTED).small());
                });
            });
        egui::TopBottomPanel::bottom("messages")
            .frame(
                egui::Frame::new()
                    .fill(SURFACE)
                    .inner_margin(egui::Margin::same(10)),
            )
            .show(ctx, |ui| {
                if let Some((ok, msg)) = self.messages.last().cloned() {
                    ui.horizontal_wrapped(|ui| {
                        if ok {
                            dot(ui, GREEN);
                        } else {
                            ui.label(RichText::new("!").color(COPPER));
                        }
                        ui.label(msg);
                        if ui.small_button("Dismiss").clicked() {
                            self.messages.clear();
                        }
                    });
                } else {
                    ui.label(
                        RichText::new(
                            "Review incoming access in the host window. Closing the dashboard does not stop the host; “Stop host” does.",
                        )
                        .color(MUTED)
                        .small(),
                    );
                }
            });
        egui::CentralPanel::default().frame(egui::Frame::new().fill(INK).inner_margin(egui::Margin::same(24))).show(ctx,|ui|{
            egui::ScrollArea::vertical().auto_shrink([false,false]).show(ui,|ui|{
                if let Some(msg)=&self.storage_issue{ui.colored_label(COPPER,msg);}
                match self.view{
                    View::Devices|View::Favorites=>{
                        let is_fav=self.view==View::Favorites;
                        heading(ui,if is_fav{"Favorites"}else{"Your devices"},"Receive support, connect to another device or transfer files.");
                        if !is_fav {
                            self.local_access_card(ui, ctx);
                            ui.add_space(10.);
                            egui::Frame::new().fill(SURFACE).stroke(Stroke::new(1_f32,LINE)).corner_radius(12.).inner_margin(egui::Margin::same(18)).show(ui,|ui|{
                                ui.label(RichText::new("Quick connect").strong().size(18.));
                                ui.horizontal(|ui|{
                                    let edit=ui.add_sized([ui.available_width().max(230.)-120.,34.],egui::TextEdit::singleline(&mut self.quick).hint_text("RustDesk ID or private IPv4"));
                                    let enter=edit.lost_focus()&&ui.input(|i|i.key_pressed(egui::Key::Enter));
                                    if ui.add(primary("Connect")).clicked()||enter{self.quick_connect();}
                                });
                                ui.label(RichText::new("Direct IP: enable on the target and allow TCP 21118 only on trusted interfaces.").small().color(MUTED));
                            });
                            ui.add_space(10.);
                        }
                        ui.horizontal(|ui|{ui.label(RichText::new("Saved devices").strong().size(19.));ui.with_layout(Layout::right_to_left(Align::Center),|ui|{if ui.add_enabled(self.storage_issue.is_none(),primary("+ Add device")).clicked(){self.editor=Some(Editor{name:String::new(),group:String::new(),address:self.quick.clone()});}});});
                        ui.add(egui::TextEdit::singleline(&mut self.query).hint_text("Search name, group, or address").desired_width(330.));
                        let q=self.query.to_lowercase();let mut devices:Vec<_>=self.store.devices.iter().filter(|d|(!is_fav||d.favorite)&&(d.name.to_lowercase().contains(&q)||d.group.to_lowercase().contains(&q)||d.target.value().to_lowercase().contains(&q))).cloned().collect();
                        devices.sort_by(|a,b|b.favorite.cmp(&a.favorite).then(a.name.to_lowercase().cmp(&b.name.to_lowercase())));
                        if devices.is_empty(){ui.add_space(30.);ui.label(RichText::new(if self.query.is_empty(){if is_fav{"No favorites yet. Star a saved device to keep it here."}else{"No saved devices yet. Add a RustDesk ID or discover your Tailscale network."}}else{"No matching devices."}).color(MUTED));}
                        for d in devices { self.device_card(ui,d); }
                    }
                    View::Tailnet=>{
                        heading(ui,"Tailscale network","Discover peers from the local Tailscale CLI. No network scan, port forwarding or public exposure.");
                        ui.horizontal(|ui|{if ui.add_enabled(self.discovery.is_none(),primary("Refresh devices")).clicked(){self.refresh(ctx);}
 if self.discovery.is_some(){ui.spinner();}});
                        ui.label(RichText::new(&self.tailnet_note).color(MUTED));ui.add_space(8.);
                        let peers=self.peers.clone();for p in peers {self.peer_card(ui,p);}
                        ui.add_space(8.);ui.label(RichText::new("Only peers with Tailscale IPv4 addresses appear. RustDesk and direct IP must be enabled by the remote owner.").color(MUTED).small());
                    }
                    View::Remote=>{self.remote_viewers(ui,ctx);}
                    View::Security=>{self.security_settings(ui);}
                    View::About=>{self.about(ui);}
                    View::Diagnostics=>{
                        heading(ui,"Connection diagnostics","Read-only checks to help troubleshoot the Linux desktop. They do not change the capture backend.");
                        if ui.button("Refresh local checks").clicked(){self.diagnostic=reyremote::diagnostics();}
                        for (key,value) in &self.diagnostic {egui::Frame::new().fill(SURFACE).corner_radius(8.).inner_margin(egui::Margin::same(12)).show(ui,|ui|{ui.horizontal(|ui|{ui.label(RichText::new(key).strong());ui.with_layout(Layout::right_to_left(Align::Center),|ui|{ui.label(RichText::new(value).color(MUTED));});});});}
                        ui.add_space(10.);ui.label(RichText::new("Blank or green screen?").strong().size(19.));
                        ui.label("Check the remote owner’s desktop session. On Wayland, verify the screen-sharing permission and PipeWire/portal service. Compare the same connection in an X11 session if available. Test hardware codec off vs. on using RustDesk’s own settings. Do not disable authentication or force a compositor restart.");
                        ui.label(RichText::new("A detected socket or GPU does not establish that capture or hardware decoding works.").color(MUTED).small());
                    }
                }
            });
        });
        self.editor_window(ctx);
    }
}
impl eframe::App for App {
    fn update(&mut self, ctx: &egui::Context, _: &mut eframe::Frame) {
        self.render(ctx);
    }
}
fn main() -> eframe::Result {
    if std::env::args_os().nth(1).as_deref() == Some(std::ffi::OsStr::new("--check-bundle")) {
        match reyremote::verify_bundle() {
            Ok(message) => {
                println!("{message}");
                return Ok(());
            }
            Err(err) => {
                eprintln!("{err}");
                std::process::exit(1);
            }
        }
    }
    let options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default()
            .with_inner_size([1030., 700.])
            .with_min_inner_size([850., 540.])
            .with_title("ReyOS Remote")
            .with_app_id(APP_ID)
            .with_icon(logo()),
        ..Default::default()
    };
    let result = eframe::run_native(
        "ReyOS Remote",
        options,
        Box::new(|cc| Ok(Box::new(App::new(cc)))),
    );
    // Closed right after Stop host: let that finish first.
    let stopping = STOPPING.lock().ok().and_then(|mut s| s.take());
    if let Some(wait) = stopping {
        let _ = wait.recv_timeout(Duration::from_secs(10));
    }
    match reyremote::current_host() {
        Some((RunningHost::Ours, pid)) => {
            let _ = reyremote::leave_host_running(APP_ID, pid);
        }
        Some((RunningHost::Other, _)) => {}
        None => reyremote::dismiss_notification(),
    }
    result
}

#[cfg(test)]
mod ui_tests {
    use super::*;
    #[test]
    fn logo_is_square_and_app_id_matches_the_menu_entry() {
        let logo = logo();
        assert_eq!((logo.width, logo.height), (256, 256));
        assert!(include_str!("../packaging/install.sh")
            .contains(&format!("applications/{APP_ID}.desktop")));
    }
    #[test]
    fn host_is_not_started_when_running_or_switched_off() {
        // The test binary has no engine beside it, so a try to start shows as a message
        // or a child process; neither may be there.
        let ctx = egui::Context::default();
        let app = |auto| {
            let mut app = App::from_store(&ctx, None, Store::default(), None);
            assert!(!app.auto_host); // no settings folder
            app.auto_host = auto;
            app
        };
        for (mut app, running) in [
            (app(true), Some((RunningHost::Ours, 1))),
            (app(false), None),
        ] {
            app.host = running;
            app.auto_start_host(&ctx);
            assert!(app.register_until.is_none() && app.children.is_empty());
            assert!(app.messages.is_empty() && app.own_id_request.is_some());
        }
        let mut other = app(true);
        other.host = Some((RunningHost::Other, 1));
        other.auto_start_host(&ctx);
        assert!(other.children.is_empty() && !other.messages[0].0);
    }
    #[test]
    fn a_closed_host_is_reported_once() {
        let ctx = egui::Context::default();
        let mut app = App::from_store(&ctx, None, Store::default(), None);
        app.host = None; // whatever runs on this computer
        app.set_host(None);
        assert!(app.messages.is_empty());
        app.own_id = Some("123456789".into());
        app.set_host(Some((RunningHost::Ours, 1)));
        assert!(app.own_id.is_some());
        for _ in 0..2 {
            app.set_host(None);
            assert!(app.host.is_none() && app.messages.len() == 1);
        }
        app.set_host(Some((RunningHost::Other, 1)));
        assert!(app.own_id.is_none()); // not the ID of the one that runs
    }
    #[test]
    fn stopping_the_host_says_how_it_went() {
        let ctx = egui::Context::default();
        let mut app = App::from_store(&ctx, None, Store::default(), None);
        let now = std::time::Instant::now();
        app.host = Some((RunningHost::Ours, 1));
        app.stop_until = Some(now + Duration::from_secs(60));
        app.set_host(app.host);
        assert!(app.messages.is_empty()); // give it time
        app.set_host(None);
        assert!(app.messages.last().unwrap().0 && app.stop_until.is_none());
        app.host = Some((RunningHost::Ours, 1));
        app.stop_until = Some(now);
        app.set_host(app.host);
        assert!(!app.messages.last().unwrap().0 && app.stop_until.is_none());
    }
    #[test]
    fn peer_list_becomes_stale() {
        let ctx = egui::Context::default();
        let mut app = App::from_store(&ctx, None, Store::default(), None);
        app.tailnet_fresh = true;
        app.tailnet_read = SystemTime::now();
        app.poll(&ctx);
        assert!(app.tailnet_fresh);
        app.tailnet_read = SystemTime::now() - TAILNET_FRESH_FOR;
        app.poll(&ctx);
        assert!(!app.tailnet_fresh);
    }
    #[test]
    fn all_views_render_headlessly_at_minimum_and_default_window_sizes() {
        let ctx = egui::Context::default();
        let mut store = Store::default();
        store
            .add(
                "Office PC with a deliberately long test name",
                "Home office",
                Target::parse("100.70.4.3").unwrap(),
            )
            .unwrap();
        store.devices[0].favorite = true;
        let mut app = App::from_store(&ctx, None, store, None);
        app.peers = vec![Peer {
            name: "Raspberry Pi".into(),
            ip: "100.70.0.1".parse().unwrap(),
            os: "linux".into(),
            online: true,
        }];
        app.tailnet_fresh = true;
        app.tailnet_read = SystemTime::now();
        app.own_id = Some("123456789".into());
        for size in [[850., 540.], [1030., 700.]] {
            for view in [
                View::Devices,
                View::Favorites,
                View::Tailnet,
                View::Security,
                View::Remote,
                View::Diagnostics,
                View::About,
            ] {
                app.view = view;
                let input = egui::RawInput {
                    screen_rect: Some(egui::Rect::from_min_size(
                        egui::Pos2::ZERO,
                        Vec2::from(size),
                    )),
                    ..Default::default()
                };
                let output = ctx.run(input, |ctx| app.render(ctx));
                assert!(!output.shapes.is_empty());
                let primitives = ctx.tessellate(output.shapes, output.pixels_per_point);
                assert!(!primitives.is_empty());
            }
        }
    }
}
