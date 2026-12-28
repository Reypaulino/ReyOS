use reyremote::{
    bundled_engine, launch_with, local_id_with, Engine, Mode, Target, IPHONE_VIEWER, WEB_VIEWER,
};
use std::{
    fs,
    os::unix::fs::{symlink, PermissionsExt},
    path::Path,
};

#[test]
fn viewer_links_have_no_secrets() {
    assert_eq!(WEB_VIEWER, "https://rustdesk.com/web/");
    for url in [WEB_VIEWER, IPHONE_VIEWER] {
        assert!(url.starts_with("https://"));
        assert!(!url.contains(['?', '#', '@']));
    }
}

#[test]
fn bundle_is_relocatable_and_rejects_missing_or_external_files() {
    let dir = std::env::temp_dir().join(format!("reyremote test {}", std::process::id()));
    fs::create_dir(&dir).unwrap();
    let root = dir.join("engine");
    assert!(bundled_engine(Path::new(".")).is_none());
    assert!(bundled_engine(&dir).is_none());
    fs::create_dir_all(root.join("data/flutter_assets")).unwrap();
    fs::create_dir_all(root.join("lib")).unwrap();
    for file in [
        "lib/librustdesk.so",
        "lib/libflutter_linux_gtk.so",
        "lib/libapp.so",
        "data/icudtl.dat",
        "data/flutter_assets/NOTICES.Z",
    ] {
        fs::write(root.join(file), b"test").unwrap();
    }
    let exe = root.join("rustdesk");
    symlink("/bin/true", &exe).unwrap();
    assert!(bundled_engine(&dir).is_none());
    fs::remove_file(&exe).unwrap();
    fs::write(
        &exe,
        r#"#!/bin/sh
[ "$LD_LIBRARY_PATH" = "${0%/*}/lib" ] || exit 2
case "$1" in
--get-id) [ "$#" = 1 ] || exit 3; echo 123456789 ;;
--connect|--file-transfer) [ "$#" = 2 ] && [ "$2" = 987654321 ] || exit 4 ;;
*) exit 5 ;;
esac
"#,
    )
    .unwrap();
    fs::set_permissions(&exe, fs::Permissions::from_mode(0o700)).unwrap();
    let engine = bundled_engine(&dir).unwrap();
    assert_eq!(engine, Engine::Bundled(exe));
    assert_eq!(local_id_with(&engine).unwrap(), "123456789");
    for mode in [Mode::Desktop, Mode::Files] {
        let mut child = launch_with(&engine, &Target::parse("987654321").unwrap(), mode).unwrap();
        assert!(child.wait().unwrap().success());
    }
    for bad in ["a:b", "a;b", "a$b"] {
        let link = dir.join(bad);
        symlink(&dir, &link).unwrap();
        assert!(bundled_engine(&link).is_none(), "{bad}");
    }
    fs::remove_file(root.join("lib/libapp.so")).unwrap();
    assert!(bundled_engine(&dir).is_none());
    fs::remove_dir_all(dir).unwrap();
}
