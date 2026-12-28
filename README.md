<div align="center">

<img src="assets/voice_ai.png" alt="Voice AI logo" width="92">

# Voice AI

**Your voice studio. On your PC.**

Clone voices from recordings or create entirely new voices from a text description.<br>
Local speech generation for Windows, built with Rust and powered by [audio.cpp](https://github.com/0xShug0/audio.cpp).

[![Release](https://img.shields.io/github/v/release/thedjcody/Voice-AI?style=flat&label=release&color=8b7cf6)](https://github.com/thedjcody/Voice-AI/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/thedjcody/Voice-AI/total?style=flat&color=8b7cf6)](https://github.com/thedjcody/Voice-AI/releases)
[![Stars](https://img.shields.io/github/stars/thedjcody/Voice-AI?style=flat&color=8b7cf6)](https://github.com/thedjcody/Voice-AI/stargazers)
![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011%20x64-0078d4?style=flat)
![Rust](https://img.shields.io/badge/Rust-native-dea584?style=flat&logo=rust&logoColor=white)

[Download](#download) · [Features](#features) · [Quick start](#quick-start) · [Changelog](CHANGELOG.md) · [Build from source](BUILD.md)

<img src="assets/voice-ai-2.0.png" alt="Voice AI 2.0 desktop application with voice cloning, script editor, audio library and waveform player" width="900">

**Free to use · No subscriptions · No credits · Offline generation**

</div>

## Download

**[Voice AI 2.0.0](https://github.com/thedjcody/Voice-AI/releases/tag/v2.0.0)** for Windows 10 and 11 (64-bit).

| Edition | Description | Download |
| :--- | :--- | :--- |
| **Windows installer (MSI)** | Install to your preferred folder with an optional desktop shortcut. | [Download MSI](https://github.com/thedjcody/Voice-AI/releases/download/v2.0.0/Voice-AI-2.0.0-x64.msi) |
| **Portable ZIP** | Extract to a writable folder and run without installing. | [Download ZIP](https://github.com/thedjcody/Voice-AI/releases/download/v2.0.0/Voice-AI-2.0.0-portable-x64.zip) |
| **Source code** | Rust source and packaging scripts. | [Source ZIP](https://github.com/thedjcody/Voice-AI/releases/download/v2.0.0/Voice-AI-2.0.0-source.zip) |

[All releases](https://github.com/thedjcody/Voice-AI/releases) · [SHA-256 checksums](https://github.com/thedjcody/Voice-AI/releases/download/v2.0.0/Voice-AI-2.0.0-SHA256.txt)

The speech engine is included. Models are downloaded separately. Python is not required to run Voice AI. The builds are unsigned and require [Microsoft Edge WebView2](https://developer.microsoft.com/microsoft-edge/webview2/).

## Features

| | |
| :--- | :--- |
| **Voice cloning** | Turn a recording into a reusable voice profile, with a reference preview before saving. |
| **Voice design** | Describe the voice you want in natural language and turn a generated recording into a profile. |
| **112 model variants** | Browse Qwen3-TTS, OmniVoice, Higgs Audio, Drama 3 and more. Filter by task and check speech languages, licenses and memory requirements. |
| **Generation queue** | Queue scripts with separate seeds, track batch timing and compare up to 50 variations. |
| **Audio library** | Play and seek through the waveform, reuse text, instructions and seeds, and export WAV recordings. |
| **Model manager** | Download models in parallel, pause and resume downloads, and verify model integrity with SHA-256. |
| **101 interface locales** | Choose your interface language with searchable lists and contextual help. Speech languages depend on the selected model. |

**Supported hardware backends**

![CPU](https://img.shields.io/badge/CPU-52525b?style=flat)
![CUDA](https://img.shields.io/badge/CUDA-76B900?style=flat&logo=nvidia&logoColor=white)
![HIP](https://img.shields.io/badge/HIP-ED1C24?style=flat&logo=amd&logoColor=white)
![Vulkan](https://img.shields.io/badge/Vulkan-AC162C?style=flat&logo=vulkan&logoColor=white)

Use CPU inference or a compatible GPU and drivers. Voice AI also supports multiple instances with separate server ports and an integrated live log console.

## Quick start

1. Run the MSI, or extract the **entire** portable ZIP and open `Voice AI Rust.exe`. Keep the bundled `engine` and `assets` folders beside it.
2. Open **Voice models** and download a model for your task, speech language and available memory.
3. Choose **Cloning** to use a reference voice, or **Voice Design** to describe a new voice.
4. Enter your script, click **Generate**, and listen to or export the result from the audio library.

> [!TIP]
> To reuse a designed voice, right-click its recording and choose **Create profile**.

Models are available mainly from [audio.cpp GGUF](https://huggingface.co/audio-cpp/audio.cpp-gguf) and [Drama 3 GGUF](https://huggingface.co/aevionlabs/Drama-3-GGUF). Review the license for each model before using it.

## Your data

Voice AI generates speech locally once the models are downloaded.

| Edition | Local data location |
| :--- | :--- |
| Portable | Beside `Voice AI Rust.exe` |
| Installer | `%LOCALAPPDATA%\Voice AI Rust` |

> [!WARNING]
> Before uninstalling the MSI, close Voice AI and back up the entire data folder to a separate location. Uninstall removes local recordings, profiles and downloaded models. The library from the old Python edition is not imported automatically.

## Credits & responsible use

Voice AI is powered by [audio.cpp](https://github.com/0xShug0/audio.cpp). Speech models have their own licenses.

Only clone voices that you own or have permission to use.

## Support development

If Voice AI helps you create, consider leaving a star or supporting its development.

- [Buy Me a Coffee](https://buymeacoffee.com/alcas20acr)
- **BTC on BNB Smart Chain (BEP-20):** `0x2f265261e7216a356b9c6eae204f10ace58d66c9`<br>
  <sub>Send only over BEP-20, not the native Bitcoin network.</sub>
