use super::*;
use sha2::{Digest, Sha256};
use std::io::{Read, Write};
use std::sync::atomic::AtomicU64;
pub fn folder(name: &str) -> Result<PathBuf> {
    ensure!(
        catalog()["models"][name].is_object() && !name.contains(['/', '\\', ':']),
        "Unknown model"
    );
    let p = shared("models").join(name.trim_end_matches(".gguf"));
    ensure!(!p.is_symlink(), "Linked model folder");
    Ok(p)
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
    let Ok(p) = folder(name) else { return false };
    catalog()["models"][name]["files"]
        .as_array()
        .unwrap()
        .iter()
        .all(|f| {
            p.join(relative(f))
                .metadata()
                .is_ok_and(|m| Some(m.len()) == f["size"].as_u64())
        })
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
fn cleanup_at(root: &Path) {
    for name in catalog()["models"].as_object().unwrap().keys() {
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
            plain_dir(&stage) && !installed(n) && lock_at(&root, n, true).is_ok()
        })
        .cloned()
        .collect()
}
pub fn cleanup() {
    cleanup_at(&shared("models"))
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
fn remove_at(root: &Path, name: &str) -> Result<()> {
    let _guard = lock_at(root, name, true)?;
    let dir = root.join(name.trim_end_matches(".gguf"));
    if !dir.exists() {
        return Ok(());
    }
    ensure!(plain_dir(&dir), "Linked model folder");
    let models = catalog()["models"].as_object().unwrap();
    let others: Vec<_> = models
        .iter()
        .filter(|(other, _)| other.as_str() != name && dir.join(other).is_file())
        .collect();
    let unknown = fs::read_dir(&dir)?.flatten().any(|e| {
        let f = e.file_name();
        let f = f.to_string_lossy();
        f.ends_with(".gguf")
            && f != name
            && !models.contains_key(f.as_ref())
            && !models[name]["files"]
                .as_array()
                .unwrap()
                .iter()
                .any(|v| relative(v) == Path::new(f.as_ref()))
    });
    for f in models[name]["files"].as_array().unwrap() {
        let rel = relative(f);
        if rel != Path::new(name)
            && (unknown
                || others.iter().any(|(_, v)| {
                    v["files"]
                        .as_array()
                        .unwrap()
                        .iter()
                        .any(|o| relative(o) == rel)
                }))
        {
            continue;
        }
        let p = dir.join(rel);
        if !p.exists() {
            continue;
        }
        ensure!(
            plain_dir(p.parent().unwrap()) && !p.is_symlink(),
            "Linked model file"
        );
        if p.is_file() {
            fs::remove_file(p)?
        }
    }
    prune(&dir, name);
    Ok(())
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
        return Ok(());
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
    Ok(())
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

pub fn install(name: &str, stop: &AtomicBool, report: impl Fn(u64, u64) + Sync) -> Result<()> {
    let dest = folder(name)?;
    let _lock = lock_at(&shared("models"), name, true)?;
    let stage = shared("models").join(format!(".{name}.partial-download"));
    ensure!(
        (!stage.exists() || plain_dir(&stage)) && !stage.is_symlink() && !installed(name),
        "Already installed or linked"
    );
    fs::create_dir_all(&stage)?;
    let pkg = &catalog()["models"][name];
    let repo = if pkg["family"] == "fish_drama3" {
        "aevionlabs/Drama-3-GGUF"
    } else {
        "audio-cpp/audio.cpp-gguf"
    };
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
        fs::create_dir_all(path.parent().unwrap())?;
        ensure!(
            !path.is_symlink() && !path.parent().unwrap().is_symlink(),
            "Linked download"
        );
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
    if dest.exists() {
        for f in files {
            let p = dest.join(relative(f));
            fs::create_dir_all(p.parent().unwrap())?;
            fs::rename(stage.join(relative(f)), p)?
        }
        let _ = fs::remove_dir(stage);
    } else {
        fs::rename(stage, dest)?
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
