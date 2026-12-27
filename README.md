<div align="center">

# 🎙️ Voice AI

**Clone a voice from a recording, or design a new one from a text prompt.**<br>
Local speech generation for Windows, built in Rust and powered by [audio.cpp](https://github.com/0xShug0/audio.cpp).

[![Latest release](https://img.shields.io/github/v/release/thedjcody/Voice-AI?label=release&color=8b7cf6)](https://github.com/thedjcody/Voice-AI/releases/latest)
![Platform](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011%20x64-0078d4)
![Built with Rust](https://img.shields.io/badge/built%20with-Rust-dea584)

**[⬇️ Download for Windows](https://github.com/thedjcody/Voice-AI/releases/latest)** · **[✨ What’s new](CHANGELOG.md)** · **[📦 All releases](https://github.com/thedjcody/Voice-AI/releases)**

<img src="assets/voice-ai-2.0.png" alt="Voice AI 2.0 in cloning mode, with the script editor, audio library and waveform player" width="100%">

</div>

No subscriptions, no credits and no cloud processing. Once your models are downloaded, you can generate audio offline.

## ✨ Features

| | |
|---|---|
| 🎙️ **Voice cloning** | Create reusable profiles from your own recordings and preview the reference before saving. |
| 🎨 **Voice design** | Describe a voice in text, then turn the result into a profile. |
| 🧠 **112 model variants** | Qwen3-TTS, OmniVoice, Higgs Audio, Drama 3 and more. |
| 🎲 **Queue and seeds** | Queue scripts with individual seeds and compare up to 50 variations. |
| 🎧 **Audio library** | Seek on the waveform, reuse text, instructions and seeds, and export WAV files. |
| 💻 **Your hardware** | CPU, Vulkan, CUDA or HIP with compatible hardware and drivers. |
| 🌍 **101 interface locales** | Searchable language lists and contextual help. Speech languages depend on the model. |

## 🚀 Get started

**Requirements:** Windows 10 or 11 (x64) and [Microsoft Edge WebView2](https://developer.microsoft.com/microsoft-edge/webview2/). The speech engine is included, and Python is not required.

1. **Install** the MSI, or extract the entire portable ZIP to a writable folder and open `Voice AI Rust.exe`. Keep the engine and assets beside it.
2. Open **Voice models** and choose by task, language and memory requirements.
3. Select a reference profile for **Cloning**, or describe a voice with **Voice Design**.
4. Enter your script and click **Generate**.

> 💡 To reuse a designed voice, right-click the recording and choose **Create profile**.

Models are downloaded separately, mainly from [audio.cpp GGUF](https://huggingface.co/audio-cpp/audio.cpp-gguf) and [Drama 3 GGUF](https://huggingface.co/aevionlabs/Drama-3-GGUF). Each has its own license, so review it before use.

## 💾 Your data

| Edition | Location |
|---|---|
| Portable | Beside the executable |
| Installer | `%LOCALAPPDATA%\Voice AI Rust` |

> [!WARNING]
> Uninstalling removes local data, including recordings, profiles and downloaded models. Back them up first. The library from the old Python edition is not imported automatically.

## 🤝 Responsible use

Only clone voices that you own or have permission to use.

## ❤️ Support Voice AI

Voice AI is free. If it helps you create, you can support its development, or simply leave a ⭐.

- ☕ [Buy Me a Coffee](https://buymeacoffee.com/alcas20acr)
- 🪙 **BTC on BNB Smart Chain (BEP-20)**: `0x2f265261e7216a356b9c6eae204f10ace58d66c9`<br>
  <sub>Send only over BEP-20, not the native Bitcoin network.</sub>
