use super::*;
use sha2::{Digest, Sha256};
use std::io::{Read, Write};
use std::sync::atomic::AtomicU64;
// A model's identity remains the catalog filename; only its storage changes.
// Groups with different auxiliary bytes under the same basename need separate
// namespaces inside the family. The engine resolves companions beside the model.
static MODEL_FILES: LazyLock<Mutex<()>> = LazyLock::new(|| Mutex::new(()));
fn component(s: &str) -> bool {
    !s.is_empty() && s != "." && s != ".." && !s.ends_with(['.', ' '])
        && !s.contains(['/', '\\', ':', '*', '?', '"', '<', '>', '|', '\0'])
}
fn safe_directory(root: &Path, dir: &Path) -> Result<()> {
    ensure!(plain_dir(root) || !root.exists(), "Linked models root");
    let mut path = root.to_owned();
    for c in dir.strip_prefix(root)?.components() {
        ensure!(matches!(c, std::path::Component::Normal(_)), "Invalid model folder");
        path.push(c);
        if path.symlink_metadata().is_ok() {
            ensure!(plain_dir(&path), "Linked model folder");
        }
    }
    Ok(())
}
fn family_at(root: &Path, name: &str) -> Result<PathBuf> {
    let pkg = &catalog()["models"][name];
    ensure!(pkg.is_object() && component(name), "Unknown model");
    let family = strv(pkg, "family");
    let label = strv(&catalog()["families"][family], "label");
    ensure!(component(label), "Invalid family folder");
    let mut dir = root.join(label);
    if matches!(family, "pocket_tts" | "pocket_tts_small" | "gradium_phonon") {
        let group = strv(&pkg["files"][0], "path").split('/').nth(1).context("Missing model group")?;
        ensure!(component(group), "Invalid model group");
        dir.push(group);
    }
    safe_directory(root, &dir)?;
    Ok(dir)
}
fn legacy_at(root: &Path, name: &str) -> PathBuf {
    root.join(name.trim_end_matches(".gguf"))
}
fn model_files(name: &str) -> &[Value] {
    catalog()["models"][name]["files"].as_array().map(Vec::as_slice).unwrap_or(&[])
}
fn plain_file(path: &Path, size: u64) -> bool {
    use std::os::windows::fs::MetadataExt;
    path.symlink_metadata().is_ok_and(|m| m.is_file() && m.file_attributes() & 0x400 == 0 && m.len() == size)
}
fn complete_at(root: &Path, dir: &Path, files: &[Value]) -> bool {
    !files.is_empty() && safe_directory(root, dir).is_ok() && plain_dir(dir)
        && files.iter().all(|f| {
            let path=dir.join(relative(f));
            safe_directory(root, path.parent().unwrap()).is_ok()
                && f["size"].as_u64().is_some_and(|n| plain_file(&path,n))
        })
}
pub fn folder(name: &str) -> Result<PathBuf> {
    let root=shared("models");
    let family=family_at(&root,name)?;
    let old=legacy_at(&root,name);
    // A failed or interrupted migration is deliberately still loadable.
    if complete_at(&root,&old,model_files(name)) {
        return Ok(old);
    }
    Ok(family)
}
fn relative(f: &Value) -> PathBuf {
    let src = Path::new(strv(f, "path"));
    let mut p = PathBuf::new();
    if src
        .parent()
        .and_then(Path::file_name)
        .is_some_and(|v| v == "embeddings")
    {
        p.push("embeddings")
    }
    p.push(src.file_name().unwrap());
    p
}
pub fn installed(name: &str) -> bool {
    let root=shared("models");
    folder(name).is_ok_and(|dir|complete_at(&root,&dir,model_files(name)))
}
pub fn inventory() -> Value {
    json!(
        catalog()["models"]
            .as_object()
            .unwrap()
            .keys()
            .filter(|s| installed(s))
            .collect::<Vec<_>>()
    )
}
// Windows removes the lock atomically when the last handle closes, even on a crash.
fn lock_at(root: &Path, name: &str, create: bool) -> Result<fs::File> {
    use std::os::windows::fs::OpenOptionsExt;
    ensure!(catalog()["models"][name].is_object(), "Unknown model");
    let path = root.join(format!(".{name}.lock"));
    if let Ok(meta) = path.symlink_metadata() {
        ensure!(
            meta.is_file() && meta.len() == 0 && !meta.is_symlink(),
            "Unexpected lock file"
        );
    }
    fs::OpenOptions::new()
        .create(create)
        .write(true)
        .share_mode(0)
        .custom_flags(0x04000000 | 0x00200000) // DELETE_ON_CLOSE | OPEN_REPARSE_POINT
        .open(path)
        .context("Model busy")
}
// Cancellation intent survives a window close or power loss. Never expose a
// canceled partial as resumable; retry deleting only catalog-owned fragments.
fn cancel_marker(root:&Path,name:&str)->PathBuf{root.join(format!(".{name}.cancelled-download"))}
fn mark_cancelled_at(root:&Path,name:&str)->Result<()> {
    ensure!(catalog()["models"][name].is_object() && plain_dir(root),"Unknown model");
    let path=cancel_marker(root,name);
    if path.symlink_metadata().is_ok(){ensure!(plain_file(&path,0),"Invalid cancellation marker");return Ok(())}
    fs::OpenOptions::new().write(true).create_new(true).open(path)?.sync_all()?;
    Ok(())
}
pub fn mark_cancelled(name:&str)->Result<()>{mark_cancelled_at(&shared("models"),name)}
fn clear_cancelled_at(root:&Path,name:&str)->Result<()>{
    let path=cancel_marker(root,name);
    if path.symlink_metadata().is_ok(){ensure!(plain_file(&path,0),"Invalid cancellation marker");fs::remove_file(path)?;}
    Ok(())
}
fn cleanup_at(root: &Path) {
    for name in catalog()["models"].as_object().unwrap().keys() {
        if plain_file(&cancel_marker(root,name),0){let _=discard_at(root,name);}
        let _ = lock_at(root, name, false);
        let dir = root.join(name.trim_end_matches(".gguf"));
        if !plain_dir(&dir) || dir.join(name).exists() {
            continue;
        }
        if let Ok(_guard) = lock_at(root, name, true) {
            prune(&dir, name);
        }
    }
}
pub fn paused_downloads() -> Vec<String> {
    let root = shared("models");
    catalog()["models"]
        .as_object()
        .unwrap()
        .keys()
        .filter(|n| {
            let stage = root.join(format!(".{n}.partial-download"));
            plain_dir(&stage) && !cancel_marker(&root,n).exists() && !installed(n) && lock_at(&root, n, true).is_ok()
        })
        .cloned()
        .collect()
}
pub fn cleanup() {
    let root=shared("models");
    migrate_at(&root);
    cleanup_at(&root);
}
fn plain_dir(p: &Path) -> bool {
    use std::os::windows::fs::MetadataExt;
    p.symlink_metadata()
        .is_ok_and(|m| m.is_dir() && m.file_attributes() & 0x400 == 0)
}
fn prune(dir: &Path, name: &str) {
    if plain_dir(&dir.join("embeddings")) {
        let _ = fs::remove_dir(dir.join("embeddings"));
    }
    let marker = dir.join(".voice-ai.json");
    if !marker.is_symlink()
        && fs::read_dir(dir)
            .is_ok_and(|mut entries| entries.all(|e| e.is_ok_and(|f| f.path() == marker)))
        && read(&marker).is_ok_and(|v| v["name"] == name)
    {
        let _ = fs::remove_file(marker);
    }
    let _ = fs::remove_dir(dir);
}
fn expected_file(path: &Path, f: &Value, stop: &AtomicBool) -> Result<bool> {
    if !f["size"].as_u64().is_some_and(|size|plain_file(path,size)) { return Ok(false); }
    let mut input=fs::File::open(path)?;
    let mut digest=Sha256::new();
    let mut buf=vec![0u8;1024*1024];
    loop {
        check_stop(stop)?;
        let n=input.read(&mut buf)?;
        if n==0 {break}
        digest.update(&buf[..n]);
    }
    Ok(format!("{:x}",digest.finalize()).eq_ignore_ascii_case(strv(f,"sha256")))
}
// Link the old verified file into its new location first; never overwrite or
// remove the legacy package until all of its files are present in the new location.
// On filesystems without hardlinks, safely copy to a unique temporary sibling.
fn place_legacy(source: &Path, target: &Path, f: &Value, stop: &AtomicBool) -> Result<()> {
    if target.symlink_metadata().is_ok() {
        ensure!(expected_file(target,f,stop)? && expected_file(source,f,stop)?, "Conflicting model file");
        return Ok(());
    }
    if fs::hard_link(source,target).is_ok() {return Ok(())}
    let temp=target.with_file_name(format!(".voice-ai-migrate-{}-{}",std::process::id(),target.file_name().unwrap().to_string_lossy()));
    let mut out=fs::OpenOptions::new().write(true).create_new(true).open(&temp)?;
    let result=(||->Result<()>{
        std::io::copy(&mut fs::File::open(source)?,&mut out)?;
        out.sync_all()?;
        Ok(())
    })();
    drop(out);
    let result=result.and_then(|_|{
        ensure!(expected_file(&temp,f,stop)?,"Migration verification failed");
        ensure!(target.symlink_metadata().is_err(),"Conflicting model file");
        fs::rename(&temp,target)?;
        Ok(())
    });
    if result.is_err(){let _=fs::remove_file(&temp);}
    result
}
fn migrate_package(root:&Path, old:&Path, dest:&Path, name:&str, files:&[Value]) -> Result<()> {
    if old==dest || !plain_dir(old) {return Ok(())}
    safe_directory(root,old)?;
    safe_directory(root,dest)?;
    let old_complete=complete_at(root,old,files);
    let new_complete=complete_at(root,dest,files);
    if !old_complete && !new_complete {return Ok(())}
    if !old_complete && new_complete {
        // An interruption during source cleanup can leave an incomplete old
        // directory. Remove only remnants proven identical to the new files.
        let stop=AtomicBool::new(false);
        for f in files {
            let rel=relative(f);
            let source=old.join(&rel);
            let target=dest.join(&rel);
            safe_directory(root,source.parent().unwrap())?;
            safe_directory(root,target.parent().unwrap())?;
            if source.symlink_metadata().is_ok() && expected_file(&target,f,&stop)? && expected_file(&source,f,&stop)? {
                fs::remove_file(source)?;
            }
        }
        clean_empty_temp(old);
        prune(old,name);
        return Ok(());
    }
    // Do not remove a required companion from a legacy directory manually
    // populated with another backbone or unrecognized GGUF.
    if fs::read_dir(old)?.flatten().any(|e|{
        let n=e.file_name();
        let n=n.to_string_lossy();
        n.to_ascii_lowercase().ends_with(".gguf") &&
        !files.iter().any(|f|relative(f).to_string_lossy().eq_ignore_ascii_case(&n))
    }) {return Ok(())}
    fs::create_dir_all(dest)?;
    let stop=AtomicBool::new(false);
    // Publish the backbone last so the inventory never sees an incomplete model.
    let mut ordered:Vec<_>=files.iter().collect();
    ordered.sort_by_key(|f|relative(f).to_string_lossy().eq_ignore_ascii_case(name));
    for f in ordered {
        let rel=relative(f);
        let source=old.join(&rel);
        let target=dest.join(&rel);
        safe_directory(root,source.parent().unwrap())?;
        safe_directory(root,target.parent().unwrap())?;
        fs::create_dir_all(target.parent().unwrap())?;
        ensure!(f["size"].as_u64().is_some_and(|n|plain_file(&source,n)), "Incomplete legacy model");
        place_legacy(&source,&target,f,&stop)?;
    }
    ensure!(complete_at(root,dest,files),"Incomplete migrated model");
    // Keep unknown/personal files in the old directory. Remove only exact,
    // catalog-owned files after the full destination is ready.
    for f in files {
        fs::remove_file(old.join(relative(f)))?;
    }
    clean_empty_temp(old);
    prune(old,name);
    Ok(())
}
fn migrate_at(root: &Path) {
    if !plain_dir(root) {return}
    for name in catalog()["models"].as_object().unwrap().keys() {
        let old=legacy_at(root,name);
        if !plain_dir(&old) {continue}
        let Ok(_guard)=lock_at(root,name,true) else {continue};
        if let Ok(dest)=family_at(root,name) {
            if let Err(e)=migrate_package(root,&old,&dest,name,model_files(name)) {
                // Nothing is overwritten; the original package remains recognized.
                eprintln!("Model migration {name}: {e}");
            }
        }
    }
}
fn remove_from_dir(root:&Path, dir:&Path, name:&str) -> Result<()> {
    if !dir.exists() {return Ok(())}
    safe_directory(root,dir)?;
    ensure!(plain_dir(dir),"Linked model folder");
    let models=catalog()["models"].as_object().unwrap();
    let owns=|f:&Value, rel:&Path|relative(f).to_string_lossy().eq_ignore_ascii_case(&rel.to_string_lossy());
    let others:Vec<_>=models.iter().filter(|(other,_)|other.as_str()!=name && dir.join(other.as_str()).symlink_metadata().is_ok()).collect();
    let unknown=fs::read_dir(dir)?.flatten().any(|e|{
        let filename=e.file_name();
        let f=filename.to_string_lossy();
        f.to_ascii_lowercase().ends_with(".gguf")
            && !models.keys().any(|n|n.eq_ignore_ascii_case(&f))
            && !model_files(name).iter().any(|v|owns(v,Path::new(f.as_ref())))
    });
    for f in model_files(name) {
        let rel=relative(f);
        if !rel.to_string_lossy().eq_ignore_ascii_case(name)
            && (unknown || others.iter().any(|(_,v)|v["files"].as_array().unwrap().iter().any(|o|owns(o,&rel)))) {
            continue
        }
        let path=dir.join(rel);
        if path.symlink_metadata().is_err(){continue}
        safe_directory(root,path.parent().unwrap())?;
        use std::os::windows::fs::MetadataExt;
        ensure!(path.symlink_metadata().is_ok_and(|m|m.is_file() && m.file_attributes() & 0x400==0),"Linked model file");
        fs::remove_file(path)?;
    }
    clean_empty_temp(dir);
    prune(dir,name);
    // Only empty subgroup/family directories are removed.
    if let Some(parent)=dir.parent().filter(|p|*p!=root) {
        if plain_dir(parent) {let _=fs::remove_dir(parent);}
    }
    Ok(())
}
fn remove_at(root: &Path, name: &str) -> Result<()> {
    let _guard=lock_at(root,name,true)?;
    let _files=MODEL_FILES.lock().map_err(|_|anyhow::anyhow!("Model files busy"))?;
    let dest=family_at(root,name)?;
    let old=legacy_at(root,name);
    remove_from_dir(root,&dest,name)?;
    if old!=dest {remove_from_dir(root,&old,name)?}
    Ok(())
}
// audio.cpp may leave empty, uniquely named request directories. Never
// recursively delete arbitrary model files or a live server's non-empty cache.
fn clean_empty_temp(dir:&Path) {
    let tmp=dir.join(".tmp");
    if !plain_dir(dir) || !plain_dir(&tmp){return}
    if let Ok(entries)=fs::read_dir(&tmp) {
        for entry in entries.flatten() {
            let name=entry.file_name();
            if name.to_str().and_then(|s|s.strip_prefix("audiocpp-ui-"))
                .is_some_and(|s|!s.is_empty() && s.bytes().all(|b|b.is_ascii_digit()))
                && plain_dir(&entry.path()) {
                let _=fs::remove_dir(entry.path());
            }
        }
    }
    let _=fs::remove_dir(tmp);
}
pub fn clean_model_temp(name:&str) {
    if let Ok(dir)=folder(name){clean_empty_temp(&dir)}
}
pub fn remove(name: &str) -> Result<()> {
    folder(name)?;
    remove_at(&shared("models"), name)?;
    discard(name)
}
fn discard_at(root: &Path, name: &str) -> Result<()> {
    let _guard = lock_at(root, name, true)?;
    let stage = root.join(format!(".{name}.partial-download"));
    if !stage.exists() {
        return clear_cancelled_at(root,name);
    }
    ensure!(plain_dir(&stage), "Linked partial download");
    for file in catalog()["models"][name]["files"].as_array().unwrap() {
        let p = stage.join(relative(file));
        if p.exists() {
            ensure!(
                plain_dir(p.parent().unwrap()) && !p.is_symlink(),
                "Linked download file"
            );
            fs::remove_file(p)?;
        }
    }
    for e in fs::read_dir(&stage)? {
        let e = e?;
        let n = e.file_name();
        if n.to_string_lossy()
            .strip_suffix(".part")
            .and_then(|s| s.split_once('-'))
            .is_some_and(|(i, k)| i.parse::<usize>().is_ok() && k.parse::<usize>().is_ok())
            && e.file_type()?.is_file()
        {
            fs::remove_file(e.path())?;
        }
    }
    prune(&stage, name);
    clear_cancelled_at(root,name)
}
pub fn discard(name: &str) -> Result<()> {
    discard_at(&shared("models"), name)
}

