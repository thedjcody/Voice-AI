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
const CUMULATIVE_MIN: &str = "2.0.6";
const LIMIT: u64 = 2_000_000_000;
const EXTRACT_LIMIT: u64 = 8_000_000_000;

#[derive(Clone, Debug)]
struct Offer { from: String, to: String, url: String, sha: String, size: u64 }
#[derive(Clone)]
struct Ready { offer: Offer, path: PathBuf }
#[derive(Default)]
struct State { offer: Option<Offer>, ready: Option<Ready>, latest_version: Option<String>, last_reply: Option<Value>, metadata_checked: i64, backoff_until: i64 }
#[derive(Default)]
pub struct Updater { state: Mutex<State> }

fn version(s: &str) -> Option<[u64; 3]> {
    let p: Vec<_> = s.split('.').collect();
    if p.len()!=3 || p.iter().any(|x| x.is_empty() || !x.bytes().all(|b| b.is_ascii_digit()) || (x.len()>1 && x.starts_with('0'))) {return None;}
    Some([p[0].parse().ok()?,p[1].parse().ok()?,p[2].parse().ok()?])
}
fn hex_digest(s: &str) -> bool { s.len()==64 && s.bytes().all(|b| b.is_ascii_hexdigit()) }
fn cumulative_client(from:&str)->bool {
    version(from).is_some_and(|v|v>=version(CUMULATIVE_MIN).unwrap())
}
fn asset_name(from: &str,to: &str)->String {
    if cumulative_client(from) {
        format!("Voice-AI-Update-to-{to}-x64.zip")
    } else {
        format!("Voice-AI-{to}-update-from-{from}-x64.zip")
    }
}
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
        let reset=response.header("X-RateLimit-Reset").and_then(|v|v.parse::<i64>().ok()).unwrap_or(now+300);
        let retry=response.header("Retry-After").and_then(|v|v.parse::<i64>().ok()).unwrap_or(0);
        s.backoff_until=reset.max(now+retry).max(now+60);
    }
}
fn rest_for_check(s:&mut State,path:&str)->Option<Value> {
    if chrono::Utc::now().timestamp()<s.backoff_until{return None;}
    match agent().get(&format!("https://api.github.com/repos/{REPO}/releases{path}"))
        .set("Accept","application/vnd.github+json").set("User-Agent","Voice-AI-Updater").call(){
        Ok(r)=>{rate_limit(s,&r,false);if !r.get_url().starts_with("https://api.github.com/"){return None;}r.into_json().ok()}
        Err(ureq::Error::Status(code,r)) if code==403 || code==429=>{rate_limit(s,&r,true);None}
        Err(_)=>None
    }
}
fn version_from_location(loc:&str)->Option<String>{
    let absolute=format!("https://github.com/{REPO}/releases/tag/v");
    let relative=format!("/{REPO}/releases/tag/v");
    let v=loc.strip_prefix(&absolute).or_else(||loc.strip_prefix(&relative))?;
    version(v)?;
    Some(v.to_owned())
}
// Avoid a stale HTTP redirect or release asset response when a release is newly published.
fn fresh_url(url:&str)->String{
    format!("{url}?voice-ai-check={}",chrono::Utc::now().timestamp_millis())
}
// GitHub's official human-facing latest-release redirect doesn't consume the REST API's 60/hour quota.
fn web_latest_version()->Result<String>{
    let agent=ureq::AgentBuilder::new().timeout_connect(Duration::from_secs(10))
        .timeout_read(Duration::from_secs(15)).redirects(0).build();
    let res=agent.head(&fresh_url(&format!("https://github.com/{REPO}/releases/latest")))
        .set("User-Agent","Voice-AI-Updater").call()?;
    ensure!(matches!(res.status(),301|302|303|307|308),"No stable release redirect");
    version_from_location(res.header("Location").context("No release location")?).context("Invalid stable release tag")
}
fn trusted_asset(url:&str)->bool{
    url.starts_with("https://github.com/") || url.starts_with("https://release-assets.githubusercontent.com/") || url.starts_with("https://objects.githubusercontent.com/")
}
fn public_asset(method:&str,url:&str)->Result<Option<ureq::Response>>{
    ensure!(url.starts_with(&format!("https://github.com/{REPO}/releases/download/")),"Invalid release asset URL");
    let res=match agent().request(method,&fresh_url(url)).set("Cache-Control","no-cache").set("User-Agent","Voice-AI-Updater").call() {
        Ok(r)=>r,
        Err(ureq::Error::Status(404,_))=>return Ok(None),
        Err(e)=>return Err(e.into()),
    };
    ensure!(res.status()==200 && trusted_asset(res.get_url()),"Invalid release asset");
    Ok(Some(res))
}
fn checksum_line(text:&str,name:&str)->Option<String>{
    let mut found=None;
    for line in text.lines(){
        let Some((hash,file))=line.trim().split_once(char::is_whitespace) else{continue;};
        if file.trim().trim_start_matches('*')!=name{continue;}
        if found.is_some() || !hex_digest(hash){return None;}
        found=Some(hash.to_ascii_lowercase());
    }
    found
}
// Normal releases publish a SHA-256 list. Verify the exact compatible ZIP using that
// list and the official asset's size, without making a REST API request.
fn checksum_offer(to:&str,from:&str)->Result<Option<Offer>> {
    ensure!(version(to).is_some() && version(from).is_some() && version(to)>version(from),"Invalid update versions");
    let name=asset_name(from,to);
    let base=format!("https://github.com/{REPO}/releases/download/v{to}");
    let Some(res)=public_asset("GET",&format!("{base}/Voice-AI-{to}-SHA256.txt"))? else{return Ok(None)};
    let mut text=String::new();
    res.into_reader().take(256_001).read_to_string(&mut text)?;
    ensure!(text.len()<=256_000,"SHA-256 file too large");
    let Some(sha)=checksum_line(&text,&name) else{return Ok(None)};
    let url=format!("{base}/{name}");
    let Some(res)=public_asset("HEAD",&url)? else{return Ok(None)};
    let size=res.header("Content-Length").and_then(|v|v.parse::<u64>().ok()).context("Missing release asset size")?;
    ensure!(size>0 && size<=LIMIT,"Invalid release asset size");
    Ok(Some(Offer{from:from.to_owned(),to:to.to_owned(),url,sha,size}))
}
// Changelog preview is display-only, fetched from the precise published tag.
const NOTES_LIMIT:usize=512_000;
fn parse_preview_notes(bytes:&[u8],to:&str)->Option<Value>{
    if bytes.len()>NOTES_LIMIT || version(to).is_none(){return None;}
    let data:Value=serde_json::from_slice(bytes).ok()?;
    if data["version"]!=to{return None;}
    let mut out=serde_json::Map::new();
    for (lang,notes) in data["notes"].as_object()?{
        if lang.is_empty()||lang.len()>8||!lang.bytes().all(|b|b.is_ascii_lowercase()){continue;}
        if let Some(a)=notes.as_array(){
            if !a.is_empty()&&a.len()<=100&&a.iter().all(|v|v.as_str().is_some_and(|s|
                !s.trim().is_empty()&&s.chars().count()<=4000&&!s.chars().any(|c|c.is_control()&&!matches!(c,'\n'|'\r'|'\t')))){
                out.insert(lang.clone(),notes.clone());
            }
        }
    }
    (!out.is_empty()).then_some(Value::Object(out))
}
fn preview_notes(to:&str)->Option<Value>{
    version(to)?;
    let url=fresh_url(&format!("https://raw.githubusercontent.com/{REPO}/v{to}/assets/release-notes.json"));
    let client=ureq::AgentBuilder::new().timeout_connect(Duration::from_secs(4)).timeout_read(Duration::from_secs(6)).redirects(0).build();
    let res=client.get(&url).set("Cache-Control","no-cache").set("User-Agent","Voice-AI-Updater").call().ok()?;
    if res.status()!=200||res.get_url()!=url{return None;}
    let mut bytes=Vec::new();
    res.into_reader().take((NOTES_LIMIT+1) as u64).read_to_end(&mut bytes).ok()?;
    parse_preview_notes(&bytes,to)
}
fn remember(s:&mut State,v:Value)->Result<Value>{s.last_reply=Some(v.clone());Ok(v)}
fn exact_offer(to:&str)->Result<Offer> {
    ensure!(version(to).is_some(),"Invalid target version");
    if let Some(o)=checksum_offer(to,VERSION)?{return Ok(o);}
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
        let newest=web_latest_version()?;
        let now=chrono::Utc::now().timestamp();
        let changed=s.latest_version.as_ref()!=Some(&newest);
        if changed {s.last_reply=None;s.latest_version=Some(newest.clone());}
        if version(&newest).unwrap()<=version(VERSION).unwrap() {
            s.offer=None;s.ready=None;
            return remember(&mut s,json!({"status":"current"}));
        }
        if !changed && let Some(mut v)=s.last_reply.clone() {
            if v["status"]=="available" || v["status"]=="ready" {
                if s.ready.is_some(){v["status"]=json!("ready");}
                return Ok(v);
            }
            if now-s.metadata_checked<300 {return Ok(v);}
        }
        s.metadata_checked=now;
        let mut offer=checksum_offer(&newest,VERSION)?;
        // Fallback only on a genuinely newer release and only when needed. Respect API limits.
        if offer.is_none() && let Some(r)=rest_for_check(&mut s,&format!("/tags/v{newest}")) {
            offer=select(&r,VERSION);
        }
        // Before the cutover, legacy clients can need a release bridge. Cumulative
        // clients should go straight to the latest release or show incompatibility.
        if offer.is_none() && !cumulative_client(VERSION) && let Some(list)=rest_for_check(&mut s,"?per_page=100") {
            offer=list.as_array().into_iter().flatten()
                .filter_map(|r|select(r,VERSION)).max_by_key(|o|version(&o.to));
        }
        if let Some(o)=offer {
            let mut reply=json!({"status":"available","version":o.to,"size":o.size});
            if let Some(notes)=preview_notes(&o.to){reply["notes"]=notes;}
            if s.ready.as_ref().is_some_and(|r|r.offer.to==o.to && r.offer.sha==o.sha) {
                s.offer=Some(o);reply["status"]=json!("ready");return remember(&mut s,reply);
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
            let response=agent().get(&fresh_url(&o.url)).set("Cache-Control","no-cache").set("User-Agent","Voice-AI-Updater").call()?;
            let target=response.get_url();
            ensure!(target.starts_with("https://github.com/") || target.starts_with("https://release-assets.githubusercontent.com/") || target.starts_with("https://objects.githubusercontent.com/"),"Invalid download redirect");
            let mut input=response.into_reader();
            let mut out=fs::OpenOptions::new().write(true).create_new(true).open(&file)?;
            let mut hash=Sha256::new();let mut buf=vec![0;1024*1024];let mut done=0u64;let mut last=0;
            loop {let n=input.read(&mut buf)?;if n==0{break;}done=done.checked_add(n as u64).context("Download size overflow")?;ensure!(done<=o.size,"Unexpected download size");hash.update(&buf[..n]);out.write_all(&buf[..n])?;let percent=done*100/o.size;if percent!=last{last=percent;send(json!({"event":"updateProgress","percent":percent}));}}
            ensure!(done==o.size && format!("{:x}",hash.finalize())==o.sha,"Update checksum or size mismatch");
            out.sync_all()?;drop(out);
            // Reject a malformed or uncovered cumulative manifest before claiming the update is ready.
            if cumulative_client(&o.from) {
                let mut zip=zip::ZipArchive::new(File::open(&file)?)?;
                let entries=read_manifest(&mut zip,&o.from,&o.to)?;
                ensure!(zip.len()==entries.len()+1,"Unexpected files in package");
            }
            Ok(())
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
            let nonce=format!("{}-{}",std::process::id(),chrono::Utc::now().timestamp_nanos_opt().context("Invalid update time")?);
            let supervisor=ready.path.parent().context("No update directory")?.join(format!("Voice-AI-Restart-{nonce}.exe"));
            ensure!(!supervisor.exists(),"Restart helper already exists");
            fs::copy(std::env::current_exe()?,&supervisor)?;
            let args=[String::from("--update-bootstrap"),pid.clone(),ready.path.to_string_lossy().into_owned(),to.clone(),nonce.clone()];
            let params=args.iter().map(|a|format!("\"{a}\"")).collect::<Vec<_>>().join(" ");
            fn wide(s:&str)->Vec<u16>{s.encode_utf16().chain([0]).collect()}
            let op=wide("runas");let file=wide(&exe.to_string_lossy());let args=wide(&params);
            let h=unsafe{ShellExecuteW(None,PCWSTR(op.as_ptr()),PCWSTR(file.as_ptr()),PCWSTR(args.as_ptr()),PCWSTR::null(),SW_SHOWNORMAL)};
            ensure!(h.0 as isize>32,"Administrator approval was not granted");
            // This supervisor inherits the original user's token, not the elevated helper's token.
            Command::new(&supervisor).arg("--restart-after-update").arg(pid).arg(root)
                .arg(&ready.path).arg(to).arg(&nonce).arg(&ready.offer.sha)
                .arg(ready.offer.size.to_string()).spawn()?;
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
// Format 1 is retained byte-for-byte semantically for legacy self-updaters.
// Format 2 has one target archive covering exact official source inventories
// for all eligible versions at or above 2.0.6. No arbitrary old bytes are replaced.
fn read_manifest(zip:&mut zip::ZipArchive<File>,from:&str,to:&str)->Result<Vec<Entry>>{
    let from_v=version(from).context("Invalid source version")?;
    let to_v=version(to).context("Invalid target version")?;
    ensure!(to_v>from_v,"Update must advance the version");
    let mut file=zip.by_name("manifest.json")?;
    ensure!(file.size()<=2_000_000 && !file.is_symlink() && !file.is_dir(),"Invalid manifest");
    let mut text=String::new();file.read_to_string(&mut text)?;
    let m:Value=serde_json::from_str(&text)?;
    let cumulative=cumulative_client(from);
    ensure!(m["to"]==to,"Wrong update target");
    if cumulative {
        ensure!(m["format"]==2 && m["min_from"]==CUMULATIVE_MIN && m.get("from").is_none(),"Wrong cumulative update format");
    } else {
        ensure!(m["format"]==1 && m["from"]==from,"Wrong update base or target");
    }
    let list=m["files"].as_array().context("Invalid file list")?;
    ensure!(!list.is_empty() && list.len()<20_000,"Invalid update file count");
    let mut seen=HashSet::new();let mut size=0u64;let mut entries=Vec::new();
    let mut versions: Option<HashSet<String>> = None;
    for item in list {
        let p=item["path"].as_str().context("Missing path")?;
        let rel=allowed_path(p).context("Disallowed update path")?;
        ensure!(seen.insert(p.to_lowercase()),"Duplicate update path");
        let sha=item["sha256"].as_str().context("Missing file checksum")?.to_ascii_lowercase();
        let count=item["size"].as_u64().context("Missing file size")?;
        let before_value=if cumulative {
            let before=item["before"].as_object().context("Missing cumulative source inventory")?;
            ensure!(!before.is_empty() && before.len()<20_000,"Invalid cumulative source inventory");
            let keys:HashSet<String>=before.keys().cloned().collect();
            ensure!(keys.contains(CUMULATIVE_MIN),"Cumulative inventory omits initial base");
            if let Some(expected)=&versions{ensure!(*expected==keys,"Inconsistent cumulative source inventory");}
            else{versions=Some(keys);}
            for (source,digest) in before {
                ensure!(cumulative_client(source)&&version(source).is_some_and(|v|v<to_v),
                    "Invalid cumulative source version");
                ensure!(digest.is_null()||digest.as_str().is_some_and(hex_digest),"Invalid cumulative old checksum");
                // A source distribution cannot lack its program executable.
                if p=="Voice AI Rust.exe"{ensure!(digest.is_string(),"Missing base executable checksum");}
            }
            before.get(from).context("This installed version is not covered by the cumulative update")?
        } else {
            item.get("before").context("Missing old checksum")?
        };
        let before=if before_value.is_null(){None}else{Some(before_value.as_str().context("Invalid old checksum")?.to_ascii_lowercase())};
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
    // A cumulative archive can include files that already equal the target for this exact base.
    let mut unchanged=HashSet::new();
    for e in &entries {
        let target=safe_target(&root,&e.rel,false)?;
        match &e.before {
            Some(sha)=>{
                ensure!(target.is_file(),"Installed file missing from update base: {}",e.rel.display());
                let (bytes,installed)=digest_file(&target)?;
                ensure!(installed==*sha,"Installed file differs from update base: {}",e.rel.display());
                if installed==e.sha && bytes==e.size {unchanged.insert(e.rel.clone());}
            }
            None=>ensure!(!target.exists(),"Unexpected existing file: {}",e.rel.display())
        }
    }
    let stage=root.join(format!(".voice-ai-update-{}-{}",to,std::process::id()));
    fs::create_dir(&stage)?;
    let fresh=stage.join("new");let backup=stage.join("backup");
    fs::create_dir(&fresh)?;fs::create_dir(&backup)?;
    for e in &entries {
        let mut file=zip.by_name(&format!("files/{}",path_slash(&e.rel)))?;
        ensure!(!file.is_symlink() && !file.is_dir() && file.size()==e.size && file.name()?.as_ref()==format!("files/{}",path_slash(&e.rel)).as_str(),"Unexpected ZIP entry");
        let dest=safe_target(&fresh,&e.rel,true)?;
        let mut out=fs::OpenOptions::new().write(true).create_new(true).open(&dest)?;
        let copied=std::io::copy(&mut (&mut file).take(e.size+1),&mut out)?;out.sync_all()?;
        ensure!(copied==e.size && digest_file(&dest)?.1==e.sha,"Invalid extracted file");
    }
    // All bytes validated before touching any existing program files. Roll back on any failed replacement.
    let mut applied:Vec<(&Entry,bool)>=Vec::new();
    let result=(||->Result<()>{
        for e in &entries {
            if unchanged.contains(&e.rel){continue;}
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
fn receipt_path(root:&Path,to:&str,nonce:&str)->Result<PathBuf>{
    ensure!(version(to).is_some() && !nonce.is_empty() && nonce.len()<=64 &&
        nonce.bytes().all(|b|b.is_ascii_digit()||b==b'-'),"Invalid update receipt");
    Ok(root.join(format!(".voice-ai-update-{to}-{nonce}.result")))
}
fn write_receipt(root:&Path,to:&str,nonce:&str,success:bool)->Result<()>{
    let mut f=fs::OpenOptions::new().write(true).create_new(true).open(receipt_path(root,to,nonce)?)?;
    f.write_all(if success {b"ok"} else {b"failed"})?;
    f.sync_all()?;Ok(())
}
fn verify_installed_files(root:&Path,package:&Path,from:&str,to:&str)->Result<()>{
    let mut zip=zip::ZipArchive::new(File::open(package)?)?;
    for e in read_manifest(&mut zip,from,to)? {
        let target=safe_target(root,&e.rel,false)?;
        ensure!(digest_file(&target)?==(e.size,e.sha),"Updated file did not verify: {}",e.rel.display());
    }
    Ok(())
}
fn reopen(root:&Path,to:&str)->Result<()>{
    ensure!(version(to)>version(VERSION),"Invalid restart version");
    Command::new(root.join("Voice AI Rust.exe")).arg("--updated-from").arg(VERSION).current_dir(root).spawn()?;
    Ok(())
}
fn restart_after_update(args:&[String])->Result<()>{
    ensure!(args.len()==8,"Invalid restart invocation");
    let pid=args[1].parse()?;
    let root=PathBuf::from(&args[2]).canonicalize()?;
    let package=PathBuf::from(&args[3]);let to=&args[4];let nonce=&args[5];
    ensure!(root.join("installed.flag").is_file()&&!root.join("Cargo.toml").exists(),"Invalid installed destination");
    ensure!(version(to)>version(VERSION)&&hex_digest(&args[6]),"Invalid restart metadata");
    let size=args[7].parse::<u64>()?;
    ensure!(digest_file(&package)?==(size,args[6].clone()),"Update package changed");
    let receipt=receipt_path(&root,to,nonce)?;
    wait_for(pid)?;
    let start=std::time::Instant::now();
    // A bounded wait is only a failure guard; the protected receipt signals actual completion.
    loop {
        if let Ok(s)=fs::read_to_string(&receipt) {
            if s=="failed" {bail!("Update failed; Voice AI was not restarted");}
            if s=="ok" {break;}
        }
        ensure!(start.elapsed()<Duration::from_secs(900),"Update did not report successful completion");
        thread::sleep(Duration::from_millis(250));
    }
    verify_installed_files(&root,&package,VERSION,to)?;
    let home=PathBuf::from(std::env::var_os("LOCALAPPDATA").context("LOCALAPPDATA")?).join("Voice AI Rust");
    let locks=check_idle(&home,false)?;drop(locks);
    reopen(&root,to)
}
// Clean only artifacts that were created by the updater, and only after the
// new version has been started by the verified restart supervisor. The old
// updater can still install this version, so the migration cleanup lives in
// the new application rather than depending on already-upgraded helpers.
fn decimal(s:&str)->bool { !s.is_empty() && s.len()<=24 && s.bytes().all(|b|b.is_ascii_digit()) }
fn old_or_current(v:&str,current:[u64;3])->bool {version(v).is_some_and(|n|n<=current)}
fn root_artifact(name:&str,current:[u64;3])->Option<bool>{
    if let Some(pid)=name.strip_prefix(".voice-ai-updater-").and_then(|x|x.strip_suffix(".exe")) {
        return decimal(pid).then_some(false);
    }
    let rest=name.strip_prefix(".voice-ai-update-")?;
    let (v,tail)=rest.split_once('-')?;
    if !old_or_current(v,current){return None;}
    if let Some(nonce)=tail.strip_suffix(".result") {
        let (pid,timestamp)=nonce.split_once('-')?;
        return (decimal(pid)&&decimal(timestamp)).then_some(false);
    }
    decimal(tail).then_some(true)
}
fn safe_artifact_tree(path:&Path)->bool{
    let Ok(m)=fs::symlink_metadata(path) else{return false};
    if reparse(&m){return false;}
    if m.is_dir(){fs::read_dir(path).is_ok_and(|list|list.into_iter().all(|e|e.is_ok_and(|e|safe_artifact_tree(&e.path()))))}else{m.is_file()}
}
fn stage_shape(path:&Path)->bool{
    // The historical staging roots contain exactly new/backup trees. Refuse a
    // similarly named unrelated directory, unknown top-level members or links.
    let Ok(list)=fs::read_dir(path) else{return false};
    let mut count=0;
    for e in list {let Ok(e)=e else{return false};let p=e.path();let n=e.file_name();
        if !matches!(n.to_str(),Some("new"|"backup")) || !fs::symlink_metadata(&p).is_ok_and(|m|m.is_dir()&&!reparse(&m)) || !safe_artifact_tree(&p){return false;}
        let Ok(children)=fs::read_dir(&p) else{return false};
        if !children.into_iter().all(|c|c.is_ok_and(|c|matches!(c.file_name().to_str(),Some("Voice AI Rust.exe"|"assets"|"engine")))){return false;}
        count+=1;
    }
    count==2
}
fn remove_root_artifacts(root:&Path,current:[u64;3])->Result<bool>{
    // Windows Program Files is protected. Validate every exact child and never
    // follow reparse points. Failed deletions are reported for optional retry.
    let root=root.canonicalize()?;
    let mut pending=false;
    for entry in fs::read_dir(&root)? {let entry=entry?;let name=entry.file_name();let Some(name)=name.to_str() else{continue};
        let Some(dir)=root_artifact(name,current) else{continue};let path=entry.path();
        let Ok(meta)=fs::symlink_metadata(&path) else{continue};
        if reparse(&meta)||meta.is_dir()!=dir||!path.canonicalize().is_ok_and(|p|p.parent()==Some(root.as_path())){continue;}
        let result=if dir&&stage_shape(&path){fs::remove_dir_all(&path)}else if !dir&&meta.is_file(){fs::remove_file(&path)}else{continue};
        if result.is_err(){pending=true;}
    }
    Ok(pending)
}
fn temp_artifact_version(name:&str,current:[u64;3])->Option<&str>{
    let (v,tail)=name.strip_prefix("VoiceAI-update-")?.split_once('-')?;
    let (pid,stamp)=tail.split_once('-')?;
    (old_or_current(v,current)&&decimal(pid)&&decimal(stamp)).then_some(v)
}
fn temp_artifact_file(name:&str,target:&str)->bool{
    if name=="Voice-AI-Updater.exe" {return true;}
    if let Some(nonce)=name.strip_prefix("Voice-AI-Restart-").and_then(|s|s.strip_suffix(".exe")) {
        return nonce.split_once('-').is_some_and(|(pid,stamp)|decimal(pid)&&decimal(stamp));
    }
    if name==format!("Voice-AI-Update-to-{target}-x64.zip"){return true;}
    name.strip_prefix(&format!("Voice-AI-{target}-update-from-")).and_then(|x|x.strip_suffix("-x64.zip")).is_some_and(|v|version(v).is_some()&&version(v)<version(target))
}
fn clean_temp_artifacts(temp:&Path,current:[u64;3])->Result<bool>{
    let temp=temp.canonicalize()?;let mut pending=false;
    for entry in fs::read_dir(&temp)? {let entry=entry?;let name=entry.file_name();let Some(name)=name.to_str() else{continue};
        let Some(target)=temp_artifact_version(name,current) else{continue};let path=entry.path();
        if !fs::symlink_metadata(&path).is_ok_and(|m|m.is_dir()&&!reparse(&m))||!path.canonicalize().is_ok_and(|p|p.parent()==Some(temp.as_path())){continue;}
        let Ok(list)=fs::read_dir(&path) else{continue};
        let files:Vec<_>=list.collect::<std::io::Result<_>>()?;
        if !files.iter().all(|e|e.file_name().to_str().is_some_and(|n|temp_artifact_file(n,target))&&fs::symlink_metadata(e.path()).is_ok_and(|m|m.is_file()&&!reparse(&m))){continue;}
        for e in files { if fs::remove_file(e.path()).is_err(){pending=true;} }
        if fs::remove_dir(&path).is_err(){pending=true;}
    }
    Ok(pending)
}
fn cleanup_root()->Result<PathBuf>{
    let exe=std::env::current_exe()?.canonicalize()?;
    ensure!(exe.file_name().and_then(|n|n.to_str())==Some("Voice AI Rust.exe"),"Invalid cleanup executable");
    let root=exe.parent().context("Missing application folder")?.to_owned();
    ensure!(!root.join("Cargo.toml").exists()&&root.join("Voice AI Rust.exe").is_file(),"Invalid cleanup folder");
    Ok(root)
}
fn valid_updated_from(from:&str)->bool {version(from).is_some()&&version(from)<version(VERSION)}
fn empty_stage_tree(path:&Path)->bool {
    fs::symlink_metadata(path).is_ok_and(|m|m.is_dir()&&!reparse(&m))
        && fs::read_dir(path).is_ok_and(|list|list.into_iter().all(|e|e.is_ok_and(|e|empty_stage_tree(&e.path()))))
}
// The 2.0.2/2.0.3 helpers did not pass --updated-from. Recognize their
// successful transaction only if the current target stage is empty of new
// files, the original executable backup matches the manifest, and every
// installed destination matches the legacy archive. An incomplete or
// unavailable package must never trigger deletion of recovery files.
fn legacy_success_from(root:&Path,temp:&Path,to:&str)->Option<String>{
    let current=version(to)?;
    let prefix=format!(".voice-ai-update-{to}-");
    let stages:Vec<_>=fs::read_dir(root).ok()?.flatten().filter_map(|e|{
        let name=e.file_name();let name=name.to_str()?;
        let path=e.path();
        if name.starts_with(&prefix)&&root_artifact(name,current)==Some(true)
            && fs::symlink_metadata(&path).is_ok_and(|m|m.is_dir()&&!reparse(&m))
            && stage_shape(&path)&&empty_stage_tree(&path.join("new"))
            && path.join("backup/Voice AI Rust.exe").is_file(){Some(path)}else{None}
    }).collect();
    if stages.is_empty(){return None;}
    for dir in fs::read_dir(temp).ok()?.flatten(){
        let name=dir.file_name();let Some(name)=name.to_str() else{continue};
        let path=dir.path();
        if temp_artifact_version(name,current)!=Some(to)
            || !fs::symlink_metadata(&path).is_ok_and(|m|m.is_dir()&&!reparse(&m)){continue;}
        for from in ["2.0.2","2.0.3"]{
            if version(from)>=Some(current){continue;}
            let package=path.join(format!("Voice-AI-{to}-update-from-{from}-x64.zip"));
            if !fs::symlink_metadata(&package).is_ok_and(|m|m.is_file()&&!reparse(&m)){continue;}
            let evidence=(||->Result<bool>{
                let mut zip=zip::ZipArchive::new(File::open(&package)?)?;
                let entries=read_manifest(&mut zip,from,to)?;
                let old=entries.iter().find(|e|e.rel==Path::new("Voice AI Rust.exe"))
                    .and_then(|e|e.before.as_deref()).context("Missing legacy executable checksum")?;
                if !stages.iter().any(|p|digest_file(&p.join("backup/Voice AI Rust.exe")).is_ok_and(|(_,h)|h==old)){return Ok(false);}
                drop(zip);
                verify_installed_files(root,&package,from,to)?;
                Ok(true)
            })();
            if evidence.is_ok_and(|v|v){return Some(from.to_owned());}
        }
    }
    None
}
pub fn cleanup_after_start(args:&[String]){
    let marker=args.windows(2).find(|a|a[0]=="--updated-from").map(|a|a[1].clone());
    let Ok(root)=cleanup_root() else{return;};
    thread::spawn(move || {
        let from=match marker {
            Some(from) if valid_updated_from(&from)=>from,
            Some(_)=>return,
            None=>match legacy_success_from(&root,&std::env::temp_dir(),VERSION){Some(from)=>from,None=>return}
        };
        let current=version(VERSION).unwrap();
        // Previous supervisor/portable helper may still hold its executable.
        for _ in 0..20 {if !clean_temp_artifacts(&std::env::temp_dir(),current).unwrap_or(true){break;}thread::sleep(Duration::from_millis(500));}
        if remove_root_artifacts(&root,current).unwrap_or(true)&&root.join("installed.flag").is_file(){
            // Older elevated helpers cannot clean their own binaries. Request
            // elevation only for residual protected artifacts after success.
            let wide=|s:&str|s.encode_utf16().chain([0]).collect::<Vec<_>>();
            let op=wide("runas");let file=wide(&root.join("Voice AI Rust.exe").to_string_lossy());let params=wide(&format!("--cleanup-after-update {from}"));
            unsafe{ShellExecuteW(None,PCWSTR(op.as_ptr()),PCWSTR(file.as_ptr()),PCWSTR(params.as_ptr()),PCWSTR::null(),SW_SHOWNORMAL)};
        }
    });
}
fn elevated_cleanup(args:&[String])->Result<()>{
    ensure!(args.len()==2&&valid_updated_from(&args[1]),"Invalid cleanup invocation");
    let root=cleanup_root()?;
    ensure!(root.join("installed.flag").is_file(),"Invalid installed cleanup folder");
    for _ in 0..20 {if !remove_root_artifacts(&root,version(VERSION).unwrap())?{return Ok(());}thread::sleep(Duration::from_millis(500));}
    bail!("Some old update files are still in use; they were retained safely.")
}
pub fn release_notes(lang:&str)->Value{
    let args:Vec<String>=std::env::args().collect();
    let Some(from)=args.windows(2).find(|a|a[0]=="--updated-from").map(|a|a[1].as_str()) else {return json!(null)};
    if version(from).is_none() || version(from)>=version(VERSION) {return json!(null)}
    let Ok(data)=read(resource("assets/release-notes.json")) else {return json!(null)};
    if data["version"]!=VERSION {return json!(null)}
    let notes=&data["notes"][lang];
    if notes.as_array().is_some_and(|a|!a.is_empty()&&a.iter().all(|v|v.as_str().is_some_and(|s|!s.trim().is_empty()))){notes.clone()}else{json!(null)}
}
pub fn helper(args:&[String])->Result<()>{
    let mode=args.first().map(String::as_str).unwrap_or("");
    if mode=="--restart-after-update" {return restart_after_update(args);}
    if mode=="--cleanup-after-update" {return elevated_cleanup(args);}
    if mode=="--update-bootstrap" {
        ensure!(args.len()==5,"Invalid update bootstrap");
        let pid=args[1].parse()?;
        let package=PathBuf::from(&args[2]);let to=&args[3];let nonce=&args[4];
        let exe=std::env::current_exe()?;let root=exe.parent().context("Missing program folder")?.to_owned();
        receipt_path(&root,to,nonce)?;
        ensure!(root.join("installed.flag").is_file() && !root.join("Cargo.toml").is_file(),"Not an installed copy");
        let result=(||->Result<()>{
            let offer=exact_offer(to)?;verify(&package,&offer)?;wait_for(pid)?;
            let helper=root.join(format!(".voice-ai-updater-{}.exe",std::process::id()));
            ensure!(!helper.exists(),"Update helper already exists");fs::copy(exe,&helper)?;
            Command::new(&helper).arg("--apply-update").arg(std::process::id().to_string()).arg(&root).arg(&package).arg(to).arg("installed").arg(nonce).spawn()?;
            Ok(())
        })();
        if result.is_err(){let _=write_receipt(&root,to,nonce,false);}
        return result;
    }
    ensure!(mode=="--apply-update" && matches!(args.len(),6|7),"Invalid updater invocation");
    let pid=args[1].parse()?;let root=PathBuf::from(&args[2]).canonicalize()?;let package=PathBuf::from(&args[3]);let to=&args[4];
    let installed=args[5]=="installed";
    ensure!(root.join("installed.flag").is_file()==installed && !root.join("Cargo.toml").is_file(),"Invalid update destination");
    if installed{ensure!(std::env::current_exe()?.parent().context("Invalid updater")?.canonicalize()?==root,"Invalid installed updater");}
    ensure!((installed && args.len()==7)||(!installed && args.len()==6&&args[5]=="portable"),"Invalid updater mode");
    if installed {receipt_path(&root,to,&args[6])?;}
    let result=(||->Result<()>{
        wait_for(pid)?;
        let offer=exact_offer(to)?;verify(&package,&offer)?;
        let home=if installed{PathBuf::from(std::env::var_os("LOCALAPPDATA").context("LOCALAPPDATA")?).join("Voice AI Rust")}else{root.clone()};
        let locks=check_idle(&home,false)?;
        apply_delta(&root,&package,VERSION,to)?;
        drop(locks);
        Ok(())
    })();
    if installed {
        // Elevated helper never launches the normal application.
        write_receipt(&root,to,&args[6],result.is_ok())?;
        result
    } else {
        result?;
        verify_installed_files(&root,&package,VERSION,to)?;
        reopen(&root,to)
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn preview_notes_require_exact_version_and_bounded_text(){
        let payload=json!({"version":"2.1.0","notes":{"en":["Preview"],"pt":["Mudanca"],"xx":[1],"bad/key":["bad"],"es":[],"ab":[""]}});
        let bytes=payload.to_string();
        let parsed=parse_preview_notes(bytes.as_bytes(),"2.1.0").unwrap();
        assert_eq!(parsed,json!({"en":["Preview"],"pt":["Mudanca"]}));
        assert!(parse_preview_notes(bytes.as_bytes(),"2.1.1").is_none());
        assert!(parse_preview_notes(b"not JSON","2.1.0").is_none());
        assert!(parse_preview_notes(&vec![b' ';NOTES_LIMIT+1],"2.1.0").is_none());
        assert!(parse_preview_notes(br#"{"version":"2.1.0","notes":{"en":["\u0000"]}}"#,"2.1.0").is_none());
        assert!(parse_preview_notes(bytes.as_bytes(),"../bad").is_none());
    }
    #[test]
    #[ignore = "Read-only network check against the current official tag"]
    fn live_preview_notes() -> Result<()> {
        let target=web_latest_version()?;
        let notes=preview_notes(&target).context("Official localized changelog not available")?;
        assert_eq!(notes.as_object().unwrap().len(),101);
        assert!(!notes["en"].as_array().unwrap().is_empty());
        println!("Fetched localized release notes from v{target}, without a package download");
        Ok(())
    }
    #[test] fn post_update_cleanup_is_limited_to_known_artifacts(){
        let current=version("2.0.7").unwrap();
        let root=std::env::temp_dir().join(format!("voice-ai-cleanup-fixture-{}-{}",std::process::id(),chrono::Utc::now().timestamp_nanos_opt().unwrap()));
        fs::create_dir(&root).unwrap();
        for p in [".voice-ai-update-2.0.3-123/backup/assets",".voice-ai-update-2.0.3-123/new",".voice-ai-update-2.0.8-456/backup",".voice-ai-update-2.0.8-456/new",".voice-ai-update-2.0.6-789/backup",".voice-ai-update-2.0.6-789/new","profiles","VoiceAI-update-2.0.7-42-12345","VoiceAI-update-2.0.7-99-12345"] {fs::create_dir_all(root.join(p)).unwrap();}
        for p in [".voice-ai-update-2.0.3-123/backup/assets/en.json",".voice-ai-update-2.0.6-789/personal.txt",".voice-ai-updater-31452.exe",".voice-ai-update-2.0.6-20244-1798599246477428800.result",".voice-ai-update-2.0.8-42-123.result",".voice-ai-updater-personal.exe","profiles/user.wav","Voice AI Rust.exe","VoiceAI-update-2.0.7-42-12345/Voice-AI-Update-to-2.0.7-x64.zip","VoiceAI-update-2.0.7-42-12345/Voice-AI-Restart-42-12345.exe","VoiceAI-update-2.0.7-99-12345/personal.txt"]{fs::write(root.join(p),b"fixture").unwrap();}
        assert!(!remove_root_artifacts(&root,current).unwrap());assert!(!clean_temp_artifacts(&root,current).unwrap());
        for p in [".voice-ai-update-2.0.3-123",".voice-ai-updater-31452.exe",".voice-ai-update-2.0.6-20244-1798599246477428800.result","VoiceAI-update-2.0.7-42-12345"] {assert!(!root.join(p).exists(),"{p}");}
        for p in [".voice-ai-update-2.0.8-456",".voice-ai-update-2.0.6-789/personal.txt",".voice-ai-update-2.0.8-42-123.result",".voice-ai-updater-personal.exe","profiles/user.wav","Voice AI Rust.exe","VoiceAI-update-2.0.7-99-12345/personal.txt"]{assert!(root.join(p).exists(),"{p}");}
        assert!(root.canonicalize().unwrap().starts_with(std::env::temp_dir().canonicalize().unwrap()));fs::remove_dir_all(root).unwrap();
    }
    #[test] fn legacy_cleanup_requires_completed_manifest_and_backup(){
        use zip::write::SimpleFileOptions;
        let work=std::env::temp_dir().join(format!("voice-ai-legacy-cleanup-{}-{}",std::process::id(),chrono::Utc::now().timestamp_nanos_opt().unwrap()));
        let root=work.join("app");let temp=work.join("temp");
        fs::create_dir_all(root.join("assets")).unwrap();
        let dir=temp.join("VoiceAI-update-2.0.7-42-12345");fs::create_dir_all(&dir).unwrap();
        let package=dir.join("Voice-AI-2.0.7-update-from-2.0.2-x64.zip");
        fs::write(root.join("Voice AI Rust.exe"),b"old exe").unwrap();
        fs::write(root.join("assets/en.json"),b"old locale").unwrap();
        let hash=|b:&[u8]|format!("{:x}",Sha256::digest(b));
        let entries=[("Voice AI Rust.exe",b"old exe".as_slice(),b"new exe".as_slice()),("assets/en.json",b"old locale".as_slice(),b"new locale".as_slice())];
        let manifest=json!({"format":1,"from":"2.0.2","to":"2.0.7","files":entries.iter().map(|(p,old,new)|json!({"path":p,"before":hash(old),"sha256":hash(new),"size":new.len()})).collect::<Vec<_>>()});
        let mut z=zip::ZipWriter::new(File::create(&package).unwrap());
        z.start_file("manifest.json",SimpleFileOptions::default()).unwrap();z.write_all(manifest.to_string().as_bytes()).unwrap();
        for (p,_,b) in entries {z.start_file(format!("files/{p}"),SimpleFileOptions::default()).unwrap();z.write_all(b).unwrap();}z.finish().unwrap();
        assert_eq!(legacy_success_from(&root,&temp,"2.0.7"),None);
        apply_delta(&root,&package,"2.0.2","2.0.7").unwrap();
        let stage=root.join(format!(".voice-ai-update-2.0.7-{}",std::process::id()));
        assert_eq!(legacy_success_from(&root,&temp,"2.0.7"),Some("2.0.2".to_owned()));
        fs::write(root.join("assets/en.json"),b"damaged").unwrap();
        assert_eq!(legacy_success_from(&root,&temp,"2.0.7"),None);
        fs::write(root.join("assets/en.json"),b"new locale").unwrap();
        fs::write(stage.join("new/partial"),b"partial").unwrap();
        assert_eq!(legacy_success_from(&root,&temp,"2.0.7"),None);
        assert!(work.canonicalize().unwrap().starts_with(std::env::temp_dir().canonicalize().unwrap()));fs::remove_dir_all(work).unwrap();
    }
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
        assert!(receipt_path(&root,"2.0.2","../private").is_err());
        assert!(receipt_path(&root,"2.0.2/../../x","1-2").is_err());
        assert!(verify_installed_files(&root,&package,"2.0.1","2.0.2").is_err());
        assert!(apply_delta(&root,&package,"2.0.0","2.0.2").is_err());
        assert_eq!(fs::read(root.join("Voice AI Rust.exe")).unwrap(),b"old exe");
        apply_delta(&root,&package,"2.0.1","2.0.2").unwrap();
        assert_eq!(fs::read(root.join("Voice AI Rust.exe")).unwrap(),b"new exe");
        assert_eq!(fs::read(root.join("assets/old.json")).unwrap(),b"new locale");
        verify_installed_files(&root,&package,"2.0.1","2.0.2").unwrap();
        write_receipt(&root,"2.0.2","123-456",true).unwrap();
        assert_eq!(fs::read_to_string(receipt_path(&root,"2.0.2","123-456").unwrap()).unwrap(),"ok");
        assert!(write_receipt(&root,"2.0.2","123-456",false).is_err());
        fs::write(root.join("assets/old.json"),b"damaged").unwrap();
        assert!(verify_installed_files(&root,&package,"2.0.1","2.0.2").is_err());
        fs::write(root.join("assets/old.json"),b"new locale").unwrap();
        for (p,b) in [("data/settings.json",b"keep settings".as_slice()),("models/user.gguf",b"keep model".as_slice()),("profiles/user.wav",b"keep voice".as_slice()),("exports/user.wav",b"keep audio".as_slice())] {assert_eq!(fs::read(root.join(p)).unwrap(),b);}
        assert!(apply_delta(&root,&package,"2.0.1","2.0.2").is_err());
        // This directory is uniquely created by this test under the system temp directory.
        assert!(root.canonicalize().unwrap().starts_with(std::env::temp_dir().canonicalize().unwrap()));
        fs::remove_dir_all(root).unwrap();
    }
    #[test] fn cumulative_asset_selection_and_numeric_versions(){
        let name="Voice-AI-Update-to-2.0.10-x64.zip";
        let mut release=json!({"draft":false,"prerelease":false,"tag_name":"v2.0.10","assets":[
            {"name":name,"state":"uploaded","browser_download_url":format!("https://github.com/{REPO}/releases/download/v2.0.10/{name}"),"digest":format!("sha256:{}","a".repeat(64)),"size":100}
        ]});
        assert_eq!(asset_name("2.0.5","2.0.6"),"Voice-AI-2.0.6-update-from-2.0.5-x64.zip");
        assert_eq!(asset_name("2.0.6","2.0.10"),name);
        assert_eq!(asset_name("2.0.9","2.0.10"),name);
        assert!(select(&release,"2.0.6").is_some());
        assert!(select(&release,"2.0.9").is_some());
        for base in ["2.0.5","2.0.10","2.1.0","2.0.06","2.0.11"]{assert!(select(&release,base).is_none(),"{base}");}
        release["assets"][0]["name"]=json!("Voice-AI-2.0.10-update-from-2.0.6-x64.zip");
        assert!(select(&release,"2.0.6").is_none());
    }

    fn write_test_zip(path:&Path,manifest:&Value,entries:&[(&str,&[u8])]){
        use zip::write::SimpleFileOptions;
        let mut z=zip::ZipWriter::new(File::create(path).unwrap());
        z.start_file("manifest.json",SimpleFileOptions::default()).unwrap();
        z.write_all(manifest.to_string().as_bytes()).unwrap();
        for (p,b) in entries {z.start_file(format!("files/{p}"),SimpleFileOptions::default()).unwrap();z.write_all(b).unwrap();}
        z.finish().unwrap();
    }
    fn cumulative_fixture()->(Value,Vec<(&'static str,&'static [u8])>){
        let hash=|b:&[u8]|format!("{:x}",Sha256::digest(b));
        let entries=vec![
            ("Voice AI Rust.exe",b"target exe".as_slice()),
            ("assets/locale.json",b"target locale".as_slice()),
            ("assets/new.json",b"new file".as_slice()),
        ];
        let manifest=json!({"format":2,"min_from":"2.0.6","to":"2.0.10","files":[
            {"path":entries[0].0,"before":{"2.0.6":hash(b"base exe 6"),"2.0.9":hash(b"base exe 9")},"sha256":hash(entries[0].1),"size":entries[0].1.len()},
            {"path":entries[1].0,"before":{"2.0.6":hash(b"old locale"),"2.0.9":hash(entries[1].1)},"sha256":hash(entries[1].1),"size":entries[1].1.len()},
            {"path":entries[2].0,"before":{"2.0.6":null,"2.0.9":hash(entries[2].1)},"sha256":hash(entries[2].1),"size":entries[2].1.len()}
        ]});
        (manifest,entries)
    }
    #[test] fn cumulative_skips_versions_and_preserves_data(){
        let work=std::env::temp_dir().join(format!("voice-ai-cumulative-{}-{}",std::process::id(),chrono::Utc::now().timestamp_nanos_opt().unwrap()));
        fs::create_dir(&work).unwrap();
        let (manifest,entries)=cumulative_fixture();
        let package=work.join(asset_name("2.0.6","2.0.10"));
        write_test_zip(&package,&manifest,&entries);
        for base in ["2.0.6","2.0.9"]{
            let root=work.join(base);fs::create_dir(&root).unwrap();
            for d in ["assets","engine","data","models","profiles","exports","test_seeds"]{fs::create_dir(root.join(d)).unwrap();}
            fs::write(root.join("Voice AI Rust.exe"),if base=="2.0.6"{b"base exe 6"}else{b"base exe 9"}).unwrap();
            if base=="2.0.6"{
                fs::write(root.join("assets/locale.json"),b"old locale").unwrap();
            }else{
                fs::write(root.join("assets/locale.json"),b"target locale").unwrap();
                fs::write(root.join("assets/new.json"),b"new file").unwrap();
            }
            for p in ["data/settings.json","data/jobs.json","models/user.gguf","profiles/user.wav","exports/user.wav","test_seeds/user.json"]{
                fs::write(root.join(p),b"keep user data").unwrap();
            }
            fs::write(root.join("engine/unchanged.dll"),b"keep engine").unwrap();
            let backup=root.join(format!(".voice-ai-update-2.0.10-{}/backup",std::process::id()));
            assert!(apply_delta(&root,&package,"2.0.8","2.0.10").is_err(),"uncovered base");
            assert!(apply_delta(&root,&package,"2.0.5","2.0.10").is_err(),"legacy base");
            apply_delta(&root,&package,base,"2.0.10").unwrap();
            verify_installed_files(&root,&package,base,"2.0.10").unwrap();
            assert_eq!(fs::read(root.join("engine/unchanged.dll")).unwrap(),b"keep engine");
            for p in ["data/settings.json","data/jobs.json","models/user.gguf","profiles/user.wav","exports/user.wav","test_seeds/user.json"]{
                assert_eq!(fs::read(root.join(p)).unwrap(),b"keep user data", "{p}");
            }
            assert!(backup.join("Voice AI Rust.exe").exists());
            if base=="2.0.9"{
                assert!(!backup.join("assets/locale.json").exists(),"identical locale must not be replaced");
                assert!(!backup.join("assets/new.json").exists(),"identical new file must not be replaced");
            }
        }
        assert!(work.canonicalize().unwrap().starts_with(std::env::temp_dir().canonicalize().unwrap()));
        fs::remove_dir_all(work).unwrap();
    }

    #[test] fn cumulative_malformed_manifest_and_modified_base_are_rejected(){
        let work=std::env::temp_dir().join(format!("voice-ai-cumulative-bad-{}-{}",std::process::id(),chrono::Utc::now().timestamp_nanos_opt().unwrap()));
        fs::create_dir(&work).unwrap();
        let (manifest,entries)=cumulative_fixture();
        let package=work.join("fixture.zip");
        for kind in 0..9{
            let mut bad=manifest.clone();
            match kind {
                0=>bad["min_from"]=json!("2.0.5"),
                1=>bad["to"]=json!("2.0.9"),
                2=>bad["files"][1]["path"]=json!("data/settings.json"),
                3=>bad["files"][1]["before"]["2.0.9"]=json!("bad hash"),
                4=>{bad["files"][1]["before"].as_object_mut().unwrap().remove("2.0.9");},
                5=>bad["files"][0]["before"]["2.0.6"]=Value::Null,
                6=>bad["files"][1]["path"]=json!("ASSETS/locale.json"),
                7=>bad["files"][2]["path"]=json!("assets/LOCALE.JSON"),
                8=>bad["files"][2]["before"]["2.0.10"]=json!(null),
                _=>unreachable!()
            }
            write_test_zip(&package,&bad,&entries);
            let mut zip=zip::ZipArchive::new(File::open(&package).unwrap()).unwrap();
            assert!(read_manifest(&mut zip,"2.0.6","2.0.10").is_err(),"malformed fixture {kind}");
        }
        let root=work.join("app");fs::create_dir(&root).unwrap();
        fs::create_dir(root.join("assets")).unwrap();
        fs::write(root.join("Voice AI Rust.exe"),b"base exe 6").unwrap();
        fs::write(root.join("assets/locale.json"),b"user changed locale").unwrap();
        write_test_zip(&package,&manifest,&entries);
        assert!(apply_delta(&root,&package,"2.0.6","2.0.10").is_err());
        assert_eq!(fs::read(root.join("Voice AI Rust.exe")).unwrap(),b"base exe 6");
        assert_eq!(fs::read(root.join("assets/locale.json")).unwrap(),b"user changed locale");
        assert!(!root.join("assets/new.json").exists());
        fs::write(root.join("assets/locale.json"),b"old locale").unwrap();
        // A corrupted payload cannot replace any existing application file, even when manifest/base are valid.
        let mut corrupt=entries.clone();corrupt[2].1=b"bad file";
        write_test_zip(&package,&manifest,&corrupt);
        assert!(apply_delta(&root,&package,"2.0.6","2.0.10").is_err());
        assert_eq!(fs::read(root.join("Voice AI Rust.exe")).unwrap(),b"base exe 6");
        assert_eq!(fs::read(root.join("assets/locale.json")).unwrap(),b"old locale");
        assert!(!root.join("assets/new.json").exists());
        assert!(work.canonicalize().unwrap().starts_with(std::env::temp_dir().canonicalize().unwrap()));
        fs::remove_dir_all(work).unwrap();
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
    #[test]
    fn public_release_metadata_parsing(){
        assert_eq!(version_from_location("https://github.com/thedjcody/Voice-AI/releases/tag/v2.0.2").as_deref(),Some("2.0.2"));
        assert!(version_from_location("https://other.invalid/thedjcody/Voice-AI/releases/tag/v2.0.2").is_none());
        assert!(version_from_location("/thedjcody/Voice-AI/releases/tag/v2.0.2-beta").is_none());
        let name=asset_name("2.0.1","2.0.2"); let hash="a".repeat(64);
        let line=format!("{hash}  {name}\n");
        assert_eq!(checksum_line(&line,&name),Some(hash));
        assert!(checksum_line(&(line.clone()+&line),&name).is_none());
    }
    #[test]
    #[ignore = "Live public-release metadata, no REST API"]
    fn live_checksum_offer(){
        assert!(checksum_offer("2.0.2","2.0.1").unwrap().is_none());
    }
}
