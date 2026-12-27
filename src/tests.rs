use super::*;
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
        assert!(p["voice_ref"] == true || p["task"] == "vdes");
    }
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
fn five_real_words() {
    assert!(
        audio::filename("[warm and calm] ... What / happened <whisper> in the house today?")
            .starts_with("What happened in the house")
    );
    assert!(audio::filename("Come see the big ocean now").starts_with("Come see the big ocean"));
}
