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
    if path.parent().and_then(|p|p.file_name()).is_some_and(|n|n=="exports") {
        if let Ok(key)=wave_identity(path){out["waveformKey"]=json!(key)}
    }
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
fn stored_instructions<'a>(c: &'a Value, p: &Value) -> &'a str {
    if !engine::zonos_auto(c,p) && p["instructions"] == true && (p["tts_only"] != true ||
        p["tts_controls"].as_array().is_some_and(|a| a.iter().any(|x| x == "instructions"))) {
        strv(c, "instructions")
    } else { "" }
}
// Apply a sample-accurate raised-cosine envelope at internal WAV joins.
// We edit only temporary copies, never a cached/resumable original segment.
#[derive(Clone, Copy, PartialEq, Eq)]
struct WaveLayout {
    data: u64, frames: u64, rate: u32, channels: usize, align: usize,
    format: u16, bytes: usize,
}
fn wave_layout(path:&Path)->Result<WaveLayout>{
    use std::io::{Read,Seek,SeekFrom};
    let mut f=fs::File::open(path)?;let size=f.metadata()?.len();
    let mut header=[0u8;12];f.read_exact(&mut header)?;
    ensure!(&header[..4]==b"RIFF"&&&header[8..]==b"WAVE","Unsupported WAV header");
    let mut fmt=None;let mut data=None;
    let mut pos=12u64;
    while pos.checked_add(8).is_some_and(|v|v<=size){
        f.seek(SeekFrom::Start(pos))?;let mut h=[0u8;8];f.read_exact(&mut h)?;
        let n=u32::from_le_bytes(h[4..8].try_into().unwrap()) as u64;
        let begin=pos+8;let end=begin.checked_add(n).context("Invalid WAV length")?;
        ensure!(end<=size,"Truncated WAV chunk");
        match &h[..4] {
            b"fmt "=>{
                ensure!(n>=16&&n<=4096,"Invalid WAV format");
                let mut b=vec![0u8;n as usize];f.read_exact(&mut b)?;
                let mut format=u16::from_le_bytes(b[0..2].try_into().unwrap());
                if format==0xfffe {
                    ensure!(b.len()>=40,"Invalid extensible WAV format");
                    format=u16::from_le_bytes(b[24..26].try_into().unwrap());
                }
                let channels=u16::from_le_bytes(b[2..4].try_into().unwrap()) as usize;
                let rate=u32::from_le_bytes(b[4..8].try_into().unwrap());
                let align=u16::from_le_bytes(b[12..14].try_into().unwrap()) as usize;
                let bits=u16::from_le_bytes(b[14..16].try_into().unwrap());
                let bytes=usize::from(bits/8);
                ensure!((1..=64).contains(&channels)&&(1..=768000).contains(&rate)&&align==channels*bytes &&
                    matches!((format,bits),(1,8|16|24|32)|(3,32|64)),"Unsupported WAV sample format");
                fmt=Some((format,channels,rate,align,bytes));
            }
            b"data"=>data=Some((begin,n)),
            _=>{}
        }
        if fmt.is_some()&&data.is_some(){break;}
        pos=end+(n%2);
    }
    let (format,channels,rate,align,bytes)=fmt.context("WAV format not found")?;
    let (data,len)=data.context("WAV samples not found")?;
    ensure!(len>0&&len%align as u64==0,"Incomplete WAV sample frame");
    Ok(WaveLayout{data,frames:len/align as u64,rate,channels,align,format,bytes})
}
pub fn wave_seconds(path:&Path)->Result<f64>{
    let l=wave_layout(path)?;
    Ok(l.frames as f64/f64::from(l.rate))
}

// The compact cache is independent of the user's original audio and metadata JSON.
// A bounded envelope (all channels) is sufficient to render the UI at any width.
const WAVE_CACHE_VERSION:u64=1;
const WAVE_BINS:usize=2048;
const WAVE_CACHE_BYTES:u64=64*1024;
static WAVE_SERIAL:AtomicUsize=AtomicUsize::new(1);
static WAVE_WORK:LazyLock<Mutex<std::collections::HashMap<PathBuf,std::sync::Weak<Mutex<()>>>>>=
    LazyLock::new(||Mutex::new(std::collections::HashMap::new()));
