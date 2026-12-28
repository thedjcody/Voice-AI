use super::*;
use sha2::{Digest, Sha256};
use std::io::{Read, Seek, SeekFrom};
static ROOT: std::sync::OnceLock<PathBuf> = std::sync::OnceLock::new();
static HOME: std::sync::OnceLock<PathBuf> = std::sync::OnceLock::new();
pub fn resource(p: &str) -> PathBuf {
    ROOT.get().map_or_else(|| PathBuf::from(p), |r| r.join(p))
}
pub fn shared(p: &str) -> PathBuf {
    HOME.get().map_or_else(|| PathBuf::from(p), |r| r.join(p))
}
pub fn cpu_count() -> u64 {
    thread::available_parallelism().map_or(1, |n| n.get() as u64)
}
pub struct SingleInstance(windows::Win32::Foundation::HANDLE);
impl Drop for SingleInstance {
    fn drop(&mut self) { let _=unsafe{windows::Win32::Foundation::CloseHandle(self.0)}; }
}
pub fn acquire_instance(name: &str) -> Result<Option<SingleInstance>> {
    use windows::{core::PCWSTR,Win32::{Foundation::{GetLastError,ERROR_ALREADY_EXISTS,CloseHandle},System::Threading::CreateMutexW}};
    let name:Vec<u16>=name.encode_utf16().chain([0]).collect();
    let handle=unsafe{CreateMutexW(None,false,PCWSTR(name.as_ptr()))}?;
    if unsafe{GetLastError()}==ERROR_ALREADY_EXISTS {
        let _=unsafe{CloseHandle(handle)};
        Ok(None)
    } else {Ok(Some(SingleInstance(handle)))}
}
pub fn legacy_installed_busy()->bool {
    use std::os::windows::fs::OpenOptionsExt;
    let Some(base)=std::env::var_os("LOCALAPPDATA") else{return false};
    let path=PathBuf::from(base).join("Voice AI Rust/data/instance.lock");
    fs::OpenOptions::new().read(true).share_mode(0).open(path)
       .is_err_and(|e|e.raw_os_error()==Some(32))
}
pub fn workspace(root: &Path) -> Result<(fs::File, u32)> {
    use std::os::windows::fs::OpenOptionsExt;
    ROOT.set(root.to_owned()).unwrap();
    let home = if root.join("installed.flag").is_file() {
        PathBuf::from(std::env::var_os("LOCALAPPDATA").context("LOCALAPPDATA")?)
            .join("Voice AI Rust")
    } else {
        root.to_owned()
    };
    HOME.set(home.clone()).unwrap();
    fs::create_dir_all(home.join("models"))?;
    if root.join("installed.flag").is_file() {
        fs::write(home.join(".voice-ai-owner"), "Voice AI Rust installed data")?;
    }
    fs::create_dir_all(home.join("data"))?;
    let lock=fs::OpenOptions::new().share_mode(0).create(true).write(true)
        .open(home.join("data/instance.lock"))?;
    std::env::set_current_dir(&home)?;
    Ok((lock,1))
}
pub fn dependencies() -> Value {
    let mut missing = vec![];
    for file in [
        "engine/ffmpeg.exe",
        "engine/libespeak-ng.dll",
        "engine/espeak-ng-data",
        "assets/defaults/Man.wav",
        "assets/defaults/Woman.wav",
        "assets/defaults/notification.wav",
        "assets/languages/en.json",
        "engine/ggml-vulkan.dll",
        "engine/cuda/ggml-cuda.dll",
        "engine/hip/ggml-hip.dll",
    ] {
        if !resource(file).exists() {
            missing.push(file.to_string())
        }
    }
    for folder in [
        "engine",
        "engine/cpu",
        "engine/cuda",
        "engine/hip",
        "engine/v099",
    ] {
        for f in ["audiocpp_server.exe", "model_specs"] {
            let name = format!("{folder}/{f}");
            if !resource(&name).exists() {
                missing.push(name)
            }
        }
    }
    if !hidden(resource("engine/ffmpeg.exe"))
        .arg("-version")
        .output()
        .is_ok_and(|o| o.status.success())
    {
        missing.push("FFmpeg runtime".into())
    }
    json!(missing)
}
pub fn link(c: &Value) -> Result<()> {
    let p = &profiles()[strv(c, "model")];
    ensure!(p.is_object(), "Unknown model");
    let f = strv(p, "family");
    let entry = &catalog()["models"][strv(c, "model")];
    let license = strv(entry, "license");
    let repo = if f == "fish_drama3" {
        "aevionlabs/Drama-3-GGUF"
    } else {
        "audio-cpp/audio.cpp-gguf"
    };
    let guide = strv(&catalog()["families"][f], "doc");
    let url = match strv(c, "kind") {
        "guide" => format!("https://github.com/0xShug0/audio.cpp/blob/main/docs/{guide}"),
        "license" => format!(
            "https://en.wikipedia.org/wiki/{}",
            match license {
                "MIT" => "MIT_License",
                s if s.starts_with("Apache") => "Apache_License",
                s if s.starts_with("CC-") => "Creative_Commons_license",
                _ => "Software_license",
            }
        ),
        _ => format!("https://huggingface.co/{repo}"),
    };
    open::that(url)?;
    Ok(())
}
pub fn seeds(c: &Value) -> Result<Value> {
    let key = format!("{:x}", Sha256::digest(strv(c, "text").trim().as_bytes()));
    fs::create_dir_all("test_seeds")?;
    let path = Path::new("test_seeds").join(format!("{key}.json"));
    let mut used: Vec<u64> = if path.exists() {
        serde_json::from_slice(&fs::read(&path)?)?
    } else {
        vec![]
    };
    let n = c["count"].as_u64().context("count")?;
    ensure!((1..=50).contains(&n), "1–50");
    let mut seed = c["seed"].as_u64().unwrap_or(123456) % 2147483648;
    let mut out = vec![];
    while out.len() < n as usize {
        if !used.contains(&seed) {
            used.push(seed);
            out.push(seed)
        }
        seed = (seed + 1) % 2147483648
    }
    fs::write(path, serde_json::to_vec(&used)?)?;
    Ok(json!({"event":"seeds","seeds":out}))
}
pub fn tail(pos: &mut u64) -> String {
    let Ok(mut f) = fs::File::open("data/server.log") else {
        return String::new();
    };
    let len = f.metadata().map_or(0, |m| m.len());
    if *pos > len {
        *pos = 0
    }
    if *pos == 0 {
        *pos = len.saturating_sub(100000)
    }
    let _ = f.seek(SeekFrom::Start(*pos));
    let mut b = Vec::new();
    let _ = f.take(100000).read_to_end(&mut b);
    *pos += b.len() as u64;
    String::from_utf8_lossy(&b).to_string()
}
#[cfg(test)]
pub fn qa_root(root: PathBuf) {
    ROOT.set(root.clone()).unwrap();
    HOME.set(root).unwrap();
}

