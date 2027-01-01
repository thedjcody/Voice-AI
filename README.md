<div align="center">

<img src="assets/voice_ai.png" alt="Voice AI logo" width="92">

# Voice AI

**Local AI text-to-speech, voice cloning and voice design for Windows.**

Choose built-in voices, create reusable voices, generate expressive speech and compare takes in one desktop workspace.<br>
Built with Rust and powered by [audio.cpp](https://github.com/0xShug0/audio.cpp). Run compatible models locally on your own hardware.

[![Release](https://img.shields.io/github/v/release/thedjcody/Voice-AI?style=flat&label=release&color=8b7cf6)](https://github.com/thedjcody/Voice-AI/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/thedjcody/Voice-AI/total?style=flat&color=8b7cf6)](https://github.com/thedjcody/Voice-AI/releases)
[![Stars](https://img.shields.io/github/stars/thedjcody/Voice-AI?style=flat&color=8b7cf6)](https://github.com/thedjcody/Voice-AI/stargazers)
![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011%20x64-0078d4?style=flat)
![Rust](https://img.shields.io/badge/Rust-native-dea584?style=flat&logo=rust&logoColor=white)

[Download](#download) · [Features](#features) · [Screenshots](#screenshots) · [Models](#models) · [Languages](#languages) · [Benchmark](#local-generation-benchmark) · [Quick start](#quick-start) · [Changelog](CHANGELOG.md) · [Build from source](BUILD.md)

<img src="assets/voice-ai-qwen-demo.png" alt="Voice AI 2.0.9 desktop application with voice cloning, script editor, audio library and waveform player" width="900">
<br><sub>Interface preview with demonstration data.</sub>

**Free to use · No subscriptions · No credits · Offline generation**

</div>

## Download

**[Voice AI 2.0.9](https://github.com/thedjcody/Voice-AI/releases/tag/v2.0.9)** for Windows 10 and 11 (64-bit).

| Edition | Description | Download |
| :--- | :--- | :--- |
| **Windows installer (MSI)** | Install to your preferred folder with an optional desktop shortcut. | [Download MSI](https://github.com/thedjcody/Voice-AI/releases/download/v2.0.9/Voice-AI-2.0.9-Installer-x64.msi) |
| **Portable ZIP** | Extract to a writable folder and run without installing. | [Download ZIP](https://github.com/thedjcody/Voice-AI/releases/download/v2.0.9/Voice-AI-2.0.9-Version-Portable-x64.zip) |
| **Source code** | Rust source and packaging scripts. | [Source ZIP](https://github.com/thedjcody/Voice-AI/releases/download/v2.0.9/Voice-AI-2.0.9-source.zip) |

[Latest release](https://github.com/thedjcody/Voice-AI/releases/latest) · [SHA-256 checksums](https://github.com/thedjcody/Voice-AI/releases/download/v2.0.9/Voice-AI-2.0.9-SHA256.txt)

The builds are unsigned and require [Microsoft Edge WebView2](https://developer.microsoft.com/microsoft-edge/webview2/).

## What's new in Voice AI 2.0.9

- **140 model variants across 46 families**, including experimental ZONOS3-Small Q4 and Q8 with automatic TTS, voice cloning and voice design.
- **RAM Trim** can reduce the inference server's resident memory under pressure. ZONOS3-Small uses MoE Disk and offers a configurable 16–256 expert cache.
- **Organized model storage:** one folder per family, automatic migration of existing downloads, and verified reuse of shared model components.
- **Model-specific controls:** predefined styles for Libra-TTS, six voice design attributes for OmniVoice, and improved generation settings for several other families.
- **Responsive interface:** optimized button layouts and readable controls across supported resolutions and DPI settings, plus a compact download queue and VRAM-aware memory guidance.

ZONOS3-Small is experimental and requires substantial RAM and SSD capacity. Q4 TTS and voice design were verified on AMD Radeon 760M via Vulkan; other modes and Q8 still require further validation.

## Features

Voice AI brings a native desktop workflow to local text-to-speech. Rather than setting up a separate environment for every model, use a single editor, model manager, reusable voice profiles, generation queue, and audio library.

### Voice creation

- **Voice cloning:** create reusable voice profiles from reference recordings or a microphone sample, enter the reference transcript manually, preview the sample before saving, and use it for new scripts.
- **Voice design:** describe a voice in natural language when using compatible models; turn a generated sample into a reusable voice profile.
- **Delivery instructions:** control style, pacing, and expression on compatible models. Each model exposes its own supported controls and contextual help.
- **Text-to-speech (TTS):** select a compatible model and built-in voice, where available, without a reference recording or voice description. Model-specific controls include speed, emotion, style or sampling where supported.

### Generation and audio workspace

- **Document import:** load or drag local PDF, EPUB, DOC, DOCX, TXT and other supported text documents into the script editor. Image-only documents require extracted text; no OCR is performed.

- **Queue:** add individual scripts for sequential local synthesis, edit pending text and reassign voice profiles for queued cloning jobs without losing their settings, and track elapsed time and real text-block progress. In voice cloning mode, split long scripts by periods or paragraphs and combine the generated segments with smooth joins.
- **Seed control:** use a random or fixed seed and batch-test up to 50 variations on compatible models. Reuse recording text and supported settings.
- **Audio library:** preview recordings, switch between them with a persistent waveform cache, seek using the waveform player, press Space to play or pause, and export WAV files to a configurable default folder. The library identifies TTS, voice cloning or voice design and records elapsed generation time. Generated files use the first five words of the script for naming.
- **Audio export controls:** choose PCM 16-bit, PCM 24-bit or 32-bit floating-point WAV; configure gain, limiter and completion sound.
- **Adaptive interface:** preserve the layout of the speech editor and its controls across screen sizes and DPI scales.
- **Updates:** preview available release notes in your interface language before choosing to download future updates.
- **Advanced settings:** adjust model-specific parameters such as temperature, top-p, top-k, per-model token limits (minimum 128) and repetition penalty where supported, including VoxCPM steps and guidance.

### Inference and hardware

![CPU](https://img.shields.io/badge/CPU-52525b?style=flat)
![CUDA](https://img.shields.io/badge/CUDA-76B900?style=flat&logo=nvidia&logoColor=white)
![HIP](https://img.shields.io/badge/HIP-ED1C24?style=flat&logo=amd&logoColor=white)
![Vulkan](https://img.shields.io/badge/Vulkan-AC162C?style=flat&logo=vulkan&logoColor=white)

- The bundled [audio.cpp](https://github.com/0xShug0/audio.cpp) engine runs speech synthesis locally.
- Select automatic backend detection, CPU, CUDA, HIP or Vulkan on compatible hardware; choose device, CPU thread count and server port.
- Compatible Drama 3 models can use MoE Disk offload to reduce VRAM requirements at the cost of speed; ZONOS3-Small uses it automatically. RAM Trim is available per model to reduce resident RAM usage under memory pressure. The model manager compares package size with detected VRAM and offers appropriate guidance. View live server logs in the integrated console.
- Voice AI allows one running instance per Windows session and protects server startup from interruption. Model speed and memory use depend on the model, quantization, device and settings.

## Screenshots

Rendered from the current interface using demonstration data.

<div align="center">
<table>
<tr><td align="center"><a href="assets/voice-ai-model-catalog.png"><img src="assets/voice-ai-model-catalog.png" width="440" alt="Voice AI model catalog showing available voice model variants"></a><br><strong>Model catalog</strong><br>Browse model variants, sizes, languages and licenses.</td><td align="center"><a href="assets/voice-ai-qwen-models.png"><img src="assets/voice-ai-qwen-models.png" width="440" alt="Installed Qwen3 TTS model and available variants"></a><br><strong>Qwen3 TTS</strong><br>Choose an installed model or download another variant.</td></tr>
<tr><td colspan="2" align="center"><a href="assets/voice-ai-advanced-options.png"><img src="assets/voice-ai-advanced-options.png" width="520" alt="Advanced server settings showing Vulkan and CPU threads"></a><br><strong>Advanced options</strong><br>Configure inference, generation, chunking and audio.</td></tr>
</table>
</div>

## Models

**46 model families · 140 downloadable GGUF variants**

Models are stored by family and existing downloads migrate automatically, preserving compatible shared components and individual variants. The built-in model manager lets you search by name, filter for cloning, voice design, TTS or installed models, sort by file size, inspect supported languages and model licenses, and open the upstream model guide. Downloads run in parallel parts with SHA-256 integrity checks; you can pause and resume, or cancel to discard a partial download. Eligible models can use a verified alternative source after repeated primary-source failures; other models retain their official source.

**Modes:** Cloning uses a reference voice; Design uses a text description; TTS uses built-in or fixed voices; Instructions control delivery when supported. Some families offer different modes depending on the variant.

<details open>
<summary><strong>Complete model catalog (140 variants)</strong></summary>

| Model family | Modes | Speech language coverage | Variants |
| :--- | :--- | :--- | :--- |
| **BreezeTTS 2** (4) | Cloning + Design + Instructions | 2: Chinese, English | `breeze-tts-2-bf16`<br>`breeze-tts-2-q4_0`<br>`breeze-tts-2-q4_k`<br>`breeze-tts-2-q8_0` |
| **Chatterbox** (2) | Cloning | 21, including English, Spanish, Portuguese, French, German, Chinese | `chatterbox-f16`<br>`chatterbox-q8_0` |
| **Chatterbox Turbo** (1) | TTS | 1: English | `chatterbox-turbo-q8_0` |
| **Confucius4-TTS** (1) | Cloning | 14, including English, Spanish, Portuguese, French, German, Chinese | `confucius4-tts-orig` |
| **CosyVoice3** (2) | Cloning + Instructions | 10: Chinese, English, Japanese, Korean, German, Spanish, French, Italian, Russian, Cantonese | `cosyvoice3-f32`<br>`cosyvoice3-q8_0` |
| **DotTTS** (4) | Cloning | 24, including English, Spanish, Portuguese, French, German, Chinese | `dots-tts-mf-bf16`<br>`dots-tts-mf-q8_0`<br>`dots-tts-soar-bf16`<br>`dots-tts-soar-q8_0` |
| **DramaBox** (1) | Cloning | 1: English | `dramabox-q8_0` |
| **FireRedAudio** (2) | Cloning + Design + Instructions | 2: Chinese, English | `firered-audio-orig`<br>`firered-audio-q8_0` |
| **FireRedTTS3** (4) | Cloning; Cloning + Design + Instructions | 45 languages/dialect entries; multilingual | `fireredtts3-base-orig`<br>`fireredtts3-base-q8_0`<br>`fireredtts3-instruct-orig`<br>`fireredtts3-instruct-q8_0` |
| **Fish Audio Drama 3** (6) | Cloning + Instructions | 83, including English, Spanish, Portuguese, French, German, Chinese | `drama-3-backbone-4bit-experts-q4_k_s`<br>`drama-3-backbone-8bit-experts-q2_k`<br>`drama-3-backbone-8bit-experts-q3_k_s`<br>`drama-3-backbone-8bit-experts-q4_k_s`<br>`drama-3-backbone-8bit-f32-routers-bf16-embed-head-experts-q4_k_s`<br>`drama-3-backbone-8bit-f32-routers-experts-q4_k_s` |
| **Fish Audio S2 Pro** (2) | Cloning | 83, including English, Spanish, Portuguese, French, German, Chinese | `fish-audio-s2-pro-bf16`<br>`fish-audio-s2-pro-q8_0` |
| **Gradium Phonon 40M** (2) | TTS | French; multilingual: English, French, German, Spanish, Portuguese | `phonon-40m-fr-q8_0`<br>`phonon-40m-multilingual-q8_0` |
| **Higgs Audio v3 TTS** (2) | Cloning | 102, including English, Spanish, Portuguese, French, German, Chinese | `higgs-audio-v3-tts-4b-bf16`<br>`higgs-audio-v3-tts-4b-q8_0` |
| **IndexTTS2** (6) | Cloning + Instructions | 5: Chinese, English, Japanese, Spanish, Arabic | `index-tts2-f16`<br>`index-tts2-orig`<br>`index-tts2-q8_0`<br>`index-tts2_5-f16`<br>`index-tts2_5-orig`<br>`index-tts2_5-q8_0` |
| **Inflect Micro v2** (1) | TTS | 1: English | `inflect-micro-v2-orig` |
| **Irodori-TTS** (9) | Cloning; Cloning + Design + Instructions | 1: Japanese | `irodori-tts-500m-v3-f16`<br>`irodori-tts-500m-v3-q8_0`<br>`irodori-tts-600m-v3-voicedesign-f16`<br>`irodori-tts-600m-v3-voicedesign-q8_0`<br>`irodori-tts-v4-small-f16`<br>`irodori-tts-v4-small-q8_0`<br>`irodori-tts-v4.1-anime-q8_0`<br>`irodori-tts-v4.1-small-mf-f16`<br>`irodori-tts-v4.1-small-mf-q8_0` |
| **Irodori-TTS v5** (4) | Cloning + Design + Instructions; Cloning + Instructions | 1: Japanese | `irodori-tts-v5-small-f16`<br>`irodori-tts-v5-small-mf-f16`<br>`irodori-tts-v5-small-mf-q8_0`<br>`irodori-tts-v5-small-q8_0` |
| **Kale TTS 1** (2) | TTS | 2: English (US, UK) | `kale-tts-1-nano-f32`<br>`kale-tts-1-tiny-f32` |
| **Kitten TTS 2** (3) | Cloning | 16, including English, Spanish, Portuguese, French, German, Chinese | `kitten-tts2-20261021-q4_0`<br>`kitten-tts2-20261021-q8_0`<br>`kitten-tts2-20261021-tq2_1` |
| **KittenTTS Mini 0.8 / KittenTTS 2 Mini** (2) | TTS | English (0.8); 15 catalogued languages (2 Mini) | `kitten-tts-2-mini-f32`<br>`kitten-tts-mini-0.8-orig` |
| **Kokoro 82M** (2) | TTS | 9 language/dialect entries, including English, Spanish, Portuguese (BR), Chinese and Japanese | `kokoro-82m-bf16`<br>`kokoro-82m-q8_0` |
| **KugelAudio-0-Open** (3) | TTS (4 preset voices) | 23, including English, Spanish, Portuguese, French, German, Russian | `kugelaudio-0-open-bf16`<br>`kugelaudio-0-open-q4_k`<br>`kugelaudio-0-open-q8_0` |
| **Libra-TTS** (3) | TTS + predefined styles | 16, including English, Spanish, Portuguese, Chinese and Arabic | `libra-tts-bf16`<br>`libra-tts-f16`<br>`libra-tts-q8_0` |
| **M5-TTS** (4) | Cloning; TTS | 8: Chinese, Cantonese, Chinese (Sichuan), English, German, French, Japanese, Korean | `m5-tts-50m-customvoice-f16`<br>`m5-tts-50m-customvoice-q8_0`<br>`m5-tts-50m-voiceclone-f16`<br>`m5-tts-50m-voiceclone-q8_0` |
| **MagpieTTS Multilingual 357M** (2) | TTS | 13 language/dialect entries, including English, Spanish, Portuguese (BR) and Arabic | `magpie-tts-multilingual-357m-orig`<br>`magpie-tts-multilingual-357m-q8_0` |
| **Maya1** (2) | Design + Instructions | 1: English | `maya1-orig`<br>`maya1-q8_0` |
| **MioTTS** (3) | Cloning | 2: English, Japanese | `miotts-1.7b-bf16`<br>`miotts-1.7b-orig`<br>`miotts-1.7b-q8_0` |
| **MOSS-TTS-Local** (2) | Cloning | 31, including English, Spanish, Portuguese, French, German, Chinese | `moss-tts-local-v1.5-bf16`<br>`moss-tts-local-v1.5-q8_0` |
| **MOSS-TTS-Nano** (2) | Cloning | 19, including English, Spanish, Portuguese, French, German, Chinese | `moss-tts-nano-100m-bf16`<br>`moss-tts-nano-100m-q8_0` |
| **MOSS-VoiceGenerator** (1) | Design + Instructions | 2: English, Chinese | `moss_voicegen_bf16_codec_f16_decode` |
| **NeuTTS 2E** (1) | TTS | 1: English | `neutts-2e-orig` |
| **NeuTTS Mini 1** (1) | Cloning | 9: English, German, Spanish, French, Italian, Japanese, Korean, Portuguese, Chinese | `neutts-mini-1-q8_0` |
| **OmniVoice** (3) | Cloning + Design (predefined attributes) | 646 catalogued languages/dialects; searchable in app | `omnivoice-bf16`<br>`omnivoice-f16`<br>`omnivoice-q8_0` |
| **Piper Lessac Medium** (1) | TTS | 1: English (US) | `piper-en-us-lessac-medium-orig` |
| **Plapre 3** (2) | Cloning | 1: Danish | `plapre-3-bf16`<br>`plapre-3-f32` |
| **PocketTTS** (14) | Cloning | 7 language-specific packs: English, French, German, Greek, Italian, Portuguese, Spanish | `pocket-tts-english-bf16`<br>`pocket-tts-english-q8_0`<br>`pocket-tts-french-bf16`<br>`pocket-tts-french-q8_0`<br>`pocket-tts-german-bf16`<br>`pocket-tts-german-q8_0`<br>`pocket-tts-greek-bf16`<br>`pocket-tts-greek-q8_0`<br>`pocket-tts-italian-bf16`<br>`pocket-tts-italian-q8_0`<br>`pocket-tts-portuguese-bf16`<br>`pocket-tts-portuguese-q8_0`<br>`pocket-tts-spanish-bf16`<br>`pocket-tts-spanish-q8_0` |
| **PocketTTS Small** (6) | Cloning | 1: English | `english-18m-f32`<br>`english-18m-refl-f32`<br>`english-2m-f32`<br>`english-2m-refl-f32`<br>`english-7m-f32`<br>`english-7m-refl-f32` |
| **Qwen3-TTS** (9) | Cloning; Design + Instructions; TTS + Instructions | 10: Chinese, English, Japanese, Korean, German, French, Russian, Portuguese, Spanish, Italian | `qwen3-tts-12hz-0.6b-base-bf16`<br>`qwen3-tts-12hz-0.6b-base-q8_0`<br>`qwen3-tts-12hz-1.7b-base-bf16`<br>`qwen3-tts-12hz-1.7b-base-orig`<br>`qwen3-tts-12hz-1.7b-base-q8_0_v2`<br>`qwen3-tts-12hz-1.7b-customvoice-bf16`<br>`qwen3-tts-12hz-1.7b-customvoice-q8_0`<br>`qwen3-tts-12hz-1.7b-voicedesign-bf16`<br>`qwen3-tts-12hz-1.7b-voicedesign-q8_0` |
| **Supertonic 3** (3) | TTS | 31, including English, Spanish, Portuguese, Korean and Japanese | `supertonic-3-f16`<br>`supertonic-3-orig`<br>`supertonic-3-q8_0` |
| **VibeVoice** (3) | Cloning | 2: English, Chinese | `vibevoice-1.5b-bf16`<br>`vibevoice-1.5b-q4-ios`<br>`vibevoice-1.5b-q8_0` |
| **VoxCPM1** (1) | Cloning | 4: Chinese, English, Japanese, Korean | `voxcpm-0.5b-q8_0-audiovae-f16` |
| **VoxCPM2** (3) | Cloning + Design + Instructions | 30, including English, Spanish, Portuguese, French, German, Chinese | `voxcpm2-bf16`<br>`voxcpm2-orig`<br>`voxcpm2-q8_0` |
| **VoxMel** (2) | Cloning | 2: English, Chinese | `voxmel-tts-0.6b-f16`<br>`voxmel-tts-0.6b-q8_0` |
| **Voxtral 4B TTS** (2) | TTS | 9: English, French, Spanish, German, Italian, Portuguese, Dutch, Arabic, Hindi | `voxtral-4b-tts-2603-bf16`<br>`voxtral-4b-tts-2603-q8_0` |
| **VoXtream3** (3) | Cloning | 12, including English, Spanish, French, German, Japanese, Italian | `voxtream3-f16`<br>`voxtream3-native`<br>`voxtream3-q8_0` |
| **ZONOS3-Small** (2, experimental) | TTS; Cloning + Design + Instructions | 9 normalizer languages | `backbone-q4_0`<br>`backbone-q8_0` |

</details>

> [!NOTE]
> Language coverage is model-dependent. The numbers above reflect the catalog in Voice AI 2.0.9, including language and dialect entries, not a guarantee that every voice or model supports all languages equally. Models have different licenses and hardware requirements; check the model manager before download or commercial use.

Model weights are downloaded independently, primarily from [audio.cpp GGUF](https://huggingface.co/audio-cpp/audio.cpp-gguf), [Drama 3 GGUF](https://huggingface.co/aevionlabs/Drama-3-GGUF), and [ZONOS3-Small GGUF](https://huggingface.co/Zyphra/ZONOS3-Small/tree/main/gguf). ZONOS3-Small is experimental, requires mandatory MoE Disk and substantial free SSD and RAM; successful synthesis is hardware-dependent. RAM Trim is an optional per-model server setting (enabled by default for ZONOS3-Small) that releases pageable memory from the application-owned inference process under memory pressure. It may slow generation and does not guarantee that every large model fits. The ZONOS3 MoE Cache setting ranges from 16 to 256 slots; 16 is recommended for limited RAM. The complete metadata is maintained in [models.json](assets/models.json) and [profiles.json](assets/profiles.json).

## Languages

Voice AI includes **101 interface locales**, with searchable language selection and contextual help. Switch the application interface independently of the speech language.

For speech generation, Qwen3-TTS supports 10 catalogued languages, Fish Audio S2 Pro and Drama 3 each list 83, Higgs Audio v3 lists 102, and OmniVoice lists 646 language/dialect entries. Smaller models may be language-specific, such as Irodori-TTS for Japanese, Plapre 3 for Danish, or the separate PocketTTS language packs. The model manager shows the exact languages available for each variant.

## Local generation benchmark

Four voice cloning runs compared Vulkan on an integrated GPU with CPU inference on the same computer.

| Test | Configuration |
| :--- | :--- |
| **Processor** | AMD Ryzen 5 8600G |
| **Graphics** | AMD Radeon 760M integrated graphics (no dedicated GPU) |
| **Model** | `qwen3-tts-12hz-1.7b-base-orig` |
| **Mode** | Voice cloning |
| **Input** | Same 54-word script |
| **Seed** | Fixed: `837516697` |

| Run | Vulkan (iGPU) | CPU |
| :---: | ---: | ---: |
| 1 | 26.1 s | 51.1 s |
| 2 | 23.8 s | 46.3 s |
| 3 | 24.3 s | 49.4 s |
| 4 | 24.0 s | 46.3 s |
| **Average** | **24.6 s** | **48.3 s** |

On this hardware, Vulkan completed generation in approximately **49% less time** than CPU inference (about **1.96× the speed**). These are measured generation times from four comparable trials, not the playback duration. Results vary by hardware, model, text, and settings.

## Quick start

1. Run the MSI, or extract the **entire** portable ZIP and open `Voice AI Rust.exe`. Keep the bundled `engine` and `assets` folders beside it.
2. Open **Voice models** and download a model for your task, speech language and available memory.
3. Choose **Cloning** to use a reference voice, **Voice Design** to describe a new voice, or **TTS** to use a built-in voice.
4. Enter your script, click **Generate**, and listen to or export the result from the audio library.

> [!TIP]
> To reuse a designed voice, right-click its recording and choose **Create profile**.

## Your data

Voice AI generates speech locally once the models are downloaded.

| Edition | Local data location |
| :--- | :--- |
| Portable | Beside `Voice AI Rust.exe` |
| Installer | `%LOCALAPPDATA%\Voice AI Rust` |

> [!WARNING]
> Before uninstalling the MSI, close Voice AI and back up the entire data folder to a separate location. Uninstall removes local recordings, profiles and downloaded models.

## Credits & responsible use

Voice AI is powered by [audio.cpp](https://github.com/0xShug0/audio.cpp). Speech models have their own licenses.

Only clone voices that you own or have permission to use.

## Support development

If Voice AI helps you create, consider leaving a star or supporting its development.

- [Buy Me a Coffee](https://buymeacoffee.com/alcas20acr)
- **BTC on BNB Smart Chain (BEP-20):** `0x2f265261e7216a356b9c6eae204f10ace58d66c9`<br>
  <sub>Send only over BEP-20, not the native Bitcoin network.</sub>