const PRIMARY_ATTEMPTS: usize = 4;
const BACKUP_ATTEMPTS: usize = 4;
const DOWNLOAD_FAILED: &str = "No se pudo descargar el fragmento.";
const HASH_FAILED: &str = "La verificaci\u{f3}n SHA-256 fall\u{f3}. Vuelve a descargar el modelo.";
const DOC_LIMIT: u64 = 128 * 1024;
use std::time::{Duration, Instant};

fn check_stop(stop: &AtomicBool) -> Result<()> {
    ensure!(!stop.load(Ordering::Relaxed), "Cancelled");
    Ok(())
}

fn wait_interruptible(stop: &AtomicBool, delay: Duration) -> Result<()> {
    let start = Instant::now();
    while let Some(remaining) = delay.checked_sub(start.elapsed()) {
        check_stop(stop)?;
        if remaining.is_zero() { break; }
        thread::sleep(remaining.min(Duration::from_millis(100)));
    }
    check_stop(stop)
}

// All download lanes share the HF rate-limit cooldown, including subsequent
// jobs resumed in this process. A long Retry-After leaves the partial download
// intact instead of issuing requests to the other bucket to evade a quota.
static RATE_LIMIT_UNTIL: LazyLock<Mutex<Option<Instant>>> =
    LazyLock::new(|| Mutex::new(None));