// The donation counter is shared between instances of this installation.
// It contains no user content and never sends data off the computer.
const SUPPORT_MILESTONES: [u64; 4] = [50, 150, 300, 500];
fn support_transition(count: u64, pending: bool, action: &str) -> (u64, bool, bool) {
    match action {
        "record" => {
            let next = count.saturating_add(1).min(500);
            let pending = pending || (next > count && SUPPORT_MILESTONES.contains(&next));
            (next, pending, pending)
        }
        "claim" => (count, false, pending),
        _ => (count, pending, pending),
    }
}
fn support_at(path: &Path, action: &str) -> Result<bool> {
    use std::{io::Write, os::windows::fs::OpenOptionsExt};
    let mut tries = 0;
    let mut file = loop {
        match fs::OpenOptions::new().read(true).write(true).create(true)
            .truncate(false).share_mode(0).open(path)
        {
            Ok(file) => break file,
            Err(e) if e.raw_os_error() == Some(32) && tries < 20 => {
                tries += 1;
                thread::sleep(std::time::Duration::from_millis(15));
            }
            Err(e) => return Err(e.into()),
        }
    };
    let mut text = String::new();
    file.read_to_string(&mut text)?;
    let state: Value = if text.trim().is_empty() { json!({"count":0,"pending":false}) }
        else { serde_json::from_str(&text)? };
    let count = state["count"].as_u64().context("Invalid support counter")?.min(500);
    let pending = state["pending"].as_bool().unwrap_or(false);
    let (next, next_pending, result) = support_transition(count, pending, action);
    if next != count || next_pending != pending {
        file.seek(SeekFrom::Start(0))?;
        let data = json!({"count":next,"pending":next_pending}).to_string();
        file.write_all(data.as_bytes())?;
        file.set_len(data.len() as u64)?;
        file.sync_data()?;
    }
    Ok(result)
}
pub fn support(action: &str) -> bool {
    support_at(&shared("data/support-milestones.json"), action).unwrap_or(false)
}
#[cfg(test)]
mod support_tests {
    use super::*;
    #[test]
    fn milestone_schedule_and_cap() {
        let (mut count, mut pending) = (0, false);
        let mut notices = Vec::new();
        for _ in 0..700 {
            let (next, next_pending, result) = support_transition(count, pending, "record");
            count = next; pending = next_pending;
            if result {
                notices.push(count);
                let (_, p, show) = support_transition(count, pending, "claim");
                assert!(show);
                pending = p;
                assert!(!support_transition(count, pending, "claim").2);
            }
        }
        assert_eq!(notices, SUPPORT_MILESTONES);
        assert_eq!(count, 500);
    }
    #[test]
    fn pending_survives_until_claim() {
        let (count, pending, _) = support_transition(49, false, "record");
        assert!(support_transition(count, pending, "peek").2);
        let (count, pending, _) = support_transition(count, pending, "record");
        assert!(support_transition(count, pending, "claim").2);
        assert!(!support_transition(count, false, "peek").2);
    }
}
