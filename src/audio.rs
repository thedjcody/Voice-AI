use super::*;
pub fn safe(dir: &str, name: &str) -> Result<PathBuf> {
    ensure!(
        name.chars().count() < 180
            && name.to_lowercase().ends_with(".wav")
            && !name.contains(['\\', '/', ':', '\0'])
            && name.len() > 4,
        "Invalid WAV name"
    );
    let path = Path::new(dir).join(name);
    ensure!(!path.is_symlink(), "Invalid file");
    Ok(path)
}
pub fn info(path: &Path) -> Value {
    let mut out = json!({"file":path.file_name().unwrap().to_string_lossy()});
    if let Ok(time) = path.metadata().and_then(|m| m.modified()) {
        out["date"] = json!(chrono::DateTime::<chrono::Local>::from(time).to_rfc3339());
    }
    if let Ok(mut f) = fs::File::open(path) {
        use std::io::{Read, Seek, SeekFrom};
        let _ = f.seek(SeekFrom::Start(12));
        let mut b = [0; 8];
        while f.read_exact(&mut b).is_ok() {
            let n = u32::from_le_bytes(b[4..].try_into().unwrap()) as usize;
            if &b[..4] == b"LIST" && n < 4_000_000 {
                let mut tag = vec![0; n + n % 2];
                if f.read_exact(&mut tag).is_err() {
                    break;
                }
                let mut pos = 4;
                while pos + 8 <= n {
                    let id = &tag[pos..pos + 4];
                    let len =
                        u32::from_le_bytes(tag[pos + 4..pos + 8].try_into().unwrap()) as usize;
                    pos += 8;
                    if pos + len > n {
                        break;
                    }
                    let v = String::from_utf8_lossy(&tag[pos..pos + len])
                        .trim_end_matches('\0')
                        .replace("\r\n", "\n");
                    if id == b"ISBJ" {
                        out["instructions"] = json!(v)
                    }
                    if id == b"ICMT" {
                        if let Some((_, t)) = v.split_once("\nTexto:\n") {
                            out["text"] = json!(t)
                        }
                        for l in v.lines().take_while(|l| *l != "Texto:") {
                            if let Some(s) = l.strip_prefix("Semilla: ") {
                                out["seed"] = json!(s)
                            }
                            if let Some(s) = l.strip_prefix("Instrucciones de voz: ") {
                                out["instructions"] = json!(s)
                            }
                        }
                    }
                    pos += len + len % 2;
                }
            } else if f.seek(SeekFrom::Current((n + n % 2) as i64)).is_err() {
                break;
            }
        }
    }
    if let Ok(v) = read(&path.with_extension("json")) {
        if let Some(o) = v.as_object() {
            for k in ["text", "instructions", "seed", "model", "seconds", "design", "tts_only", "mode", "speaker_id"] {
                if let Some(t) = o.get(k) {
                    out[k] = t.clone()
                }
            }
        }
    }
    if out["design"].is_null() {
        let p = &profiles()[strv(&out, "model")];
        out["design"] = json!(p["task"] == "vdes");
    }
    // Stored mode wins even after switching models, restarting or browsing old audio.
    if out["tts_only"].is_null(){
        out["tts_only"]=json!(profiles()[strv(&out,"model")]["tts_only"]==true);
    }
    if out["mode"].is_null(){
        out["mode"]=json!(if out["tts_only"]==true{"tts"}else if out["design"]==true{"design"}else{"clone"});
    }
    out
}
pub fn list(dir: &str) -> Vec<Value> {
    let mut files: Vec<_> = fs::read_dir(dir)
        .unwrap()
        .flatten()
        .map(|e| e.path())
        .filter(|p| p.extension().is_some_and(|s| s.eq_ignore_ascii_case("wav")))
        .collect();
    files.sort();
    if dir == "exports" {
        files
            .sort_by_cached_key(|p| std::cmp::Reverse(p.metadata().and_then(|m| m.modified()).ok()))
    }
    files.iter().map(|p| info(p)).collect()
}
fn ff() -> Command {
    let mut cmd = hidden(resource("engine/ffmpeg.exe"));
    cmd.args(["-v", "error", "-nostdin", "-y"]);
    cmd
}
fn execute(cmd: &mut Command) -> Result<()> {
    let out = cmd.output()?;
    ensure!(
        out.status.success(),
        "{}",
        String::from_utf8_lossy(&out.stderr)
    );
    Ok(())
}
pub fn filename(text: &str) -> String {
    let mut plain = String::new();
    let mut rest = text;
    while let Some(i) = rest.find(['[', '<']) {
        let end = if rest.as_bytes()[i] == b'[' { ']' } else { '>' };
        let Some(j) = rest[i..].find(end) else { break };
        plain.push_str(&rest[..i]);
        plain.push(' ');
        rest = &rest[i + j + 1..];
    }
    plain.push_str(rest);
    let w = plain
        .split_whitespace()
        .map(|word| {
            word.chars()
                .filter(|ch| !ch.is_control() && !r#"<>:"/\|?*"#.contains(*ch))
                .collect::<String>()
                .trim_matches([' ', '.'])
                .to_owned()
        })
        .filter(|w| w.chars().any(char::is_alphanumeric))
        .take(5)
        .collect::<Vec<_>>()
        .join(" ");
    let mut stem = w
        .chars()
        .take(160)
        .collect::<String>()
        .trim_end_matches([' ', '.'])
        .to_string();
    let prefix = stem.split('.').next().unwrap_or("").to_ascii_uppercase();
    if stem.is_empty() {
        stem = "Audio".into();
    }
    if matches!(prefix.as_str(), "CON" | "PRN" | "NUL" | "AUX")
        || (prefix.len() == 4
            && (prefix.starts_with("LPT") || prefix.starts_with("COM"))
            && prefix.ends_with(|c: char| c.is_ascii_digit()))
    {
        stem = format!("Audio {stem}").trim().into()
    }
    for i in 1.. {
        let file = if i == 1 {
            format!("{stem}.wav")
        } else {
            format!("{stem}_{i}.wav")
        };
        let p = Path::new("exports").join(&file);
        if !p.exists() && !p.with_extension("json").exists() {
            return file;
        }
    }
    unreachable!()
}
pub struct Cleanup;
impl Drop for Cleanup {
    fn drop(&mut self) {
        for p in [
            "reference.wav",
            "tags.txt",
            "final.wav",
            "temp.wav",
            "parts.txt",
        ] {
            let _ = fs::remove_file(Path::new("data").join(p));
        }
        if let Ok(entries) = fs::read_dir("data") {
            for e in entries.flatten() {
                let n = e.file_name();
                let n = n.to_string_lossy();
                if n.strip_prefix("padded")
                    .and_then(|s| s.strip_suffix(".wav"))
                    .and_then(|s| s.parse::<usize>().ok())
                    .is_some()
                {
                    let _ = fs::remove_file(e.path());
                }
            }
        }
    }
}
pub fn finish(c: &Value, parts: &[String], elapsed: f64, file: String) -> Result<String> {
    let dest = safe("exports", &file)?;
    let mut cmd = ff();
    let pause = c["pause"].as_f64().unwrap_or(0.15).clamp(0., 5.);
    let mut prepared = parts.to_vec();
    if pause > 0.0 && parts.len() > 1 {
        for i in 0..(parts.len() - 1) {
            let dst = format!("data/padded{i}.wav");
            execute(
                ff().arg("-i")
                    .arg(&parts[i])
                    .arg("-af")
                    .arg(format!("apad=pad_dur={pause}"))
                    .arg(&dst),
            )?;
            prepared[i] = dst;
        }
    }
    let manifest = prepared
        .iter()
        .map(|s| format!("file '{}'\n", s.trim_start_matches("data/")))
        .collect::<String>();
    fs::write("data/parts.txt", manifest)?;
    cmd.args(["-f", "concat", "-i", "data/parts.txt"]);
    let codec = match strv(c, "format") {
        "pcm24" => "pcm_s24le",
        "float32" => "pcm_f32le",
        _ => "pcm_s16le",
    };
    let ins = strv(c, "instructions");
    let text = strv(c, "text");
    let tags = format!(
        "comment=Semilla: {}\nModelo: {}\nTiempo de generación: {elapsed:.2}\nInstrucciones de voz: {ins}\nTexto:\n{text}",
        c["seed"],
        strv(c, "model")
    );
    let escape = |s: &str| {
        s.replace('\\', "\\\\")
            .replace('\r', "")
            .replace('\n', "\\\n")
            .replace(';', "\\;")
            .replace('#', "\\#")
            .replace('=', "\\=")
    };
    let meta = format!(
        ";FFMETADATA1\ncomment={}\ntitle={}\nISBJ={}\n",
        escape(tags.trim_start_matches("comment=")),
        escape(&text.chars().take(70).collect::<String>()),
        escape(ins)
    );
    fs::write("data/tags.txt", meta)?;
    cmd.args([
        "-f",
        "ffmetadata",
        "-i",
        "data/tags.txt",
        "-map",
        "0:a",
        "-map_metadata",
        "1",
        "-c:a",
        codec,
    ]);
    let gain = c["gain"].as_f64().unwrap_or(0.0);
    let mut filters = vec![format!("volume={gain}dB")];
    if c["limit"] == true {
        filters.push("alimiter=limit=0.95:level=false:latency=true".to_string())
    }
    execute(cmd.arg("-af").arg(filters.join(",")).arg("data/final.wav"))?;
    fs::rename("data/final.wav", &dest)?;
    let _ = fs::remove_file("data/tags.txt");
    let tts=profiles()[strv(c,"model")]["tts_only"]==true;
    let design=!tts && c["design"]==true;
    fs::write(dest.with_extension("json"),json!({"seed":c["seed"],"instructions":ins,"text":text,"seconds":elapsed,"model":c["model"],"design":design,"tts_only":tts,"mode":if tts{"tts"}else if design{"design"}else{"clone"},"speaker_id":c["speaker_id"]}).to_string())?;
    for s in parts.iter().chain(prepared.iter()) {
        let _ = fs::remove_file(s);
    }
    Ok(file)
}
pub fn action(c: &Value, picked: Option<&Path>) -> Result<Value> {
    let file = strv(c, "file");
    if c["op"] == "removeAll" {
        for f in list("exports") {
            let path = safe("exports", strv(&f, "file"))?;
            if path.with_extension("json").exists() && f["model"].is_string() {
                fs::remove_file(&path)?;
                fs::remove_file(path.with_extension("json"))?
            }
        }
        return Ok(library());
    }
    let dir = if c["profile"] == true {
        "profiles"
    } else {
        "exports"
    };
    let op = strv(c, "op");
    if op == "import" || op == "create" {
        ensure!(
            !strv(c, "name").trim().is_empty() && !strv(c, "text").trim().is_empty(),
            "Reference transcript required"
        );
        let dst = safe("profiles", &format!("{}.wav", strv(c, "name").trim()))?;
        ensure!(!dst.exists(), "Profile already exists");
        let src = if op == "create" {
            safe("exports", file)?
        } else {
            picked.context("Select an audio file")?.to_owned()
        };
        let mut meta = info(&src);
        if !strv(c, "text").is_empty() {
            meta["text"] = c["text"].clone()
        }
        if op == "create" {
            ensure!(meta["design"] == true && meta["tts_only"] != true, "Voice design only");
            fs::copy(&src, &dst)?;
        } else {
            execute(
                ff().arg("-i")
                    .arg(src)
                    .args(["-ac", "1", "-c:a", "pcm_s16le"])
                    .arg(&dst),
            )?
        }
        fs::write(dst.with_extension("json"), meta.to_string())?;
    } else {
        let path = safe(dir, file)?;
        match op {
            "play" => {
                let bytes = fs::read(path)?;
                return Ok(
                    json!({"event":"audio","token":c["token"],"profile":c["profile"],"data":B64.encode(bytes)}),
                );
            }
            "remove" => {
                fs::remove_file(&path)?;
                let _ = fs::remove_file(path.with_extension("json"));
            }
            "edit" => {
                ensure!(
                    !strv(c, "text").trim().is_empty(),
                    "Reference transcript required"
                );
                let mut meta = info(&path);
                meta["text"] = c["text"].clone();
                fs::write(path.with_extension("json"), meta.to_string())?
            }
            "save" => {
                if let Some(dest) = rfd::FileDialog::new()
                    .set_file_name(file)
                    .add_filter("WAV", &["wav"])
                    .save_file()
                {
                    if dest != std::env::current_dir()?.join(&path) {
                        fs::copy(path, dest)?;
                    }
                }
            }
            _ => bail!("Unknown command"),
        }
    }
    Ok(library())
}
pub fn resample(path: &str, rate: u64) -> Result<()> {
    execute(ff().args([
        "-i",
        path,
        "-ac",
        "1",
        "-ar",
        &rate.to_string(),
        "data/reference.wav",
    ]))
}

/// Decode the selected sample without writing to the profiles directory.
pub fn preview(path: &Path) -> Result<String> {
    let out = ff()
        .args(["-protocol_whitelist", "file,pipe", "-i"])
        .arg(path)
        .args([
            "-vn",
            "-ac",
            "1",
            "-ar",
            "24000",
            "-c:a",
            "pcm_s16le",
            "-bitexact",
            "-f",
            "wav",
            "pipe:1",
        ])
        .output()?;
    ensure!(
        out.status.success() && out.stdout.len() > 80,
        "{}",
        String::from_utf8_lossy(&out.stderr)
    );
    // A pipe is not seekable. Fill the two lengths before browser playback.
    let mut wav = out.stdout;
    ensure!(
        wav.starts_with(b"RIFF") && &wav[8..12] == b"WAVE",
        "Invalid preview WAV"
    );
    let len = u32::try_from(wav.len())?;
    wav[4..8].copy_from_slice(&(len - 8).to_le_bytes());
    let mut offset = 12;
    loop {
        ensure!(offset + 8 < wav.len(), "Missing WAV data");
        if &wav[offset..offset + 4] == b"data" {
            let size = len - (offset + 8) as u32;
            wav[offset + 4..offset + 8].copy_from_slice(&size.to_le_bytes());
            break;
        }
        let size = u32::from_le_bytes(wav[offset + 4..offset + 8].try_into()?) as usize;
        offset += 8 + size + (size % 2);
    }
    Ok(B64.encode(wav))
}
