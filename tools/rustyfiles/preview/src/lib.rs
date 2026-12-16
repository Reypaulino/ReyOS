#![forbid(unsafe_code)]
pub mod operations;
use rf_core::{Entry, EntryKind, entry::attrs};
use std::{fs, io, path::{Path, PathBuf}};

#[derive(Debug)]
pub struct Item {
    pub path: PathBuf,
    pub model: Entry,
    pub openable: bool,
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
        let name = raw.to_string_lossy();
        let meta = fs::symlink_metadata(&path)?;
        let link = meta.file_type().is_symlink();
        let target = if link { fs::metadata(&path).ok() } else { None };
        let effective = target.as_ref().unwrap_or(&meta);
        let is_dir = effective.is_dir();
        let mut flags = if is_dir { attrs::DIRECTORY } else { 0 };
        if name.starts_with('.') { flags |= attrs::HIDDEN; }
        if link { flags |= attrs::REPARSE_POINT; }
        let mut model = Entry::new(&name, if is_dir { EntryKind::Dir } else { EntryKind::File },
            if is_dir { 0 } else { effective.len() }, 0, 0, flags);
        model.link = link;
        if filter.accepts(&model) {
            rows.push(Item { path, model, openable: effective.is_file() || is_dir });
        }
    }
    rows.sort_by(|a,b| b.model.is_dir().cmp(&a.model.is_dir())
        .then_with(|| a.model.name.cmp(&b.model.name))
        .then_with(|| a.path.cmp(&b.path)));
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
        assert_eq!(listing(&dir, true, "").unwrap().len(), 2);
        assert_eq!(listing(&dir, true, "hidden").unwrap().len(), 1);
        fs::remove_dir_all(dir).unwrap();
    }
}
