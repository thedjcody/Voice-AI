//! Schedule removal through Windows Installer, without executing shell commands.
use std::{
    fs,
    os::windows::fs::MetadataExt,
    path::{Path, PathBuf},
};
type H = u32;
#[link(name = "msi")]
unsafe extern "system" {
    fn MsiGetActiveDatabase(h: H) -> H;
    fn MsiGetPropertyW(h: H, k: *const u16, v: *mut u16, n: *mut u32) -> u32;
    fn MsiSetPropertyW(h: H, k: *const u16, v: *const u16) -> u32;
    fn MsiDatabaseOpenViewW(db: H, q: *const u16, v: *mut H) -> u32;
    fn MsiViewExecute(v: H, r: H) -> u32;
    fn MsiViewModify(v: H, mode: i32, r: H) -> u32;
    fn MsiCreateRecord(n: u32) -> H;
    fn MsiRecordSetStringW(r: H, i: u32, v: *const u16) -> u32;
    fn MsiRecordSetInteger(r: H, i: u32, v: i32) -> u32;
    fn MsiCloseHandle(h: H) -> u32;
}
fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain([0]).collect()
}
fn prop(h: H, k: &str) -> String {
    let mut buf = vec![0u16; 32768];
    let mut n = buf.len() as u32;
    if unsafe { MsiGetPropertyW(h, wide(k).as_ptr(), buf.as_mut_ptr(), &mut n) } != 0 {
        return String::new();
    }
    String::from_utf16_lossy(&buf[..n as usize])
}
fn collect(p: &Path, out: &mut Vec<PathBuf>) {
    let Ok(m) = p.symlink_metadata() else { return };
    if !m.is_dir() || m.file_attributes() & 0x400 != 0 {
        return;
    }
    if let Ok(entries) = fs::read_dir(p) {
        for e in entries.flatten() {
            if e.file_type().is_ok_and(|t| t.is_dir()) {
                collect(&e.path(), out)
            }
        }
    }
    out.push(p.into());
}
fn owned(p: &Path) -> bool {
    p.is_absolute()
        && p.parent().and_then(Path::parent).is_some()
        && p.file_name().is_some_and(|n| {
            n.eq_ignore_ascii_case("Voice AI") || n.eq_ignore_ascii_case("Voice AI Rust")
        })
        && p.join("Voice AI Rust.exe").is_file()
        && fs::read_to_string(p.join("installed.flag")).is_ok_and(|s| s.trim() == "installed")
        && !p.join("Cargo.toml").exists()
}
fn schedule(h: H) -> Result<(), ()> {
    let mut dirs = Vec::new();
    let app = PathBuf::from(prop(h, "INSTALLDIR"));
    if owned(&app) {
        collect(&app, &mut dirs)
    }
    let local = PathBuf::from(prop(h, "LocalAppDataFolder")).join("Voice AI Rust");
    if local.is_absolute()
        && fs::read_to_string(local.join(".voice-ai-owner"))
            .is_ok_and(|s| s == "Voice AI Rust installed data")
        && !local.join("Cargo.toml").exists()
    {
        collect(&local, &mut dirs)
    }
    if dirs.is_empty() {
        return Ok(());
    }
    let check = |code: u32| if code == 0 { Ok(()) } else { Err(()) };
    unsafe {
        let db = MsiGetActiveDatabase(h);
        let mut v = 0;
        check(MsiDatabaseOpenViewW(
            db,
            wide("SELECT * FROM RemoveFile").as_ptr(),
            &mut v,
        ))?;
        check(MsiViewExecute(v, 0))?;
        for (i, path) in dirs.iter().enumerate() {
            let key = format!("VoiceCleanup{i}");
            let path = path.to_str().ok_or(())?;
            check(MsiSetPropertyW(
                h,
                wide(&key).as_ptr(),
                wide(&format!("{path}\\")).as_ptr(),
            ))?;
            for kind in ["Files", "Dir"] {
                let r = MsiCreateRecord(5);
                let field = |n, s: &str| check(MsiRecordSetStringW(r, n, wide(s).as_ptr()));
                field(1, &format!("{key}{kind}"))?;
                field(2, "CMainExe")?;
                if kind == "Files" {
                    field(3, "*")?
                }
                field(4, &key)?;
                check(MsiRecordSetInteger(r, 5, 2))?;
                check(MsiViewModify(v, 7, r))?;
                MsiCloseHandle(r);
            }
        }
        MsiCloseHandle(v);
        MsiCloseHandle(db);
    }
    Ok(())
}
#[unsafe(no_mangle)]
pub extern "system" fn PlanCleanup(h: H) -> u32 {
    match std::panic::catch_unwind(|| schedule(h)) {
        Ok(Ok(())) => 0,
        _ => 1603,
    }
}
