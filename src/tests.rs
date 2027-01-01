use super::*;
#[test]
fn single_instance_guard_rejects_second_and_releases(){
    let name=format!("Local\\VoiceAI.Rust.UnitTest.{}",std::process::id());
    let guard=acquire_instance(&name).unwrap().unwrap();
    assert!(acquire_instance(&name).unwrap().is_none());
    drop(guard);
    assert!(acquire_instance(&name).unwrap().is_some());
}
#[test]
fn catalog_consistency() {
    for (name, item) in catalog()["models"].as_object().unwrap() {
        let p = &profiles()[name];
        assert_eq!(p["family"], item["family"], "{name}");
        assert!(
            item["files"]
                .as_array()
                .unwrap()
                .iter()
                .any(|f| strv(f, "path").to_lowercase().ends_with(name))
        );
        assert!(download::folder(name).unwrap().starts_with("models"));
        assert!(p["voice_ref"] == true || p["task"] == "vdes" || (p["tts_only"] == true && p["task"]=="tts"));
    }
}
#[test]
fn model_license_links_use_official_sources() {
    let models = catalog()["models"].as_object().unwrap();
    assert_eq!(models.len(), 140);
    for (name, item) in models {
        let url = runtime::model_license_url(name).unwrap();
        assert_eq!(url, item["license_url"].as_str().unwrap());
        assert!(url.starts_with("https://") && !url.contains("wikipedia"), "{name}");
        if item["license"] == "MIT" {
            assert_eq!(url, "https://opensource.org/license/mit");
        }
        if item["license"] == "Apache-2.0" {
            assert_eq!(url, "https://www.apache.org/licenses/LICENSE-2.0");
        }
    }
    assert_eq!(runtime::model_license_url("index-tts2-f16.gguf").unwrap(),
        "https://huggingface.co/IndexTeam/IndexTTS-2/blob/main/LICENSE.txt");
    assert_eq!(runtime::model_license_url("index-tts2_5-f16.gguf").unwrap(),
        "https://huggingface.co/IndexTeam/IndexTTS-2.5/blob/main/LICENSE");
    assert!(runtime::model_license_url("drama-3-backbone-4bit-experts-q4_k_s.gguf").unwrap().contains("fishaudio/drama-3/blob/78e5ab"));
    assert!(runtime::model_license_url("not-a-model").is_err());
}
#[test]
fn escape() {
    assert!(download::folder("..").is_err());
    for s in ["../a.wav", "C:\\a.wav", "a.wav:ads", "", r"..\a.wav"] {
        assert!(audio::safe("profiles", s).is_err())
    }
}
#[test]
fn chunks() {
    assert_eq!(engine::chunks("a b c", 0), ["a b c"]);
    assert_eq!(engine::chunks("Olá. Hi!", 5), ["Olá.", "Hi!"])
}
#[test]
fn punctuation_split_modes() {
    assert_eq!(engine::split_chunks("Uno. Dos. Tres", "point"), ["Uno.", "Dos.", "Tres"]);
    assert_eq!(engine::split_chunks("Uno. Dos\r\nTres. Cuatro\n\nCinco", "paragraph"),
        ["Uno. Dos", "Tres. Cuatro", "Cinco"]);
    assert_eq!(engine::split_chunks("Uno. Dos\nTres.", "none"), ["Uno. Dos\nTres."]);
    assert_eq!(engine::split_chunks("3.14. Espera... \"Hola.\" Fin", "point"),
        ["3.14.", "Espera...", "\"Hola.\"", "Fin"]);
    assert_eq!(engine::split_chunks("你好。世界。", "point"), ["你好。", "世界。"]);
    assert_eq!(engine::split_chunks("\n\r\n Uno \r\n Dos \n", "paragraph"), ["Uno", "Dos"]);
    assert_eq!(engine::split_chunks("Texto sin punto", "point"), ["Texto sin punto"]);
    assert_eq!(engine::split_chunks("¿Hola? ¡Sí!", "point"), ["¿Hola? ¡Sí!"]);
}
#[test]
fn defaults() {
    for n in ["Woman", "Man"] {
        assert!(
            !strv(
                &audio::info(Path::new(&format!("assets/defaults/{n}.wav"))),
                "text"
            )
            .is_empty()
        )
    }
}
#[test]
fn design() {
    let c = json!({"seed":42,"design":true,"instructions":"warm","language":"en"});
    let p = &profiles()["qwen3-tts-12hz-1.7b-voicedesign-bf16.gguf"];
    let r = engine::request(&c, p, "Hello").unwrap();
    assert_eq!(r["options"]["instruct"], "warm");
    assert!(r["voice_ref"].is_null());
}
#[test]
fn translations() {
    for e in fs::read_dir("assets/languages").unwrap().flatten() {
        let v = read(e.path()).unwrap();
        assert!(v["strings"].is_object());
        assert!(v["languages"].is_object())
    }
}
#[test]
#[ignore]
fn network_download() -> Result<()> {
    let name = "english-2m-f32.gguf";
    if !download::installed(name) {
        download::install(name, &AtomicBool::new(false), |_, _| {})?
    }
    assert!(download::installed(name));
    Ok(())
}
#[test]
#[ignore]
fn design_download() -> Result<()> {
    let name = "omnivoice-q8_0.gguf";
    if !download::installed(name) {
        download::install(name, &AtomicBool::new(false), |d, t| {
            let _ = fs::write("data/download.log", format!("{d}/{t}"));
        })?
    }
    assert!(download::installed(name));
    Ok(())
}

