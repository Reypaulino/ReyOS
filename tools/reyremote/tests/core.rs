use reyremote::{
    is_tailnet, launch_with, parse_tailnet, read_command, select_engine, Engine, Mode, Store,
    Target,
};
use std::{
    fs,
    net::Ipv4Addr,
    path::Path,
    time::{Duration, SystemTime, UNIX_EPOCH},
};

/// Held by tests that start programs: a script can't be started while a copy of this
/// process, about to start something else, still has it open for writing.
static STARTS: std::sync::Mutex<()> = std::sync::Mutex::new(());
fn alone() -> std::sync::MutexGuard<'static, ()> {
    STARTS.lock().unwrap_or_else(|e| e.into_inner())
}
fn scratch(label: &str) -> std::path::PathBuf {
    let p = std::env::temp_dir().join(format!(
        "reyremote-test-{label}-{}-{}",
        std::process::id(),
        SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos()
    ));
    fs::create_dir(&p).unwrap();
    p
}

#[test]
fn target_validation() {
    assert_eq!(Target::parse("123 456 789").unwrap().value(), "123456789");
    assert_eq!(
        Target::parse("100.90.20.1").unwrap().route(),
        "Tailscale IPv4"
    );
    assert_eq!(
        Target::parse("192.168.0.1").unwrap().route(),
        "Private LAN IPv4"
    );
    for invalid in [
        "--password",
        "abc;echo",
        "1.2.3.4",
        "100.128.1.2",
        "https://bad.test",
        "192.168.0.1:21118",
        "123\n456789",
        "123456;whoami",
        "127.0.0.1",
        "0.0.0.0",
        "",
    ] {
        assert!(Target::parse(invalid).is_err(), "{invalid}");
    }
    assert!(is_tailnet(Ipv4Addr::new(100, 64, 0, 1)));
    assert!(is_tailnet(Ipv4Addr::new(100, 127, 255, 255)));
    assert!(!is_tailnet(Ipv4Addr::new(100, 63, 255, 255)));
}
#[test]
fn store_roundtrip_and_duplicate_rejection() {
    let dir = scratch("store");
    let file = dir.join("config/devices.json");
    let t = Target::parse("123456789").unwrap();
    let mut s = Store::default();
    s.add("Office", "Home", t.clone()).unwrap();
    assert!(s.add("Duplicate", "", t.clone()).is_err());
    s.devices[0].favorite = true;
    s.devices[0].last_requested = Some(42);
    s.save(&file).unwrap();
    let loaded = Store::load(&file).unwrap();
    assert_eq!(loaded.devices, s.devices);
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        assert_eq!(
            fs::metadata(&file).unwrap().permissions().mode() & 0o777,
            0o600
        );
    }
    fs::remove_dir_all(dir).unwrap();
}
#[test]
fn host_switch_survives_saving_devices() {
    use reyremote::{auto_host, set_auto_host};
    let dir = scratch("switch");
    let file = dir.join("config/devices.json");
    assert!(auto_host(&file)); // first start
    set_auto_host(&file, true).unwrap();
    set_auto_host(&file, false).unwrap();
    Store::default().save(&file).unwrap();
    assert!(!auto_host(&file));
    set_auto_host(&file, true).unwrap();
    assert!(auto_host(&file));
    assert!(!auto_host(&file.join("x"))); // can't be told: a file as folder
    fs::remove_dir_all(dir).unwrap();
}
#[cfg(unix)]
#[test]
fn running_host_is_told_from_helpers_and_other_installations() {
    use reyremote::{running_host, RunningHost};
    use std::os::unix::fs::MetadataExt;
    let dir = scratch("proc");
    let uid = fs::metadata(&dir).unwrap().uid();
    let add = |pid: &str, args: &str, cgroup: &str| {
        let p = dir.join(pid);
        fs::create_dir_all(&p).unwrap();
        fs::write(p.join("cmdline"), args).unwrap();
        fs::write(p.join("cgroup"), cgroup).unwrap();
    };
    let ours = Engine::Bundled("/x/engine/rustdesk".into());
    add("self", "rustdesk\0", "");
    add("1", "", "");
    add("2", "/x/rustdesk\0--tray\0", "");
    add("3", "/x/rustdesk\0--connect\x00100.70.4.3\0", "");
    add("4", "/x/rustdesk\0--cm\0", "");
    add("5", "vim\0rustdesk\0", "");
    assert_eq!(running_host(&dir, uid, &ours), None);
    let scope = "0::/user.slice/app-flatpak-com.rustdesk.RustDesk-77.scope\n";
    add("6", "rustdesk\0", scope);
    assert_eq!(
        running_host(&dir, uid, &ours),
        Some((RunningHost::Other, 6))
    );
    let flatpak = Engine::Flatpak("/usr/bin/flatpak".into());
    assert_eq!(
        running_host(&dir, uid, &flatpak),
        Some((RunningHost::Ours, 6))
    );
    #[cfg(unix)]
    std::os::unix::fs::symlink("/app/share/rustdesk/rustdesk", dir.join("6/exe")).unwrap();
    fs::write(dir.join("6/cgroup"), "").unwrap(); // told by its path alone
    assert_eq!(
        running_host(&dir, uid, &ours),
        Some((RunningHost::Other, 6))
    );
    add("8", "/x/rustdesk\0--quick_support\0", "");
    assert_eq!(running_host(&dir, uid, &ours), Some((RunningHost::Ours, 8)));
    fs::remove_dir_all(dir.join("8")).unwrap();
    add("7", "/x/engine/rustdesk\0", "0::/app.slice/x.service\n");
    assert_eq!(running_host(&dir, uid, &ours), Some((RunningHost::Ours, 7)));
    assert_eq!(running_host(&dir, uid + 1, &ours), None);
    fs::remove_dir_all(dir).unwrap();
}
#[test]
fn parallel_updates_keep_every_change() {
    let dir = scratch("parallel");
    let file = dir.join("devices.json");
    std::thread::scope(|scope| {
        for i in 0..12 {
            let file = &file;
            scope.spawn(move || {
                let target = Target::parse(&format!("10000000{i}")).unwrap();
                // On a busy disk the others can hold the lock for longer than one waits.
                while let Err(e) =
                    Store::update(file, |s| s.add(&format!("PC {i}"), "", target.clone()))
                {
                    assert!(e.contains("busy"), "{e}");
                }
            });
        }
    });
    assert_eq!(Store::load(&file).unwrap().devices.len(), 12);
    let lock = fs::File::open(file.with_extension("lock")).unwrap();
    lock.lock().unwrap();
    assert!(Store::update(&file, |_| Ok(())).is_err()); // held elsewhere: gives up
    drop(lock);
    fs::write(&file, "{broken").unwrap();
    assert!(Store::update(&file, |_| Ok(())).is_err());
    assert_eq!(fs::read_to_string(&file).unwrap(), "{broken");
    fs::remove_dir_all(dir).unwrap();
}
#[test]
fn refuses_corrupt_config_without_overwriting() {
    let dir = scratch("corrupt");
    let file = dir.join("devices.json");
    let bad =
        r#"{"devices":[{"name":"Invalid","target":{"type":"rust_desk_id","value":"--password"}}]}"#;
    fs::write(&file, bad).unwrap();
    assert!(Store::load(&file).is_err());
    assert_eq!(fs::read_to_string(&file).unwrap(), bad);
    fs::remove_dir_all(dir).unwrap();
}
#[test]
fn tailnet_json_filters_and_sorts() {
    let input=br#"{"BackendState":"Running","Peer":{
        "one":{"HostName":"offline","OS":"linux","TailscaleIPs":["100.66.2.1"],"Online":false},
        "two":{"HostName":"work","OS":"windows","TailscaleIPs":["fd7a:115c:a1e0::a","100.70.4.3"],"Online":true},
        "three":{"HostName":"external","TailscaleIPs":["192.168.1.10"],"Online":true},
        "four":{"DNSName":"office.example.ts.net.","TailscaleIPs":["100.64.0.3"],"Online":true},
        "five":{"HostName":"null","TailscaleIPs":null,"Online":true}
    }}"#;
    let list = parse_tailnet(input).unwrap();
    assert_eq!(list.len(), 3);
    assert_eq!(list[0].name, "office.example.ts.net");
    assert_eq!(list[1].name, "work");
    assert!(!list[2].online);
    assert!(parse_tailnet(br#"{"BackendState":"NeedsLogin","Peer":null}"#).is_err());
    assert!(parse_tailnet(b"not json").is_err());
    assert!(parse_tailnet(br#"{"BackendState":"Running","Peer":null}"#)
        .unwrap()
        .is_empty());
}
#[cfg(unix)]
#[test]
fn exact_launch_arguments_without_password() {
    let _alone = alone();
    use std::os::unix::fs::PermissionsExt;
    let dir = scratch("launch");
    let file = dir.join("mock-rustdesk");
    let output = dir.join("args");
    fs::write(
        &file,
        format!(
            "#!/bin/sh\nprintf '%s\\n' \"$@\" > '{}'\n",
            output.display()
        ),
    )
    .unwrap();
    fs::set_permissions(&file, fs::Permissions::from_mode(0o700)).unwrap();
    let native = Engine::Native(file.clone());
    let target = Target::parse("100.70.4.3").unwrap();
    let mut child = launch_with(&native, &target, Mode::Desktop).unwrap();
    assert!(child.wait().unwrap().success());
    assert_eq!(
        fs::read_to_string(&output).unwrap(),
        "--connect\n100.70.4.3\n"
    );
    let mut child = launch_with(&native, &target, Mode::Files).unwrap();
    assert!(child.wait().unwrap().success());
    assert_eq!(
        fs::read_to_string(&output).unwrap(),
        "--file-transfer\n100.70.4.3\n"
    );
    assert!(launch_with(
        &native,
        &Target::RustDeskId("--password".into()),
        Mode::Desktop
    )
    .is_err());
    let mut child = launch_with(&Engine::Flatpak(file), &target, Mode::Desktop).unwrap();
    assert!(child.wait().unwrap().success());
    assert_eq!(
        fs::read_to_string(&output).unwrap(),
        "run\ncom.rustdesk.RustDesk\n--connect\n100.70.4.3\n"
    );
    fs::remove_dir_all(dir).unwrap();
}
#[test]
fn engine_prefers_native_and_needs_the_flatpak_app_installed() {
    let dir = scratch("engine");
    let native = Some("/usr/bin/rustdesk".into());
    let flatpak = Some("/usr/bin/flatpak".into());
    let roots = [dir.join("user"), dir.join("system")];
    assert_eq!(select_engine(None, flatpak.clone(), &roots), None);
    let app = roots[1].join("app/com.rustdesk.RustDesk/current/active");
    fs::create_dir_all(&app).unwrap();
    assert_eq!(select_engine(None, flatpak.clone(), &roots), None); // leftover folder
    fs::write(app.join("metadata"), "").unwrap();
    assert_eq!(select_engine(None, None, &roots), None);
    assert_eq!(
        select_engine(None, flatpak.clone(), &roots),
        Some(Engine::Flatpak("/usr/bin/flatpak".into()))
    );
    assert_eq!(
        select_engine(native, flatpak, &roots),
        Some(Engine::Native("/usr/bin/rustdesk".into()))
    );
    fs::remove_dir_all(dir).unwrap();
}
#[cfg(unix)]
#[test]
fn bounded_command_timeout_and_errors() {
    let _alone = alone();
    assert_eq!(
        read_command(Path::new("/bin/echo"), &["hello"], Duration::from_secs(1)).unwrap(),
        b"hello\n"
    );
    assert!(read_command(Path::new("/bin/false"), &[], Duration::from_secs(1)).is_err());
    let t = std::time::Instant::now();
    assert!(read_command(Path::new("/bin/sleep"), &["4"], Duration::from_millis(80)).is_err());
    assert!(t.elapsed() < Duration::from_secs(2));
}

#[test]
fn only_a_confirmed_id_counts() {
    use reyremote::id_confirmed;
    assert!(id_confirmed(
        "enc_id = 'x'\nkey_confirmed = true\n\n[keys_confirmed]\nrs-ny = true\n".as_bytes()
    )
    .unwrap());
    let list =
        "enc_id = 'x'\nkey_pair = [\n    [\n    1,\n],\n[\n    2,\n],\n]\nkey_confirmed = true\n";
    assert!(id_confirmed(list.as_bytes()).unwrap());
    for no in [
        "",
        "key_confirmed = false\n[keys_confirmed]\nrs-ny = true\n",
        "[other]\nkey_confirmed = true\n",
        "not_key_confirmed = true\n",
    ] {
        assert!(!id_confirmed(no.as_bytes()).unwrap(), "{no}");
    }
    assert!(id_confirmed(&b"\xff\n"[..]).is_err()); // unreadable is not "not confirmed"
}
#[cfg(unix)]
#[test]
fn local_id_native_and_flatpak_use_only_get_id() {
    let _alone = alone();
    use reyremote::local_id_with;
    use std::os::unix::fs::PermissionsExt;
    let dir = scratch("local-id");
    let native = dir.join("rustdesk");
    let flatpak = dir.join("flatpak");
    fs::write(
        &native,
        "#!/bin/sh\n[ \"$#\" = 1 ] && [ \"$1\" = --get-id ] || exit 17\nprintf '123456789\\n'\n",
    )
    .unwrap();
    fs::write(&flatpak, "#!/bin/sh\n[ \"$#\" = 3 ] && [ \"$1\" = run ] && [ \"$2\" = com.rustdesk.RustDesk ] && [ \"$3\" = --get-id ] || exit 17\nprintf '987654321\\n'\n").unwrap();
    for p in [&native, &flatpak] {
        fs::set_permissions(p, fs::Permissions::from_mode(0o700)).unwrap();
    }
    assert_eq!(
        local_id_with(&Engine::Native(native.clone())).unwrap(),
        "123456789"
    );
    assert_eq!(
        local_id_with(&Engine::Flatpak(flatpak)).unwrap(),
        "987654321"
    );
    for bad in [
        "",
        "0",
        "000000000",
        "192.168.1.2",
        "123 456789",
        "--password",
        "123456789\\n987654321",
        "not found",
    ] {
        fs::write(&native, format!("#!/bin/sh\nprintf '%b\\n' '{}'\n", bad)).unwrap();
        assert!(
            local_id_with(&Engine::Native(native.clone())).is_err(),
            "{bad}"
        );
    }
    fs::remove_dir_all(dir).unwrap();
}

#[test]
fn screen_approval_is_read_for_this_app_only() {
    let reply = br#"{"type":"a{sas}v","data":[{"com.rustdesk.RustDesk":["yes"],"com.reyos.Remote":["no"]},{"type":"y","data":0}]}"#;
    assert!(reyremote::parse_screen_approval(
        reply,
        "com.rustdesk.RustDesk"
    ));
    assert!(!reyremote::parse_screen_approval(reply, "com.reyos.Remote"));
    assert!(!reyremote::parse_screen_approval(reply, "other"));
    assert!(!reyremote::parse_screen_approval(
        b"not json",
        "com.reyos.Remote"
    ));
    let list = |reply: &[u8]| reyremote::lists_remote_desktop(reply);
    assert_eq!(
        list(br#"{"type":"as","data":[["remote-desktop"]]}"#),
        Some(true)
    );
    assert_eq!(list(br#"{"type":"as","data":[[]]}"#), Some(false));
    assert_eq!(list(b""), None);
}
