# Voice AI

Clone a voice from a reference recording, or describe a new one and save it for later. Voice AI runs synthesis locally on Windows 10 and 11 x64 using [audio.cpp](https://github.com/0xShug0/audio.cpp).

[Download the latest release](https://github.com/thedjcody/Voice-AI/releases/latest) · [Updates](CHANGELOG.md) · [All releases](https://github.com/thedjcody/Voice-AI/releases)

![Voice AI editor with voice design controls](docs/voice-ai.png)

## Get started

1. Choose the **MSI** to install for your Windows account, or extract the entire **portable ZIP** to a short, writable path such as `C:\VoiceAI` and open **Voice AI.exe**. Keep the `packages` folder beside it. Allow 5 GB of free space for the runtime, plus space for models and the download.
2. Select **Download models** in the welcome screen. Choose a model by task, supported languages, download size and available GPU memory. Review its license before downloading.
3. For cloning, select a profile beside **Add to queue**. For voice design, describe the voice. On models that support both, switch modes above the script.
4. Type your script and click **Generate**. Voice AI starts the local server and queues the script while the model loads. Right-click a recording to create a reusable profile or restore its instructions.

Use voices you own or have permission to use. The two sample profiles are bundled. Model weights are downloaded separately from [audio.cpp GGUF](https://huggingface.co/audio-cpp/audio.cpp-gguf) and [Drama 3 GGUF](https://huggingface.co/aevionlabs/Drama-3-GGUF).

## What is included

- 115 model variants across 34 families with support for cloning, voice design or both.
- Background downloads with pause, resume, cancellation and SHA-256 verification.
- A generation queue, seed controls, WAV metadata and reusable voice profiles.
- Automatic hardware selection with CPU, Vulkan, CUDA and HIP options. GPU acceleration requires a compatible Windows driver.
- 100 interface languages. New translations are machine-assisted and may need review. Each model has its own supported speech languages.

Both packages bundle Python, Tcl/Tk, FFmpeg, PortAudio, eSpeak NG and the audio.cpp engines. The portable launcher installs its private runtime on first use and restores missing components from the local packages. The MSI installs under your Windows account. The builds are unsigned.

## Updates

Read the [changelog](CHANGELOG.md) before upgrading. Close Voice AI and back up `data`, `profiles` and `models`. Run the new MSI or replace the portable launcher and packages together. Open the app to finish checking dependencies.

## Run from source

Use Python 3.14 x64 with Tcl/Tk and install the packages in `requirements.txt`. Copy the entire `engine` directory from the matching release’s `_internal` folder to the project root. For the portable build this folder is under `_runtime` after first launch. Put FFmpeg on PATH. Run these commands from the project root.

```powershell
python -m pip install -r requirements.txt
python -B main.py
python -B -m unittest discover -s tests -v
```

To contribute a translation, edit the values in [assets/idiomas](assets/idiomas) and preserve the formatting fields in braces. English is the fallback language.

### Windows builds

The packaging scripts use PyInstaller 6.19, Python 3.12 x64 with msilib, Visual Studio 2022 C++ Build Tools, the Windows SDK, the engine files, ROCm 7.2, Vulkan Loader, eSpeak NG 1.52 and FFmpeg with its license file. The catalog audit also uses matching audio.cpp CLI binaries in the CPU and v099 build directories.

```powershell
python -B packaging/build.py
python -B packaging/verify.py
```

## Support Voice AI

If Voice AI helps you make something you love, a contribution helps pay for testing, development and new releases.

- [Buy me a coffee](https://buymeacoffee.com/alcas20acr)
- **BTC (BSC Network)** `0x2f265261e7216a356b9c6eae204f10ace58d66c9`
