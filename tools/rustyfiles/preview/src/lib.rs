#![forbid(unsafe_code)]
pub mod drives;
pub mod operations;
pub mod preview;
pub mod trash;
use rf_core::{Entry, EntryKind, entry::attrs};
use std::{borrow::Cow, ffi::OsStr, os::unix::ffi::OsStrExt};
use std::{
    fs, io,
    path::{Path, PathBuf},
};

#[derive(Debug)]
pub struct Item {
    pub path: PathBuf,
    pub model: Entry,
    pub openable: bool,
}

// Names that aren't UTF-8 are shown escaped ("a\xFF"), so two of them never look alike.
pub fn display_name(name: &OsStr) -> Cow<'_, str> {
    match name.to_str() {
        Some(text) => Cow::Borrowed(text),
        None => Cow::Owned(format!("{name:?}")),
    }
}

// Keep the original PathBuf; the upstream display model is UTF-8 only.
pub fn listing(dir: &Path, hidden: bool, query: &str) -> io::Result<Vec<Item>> {
    let mut rows = Vec::new();
    let filter = rf_core::entry::Filter {
        show_hidden: hidden,
        dot_hidden: true,
        query: query.to_owned(),
        ..Default::default()
    };
    for item in fs::read_dir(dir)? {
        let item = item?;
        let path = item.path();
        let raw = item.file_name();
        let name = display_name(&raw);
        let meta = match fs::symlink_metadata(&path) {
            Ok(meta) => Some(meta),
            // Deleted since read_dir.
            Err(e) if e.kind() == io::ErrorKind::NotFound => continue,
            // One unreadable entry must not hide the rest of the folder.
            Err(_) => None,
        };
        let link = meta.as_ref().is_some_and(|m| m.file_type().is_symlink());
        let target = if link { fs::metadata(&path).ok() } else { None };
        let effective = target.as_ref().or(meta.as_ref());
        let is_dir = effective.is_some_and(|m| m.is_dir());
        let is_file = effective.is_some_and(|m| m.is_file());
        let size = effective.map_or(0, |m| if is_dir { 0 } else { m.len() });
        let mut flags = if is_dir { attrs::DIRECTORY } else { 0 };
        if raw.as_bytes().starts_with(b".") {
            flags |= attrs::HIDDEN;
        }
        if link {
            flags |= attrs::REPARSE_POINT;
        }
        let kind = if is_dir {
            EntryKind::Dir
        } else {
            EntryKind::File
        };
        let mut model = Entry::new(&name, kind, size, 0, 0, flags);
        model.link = link;
        if filter.accepts(&model) {
            rows.push(Item {
                path,
                model,
                openable: is_file || is_dir,
            });
        }
    }
    rows.sort_by(|a, b| {
        b.model
            .is_dir()
            .cmp(&a.model.is_dir())
            .then_with(|| a.model.name.cmp(&b.model.name))
            .then_with(|| a.path.cmp(&b.path))
    });
    Ok(rows)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{ffi::OsString, os::unix::ffi::OsStringExt};
    #[test]
    fn preserves_raw_names_and_filters_hidden() {
        let dir = std::env::temp_dir().join(format!("reybox-preview-{}", std::process::id()));
        fs::create_dir(&dir).unwrap();
        let raw = dir.join(OsString::from_vec(vec![b'x', 255]));
        fs::write(&raw, b"data").unwrap();
        fs::write(dir.join(".hidden"), b"data").unwrap();
        let rows = listing(&dir, false, "").unwrap();
        assert_eq!(rows.len(), 1);
        assert_eq!(rows[0].path, raw);
        assert_ne!(
            display_name(OsStr::from_bytes(b"x\xff")),
            display_name(OsStr::from_bytes(b"x\xfe"))
        );
        assert!(rows[0].model.name.contains("xFF"));
        assert_eq!(listing(&dir, true, "").unwrap().len(), 2);
        assert_eq!(listing(&dir, true, "hidden").unwrap().len(), 1);
        fs::remove_dir_all(dir).unwrap();
    }
}
