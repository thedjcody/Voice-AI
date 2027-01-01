#![windows_subsystem = "windows"]
use anyhow::{Context, Result, bail, ensure};
use base64::{Engine as _, engine::general_purpose::STANDARD as B64};
use serde_json::{Value, json};
use std::{
    fs,
    os::windows::process::CommandExt,
    path::{Path, PathBuf},
    process::Command,
    sync::{
        Arc, LazyLock, Mutex,
        atomic::{AtomicBool, AtomicUsize, Ordering},
    },
    thread,
};
use tao::{
    event::{Event, WindowEvent},
    event_loop::{ControlFlow, EventLoopBuilder},
    platform::windows::IconExtWindows,
    window::{Icon, WindowBuilder},
};
mod runtime;
mod updater;
use runtime::*;
mod audio;
mod recording;
mod documents;
mod download;
mod engine;
fn hidden(path: impl AsRef<std::ffi::OsStr>) -> Command {
    let mut c = Command::new(path);
    c.creation_flags(0x08000000);
    c
}
fn strv<'a>(v: &'a Value, k: &str) -> &'a str {
    v[k].as_str().unwrap_or("")
}
fn read(p: impl AsRef<Path>) -> Result<Value> {
    Ok(serde_json::from_slice(&fs::read(p)?)?)
}
fn catalog() -> &'static Value {
    static C: LazyLock<Value> =
        LazyLock::new(|| serde_json::from_str(include_str!("../assets/models.json")).unwrap());
    &C
}
fn profiles() -> &'static Value {
    static P: LazyLock<Value> =
        LazyLock::new(|| serde_json::from_str(include_str!("../assets/profiles.json")).unwrap());
    &P
}
fn library() -> Value {
    json!({"event":"library","voices":audio::list("profiles"),"files":audio::list("exports")})
}
fn locale(code: &str) -> Value {
    let name = if code.chars().all(|c| c.is_ascii_alphabetic()) {
        code
    } else {
        "en"
    };
    read(resource(&format!("assets/languages/{name}.json")))
        .unwrap_or_else(|_| read(resource("assets/languages/en.json")).unwrap_or(json!({})))
}
fn init() -> Result<()> {
    for dir in ["profiles", "models", "data", "exports"] {
        fs::create_dir_all(dir)?
    }
    if !Path::new("data/defaults").exists() {
        for f in ["Woman.wav", "Man.wav"] {
            let t = Path::new("profiles").join(f);
            if !t.exists() && resource("assets/defaults").join(f).is_file() {
                fs::copy(resource("assets/defaults").join(f), t)?;
            }
        }
        if ["Woman.wav", "Man.wav"]
            .iter()
            .all(|f| Path::new("profiles").join(f).is_file())
        {
            fs::write("data/defaults", "1")?;
        }
    }
    Ok(())
}
fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.first().is_some_and(|a| matches!(a.as_str(), "--update-bootstrap" | "--apply-update" | "--restart-after-update" | "--cleanup-after-update")) {
        if let Err(e) = updater::helper(&args) {
            rfd::MessageDialog::new().set_title("Voice AI").set_description(format!("{e:#}")).show();
        }
        return;
    }
    let _instance_guard=match acquire_instance("Local\\VoiceAI.Rust.SingleInstance") {
        Ok(Some(guard)) if !legacy_installed_busy()=>guard,
        Ok(_)=>{show_duplicate_instance();return;},
        Err(e)=>{rfd::MessageDialog::new().set_title("Voice AI Rust").set_description(e.to_string()).show();return;}
    };
    updater::cleanup_after_start(&args);
    if let Err(e) = app() {
        let _ = fs::write("voice-ai-error.log", format!("{e:#}"));
        rfd::MessageDialog::new()
            .set_title("Voice AI")
            .set_description(e.to_string())
            .show();
    }
}
fn show_duplicate_instance(){
    let key="Voice AI Rust ya está abierto.";
    let text=(||->Result<String>{
        let exe=std::env::current_exe()?;
        let root=exe.parent().context("Missing application folder")?;
        let home=if root.join("installed.flag").is_file() {
            PathBuf::from(std::env::var_os("LOCALAPPDATA").context("LOCALAPPDATA")?).join("Voice AI Rust")
        }else{root.to_owned()};
        let settings=read(home.join("data/settings.json")).unwrap_or(json!({}));
        let lang=settings["locale"].as_str().filter(|s|s.len()<=8&&s.chars().all(|c|c.is_ascii_alphabetic())).unwrap_or("en");
        let dict=read(root.join("assets/languages").join(format!("{lang}.json")))?;
        Ok(dict["strings"][key].as_str().unwrap_or("Voice AI Rust is already open.").to_owned())
    })().unwrap_or_else(|_|"Voice AI Rust is already open.".to_owned());
    rfd::MessageDialog::new().set_title("Voice AI Rust").set_description(text)
        .set_level(rfd::MessageLevel::Error).show();
}
fn app() -> Result<()> {
    let exe = std::env::current_exe()?;
    let root = exe
        .ancestors()
        .skip(1)
        .take(3)
        .find(|p| p.join("assets/languages/en.json").exists())
        .context("Missing assets")?;
    let (lock, instance) = workspace(root)?;
    init()?;
    let log = Path::new("data/server.log");
    if !log.is_symlink() {
        fs::File::create(log)?;
    }
    download::cleanup();
    let server = Arc::new(engine::Server::new());
    let cancel = Arc::new(AtomicBool::new(false));
    let dl = Arc::new(AtomicBool::new(false));
    let discard_dl = Arc::new(AtomicBool::new(false));
    if std::env::args().any(|a| a == "--smoke") {
        let c = read("data/smoke.json")?;
        let res = server.run(&c, &cancel, |v| {
            fs::write("data/result.json", v.to_string()).unwrap()
        });
        server.stop();
        fs::write("data/smoke.log", format!("{res:?}"))?;
        return Ok(());
    }
    let events = EventLoopBuilder::<Value>::with_user_event().build();
    let proxy = events.create_proxy();

    let win = WindowBuilder::new()
        .with_title("Voice AI · Rust")
        .with_window_icon(Icon::from_path(resource("assets/voice_ai.ico"), None).ok())
        .with_min_inner_size(tao::dpi::LogicalSize::new(760., 440.))
        .with_maximized(true)
        .build(&events)?;
    let s = server.clone();
    let mut ctx = wry::WebContext::new(Some(std::env::current_dir()?.join("data/webview")));
    let html = include_str!("index.html")
        .replace(
            "/*STYLE*/",
            concat!(include_str!("style.css"), include_str!("motion.css")),
        )
        .replace("/*SCRIPT*/", include_str!("ui.js"));
    let picked = Arc::new(Mutex::new(None::<(u64, PathBuf)>));
    let recording = Arc::new(Mutex::new(recording::Controller::new(shared("data/recording-cache"))));
    let recording_for_close = recording.clone();
    // Only the native drop handler owns file paths. JavaScript receives an
    // opaque token and coordinates and authorizes a drop on the text field.
    let document_drop=Arc::new(Mutex::new(None::<(usize,Vec<PathBuf>)>));
    let drop_slot=document_drop.clone();
    let drop_proxy=proxy.clone();
    let drop_serial=AtomicUsize::new(0);
    let document_work=Arc::new(AtomicBool::new(false));
    let update_root = root.to_path_buf();
    let updater = Arc::new(updater::Updater::default());
    let active_work = Arc::new(AtomicUsize::new(0));
    let handler = move |msg: wry::http::Request<String>| {
        let Ok(c) = serde_json::from_str::<Value>(msg.body()) else {
            return;
        };
        let op = strv(&c, "op").to_owned();
        let proxy = proxy.clone();
        let s = s.clone();
        let updater = updater.clone();
        let update_root = update_root.clone();
        let active_work = active_work.clone();
        let cancel = cancel.clone();
        let dl = dl.clone();
        let discard_dl = discard_dl.clone();
        if op == "stop" {
            cancel.store(true, Ordering::SeqCst);
            s.stop();
            return;
        }
        if op == "cancelDownload" || op == "pauseDownload" {
            if op == "cancelDownload" {
                discard_dl.store(true, Ordering::SeqCst);
                let _=download::mark_cancelled(strv(&c,"model"));
            }
            dl.store(true, Ordering::SeqCst);
            return;
        }
        if op == "discardDownload" {let _=download::mark_cancelled(strv(&c,"model"));}
        if op == "download" {
            discard_dl.store(false, Ordering::SeqCst);
            dl.store(false, Ordering::SeqCst)
        }
        if op == "start" || op == "run" {
            cancel.store(false, Ordering::SeqCst)
        }
        if op == "discard" {
            if let Some(id) = c["job"].as_u64() {
                let dir = PathBuf::from(format!("data/job-{id}"));
                if !dir.is_symlink()
                    && let Ok(items) = fs::read_dir(&dir)
                {
                    for e in items.flatten() {
                        if e.file_name()
                            .to_string_lossy()
                            .strip_prefix("part")
                            .and_then(|s| s.strip_suffix(".wav"))
                            .and_then(|n| n.parse::<usize>().ok())
                            .is_some()
                        {
                            let _ = fs::remove_file(e.path());
                        }
                    }
                    let _ = fs::remove_dir(dir);
                }
            }
            return;
        }
        if op == "jobs" {
            let _ = fs::write("data/jobs.json", c["value"].to_string());
            return;
        }
        if op == "settings" {
            let _ = fs::write("data/settings.json", c["value"].to_string());
            return;
        }
        let picked = picked.clone();
        let recording = recording.clone();
        let document_drop=document_drop.clone();
        let document_work=document_work.clone();
        if op=="discardDocumentDrop" {
            let mut slot=document_drop.lock().unwrap();
            if slot.as_ref().is_some_and(|(id,_)|Some(*id as u64)==c["token"].as_u64()){slot.take();}
            return;
        }
        let counts_as_work = matches!(op.as_str(), "start" | "run" | "download" | "discardDownload" | "importDocument" | "importDocumentDrop");
        if counts_as_work { active_work.fetch_add(1, Ordering::SeqCst); }
        thread::spawn(move || {
            let send = |v: Value| {
                let _ = proxy.send_event(v);
            };
            let res = (|| -> Result<()> {
                match op.as_str() {
                    "init" => {
                        let mut langs = json!({});
                        for e in fs::read_dir(resource("assets/languages"))?.flatten() {
                            let p = e.path();
                            if let Some(code) = p.file_stem().and_then(|s| s.to_str()) {
                                if let Ok(v) = read(&p) {
                                    langs[code] = v["name"].clone()
                                }
                            }
                        }
                        let settings = read("data/settings.json")
                            .or_else(|_| read(shared("data/settings.json")))
                            .unwrap_or(json!({}));
                        let lang = settings["locale"].as_str().unwrap_or(strv(&c, "locale"));
                        let lang = if langs[lang].is_null() { "en" } else { lang };
                        send(
                            json!({"event":"init","appVersion":env!("CARGO_PKG_VERSION"),"releaseNotes":updater::release_notes(lang),"development":update_root.join("Cargo.toml").is_file(),"aboutQr":B64.encode(include_bytes!("../assets/buy-me-a-coffee.png")),"supportPending":support("peek"),"instance":instance,"cpu":cpu_count(),"missing":dependencies(),"catalog":catalog(),"profiles":profiles(),"installed":download::inventory(),"partial":download::paused_downloads(),"gpu":engine::gpu(),"settings":settings,"jobs":read("data/jobs.json").unwrap_or(json!([])),"locale":lang,"langs":langs,"dict":locale(lang),"english":locale("en")["strings"],"englishTips":locale("en")["tips"],"library":library(),"notification":B64.encode(fs::read(resource("assets/defaults/notification.wav")).unwrap_or_default())}),
                        );
                    }
                    "language" => {
                        send(json!({"event":"language","dict":locale(strv(&c,"locale"))}))
                    }
                    "start" | "run" => s.run(&c, &cancel, send)?,
                    "discardDownload" => download::discard(strv(&c, "model"))?,
                    "download" => {
                        let name = strv(&c, "model");
                        // Multiple HTTP lanes report concurrently. Coalesce event
                        // bursts to keep the webview responsive to cancellation.
                        let last_report=Mutex::new(std::time::Instant::now()-std::time::Duration::from_millis(150));
                        let result = download::install(name, &dl, |done, total| {
                            if dl.load(Ordering::Relaxed){return}
                            if let Ok(mut last)=last_report.lock(){
                                if done>=total || last.elapsed()>=std::time::Duration::from_millis(100){
                                    *last=std::time::Instant::now();
                                    send(json!({"event":"bytes","model":name,"done":done,"total":total}))
                                }
                            }
                        });
                        if discard_dl.load(Ordering::SeqCst) {
                            download::discard(name)?;
                        } else {
                            result?
                        }
                    }
                    "uninstall" => download::remove(strv(&c, "model"))?,
                    "link" => link(&c)?,
                    "coffee" => open::that("https://buymeacoffee.com/alcas20acr")?,
                    "updateCheck" => {
                        let mut v=updater.check().unwrap_or_else(|_|json!({"status":"error"}));
                        v["event"]=json!("updateCheck");
                        v["manual"]=c["manual"].clone();
                        send(v);
                    }
                    "updateDownload" => match updater.download(&send) {
                        Ok(v)=>send(json!({"event":"updateReady","version":v["version"],"size":v["size"]})),
                        Err(_)=>send(json!({"event":"updateError","stage":"download"})),
                    },
                    "updatePage" => open::that("https://github.com/thedjcody/Voice-AI/releases/latest")?,
                    "updateInstall" => {
                        if update_root.join("Cargo.toml").is_file() {
                            send(json!({"event":"updateError","stage":"development"}));
                        } else if instance!=1 || active_work.load(Ordering::SeqCst)!=0 || recording.lock().unwrap().busy() ||
                            read("data/jobs.json").ok().and_then(|v|v.as_array().map(|a|!a.is_empty())).unwrap_or(false) ||
                            !updater::other_instances_idle() {
                            send(json!({"event":"updateError","stage":"busy"}));
                        } else if updater.launch(&update_root).is_ok() { send(json!({"event":"exit"})); }
                        else { send(json!({"event":"updateError","stage":"install"})); }
                    }
                    "supportClaim" => send(json!({"event":"support","show":support("claim")})),
                    "seeds" => send(seeds(&c)?),
                    "copy" => clipboard_win::set_clipboard_string(strv(&c, "value"))
                        .map_err(|e| anyhow::anyhow!("{e}"))?,
                    "paste" => send(
                        json!({"event":"paste","value":clipboard_win::get_clipboard_string().unwrap_or_default()}),
                    ),
                    "exit" | "log" | "tail" => send(json!({"event":op})),
                    "folder" => {
                        hidden("explorer.exe")
                            .arg(std::env::current_dir()?.join("exports"))
                            .spawn()?;
                    }
                    "list" => send(library()),
                    "previewSource" => {
                        let form = c["form"].as_u64().unwrap_or(0);
                        let sample = c["recordingAttempt"].as_u64().map(|attempt|
                            recording.lock().unwrap().sample(form,attempt).map_err(|s|anyhow::anyhow!(s))).transpose()?;
                        let path = if let Some(ref sample) = sample {
                            sample.path().to_owned()
                        } else if c["external"] == true {
                            picked.lock().unwrap().as_ref().filter(|(id,_)| *id==form).map(|(_,p)|p.clone()).context("Choose file")?
                        } else {
                            audio::safe("exports", strv(&c, "file"))?
                        };
                        let result = audio::preview(&path);
                        send(match result {
                            Ok(data) => {
                                json!({"event":"sourceAudio","token":c["token"],"data":data})
                            }
                            Err(e) => {
                                json!({"event":"sourceAudio","token":c["token"],"error":e.to_string()})
                            }
                        });
                    }
                    "importDocument" | "importDocumentDrop" => {
                        if document_work.swap(true,Ordering::SeqCst){
                            send(json!({"event":"documentImport","cancelled":true}));
                        }else{
                            let result=std::panic::catch_unwind(std::panic::AssertUnwindSafe(||->Result<Option<String>>{
                                let path=if op=="importDocument"{
                                    rfd::FileDialog::new().add_filter("PDF / EPUB / DOC / DOCX / TXT / HTML / MD / CSV",documents::EXTENSIONS).pick_file()
                                }else{
                                    let mut slot=document_drop.lock().unwrap();
                                    ensure!(slot.as_ref().is_some_and(|(id,_)|Some(*id as u64)==c["token"].as_u64()),"Expired document drop");
                                    let (_,paths)=slot.take().unwrap();
                                    ensure!(paths.len()==1,"Choose one document");
                                    paths.into_iter().next()
                                };
                                path.map(|path|documents::extract(&path)).transpose()
                            }));
                            document_work.store(false,Ordering::SeqCst);
                            send(match result{
                                Ok(Ok(Some(text)))=>json!({"event":"documentImport","text":text}),
                                Ok(Ok(None))=>json!({"event":"documentImport","cancelled":true}),
                                Ok(Err(e))=>{
                                    let msg=e.to_string();
                                    // Never expose paths, parser internals or imported contents in error logs.
                                    let reason=if msg.starts_with("No readable text"){"empty"}else{"failed"};
                                    json!({"event":"documentImport","error":reason})
                                },
                                Err(_)=>json!({"event":"documentImport","error":"failed"}),
                            });
                        }
                    }
                    "recordStart" | "recordStop" | "recordCancel" | "recordClose" => {
                        let form = c["form"].as_u64().unwrap_or(0);
                        let attempt = c["attempt"].as_u64().unwrap_or(0);
                        let mut rec = recording.lock().unwrap();
                        let status = match op.as_str() {
                            "recordStart" => if rec.start(form, attempt).is_ok() { "started" } else { "failed" },
                            "recordStop" => if rec.stop(form, attempt).is_ok() { "saved" } else { "failed" },
                            "recordCancel" => { rec.cancel(form, attempt); "cancelled" },
                            _ => { rec.close(form); "closed" },
                        };
                        if status != "closed" {
                            // Native driver internals and local paths are never sent to the UI.
                            send(json!({"event":"recording","form":form,"attempt":attempt,"status":status}));
                        } else {
                            let mut slot = picked.lock().unwrap();
                            if slot.as_ref().is_some_and(|(id,_)| *id == form) { *slot = None; }
                        }
                    }
                    "pickVoice" => {
                        let path = rfd::FileDialog::new()
                            .add_filter("Audio", &["wav", "mp3", "flac", "m4a", "ogg"])
                            .pick_file();
                        if let Some(path) = path {
                            let name = path
                                .file_name()
                                .unwrap_or_default()
                                .to_string_lossy()
                                .to_string();
                            let meta = if path
                                .extension()
                                .is_some_and(|s| s.eq_ignore_ascii_case("wav"))
                            {
                                audio::info(&path)
                            } else {
                                Value::Null
                            };
                            let form = c["form"].as_u64().unwrap_or(0);
                            if form!=0 {
                                let mut slot = picked.lock().unwrap();
                                if slot.as_ref().is_none_or(|(id,_)| *id <= form) {
                                    *slot = Some((form,path));
                                    send(json!({"event":"picked","form":form,"file":name,"text":meta["text"]}));
                                }
                            }
                        }
                    }
                    "create" | "import" => {
                        let form = c["form"].as_u64().unwrap_or(0);
                        let sample = c["recordingAttempt"].as_u64().map(|attempt|
                            recording.lock().unwrap().sample(form,attempt).map_err(|s|anyhow::anyhow!(s))).transpose()?;
                        // Keep the recording alive and serialize profile writes through the existing
                        // picked mutex, so two submissions cannot overwrite the same profile.
                        let slot = picked.lock().unwrap();
                        let path = sample.as_ref().map(|s|s.path()).or_else(||slot.as_ref().filter(|(id,_)| *id==form).map(|(_,p)|p.as_path()));
                        let mut result = audio::action(&c, path)?;
                        result["created"] = c["name"].clone();
                        send(result)
                    }
                    "heartbeat" => send(json!({"event":"health","alive":s.alive()})),
                    "uiError" => {
                        fs::write("data/ui-error.log", c.to_string())?;
                    }
                    "mounted" => {
                        fs::write("data/ui-ready", c.to_string())?;
                    }
                    _ => send(audio::action(&c, None)?),
                }
                Ok(())
            })();
            if let Err(e) = &res {
                engine::log_line(&format!("Error: {e:#}"))
            }
            let support_pending = op == "run" && res.is_ok() && c["design"] != true
                && profiles()[strv(&c, "model")]["voice_ref"] == true
                && support("record");
            if counts_as_work { active_work.fetch_sub(1, Ordering::SeqCst); }
            let error = res.err().map(|e| format!("{e:#}"));
            if matches!(op.as_str(), "run" | "start") {
                send(json!({"event":"done","alive":s.alive(),"error":error,"supportPending":support_pending}))
            } else if matches!(op.as_str(), "download" | "uninstall" | "discardDownload") {
                send(
                    json!({"event":"inventory","op":op,"model":c["model"],"installed":download::inventory(),"error":error}),
                )
            } else if let Some(e) = error {
                send(json!({"event":"error","error":e,"op":op,"file":c["file"]}))
            }
        });
    };
    let view = wry::WebViewBuilder::new_with_web_context(&mut ctx)
        .with_html(html)
        .with_asynchronous_custom_protocol("voiceaudio".into(), |_, request, responder| {
            thread::spawn(move || responder.respond(audio::stream_response(request)));
        })
        .with_navigation_handler({
            let initial = AtomicBool::new(true);
            move |u| {
                u == "about:blank"
                    || (u.starts_with("data:text/html") && initial.swap(false, Ordering::Relaxed))
            }
        })
        .with_new_window_req_handler(|_, _| wry::NewWindowResponse::Deny)
        .with_drag_drop_handler(move |event|{
            if let wry::DragDropEvent::Drop{paths,position:(x,y)}=event{
                let id=drop_serial.fetch_add(1,Ordering::SeqCst)+1;
                *drop_slot.lock().unwrap()=Some((id,paths));
                let _=drop_proxy.send_event(json!({"event":"documentDrop","token":id,"x":x,"y":y}));
            }
            // Prevent WebView2's default file navigation everywhere.
            true
        })
        .with_ipc_handler(handler)
        .build(&win)?;
    let mut pos = 0;
    events.run(move |ev, _target, flow| {
        let _ = (&win, &lock);
        *flow = ControlFlow::Wait;
        match ev {
            Event::WindowEvent {
                event: WindowEvent::CloseRequested,
                ..
            } => {
                recording_for_close.lock().unwrap().close_all();
                server.stop();
                *flow = ControlFlow::Exit
            }
            Event::UserEvent(v) => {
                match strv(&v, "event") {
                    "exit" => {
                        recording_for_close.lock().unwrap().close_all();
                        server.stop();
                        *flow = ControlFlow::Exit;
                        return;
                    }
                    "log" | "tail" => {
                        if v["event"] == "log" {
                            pos = 0;
                        }
                        let text = tail(&mut pos);
                        if !text.is_empty() {
                            let _ =
                                view.evaluate_script(&format!("window.appendLog({})", json!(text)));
                        }
                        return;
                    }
                    _ => {}
                }
                let _ = view.evaluate_script(&format!("window.receive({v})"));
            }
            _ => {}
        }
    })
}

#[cfg(test)]
mod tests;
