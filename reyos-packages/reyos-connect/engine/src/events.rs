//! Read-only event stream. Existing Qt watcher remains responsible for live UI.
use std::io::{self, Write};
pub fn watch() -> Result<(), Box<dyn std::error::Error>> {
    let bus = zbus::blocking::Connection::session()?;
    let proxy = zbus::blocking::Proxy::new(
        &bus,
        "org.kde.kdeconnect",
        "/modules/kdeconnect",
        "org.kde.kdeconnect.daemon",
    )?;
    let signals = proxy.receive_signal("deviceListChanged")?;
    for _ in signals {
        println!("{{\"event\":\"deviceListChanged\"}}");
        io::stdout().flush()?;
    }
    Ok(())
}
