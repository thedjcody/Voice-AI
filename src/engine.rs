use super::*;
use std::{
    net::TcpListener,
    process::Child,
    time::{Duration, Instant},
};
use windows::Win32::Graphics::Dxgi::*;
pub fn gpu() -> Value {
    let mut best = json!({"name":"CPU","backend":"cpu","vram":0,"shared":0});
    unsafe {
        if let Ok(f) = CreateDXGIFactory1::<IDXGIFactory1>() {
            for i in 0..32 {
                let Ok(a) = f.EnumAdapters1(i) else { break };
                let Ok(d) = a.GetDesc1() else { continue };
                if d.Flags & 2 != 0
                    || d.DedicatedVideoMemory < best["vram"].as_u64().unwrap() as usize
                {
                    continue;
                }
                let name = String::from_utf16_lossy(&d.Description)
                    .trim_matches('\0')
                    .to_string();
                let backend = match d.VendorId {
                    4318 => "cuda",
                    4098 if !name.contains("Radeon(TM)")
                        && !name.contains("Radeon Graphics")
                        && !name.ends_with("M Graphics")
                        && !name.ends_with("M") =>
                    {
                        "hip"
                    }
                    _ => "vulkan",
                };
                best = json!({"name":name,"vram":d.DedicatedVideoMemory,"shared":d.SharedSystemMemory,"backend":backend});
            }
        }
    }
    best
}
// Adaptive models expose a shared TTS route; their request carries the mode-specific conditioning.
pub fn zonos_auto(c: &Value, p: &Value) -> bool {
    p["family"]=="zonos3_small" && c["zonosAuto"]==true && c["design"]!=true
}
fn zonos_cache(c: &Value) -> u64 { c["zonosExpertCache"].as_u64().unwrap_or(16).clamp(16,256) }
pub fn server_task<'a>(c: &Value, p: &'a Value) -> &'a str {
    if strv(p,"family") == "zonos3_small" {
        if c["design"] == true || zonos_auto(c,p) { "tts" } else { "clon" }
    } else if p["tts_only"] == true || p["adaptive_design"] == true {
        "tts"
    } else if c["design"] == true {
        "vdes"
    } else if !strv(c, "instructions").trim().is_empty()
        && matches!(strv(p, "family"), "cosyvoice3" | "index_tts2")
    {
        "tts"
    } else {
        strv(p, "task")
    }
}

// ZONOS3 reads a large memory-mapped expert bank even in MoE Disk mode.
 // Maintain a bounded resident working set only on our own child process;
 // pageable pages can be fetched again. Keep an emergency system reserve.
fn protect_model_process(child: &Child) -> Result<()> {
    use std::os::windows::io::{AsHandle, AsRawHandle};
    use windows::Win32::Foundation::{HANDLE, WAIT_TIMEOUT};
    use windows::Win32::System::{
        ProcessStatus::K32EmptyWorkingSet,
        SystemInformation::{GlobalMemoryStatusEx, MEMORYSTATUSEX},
        Threading::{TerminateProcess, WaitForSingleObject},
    };
    let owned = child.as_handle().try_clone_to_owned()?;
    thread::Builder::new().name("model-memory-guard".into()).spawn(move || {
        let handle=HANDLE(owned.as_raw_handle().cast());
        let mut last_trim=Instant::now()-Duration::from_secs(2);
        let memory=|| {
            let mut m=MEMORYSTATUSEX { dwLength:std::mem::size_of::<MEMORYSTATUSEX>() as u32,..Default::default() };
            unsafe { GlobalMemoryStatusEx(&mut m) }.map(|_|m)
        };
        while unsafe { WaitForSingleObject(handle,250) } == WAIT_TIMEOUT {
            let Ok(mut m)=memory() else {
                log_line("RAM Trim: cannot monitor memory; stopping its server.");
                let _=unsafe { TerminateProcess(handle,1) };break;
            };
            if m.ullAvailPhys < 2560*1024*1024 && last_trim.elapsed()>=Duration::from_millis(1500) {
                last_trim=Instant::now();
                let before=m.ullAvailPhys/1024/1024;
                let success=unsafe { K32EmptyWorkingSet(handle) }.as_bool();
                thread::sleep(Duration::from_millis(200));
                if let Ok(fresh)=memory() {m=fresh;}
                log_line(&format!("RAM Trim: working set trim {success}, free RAM {before} -> {} MiB",m.ullAvailPhys/1024/1024));
            }
            if m.ullAvailPhys < 768*1024*1024 || m.ullAvailPageFile < 1536*1024*1024 {
                log_line("RAM Trim: memory reserve reached; stopping its server to protect Windows.");
                let _=unsafe { TerminateProcess(handle,1) };break;
            }
        }
    })?;
    Ok(())
}

