//! Conservative local operations. Never overwrite an existing destination.
use std::{fs, io::{self, Read}, path::{Path, PathBuf}};
use gtk::{gio, prelude::*};

fn invalid(msg: &str) -> io::Error { io::Error::new(io::ErrorKind::InvalidInput, msg) }

pub fn child(dir: &Path, name: &str) -> io::Result<PathBuf> {
    let mut parts = Path::new(name).components();
    match (parts.next(), parts.next()) {
        (Some(std::path::Component::Normal(n)), None) if n == std::ffi::OsStr::new(name) => Ok(dir.join(n)),
        _ => Err(invalid("Enter a single filename")),
    }
}

// GIO defaults to no overwrite. NOFOLLOW_SYMLINKS copies the link, not its target.
// No cross-device fallback for moves: never delete a source after an uncertain copy.
pub fn transfer(src: &Path, dst: &Path, moving: bool) -> Result<(), String> {
    if !src.is_absolute() || !dst.is_absolute() || src == dst {
        return Err("Select distinct absolute paths".into());
    }
    let meta = fs::symlink_metadata(src).map_err(|e| e.to_string())?;
    if !meta.is_file() && !meta.file_type().is_symlink() {
        return Err("Preview supports regular files and symlinks only".into());
    }
    let from = gio::File::for_path(src);
    let to = gio::File::for_path(dst);
    let flags = gio::FileCopyFlags::NOFOLLOW_SYMLINKS;
    let cancel = gio::Cancellable::new();
    let result = if moving {
        from.move_(&to, flags | gio::FileCopyFlags::NO_FALLBACK_FOR_MOVE, Some(&cancel), None)
    } else {
        from.copy(&to, flags, Some(&cancel), None)
    };
    result.map_err(|e| e.to_string())
}

pub fn trash(src: &Path) -> Result<(), String> {
    gio::File::for_path(src).trash(gio::Cancellable::NONE).map_err(|e| e.to_string())
}

// Use the desktop trash backend rather than guessing freedesktop .trashinfo paths.
pub fn restore_trash() -> Result<(), String> {
    gio::AppInfo::launch_default_for_uri("trash:///", gio::AppLaunchContext::NONE)
        .map_err(|e| e.to_string())
}

// Explicitly limited to bounded text; no execution or external preview handlers.
pub fn text_preview(path: &Path) -> io::Result<String> {
    use std::os::unix::fs::OpenOptionsExt;
    let f = fs::OpenOptions::new().read(true)
        .custom_flags(libc::O_NONBLOCK | libc::O_NOFOLLOW).open(path)?;
    if !f.metadata()?.is_file() { return Err(invalid("Not a regular file")); }
    let mut data = Vec::new();
    f.take(65536).read_to_end(&mut data)?;
    if data.contains(&0) { return Err(invalid("Binary preview unavailable")); }
    let text = String::from_utf8(data).map_err(|_| invalid("Not UTF-8 text"))?;
    Ok(text)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn names_are_single_components() {
        for name in ["", ".", "..", "/tmp", "a/b", "a/"] {
            assert!(child(Path::new("/tmp"),name).is_err());
        }
        assert_eq!(child(Path::new("/tmp"),"hello.txt").unwrap(),Path::new("/tmp/hello.txt"));
    }
    #[test]
    fn copy_move_collision_preserves_contents() {
        let dir = std::env::temp_dir().join(format!("reybox-ops-{}",std::process::id()));
        fs::create_dir(&dir).unwrap();
        let a=dir.join("a"); let b=dir.join("b"); let c=dir.join("c");
        fs::write(&a,b"source").unwrap(); fs::write(&b,b"existing").unwrap();
        assert!(transfer(&a,&b,false).is_err());
        assert!(transfer(&a,&b,true).is_err());
        assert_eq!(fs::read(&a).unwrap(),b"source");
        assert_eq!(fs::read(&b).unwrap(),b"existing");
        transfer(&a,&c,false).unwrap(); assert_eq!(fs::read(&c).unwrap(),b"source");
        fs::remove_file(&c).unwrap();
        transfer(&a,&c,true).unwrap(); assert!(!a.exists());
        assert_eq!(fs::read(&c).unwrap(),b"source");
        fs::remove_dir_all(dir).unwrap();
    }
}