fn retry_delay(retry_after: Option<&str>, rate_limit: Option<&str>, now: chrono::DateTime<chrono::Utc>) -> Duration {
    let retry = retry_after.and_then(|s| {
        s.trim().parse::<u64>().ok().or_else(||
            chrono::DateTime::parse_from_rfc2822(s.trim()).ok()
                .map(|date| (date.with_timezone(&chrono::Utc) - now).num_seconds().max(0) as u64))
    });
    let reset = rate_limit.and_then(|s| s.split(';').find_map(|part|
        part.trim().strip_prefix("t=")?.parse::<u64>().ok()));
    Duration::from_secs(retry.into_iter().chain(reset).max().unwrap_or(30).max(1))
}

fn note_rate_limit(response: &ureq::Response) {
    let delay = retry_delay(response.header("Retry-After"), response.header("RateLimit"), chrono::Utc::now());
    let now = Instant::now();
    let until = now.checked_add(delay).unwrap_or_else(|| now + Duration::from_secs(365 * 86400));
    if let Ok(mut guard) = RATE_LIMIT_UNTIL.lock() {
        *guard = Some(guard.map_or(until, |old| old.max(until)));
    }
}

fn wait_rate_limit(stop: &AtomicBool) -> Result<()> {
    loop {
        check_stop(stop)?;
        let remaining = RATE_LIMIT_UNTIL.lock().map_err(|_| anyhow::anyhow!(DOWNLOAD_FAILED))?
            .and_then(|until| until.checked_duration_since(Instant::now()));
        match remaining {
            Some(delay) if delay > Duration::from_secs(120) => bail!(DOWNLOAD_FAILED),
            Some(delay) if !delay.is_zero() => wait_interruptible(stop, delay)?,
            _ => return Ok(()),
        }
    }
}

// Never expose signed CDN URLs or response bodies in user-visible errors.
fn call_http(request: ureq::Request) -> Option<ureq::Response> {
    match request.call() {
        Ok(response) => Some(response),
        Err(ureq::Error::Status(429, response)) => { note_rate_limit(&response); None }
        Err(_) => None,
    }
}

fn escaped_path(path: &str) -> Option<String> {
    let mut result = Vec::new();
    for part in path.split('/') {
        if part.is_empty() || part == "." || part == ".." || part.contains(['\\', ':', '\0']) {
            return None;
        }
        let mut escaped = String::new();
        for byte in part.bytes() {
            if byte.is_ascii_alphanumeric() || b"-._~".contains(&byte) {
                escaped.push(char::from(byte));
            } else {
                use std::fmt::Write as _;
                write!(&mut escaped, "%{byte:02X}").ok()?;
            }
        }
        result.push(escaped);
    }
    Some(result.join("/"))
}

fn backup_base(repo: &str) -> Option<&'static str> {
    match repo {
        "audio-cpp/audio.cpp-gguf" =>
            Some("https://huggingface.co/buckets/thedjcody/audio.cpp-gguf-bucket/resolve/"),
        "aevionlabs/Drama-3-GGUF" =>
            Some("https://huggingface.co/buckets/thedjcody/Drama-3-GGUF-bucket/resolve/"),
        _ => None,
    }
}