#[test]
fn adaptive_models_share_server_route() {
    let mut count = 0;
    for (name, p) in profiles().as_object().unwrap() {
        if p["adaptive_design"] == true {
            count += 1;
            assert_eq!(engine::server_task(&json!({"design":true,"instructions":"warm"}), p), "tts", "{name}");
            assert_eq!(engine::server_task(&json!({"design":false}), p), if p["family"]=="zonos3_small" {"clon"} else {"tts"}, "{name}");
        }
    }
    assert!(count > 0);
    let design = &profiles()["qwen3-tts-12hz-1.7b-voicedesign-bf16.gguf"];
    assert_eq!(engine::server_task(&json!({"design":true}), design), "vdes");
}
#[test]
fn all_design_requests() -> Result<()> {
    for (name, p) in profiles().as_object().unwrap() {
        if p["task"] == "vdes" || p["adaptive_design"] == true {
            let req = engine::request(
                &json!({"instructions":"warm","design":true,"language":"en","seed":42,"steps":10,"guidance":2.0}),
                p,
                "Hello",
            )?;
            assert!(req["voice_ref"].is_null(), "{name}");
            assert!(!req.to_string().contains("\"\":\"warm\""), "{name}");
            assert!(req.to_string().contains("warm"), "{name}");
        }
    }
    Ok(())
}
#[test]
fn drama_custom_tags() {
    let p = &profiles()["drama-3-backbone-8bit-experts-q2_k.gguf"];
    let req = engine::request(
        &json!({"design":true,"instructions":"[whispers]","seed":123,"temperature":0.9,"top_k":50}),
        p,
        "Hello",
    )
    .unwrap();
    assert_eq!(req["text"], "[whispers] Hello");
    assert!(req["top_k"].is_null())
}
// Isolated fixture because the application backend intentionally uses its workspace cwd.
#[test]
#[ignore]
fn queued_voice_profile_request_matrix() -> Result<()> {
    let original = std::env::current_dir()?;
    let root = std::env::temp_dir().join(format!("voice-ai-queue-qa-{}-{}",std::process::id(),chrono::Utc::now().timestamp_millis()));
    fs::create_dir(&root)?;
    struct Fixture { original: PathBuf, root: PathBuf }
    impl Drop for Fixture {
        fn drop(&mut self) {
            let _ = std::env::set_current_dir(&self.original);
            let _ = fs::remove_dir_all(&self.root);
        }
    }
    let _fixture = Fixture { original: original.clone(), root: root.clone() };
    fs::create_dir(root.join("profiles"))?;
    for name in ["QA A","QA B"] {
        fs::copy(original.join("assets/defaults/Man.wav"),root.join(format!("profiles/{name}.wav")))?;
        fs::write(root.join(format!("profiles/{name}.json")),json!({"text":"QA reference transcript"}).to_string())?;
    }
    std::env::set_current_dir(&root)?;
    let mut tested=0;
    for (name,p) in profiles().as_object().unwrap() {
        if p["voice_ref"]!=true || p["tts_only"]==true { continue }
        tested+=1;
        for voice in ["QA A.wav","QA B.wav"] {
            let job=json!({"model":name,"design":false,"voice":voice,"text":"Test queued speech","seed":42,"steps":10,"guidance":2.0});
            let request=engine::request(&job,p,"Test queued speech")?;
            let routed=if strv(p,"family")=="vibevoice" { &request["options"]["voice_samples"] } else { &request["voice_ref"] };
            if strv(p,"family")=="vibevoice" {
                assert_eq!(request["text"],"Speaker 1: Test queued speech","{name}");
                let multi=engine::request(&job,p,"First line.\n\nSpeaker 1: Second line.")?;
                assert_eq!(multi["text"],"Speaker 1: First line.\nSpeaker 1: Second line.","{name}");
            }
            assert_eq!(PathBuf::from(routed.as_str().expect("reference missing")),root.join("profiles").join(voice),"{name}");
            if strv(p,"family")=="zonos3_small" {
                assert!(request["options"].is_null() || request["options"]["instruction"].is_null());
                let mut instructed=job.clone();instructed["instructions"]=json!("A warm voice");
                let req=engine::request(&instructed,p,"Test queued speech")?;
                assert_eq!(req["options"]["instruction"],"A warm voice");
                assert_eq!(req["voice_ref"],request["voice_ref"]);
            }
            if strv(p,"family")=="miotts" {
                let mut custom=job.clone();
                custom["temperature"]=json!(1.0);custom["top_k"]=json!(50);
                custom["top_p"]=json!(0.95);custom["repetition_penalty"]=json!(1.1);
                let native=engine::request(&custom,p,"Test queued speech")?;
                for key in ["temperature","top_k","top_p","repetition_penalty"] {
                    assert!(native[key].is_null(),"{name}: {key}");
                }
                assert!(native["voice_ref"].is_string(),"{name}");
                assert_eq!(native["max_tokens"],700,"{name}");
            }
            if p["ref_text_required"]==true && p["ref_text"]!=false {
                assert_eq!(request["reference_text"],"QA reference transcript","{name}");
            }
        }
        let invalid=json!({"model":name,"design":false,"voice":"Missing.wav","seed":42});
        assert!(engine::request(&invalid,p,"Test queued speech").is_err(),"{name}");
    }
    assert_eq!(tested,106);
    println!("Verified backend profile request paths for {tested} cloning variants and two separate reference profiles");
    Ok(())
}

