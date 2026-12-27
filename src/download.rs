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
    let client = ureq::AgentBuilder::new()
        .resolver(|host: &str| {
            use std::net::ToSocketAddrs;
            let mut addresses: Vec<_> = host.to_socket_addrs()?.collect();
            addresses.sort_by_key(|a| a.is_ipv6());
            Ok(addresses)
        })
        .timeout_connect(std::time::Duration::from_secs(10))
        .build();
    for (i, f) in files.iter().enumerate() {
        let url = format!(
            "https://huggingface.co/{repo}/resolve/{rev}/{}",
            strv(f, "path")
        );
        let size = f["size"].as_u64().unwrap();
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
                let client = &client;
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
                        for attempt in 0..4 {
                            ensure!(!stop.load(Ordering::Relaxed), "Cancelled");
                            if cur == end - start {
                                break;
                            }
                            let result = (|| -> Result<()> {
                                let response = client
                                    .get(url)
                                    .timeout(std::time::Duration::from_secs(120))
                                    .set("Range", &format!("bytes={}-{}", start + cur, end - 1))
                                    .call()?;
                                ensure!(
                                    response.status() == 206 || (start + cur == 0 && end == size),
                                    "Server refused range"
                                );
                                let mut stream = response.into_reader().take(end - start - cur);
                                let mut file = fs::OpenOptions::new()
                                    .create(true)
                                    .append(true)
                                    .open(&dst)?;
                                let mut buf = vec![0u8; 262144];
                                loop {
                                    ensure!(!stop.load(Ordering::Relaxed), "Cancelled");
                                    let n = stream.read(&mut buf)?;
                                    if n == 0 {
                                        break;
                                    }
                                    file.write_all(&buf[..n])?;
                                    cur += n as u64;
                                    let val =
                                        done.fetch_add(n as u64, Ordering::Relaxed) + n as u64;
                                    if val % 2097152 < n as u64 {
                                        report(val, total)
                                    }
                                }
                                ensure!(cur == end - start, "Truncated download");
                                Ok(())
                            })();
                            if attempt == 3 {
                                result?
                            }
                        }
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
        if format!("{:x}", digest.finalize()) != strv(f, "sha256") {
            fs::remove_file(&path)?;
            bail!("SHA-256 mismatch")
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
