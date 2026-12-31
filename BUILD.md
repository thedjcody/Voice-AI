# Building Voice AI (Rust)

Voice AI is a native Rust desktop application for 64-bit Windows 10 and 11, using WebView2 and the native [audio.cpp](https://github.com/0xShug0/audio.cpp) speech engine.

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
- Waveform UI fixture: set the same NODE_PATH and run `node tests/waveform-qa.cjs`.
- Recording tests use synthetic PCM samples and do not activate the microphone. The actual microphone requires Windows microphone access and a supported default input device.
- Optional read-only changelog retrieval test: `cargo test --release --locked --offline live_preview_notes -- --ignored --nocapture`.
- The optional real-engine smoke test needs OmniVoice BF16, CPU and Vulkan: `cargo test --release --locked smoke_engine -- --ignored --test-threads=1`. Run it separately with the app closed.
- Optional adaptive-mode integration test with the locally installed OmniVoice Q8 model and Vulkan: `cargo test --release --locked --offline adaptive_mode_reuses_live_engine -- --ignored --nocapture --test-threads=1`. It checks that design and cloning use the same server process in a separate test folder.

## Release packaging

Packaging prerequisites: Python 3.10 x64 with `msilib` for MSI generation, and Python 3.11 or later for ZIP and incremental packaging.

```powershell
python installer/release_notes.py
python installer/portable.py
py -3.10 installer/setup.py
```

Before packaging, write `assets/release-notes.json` with the exact Cargo version and all interface locales. Use the shape `{"version":"X.Y.Z","notes":{"en":["..."], ...}}`, with the same number of nonempty translated notes for each locale. The packaging scripts validate this file.

The versioned MSI (`Voice-AI-X.Y.Z-Installer-x64.msi`) and portable ZIP (`Voice-AI-X.Y.Z-Version-Portable-x64.zip`) are written to `dist/` from 2.0.7 onward. Earlier release filenames remain unchanged. Generate SHA-256 checksums after packaging and archive only tracked source files for the source ZIP.

## Incremental updates

Build the new executable and prepare the complete managed `assets/` and `engine/` trees before generating an update. The target version comes from `Cargo.toml`. Use only exact verified official portable release bytes as bases; never reconstruct an older executable from source.

### Legacy transition to 2.0.6

The stable 2.0.6 release includes four direct format-1 incremental packages for users on 2.0.2, 2.0.3, 2.0.4 and 2.0.5. No intermediate installation is required. For example, to generate the 2.0.5 bridge from its exact verified official portable base:

```powershell
python installer/update.py --from-version 2.0.5 --base dist/Voice-AI-2.0.5-portable-x64.zip
```

The output is `Voice-AI-2.0.6-update-from-2.0.5-x64.zip`. The same format applies to each earlier eligible base, using the corresponding verified official archive. Clients without a compatible incremental package require the full MSI or portable archive.

### Cumulative updates after 2.0.6

A release newer than 2.0.6 uses one format-2 asset named `Voice-AI-Update-to-<target>-x64.zip`. It covers every verified official base from 2.0.6 through the release immediately preceding the target, including skipped versions. The package contains the union of changed and new managed files, with a per-base SHA-256 map for each file. Unchanged files are omitted or skipped when already identical to the target. No file-deletion operations are supported.

For example, with target 2.0.8 in Cargo.toml:

```powershell
python installer/update.py --cumulative --inventory-dir verified-bases `
  --cumulative-base 2.0.6 baselines/Voice-AI-2.0.6-portable-x64.zip `
  --cumulative-base 2.0.7 baselines/Voice-AI-2.0.7-Version-Portable-x64.zip
```

The inventory directory must contain one trusted `<version>.json` record for each official supported base. Each record uses this structure (replace placeholders with verified values and include every managed file):

```json
{
  "format": 1,
  "version": "2.0.6",
  "official_portable_sha256": "<published portable archive SHA-256>",
  "files": {
    "Voice AI Rust.exe": {"sha256": "<file SHA-256>", "size": 4209664},
    "assets/languages/en.json": {"sha256": "<file SHA-256>", "size": 12345}
  }
}
```

The per-file inventory must list every file in the official portable under `Voice AI/`, using relative paths without that prefix. The generator verifies the official outer archive SHA-256 and the complete internal inventory. If an older portable was materialized from an already-verified compact file inventory, explicitly add `--materialized-base 2.0.6` (repeat for each materialized version). Only the outer ZIP compression may differ; every internal file path, size and digest must match the trusted original inventory. Do not create a new inventory from unverified reconstructed bytes.

All eligible version records in the inventory directory must have matching `--cumulative-base VERSION ARCHIVE` arguments. The package generator rejects omitted bases, invalid paths, links, duplicate filenames, wrong hashes and over-limit packages. It refuses to overwrite an existing cumulative package.

Publish the single cumulative ZIP and its SHA-256 in the target stable release, together with the complete MSI, portable and source archives. During the legacy transition, direct format-1 packages for clients below 2.0.6 may also be included. Test each supported base and both installation types before publishing. Clients below 2.0.6 that no longer have a compatible transition bridge must use a full installer or portable archive.

Voice AI 2.0.2 and later check for compatible updates, verify SHA-256 checksums, and ask before downloading or installing. The same compatible archive supports portable and installed copies; installed copies may require administrator approval. Clients starting from 2.0.4 reopen only after successful verification and show the localized changelog once. Models, profiles, recordings, settings and other personal files are excluded.

Generator tests (synthetic fixtures only): `python -m unittest discover -s tests -p test_update.py -v`.