#[test]
fn all_models_have_valid_files() {
    for (k, p) in catalog()["models"].as_object().unwrap() {
        for f in p["files"].as_array().unwrap() {
            assert!(f["size"].as_u64().unwrap() > 0, "{k}");
            assert_eq!(strv(f, "sha256").len(), 64, "{k}");
        }
    }
}
#[test]
#[ignore]
fn smoke_engine() -> Result<()> {
    let root = std::env::current_dir()?;
    runtime::qa_root(root.clone());
    let sandbox = root
        .join("data")
        .join(format!("qa-{}", chrono::Utc::now().timestamp_millis()));
    fs::create_dir_all(&sandbox)?;
    std::env::set_current_dir(&sandbox)?;
    init()?;
    let c = json!({"text":"Hello","count":50,"seed":123});
    assert_ne!(runtime::seeds(&c)?, runtime::seeds(&c)?);
    assert!(runtime::seeds(&json!({"count":51})).is_err());
    let server = engine::Server::new();
    for backend in ["cpu", "vulkan"] {
        let c = json!({"op":"run","model":"omnivoice-bf16.gguf","backend":backend,"design":true,"instructions":"female","language":"en","text":"Welcome home to Voice AI today.","seed":123456,"threads":8,"device":0,"steps":8,"guidance":2.0});
        server.run(&c, &AtomicBool::new(false), |v| println!("{backend} {v}"))?;
        server.stop();
        let file = if backend == "cpu" {
            "Welcome home to Voice AI.wav"
        } else {
            "Welcome home to Voice AI_2.wav"
        };
        ensure!(Path::new("exports").join(file).is_file(), "missing {file}");
        if backend == "cpu" {
            let path = Path::new("exports").join(file);
            let bytes = B64.decode(audio::preview(&path)?)?;
            ensure!(
                bytes.starts_with(b"RIFF") && bytes.len() > 80,
                "preview failed"
            );
            audio::action(
                &json!({"op":"import","name":"QA","text":"Welcome home to Voice AI today."}),
                Some(&path),
            )?;
            ensure!(
                path.is_file() && Path::new("profiles/QA.wav").is_file(),
                "profile copy failed"
            );
        }
        assert!(!Path::new("data/job-0").exists());
    }
    std::env::set_current_dir(root)?;
    Ok(())
}
#[test]
#[ignore = "Requires the locally downloaded OmniVoice Q8 model and an available Vulkan device"]
fn adaptive_mode_reuses_live_engine() -> Result<()> {
    let root = std::env::current_dir()?;
    ensure!(download::installed("omnivoice-q8_0.gguf"), "OmniVoice Q8 is not installed");
    runtime::qa_root(root.clone());
    let sandbox = root.parent().context("No project parent")?.join(".local-backup")
        .join(format!("voice-ai-mode-reuse-{}", chrono::Utc::now().timestamp_millis()));
    fs::create_dir_all(&sandbox)?;
    std::env::set_current_dir(&sandbox)?;
    init()?;
    let server = engine::Server::new();
    struct StopOnDrop<'a>(&'a engine::Server);
    impl Drop for StopOnDrop<'_> { fn drop(&mut self) { self.0.stop(); } }
    let _stop = StopOnDrop(&server);
    let mut c = json!({"op":"run","model":"omnivoice-q8_0.gguf","backend":"vulkan","design":true,
        "instructions":"female","language":"en","text":"Hello from Voice AI.",
        "seed":123456,"threads":8,"device":0,"port":0,"steps":8,"guidance":2.0});
    let file = std::cell::RefCell::new(String::new());
    server.run(&c, &AtomicBool::new(false), |v| {
        if v["event"] == "wav" {
            *file.borrow_mut() = strv(&v,"file").to_owned();
        }
        println!("Design: {}", v["event"]);
    })?;
    let pid = server.proc.lock().unwrap().as_ref().context("No running engine")?.id();
    let name = file.into_inner();
    ensure!(!name.is_empty(), "No design audio");
    let design_path = Path::new("exports").join(&name);
    assert_eq!(audio::info(&design_path)["design"], true);
    audio::action(&json!({"op":"create","name":"QA","text":"Hello from Voice AI.","file":name}), None)?;
    c["design"] = json!(false);
    c["instructions"] = json!("");
    c["voice"] = json!("QA.wav");
    c["text"] = json!("Hello again.");
    server.run(&c, &AtomicBool::new(false), |v| println!("Clone: {}", v["event"]))?;
    let second_pid = server.proc.lock().unwrap().as_ref().context("No running engine")?.id();
    assert_eq!(pid, second_pid, "Mode switch restarted the engine");
    assert!(Path::new("exports/Hello again.wav").is_file());
    assert_eq!(audio::info(Path::new("exports/Hello again.wav"))["design"], false);
    server.stop();
    std::env::set_current_dir(root)?;
    println!("Both voice modes completed with the same server PID: {pid}");
    Ok(())
}
#[test]
fn five_real_words() {
    assert!(
        audio::filename("[warm and calm] ... What / happened <whisper> in the house today?")
            .starts_with("What happened in the house")
    );
    assert!(audio::filename("Come see the big ocean now").starts_with("Come see the big ocean"));
}