fn hf_https(url: &str) -> bool {
    let Some(tail) = url.strip_prefix("https://") else { return false };
    let host = tail.split(['/', '?', '#']).next().unwrap_or("");
    !host.is_empty() && host.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'.' || b == b'-') &&
        (host == "huggingface.co" || host.ends_with(".huggingface.co") || host.ends_with(".hf.co"))
}

fn hash_hex(s: &str, len: usize) -> bool {
    s.len() == len && s.bytes().all(|b| b.is_ascii_hexdigit())
}
fn header_hash(s: &str) -> &str { s.trim().trim_matches('"') }

#[derive(Debug)]
struct ObjectIdentity<'a> {
    size: u64,
    sha256_etag: &'a str,
    xet: &'a str,
    revision: &'a str,
}
fn primary_xet<'a>(identity: &'a ObjectIdentity<'a>, expected_size: u64,
    expected_sha: &str, revision: &str) -> Option<&'a str> {
    if identity.size == expected_size && hash_hex(expected_sha, 64)
        && header_hash(identity.sha256_etag).eq_ignore_ascii_case(expected_sha)
        && hash_hex(identity.xet, 64) && identity.revision == revision
    { Some(identity.xet) } else { None }
}

fn backup_identity(size: u64, xet: &str, etag: &str,
    expected_size: u64, expected_xet: &str, expected_sha: &str) -> bool {
    size == expected_size && hash_hex(xet, 64) && xet.eq_ignore_ascii_case(expected_xet)
        && (header_hash(etag).eq_ignore_ascii_case(expected_xet)
            || header_hash(etag).eq_ignore_ascii_case(expected_sha))
}

// The two bucket routes are known, but a public file and matching weight hash
// are not alone a redistribution grant. Enable only permissive packages whose
// companion licensing/attribution files are confirmed against the pinned
// source. The conditional Fish Audio/Drama 3 license (and other custom/NC
// licenses) must receive separate review before automatic backup use.
fn license_documents(repo: &str, pkg: &Value, path: &str) -> Option<Vec<String>> {
    if repo != "audio-cpp/audio.cpp-gguf" { return None; }
    let root = path.split('/').next()?;
    let docs: &[&str] = match (strv(pkg, "license"), root) {
        ("Apache-2.0", "KittenTTS-GGUF") => &["LICENSE", "README.md"],
        ("MIT", "KugelAudio-0-Open-GGUF") => &["LICENSE", "README.md"],
        ("MIT", "Piper-TTS-GGUF") => &["LICENSE", "README.md"],
        ("Apache-2.0 (Maya1); MIT (SNAC)", "Maya1-GGUF") => &["LICENSE-MAYA1", "LICENSE-SNAC", "README.md"],
        _ => return None,
    };
    Some(docs.iter().map(|doc| format!("{root}/{doc}")).collect())
}

fn read_license_doc(client: &ureq::Agent, url: &str, stop: &AtomicBool) -> Result<Option<Vec<u8>>> {
    wait_rate_limit(stop)?;
    let result = call_http(client.get(url).timeout(Duration::from_secs(20)));
    check_stop(stop)?;
    let Some(response) = result else { return Ok(None) };
    if response.status() != 200 || !hf_https(response.get_url())
        || response.header("Content-Length").and_then(|v| v.parse::<u64>().ok()).is_some_and(|n| n > DOC_LIMIT)
    { return Ok(None); }
    let mut data = Vec::new();
    let mut reader = response.into_reader().take(DOC_LIMIT + 1);
    let mut buf = [0u8; 4096];
    loop {
        check_stop(stop)?;
        let n = match reader.read(&mut buf) { Ok(n) => n, Err(_) => return Ok(None) };
        if n == 0 { break; }
        data.extend_from_slice(&buf[..n]);
        if data.len() as u64 > DOC_LIMIT { return Ok(None); }
    }
    if data.is_empty() { Ok(None) } else { Ok(Some(data)) }
}

fn verified_backup(client: &ureq::Agent, meta_client: &ureq::Agent, repo: &str, rev: &str,
    pkg: &Value, f: &Value, primary_base: &str, primary_url: &str, stop: &AtomicBool) -> Result<Option<String>> {
    check_stop(stop)?;
    let path = strv(f, "path");
    let Some(backup) = backup_base(repo) else { return Ok(None) };
    let Some(escaped) = escaped_path(path) else { return Ok(None) };
    let Some(docs) = license_documents(repo, pkg, path) else { return Ok(None) };
    let expected_size = f["size"].as_u64().unwrap_or(0);
    let expected_sha = strv(f, "sha256");
    if expected_size == 0 || !hash_hex(expected_sha, 64) || !hash_hex(rev, 40) {
        return Ok(None);
    }

    // Pinned repository HEAD supplies the ordinary SHA-256 LFS ETag and a
    // distinct Xet content identity. A mutable bucket's Xet ETag is NOT SHA-256.
    // All metadata checks are bounded HEADs, never data probes of weights.
    wait_rate_limit(stop)?;
    let source = call_http(meta_client.head(primary_url).timeout(Duration::from_secs(15)));
    check_stop(stop)?;
    let Some(source) = source else { return Ok(None) };
    if !(200..400).contains(&source.status()) || source.get_url() != primary_url {
        return Ok(None);
    }
    let identity = ObjectIdentity {
        size: source.header("X-Linked-Size").and_then(|s| s.parse().ok()).unwrap_or(0),
        sha256_etag: source.header("X-Linked-ETag").unwrap_or(""),
        xet: source.header("X-Xet-Hash").unwrap_or(""),
        revision: source.header("X-Repo-Commit").unwrap_or(""),
    };
    let Some(xet) = primary_xet(&identity, expected_size, expected_sha, rev) else { return Ok(None) };
    let backup_url = format!("{backup}{escaped}");
    wait_rate_limit(stop)?;
    let mirror = call_http(meta_client.head(&backup_url).timeout(Duration::from_secs(15)));
    check_stop(stop)?;
    let Some(mirror) = mirror else { return Ok(None) };
    if !(300..400).contains(&mirror.status()) || mirror.get_url() != backup_url
        || !backup_identity(
            mirror.header("X-Linked-Size").and_then(|s| s.parse().ok()).unwrap_or(0),
            mirror.header("X-Xet-Hash").unwrap_or(""),
            mirror.header("X-Linked-ETag").unwrap_or(""), expected_size, xet, expected_sha)
    { return Ok(None); }
    let Some(location) = mirror.header("Location").filter(|url| hf_https(url)) else { return Ok(None) };
    // The signed immutable Xet object URL is bound to this exact verified
    // object, rather than resolving the mutable bucket again for every chunk.
    let object_path = location.split('?').next().unwrap_or("");
    if !object_path.rsplit('/').next().is_some_and(|id| id.eq_ignore_ascii_case(xet)) {
        return Ok(None);
    }
    let location = location.to_owned();

    for doc in docs {
        let Some(doc) = escaped_path(&doc) else { return Ok(None) };
        let a = read_license_doc(client, &format!("{primary_base}{doc}"), stop)?;
        let b = read_license_doc(client, &format!("{backup}{doc}"), stop)?;
        if a.is_none() || a != b { return Ok(None); }
    }
    Ok(Some(location))
}

