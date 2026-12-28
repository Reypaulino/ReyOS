//! The trash in the user's home folder, read directly (freedesktop.org trash spec 1.0):
//! `files/NAME` is the deleted file and `info/NAME.trashinfo` says where it was.
//! GIO's trash:/// would need gvfs, which ReyOS doesn't ship. Each USB stick or other
//! drive has a trash of its own; those are not listed here.
use crate::display_name;
use gtk::glib;
use std::{
    ffi::{OsStr, OsString},
    fs,
    io::{self, Read},
    os::{
        fd::AsRawFd,
        unix::{
            ffi::{OsStrExt, OsStringExt},
            fs::{MetadataExt, OpenOptionsExt},
        },
    },
    path::{Component, Path, PathBuf},
    sync::{Mutex, MutexGuard, PoisonError},
};

const INFO_BYTES: usize = 64 * 1024;

#[derive(Clone, Debug, PartialEq)]
pub struct Entry {
    /// Its name inside `files`; can differ from the original name.
    pub stored: OsString,
    /// Where it was, if the trash still knows.
    pub original: Option<PathBuf>,
    /// "2026-12-28 01:02", or empty.
    pub deleted: String,
    pub is_dir: bool,
    pub size: u64,
    /// Device, inode and modification time: tells whether a name still holds the same file.
    id: (u64, u64, i64, i64),
    /// The .trashinfo as it was read.
    info: Option<Vec<u8>>,
}

impl Entry {
    pub fn name(&self) -> String {
        let name = self.original.as_deref().and_then(Path::file_name);
        display_name(name.unwrap_or(&self.stored)).into_owned()
    }
    /// The folder it was in, for showing.
    pub fn folder(&self) -> Option<String> {
        let folder = self.original.as_deref()?.parent()?;
        Some(display_name(folder.as_os_str()).into_owned())
    }
}

/// `~/.local/share/Trash`
pub fn home_trash() -> PathBuf {
    glib::user_data_dir().join("Trash")
}

/// One change at a time: a folder must not be restored while it is being deleted.
static CHANGING: Mutex<()> = Mutex::new(());

fn changing() -> MutexGuard<'static, ()> {
    CHANGING.lock().unwrap_or_else(PoisonError::into_inner)
}

/// The opened trash. Everything goes through these folders, so swapping one for a link
/// meanwhile can't lead to files that aren't trash.
struct Trash {
    files: fs::File,
    /// Missing: the files are still listed, from an unknown folder.
    info: Option<fs::File>,
}

fn open_dir(path: &Path) -> io::Result<fs::File> {
    fs::OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_DIRECTORY | libc::O_NOFOLLOW)
        .open(path)
        .map_err(|e| match e.raw_os_error() {
            Some(libc::ELOOP | libc::ENOTDIR) => io::Error::other(format!(
                "{} is a link or not a folder. Use Dolphin for this Trash.",
                path.display()
            )),
            _ => e,
        })
}

fn inside(dir: &fs::File, name: impl AsRef<Path>) -> PathBuf {
    Path::new("/proc/self/fd")
        .join(dir.as_raw_fd().to_string())
        .join(name)
}

impl Trash {
    fn open(path: &Path) -> io::Result<Self> {
        let base = open_dir(path)?;
        Ok(Self {
            files: open_dir(&inside(&base, "files"))?,
            info: match open_dir(&inside(&base, "info")) {
                Err(e) if e.kind() == io::ErrorKind::NotFound => None,
                info => Some(info?),
            },
        })
    }
    fn file(&self, stored: &OsStr) -> PathBuf {
        inside(&self.files, stored)
    }
    fn info(&self, stored: &OsStr) -> Option<PathBuf> {
        let mut name = stored.to_os_string();
        name.push(".trashinfo");
        Some(inside(self.info.as_ref()?, name))
    }
    fn read_info(&self, stored: &OsStr) -> Option<Vec<u8>> {
        let mut data = Vec::new();
        fs::OpenOptions::new()
            .read(true)
            .custom_flags(libc::O_NONBLOCK | libc::O_NOFOLLOW)
            .open(self.info(stored)?)
            .and_then(|f| f.take(INFO_BYTES as u64 + 1).read_to_end(&mut data))
            .ok()?;
        Some(data)
    }
    fn unchanged(&self, entry: &Entry) -> io::Result<bool> {
        let meta = fs::symlink_metadata(self.file(&entry.stored))?;
        Ok(id(&meta) == entry.id && self.read_info(&entry.stored) == entry.info)
    }
    /// Its file is gone from the trash. Keeps the information of a newer one.
    fn forget(&self, entry: &Entry) {
        if entry.info.is_some()
            && self.read_info(&entry.stored) == entry.info
            && let Some(path) = self.info(&entry.stored)
        {
            let _ = fs::remove_file(path);
        }
    }
}

