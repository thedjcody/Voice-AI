# Voice AI

Clone a voice from a recording or design one with a text prompt. Generate speech locally on Windows with a Rust desktop app **powered by [audio.cpp](https://github.com/0xShug0/audio.cpp)**.

[Download for Windows x64](https://github.com/thedjcody/Voice-AI/releases/latest) · [What’s new](CHANGELOG.md) · [Build from source](BUILD.md)

## Get started

1. Install the **MSI** or extract the entire **portable ZIP** to a writable folder and open **Voice AI Rust.exe**. Keep the engine and assets beside it. Windows 10 or 11 x64 and [Microsoft Edge WebView2](https://developer.microsoft.com/microsoft-edge/webview2/) are required.
2. Open **Voice models**. Choose a model by language, task and memory requirements. Models download separately and have their own licenses.
3. Select a reference profile for **Cloning**, or describe a voice with **Voice Design**. Enter your script and click **Generate**.

To reuse a designed voice, right-click the recording and choose **Create profile**. Only clone voices you have permission to use.

## Features

- Browse 112 model variants, including Qwen3-TTS, OmniVoice, Higgs Audio and Drama 3.
- Run on CPU or use Vulkan, CUDA or HIP with compatible hardware and drivers.
- Queue scripts, compare up to 50 seeds and reuse text, instructions or seeds from recordings.
- Preview voice samples, seek through the waveform and export WAV files.
- Choose from 101 interface languages. Speech languages depend on the model.

## Storage

The portable edition keeps your data beside the executable. The installer uses `%LOCALAPPDATA%\Voice AI Rust`. **Back up your recordings and profiles before uninstalling.** Uninstalling removes local data, including downloaded models. The Python edition’s library is not imported automatically.

## Support Voice AI

If Voice AI helps you create, you can support development through [Buy Me a Coffee](https://buymeacoffee.com/alcas20acr).

**BTC (BSC Network)** `0x2f265261e7216a356b9c6eae204f10ace58d66c9`