#[test]
fn per_variant_token_limits_cover_all_engine_contracts(){
    let mut count=0;
    for (name,p) in profiles().as_object().unwrap(){
        let policy=&p["token_limit"];
        if !policy.is_object(){
            assert_eq!(p["max_tokens"],false,"{name}");
            assert_eq!(engine::configured_token_limit(&json!({"max_tokens":4096}),p),None,"{name}");
            continue;
        }
        count+=1;
        let lo=policy["min"].as_i64().unwrap();
        let hi=policy["max"].as_i64().unwrap();
        let def=policy["default"].as_i64().unwrap();
        assert!(lo==128 && hi>=lo && (def>=lo&&def<=hi || policy["auto"].as_i64()==Some(def)) && policy["step"]==128,"{name}");
        assert_eq!(engine::configured_token_limit(&json!({"max_tokens":i64::MAX}),p),Some(hi),"{name}");
        let low=engine::configured_token_limit(&json!({"max_tokens":i64::MIN}),p);
        assert_eq!(low,Some(128),"{name}");
        if let Some(auto)=policy["auto"].as_i64(){
            assert_eq!(engine::configured_token_limit(&json!({"max_tokens":auto}),p),
                if policy["omit_auto"]==true {None}else{Some(auto)},"{name}");
        }
    }
    assert_eq!(count,79);
    let p=&profiles()["m5-tts-50m-voiceclone-q8_0.gguf"];
    assert_eq!(engine::configured_token_limit(&json!({}),p),Some(500));
    assert_eq!(engine::configured_token_limit(&json!({"max_tokens":4096}),p),Some(2000));
    let p=&profiles()["m5-tts-50m-customvoice-q8_0.gguf"];
    let req=engine::request(&json!({"speaker_id":"1","max_tokens":4096}),p,"Hello").unwrap();
    assert_eq!(req["max_tokens"],2000);
}
#[test]
fn approved_pure_tts_request_routes(){
    let mut count=0;
    for (name,p) in profiles().as_object().unwrap(){
        if p["tts_only"]!=true{continue}
        count+=1;
        let mut c=json!({"design":true,"voice":"../reference.wav","instructions":"quiet","unsupported":123,
            "seed":123,"tts_options":{"unrecognized":123}});
        if let Some(voice)=p["voices"].as_array().and_then(|v|v.first()).and_then(Value::as_str){
            c["speaker_id"]=json!(voice);
        }
        assert_eq!(engine::server_task(&c,p),"tts","{name}");
        let req=engine::request(&c,p,"Hello").unwrap();
        assert!(req["voice_ref"].is_null(),"{name}");
        assert!(req["reference_text"].is_null(),"{name}");
        assert!(req["options"]["unrecognized"].is_null(),"{name}");
        if c["speaker_id"].is_string(){assert_eq!(req["voice_id"],c["speaker_id"],"{name}");}
    }
    assert!(count>=26);
    let p=&profiles()["kale-tts-1-nano-f32.gguf"];
    let ok=engine::request(&json!({"speaker_id":"amy","seed":1,"tts_options":{"speed":1.1}}),p,"Hello").unwrap();
    assert_eq!(ok["voice_id"],"amy");
    assert_eq!(ok["options"]["speed"],1.1);
    assert!(engine::request(&json!({"speaker_id":"unknown"}),p,"Hello").is_err());
    assert!(engine::request(&json!({"speaker_id":"amy","tts_options":{"speed":99}}),p,"Hello").is_err());
}