fn id(meta: &fs::Metadata) -> (u64, u64, i64, i64) {
    // Not the change time: deleting one hard link changes it for the others.
    (meta.dev(), meta.ino(), meta.mtime(), meta.mtime_nsec())
}

fn percent_decode(text: &[u8]) -> Option<Vec<u8>> {
    let mut out = Vec::with_capacity(text.len());
    let mut bytes = text.iter();
    while let Some(&b) = bytes.next() {
        if b == b'%' {
            let mut digit = || (*bytes.next()? as char).to_digit(16);
            out.push((digit()? * 16 + digit()?) as u8);
        } else {
            out.push(b);
        }
    }
    Some(out)
}

/// Original path and deletion time. A damaged, empty or too long file gives neither.
fn parse_info(data: &[u8]) -> (Option<PathBuf>, String) {
    let mut lines = data.split(|&b| b == b'\n').map(|l| l.trim_ascii_end());
    if data.len() > INFO_BYTES || lines.next() != Some(b"[Trash Info]") {
        return (None, String::new());
    }
    // The first of each key counts, right or wrong.
    let (mut path, mut date) = (None, None);
    for line in lines.take_while(|line| !line.starts_with(b"[")) {
        if let Some(value) = line.strip_prefix(b"Path=") {
            path.get_or_insert_with(|| percent_decode(value));
        } else if let Some(value) = line.strip_prefix(b"DeletionDate=") {
            date.get_or_insert(value);
        }
    }
    // Never follow a made-up path: absolute, no "..", and it must name something.
    let path = path
        .flatten()
        .map(|raw| PathBuf::from(OsString::from_vec(raw)))
        .filter(|p| {
            p.is_absolute()
                && p.file_name().is_some()
                && !p.as_os_str().as_bytes().contains(&0)
                && p.components().all(|c| c != Component::ParentDir)
        });
    let shape = |(i, b): (usize, &u8)| match i {
        4 | 7 => *b == b'-',
        10 => *b == b'T',
        13 => *b == b':',
        _ => b.is_ascii_digit(),
    };
    let date = date
        .and_then(|d| d.get(..16))
        .filter(|d| d.iter().enumerate().all(shape))
        .map(|d| String::from_utf8_lossy(d).replace('T', " "));
    (path, date.unwrap_or_default())
}

/// Newest first. No trash folder yet means an empty trash.
pub fn list(trash: &Path, query: &str) -> io::Result<Vec<Entry>> {
    let trash = match Trash::open(trash) {
        Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(Vec::new()),
        trash => trash?,
    };
    let query = query.to_lowercase();
    let mut entries = Vec::new();
    for item in fs::read_dir(inside(&trash.files, ""))? {
        let stored = item?.file_name();
        let meta = match fs::symlink_metadata(trash.file(&stored)) {
            Err(e) if e.kind() == io::ErrorKind::NotFound => continue,
            meta => meta?,
        };
        let info = trash.read_info(&stored);
        let (original, deleted) = parse_info(info.as_deref().unwrap_or_default());
        let entry = Entry {
            stored,
            original,
            deleted,
            is_dir: meta.is_dir(),
            size: if meta.is_dir() { 0 } else { meta.len() },
            id: id(&meta),
            info,
        };
        if entry.name().to_lowercase().contains(&query) {
            entries.push(entry);
        }
    }
    entries.sort_by(|a, b| {
        b.deleted
            .cmp(&a.deleted)
            .then_with(|| a.stored.cmp(&b.stored))
    });
    Ok(entries)
}