enum BackupState {
    Untried,
    Unavailable,
    Verified { url: String, checked: Instant },
}

fn backup_for_file(state: &Mutex<BackupState>, activate: bool, stop: &AtomicBool,
    verify: impl FnOnce() -> Result<Option<String>>) -> Result<Option<String>> {
    check_stop(stop)?;
    let mut state = state.lock().map_err(|_| anyhow::anyhow!(DOWNLOAD_FAILED))?;
    check_stop(stop)?;
    match &*state {
        BackupState::Verified { url, checked } if checked.elapsed() < Duration::from_secs(20*60) => {
            return Ok(Some(url.clone()));
        }
        BackupState::Unavailable => return Ok(None),
        BackupState::Untried if !activate => return Ok(None),
        _ => {}
    }
    let verified = verify()?;
    check_stop(stop)?;
    *state = match &verified {
        Some(url) => BackupState::Verified { url: url.clone(), checked: Instant::now() },
        None => BackupState::Unavailable,
    };
    Ok(verified)
}

// A false attempt result means an actual network failure, refused Range or a
// truncated stream, not cancellation or a filesystem error. Retried partial
// bytes remain in the same checked chunk regardless of the verified source.
fn transfer_sources(stop: &AtomicBool, primary: &str,
    mut backup: impl FnMut(bool) -> Result<Option<String>>,
    mut attempt: impl FnMut(&str, bool) -> Result<bool>,
    mut between: impl FnMut(usize) -> Result<()>) -> Result<()> {
    check_stop(stop)?;
    let mirror = if let Some(url) = backup(false)? {
        Some(url)
    } else {
        for i in 0..PRIMARY_ATTEMPTS {
            check_stop(stop)?;
            if attempt(primary, false)? { return Ok(()); }
            check_stop(stop)?;
            if i + 1 < PRIMARY_ATTEMPTS { between(i)?; }
        }
        backup(true)?
    };
    let Some(mirror) = mirror else { bail!(DOWNLOAD_FAILED) };
    for i in 0..BACKUP_ATTEMPTS {
        check_stop(stop)?;
        if attempt(&mirror, true)? { return Ok(()); }
        check_stop(stop)?;
        if i + 1 < BACKUP_ATTEMPTS { between(i)?; }
    }
    bail!(DOWNLOAD_FAILED)
}

fn valid_range(status: u16, content_range: Option<&str>, content_length: Option<&str>,
    start: u64, end: u64, size: u64) -> bool {
    if start >= end || end > size { return false; }
    let length_ok = content_length.is_none_or(|s| s.parse::<u64>().ok() == Some(end-start));
    length_ok && (if status == 206 {
        content_range == Some(format!("bytes {start}-{}/{size}", end-1).as_str())
    } else {
        status == 200 && start == 0 && end == size
    })
}

