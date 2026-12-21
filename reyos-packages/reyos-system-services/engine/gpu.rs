// Preserve the current shared ReyOS PCI policy exactly; no driver writes.
use crate::quoted;
use std::fs;
use std::io;
use std::path::Path;

#[derive(Debug, PartialEq, Eq)]
pub struct Gpu {
    vendor: u32,
    device: u32,
    slot: String,
}

impl Gpu {
    fn vendor_name(&self) -> &'static str {
        match self.vendor {
            0x8086 => "intel",
            0x1002 => "amd",
            0x10de => "nvidia",
            _ => "other",
        }
    }

    fn open_supported(&self) -> bool {
        self.device >= 0x1e00
    }

    fn legacy_supported(&self) -> bool {
        (0x1340..0x1e00).contains(&self.device)
    }
}

fn hexadecimal(path: &Path) -> Option<u32> {
    let value = fs::read_to_string(path).ok()?;
    let value = value.trim();
    u32::from_str_radix(
        value
            .strip_prefix("0x")
            .or_else(|| value.strip_prefix("0X"))
            .unwrap_or(value),
        16,
    )
    .ok()
}

pub fn detect(root: &Path) -> io::Result<Vec<Gpu>> {
    let mut paths = fs::read_dir(root)?
        .filter_map(Result::ok)
        .map(|entry| entry.path())
        .collect::<Vec<_>>();
    paths.sort();
    let mut gpus = Vec::new();
    for path in paths {
        if !matches!(hexadecimal(&path.join("class")), Some(class) if class >> 16 == 3) {
            continue;
        }
        let (Some(vendor), Some(device), Some(slot)) = (
            hexadecimal(&path.join("vendor")),
            hexadecimal(&path.join("device")),
            path.file_name().and_then(|name| name.to_str()),
        ) else {
            continue;
        };
        gpus.push(Gpu {
            vendor,
            device,
            slot: slot.to_owned(),
        });
    }
    Ok(gpus)
}

// Strict inventory for driver decisions, separate from the legacy installer
// parity API. A partially unreadable PCI inventory is not an empty one.
pub fn inventory(root: &Path) -> io::Result<String> {
    let mut paths = fs::read_dir(root)?
        .map(|entry| entry.map(|e| e.path()))
        .collect::<io::Result<Vec<_>>>()?;
    paths.sort();
    let mut rows = Vec::new();
    for path in paths {
        let class = hexadecimal(&path.join("class"))
            .ok_or_else(|| crate::invalid("PCI class unavailable"))?;
        if class >> 16 != 3 {
            continue;
        }
        let vendor = hexadecimal(&path.join("vendor"))
            .filter(|v| *v <= 0xffff)
            .ok_or_else(|| crate::invalid("PCI vendor unavailable"))?;
        let device = hexadecimal(&path.join("device"))
            .filter(|v| *v <= 0xffff)
            .ok_or_else(|| crate::invalid("PCI device unavailable"))?;
        let slot = path
            .file_name()
            .and_then(|s| s.to_str())
            .ok_or_else(|| crate::invalid("invalid PCI slot"))?
            .to_owned();
        let driver = match fs::read_link(path.join("driver")) {
            Ok(link) => link
                .file_name()
                .and_then(|s| s.to_str())
                .ok_or_else(|| crate::invalid("invalid driver name"))?
                .to_owned(),
            Err(e) if e.kind() == io::ErrorKind::NotFound => String::new(),
            Err(e) => return Err(e),
        };
        let g = Gpu {
            vendor,
            device,
            slot,
        };
        rows.push(format!(
            "{{\"slot\":{},\"vendor\":{},\"vendorId\":\"{:04x}\",\"deviceId\":\"{:04x}\",\"driver\":{},\"nvidiaOpenSupported\":{},\"nvidiaLegacySupported\":{}}}",
            quoted(&g.slot), quoted(g.vendor_name()), g.vendor, g.device, quoted(&driver),
            g.vendor == 0x10de && g.open_supported(),
            g.vendor == 0x10de && g.legacy_supported()
        ));
    }
    Ok(format!("{{\"schema\":1,\"gpus\":[{}]}}", rows.join(",")))
}