pub struct Server {
    pub proc: Mutex<Option<Child>>,
    key: Mutex<String>,
    url: Mutex<String>,
}
impl Server {
    pub fn new() -> Self {
        Self {
            proc: Mutex::new(None),
            key: Mutex::new(String::new()),
            url: Mutex::new(String::new()),
        }
    }
    pub fn stop(&self) {
        if let Some(mut p) = self.proc.lock().unwrap().take() {
            let _ = p.kill();
            let _ = p.wait();
        }
    }
    pub fn alive(&self) -> bool {
        self.proc
            .lock()
            .unwrap()
            .as_mut()
            .is_some_and(|p| matches!(p.try_wait(), Ok(None)))
    }
    fn start(&self, c: &Value, p: &Value, task: &str, cancel: &AtomicBool) -> Result<String> {
        let name = strv(c, "model");
        let path = std::env::current_dir()?
            .join(download::folder(name)?)
            .join(name);
        ensure!(path.is_file(), "Missing model: {name}");
        let family = strv(p, "family");
        let mut backend = strv(c, "backend").to_string();
        if backend == "auto" || backend.is_empty() {
            backend = strv(&gpu(), "backend").into()
        }
        if p["cpu"] == true {
            backend = "cpu".into()
        }
        let dir = match backend.as_str() {
            "cpu" if p["managed_profile"] == true && p["cpu"] != true => "v099",
            "cpu" => "cpu",
            "cuda" => "cuda",
            "hip" => "hip",
            _ if p["managed_profile"] == true => "v099",
            _ => "",
        };
        let dir = resource("engine").join(dir);
        let mut model =
            json!({"id":"studio","family":family,"path":path,"task":task,"mode":"offline"});
        if family == "fish_drama3" {
            model["session_options"] = json!({"fish_drama3.codec_window_frames":"32"});
            if c["disk"] == true {
                for (k, v) in [
                    ("moe_disk_experts", "true"),
                    ("moe_expert_cache_size", "8"),
                    ("moe_cpu_expert_layers", "0"),
                ] {
                    model["session_options"][k] = json!(v)
                }
            }
        }
        if family == "zonos3_small" {
            // Large sparse checkpoint: keep expert weights on SSD.
            model["session_options"] = json!({"moe_disk_experts":"true","moe_expert_cache_size":zonos_cache(c).to_string(),"moe_cpu_expert_layers":"0","moe_pin_experts":"false"});
        }
        if family == "higgs_audio_tts" {
            model["session_options"] = json!({"higgs_audio_tts.reference_prefill_mode":c["prefill"].as_str().unwrap_or("auto")})
        }
        if family == "miotts" {
            model["session_options"] = json!({"miotts.codec_model_path":path.with_file_name("miocodec-25hz-44khz-v2-q8_0.gguf")})
        }
        let mut cfg = json!({"host":"127.0.0.1","backend":backend,"device":c["device"].as_u64().unwrap_or(0),"threads":c["threads"].as_u64().unwrap_or(cpu_count()),"lazy_load":false,"models":[model]});
        let requested = u16::try_from(c["port"].as_u64().unwrap_or(9876))?;
        // Chatterbox captures the limit during preparation and rejects changes
        // on a prepared session. Reuse the server only with the same budget.
        let captured = if family=="chatterbox" { configured_token_limit(c,p) } else { None };
        let memory_trim = c["memoryTrim"].as_bool().unwrap_or(family=="zonos3_small");
        let key = format!("{cfg}:{requested}:{captured:?}:{memory_trim}");
        if self.alive() && *self.key.lock().unwrap() == key {
            return Ok(self.url.lock().unwrap().clone());
        }
        self.stop();
        let port = TcpListener::bind(("127.0.0.1", requested))
            .context("Server port is busy")?
            .local_addr()?
            .port();
        cfg["port"] = json!(port);
        let url = format!("http://127.0.0.1:{port}");
        let file = std::env::current_dir()?.join("data/server.json");
        fs::write(&file, cfg.to_string())?;
        log_line(&format!(
            "{}:{} · {} · port {}",
            backend, c["device"], name, port
        ));
        let mut cmd = hidden(dir.join("audiocpp_server.exe"));
        cmd.current_dir(&dir)
            .arg("--config")
            .arg(file)
            .arg("--log")
            .stderr(std::process::Stdio::piped())
            .stdout(std::process::Stdio::piped());
        if backend == "hip" {
            cmd.env("ROCBLAS_TENSILE_LIBPATH", dir.join("rocblas/library"))
                .env("HIPBLASLT_TENSILE_LIBPATH", dir.join("hipblaslt/library"));
        }
        let e = resource("engine");
        if e.join("libespeak-ng.dll").exists() {
            cmd.env("AUDIOCPP_ESPEAK_LIBRARY", e.join("libespeak-ng.dll"))
                .env("AUDIOCPP_ESPEAK_DATA", e.join("espeak-ng-data"))
                .env("ESPEAK_DATA_PATH", e);
        }
        {
            let mut lock = self.proc.lock().unwrap();
            ensure!(!cancel.load(Ordering::SeqCst), "Cancelled");
            let mut child = cmd.spawn()?;
            if memory_trim {
                if let Err(e)=protect_model_process(&child) {
                    let _=child.kill();let _=child.wait();return Err(e);
                }
            }
            pipe(child.stdout.take().unwrap());
            pipe(child.stderr.take().unwrap());
            *lock = Some(child);
        }
        let now = Instant::now();
        while self.alive() && !cancel.load(Ordering::SeqCst) && now.elapsed().as_secs() < 300 {
            if ureq::get(&format!("{url}/health"))
                .timeout(Duration::from_secs(2))
                .call()
                .is_ok()
            {
                *self.key.lock().unwrap() = key;
                *self.url.lock().unwrap() = url.clone();
                return Ok(url);
            }
            thread::sleep(Duration::from_millis(200))
        }
        self.stop();
        bail!("Server failed ({backend}). Check data/server.log")
    }
    pub fn run(&self, c: &Value, cancel: &AtomicBool, send: impl Fn(Value)) -> Result<()> {
        let p = &profiles()[strv(c, "model")];
        ensure!(p.is_object(), "Select a model");
        let tts = p["tts_only"]==true || zonos_auto(c,p);
        let design = c["design"] == true && !tts;
        // Select the native route from the exact job snapshot; a different
        // task has a different server configuration/key, even for the same model.
        let task=server_task(c,p);
        log_line(&format!("Request {} / task {} / design {} / instructions present {}",
            strv(c,"model"),task,design,!strv(c,"instructions").trim().is_empty()));
        let url = self.start(c, p, task, cancel)?;
        send(json!({"event":"ready","model":c["model"]}));
        if c["op"] == "start" {
            return Ok(());
        }
        if p["family"] == "higgs_audio_tts" {
            let _ = speak(&url, "studio", json!({"text":"a","seed":1,"max_tokens":1}));
        }
        let _cleanup = audio::Cleanup;
        let start = Instant::now();
        let text = strv(c, "text").trim();
        ensure!(!text.is_empty(), "Empty script");
        let file_name = audio::filename(text);
        log_line(&format!("Seed {} · {}", c["seed"], file_name));
        let mut parts = vec![];
        let job = c["job"].as_u64().unwrap_or(0);
        let folder = format!("data/job-{job}");
        fs::create_dir_all(&folder)?;
        // Old persisted jobs retain their original chunk boundaries so previously
        // generated part files can still be resumed safely.
        let chunks = if design || tts {
            vec![text.to_owned()]
        } else if let Some(mode) = c["splitMode"].as_str() {
            split_chunks(text, mode)
        } else {
            chunks(text, c["chunk"].as_u64().unwrap_or(0) as usize)
        };
        let total = chunks.len();
        for (i, chunk) in chunks.iter().enumerate() {
            ensure!(!cancel.load(Ordering::SeqCst), "Cancelled");
            send(json!({"event":"progress","part":i+1,"total":total,"elapsedMs":start.elapsed().as_millis() as u64}));
            let file = format!("{folder}/part{i}.wav");
            if job != 0 && Path::new(&file).is_file() {
                parts.push(file);
                continue;
            }
            let mut req = request(c, p, chunk)?;
            if req["voice_ref"].is_string() {
                audio::resample(strv(&req, "voice_ref"), p["rate"].as_u64().unwrap_or(24000))?;
                req["voice_ref"] = json!(std::env::current_dir()?.join("data/reference.wav"))
            }

            let bytes = speak_bounded(&url, "studio", req, p, cancel)?;
            fs::write("data/temp.wav", bytes)?;
            fs::rename("data/temp.wav", &file)?;
            parts.push(file);
        }
        ensure!(!cancel.load(Ordering::SeqCst), "Cancelled");
        let file = audio::finish(c, &parts, start.elapsed().as_secs_f64(), file_name)?;
        log_line(&format!(
            "Saved {file} · {:.2} s",
            start.elapsed().as_secs_f64()
        ));
        let _ = fs::remove_dir(&folder);
        download::clean_model_temp(strv(c, "model"));
        send(
            json!({"event":"wav","file":file,"seconds":start.elapsed().as_secs_f64(),"design":design,"tts_only":tts,"mode":if tts{"tts"}else if design{"design"}else{"clone"}}),
        );
        Ok(())
    }
}
impl Drop for Server {
    fn drop(&mut self) {
        self.stop()
    }
}
// Split only at the selected boundary. Keep punctuation with the preceding
// phrase, group ellipses and quotes, and do not split decimal numbers.
pub fn split_chunks(text: &str, mode: &str) -> Vec<String> {
    if mode == "paragraph" {
        return text.split(['\n', '\r', '\u{2028}', '\u{2029}'])
            .map(str::trim).filter(|s| !s.is_empty()).map(str::to_owned).collect();
    }
    if mode != "point" {
        return vec![text.to_owned()];
    }
    let mut out = vec![];
    let mut start = 0;
    let mut previous = None;
    let mut it = text.char_indices().peekable();
    while let Some((i, ch)) = it.next() {
        if matches!(ch, '.' | '。' | '．' | '…') {
            let next = it.peek().map(|(_, c)| *c);
            if ch == '.' && previous.is_some_and(|c: char| c.is_numeric())
                && next.is_some_and(|c| c.is_numeric()) {
                previous = Some(ch);
                continue;
            }
            let mut end = i + ch.len_utf8();
            // Multiple stops and closing quotation marks are part of the same chunk.
            while let Some(&(j, c)) = it.peek() {
                if !matches!(c, '.' | '。' | '．' | '…' | '!' | '?' | '！' | '？'
                    | '"' | '\'' | '”' | '’' | '»' | '」' | '』' | ')' | ']' | '）') {
                    break;
                }
                it.next();
                end = j + c.len_utf8();
            }
            let part = text[start..end].trim();
            if !part.is_empty() { out.push(part.to_owned()); }
            start = end;
        }
        previous = Some(ch);
    }
    let tail = text[start..].trim();
    if !tail.is_empty() { out.push(tail.to_owned()); }
    out
}
pub fn chunks(text: &str, n: usize) -> Vec<String> {
    if n == 0 {
        return vec![text.to_owned()];
    }
    let mut out = vec![];
    let mut cur = String::new();
    for word in text.split_inclusive([' ', '\n', '。', '！', '？']) {
        if !cur.is_empty() && cur.chars().count() + word.chars().count() > n {
            out.push(cur.trim().to_owned());
            cur.clear()
        }
        cur.push_str(word)
    }
    if !cur.trim().is_empty() {
        out.push(cur.trim().to_owned())
    }
    out
}
// TTS accepts only controls declared by its exact model profile, never a WAV
// reference or voice-design mode. Keep this route independent from cloning.
fn validate_tts_option(value:&Value, spec:&Value)->Result<()> {
    let key=strv(spec,"name");
    match strv(spec,"type") {
        "int"|"float"=>{
            let n=value.as_f64().context(format!("Invalid numeric TTS option: {key}"))?;
            ensure!(n.is_finite(),"Invalid TTS option: {key}");
            ensure!(spec["type"]!="int" || n.fract()==0.0,"Invalid integer TTS option: {key}");
            ensure!(spec["min"].as_f64().is_none_or(|min|n>=min)&&spec["max"].as_f64().is_none_or(|max|n<=max),"Out of range TTS option: {key}");
            if matches!(key,"speed"|"temperature"|"subtalker_temperature"|"repetition_penalty") {
                ensure!(n>0.0,"TTS option must be positive: {key}");
            }
        }
        "enum"=>ensure!(spec["values"].as_array().is_some_and(|v|v.contains(value)),"Invalid TTS option: {key}"),
        "bool"=>ensure!(value.is_boolean(),"Invalid TTS option: {key}"),
        _=>bail!("Unsupported TTS option: {key}")
    }
    Ok(())
}
pub fn configured_token_limit(c:&Value,p:&Value)->Option<i64>{
    let policy=&p["token_limit"];
    let lo=policy["min"].as_i64()?;
    let hi=policy["max"].as_i64()?;
    let default=policy["default"].as_i64()?;
    let auto=policy["auto"].as_i64();
    let raw=c["max_tokens"].as_i64().unwrap_or(default);
    if let Some(auto)=auto {
        if raw==auto {
            return if policy["omit_auto"]==true{None}else{Some(auto)};
        }
    }
    Some(raw.clamp(lo.max(1),hi))
}
fn tts_request(c:&Value,p:&Value,text:&str)->Result<Value>{
    let mut r=json!({"text":text});
    let mut opts=json!({});
    if let Some(voices)=p["voices"].as_array() {
        let chosen=strv(c,"speaker_id");
        let voice=if chosen.is_empty(){strv(p,"default_voice")}else{chosen};
        ensure!(!voice.is_empty() && voices.iter().any(|v|v.as_str()==Some(voice)||v["id"].as_str()==Some(voice)), "Select a built-in voice");
        r["voice_id"]=json!(voice);
    }
    if let Some(items)=p["tts_primary"].as_array(){
        for spec in items{
            let key=strv(spec,"name");
            if key=="max_tokens"{continue;}
            if !c[key].is_null(){
                validate_tts_option(&c[key],spec)?;
                r[key]=c[key].clone();
            }
        }
    }
    if let Some(limit)=configured_token_limit(c,p){r["max_tokens"]=json!(limit);}
    if let Some(items)=p["tts_options"].as_array(){
        for spec in items{
            let key=strv(spec,"name");
            // Libra pace is valid only together with a directed style.
            if strv(p,"family")=="libra_tts" && key=="pace" && strv(c,"instructions").trim().is_empty(){continue;}
            if !c["tts_options"][key].is_null(){
                let value=&c["tts_options"][key];
                validate_tts_option(value,spec)?;
                opts[key]=value.clone();
            }
        }
    }
    if p["language"]==true{
        let supplied=strv(c,"language");
        let lang=if supplied.is_empty(){strv(p,"default_language")}else{supplied};
        ensure!(lang.is_empty() || p["languages"].as_array().is_some_and(|v|v.iter().any(|l|l.as_str()==Some(lang))) ||
            (lang=="auto" && strv(p,"default_language")=="auto"),"Unsupported TTS language");
        if !lang.is_empty(){r["language"]=json!(lang);}
    }
    if p["instructions"]==true{
        let ins=strv(c,"instructions").trim();
        if !ins.is_empty(){opts[strv(p,"instruct_key")]=json!(ins);}
    }
    if opts!=json!({}){r["options"]=opts;}
    Ok(r)
}
pub fn request(c: &Value, p: &Value, text: &str) -> Result<Value> {
    if p["tts_only"]==true{return tts_request(c,p,text);}

    let f = strv(p, "family");
    let auto=zonos_auto(c,p);
    let ins = if auto {""} else {strv(c, "instructions").trim()};
    let design = c["design"] == true;
    // The native VibeVoice dialogue parser requires Speaker N: lines.
    // Voice AI exposes one reference voice, so plain text and each paragraph
    // are intentionally rendered as Speaker 1. Preserve an explicit first speaker label.
    let prepared_text = if f == "vibevoice" {
        text.lines().filter(|line| !line.trim().is_empty()).map(|line| {
            let line=line.trim();
            if line.strip_prefix("Speaker 1:").is_some() {line.to_owned()}
            else {format!("Speaker 1: {line}")}
        }).collect::<Vec<_>>().join("\n")
    } else {text.to_owned()};
    let mut r = json!({"text":prepared_text,"seed":c["seed"]});
    let mut o = p["request_options"].clone();
    if !o.is_object() {
        o = json!({})
    }
    if let Some(limit)=configured_token_limit(c,p){r["max_tokens"]=json!(limit);}
    if p["repetition_penalty"]!=false && !c["repetition_penalty"].is_null(){
        r["repetition_penalty"]=c["repetition_penalty"].clone();
    }
    if let Some(keys) = p["sampling_keys"].as_array() {
        for k in keys.iter().filter_map(Value::as_str) {
            if !c[k].is_null() {
                r[k] = c[k].clone()
            }
        }
    }
    if !auto && !design && p["voice_ref"] == true {
        let wav = audio::safe("profiles", strv(c, "voice"))?;
        let path = std::env::current_dir()?.join(&wav);
        ensure!(path.is_file(), "Select a voice profile");
        if f == "vibevoice" {
            o["voice_samples"] = json!(path)
        } else {
            r["voice_ref"] = json!(path)
        }
        let reference = audio::info(&wav);
        ensure!(
            p["ref_text_required"] != true || !strv(&reference, "text").is_empty(),
            "Reference transcript required"
        );
        if p["ref_text"] != false && !strv(&reference, "text").is_empty() {
            r["reference_text"] = reference["text"].clone()
        }
        if f == "irodori_tts" {
            o["no_ref"] = json!("false")
        }
    }
    if design {
        ensure!(!ins.is_empty(), "Voice description required")
    }
    if p["instructions"] == true && !ins.is_empty() {
        if p["instr_in_text"] == true {
            let prefix = p["instr_wrap"]
                .as_str()
                .unwrap_or("({})")
                .replace("{}", ins.trim_matches(['[', ']', '(', ')']));
            r["text"] = json!(format!("{prefix}{text}"))
        } else if f == "irodori_tts_v5" && !design {
            o["style_instruct"] = json!(ins)
        } else if f == "zonos3_small" {
            o["instruction"] = json!(ins);
        } else if p["instruct_key"] == "instruct" {
            o["instruct"] = json!(ins)
        } else {
            r[strv(p, "instruct_key")] = json!(ins)
        }
        if f == "cosyvoice3" {
            o["template_name"] = json!("instruct")
        }
    }
    if p["adaptive_design"] == true && matches!(f, "firered_audio" | "fireredtts3") {
        o["template_name"] = json!(if design {
            "voice_design"
        } else if f == "firered_audio" {
            "tts_clone"
        } else {
            "instruct_tts"
        })
    }
    if f == "voxcpm2" {
        o = json!({"num_inference_steps":c["steps"],"guidance_scale":c["guidance"]})
    }
    if !strv(p, "language_key").is_empty() && !strv(c, "language").is_empty() {
        r[strv(p, "language_key")] = c["language"].clone()
    }
    if o != json!({}) {
        r["options"] = o
    }
    Ok(r)
}
// Native M5 context is 2048 positions: the text, reference-code frames and
// generated frames share it. Reserve a conservative prompt allowance before
// requesting a large user-selected budget. Keep the documented default 500
// as a lower fallback unless the user explicitly selected less.
fn reserve_m5_context(req:&Value,limit:i64)->i64{
    let reference=req["voice_ref"].as_str().and_then(|path|audio::wave_seconds(Path::new(path)).ok())
        .map(|s|(s*12.5).ceil() as i64).unwrap_or(0);
    // Native internal text chunks default to 200 codepoints. Use a byte upper
    // estimate plus normalization/conditioning headroom; the engine itself is
    // authoritative and any remaining exact context error is retried below.
    let target=strv(req,"text").len().min(800) as i64;
    let text_ref=strv(req,"reference_text").len().min(8192) as i64;
    let instruct=strv(&req["options"],"instruct").len().min(8192) as i64;
    let reserve=128+reference+text_ref+instruct+target+target/2;
    let safe=(2048-reserve).max(limit.min(500));
    limit.min(safe)
}
fn context_budget_error(e:&anyhow::Error)->bool{
    let msg=e.to_string().to_ascii_lowercase();
    ["prompt and generation budget exceed the context",
     "prompt and max_tokens exceed the context limit",
     "prompt and max_tokens exceed the model context length",
     "prompt plus max_tokens exceeds model context",
     "generation exceeds text model max_position_embeddings",
     "max_tokens exceeds model max_position_embeddings",
     "lm request exceeds max_position_embeddings",
     "max_tokens exceeds model config max_length",
     "requested tokens, limit"].iter().any(|x|msg.contains(x))
}
fn speak_bounded(url:&str,id:&str,mut req:Value,p:&Value,cancel:&AtomicBool)->Result<Vec<u8>>{
    let family=strv(p,"family");
    if family=="m5_tts" {
        if let Some(limit)=req["max_tokens"].as_i64() {
            let adjusted=reserve_m5_context(&req,limit);
            if adjusted<limit{
                log_line(&format!("M5-TTS: max_tokens {limit} -> {adjusted} (shared context)"));
                req["max_tokens"]=json!(adjusted);
            }
        }
    }
    let policy=&p["token_limit"];
    let mut chunk_size=200;
    loop{
        ensure!(!cancel.load(Ordering::SeqCst),"Cancelled");
        match speak(url,id,req.clone()){
            Ok(bytes)=>return Ok(bytes),
            Err(e) if context_budget_error(&e)=>{
                let Some(current)=req["max_tokens"].as_i64() else{return Err(e);};
                let default=policy["default"].as_i64().unwrap_or(current);
                if default<=0 && policy["auto"].is_number() && current>0 {
                    if policy["omit_auto"]==true{req.as_object_mut().unwrap().remove("max_tokens");}
                    else{req["max_tokens"]=policy["auto"].clone();}
                    log_line(&format!("{family}: max_tokens -> automatic (shared context)"));
                    continue;
                }
                if current>default && default>0 {
                    let next=(current-128).max(default);
                    req["max_tokens"]=json!(next);
                    log_line(&format!("{family}: max_tokens {current} -> {next} (shared context)"));
                    continue;
                }
                if family=="m5_tts" && chunk_size>25{
                    chunk_size/=2;
                    if !req["options"].is_object(){req["options"]=json!({});}
                    req["options"]["text_chunk_size"]=json!(chunk_size);
                    continue;
                }
                return Err(e);
            }
            Err(e)=>return Err(e)
        }
    }
}
fn speak(url: &str, id: &str, req: Value) -> Result<Vec<u8>> {
    let response = ureq::post(&format!("{url}/v1/tasks/run"))
        .timeout(Duration::from_secs(1800))
        .send_json(json!({"model":id,"request":req}));
    let data: Value = match response {
        Err(ureq::Error::Status(_, r)) => bail!("{}", r.into_string()?),
        v => serde_json::from_reader(v?.into_reader())?,
    };
    let bytes = B64.decode(
        data.get("result").unwrap_or(&data)["audio"]
            .as_str()
            .context("No audio")?,
    )?;
    ensure!(bytes.starts_with(b"RIFF"), "Invalid WAV");
    Ok(bytes)
}
pub fn log_line(s: &str) {
    use std::io::Write;
    if let Ok(mut f) = fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open("data/server.log")
    {
        let _ = f.write_all(
            format!("[{}] {}\n", chrono::Local::now().format("%H:%M:%S%.3f"), s).as_bytes(),
        );
    }
}
fn pipe(r: impl std::io::Read + Send + 'static) {
    use std::io::BufRead;
    thread::spawn(move || {
        for line in std::io::BufReader::new(r)
            .split(b'\n')
            .map_while(Result::ok)
        {
            log_line(&String::from_utf8_lossy(&line));
        }
    });
}