/// Put it back where it was, or into `home` when that isn't known. Never replaces
/// anything. Returns the new place.
pub fn restore(trash: &Path, entry: &Entry, home: &Path) -> Result<PathBuf, String> {
    let _changing = changing();
    let trash = Trash::open(trash).map_err(|e| e.to_string())?;
    match trash.unchanged(entry) {
        Ok(true) => {}
        Ok(false) => return Err("The Trash has changed. Look again, then Restore.".into()),
        Err(_) => return Err(format!("{} is no longer in the Trash", entry.name())),
    }
    let target = match &entry.original {
        Some(path) => path.clone(),
        None => home.join(&entry.stored),
    };
    let folder = target.parent().unwrap_or(home);
    if !folder.is_dir() {
        return Err(format!(
            "The folder {} is gone. Make it again, then Restore.",
            folder.display()
        ));
    }
    if fs::symlink_metadata(&target).is_ok() {
        return Err(format!(
            "{} already exists. Nothing was replaced.",
            target.display()
        ));
    }
    crate::operations::move_new(&trash.file(&entry.stored), &target)
        .map_err(|e| format!("Cannot restore {}: {e}", entry.name()))?;
    // Only after the file is back: without it the trash couldn't say where it was.
    trash.forget(entry);
    Ok(target)
}

