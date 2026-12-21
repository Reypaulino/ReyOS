use crate::{invalid, quote};
use std::fs;
use std::io;
use std::path::Path;

fn mountpoints(text: &str, number: &str) -> Vec<String> {
    text.lines()
        .filter_map(|line| {
            let fields = line.split_whitespace().collect::<Vec<_>>();
            if fields.len() >= 6 && fields[2] == number {
                Some(fields[4].to_owned())
            } else {
                None
            }
        })
        .collect()
}

fn partition_report(sys: &Path, mountinfo: &str, swaps: &str) -> io::Result<String> {
    let mut paths = fs::read_dir(sys)?
        .filter_map(Result::ok)
        .map(|entry| entry.path())
        .collect::<Vec<_>>();
    paths.sort();
    let mut rows = Vec::new();
    for path in paths {
        if !path.join("partition").is_file() {
            continue;
        }
        let Some(name) = path.file_name().and_then(|name| name.to_str()) else {
            continue;
        };
        let dev = format!("/dev/{name}");
        let number = fs::read_to_string(path.join("dev"))?.trim().to_owned();
        let size = fs::read_to_string(path.join("size"))?
            .trim()
            .parse::<u64>()
            .ok()
            .and_then(|n| n.checked_mul(512))
            .ok_or_else(|| invalid("invalid partition size"))?;
        let ro = match fs::read_to_string(path.join("ro"))?.trim() {
            "0" => false,
            "1" => true,
            _ => return Err(invalid("invalid read-only flag")),
        };
        let mounted = mountpoints(mountinfo, &number);
        let mut holders = fs::read_dir(path.join("holders"))?
            .filter_map(Result::ok)
            .map(|entry| entry.file_name().to_string_lossy().into_owned())
            .collect::<Vec<_>>();
        holders.sort();
        let swap = swaps
            .lines()
            .skip(1)
            .filter_map(|line| line.split_whitespace().next())
            .any(|source| {
                source == dev || fs::canonicalize(source).ok().as_deref() == Some(Path::new(&dev))
            });
        let busy = ro || !mounted.is_empty() || !holders.is_empty() || swap;
        let array = |strings: &[String]| {
            strings
                .iter()
                .map(|s| quote(s))
                .collect::<Vec<_>>()
                .join(",")
        };
        rows.push(format!("{{\"device\":{},\"bytes\":{},\"readOnly\":{},\"mountpoints\":[{}],\"holders\":[{}],\"swap\":{},\"busyObserved\":{}}}",
            quote(&dev), size, ro, array(&mounted), array(&holders), swap, busy));
    }
    Ok(format!("{{\"schema\":1,\"scope\":\"current mount namespace; not authorization to resize\",\"partitions\":[{}]}}", rows.join(",")))
}

pub fn report() -> io::Result<String> {
    partition_report(
        Path::new("/sys/class/block"),
        &fs::read_to_string("/proc/self/mountinfo")?,
        &fs::read_to_string("/proc/swaps")?,
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn reports_mount_holder_swap_and_readonly_without_writes() {
        let stamp = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let root =
            std::env::temp_dir().join(format!("reyos-partitions-{}-{stamp}", std::process::id()));
        fs::create_dir(&root).unwrap();
        struct Cleanup(std::path::PathBuf);
        impl Drop for Cleanup {
            fn drop(&mut self) {
                let _ = fs::remove_dir_all(&self.0);
            }
        }
        let _cleanup = Cleanup(root.clone());
        for (name, number, ro) in [("sda1", "8:1", "0"), ("sda2", "8:2", "1")] {
            let path = root.join(name);
            fs::create_dir_all(path.join("holders")).unwrap();
            fs::write(path.join("partition"), "1").unwrap();
            fs::write(path.join("dev"), number).unwrap();
            fs::write(path.join("size"), "2048").unwrap();
            fs::write(path.join("ro"), ro).unwrap();
        }
        fs::create_dir(root.join("sda1/holders/dm-0")).unwrap();
        let report = partition_report(
            &root,
            "1 2 8:1 / /mnt/ubuntu rw - ext4 /dev/sda1 rw",
            "Filename Type Size Used Priority\n/dev/sda2 partition 100 0 -2",
        )
        .unwrap();
        assert!(report.contains(r#""device":"/dev/sda1","bytes":1048576,"readOnly":false,"mountpoints":["/mnt/ubuntu"],"holders":["dm-0"],"swap":false,"busyObserved":true"#));
        assert!(report.contains(r#""device":"/dev/sda2","bytes":1048576,"readOnly":true,"mountpoints":[],"holders":[],"swap":true,"busyObserved":true"#));
    }

    #[test]
    fn mount_detection_is_device_specific() {
        let info = "1 2 8:1 / /mnt/ubuntu rw - ext4 /dev/sda1 rw\n2 2 8:10 / /mnt/other rw - ext4 /dev/sda10 rw";
        assert_eq!(mountpoints(info, "8:1"), ["/mnt/ubuntu"]);
        assert!(mountpoints(info, "8:2").is_empty());
    }
}