pub fn model_repo(family: &str) -> &'static str {
    match family {
        "fish_drama3" => "aevionlabs/Drama-3-GGUF",
        "zonos3_small" => "Zyphra/ZONOS3-Small",
        _ => "audio-cpp/audio.cpp-gguf",
    }
}
// Stage existing, verified shared companions without downloading them again.
fn reuse_companion(dest:&Path, f:&Value, target:&Path, stop:&AtomicBool)->Result<bool>{
    if target.symlink_metadata().is_ok(){return Ok(false)}
    let _files=MODEL_FILES.lock().map_err(|_|anyhow::anyhow!("Model files busy"))?;
    let source=dest.join(relative(f));
    if !plain_dir(source.parent().unwrap()) || !expected_file(&source,f,stop)?{return Ok(false)}
    // No downloader writes partial data into these files. A link or full
    // verified copy lets the current transfer survive another variant's removal.
    place_legacy(&source,target,f,stop)?;
    Ok(true)
}
pub fn install(name: &str, stop: &AtomicBool, report: impl Fn(u64, u64) + Sync) -> Result<()> {
    let dest = family_at(&shared("models"),name)?;
    let _lock = lock_at(&shared("models"), name, true)?;
    let stage = shared("models").join(format!(".{name}.partial-download"));
    safe_directory(&shared("models"),&stage)?;
    ensure!(
        (!stage.exists() || plain_dir(&stage)) && !stage.is_symlink() && !installed(name) && !cancel_marker(&shared("models"),name).exists(),
        "Already installed or linked"
    );
    fs::create_dir_all(&stage)?;
    let pkg = &catalog()["models"][name];
    let repo = model_repo(strv(pkg,"family"));
    let rev = strv(&catalog()["revisions"], repo);
    let files = pkg["files"].as_array().unwrap();
    let total = files.iter().map(|f| f["size"].as_u64().unwrap()).sum();
    let done = AtomicU64::new(0);
    // Some networks advertise IPv6 but stall on the CDN handshake.
    fn client_builder() -> ureq::AgentBuilder {
        ureq::AgentBuilder::new().resolver(|host: &str| {
            use std::net::ToSocketAddrs;
            let mut addresses: Vec<_> = host.to_socket_addrs()?.collect();
            addresses.sort_by_key(|a| a.is_ipv6());
            Ok(addresses)
        }).timeout_connect(Duration::from_secs(10)).timeout_read(Duration::from_secs(20))
    }
    let client = client_builder().build();
    // Metadata must be inspected before following a redirect to a signed CDN.
    let meta_client = client_builder().redirects(0).build();
    let primary_base = format!("https://huggingface.co/{repo}/resolve/{rev}/");
    for (i, f) in files.iter().enumerate() {
        check_stop(stop)?;
        let encoded = escaped_path(strv(f, "path")).context("Invalid catalog path")?;
        let url = format!("{primary_base}{encoded}");
        let backup_state = Mutex::new(BackupState::Untried);
        let size = f["size"].as_u64().unwrap();
        ensure!(size > 0, "Invalid catalog file size");
        let chunk = 16 * 1024 * 1024;
        let count = size.div_ceil(chunk);
        let path = stage.join(relative(f));
        safe_directory(&shared("models"),path.parent().unwrap())?;
        fs::create_dir_all(path.parent().unwrap())?;
        ensure!(
            !path.is_symlink() && !path.parent().unwrap().is_symlink(),
            "Linked download"
        );
        if reuse_companion(&dest,f,&path,stop)? {
            let val=done.fetch_add(size,Ordering::Relaxed)+size;report(val,total);continue
        }
        let offset = path.metadata().map_or(0, |m| m.len().min(size));
        let merged = if offset == size {
            count
        } else {
            offset / chunk
        };
        let committed = (merged * chunk).min(size);
        done.fetch_add(committed, Ordering::Relaxed);
        let piece = |k| stage.join(format!("{i}-{k}.part"));
        thread::scope(|scope| -> Result<()> {
            let mut handles = vec![];
            for lane in 0..count.saturating_sub(merged).min(10) {
                let (client, meta_client, backup_state, primary_base) =
                    (&client, &meta_client, &backup_state, &primary_base);
                let (done, url, report, piece) = (&done, &url, &report, &piece);
                handles.push(scope.spawn(move || -> Result<()> {
                    for k in ((merged + lane)..count).step_by(10) {
                        let start = k * chunk;
                        let end = (start + chunk).min(size);
                        let dst = piece(k);
                        ensure!(!dst.is_symlink(), "Linked partial file");
                        let mut cur = dst.metadata().map_or(0, |m| m.len());
                        if cur > end - start {
                            fs::remove_file(&dst)?;
                            cur = 0
                        }
                        done.fetch_add(cur, Ordering::Relaxed);
                        check_stop(stop)?;
                        if cur == end - start { continue; }
                        transfer_sources(stop, url,
                            |activate| backup_for_file(backup_state, activate, stop, ||
                                verified_backup(client, meta_client, repo, rev, pkg, f, primary_base, url, stop)),
                            |download_url, mirrored| -> Result<bool> {
                                if cur == end - start { return Ok(true); }
                                wait_rate_limit(stop)?;
                                let request_start = start + cur;
                                let response = call_http(client.get(download_url)
                                    .timeout(Duration::from_secs(120))
                                    .set("Accept-Encoding", "identity")
                                    .set("Range", &format!("bytes={request_start}-{}", end - 1)));
                                check_stop(stop)?;
                                let Some(response) = response else { return Ok(false) };
                                if (mirrored && !hf_https(response.get_url())) ||
                                    !valid_range(response.status(), response.header("Content-Range"),
                                        response.header("Content-Length"), request_start, end, size) {
                                    return Ok(false);
                                }
                                let mut stream = response.into_reader().take(end - start - cur);
                                // Local storage errors are fatal; do not treat them as
                                // primary-source failures or switch repositories.
                                let mut file = fs::OpenOptions::new()
                                    .create(true).append(true).open(&dst)?;
                                let mut buf = vec![0u8; 262144];
                                loop {
                                    check_stop(stop)?;
                                    let n = match stream.read(&mut buf) {
                                        Ok(n) => n,
                                        Err(_) => { check_stop(stop)?; return Ok(false); }
                                    };
                                    // A network read may finish after cancellation. Do not commit its bytes.
                                    check_stop(stop)?;
                                    if n == 0 { break; }
                                    file.write_all(&buf[..n])?;
                                    cur += n as u64;
                                    let val = done.fetch_add(n as u64, Ordering::Relaxed) + n as u64;
                                    if val % 2097152 < n as u64 { report(val, total) }
                                }
                                Ok(cur == end - start)
                            },
                            |i| wait_interruptible(stop, Duration::from_millis(250u64 << i))
                        )?;
                    }
                    Ok(())
                }));
            }
            for h in handles {
                h.join().map_err(|_| anyhow::anyhow!("Transfer failed"))??
            }
            Ok(())
        })?;
        let mut out = fs::OpenOptions::new()
            .write(true)
            .create(true)
            .open(&path)?;
        out.set_len(committed)?;
        std::io::Seek::seek(&mut out, std::io::SeekFrom::End(0))?;
        for k in merged..count {
            ensure!(!stop.load(Ordering::Relaxed), "Cancelled");
            std::io::copy(&mut fs::File::open(piece(k))?, &mut out)?;
            out.flush()?;
            fs::remove_file(piece(k))?;
        }
        drop(out);
        let mut digest = Sha256::new();
        let mut input = fs::File::open(&path)?;
        let mut buf = vec![0u8; 1024 * 1024];
        loop {
            ensure!(!stop.load(Ordering::Relaxed), "Cancelled");
            let n = input.read(&mut buf)?;
            if n == 0 {
                break;
            }
            digest.update(&buf[..n]);
        }
        drop(input);
        if path.metadata()?.len() != size || format!("{:x}", digest.finalize()) != strv(f, "sha256") {
            fs::remove_file(&path)?;
            bail!(HASH_FAILED)
        }
    }
    ensure!(!stop.load(Ordering::Relaxed), "Cancelled");
    for entry in fs::read_dir(&stage)?.flatten() {
        if entry.path().extension().is_some_and(|e| e == "part") {
            fs::remove_file(entry.path())?
        }
    }
    {
        let _files=MODEL_FILES.lock().map_err(|_|anyhow::anyhow!("Model files busy"))?;
        let root=shared("models");
        safe_directory(&root,&dest)?;
        fs::create_dir_all(&dest)?;
        let mut ordered:Vec<_>=files.iter().collect();
        ordered.sort_by_key(|f|relative(f).to_string_lossy().eq_ignore_ascii_case(name));
        for f in ordered {
            check_stop(stop)?;
            let rel=relative(f);
            let p=dest.join(&rel);
            let source=stage.join(&rel);
            safe_directory(&root,p.parent().unwrap())?;
            fs::create_dir_all(p.parent().unwrap())?;
            if p.symlink_metadata().is_ok() {
                ensure!(expected_file(&p,f,stop)?,"Conflicting model file");
                if source.exists(){fs::remove_file(source)?}
            } else {
                fs::rename(source,p)?;
            }
        }
        prune(&stage,name);
    }
    report(total, total);
    Ok(())
}

#[cfg(test)]
mod fallback_tests {
    use super::*;
    use std::cell::{Cell, RefCell};

    #[test]
    fn four_actual_primary_failures_then_verified_backup_resume() -> Result<()> {
        let stop = AtomicBool::new(false);
        let calls = RefCell::new(Vec::new());
        let transferred = Cell::new(11u64); // current partial chunk bytes
        let activated = Cell::new(false);
        transfer_sources(&stop, "primary",
            |activate| {
                if activate {
                    assert_eq!(calls.borrow().as_slice(), ["primary"; 4]);
                    activated.set(true);
                    Ok(Some("backup".into()))
                } else { Ok(None) }
            },
            |url, mirror| {
                calls.borrow_mut().push(url.to_owned());
                if mirror {
                    assert!(activated.get());
                    assert_eq!(transferred.get(), 15);
                    transferred.set(33);
                    Ok(true)
                } else {
                    transferred.set(transferred.get() + 1);
                    Ok(false)
                }
            },
            |_| Ok(())
        )?;
        assert_eq!(calls.into_inner(), ["primary", "primary", "primary", "primary", "backup"]);
        assert_eq!(transferred.get(), 33);
        Ok(())
    }

    #[test]
    fn success_before_exhaustion_does_not_activate_backup() -> Result<()> {
        let stop = AtomicBool::new(false);
        let calls = Cell::new(0);
        transfer_sources(&stop, "primary",
            |activate| { assert!(!activate); Ok(None) },
            |url, mirror| {
                assert_eq!(url, "primary"); assert!(!mirror);
                calls.set(calls.get() + 1);
                Ok(calls.get() == 4)
            },
            |_| Ok(())
        )?;
        assert_eq!(calls.get(), 4);
        Ok(())
    }

    #[test]
    fn canceled_and_fatal_storage_errors_never_activate_backup() {
        let stop = AtomicBool::new(false);
        let calls = Cell::new(0);
        let paused = transfer_sources(&stop, "primary",
            |activate| { assert!(!activate); Ok(None) },
            |_, _| { calls.set(calls.get() + 1); stop.store(true, Ordering::Relaxed); Ok(false) },
            |_| Ok(())
        );
        assert_eq!(paused.unwrap_err().to_string(), "Cancelled");
        assert_eq!(calls.get(), 1);
        stop.store(false, Ordering::Relaxed);
        let disk = transfer_sources(&stop, "primary",
            |activate| { assert!(!activate); Ok(None) },
            |_, _| Err(anyhow::anyhow!("Disk failure")), |_| Ok(())
        );
        assert_eq!(disk.unwrap_err().to_string(), "Disk failure");
    }