/// Delete these entries for good. Only what the user was asked about: what was trashed
/// or changed meanwhile stays. Links are removed, never followed.
pub fn delete(trash: &Path, entries: &[Entry]) -> Result<(), String> {
    let _changing = changing();
    let trash = Trash::open(trash).map_err(|e| e.to_string())?;
    let (mut failed, mut reason) = (0, String::new());
    for entry in entries {
        let path = trash.file(&entry.stored);
        let result = match trash.unchanged(entry) {
            Ok(true) if entry.is_dir => fs::remove_dir_all(&path),
            Ok(true) => fs::remove_file(&path),
            Ok(false) => Err(io::Error::other("changed meanwhile, so it was kept")),
            // Restored or deleted by another program.
            Err(e) if e.kind() == io::ErrorKind::NotFound => continue,
            Err(e) => Err(e),
        };
        match result {
            Ok(()) => trash.forget(entry),
            Err(e) => {
                failed += 1;
                reason = format!("{}: {e}", entry.name());
            }
        }
    }
    match failed {
        0 => Ok(()),
        1 => Err(format!("1 item wasn't deleted. {reason}")),
        n => Err(format!("{n} items weren't deleted. {reason}")),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::{PermissionsExt, symlink};

    struct Fixture(PathBuf);
    impl Fixture {
        fn new(name: &str) -> Self {
            let dir = std::env::temp_dir().join(format!("reyfx-{name}-{}", std::process::id()));
            for sub in ["Trash/files", "Trash/info", "home"] {
                fs::create_dir_all(dir.join(sub)).unwrap();
            }
            Self(dir)
        }
        fn trash(&self) -> PathBuf {
            self.0.join("Trash")
        }
        fn home(&self) -> PathBuf {
            self.0.join("home")
        }
        fn info(&self, stored: &str, path: &str, date: &str) {
            let text = format!("[Trash Info]\nPath={path}\nDeletionDate={date}\n");
            fs::write(self.trash().join(format!("info/{stored}.trashinfo")), text).unwrap();
        }
        fn file(&self, stored: &str, path: &str, date: &str) {
            fs::write(self.trash().join("files").join(stored), stored).unwrap();
            self.info(stored, path, date);
        }
    }
    impl Drop for Fixture {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn info_is_decoded_and_odd_paths_are_refused() {
        let (path, date) = parse_info(
            b"[Trash Info]\nPath=/a/My%20caf%C3%A9%FF\nDeletionDate=2026-12-28T01:02:03\n",
        );
        assert_eq!(
            path.unwrap().as_os_str().as_bytes(),
            b"/a/My caf\xc3\xa9\xff"
        );
        assert_eq!(date, "2026-12-28 01:02");
        for bad in [
            "",
            "Path=/a/b",
            "[Trash Info]\nPath=a/b",
            "[Trash Info]\nPath=/a/../b",
            "[Trash Info]\nPath=/a/%2e%2e/b",
            "[Trash Info]\nPath=/",
            "[Trash Info]\nPath=/a/%0",
            "[Trash Info]\nPath=/a/%zz",
            "[Trash Info]\nPath=/a/%00b",
            "[Other]\nPath=/a/b",
            "[Trash Info]\n[Other]\nPath=/a/b",
            "[Trash Info]\nDeletionDate=yesterday, I think",
            "x\n[Trash Info]\nPath=/a/b",
            "[Trash Info]\nPath=/a/%zz\nPath=/a/b",
        ] {
            assert_eq!(parse_info(bad.as_bytes()), (None, String::new()), "{bad}");
        }
        let long = format!("[Trash Info]\nPath=/{}", "a".repeat(INFO_BYTES));
        assert_eq!(parse_info(long.as_bytes()).0, None);
    }

    #[test]
    fn lists_newest_first_and_filters() {
        let f = Fixture::new("list");
        assert!(list(&f.home(), "").unwrap().is_empty());
        f.file("old", "/x/old", "2026-01-01T00:00:00");
        f.file("new.2", "/x/New", "2026-02-01T00:00:00");
        fs::write(f.trash().join("files/lost"), "abc").unwrap();
        fs::write(f.trash().join("info/lost.trashinfo"), "").unwrap();
        let all = list(&f.trash(), "").unwrap();
        let names: Vec<_> = all.iter().map(Entry::name).collect();
        assert_eq!(names, ["New", "old", "lost"]);
        assert_eq!(all[0].folder().unwrap(), "/x");
        assert_eq!((all[2].folder(), all[2].size), (None, 3));
        assert_eq!(list(&f.trash(), "NEW").unwrap().len(), 1);
    }

    #[test]
    fn restore_puts_back_and_never_replaces() {
        let f = Fixture::new("restore");
        let (trash, home) = (f.trash(), f.home());
        let target = home.join("a b");
        let path = target.to_str().unwrap().replace(' ', "%20");
        f.file("a.2", &path, "2026-01-01T00:00:00");
        fs::write(&target, "newer").unwrap();
        let entry = list(&trash, "").unwrap().remove(0);
        assert!(
            restore(&trash, &entry, &home)
                .unwrap_err()
                .contains("already exists")
        );
        assert_eq!(fs::read(&target).unwrap(), b"newer");
        assert_eq!(list(&trash, "").unwrap().len(), 1);
        fs::remove_file(&target).unwrap();
        assert_eq!(restore(&trash, &entry, &home).unwrap(), target);
        assert_eq!(fs::read(&target).unwrap(), b"a.2");
        assert!(!trash.join("info/a.2.trashinfo").exists());
        assert!(
            restore(&trash, &entry, &home)
                .unwrap_err()
                .contains("no longer")
        );
        // Another file took the same name in the trash since it was shown.
        f.file("a.2", "/elsewhere/z", "2026-01-02T00:00:00");
        assert!(
            restore(&trash, &entry, &home)
                .unwrap_err()
                .contains("changed")
        );
    }

    #[test]
    fn restore_folders_missing_folders_and_unknown_places() {
        let f = Fixture::new("folders");
        let (trash, home) = (f.trash(), f.home());
        fs::create_dir(trash.join("files/dir")).unwrap();
        fs::write(trash.join("files/dir/in"), "x").unwrap();
        f.info(
            "dir",
            home.join("gone/dir").to_str().unwrap(),
            "2026-01-01T00:00:00",
        );
        let entry = list(&trash, "").unwrap().remove(0);
        assert!(entry.is_dir);
        assert!(
            restore(&trash, &entry, &home)
                .unwrap_err()
                .contains("is gone")
        );
        fs::create_dir(home.join("gone")).unwrap();
        // Not even an empty folder is replaced.
        fs::create_dir(home.join("gone/dir")).unwrap();
        assert!(restore(&trash, &entry, &home).is_err());
        fs::remove_dir(home.join("gone/dir")).unwrap();
        restore(&trash, &entry, &home).unwrap();
        assert!(home.join("gone/dir/in").exists());
        fs::write(trash.join("files/lost"), "x").unwrap();
        let entry = list(&trash, "").unwrap().remove(0);
        assert_eq!(restore(&trash, &entry, &home).unwrap(), home.join("lost"));
    }

    #[test]
    fn delete_takes_only_what_was_shown_and_follows_no_links() {
        let f = Fixture::new("delete");
        let trash = f.trash();
        fs::write(f.home().join("keep"), "x").unwrap();
        f.file("a", "/x/a", "2026-01-01T00:00:00");
        fs::create_dir(trash.join("files/dir")).unwrap();
        symlink(f.home(), trash.join("files/dir/link")).unwrap();
        symlink(f.home(), trash.join("files/link")).unwrap();
        let shown = list(&trash, "").unwrap();
        assert_eq!(shown.len(), 3);
        f.file("later", "/x/later", "2026-01-01T00:00:00");
        delete(&trash, &shown).unwrap();
        assert!(f.home().join("keep").exists());
        let left = list(&trash, "").unwrap();
        assert_eq!((left.len(), left[0].name()), (1, "later".to_string()));
        assert!(!trash.join("info/a.trashinfo").exists());
    }

    #[test]
    fn a_new_file_under_the_same_name_is_kept() {
        let f = Fixture::new("reused");
        let (trash, home) = (f.trash(), f.home());
        let same = home.join("a");
        f.file("a", same.to_str().unwrap(), "2026-01-01T00:00:00");
        let shown = list(&trash, "").unwrap();
        // Restored elsewhere, then another file trashed within the same minute.
        fs::rename(trash.join("files/a"), home.join("moved")).unwrap();
        f.file("a", same.to_str().unwrap(), "2026-01-01T00:00:00");
        assert!(delete(&trash, &shown).unwrap_err().contains("kept"));
        assert!(
            restore(&trash, &shown[0], &home)
                .unwrap_err()
                .contains("changed")
        );
        assert_eq!(list(&trash, "").unwrap().len(), 1);
        assert!(trash.join("info/a.trashinfo").exists());
        // Gone altogether: its information may already belong to a file on its way in.
        fs::remove_file(trash.join("files/a")).unwrap();
        delete(&trash, &shown).unwrap();
        assert!(trash.join("info/a.trashinfo").exists());
    }

    #[test]
    fn hard_links_are_deleted_and_missing_information_is_no_empty_trash() {
        let f = Fixture::new("hardlinks");
        let trash = f.trash();
        fs::write(trash.join("files/a"), "x").unwrap();
        fs::hard_link(trash.join("files/a"), trash.join("files/b")).unwrap();
        fs::remove_dir(trash.join("info")).unwrap();
        let shown = list(&trash, "").unwrap();
        assert_eq!((shown.len(), shown[0].folder()), (2, None));
        delete(&trash, &shown).unwrap();
        assert!(list(&trash, "").unwrap().is_empty());
    }

    #[test]
    fn delete_refuses_a_linked_trash_and_reports_failures() {
        let f = Fixture::new("refuse");
        fs::write(f.home().join("keep"), "x").unwrap();
        f.file("keep", "/x/keep", "2026-01-01T00:00:00");
        let shown = list(&f.trash(), "").unwrap();
        for sub in ["files", "info", ""] {
            let linked = f.0.join(format!("Linked{sub}"));
            if sub.is_empty() {
                symlink(f.trash(), &linked).unwrap();
            } else {
                fs::create_dir_all(linked.join("files")).unwrap();
                fs::create_dir_all(linked.join("info")).unwrap();
                fs::remove_dir(linked.join(sub)).unwrap();
                symlink(f.trash().join(sub), linked.join(sub)).unwrap();
            }
            assert!(list(&linked, "").unwrap_err().to_string().contains("link"));
            assert!(
                restore(&linked, &shown[0], &f.home())
                    .unwrap_err()
                    .contains("link")
            );
            assert!(delete(&linked, &shown).unwrap_err().contains("link"));
        }
        assert_eq!(list(&f.trash(), "").unwrap(), shown);
        delete(&f.trash(), &shown).unwrap();
        let locked = f.trash().join("files/locked");
        fs::create_dir(&locked).unwrap();
        fs::write(locked.join("in"), "x").unwrap();
        fs::set_permissions(&locked, fs::Permissions::from_mode(0o555)).unwrap();
        // root ignores the permission.
        if fs::write(locked.join("probe"), "x").is_err() {
            f.info("locked", "/x/locked", "2026-01-01T00:00:00");
            let shown = list(&f.trash(), "").unwrap();
            assert!(delete(&f.trash(), &shown).is_err());
            assert!(f.trash().join("info/locked.trashinfo").exists());
        }
        fs::set_permissions(&locked, fs::Permissions::from_mode(0o755)).unwrap();
    }
}
