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
