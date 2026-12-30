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
pub fn server_task<'a>(c: &Value, p: &'a Value) -> &'a str {
    if p["tts_only"] == true || p["adaptive_design"] == true {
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
        if family == "higgs_audio_tts" {
            model["session_options"] = json!({"higgs_audio_tts.reference_prefill_mode":c["prefill"].as_str().unwrap_or("auto")})
        }
        if family == "miotts" {
            model["session_options"] = json!({"miotts.codec_model_path":path.with_file_name("miocodec-25hz-44khz-v2-q8_0.gguf")})
        }
        let mut cfg = json!({"host":"127.0.0.1","backend":backend,"device":c["device"].as_u64().unwrap_or(0),"threads":c["threads"].as_u64().unwrap_or(cpu_count()),"lazy_load":false,"models":[model]});
        let requested = u16::try_from(c["port"].as_u64().unwrap_or(9876))?;
        let key = format!("{cfg}:{requested}");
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
        let design = c["design"] == true && p["tts_only"] != true;
        let url = self.start(c, p, server_task(c, p), cancel)?;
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
        let chunks = chunks(
            text,
            if design {
                0
            } else {
                c["chunk"].as_u64().unwrap_or(0) as usize
            },
        );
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

            let bytes = speak(&url, "studio", req)?;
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
        send(
            json!({"event":"wav","file":file,"seconds":start.elapsed().as_secs_f64(),"design":design,"tts_only":p["tts_only"]==true,"mode":if p["tts_only"]==true{"tts"}else if design{"design"}else{"clone"}}),
        );
        Ok(())
    }
}
impl Drop for Server {
    fn drop(&mut self) {
        self.stop()
    }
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
            if !c[key].is_null(){
                validate_tts_option(&c[key],spec)?;
                r[key]=c[key].clone();
            }
        }
    }
    if let Some(items)=p["tts_options"].as_array(){
        for spec in items{
            let key=strv(spec,"name");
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
    let ins = strv(c, "instructions").trim();
    let design = c["design"] == true;
    let mut r = json!({"text":text,"seed":c["seed"]});
    let mut o = p["request_options"].clone();
    if !o.is_object() {
        o = json!({})
    }
    for k in ["max_tokens", "repetition_penalty"] {
        if p[k] != false && !c[k].is_null() {
            r[k] = c[k].clone()
        }
    }
    if let Some(keys) = p["sampling_keys"].as_array() {
        for k in keys.iter().filter_map(Value::as_str) {
            if !c[k].is_null() {
                r[k] = c[k].clone()
            }
        }
    }
    if !design && p["voice_ref"] == true {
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
