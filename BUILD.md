# Building Voice AI (Rust)

Voice AI is a native Rust desktop application for 64-bit Windows 10 and 11, using WebView2 and the native [audio.cpp](https://github.com/0xShug0/audio.cpp) speech engine. **Python is not required to build or run the Rust application.**

## Prerequisites

- A stable Rust toolchain for `x86_64-pc-windows-msvc`.
- Visual Studio C++ Build Tools and Windows SDK.
- Microsoft Edge WebView2 Runtime.
- The matching bundled `engine/` runtime from the official [portable release](https://github.com/thedjcody/Voice-AI/releases/latest). Verify its SHA-256 before extracting it. Speech model weights are downloaded separately in the app.

## Compile

Run these commands from the repository root:

```powershell
cargo fetch --locked
.\build.ps1
```

To build without network access once dependencies are cached, use `.\build.ps1 -Offline`.

The script runs the Rust tests, builds the release executable and copies it to **Voice AI Rust.exe** in the repository root. Keep `assets/` and `engine/` beside it. The application version and Windows executable metadata come from `Cargo.toml`.

## Tests

- Rust: `cargo test --release --locked --offline` once dependencies are cached.
- UI and all 101 locales: use Node.js, install `jsdom@26` into the ignored `.tools` directory, set `$env:NODE_PATH="$PWD\.tools\node_modules"`, and run `node tests/ui.cjs`.
- The optional real-engine smoke test needs OmniVoice BF16, CPU and Vulkan: `cargo test --release --locked smoke_engine -- --ignored --test-threads=1`. Run it separately with the app closed.
- Optional adaptive-mode integration test with the locally installed OmniVoice Q8 model and Vulkan: `cargo test --release --locked --offline adaptive_mode_reuses_live_engine -- --ignored --nocapture --test-threads=1`. It checks that design and cloning use the same server process in a separate test folder.

## Release packaging

These release-build utilities are separate from the application. They use Python on the **build machine only**: Python 3.10 x64 with `msilib` for MSI generation, and Python 3.11 or later for ZIP and incremental packaging. Neither the MSI nor the portable application requires Python at runtime.

```powershell
python installer/release_notes.py
python installer/portable.py
py -3.10 installer/setup.py
```

Before packaging, write `assets/release-notes.json` with the exact Cargo version and all interface locales. Use the shape `{"version":"X.Y.Z","notes":{"en":["..."], ...}}`, with the same number of nonempty translated notes for each locale. The packaging scripts validate this file.

The versioned MSI and portable ZIP are written to `dist/`. Generate SHA-256 checksums after packaging and archive only tracked source files for the source ZIP.

## Incremental updates

Build a version-specific ZIP by comparing the new distribution to a verified older portable release:

```powershell
python installer/update.py --from-version 2.0.2 --base dist/Voice-AI-2.0.2-portable-x64.zip
python installer/update.py --from-version 2.0.3 --base dist/Voice-AI-2.0.3-portable-x64.zip
```

Build the next version first (2.0.3 or later). The output is `Voice-AI-<new>-update-from-<old>-x64.zip`. It includes a version manifest and only changed or new program files. Publish it as an asset of the corresponding stable release. Voice AI 2.0.2 and later check for compatible updates, verify SHA-256 checksums, and ask before downloading or installing. The same incremental archive supports portable and installed copies; installed copies may require administrator approval. Clients starting from 2.0.4 reopen only after successful verification and show the new version’s localized changelog once. The 2.0.2/2.0.3 MSI helpers still require manual reopening.

Keep the exact verified portable archives of previous updater-compatible versions as local build inputs. Publish direct incremental packages from each supported installed baseline to the latest release; retain full MSI and portable packages for first-time installations and versions without the updater. Models, profiles, recordings, configurations and other personal files are excluded from the update.
