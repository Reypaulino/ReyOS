//! Conservative local operations. Never overwrite an existing destination.
use gtk::{gio, prelude::*};
use std::{
    fs,
    io::{self, Read},
    path::{Path, PathBuf},
};

const PREVIEW_BYTES: usize = 64 * 1024;

fn invalid(msg: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidInput, msg)
}

pub fn child(dir: &Path, name: &str) -> io::Result<PathBuf> {
    let mut parts = Path::new(name).components();
    match (parts.next(), parts.next()) {
        (Some(std::path::Component::Normal(n)), None) if n == std::ffi::OsStr::new(name) => {
            Ok(dir.join(n))
        }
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
    if moving {
        return move_new(src, dst);
    }
    gio::File::for_path(src)
        .copy(
            &gio::File::for_path(dst),
            gio::FileCopyFlags::NOFOLLOW_SYMLINKS,
            gio::Cancellable::NONE,
            None,
        )
        .map_err(|e| e.to_string())
}

/// Move a file, link or folder to a name that isn't taken, on the same drive only.
pub fn move_new(src: &Path, dst: &Path) -> Result<(), String> {
    use rustix::{fs, io::Errno};
    // The kernel itself refuses when the name is taken, also at the last moment.
    match fs::renameat_with(fs::CWD, src, fs::CWD, dst, fs::RenameFlags::NOREPLACE) {
        Ok(()) => return Ok(()),
        Err(Errno::EXIST) => return Err("That name is already taken".into()),
        Err(Errno::XDEV) => return Err("Moving to another drive isn't supported yet".into()),
        // Some network and FUSE drives don't know this; GIO then checks first.
        Err(Errno::INVAL | Errno::NOSYS | Errno::OPNOTSUPP) => {}
        Err(e) => return Err(e.to_string()),
    }
    gio::File::for_path(src)
        .move_(
            &gio::File::for_path(dst),
            gio::FileCopyFlags::NOFOLLOW_SYMLINKS | gio::FileCopyFlags::NO_FALLBACK_FOR_MOVE,
            gio::Cancellable::NONE,
            None,
        )
        .map_err(|e| e.to_string())
}

pub fn trash(src: &Path) -> Result<(), String> {
    gio::File::for_path(src)
        .trash(gio::Cancellable::NONE)
        .map_err(|e| e.to_string())
}

// Dolphin also shows the trash of USB sticks and other drives, which `trash` doesn't.
// On Plasma xdg-open hands trash:/ to it.
pub fn open_desktop_trash() -> Result<(), String> {
    let mut child = std::process::Command::new("xdg-open")
        .arg("trash:/")
        .spawn()
        .map_err(|e| format!("Cannot open the desktop trash: {e}"))?;
    std::thread::spawn(move || child.wait());
    Ok(())
}

// Follows a symlink, as opening it from the list does; the opened file must be regular.
// Explicitly limited to bounded text; no execution or external preview handlers.
pub fn text_preview(path: &Path) -> io::Result<String> {
    use std::os::unix::fs::OpenOptionsExt;
    let f = fs::OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NONBLOCK)
        .open(path)?;
    if !f.metadata()?.is_file() {
        return Err(invalid("Not a regular file"));
    }
    text_of(f).map(|(text, _)| text)
}

/// The start of an opened file, and whether there is more.
pub fn text_of(f: fs::File) -> io::Result<(String, bool)> {
    let mut data = Vec::new();
    f.take(PREVIEW_BYTES as u64 + 1).read_to_end(&mut data)?;
    let cut = data.len() > PREVIEW_BYTES;
    if data.contains(&0) {
        return Err(invalid("Binary preview unavailable"));
    }
    let mut text = match String::from_utf8(data) {
        Ok(text) => text,
        // Only a character split by the read limit is forgiven, never one broken in the file.
        Err(e) if cut && e.utf8_error().error_len().is_none() => {
            let end = e.utf8_error().valid_up_to();
            let mut data = e.into_bytes();
            data.truncate(end);
            String::from_utf8(data).map_err(|_| invalid("Not UTF-8 text"))?
        }
        Err(_) => return Err(invalid("Not UTF-8 text")),
    };
    let mut end = text.len().min(PREVIEW_BYTES);
    while !text.is_char_boundary(end) {
        end -= 1;
    }
    text.truncate(end);
    Ok((text, cut))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn names_are_single_components() {
        for name in ["", ".", "..", "/tmp", "a/b", "a/"] {
            assert!(child(Path::new("/tmp"), name).is_err());
        }
        assert_eq!(
            child(Path::new("/tmp"), "hello.txt").unwrap(),
            Path::new("/tmp/hello.txt")
        );
    }
    #[test]
    fn copy_move_collision_preserves_contents() {
        let dir = std::env::temp_dir().join(format!("reybox-ops-{}", std::process::id()));
        fs::create_dir(&dir).unwrap();
        let a = dir.join("a");
        let b = dir.join("b");
        let c = dir.join("c");
        fs::write(&a, b"source").unwrap();
        fs::write(&b, b"existing").unwrap();
        assert!(transfer(&a, &b, false).is_err());
        assert!(transfer(&a, &b, true).is_err());
        assert_eq!(fs::read(&a).unwrap(), b"source");
        assert_eq!(fs::read(&b).unwrap(), b"existing");
        transfer(&a, &c, false).unwrap();
        assert_eq!(fs::read(&c).unwrap(), b"source");
        fs::remove_file(&c).unwrap();
        transfer(&a, &c, true).unwrap();
        assert!(!a.exists());
        assert_eq!(fs::read(&c).unwrap(), b"source");
        fs::remove_dir_all(dir).unwrap();
    }
    #[test]
    fn preview_survives_a_cut_character() {
        let dir = std::env::temp_dir().join(format!("reybox-text-{}", std::process::id()));
        fs::create_dir(&dir).unwrap();
        let p = dir.join("t");
        fs::write(&p, format!("a{}", "é".repeat(40_000))).unwrap();
        assert_eq!(text_preview(&p).unwrap().len(), PREVIEW_BYTES - 1);
        fs::write(&p, b"short \xc3").unwrap();
        assert!(text_preview(&p).is_err());
        // Exactly 64 KiB, nothing cut: the broken ending is the file's own.
        let mut whole = vec![b'a'; PREVIEW_BYTES - 1];
        whole.push(0xc3);
        fs::write(&p, &whole).unwrap();
        assert!(text_preview(&p).is_err());
        // Same, followed by more text: still malformed.
        whole.push(b'a');
        fs::write(&p, &whole).unwrap();
        assert!(text_preview(&p).is_err());
        fs::write(&p, b"linked").unwrap();
        std::os::unix::fs::symlink(&p, dir.join("link")).unwrap();
        assert_eq!(text_preview(&dir.join("link")).unwrap(), "linked");
        fs::write(&p, b"bin\0ary").unwrap();
        assert!(text_preview(&p).is_err());
        fs::remove_dir_all(dir).unwrap();
    }
}
