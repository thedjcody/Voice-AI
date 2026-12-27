fn main() {
    winresource::WindowsResource::new()
        .set_icon("assets/voice_ai.ico")
        .compile()
        .unwrap();
}
