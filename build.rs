fn main() {
    println!("cargo:rerun-if-changed=assets/voice_ai.ico");
    println!("cargo:rerun-if-changed=Cargo.toml");
    let version = env!("CARGO_PKG_VERSION");
    let major: u64 = env!("CARGO_PKG_VERSION_MAJOR").parse().unwrap();
    let minor: u64 = env!("CARGO_PKG_VERSION_MINOR").parse().unwrap();
    let patch: u64 = env!("CARGO_PKG_VERSION_PATCH").parse().unwrap();
    let fixed = (major << 48) | (minor << 32) | (patch << 16);
    winresource::WindowsResource::new()
        .set_icon("assets/voice_ai.ico")
        .set("ProductName", "Voice AI")
        .set("FileDescription", "Voice AI - Local voice cloning and design")
        .set("OriginalFilename", "Voice AI Rust.exe")
        .set("FileVersion", version)
        .set("ProductVersion", version)
        .set_version_info(winresource::VersionInfo::FILEVERSION, fixed)
        .set_version_info(winresource::VersionInfo::PRODUCTVERSION, fixed)
        .compile()
        .expect("Compile Windows application resources");
}
