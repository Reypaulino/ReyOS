use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, HashMap};
use zbus::zvariant::{OwnedObjectPath, OwnedValue};
type Objects = HashMap<OwnedObjectPath, HashMap<String, HashMap<String, OwnedValue>>>;
#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Bluetooth {
    pub available: bool,
    pub has_adapter: bool,
    pub powered: bool,
    pub devices: Vec<BtDevice>,
}
#[derive(Serialize)]
pub struct BtDevice {
    pub name: String,
    pub address: String,
    pub connected: bool,
    pub paired: bool,
}
fn flag(p: &HashMap<String, OwnedValue>, key: &str) -> bool {
    p.get(key)
        .and_then(|v| bool::try_from(v).ok())
        .unwrap_or(false)
}
fn string(p: &HashMap<String, OwnedValue>, key: &str) -> String {
    p.get(key)
        .and_then(|v| <&str>::try_from(v).ok())
        .unwrap_or("")
        .to_owned()
}
pub fn bluetooth() -> zbus::Result<Bluetooth> {
    let bus = zbus::blocking::Connection::system()?;
    let proxy =
        zbus::blocking::Proxy::new(&bus, "org.bluez", "/", "org.freedesktop.DBus.ObjectManager")?;
    let objects: Objects = proxy.call("GetManagedObjects", &())?;
    let mut result = Bluetooth {
        available: true,
        has_adapter: false,
        powered: false,
        devices: vec![],
    };
    for interfaces in objects.values() {
        if let Some(p) = interfaces.get("org.bluez.Adapter1") {
            result.has_adapter = true;
            result.powered |= flag(p, "Powered");
        }
        if let Some(p) = interfaces.get("org.bluez.Device1")
            && flag(p, "Paired")
        {
            let alias = string(p, "Alias");
            let name = if alias.is_empty() {
                string(p, "Name")
            } else {
                alias
            };
            result.devices.push(BtDevice {
                name,
                address: string(p, "Address"),
                connected: flag(p, "Connected"),
                paired: true,
            });
        }
    }
    result.devices.sort_by(|a, b| a.address.cmp(&b.address));
    Ok(result)
}
#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct WireguardInterface {
    pub name: String,
    pub active: bool,
    pub source: String,
}
#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct WireguardInput {
    pub units: Vec<WireguardInterfaceInput>,
    pub profiles: Option<Vec<String>>,
    pub network_manager: Vec<WireguardInterfaceInput>,
    pub installed: bool,
}
#[derive(Deserialize)]
pub struct WireguardInterfaceInput {
    pub name: String,
    pub active: bool,
}
#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Wireguard {
    pub installed: bool,
    pub interfaces: Vec<WireguardInterface>,
    pub active: String,
    pub profiles_readable: bool,
}
pub fn wireguard(r: WireguardInput) -> Wireguard {
    let readable = r.profiles.is_some();
    let mut units = Vec::new();
    for i in r.units {
        units.push(WireguardInterface {
            name: i.name,
            active: i.active,
            source: "wg-quick".into(),
        });
    }
    for name in r.profiles.unwrap_or_default() {
        if !units.iter().any(|i| i.name == name) {
            units.push(WireguardInterface {
                name,
                active: false,
                source: "wg-quick".into(),
            });
        }
    }
    for i in r.network_manager {
        units.push(WireguardInterface {
            name: i.name,
            active: i.active,
            source: "networkmanager".into(),
        });
    }
    let active = units
        .iter()
        .find(|i| i.active)
        .map(|i| i.name.clone())
        .unwrap_or_default();
    Wireguard {
        installed: r.installed,
        interfaces: units,
        active,
        profiles_readable: readable,
    }
}
#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct SyncInput {
    pub state: String,
    pub paused: bool,
    pub errors: Option<u64>,
    pub need_bytes: Option<u64>,
    pub global_bytes: Option<u64>,
    pub connected: Option<bool>,
}
#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct SyncStatus {
    pub status: String,
    pub completion_percent: Option<f64>,
    pub remaining_bytes: Option<u64>,
}
pub fn sync(r: SyncInput) -> SyncStatus {
    let status = if r.paused {
        "PAUSED"
    } else if r.errors.unwrap_or(0) > 0 || r.state == "error" {
        "SYNC_ERROR"
    } else if r.connected == Some(false) {
        "OFFLINE"
    } else if r.state == "idle" && r.need_bytes == Some(0) && r.errors == Some(0) {
        "UP_TO_DATE"
    } else if matches!(r.state.as_str(), "syncing" | "sync-preparing" | "scanning") {
        "SYNCING"
    } else {
        "NOT_TESTED"
    };
    let completion_percent = match (r.global_bytes, r.need_bytes) {
        (Some(g), Some(n)) if g > 0 && n <= g => Some(100.0 * (g - n) as f64 / g as f64),
        (Some(0), Some(0)) => Some(100.0),
        _ => None,
    };
    SyncStatus {
        status: status.into(),
        completion_percent,
        remaining_bytes: r.need_bytes,
    }
}
pub fn validate_links(links: &BTreeMap<String, String>) -> bool {
    links.len() <= 1024
        && links.iter().all(|(id, mac)| {
            !id.is_empty()
                && id.len() <= 256
                && id
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-')
                && mac.split(':').count() == 6
                && mac
                    .split(':')
                    .all(|s| s.len() == 2 && s.bytes().all(|b| b.is_ascii_hexdigit()))
        })
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn unknown_sync_is_not_complete() {
        let s = sync(SyncInput {
            state: "idle".into(),
            paused: false,
            errors: None,
            need_bytes: None,
            global_bytes: None,
            connected: None,
        });
        assert_eq!(s.status, "NOT_TESTED");
        assert!(s.completion_percent.is_none());
    }
    #[test]
    fn known_idle_needs_zero_error_count() {
        let row = SyncInput {
            state: "idle".into(),
            paused: false,
            errors: None,
            need_bytes: Some(0),
            global_bytes: Some(0),
            connected: None,
        };
        assert_eq!(sync(row).status, "NOT_TESTED");
    }
    #[test]
    fn rejects_bad_link() {
        assert!(!validate_links(&BTreeMap::from([(
            "../bad".into(),
            "aa:bb:cc:dd:ee:ff".into()
        )])));
    }
}