fn wave_identity(path:&Path)->Result<String>{
    ensure!(!path.is_symlink(),"Invalid waveform source");
    let meta=path.metadata()?;
    ensure!(meta.is_file(),"Invalid waveform source");
    let modified=meta.modified()?.duration_since(std::time::UNIX_EPOCH)?;
    Ok(format!("{}:{}:{}",meta.len(),modified.as_secs(),modified.subsec_nanos()))
}
fn waveform_folder()->Result<PathBuf>{
    let dir=std::env::current_dir()?.join("data").join("waveforms");
    ensure!(!dir.parent().unwrap().is_symlink()&&!dir.is_symlink(),"Invalid waveform cache folder");
    Ok(dir)
}
fn waveform_cache_file(root:&Path,path:&Path)->PathBuf{
    use sha2::{Digest,Sha256};
    let name=path.file_name().unwrap_or_default().to_string_lossy();
    root.join(format!("{:x}.json",Sha256::digest(name.as_bytes())))
}
fn sample_peak(b:&[u8],format:u16)->f64{
    let x=match (format,b.len()){
        (1,1)=>(f64::from(b[0])-128.0)/128.0,
        (1,2)=>f64::from(i16::from_le_bytes(b.try_into().unwrap()))/32768.0,
        (1,3)=>f64::from(i32::from_le_bytes([b[0],b[1],b[2],if b[2]&0x80!=0{0xff}else{0}]))/8388608.0,
        (1,4)=>f64::from(i32::from_le_bytes(b.try_into().unwrap()))/2147483648.0,
        (3,4)=>f64::from(f32::from_le_bytes(b.try_into().unwrap())),
        (3,8)=>f64::from_le_bytes(b.try_into().unwrap()),
        _=>0.0,
    };
    if x.is_finite(){x.abs().min(1.0)}else{0.0}
}
fn waveform_scan(path:&Path,key:&str)->Result<Value>{
    use std::io::{Read,Seek,SeekFrom};
    let l=wave_layout(path)?;
    let bins=l.frames.min(WAVE_BINS as u64) as usize;
    let mut peaks=vec![0u16;bins];
    let mut f=fs::File::open(path)?;
    f.seek(SeekFrom::Start(l.data))?;
    let block_frames=(128*1024/l.align).max(1);
    let mut buf=vec![0u8;block_frames*l.align];
    let mut offset=0u64;
    while offset<l.frames {
        let count=(l.frames-offset).min(block_frames as u64) as usize;
        let bytes=&mut buf[..count*l.align];
        f.read_exact(bytes)?;
        for (i,frame) in bytes.chunks_exact(l.align).enumerate(){
            let bin=(((offset+i as u64)*(bins as u64))/l.frames) as usize;
            let value=frame.chunks_exact(l.bytes).map(|b|sample_peak(b,l.format)).fold(0.0,f64::max);
            peaks[bin]=peaks[bin].max((value*4095.0).round() as u16);
        }
        offset+=count as u64;
    }
    ensure!(wave_identity(path)?==key,"Audio changed during waveform calculation");
    Ok(json!({"v":WAVE_CACHE_VERSION,"key":key,"duration":l.frames as f64/f64::from(l.rate),"channels":l.channels,"peaks":peaks}))
}
fn waveform_valid(value:&Value,key:&str)->bool{
    value["v"].as_u64()==Some(WAVE_CACHE_VERSION)&&value["key"]==key&&
        value["duration"].as_f64().is_some_and(|x|x.is_finite()&&x>0.0)&&
        value["channels"].as_u64().is_some_and(|n|(1..=64).contains(&n))&&
        value["peaks"].as_array().is_some_and(|v|!v.is_empty()&&v.len()<=WAVE_BINS&&
            v.iter().all(|p|p.as_u64().is_some_and(|n|n<=4095)))
}
fn waveform_read_cache(cache:&Path,key:&str)->Option<Value>{
    use std::io::Read;
    if cache.is_symlink(){return None}
    let file=fs::File::open(cache).ok()?;
    if file.metadata().ok()?.len()>WAVE_CACHE_BYTES{return None}
    let mut bytes=Vec::new();
    file.take(WAVE_CACHE_BYTES+1).read_to_end(&mut bytes).ok()?;
    if bytes.len() as u64>WAVE_CACHE_BYTES{return None}
    let value:Value=serde_json::from_slice(&bytes).ok()?;
    waveform_valid(&value,key).then_some(value)
}
fn waveform_write_cache(cache:&Path,value:&Value)->Result<()>{
    use std::io::Write;
    let parent=cache.parent().context("Invalid waveform cache")?;
    ensure!(!parent.is_symlink()&&!cache.is_symlink(),"Invalid waveform cache");
    fs::create_dir_all(parent)?;
    let tmp=cache.with_extension(format!("{}.{}.partial",std::process::id(),WAVE_SERIAL.fetch_add(1,Ordering::Relaxed)));
    let result=(||->Result<()>{
        let mut f=fs::OpenOptions::new().create_new(true).write(true).open(&tmp)?;
        let bytes=serde_json::to_vec(value)?;
        ensure!(bytes.len() as u64<=WAVE_CACHE_BYTES,"Invalid waveform cache length");
        f.write_all(&bytes)?;
        f.sync_all()?;
        drop(f);
        fs::rename(&tmp,cache)?;
        Ok(())
    })();
    if result.is_err(){let _=fs::remove_file(&tmp);}
    result
}
fn waveform_cached(path:&Path,root:&Path)->Result<Value>{
    ensure!(!root.is_symlink(),"Invalid waveform cache folder");
    let cache=waveform_cache_file(root,path);
    let key=wave_identity(path)?;
    if let Some(value)=waveform_read_cache(&cache,&key){return Ok(value)}
    // Only a single scan of each missing waveform, even with concurrent playback
    // and precomputation. Distinct files are independent, not held under a global lock.
    let work={
        let mut map=WAVE_WORK.lock().unwrap();
        map.retain(|_,v|v.strong_count()>0);
        if let Some(lock)=map.get(&cache).and_then(|v|v.upgrade()){lock}
        else {
            let lock=Arc::new(Mutex::new(()));
            map.insert(cache.clone(),Arc::downgrade(&lock));
            lock
        }
    };
    let _guard=work.lock().unwrap();
    let key=wave_identity(path)?;
    if let Some(value)=waveform_read_cache(&cache,&key){return Ok(value)}
    let value=waveform_scan(path,&key)?;
    // A cache write failure never prevents the waveform or playback. The next
    // selection can retry, and no original metadata is ever modified.
    let _=waveform_write_cache(&cache,&value);
    Ok(value)
}
fn waveform_remove_in(path:&Path,root:&Path){
    if root.is_symlink(){return}
    let cache=waveform_cache_file(root,path);
    if !cache.is_symlink(){let _=fs::remove_file(cache);}
}
fn waveform_remove(path:&Path){
    if let Ok(root)=waveform_folder(){waveform_remove_in(path,&root);}
}
fn waveform_precompute(path:&Path){
    if let (Ok(root),Ok(file))=(waveform_folder(),path.canonicalize()){
        thread::spawn(move ||{let _=waveform_cached(&file,&root);});
    }
}

