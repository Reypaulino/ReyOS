// Diagnostic hints only. Firmware and signing-key trust are not inferred.
use std::fs;
use std::path::Path;

fn flag(value: Option<bool>) -> &'static str {
    match value {
        Some(true) => "observed",
        Some(false) => "not-observed",
        None => "unknown",
    }
}
fn secure_boot(bytes: &[u8]) -> Option<bool> {
    // efivarfs starts with four attribute bytes then the one-byte value.
    match bytes.get(4) {
        Some(1) => Some(true),
        Some(0) => Some(false),
        _ => None,
    }
}

fn observed_dir(path: &str) -> Option<bool> {
    Some(fs::read_dir(path).ok()?.next().is_some())
}
fn file_matches(path: &str, test: impl FnOnce(&str) -> bool) -> Option<bool> {
    Some(test(fs::read_to_string(path).ok()?.trim()))
}
pub fn report() -> String {
    let uefi = Path::new("/sys/firmware/efi").is_dir();
    let sb = fs::read("/sys/firmware/efi/efivars/SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c")
        .ok()
        .and_then(|b| secure_boot(&b));
    let tpm = file_matches("/sys/class/tpm/tpm0/tpm_version_major", |s| s == "2");
    let iommu = observed_dir("/sys/kernel/iommu_groups");
    let lockdown = file_matches("/sys/kernel/security/lockdown", |s| {
        s.contains("[integrity]")
    });
    let bpf = file_matches("/sys/kernel/security/lsm", |s| {
        s.split(',').any(|name| name == "bpf")
    });
    let kexec = file_matches("/proc/sys/kernel/kexec_load_disabled", |s| s == "1");
    format!(concat!("{{\"schema\":1,\"uefi\":{},\"secureBoot\":\"{}\",\"tpm2\":\"{}\",",
        "\"iommuGroups\":\"{}\",\"lockdownIntegrity\":\"{}\",\"bpfLsm\":\"{}\",\"kexecDisabled\":\"{}\",",
        "\"epicKeyTrust\":\"not-verified\",\"measuredBoot\":\"not-verified\",\"gameSupport\":\"not-verified\"}}"),
        uefi, flag(sb), flag(tpm), flag(iommu), flag(lockdown), flag(bpf), flag(kexec))
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn efivar_attributes_are_not_the_value() {
        assert_eq!(secure_boot(&[7, 0, 0, 0, 1]), Some(true));
        assert_eq!(secure_boot(&[7, 0, 0, 0, 0]), Some(false));
        assert_eq!(secure_boot(&[7, 0, 0, 0]), None);
    }
}