    #[test]
    fn absent_or_failed_backup_stops_after_finite_retries() {
        let stop = AtomicBool::new(false);
        let calls = Cell::new(0);
        let absent = transfer_sources(&stop, "primary",
            |_| Ok(None), |_, _| { calls.set(calls.get()+1); Ok(false) }, |_| Ok(())
        );
        assert_eq!(calls.get(), 4);
        assert_eq!(absent.unwrap_err().to_string(), DOWNLOAD_FAILED);
        calls.set(0);
        let both = transfer_sources(&stop, "primary",
            |activate| Ok(activate.then(|| "backup".to_owned())),
            |_, _| { calls.set(calls.get()+1); Ok(false) }, |_| Ok(())
        );
        assert_eq!(calls.get(), 8);
        assert_eq!(both.unwrap_err().to_string(), DOWNLOAD_FAILED);
    }

    #[test]
    fn already_verified_mirror_is_reused_by_other_file_chunks() -> Result<()> {
        let stop = AtomicBool::new(false);
        let state=Mutex::new(BackupState::Untried);
        let checks=Cell::new(0);
        assert!(backup_for_file(&state,false,&stop,||{panic!("premature activation")})?.is_none());
        let url=backup_for_file(&state,true,&stop,||{checks.set(checks.get()+1);Ok(Some("backup".into()))})?;
        assert_eq!(url.as_deref(),Some("backup"));
        transfer_sources(&stop, "primary",
            |activate| backup_for_file(&state,activate,&stop,||{panic!("duplicate verification")}),
            |url, mirror| { assert!(mirror); assert_eq!(url,"backup"); Ok(true) }, |_| Ok(())
        )?;
        assert_eq!(checks.get(),1);
        Ok(())
    }

    #[test]
    fn exact_bucket_routes_and_segment_escaping() {
        let root=backup_base("audio-cpp/audio.cpp-gguf").unwrap();
        assert_eq!(root,"https://huggingface.co/buckets/thedjcody/audio.cpp-gguf-bucket/resolve/");
        assert_eq!(backup_base("aevionlabs/Drama-3-GGUF").unwrap(),
            "https://huggingface.co/buckets/thedjcody/Drama-3-GGUF-bucket/resolve/");
        assert!(backup_base("another/repo").is_none());
        assert_eq!(escaped_path("model/embeddings/voice 1#2.bin").as_deref(),Some("model/embeddings/voice%201%232.bin"));
        for invalid in ["../file","a/../file","/absolute","a//file","a\\b","C:/file"] {
            assert!(escaped_path(invalid).is_none(),"{invalid}");
        }
        assert!(hf_https("https://us.aws.cdn.hf.co/xet-bridge/obj"));
        assert!(!hf_https("https://huggingface.co.evil.test/object"));
        assert!(!hf_https("http://huggingface.co/object"));
        assert!(!hf_https("https://huggingface.co@evil.test/object"));
    }

    #[test]
    fn identity_never_confuses_xet_with_catalog_sha256() {
        let sha="a".repeat(64);
        let xet="b".repeat(64);
        let other="c".repeat(64);
        let rev="d".repeat(40);
        let etag=format!("\"{sha}\"");
        let source=ObjectIdentity{size:123,sha256_etag:&etag,xet:&xet,revision:&rev};
        assert_eq!(primary_xet(&source,123,&sha,&rev),Some(xet.as_str()));
        assert!(primary_xet(&source,124,&sha,&rev).is_none());
        assert!(primary_xet(&source,123,&other,&rev).is_none());
        assert!(primary_xet(&source,123,&sha,"other-revision").is_none());
        assert!(backup_identity(123,&xet,&xet,123,&xet,&sha));
        assert!(!backup_identity(123,&other,&other,123,&xet,&sha));
        assert!(!backup_identity(124,&xet,&xet,123,&xet,&sha));
        assert!(!backup_identity(123,&xet,&other,123,&xet,&sha));
        assert!(!backup_identity(123,"",&sha,123,&xet,&sha));
    }

    #[test]
    fn unverified_or_conditional_redistribution_routes_are_disabled() {
        let pkg=json!({"license":"Apache-2.0"});
        let docs=license_documents("audio-cpp/audio.cpp-gguf",&pkg,"KittenTTS-GGUF/weights.gguf").unwrap();
        assert_eq!(docs,["KittenTTS-GGUF/LICENSE","KittenTTS-GGUF/README.md"]);
        assert!(license_documents("audio-cpp/audio.cpp-gguf",&pkg,"unknown/weights.gguf").is_none());
        assert!(license_documents("aevionlabs/Drama-3-GGUF",&json!({"license":"Fish Audio Community License"}),"drama.gguf").is_none());
        assert!(license_documents("audio-cpp/audio.cpp-gguf",&json!({"license":"CC-BY-NC"}),"KittenTTS-GGUF/weights.gguf").is_none());
    }

    #[test]
    fn ranges_are_bound_to_exact_size_and_partial_offset() {
        assert!(valid_range(206,Some("bytes 10-19/100"),Some("10"),10,20,100));
        assert!(!valid_range(206,Some("bytes 0-9/100"),Some("10"),10,20,100));
        assert!(!valid_range(206,Some("bytes 10-19/101"),Some("10"),10,20,100));
        assert!(!valid_range(206,None,Some("10"),10,20,100));
        assert!(!valid_range(206,Some("bytes 10-19/100"),Some("100"),10,20,100));
        assert!(valid_range(200,None,Some("100"),0,100,100));
        assert!(!valid_range(200,None,Some("100"),10,20,100));
        assert!(!valid_range(404,None,None,0,10,100));
    }

    #[test]
    fn rate_limit_uses_retry_after_and_reset_without_network_request() {
        let now=chrono::DateTime::parse_from_rfc2822("Wed, 30 Dec 2026 22:00:00 GMT").unwrap().with_timezone(&chrono::Utc);
        assert_eq!(retry_delay(Some("10"),Some("\"resolvers\";r=0;t=60"),now),Duration::from_secs(60));
        assert_eq!(retry_delay(Some("120"),None,now),Duration::from_secs(120));
        assert_eq!(retry_delay(Some("Wed, 30 Dec 2026 22:00:42 GMT"),None,now),Duration::from_secs(42));
        assert_eq!(retry_delay(None,None,now),Duration::from_secs(30));
        let stop = AtomicBool::new(true);
        assert_eq!(wait_interruptible(&stop, Duration::from_secs(10)).unwrap_err().to_string(), "Cancelled");
    }
}