#[test]
fn libra_pace_requires_style_and_m5_customvoice_omits_instructions(){
    for (name,p) in profiles().as_object().unwrap(){
        if p["family"]=="libra_tts" {
            let no_style=engine::request(&json!({"instructions":"","tts_options":{"pace":"fast"}}),p,"Hello").unwrap();
            assert!(no_style["options"]["pace"].is_null(),"{name}");
            let with_style=engine::request(&json!({"instructions":"calm","tts_options":{"pace":"slow"}}),p,"Hello").unwrap();
            assert_eq!(with_style["options"]["style"],"calm","{name}");
            assert_eq!(with_style["options"]["pace"],"slow","{name}");
        }
        if p["family"]=="m5_tts" && p["tts_only"]==true {
            let req=engine::request(&json!({"speaker_id":"1","instructions":"Speak calmly."}),p,"Hello").unwrap();
            assert!(req["options"]["instruct"].is_null(),"{name}");
        }
    }
}

#[test]
fn zonos3_catalog_and_design_request() {
    for name in ["backbone-q4_0.gguf","backbone-q8_0.gguf"] {
        let p=&profiles()[name];
        assert_eq!(download::model_repo(strv(p,"family")),"Zyphra/ZONOS3-Small");
        assert_eq!(catalog()["models"][name]["files"].as_array().unwrap().len(),4);
        assert_eq!(engine::server_task(&json!({"design":false}),p),"clon");
        assert_eq!(engine::server_task(&json!({"design":true}),p),"tts");
        let auto=json!({"zonosAuto":true,"design":false,"voice":"missing.wav","instructions":"ignore stale instruction","language":"en","seed":42});
        assert_eq!(engine::server_task(&auto,p),"tts");
        let req=engine::request(&auto,p,"Hello").unwrap();
        assert!(req["voice_ref"].is_null() && req["options"]["instruction"].is_null());
        let req=engine::request(&json!({"design":true,"instructions":"Warm calm voice","language":"en","seed":42,"max_tokens":0}),p,"Hello").unwrap();
        assert_eq!(req["options"]["instruction"],"Warm calm voice");
        assert!(req["voice_ref"].is_null() && req["max_tokens"].is_null() && req["temperature"].is_null());
        assert!(engine::request(&json!({"design":true,"instructions":""}),p,"Hello").is_err());
    }
}
