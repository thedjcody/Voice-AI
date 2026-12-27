# Building Voice AI on Windows

Use stable Rust for x86_64-pc-windows-msvc, Visual Studio C++ Build Tools, the Windows SDK and WebView2. Run commands from the repository root.

1. Extract the `engine` directory from the matching [portable release](https://github.com/thedjcody/Voice-AI/releases/latest) into the root. It contains [audio.cpp](https://github.com/0xShug0/audio.cpp), CPU, CUDA, HIP and Vulkan libraries, FFmpeg and eSpeak NG. Model weights are separate.
2. Run `.\build.ps1` to run offline tests and compile **Voice AI Rust.exe**. Keep `assets` and `engine` beside it.
3. To package, use Python 3.12 x64 with msilib on the build machine. Run `py -3.12 installer/portable.py` and `py -3.12 installer/setup.py`. Packages are written to `dist`. Running the app does not require Python.

## Tests

- `cargo test --release --locked` runs the offline suite.
- Install jsdom 26 into the ignored .tools folder with `npm install --prefix .tools jsdom@26`. Set `$env:NODE_PATH="$PWD\.tools\node_modules"` and run `node tests/ui.cjs`.
- The optional `cargo test --release --locked smoke_engine -- --ignored --test-threads=1` test requires OmniVoice BF16, CPU and Vulkan. It creates a temporary workspace under data. Run it separately with the app closed.

Interface translations live in [assets/languages](assets/languages). Preserve placeholders in braces. Some translations are machine-assisted and some tooltips fall back to English.