#[cfg(test)]
mod cleanup_tests {
    use super::*;
    #[test]
    fn family_names_and_auxiliary_collisions() -> Result<()> {
        let root=Path::new("voice-ai-family-layout-fixture-not-created");
        let mut paths=std::collections::HashMap::new();
        let mut families=std::collections::HashSet::new();
        for (name,pkg) in catalog()["models"].as_object().unwrap() {
            let dir=family_at(root,name)?;
            families.insert(dir.strip_prefix(root)?.components().next().unwrap().as_os_str().to_owned());
            for f in model_files(name) {
                let key=dir.join(relative(f)).to_string_lossy().to_ascii_lowercase();
                let value=(strv(f,"sha256"),f["size"].as_u64());
                if let Some(old)=paths.insert(key.clone(),value){assert_eq!(old,value,"{key}");}
            }
            assert!(pkg["family"].is_string());
        }
        assert_eq!(families.len(),46);
        assert_eq!(family_at(root,"backbone-q4_0.gguf")?,family_at(root,"backbone-q8_0.gguf")?);
        assert_ne!(family_at(root,"pocket-tts-english-q8_0.gguf")?,family_at(root,"pocket-tts-spanish-q8_0.gguf")?);
        Ok(())
    }
    #[test]
    fn family_migration_and_shared_files_preserve_data() -> Result<()> {
        let root=std::env::temp_dir().join(format!("voice-ai-family-test-{}-{}",std::process::id(),chrono::Utc::now().timestamp_nanos_opt().unwrap()));
        fs::create_dir(&root)?;
        let old=root.join("legacy");
        let dest=root.join("family");
        fs::create_dir(&old)?;
        fs::create_dir(&dest)?;
        let file=|name:&str,data:&[u8]|json!({"path":name,"size":data.len(),"sha256":format!("{:x}",Sha256::digest(data))});
        let files=vec![file("a.gguf",b"backbone"),file("aux.gguf",b"shared")];
        fs::write(old.join("a.gguf"),b"backbone")?;
        fs::write(old.join("aux.gguf"),b"shared")?;
        fs::write(dest.join("aux.gguf"),b"wrong!")?;
        fs::write(old.join("personal.txt"),b"keep")?;
        assert!(migrate_package(&root,&old,&dest,"a.gguf",&files).is_err());
        assert!(complete_at(&root,&old,&files));
        assert_eq!(fs::read(dest.join("aux.gguf"))?,b"wrong!");
        fs::write(dest.join("aux.gguf"),b"shared")?;
        migrate_package(&root,&old,&dest,"a.gguf",&files)?;
        assert!(complete_at(&root,&dest,&files));
        assert!(!old.join("a.gguf").exists());
        assert_eq!(fs::read(old.join("personal.txt"))?,b"keep");
        // Resume after interruption in the source cleanup stage.
        fs::write(old.join("aux.gguf"),b"shared")?;
        migrate_package(&root,&old,&dest,"a.gguf",&files)?;
        assert!(!old.join("aux.gguf").exists());
        let zonos=family_at(&root,"backbone-q4_0.gguf")?;
        fs::create_dir(&zonos)?;
        for name in ["backbone-q4_0.gguf","backbone-q8_0.gguf","refcomp.gguf","wave-encoder.gguf","zac.gguf"]{fs::write(zonos.join(name),b"fixture")?}
        remove_at(&root,"backbone-q4_0.gguf")?;
        assert!(!zonos.join("backbone-q4_0.gguf").exists());
        for name in ["backbone-q8_0.gguf","refcomp.gguf","wave-encoder.gguf","zac.gguf"]{assert!(zonos.join(name).exists())}
        remove_at(&root,"backbone-q8_0.gguf")?;
        assert!(!zonos.exists());
        fs::create_dir_all(dest.join(".tmp/audiocpp-ui-123"))?;
        fs::create_dir_all(dest.join(".tmp/audiocpp-ui-456"))?;
        fs::write(dest.join(".tmp/audiocpp-ui-456/active.tmp"),b"keep")?;
        clean_empty_temp(&dest);
        assert!(!dest.join(".tmp/audiocpp-ui-123").exists());
        assert!(dest.join(".tmp/audiocpp-ui-456/active.tmp").exists());
        fs::remove_file(dest.join(".tmp/audiocpp-ui-456/active.tmp"))?;
        clean_empty_temp(&dest);
        assert!(!dest.join(".tmp").exists());
        for path in [old.join("personal.txt"),dest.join("a.gguf"),dest.join("aux.gguf")]{fs::remove_file(path)?}
        fs::remove_dir(old)?;
        fs::remove_dir(dest)?;
        fs::remove_dir(root)?;
        Ok(())
    }
    #[test]
    fn cancelled_download_cleanup_survives_restart() -> Result<()> {
        let root=std::env::temp_dir().join(format!("voice-ai-cancel-{}-{}",std::process::id(),chrono::Utc::now().timestamp_nanos_opt().unwrap()));
        fs::create_dir(&root)?;
        let name="backbone-q8_0.gguf";
        let stage=root.join(format!(".{name}.partial-download"));
        fs::create_dir(&stage)?;
        fs::write(stage.join("0-1.part"),b"fragment")?;
        fs::write(stage.join(name),b"partial backbone")?;
        let family=family_at(&root,"backbone-q4_0.gguf")?;
        fs::create_dir(&family)?;
        fs::write(family.join("backbone-q4_0.gguf"),b"keep installed")?;
        mark_cancelled_at(&root,name)?;
        assert!(cancel_marker(&root,name).is_file());
        cleanup_at(&root);
        assert!(!stage.exists()&&!cancel_marker(&root,name).exists());
        assert_eq!(fs::read(family.join("backbone-q4_0.gguf"))?,b"keep installed");
        fs::remove_file(family.join("backbone-q4_0.gguf"))?;
        fs::remove_dir(&family)?;
        fs::remove_dir(root)?;
        Ok(())
    }
    #[test]
    fn models_parts_and_locks() -> Result<()> {
        let root = std::env::current_dir()?
            .join("data")
            .join(format!("cleanup-{}", chrono::Utc::now().timestamp_millis()));
        fs::create_dir_all(&root)?;
        let n = "english-2m-f32.gguf";
        let dir = root.join("english-2m-f32");
        fs::create_dir_all(dir.join("embeddings"))?;
        let marker = dir.join(".voice-ai.json");
        fs::write(&marker, json!({"name":n}).to_string())?;
        let lock = root.join(format!(".{n}.lock"));
        fs::write(&lock, [])?;
        let active = lock_at(&root, n, true)?;
        assert!(remove_at(&root, n).is_err());
        drop(active);
        assert!(!lock.exists());
        fs::write(dir.join(n), "sample")?;
        let other = dir.join("other.gguf");
        fs::write(&other, "keep")?;
        remove_at(&root, n)?;
        assert!(other.is_file() && !dir.join(n).exists());
        fs::remove_file(other)?;
        fs::write(&lock, [])?;
        cleanup_at(&root);
        assert!(!dir.exists() && !lock.exists());
        let stage = root.join(format!(".{n}.partial-download"));
        fs::create_dir_all(stage.join("embeddings"))?;
        fs::write(stage.join("0-1.part"), "partial")?;
        fs::write(stage.join(n), "merged")?;
        fs::write(stage.join("embeddings/alba.safetensors"), "data")?;
        cleanup_at(&root);
        assert!(stage.join("0-1.part").exists());
        discard_at(&root, n)?;
        assert!(!stage.exists() && !lock.exists());
        fs::remove_dir(root)?;
        Ok(())
    }
}
