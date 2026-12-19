#![forbid(unsafe_code)]
use reyos_connect_engine::*;
use std::io::{self, Read};
fn input<T: serde::de::DeserializeOwned>() -> Result<T, Box<dyn std::error::Error>> {
    let mut bytes = Vec::new();
    io::stdin()
        .take(4 * 1024 * 1024 + 1)
        .read_to_end(&mut bytes)?;
    if bytes.len() > 4 * 1024 * 1024 {
        return Err("Request too large".into());
    }
    Ok(serde_json::from_slice(&bytes)?)
}
fn run() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<_> = std::env::args().collect();
    if args.len() != 2 {
        return Err("Expected one command".into());
    }
    match args[1].as_str() {
        "version" => println!("2"),
        "device-state" => println!("{}", serde_json::to_string(device_state(&input()?))?),
        "tailscale-summary" => println!("{}", serde_json::to_string(&tailscale_summary(input()?))?),
        "desktop-url" => println!("{}", serde_json::to_string(&desktop_url(input()?)?)?),
        "probe" => println!("{}", serde_json::to_string(&probe(input()?)?)?),
        "bluetooth" => println!("{}", serde_json::to_string(&status::bluetooth()?)?),
        "wireguard-summary" => println!("{}", serde_json::to_string(&status::wireguard(input()?))?),
        "sync-summary" => println!("{}", serde_json::to_string(&status::sync(input()?))?),
        "sync-summaries" => {
            let rows: Vec<status::SyncInput> = input()?;
            if rows.len() > 4096 {
                return Err("Too many folders".into());
            }
            let summaries: Vec<_> = rows.into_iter().map(status::sync).collect();
            println!("{}", serde_json::to_string(&summaries)?);
        }
        "validate-links" => println!("{}", status::validate_links(&input()?)),
        "watch" => events::watch()?,
        "device-ids" => {
            let bus = zbus::blocking::Connection::session()?;
            let proxy = zbus::blocking::Proxy::new(
                &bus,
                "org.kde.kdeconnect",
                "/modules/kdeconnect",
                "org.kde.kdeconnect.daemon",
            )?;
            let ids: Vec<String> = proxy.call("devices", &(false, false))?;
            println!("{}", serde_json::to_string(&ids)?);
        }
        _ => return Err("Unknown command".into()),
    }
    Ok(())
}
fn main() {
    if run().is_err() {
        eprintln!("reyos-connect-engine: operation failed");
        std::process::exit(1);
    }
}