// WebView2 serves media through its in-process custom protocol, not a local server.
// Only opaque IDs registered by a native, validated export selection can open a file.
#[derive(Clone)]
struct StreamAudio{id:usize,path:PathBuf,key:String}
static STREAM_SERIAL:AtomicUsize=AtomicUsize::new(1);
static STREAM_FILES:LazyLock<Mutex<std::collections::VecDeque<StreamAudio>>>=
    LazyLock::new(||Mutex::new(std::collections::VecDeque::new()));
const STREAM_CHUNK:u64=4*1024*1024;
fn stream_register(path:&Path)->Result<String>{stream_register_in(path,Path::new("exports"))}
fn stream_register_in(path:&Path,exports:&Path)->Result<String>{
    ensure!(!path.is_symlink()&&path.extension().is_some_and(|e|e.eq_ignore_ascii_case("wav")),"Invalid audio source");
    ensure!(!exports.is_symlink(),"Invalid export folder");
    let canonical=path.canonicalize()?;
    ensure!(canonical.parent()==Some(exports.canonicalize()?.as_path()),"Invalid export source");
    let key=wave_identity(&canonical)?;
    let id=STREAM_SERIAL.fetch_add(1,Ordering::Relaxed);
    let mut files=STREAM_FILES.lock().unwrap();
    files.push_back(StreamAudio{id,path:canonical,key});
    while files.len()>64{files.pop_front();}
    Ok(format!("http://voiceaudio.localhost/wav/{id}"))
}
fn stream_forget(path:&Path){
    // This also prevents any prior token from accessing a same-name replacement.
    if let Some(name)=path.file_name(){
        STREAM_FILES.lock().unwrap().retain(|f|f.path.file_name()!=Some(name));
    }
}
fn media_range(value:&str,len:u64)->Option<(u64,u64)>{
    let raw=value.strip_prefix("bytes=")?;
    if len==0||raw.contains(','){return None}
    let (a,b)=raw.split_once('-')?;
    if a.is_empty(){
        let suffix=b.parse::<u64>().ok()?;
        if suffix==0{return None}
        Some((len.saturating_sub(suffix),len-1))
    }else{
        let start=a.parse::<u64>().ok()?;
        let end=if b.is_empty(){len-1}else{b.parse::<u64>().ok()?.min(len-1)};
        if start>=len||end<start{return None}
        Some((start,end))
    }
}
fn empty_media_response(status:u16)->wry::http::Response<Vec<u8>>{
    wry::http::Response::builder().status(status).header("cache-control","no-store").body(Vec::new()).unwrap()
}
pub fn stream_response(request:wry::http::Request<Vec<u8>>)->wry::http::Response<Vec<u8>>{
    use std::io::{Read,Seek,SeekFrom};
    use wry::http::{Method,Response};
    // Wry reverses the Windows http://voiceaudio.localhost URL before invoking us.
    if request.uri().scheme_str()!=Some("voiceaudio")||request.uri().authority().map(|a|a.as_str())!=Some("localhost")||request.uri().query().is_some(){return empty_media_response(404)}
    if request.method()!=Method::GET&&request.method()!=Method::HEAD{return empty_media_response(405)}
    let Some(id)=request.uri().path().strip_prefix("/wav/").and_then(|s|s.parse::<usize>().ok())else{return empty_media_response(404)};
    let Some(entry)=STREAM_FILES.lock().unwrap().iter().find(|e|e.id==id).cloned()else{return empty_media_response(404)};
    if wave_identity(&entry.path).ok().as_deref()!=Some(entry.key.as_str()){return empty_media_response(404)}
    let Ok(mut file)=fs::File::open(&entry.path)else{return empty_media_response(404)};
    let Ok(meta)=file.metadata()else{return empty_media_response(404)};
    let len=meta.len();
    if len==0{return empty_media_response(404)}
    let reply=Response::builder().header("content-type","audio/wav").header("accept-ranges","bytes").header("cache-control","no-store");
    if request.method()==Method::HEAD{return reply.header("content-length",len).body(Vec::new()).unwrap()}
    let range=request.headers().get("range");
    let (start,end,partial)=if let Some(value)=range {
        let Some((s,e))=value.to_str().ok().and_then(|s|media_range(s,len))else{
            return reply.status(416).header("content-range",format!("bytes */{len}")).body(Vec::new()).unwrap()
        };
        (s,e.min(s.saturating_add(STREAM_CHUNK-1)),true)
    }else if len<=STREAM_CHUNK{(0,len-1,false)}
    else {
        // A large no-range request must not allocate the entire file. Normal
        // Chromium media requests use byte ranges; a rejected partial response
        // is handled by the UI's legacy playback fallback.
        (0,STREAM_CHUNK-1,true)
    };
    let count=end-start+1;
    let mut data=vec![0u8;count as usize];
    if file.seek(SeekFrom::Start(start)).and_then(|_|file.read_exact(&mut data)).is_err(){return empty_media_response(404)}
    if wave_identity(&entry.path).ok().as_deref()!=Some(entry.key.as_str()){return empty_media_response(404)}
    let reply=reply.header("content-length",count);
    if partial {reply.status(206).header("content-range",format!("bytes {start}-{end}/{len}")).body(data).unwrap()}
    else {reply.body(data).unwrap()}
}
fn scale_sample(b:&mut [u8],format:u16,gain:f64){
    match (format,b.len()){
        (1,1)=>b[0]=(128.0+(f64::from(b[0])-128.0)*gain).round() as u8,
        (1,2)=>{let v=i16::from_le_bytes(b.try_into().unwrap());b.copy_from_slice(&((f64::from(v)*gain).round() as i16).to_le_bytes());}
        (1,3)=>{let v=i32::from_le_bytes([b[0],b[1],b[2],if b[2]&0x80!=0{0xff}else{0}]);let out=((f64::from(v)*gain).round() as i32).to_le_bytes();b.copy_from_slice(&out[..3]);}
        (1,4)=>{let v=i32::from_le_bytes(b.try_into().unwrap());b.copy_from_slice(&((f64::from(v)*gain).round() as i32).to_le_bytes());}
        (3,4)=>{let v=f32::from_le_bytes(b.try_into().unwrap());b.copy_from_slice(&(if gain==0.0{0.0}else{v*gain as f32}).to_le_bytes());}
        (3,8)=>{let v=f64::from_le_bytes(b.try_into().unwrap());b.copy_from_slice(&(if gain==0.0{0.0}else{v*gain}).to_le_bytes());}
        _=>unreachable!()
    }
}
fn soften_join_edges(path:&Path,fade_in:bool,fade_out:bool)->Result<()>{
    use std::io::{Read,Seek,SeekFrom,Write};
    let l=wave_layout(path)?;
    let frames=(u64::from(l.rate)*5/1000).max(2).min((l.frames/4).max(1));
    let mut f=fs::OpenOptions::new().read(true).write(true).open(path)?;
    for (enabled,start,inward) in [(fade_in,0,true),(fade_out,l.frames-frames,false)]{
        if !enabled{continue;}
        let offset=l.data+start*l.align as u64;
        f.seek(SeekFrom::Start(offset))?;
        let bytes=usize::try_from(frames)?.checked_mul(l.align).context("Invalid fade length")?;
        let mut edge=vec![0u8;bytes];f.read_exact(&mut edge)?;
        for (i,frame) in edge.chunks_exact_mut(l.align).enumerate(){
            let gain=if frames==1{0.0}else{
                let phase=if inward{i as f64}else{(frames-1-i as u64) as f64}/(frames-1) as f64;
                0.5-0.5*(std::f64::consts::PI*phase).cos()
            };
            for sample in frame.chunks_exact_mut(l.bytes){scale_sample(sample,l.format,gain);}
        }
        f.seek(SeekFrom::Start(offset))?;f.write_all(&edge)?;
    }
    Ok(())
}
pub fn finish(c: &Value, parts: &[String], elapsed: f64, file: String) -> Result<String> {
    let dest = safe("exports", &file)?;
    let mut cmd = ff();
    let pause = c["pause"].as_f64().unwrap_or(0.15).clamp(0., 5.);
    let mut prepared = parts.to_vec();
    if parts.len() > 1 {
        // Native PCM paths are lossless apart from 5ms envelopes. For unusual
        // containers/encodings, normalize every part to a common PCM format.
        let layouts=parts.iter().map(|p|wave_layout(Path::new(p))).collect::<Result<Vec<_>>>();
        let normalize=layouts.as_ref().map_or(true,|v|v.windows(2).any(|w|
            (w[0].format,w[0].bytes,w[0].rate,w[0].channels)!=(w[1].format,w[1].bytes,w[1].rate,w[1].channels)));
        for (i,src) in parts.iter().enumerate(){
            let dst=format!("data/padded{i}.wav");
            if normalize {
                let mut c=ff();c.arg("-i").arg(src).args(["-map","0:a:0","-c:a","pcm_f32le"]);
                if let Ok(v)=&layouts {
                    c.arg("-ar").arg(v[0].rate.to_string()).arg("-ac").arg(v[0].channels.to_string());
                }
                execute(c.arg(&dst))?;
            } else {fs::copy(src,&dst)?;}
            soften_join_edges(Path::new(&dst),i>0,i+1<parts.len())?;
            prepared[i]=dst;
        }
        // Legacy queued jobs may still have a user-selected pause. Keep it
        // exactly as requested, after the softened endpoint.
        if pause>0.0 {
            for i in 0..parts.len()-1 {
                let dst=format!("data/padded{}.wav",parts.len()+i);
                let codec=match wave_layout(Path::new(&prepared[i]))? {
                    WaveLayout{format:1,bytes:1,..}=>"pcm_u8",
                    WaveLayout{format:1,bytes:2,..}=>"pcm_s16le",
                    WaveLayout{format:1,bytes:3,..}=>"pcm_s24le",
                    WaveLayout{format:1,bytes:4,..}=>"pcm_s32le",
                    WaveLayout{format:3,bytes:4,..}=>"pcm_f32le",
                    _=>"pcm_f64le",
                };
                execute(ff().arg("-i").arg(&prepared[i]).arg("-af").arg(format!("apad=pad_dur={pause}")).arg("-c:a").arg(codec).arg(&dst))?;
                prepared[i]=dst;
            }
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
    let ins = stored_instructions(c, &profiles()[strv(c, "model")]);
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
    let p=&profiles()[strv(c,"model")];
    let tts=p["tts_only"]==true || engine::zonos_auto(c,p);
    let design=!tts && c["design"]==true;
    fs::write(dest.with_extension("json"),json!({"seed":c["seed"],"instructions":ins,"text":text,"seconds":elapsed,"model":c["model"],"design":design,"tts_only":tts,"mode":if tts{"tts"}else if design{"design"}else{"clone"},"speaker_id":c["speaker_id"]}).to_string())?;
    waveform_precompute(&dest);
    for s in parts.iter().chain(prepared.iter()) {
        let _ = fs::remove_file(s);
    }
    Ok(file)
}
// Export a copy to a user-selected folder. create_new is atomic, so an
// existing file (including a concurrent export) can never be overwritten.
fn save_audio_copy(source:&Path, folder:&Path)->Result<String>{
    use std::os::windows::fs::MetadataExt;
    let meta=fs::symlink_metadata(source)?;
    ensure!(meta.is_file() && meta.file_attributes()&0x400==0,"Invalid WAV file");
    ensure!(folder.is_absolute() && folder.is_dir(),"Select an existing save folder");
    let folder=folder.canonicalize()?;
    let basename=source.file_name().and_then(|v|v.to_str()).context("Invalid WAV name")?;
    let stem=source.file_stem().and_then(|v|v.to_str()).context("Invalid WAV name")?;
    for n in 0..10_000 {
        let name=if n==0 { basename.to_owned() } else { format!("{stem} ({n}).wav") };
        let dest=folder.join(&name);
        let mut output=match fs::OpenOptions::new().write(true).create_new(true).open(&dest){
            Ok(file)=>file,
            Err(e) if e.kind()==std::io::ErrorKind::AlreadyExists=>continue,
            Err(e)=>return Err(e.into()),
        };
        let result=(||->Result<()>{
            let mut input=fs::File::open(source)?;
            std::io::copy(&mut input,&mut output)?;
            output.sync_all()?;
            Ok(())
        })();
        drop(output);
        if let Err(e)=result {let _=fs::remove_file(&dest);return Err(e);}
        return Ok(name);
    }
    bail!("Too many files with the same name in the save folder")
}
fn choose_save_folder(c:&Value)->Value{
    let mut dialog=rfd::FileDialog::new();
    let initial=Path::new(strv(c,"folder"));
    if initial.is_absolute()&&initial.is_dir(){dialog=dialog.set_directory(initial);}
    let folder=dialog.pick_folder().map(|p|p.to_string_lossy().into_owned()).unwrap_or_default();
    json!({"event":"saveFolder","folder":folder})
}
pub fn action(c: &Value, picked: Option<&Path>) -> Result<Value> {
    if c["op"] == "chooseSaveFolder" {return Ok(choose_save_folder(c));}
    let file = strv(c, "file");
    if c["op"] == "removeAll" {
        for f in list("exports") {
            let path = safe("exports", strv(&f, "file"))?;
            if path.with_extension("json").exists() && f["model"].is_string() {
                fs::remove_file(&path)?;
                waveform_remove(&path);
                stream_forget(&path);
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
        if op == "import" && !strv(c, "text").is_empty() {
            meta["text"] = c["text"].clone()
        }
        if op == "create" {
            ensure!(meta["design"] == true && meta["tts_only"] != true, "Voice design only");
            ensure!(!strv(&meta, "text").trim().is_empty(), "Reference transcript required");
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
            "waveform" if dir=="exports" => {
                let res=(||->Result<Value>{
                    let key=wave_identity(&path)?;
                    if c["knownKey"].as_str()==Some(key.as_str()){
                        return Ok(json!({"key":key,"unchanged":true}));
                    }
                    waveform_cached(&path,&waveform_folder()?)
                })().unwrap_or(Value::Null);
                return Ok(json!({"event":"waveform","file":file,"token":c["token"],"wave":res}));
            }
            "play" => {
                if dir=="exports" && c["stream"]==true {
                    if let Ok(url)=stream_register(&path) {
                        return Ok(json!({"event":"audio","token":c["token"],"profile":false,"url":url}));
                    }
                }
                let bytes = fs::read(path)?;
                return Ok(
                    json!({"event":"audio","token":c["token"],"profile":c["profile"],"data":B64.encode(bytes)}),
                );
            }
            "remove" => {
                fs::remove_file(&path)?;
                if dir=="exports"{waveform_remove(&path);stream_forget(&path);}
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
                let folder=strv(c,"folder");
                ensure!(!folder.is_empty(),"Select a save folder first");
                let saved=save_audio_copy(&path,Path::new(folder))?;
                return Ok(json!({"event":"savedAudio","file":saved,"folder":folder}));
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

#[cfg(test)]
mod join_tests {
    use super::*;
    fn fixture(path:&Path,rate:u32,frames:usize,value:i16){
        let channels=2u16;let data_len=(frames*4) as u32;
        let mut b=Vec::new();b.extend(b"RIFF");b.extend((36+data_len).to_le_bytes());b.extend(b"WAVEfmt ");
        b.extend(16u32.to_le_bytes());b.extend(1u16.to_le_bytes());b.extend(channels.to_le_bytes());
        b.extend(rate.to_le_bytes());b.extend((rate*4).to_le_bytes());b.extend(4u16.to_le_bytes());b.extend(16u16.to_le_bytes());
        b.extend(b"data");b.extend(data_len.to_le_bytes());
        for _ in 0..frames {b.extend(value.to_le_bytes());b.extend(value.to_le_bytes());}
        fs::write(path,b).unwrap();
    }
    fn samples(path:&Path)->Vec<i16>{let b=fs::read(path).unwrap();b[44..].chunks_exact(2).map(|x|i16::from_le_bytes(x.try_into().unwrap())).collect()}
    #[test]
    fn join_declick_preserves_duration_channels_and_unaffected_samples(){
        let d=std::env::temp_dir().join(format!("voice-ai-join-fixture-{}-{}",std::process::id(),chrono::Utc::now().timestamp_nanos_opt().unwrap()));
        fs::create_dir(&d).unwrap();let a=d.join("a.wav");let b=d.join("b.wav");
        fixture(&a,24000,2400,16000);fixture(&b,24000,2400,-16000);
        let before_a=fs::read(&a).unwrap();let before_b=fs::read(&b).unwrap();
        soften_join_edges(&a,false,true).unwrap();soften_join_edges(&b,true,false).unwrap();
        let aa=samples(&a);let bb=samples(&b);
        assert_eq!(aa.len(),4800);assert_eq!(bb.len(),4800);
        assert_eq!(&aa[4798..],[0,0]);assert_eq!(&bb[..2],[0,0]);
        assert!(aa[..4560].iter().all(|&v|v==16000));assert!(bb[240..].iter().all(|&v|v== -16000));
        assert!(aa.chunks_exact(2).all(|x|x[0]==x[1]));assert!(bb.chunks_exact(2).all(|x|x[0]==x[1]));
        assert_eq!(wave_layout(&a).unwrap().frames,2400);assert_eq!(wave_layout(&b).unwrap().frames,2400);
        assert_eq!(&fs::read(&a).unwrap()[..44],&before_a[..44]);assert_eq!(&fs::read(&b).unwrap()[..44],&before_b[..44]);
        let max_jump=aa.chunks_exact(2).map(|x|x[0] as i32).chain(bb.chunks_exact(2).map(|x|x[0] as i32)).collect::<Vec<_>>().windows(2).map(|w|(w[0]-w[1]).abs()).max().unwrap();
        assert!(max_jump<350,"Unexpected boundary discontinuity {max_jump}");
        // Verify the actual FFmpeg concat path retains duration and silence at the seam.
        let list=d.join("parts.txt");let joined=d.join("joined.wav");
        fs::write(&list,"file 'a.wav'\nfile 'b.wav'\n".replace("\\n","\n")).unwrap();
        execute(ff().args(["-f","concat","-i"]).arg(&list).args(["-c:a","pcm_s16le"]).arg(&joined)).unwrap();
        let layout=wave_layout(&joined).unwrap();assert_eq!((layout.frames,layout.rate,layout.channels),(4800,24000,2));
        let bytes=fs::read(&joined).unwrap();let seam=layout.data as usize+2400*layout.align;
        assert_eq!(&bytes[seam-4..seam+4],&[0;8]);
        assert!(d.canonicalize().unwrap().starts_with(std::env::temp_dir().canonicalize().unwrap()));fs::remove_dir_all(d).unwrap();
    }
    #[test]
    fn short_join_and_pcm_float_edges_are_safe(){
        let mut v=(-0.75f32).to_le_bytes(); scale_sample(&mut v,3,0.0);assert_eq!(f32::from_le_bytes(v),0.0);
        let mut x=[0,0,128];scale_sample(&mut x,1,0.5);assert_eq!(x,[0,0,192]);
        let mut u=[255];scale_sample(&mut u,1,0.0);assert_eq!(u,[128]);
    }
}
#[cfg(test)]
mod instruction_tests {
    use super::*;
    #[test]
    fn only_compatible_models_store_instructions(){
        let c=json!({"instructions":"Speak calmly"});
        let mut supported=0;
        for (name,p) in profiles().as_object().unwrap(){
            if p["tts_only"]==true {
                if p["instructions"]==true {
                    assert_eq!(stored_instructions(&c,p),"Speak calmly", "{name}");
                    supported+=1;
                } else {assert_eq!(stored_instructions(&c,p),"", "{name}");}
            }
        }
        assert_eq!(supported,5); // M5 CustomVoice instructions rejected in real quality tests.
        assert_eq!(stored_instructions(&c,&json!({"instructions":false})),"");
    }
}
#[cfg(test)]
mod save_tests {
    use super::*;
    #[test]
    fn save_audio_copy_preserves_existing_files_and_original(){
        let root=std::env::temp_dir().join(format!("voice-ai-save-fixture-{}-{}",std::process::id(),chrono::Utc::now().timestamp_nanos_opt().unwrap()));
        fs::create_dir(&root).unwrap();let dst=root.join("destination");fs::create_dir(&dst).unwrap();
        let src=root.join("sample.wav");fs::write(&src,b"original WAV").unwrap();
        fs::write(dst.join("sample.wav"),b"existing WAV").unwrap();
        assert_eq!(save_audio_copy(&src,&dst).unwrap(),"sample (1).wav");
        assert_eq!(save_audio_copy(&src,&dst).unwrap(),"sample (2).wav");
        assert_eq!(fs::read(dst.join("sample.wav")).unwrap(),b"existing WAV");
        assert_eq!(fs::read(dst.join("sample (1).wav")).unwrap(),b"original WAV");
        assert_eq!(fs::read(dst.join("sample (2).wav")).unwrap(),b"original WAV");
        assert_eq!(fs::read(&src).unwrap(),b"original WAV");
        assert!(save_audio_copy(&src,&root.join("missing")).is_err());
        assert!(!root.join("missing").exists());
        assert!(root.canonicalize().unwrap().starts_with(std::env::temp_dir().canonicalize().unwrap()));
        fs::remove_dir_all(root).unwrap();
    }
}

#[cfg(test)]
mod waveform_cache_tests{
    use super::*;
    struct Fixture(PathBuf);
    impl Fixture{
        fn new()->Self{
            let p=std::env::temp_dir().join(format!("voice-ai-waveform-{}-{}",std::process::id(),WAVE_SERIAL.fetch_add(1,Ordering::Relaxed)));
            fs::create_dir(&p).unwrap();Self(p)
        }
    }
    impl Drop for Fixture{fn drop(&mut self){let _=fs::remove_dir_all(&self.0);}}
    fn wav(path:&Path,format:u16,bits:u16,channels:u16,rate:u32,samples:&[u8]){
        let align=channels*(bits/8);
        assert_eq!(samples.len()%align as usize,0);
        let pad=samples.len()%2;
        let mut b=Vec::new();
        b.extend(b"RIFF");b.extend(&(36+samples.len() as u32+pad as u32).to_le_bytes());
        b.extend(b"WAVEfmt ");b.extend(&16u32.to_le_bytes());b.extend(&format.to_le_bytes());
        b.extend(&channels.to_le_bytes());b.extend(&rate.to_le_bytes());b.extend(&(rate*align as u32).to_le_bytes());
        b.extend(&align.to_le_bytes());b.extend(&bits.to_le_bytes());b.extend(b"data");
        b.extend(&(samples.len() as u32).to_le_bytes());b.extend(samples);if pad!=0{b.push(0);}
        fs::write(path,b).unwrap();
    }
    #[test]
    fn peaks_formats_channels_and_bounded_memory(){
        let f=Fixture::new();let p=f.0.join("test.wav");
        let cases=vec![
            (1,8,vec![128,0,255]),
            (1,16,[0i16,-32768,32767].into_iter().flat_map(i16::to_le_bytes).collect()),
            (1,24,vec![0,0,0,0,0,128,255,255,127]),
            (1,32,[0i32,i32::MIN,i32::MAX].into_iter().flat_map(i32::to_le_bytes).collect()),
            (3,32,[0f32,-1.0,1.2].into_iter().flat_map(f32::to_le_bytes).collect()),
            (3,64,[0f64,-1.0,1.2].into_iter().flat_map(f64::to_le_bytes).collect()),
        ];
        for(format,bits,data)in cases{
            wav(&p,format,bits,1,1000,&data);
            let v=waveform_scan(&p,&wave_identity(&p).unwrap()).unwrap();
            assert_eq!(v["duration"].as_f64().unwrap(),0.003);
            assert_eq!(v["peaks"][0],0);
            assert_eq!(v["peaks"][1],4095,"format {format} bits {bits}");
            assert!(v["peaks"][2].as_u64().unwrap()>4000);
        }
        let samples=[0i16,16384,0,-32768].into_iter().flat_map(i16::to_le_bytes).collect::<Vec<_>>();
        wav(&p,1,16,2,1000,&samples);
        let v=waveform_scan(&p,&wave_identity(&p).unwrap()).unwrap();
        assert_eq!(v["channels"],2);assert_eq!(v["peaks"],json!([2048,4095]));
        // Non-finite floating-point samples are treated safely, never serialized as NaN.
        let samples=[f32::NAN,f32::INFINITY,0.5].into_iter().flat_map(f32::to_le_bytes).collect::<Vec<_>>();
        wav(&p,3,32,1,1000,&samples);
        assert_eq!(waveform_scan(&p,&wave_identity(&p).unwrap()).unwrap()["peaks"],json!([0,0,2048]));
        let long=vec![0u8;48000*2*2*10];
        wav(&p,1,16,2,48000,&long);
        let v=waveform_scan(&p,&wave_identity(&p).unwrap()).unwrap();
        assert_eq!(v["duration"],10.0);assert_eq!(v["peaks"].as_array().unwrap().len(),WAVE_BINS);
        assert!((serde_json::to_vec(&v).unwrap().len() as u64)<WAVE_CACHE_BYTES);
    }
    #[test]
    fn persistent_reuse_corruption_identity_and_metadata_preservation(){
        let f=Fixture::new();let root=f.0.join("cache");let wav_path=f.0.join("sample.wav");
        let sidecar=f.0.join("sample.json");
        fs::write(&sidecar,b"{\"text\":\"keep\",\"model\":\"fixture\"}").unwrap();
        wav(&wav_path,1,16,1,1000,&[0,0,0,128]);
        let first=waveform_cached(&wav_path,&root).unwrap();
        let cache=waveform_cache_file(&root,&wav_path);
        assert!(cache.is_file());
        // An intentionally valid marker proves a hit uses the persisted cache,
        // not a second decode. The cache has no process-memory dependency.
        let mut marker=first.clone();marker["peaks"]=json!([111,222]);
        waveform_write_cache(&cache,&marker).unwrap();
        assert_eq!(waveform_cached(&wav_path,&root).unwrap(),marker);
        fs::write(&cache,b"corrupt").unwrap();
        assert_eq!(waveform_cached(&wav_path,&root).unwrap(),first);
        fs::write(&cache,vec![b' ';WAVE_CACHE_BYTES as usize+1]).unwrap();
        assert_eq!(waveform_cached(&wav_path,&root).unwrap(),first);
        wav(&wav_path,1,16,1,1000,&[0,0,0,0,0,128]);
        let changed=waveform_cached(&wav_path,&root).unwrap();
        assert_ne!(changed["key"],first["key"]);assert_eq!(changed["peaks"],json!([0,0,4095]));
        waveform_remove_in(&wav_path,&root);
        assert!(!cache.exists());assert!(wav_path.is_file());
        assert_eq!(fs::read(&sidecar).unwrap(),b"{\"text\":\"keep\",\"model\":\"fixture\"}");
        // A different WAV's cache and its original metadata are never touched.
        let other=f.0.join("other.wav");fs::copy(&wav_path,&other).unwrap();
        let _=waveform_cached(&other,&root).unwrap();
        waveform_remove_in(&wav_path,&root);
        assert!(waveform_cache_file(&root,&other).is_file());
    }
    #[test]
    fn stream_limits_ranges_identity_and_opaque_paths(){
        use wry::http::Request;
        let f=Fixture::new();let exports=f.0.join("exports");fs::create_dir(&exports).unwrap();
        let p=exports.join("unique-wave-stream-fixture.wav");
        wav(&p,1,16,1,1000,&[0,0,0,128]);
        let url=stream_register_in(&p,&exports).unwrap().replace("http://voiceaudio.localhost","voiceaudio://localhost");
        let req=|uri:&str,range:Option<&str>|{
            let b=Request::builder().uri(uri);
            let b=if let Some(x)=range{b.header("range",x)}else{b};
            stream_response(b.body(Vec::new()).unwrap())
        };
        let bytes=fs::read(&p).unwrap();let len=bytes.len();
        let whole=req(&url,None);assert_eq!(whole.status(),200);assert_eq!(whole.body().as_slice(),bytes.as_slice());
        let partial=req(&url,Some("bytes=10-19"));assert_eq!(partial.status(),206);
        assert_eq!(partial.body(),&bytes[10..20]);assert_eq!(partial.headers()["content-range"].to_str().unwrap(),format!("bytes 10-19/{len}"));
        let suffix=req(&url,Some("bytes=-4"));assert_eq!(suffix.body(),&bytes[len-4..]);
        assert_eq!(req(&url,Some("bytes=10000000-")).status(),416);
        assert_eq!(req(&url,Some("bytes=0-1,3-4")).status(),416);
        assert_eq!(req("voiceaudio://localhost/wav/../outside.wav",None).status(),404);
        assert_eq!(req(&url.replace("localhost","other"),None).status(),404);
        assert_eq!(req(&(url.clone()+"?q=x"),None).status(),404);
        let head=stream_response(Request::builder().method("HEAD").uri(&url).body(Vec::new()).unwrap());
        assert_eq!(head.headers()["content-length"].to_str().unwrap(),len.to_string());assert!(head.body().is_empty());
        let outside=f.0.join("outside.wav");fs::copy(&p,&outside).unwrap();
        assert!(stream_register_in(&outside,&exports).is_err());
        let big=exports.join("unique-wave-large-stream.wav");
        let file=fs::File::create(&big).unwrap();file.set_len(STREAM_CHUNK*2).unwrap();drop(file);
        let big_url=stream_register_in(&big,&exports).unwrap().replace("http://voiceaudio.localhost","voiceaudio://localhost");
        let big_response=req(&big_url,Some("bytes=0-"));assert_eq!(big_response.status(),206);
        assert_eq!(big_response.body().len(),STREAM_CHUNK as usize);
        let big_response=req(&big_url,None);assert_eq!(big_response.body().len(),STREAM_CHUNK as usize);
        wav(&p,1,16,1,1000,&[0,0,0,0,0,128]);
        assert_eq!(req(&url,None).status(),404);
        stream_forget(&big);assert_eq!(req(&big_url,None).status(),404);
    }
}
