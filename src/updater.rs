use super::*;
use std::{collections::HashSet, fs::File, io::{Read, Write}, path::Component, time::Duration};
use sha2::{Digest, Sha256};
use windows::{
    core::PCWSTR,
    Win32::{
        Foundation::{CloseHandle, WAIT_OBJECT_0},
        System::Threading::{OpenProcess, WaitForSingleObject, PROCESS_SYNCHRONIZE},
        UI::{Shell::ShellExecuteW, WindowsAndMessaging::SW_SHOWNORMAL},
    },
};
const REPO: &str = "thedjcody/Voice-AI";
const VERSION: &str = env!("CARGO_PKG_VERSION");
const LIMIT: u64 = 2_000_000_000;
const EXTRACT_LIMIT: u64 = 8_000_000_000;

#[derive(Clone, Debug)]
struct Offer { from: String, to: String, url: String, sha: String, size: u64 }
#[derive(Clone)]
struct Ready { offer: Offer, path: PathBuf }
#[derive(Default)]
struct State { offer: Option<Offer>, ready: Option<Ready>, latest: Option<Value>, etag: Option<String>, last_reply: Option<Value>, backoff_until: i64 }
#[derive(Default)]
pub struct Updater { state: Mutex<State> }

fn version(s: &str) -> Option<[u64; 3]> {
    let p: Vec<_> = s.split('.').collect();
    if p.len()!=3 || p.iter().any(|x| x.is_empty() || !x.bytes().all(|b| b.is_ascii_digit()) || (x.len()>1 && x.starts_with('0'))) {return None;}
    Some([p[0].parse().ok()?,p[1].parse().ok()?,p[2].parse().ok()?])
}
fn hex_digest(s: &str) -> bool { s.len()==64 && s.bytes().all(|b| b.is_ascii_hexdigit()) }
fn asset_name(from: &str,to: &str)->String {format!("Voice-AI-{to}-update-from-{from}-x64.zip")}
fn release_version(r: &Value) -> Option<String> {
    if r["draft"].as_bool()!=Some(false) || r["prerelease"].as_bool()!=Some(false) {return None;}
    let v=r["tag_name"].as_str()?.strip_prefix('v')?;
    version(v)?;
    Some(v.to_owned())
}
fn select(r: &Value, current: &str) -> Option<Offer> {
    let to=release_version(r)?;
    if version(&to)?<=version(current)? {return None;}
    let name=asset_name(current,&to);
    let url=format!("https://github.com/{REPO}/releases/download/v{to}/{name}");
    let matches: Vec<_>=r["assets"].as_array()?.iter().filter(|a| a["name"]==name).collect();
    if matches.len()!=1 {return None;}
    let a=matches[0];
    if a["state"]!="uploaded" || a["browser_download_url"]!=url {return None;}
    let sha=a["digest"].as_str()?.strip_prefix("sha256:")?.to_ascii_lowercase();
    let size=a["size"].as_u64()?;
    if !hex_digest(&sha) || size==0 || size>LIMIT {return None;}
    Some(Offer{from:current.to_owned(),to,url,sha,size})
}
fn agent() -> ureq::Agent {
    ureq::AgentBuilder::new().timeout_connect(Duration::from_secs(10))
        .timeout_read(Duration::from_secs(60)).redirects(5).build()
}
fn api(path:&str)->Result<Value> {
    let res=agent().get(&format!("https://api.github.com/repos/{REPO}/releases{path}"))
      .set("Accept","application/vnd.github+json").set("User-Agent","Voice-AI-Updater").call()?;
    ensure!(res.get_url().starts_with("https://api.github.com/"),"Invalid GitHub response");
    Ok(res.into_json()?)
}
fn rate_limit(s:&mut State, response:&ureq::Response, limited:bool) {
    let now=chrono::Utc::now().timestamp();
    if limited || response.header("X-RateLimit-Remaining")==Some("0") {
        let reset=response.header("X-RateLimit-Reset").and_then(|v|v.parse::<i64>().ok()).unwrap_or(now+60);
        let retry=response.header("Retry-After").and_then(|v|v.parse::<i64>().ok()).unwrap_or(0);
        s.backoff_until=reset.max(now+retry).max(now+60);
    }
}
fn latest_cached(s:&mut State)->Result<(Value,bool)> {
    let now=chrono::Utc::now().timestamp();
    ensure!(now>=s.backoff_until,"GitHub update checks are rate limited");
    let mut req=agent().get(&format!("https://api.github.com/repos/{REPO}/releases/latest"))
        .set("Accept","application/vnd.github+json").set("User-Agent","Voice-AI-Updater");
    if let Some(etag)=&s.etag {req=req.set("If-None-Match",etag);}
    let res=match req.call() {
        Ok(r)=>r,
        Err(ureq::Error::Status(304,r))=>r,
        Err(ureq::Error::Status(code,r)) if code==403 || code==429=>{rate_limit(s,&r,true);bail!("GitHub rate limit");}
        Err(e)=>return Err(e.into())
    };
    rate_limit(s,&res,false);
    if res.status()==304 {return Ok((s.latest.clone().context("No cached release")?,false));}
    ensure!(res.get_url().starts_with("https://api.github.com/"),"Invalid GitHub response");
    let etag=res.header("ETag").map(str::to_owned);
    let v:Value=res.into_json()?;
    let changed=s.latest.as_ref()!=Some(&v);
    s.latest=Some(v.clone());s.etag=etag;
    Ok((v,changed))
}
fn remember(s:&mut State,v:Value)->Result<Value>{s.last_reply=Some(v.clone());Ok(v)}
fn exact_offer(to:&str)->Result<Offer> {
    ensure!(version(to).is_some(),"Invalid target version");
    select(&api(&format!("/tags/v{to}"))?, VERSION).context("No verified incremental update for this version")
}
fn digest_file(path:&Path)->Result<(u64,String)> {
    let mut file=File::open(path)?;
    let mut hash=Sha256::new();
    let mut size=0u64;
    let mut buf=vec![0;1024*1024];
    loop { let n=file.read(&mut buf)?;if n==0 {break;} size=size.checked_add(n as u64).context("File too large")?;hash.update(&buf[..n]); }
    Ok((size,format!("{:x}",hash.finalize())))
}
fn verify(path:&Path,o:&Offer)->Result<()> {
    ensure!(path.file_name().and_then(|x|x.to_str())==Some(&asset_name(&o.from,&o.to)), "Unexpected package name");
    let (size,digest)=digest_file(path)?;
    ensure!(size==o.size && digest==o.sha, "Update checksum or size mismatch");
    Ok(())
}
impl Updater {
    pub fn check(&self)->Result<Value>{
        let mut s=self.state.try_lock().map_err(|_|anyhow::anyhow!("Update is busy"))?;
        let (latest,changed)=latest_cached(&mut s)?;
        if changed {s.last_reply=None;}
        if !changed && let Some(mut v)=s.last_reply.clone() {
            if v["status"]=="available" && s.ready.is_some(){v["status"]=json!("ready");}
            return Ok(v);
        }
        let newest=release_version(&latest).context("Invalid stable release")?;
        if version(&newest).unwrap()<=version(VERSION).unwrap() {
            s.offer=None;s.ready=None;
            return remember(&mut s,json!({"status":"current"}));
        }
        let mut offer=select(&latest,VERSION);
        if offer.is_none() {
            // If the user skipped releases, find a compatible intermediate delta.
            let list=api("?per_page=100")?;
            offer=list.as_array().context("Invalid releases list")?.iter()
              .filter_map(|r|select(r,VERSION)).max_by_key(|o|version(&o.to));
        }
        if let Some(o)=offer {
            let reply=json!({"status":"available","version":o.to,"size":o.size});
            if s.ready.as_ref().is_some_and(|r|r.offer.to==o.to && r.offer.sha==o.sha) {
                s.offer=Some(o); return remember(&mut s,json!({"status":"ready","version":reply["version"],"size":reply["size"]}));
            }
            s.offer=Some(o);s.ready=None;remember(&mut s,reply)
        } else {
            s.offer=None;s.ready=None; remember(&mut s,json!({"status":"incompatible","version":newest}))
        }
    }
    pub fn download(&self,send:impl Fn(Value))->Result<Value>{
        let mut s=self.state.try_lock().map_err(|_|anyhow::anyhow!("Update is busy"))?;
        let o=s.offer.clone().context("Check for an update first")?;
        if let Some(r)=&s.ready {verify(&r.path,&o)?;return Ok(json!({"version":o.to,"size":o.size}));}
        let dir=std::env::temp_dir().join(format!("VoiceAI-update-{}-{}-{}",o.to,std::process::id(),chrono::Utc::now().timestamp_millis()));
        fs::create_dir(&dir)?;
        let file=dir.join(asset_name(&o.from,&o.to));
        let result=(||->Result<()>{
            let response=agent().get(&o.url).set("User-Agent","Voice-AI-Updater").call()?;
            let target=response.get_url();
            ensure!(target.starts_with("https://github.com/") || target.starts_with("https://release-assets.githubusercontent.com/") || target.starts_with("https://objects.githubusercontent.com/"),"Invalid download redirect");
            let mut input=response.into_reader();
            let mut out=fs::OpenOptions::new().write(true).create_new(true).open(&file)?;
            let mut hash=Sha256::new();let mut buf=vec![0;1024*1024];let mut done=0u64;let mut last=0;
            loop {let n=input.read(&mut buf)?;if n==0{break;}done=done.checked_add(n as u64).context("Download size overflow")?;ensure!(done<=o.size,"Unexpected download size");hash.update(&buf[..n]);out.write_all(&buf[..n])?;let percent=done*100/o.size;if percent!=last{last=percent;send(json!({"event":"updateProgress","percent":percent}));}}
            ensure!(done==o.size && format!("{:x}",hash.finalize())==o.sha,"Update checksum or size mismatch");
            out.sync_all()?;Ok(())
        })();
        if let Err(e)=result {let _=fs::remove_file(&file);return Err(e);}
        s.ready=Some(Ready{offer:o.clone(),path:file});
        Ok(json!({"version":o.to,"size":o.size}))
    }
    pub fn launch(&self, root:&Path)->Result<()>{
        let s=self.state.try_lock().map_err(|_|anyhow::anyhow!("Update is busy"))?;
        let ready=s.ready.as_ref().context("Download and verify the update first")?;
        verify(&ready.path,&ready.offer)?;
        ensure!(!root.join("Cargo.toml").is_file(),"Development copy cannot install updates");
        ensure!(root.join("Voice AI Rust.exe").is_file(),"Missing application executable");
        let pid=std::process::id().to_string();
        let to=&ready.offer.to;
        if root.join("installed.flag").is_file() {
            // Elevate the original, installed executable. It re-validates the GitHub package before copying a helper.
            let exe=root.join("Voice AI Rust.exe");
            let args=[String::from("--update-bootstrap"),pid,ready.path.to_string_lossy().into_owned(),to.clone()];
            let params=args.iter().map(|a|format!("\"{a}\"")).collect::<Vec<_>>().join(" ");
            fn wide(s:&str)->Vec<u16>{s.encode_utf16().chain([0]).collect()}
            let op=wide("runas");let file=wide(&exe.to_string_lossy());let args=wide(&params);
            let h=unsafe{ShellExecuteW(None,PCWSTR(op.as_ptr()),PCWSTR(file.as_ptr()),PCWSTR(args.as_ptr()),PCWSTR::null(),SW_SHOWNORMAL)};
            ensure!(h.0 as isize>32,"Administrator approval was not granted");
        } else {
            let dir=ready.path.parent().context("No update directory")?;
            let helper=dir.join("Voice-AI-Updater.exe");
            ensure!(!helper.exists(),"Updater already started");
            fs::copy(std::env::current_exe()?,&helper)?;
            Command::new(&helper).arg("--apply-update").arg(pid).arg(root).arg(&ready.path).arg(to).arg("portable").spawn()?;
        }
        Ok(())
    }
}
fn wait_for(pid:u32)->Result<()> {
    use windows::Win32::Foundation::ERROR_INVALID_PARAMETER;
    match unsafe{OpenProcess(PROCESS_SYNCHRONIZE,false,pid)} {
        Ok(handle)=>{let w=unsafe{WaitForSingleObject(handle,120_000)};let _=unsafe{CloseHandle(handle)};ensure!(w==WAIT_OBJECT_0,"Close Voice AI before installing the update");Ok(())}
        Err(e) if e.code()==windows::core::HRESULT::from_win32(ERROR_INVALID_PARAMETER.0)=>Ok(()),
        Err(e)=>Err(e.into())
    }
}
fn component_ok(s:&str)->bool {
    if s.is_empty() || s=="." || s==".." || s.ends_with('.') || s.ends_with(' ') ||
        s.chars().any(|c| c.is_control() || "<>:\"\\|?*".contains(c)) {return false;}
    let base=s.split('.').next().unwrap_or("").to_ascii_uppercase();
    !matches!(base.as_str(),"CON"|"AUX"|"PRN"|"NUL"|"COM1"|"COM2"|"COM3"|"COM4"|"COM5"|"COM6"|"COM7"|"COM8"|"COM9"|"LPT1"|"LPT2"|"LPT3"|"LPT4"|"LPT5"|"LPT6"|"LPT7"|"LPT8"|"LPT9")
}
fn allowed_path(s:&str)->Option<PathBuf> {
    let p:Vec<_>=s.split('/').collect();
    if p.iter().any(|v|!component_ok(v)) {return None;}
    if !(p.len()==1 && p[0]=="Voice AI Rust.exe" || p.len()>1 && matches!(p[0],"assets"|"engine")) {return None;}
    if matches!(p.last()?.rsplit('.').next().unwrap_or("").to_ascii_lowercase().as_str(),"gguf"|"log"|"part"|"lock") {return None;}
    let mut path=PathBuf::new();for part in p {path.push(part);} Some(path)
}
fn reparse(meta:&fs::Metadata)->bool {
    use std::os::windows::fs::MetadataExt;
    meta.file_attributes()&0x400!=0
}
// Walk existing parents and reject junctions/symlinks before writing anything.
fn safe_target(root:&Path,rel:&Path,create:bool)->Result<PathBuf>{
    let mut dest=root.to_owned();
    let components:Vec<_>=rel.components().collect();
    for (i,part) in components.iter().enumerate(){
        let Component::Normal(name)=part else {bail!("Unsafe update path");};
        dest.push(name);
        let final_part=i+1==components.len();
        match fs::symlink_metadata(&dest) {
            Ok(m)=>{ensure!(!reparse(&m),"Update path contains a reparse point");ensure!(if final_part {m.is_file()}else{m.is_dir()},"Update path type mismatch");}
            Err(e) if e.kind()==std::io::ErrorKind::NotFound=>{if !final_part && create{fs::create_dir(&dest)?;}}
            Err(e)=>return Err(e.into())
        }
    }
    Ok(dest)
}
struct Entry { rel:PathBuf, sha:String, size:u64, before:Option<String> }
fn read_manifest(zip:&mut zip::ZipArchive<File>,from:&str,to:&str)->Result<Vec<Entry>>{
    let mut file=zip.by_name("manifest.json")?;
    ensure!(file.size()<=2_000_000 && !file.is_symlink(),"Invalid manifest");
    let mut text=String::new();file.read_to_string(&mut text)?;
    let m:Value=serde_json::from_str(&text)?;
    ensure!(m["format"]==1 && m["from"]==from && m["to"]==to,"Wrong update base or target");
    let list=m["files"].as_array().context("Invalid file list")?;
    ensure!(!list.is_empty() && list.len()<20_000,"Invalid update file count");
    let mut seen=HashSet::new();let mut size=0u64;let mut entries=Vec::new();
    for item in list {
        let p=item["path"].as_str().context("Missing path")?;
        let rel=allowed_path(p).context("Disallowed update path")?;
        ensure!(seen.insert(p.to_ascii_lowercase()),"Duplicate update path");
        let sha=item["sha256"].as_str().context("Missing file checksum")?.to_ascii_lowercase();
        let count=item["size"].as_u64().context("Missing file size")?;
        let before=if item["before"].is_null(){None}else{Some(item["before"].as_str().context("Invalid old checksum")?.to_ascii_lowercase())};
        ensure!(hex_digest(&sha) && before.as_ref().is_none_or(|s|hex_digest(s)),"Invalid file checksum");
        size=size.checked_add(count).context("Unpacked size overflow")?;ensure!(size<=EXTRACT_LIMIT,"Update too large");
        entries.push(Entry{rel,sha,size:count,before});
    }
    ensure!(seen.contains("voice ai rust.exe"),"Update must include new version executable");
    Ok(entries)
}
fn path_slash(p:&Path)->String{p.iter().map(|s|s.to_string_lossy()).collect::<Vec<_>>().join("/")}
fn apply_delta(root:&Path,package:&Path,from:&str,to:&str)->Result<()> {
    let root=root.canonicalize()?;
    ensure!(!root.join("Cargo.toml").exists() && root.join("Voice AI Rust.exe").is_file(),"Not a distribution folder");
    let mut zip=zip::ZipArchive::new(File::open(package)?)?;
    let entries=read_manifest(&mut zip,from,to)?;
    ensure!(zip.len()==entries.len()+1,"Unexpected files in package");
    // Validate every existing file before staging; a different or customized base is not silently replaced.
    for e in &entries {
        let target=safe_target(&root,&e.rel,false)?;
        match &e.before {
            Some(sha)=>{ensure!(target.is_file() && digest_file(&target)?.1==*sha,"Installed file differs from update base: {}",e.rel.display());}
            None=>ensure!(!target.exists(),"Unexpected existing file: {}",e.rel.display())
        }
    }
    let stage=root.join(format!(".voice-ai-update-{}-{}",to,std::process::id()));
    fs::create_dir(&stage)?;
    let fresh=stage.join("new");let backup=stage.join("backup");
    fs::create_dir(&fresh)?;fs::create_dir(&backup)?;
    for e in &entries {
        let mut file=zip.by_name(&format!("files/{}",path_slash(&e.rel)))?;
        ensure!(!file.is_symlink() && !file.is_dir() && file.size()==e.size,"Unexpected ZIP entry");
        let dest=safe_target(&fresh,&e.rel,true)?;
        let mut out=fs::OpenOptions::new().write(true).create_new(true).open(&dest)?;
        let copied=std::io::copy(&mut (&mut file).take(e.size+1),&mut out)?;out.sync_all()?;
        ensure!(copied==e.size && digest_file(&dest)?.1==e.sha,"Invalid extracted file");
    }
    // All bytes validated before touching any existing program files. Roll back on any failed replacement.
    let mut applied:Vec<(&Entry,bool)>=Vec::new();
    let result=(||->Result<()>{
        for e in &entries {
            let dest=safe_target(&root,&e.rel,true)?;
            let had_old=dest.exists();
            if had_old {fs::rename(&dest,safe_target(&backup,&e.rel,true)?)?;}
            applied.push((e,had_old));
            fs::rename(fresh.join(&e.rel),dest)?;
        }
        Ok(())
    })();
    if let Err(error)=result {
        let mut failures=Vec::new();
        for (e,old) in applied.into_iter().rev() {
            let target=root.join(&e.rel);
            if target.exists() && let Err(e)=fs::remove_file(&target){failures.push(e.to_string());continue;}
            if old && let Err(e)=fs::rename(backup.join(&e.rel),&target){failures.push(e.to_string());}
        }
        if !failures.is_empty(){bail!("Update failed; backup retained in {}: {error}; {}",stage.display(),failures.join("; "));}
        return Err(error.context(format!("Update rolled back; backup folder: {}",stage.display())));
    }
    // Retain the small changed-file backup for manual rollback; no user data is deleted.
    Ok(())
}
fn check_idle(home:&Path,skip_primary:bool)->Result<Vec<File>>{
    use std::os::windows::fs::OpenOptionsExt;
    let mut locks=Vec::new();let mut paths=Vec::new();
    if !skip_primary{paths.push(home.join("data/instance.lock"));}
    if let Ok(list)=fs::read_dir(home.join("instances")){
        for e in list.flatten(){if e.file_name().to_string_lossy().parse::<u32>().is_ok(){paths.push(e.path().join("data/instance.lock"));}}
    }
    for p in paths {
        if p.is_file(){locks.push(fs::OpenOptions::new().read(true).write(true).share_mode(0).open(p).context("Close other Voice AI instances before updating")?);}
    }
    Ok(locks)
}
pub fn other_instances_idle()->bool{check_idle(&shared(""),true).is_ok()}
pub fn helper(args:&[String])->Result<()>{
    let mode=args.first().map(String::as_str).unwrap_or("");
    if mode=="--update-bootstrap" {
        ensure!(args.len()==4,"Invalid update bootstrap");
        let pid=args[1].parse()?;
        let package=PathBuf::from(&args[2]);let to=&args[3];
        let exe=std::env::current_exe()?;let root=exe.parent().context("Missing program folder")?.to_owned();
        ensure!(root.join("installed.flag").is_file() && !root.join("Cargo.toml").is_file(),"Not an installed copy");
        let offer=exact_offer(to)?;verify(&package,&offer)?;wait_for(pid)?;
        let helper=root.join(format!(".voice-ai-updater-{}.exe",std::process::id()));
        ensure!(!helper.exists(),"Update helper already exists");fs::copy(exe,&helper)?;
        Command::new(&helper).arg("--apply-update").arg(std::process::id().to_string()).arg(root).arg(package).arg(to).arg("installed").spawn()?;
        return Ok(());
    }
    ensure!(mode=="--apply-update" && args.len()==6,"Invalid updater invocation");
    let pid=args[1].parse()?;let root=PathBuf::from(&args[2]).canonicalize()?;let package=PathBuf::from(&args[3]);let to=&args[4];
    let installed=args[5]=="installed";
    ensure!(root.join("installed.flag").is_file()==installed && !root.join("Cargo.toml").is_file(),"Invalid update destination");
    if installed{ensure!(std::env::current_exe()?.parent().context("Invalid updater")?.canonicalize()?==root,"Invalid installed updater");}
    wait_for(pid)?;
    let offer=exact_offer(to)?;verify(&package,&offer)?;
    let home=if installed{PathBuf::from(std::env::var_os("LOCALAPPDATA").context("LOCALAPPDATA")?).join("Voice AI Rust")}else{root.clone()};
    let locks=check_idle(&home,false)?;
    apply_delta(&root,&package,VERSION,to)?;
    drop(locks);
    if installed {
        // Do not launch the regular application with the elevated updater token.
        rfd::MessageDialog::new().set_title("Voice AI").set_description("Update installed. Reopen Voice AI.").show();
    } else {
        Command::new(root.join("Voice AI Rust.exe")).current_dir(&root).spawn()?;
    }
    Ok(())
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn versions_and_asset_selection(){
        let mut r=json!({"draft":false,"prerelease":false,"tag_name":"v2.0.10","assets":[{"name":"Voice-AI-2.0.10-update-from-2.0.2-x64.zip","state":"uploaded","browser_download_url":"https://github.com/thedjcody/Voice-AI/releases/download/v2.0.10/Voice-AI-2.0.10-update-from-2.0.2-x64.zip","digest":format!("sha256:{}","a".repeat(64)),"size":100}]});
        assert!(select(&r,"2.0.2").is_some());assert!(select(&r,"2.0.1").is_none());assert!(select(&r,"2.0.10").is_none());assert!(select(&r,"2.1.0").is_none());
        r["prerelease"]=json!(true);assert!(select(&r,"2.0.2").is_none());r["prerelease"]=json!(false);r["assets"][0]["browser_download_url"]=json!("https://evil.invalid/file");assert!(select(&r,"2.0.2").is_none());
    }
    #[test] fn restrict_update_paths(){
        for p in ["Voice AI Rust.exe","assets/languages/en.json","engine/cuda/ggml.dll"] {assert!(allowed_path(p).is_some());}
        for p in ["data/settings.json","models/a.gguf","profiles/a.wav","exports/a.wav","assets/../data/foo","engine/C:/a","assets/NUL.txt","engine/foo\\bar","assets/a.gguf","/Voice AI Rust.exe"]{assert!(allowed_path(p).is_none(),"{p}");}
    }

    #[test]
    fn incremental_manifest_validation_and_application() {
        use zip::write::SimpleFileOptions;
        let root=std::env::temp_dir().join(format!("voice-ai-patch-test-{}-{}",std::process::id(),chrono::Utc::now().timestamp_nanos_opt().unwrap()));
        fs::create_dir(&root).unwrap();
        for d in ["assets","engine","data","models","profiles","exports"] {fs::create_dir(root.join(d)).unwrap();}
        fs::write(root.join("Voice AI Rust.exe"),b"old exe").unwrap();
        fs::write(root.join("assets/old.json"),b"old locale").unwrap();
        fs::write(root.join("data/settings.json"),b"keep settings").unwrap();
        fs::write(root.join("models/user.gguf"),b"keep model").unwrap();
        fs::write(root.join("profiles/user.wav"),b"keep voice").unwrap();
        fs::write(root.join("exports/user.wav"),b"keep audio").unwrap();
        let hash=|b:&[u8]|format!("{:x}",Sha256::digest(b));
        let package=root.join("test.zip");
        let entries=[("Voice AI Rust.exe",b"old exe".as_slice(),b"new exe".as_slice()),("assets/old.json",b"old locale".as_slice(),b"new locale".as_slice())];
        let manifest=json!({"format":1,"from":"2.0.1","to":"2.0.2","files":entries.iter().map(|(p,old,new)|json!({"path":p,"before":hash(old),"sha256":hash(new),"size":new.len()})).collect::<Vec<_>>()});
        let mut z=zip::ZipWriter::new(File::create(&package).unwrap());
        z.start_file("manifest.json",SimpleFileOptions::default()).unwrap();
        z.write_all(manifest.to_string().as_bytes()).unwrap();
        for (p,_,b) in entries {z.start_file(format!("files/{p}"),SimpleFileOptions::default()).unwrap();z.write_all(b).unwrap();}
        z.finish().unwrap();
        assert!(apply_delta(&root,&package,"2.0.0","2.0.2").is_err());
        assert_eq!(fs::read(root.join("Voice AI Rust.exe")).unwrap(),b"old exe");
        apply_delta(&root,&package,"2.0.1","2.0.2").unwrap();
        assert_eq!(fs::read(root.join("Voice AI Rust.exe")).unwrap(),b"new exe");
        assert_eq!(fs::read(root.join("assets/old.json")).unwrap(),b"new locale");
        for (p,b) in [("data/settings.json",b"keep settings".as_slice()),("models/user.gguf",b"keep model".as_slice()),("profiles/user.wav",b"keep voice".as_slice()),("exports/user.wav",b"keep audio".as_slice())] {assert_eq!(fs::read(root.join(p)).unwrap(),b);}
        assert!(apply_delta(&root,&package,"2.0.1","2.0.2").is_err());
        // This directory is uniquely created by this test under the system temp directory.
        assert!(root.canonicalize().unwrap().starts_with(std::env::temp_dir().canonicalize().unwrap()));
        fs::remove_dir_all(root).unwrap();
    }
    #[test]
    #[ignore = "Run against a separately prepared local update test fixture"]
    fn real_delta_fixture(){
        let root=PathBuf::from(std::env::var_os("VOICE_AI_UPDATE_TEST_ROOT").unwrap());
        let package=PathBuf::from(std::env::var_os("VOICE_AI_UPDATE_TEST_PACKAGE").unwrap());
        assert!(root.file_name().unwrap().to_string_lossy().starts_with("voice-ai-update-fixture-"));
        apply_delta(&root,&package,"2.0.1","2.0.2").unwrap();
        for (p,expected) in [("data/settings.json",b"keep settings".as_slice()),("models/user.gguf",b"keep model".as_slice()),("profiles/user.wav",b"keep voice".as_slice()),("exports/user.wav",b"keep audio".as_slice())] {
            assert_eq!(fs::read(root.join(p)).unwrap(),expected);
        }
    }
    #[test]
    #[ignore = "Requires live public GitHub access"]
    fn live_release_check(){
        let value=Updater::default().check().unwrap();
        assert!(matches!(value["status"].as_str(),Some("current"|"available"|"incompatible"|"ready")));
        println!("GitHub check: {}",value);
    }
}
