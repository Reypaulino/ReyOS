#![forbid(unsafe_code)]
pub mod events;
pub mod status;
use serde::{Deserialize, Serialize};
use std::net::{IpAddr, Ipv6Addr, SocketAddr, TcpStream};
use std::time::{Duration, Instant};

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct DeviceFlags {
    pub is_paired: bool,
    pub is_reachable: bool,
    pub is_pair_requested: bool,
    pub is_pair_requested_by_peer: bool,
}
pub fn device_state(f: &DeviceFlags) -> &'static str {
    if f.is_pair_requested_by_peer {
        "pairingIncoming"
    } else if f.is_pair_requested {
        "pairingOutgoing"
    } else if f.is_paired && f.is_reachable {
        "connected"
    } else if f.is_paired {
        "disconnected"
    } else if f.is_reachable {
        "available"
    } else {
        "unreachable"
    }
}
#[derive(Deserialize)]
#[serde(rename_all = "PascalCase")]
pub struct TailStatus {
    #[serde(default)]
    pub backend_state: String,
    #[serde(default)]
    pub have_node_key: bool,
    #[serde(default, rename = "TailscaleIPs")]
    pub tailscale_ips: Option<Vec<IpAddr>>,
    #[serde(default)]
    pub peer: Option<Vec<TailPeer>>,
}
#[derive(Deserialize)]
#[serde(rename_all = "PascalCase")]
pub struct TailPeer {
    #[serde(default, rename = "DNSName")]
    pub dns_name: String,
    #[serde(default, rename = "HostName")]
    pub host_name: String,
    #[serde(default, rename = "OS")]
    pub os: String,
    #[serde(default)]
    pub online: bool,
    #[serde(default, rename = "TailscaleIPs")]
    pub tailscale_ips: Option<Vec<IpAddr>>,
}
#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct VpnSummary {
    pub running: bool,
    pub authenticated: bool,
    pub connected: bool,
    pub backend_state: String,
    pub self_ip: String,
    pub peers: Vec<Peer>,
}
#[derive(Serialize)]
pub struct Peer {
    pub name: String,
    pub ip: String,
    pub online: bool,
    pub os: String,
}
pub fn tailscale_summary(t: TailStatus) -> VpnSummary {
    let running = t.backend_state == "Running";
    let authenticated = t.have_node_key && t.backend_state != "NeedsLogin";
    let peers = t
        .peer
        .unwrap_or_default()
        .into_iter()
        .map(|p| {
            let name = p.dns_name.split('.').next().unwrap_or("");
            let name = if !name.is_empty() {
                name.to_owned()
            } else if !p.host_name.is_empty() {
                p.host_name
            } else {
                "unknown".into()
            };
            Peer {
                name,
                ip: p
                    .tailscale_ips
                    .and_then(|v| v.first().copied())
                    .map(|i| i.to_string())
                    .unwrap_or_default(),
                online: p.online,
                os: p.os,
            }
        })
        .collect();
    VpnSummary {
        running,
        authenticated,
        connected: running && authenticated,
        backend_state: t.backend_state,
        self_ip: t
            .tailscale_ips
            .and_then(|v| v.first().copied())
            .map(|i| i.to_string())
            .unwrap_or_default(),
        peers,
    }
}
#[derive(Deserialize)]
pub struct DesktopRequest {
    pub protocol: String,
    pub host: String,
    #[serde(default)]
    pub port: u16,
    #[serde(default)]
    pub user: String,
}
fn valid_host(h: &str) -> bool {
    if h.parse::<IpAddr>().is_ok() {
        return true;
    }
    let h = h.strip_suffix('.').unwrap_or(h);
    !h.is_empty()
        && h.len() <= 253
        && h.split('.').all(|l| {
            !l.is_empty()
                && l.len() <= 63
                && !l.starts_with('-')
                && !l.ends_with('-')
                && l.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-')
        })
}
pub fn desktop_url(r: DesktopRequest) -> Result<String, &'static str> {
    let protocol = r.protocol.to_ascii_lowercase();
    let default = match protocol.as_str() {
        "rdp" => 3389,
        "vnc" => 5900,
        _ => return Err("Choose RDP or VNC"),
    };
    let host = r.host.trim();
    if !valid_host(host) {
        return Err("Invalid hostname or IP address");
    }
    let host = if host.parse::<Ipv6Addr>().is_ok() {
        format!("[{host}]")
    } else {
        host.to_owned()
    };
    let user = r.user.trim();
    if user.len() > 128
        || !user
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
    {
        return Err("Invalid username");
    }
    let prefix = if user.is_empty() {
        String::new()
    } else {
        format!("{user}@")
    };
    Ok(format!(
        "{protocol}://{prefix}{host}:{}",
        if r.port == 0 { default } else { r.port }
    ))
}
#[derive(Deserialize)]
pub struct ProbeRequest {
    pub ip: IpAddr,
    pub port: u16,
}
#[derive(Serialize)]
pub struct ProbeResult {
    pub reachable: bool,
    pub elapsed_ms: u128,
}
pub fn probe(r: ProbeRequest) -> Result<ProbeResult, &'static str> {
    // A single user-selected private/VPN endpoint, no DNS resolution or ranges.
    let allowed = match r.ip {
        IpAddr::V4(a) => {
            a.is_private()
                || a.is_loopback()
                || (a.octets()[0] == 100 && (64..=127).contains(&a.octets()[1]))
        }
        IpAddr::V6(a) => a.is_loopback() || (a.segments()[0] & 0xfe00) == 0xfc00,
    };
    if !allowed || !matches!(r.port, 22 | 443 | 1716 | 3389 | 5900) {
        return Err("Unsupported private endpoint");
    }
    let start = Instant::now();
    let reachable =
        TcpStream::connect_timeout(&SocketAddr::new(r.ip, r.port), Duration::from_secs(3)).is_ok();
    Ok(ProbeResult {
        reachable,
        elapsed_ms: start.elapsed().as_millis(),
    })
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn pairing_priority() {
        assert_eq!(
            device_state(&DeviceFlags {
                is_paired: true,
                is_reachable: true,
                is_pair_requested: true,
                is_pair_requested_by_peer: true
            }),
            "pairingIncoming"
        );
    }
    #[test]
    fn disconnected() {
        assert_eq!(
            device_state(&DeviceFlags {
                is_paired: true,
                is_reachable: false,
                is_pair_requested: false,
                is_pair_requested_by_peer: false
            }),
            "disconnected"
        );
    }
    #[test]
    fn url_ipv6() {
        assert_eq!(
            desktop_url(DesktopRequest {
                protocol: "rdp".into(),
                host: "fd00::1".into(),
                port: 0,
                user: "rey".into()
            })
            .unwrap(),
            "rdp://rey@[fd00::1]:3389"
        );
    }
    #[test]
    fn rejects_url_injection() {
        assert!(
            desktop_url(DesktopRequest {
                protocol: "rdp".into(),
                host: "pc/path?x=1".into(),
                port: 0,
                user: "".into()
            })
            .is_err()
        );
    }
    #[test]
    fn tailscale_ips_and_order() {
        let t:TailStatus=serde_json::from_str(r#"{"BackendState":"Running","HaveNodeKey":true,"TailscaleIPs":["100.64.1.2"],"Peer":[{"DNSName":"phone.example.","TailscaleIPs":["100.64.1.3"]},{"HostName":"second","TailscaleIPs":["fd00::1"]}]}"#).unwrap();
        let output = tailscale_summary(t);
        assert_eq!(output.self_ip, "100.64.1.2");
        assert_eq!(output.peers[0].name, "phone");
        assert_eq!(output.peers[0].ip, "100.64.1.3");
        assert_eq!(output.peers[1].ip, "fd00::1");
    }
    #[test]
    fn vpn_login() {
        let t: TailStatus =
            serde_json::from_str(r#"{"BackendState":"NeedsLogin","HaveNodeKey":true,"Peer":null}"#)
                .unwrap();
        assert!(!tailscale_summary(t).connected);
    }
}