pub fn packages(gpus: &[Gpu]) -> &'static str {
    let mut nvidia = gpus.iter().filter(|g| g.vendor == 0x10de).peekable();
    if nvidia.peek().is_some()
        && !gpus.iter().any(|g| matches!(g.vendor, 0x8086 | 0x1002))
        && nvidia.all(Gpu::open_supported)
    {
        "nvidia-open-dkms nvidia-utils"
    } else {
        ""
    }
}

pub fn vulkan(gpus: &[Gpu]) -> &'static str {
    if gpus.iter().any(|g| g.vendor == 0x8086) {
        return "lib32-vulkan-intel";
    }
    if gpus.iter().any(|g| g.vendor == 0x1002) {
        return "lib32-vulkan-radeon";
    }
    let mut nvidia = gpus.iter().filter(|g| g.vendor == 0x10de).peekable();
    if nvidia.peek().is_none() {
        ""
    } else if nvidia.all(Gpu::open_supported) {
        "lib32-nvidia-utils"
    } else {
        "lib32-vulkan-nouveau"
    }
}

pub fn json(gpus: &[Gpu]) -> String {
    let rows =
        gpus.iter()
            .map(|g| {
                let mut row =
                    format!(
            "{{\"vendor\":{},\"vendorId\":\"{:04x}\",\"deviceId\":\"{:04x}\",\"slot\":{}",
            quoted(g.vendor_name()), g.vendor, g.device, quoted(&g.slot)
        );
                if g.vendor == 0x10de {
                    row.push_str(&format!(
                        ",\"nvidiaOpenSupported\":{},\"nvidiaLegacySupported\":{}",
                        g.open_supported(),
                        g.legacy_supported()
                    ));
                }
                row.push('}');
                row
            })
            .collect::<Vec<_>>();
    format!("[{}]", rows.join(","))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn card(vendor: u32, device: u32) -> Gpu {
        Gpu {
            vendor,
            device,
            slot: "0000:01:00.0".into(),
        }
    }

    #[test]
    fn strict_inventory_reports_bound_and_unbound_and_fails_on_partial_data() {
        use std::os::unix::fs::{symlink, DirBuilderExt};
        let nanos = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let root = std::env::temp_dir().join(format!("reyos-gpu-{}-{nanos}", std::process::id()));
        fs::DirBuilder::new().mode(0o700).create(&root).unwrap();
        let card = root.join("0000:01:00.0");
        fs::create_dir(&card).unwrap();
        fs::write(card.join("class"), "0x030200").unwrap();
        fs::write(card.join("vendor"), "0x10de").unwrap();
        fs::write(card.join("device"), "0x134d").unwrap();
        assert!(inventory(&root).unwrap().contains("\"driver\":\"\""));
        symlink("/sys/bus/pci/drivers/nouveau", card.join("driver")).unwrap();
        let result = inventory(&root).unwrap();
        assert!(result.contains("\"driver\":\"nouveau\""));
        assert!(result.contains("\"nvidiaLegacySupported\":true"));
        assert!(result.contains("\"nvidiaOpenSupported\":false"));
        fs::remove_file(card.join("device")).unwrap();
        assert!(inventory(&root).is_err());
        fs::remove_dir_all(&root).unwrap();
    }

    #[test]
    fn hybrid_and_legacy_policy() {
        let gpus = [card(0x8086, 0x1916), card(0x10de, 0x134d)];
        assert_eq!(packages(&gpus), "");
        assert_eq!(vulkan(&gpus), "lib32-vulkan-intel");
        assert!(gpus[1].legacy_supported());
        assert!(!gpus[1].open_supported());
        assert_eq!(vulkan(&[card(0x10de, 0x134d)]), "lib32-vulkan-nouveau");
    }

    #[test]
    fn modern_and_other_policy() {
        assert_eq!(
            packages(&[card(0x10de, 0x1e00)]),
            "nvidia-open-dkms nvidia-utils"
        );
        assert_eq!(packages(&[card(0x10de, 0x1e00), card(0x10de, 0x133f)]), "");
        assert_eq!(vulkan(&[card(0x1002, 0x1234)]), "lib32-vulkan-radeon");
        assert_eq!(packages(&[]), "");
        assert_eq!(vulkan(&[card(0x1234, 1)]), "");
    }
}
