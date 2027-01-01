# Changelog

## [2.0.9](https://github.com/thedjcody/Voice-AI/releases/tag/v2.0.9)

- Added experimental ZONOS3-Small Q4 and Q8 support with automatic TTS, voice cloning and voice design.
- Added per-model RAM Trim and adjustable ZONOS3 MoE expert cache (16–256).
- Organized downloaded models by family, with automatic migration and reuse of verified shared files.
- Improved model-specific generation compatibility after a functional audit of 138 variants.
- Added predefined Libra-TTS styles and six OmniVoice design attributes; simplified OmniVoice cloning.
- Fixed generation configuration when switching models or modes, including voice description validation.
- Improved compact generation controls for selected TTS models.
- Improved responsive layouts and control sizing across supported resolutions and DPI scales.
- Improved memory warnings based on detected VRAM, with guidance on RAM Trim and compatible MoE Disk models.
- Redesigned the download queue with compact, aligned progress controls.
- Minor bug fixes.

## [2.0.8](https://github.com/thedjcody/Voice-AI/releases/tag/v2.0.8)

- Added a localized changelog preview before downloading future updates.
- Fixed voice profile selection in queued voice-cloning jobs, including recovery of missing profiles.
- Disabled the Generate button when both the text field and generation queue are empty.
- Added microphone recording when creating voice profiles, with manual reference transcription.
- Added verified alternative download sources for eligible models after repeated primary-source failures.
- Improved the adaptive interface for different display sizes and DPI scales.
- Added persistent waveform caching and smoother switching between generated audios.

## 2.0.7

- Updated audio.cpp to v0.9.10-preview.
- Added document import (PDF, EPUB, DOC, DOCX, TXT and more).
- Added text splitting by periods or paragraphs for voice cloning, with smoother audio transitions between generated segments.
- Added model-specific token limits, with a minimum of 128 and individually saved settings.
- Added a configurable default folder for saving generated audio.
- Improved voice profile creation and TTS instruction compatibility.
- Language selectors now display each language in its native name.
- Model license links now point directly to official sources.
- Improved update cleanup and fixed minor bugs.

## [2.0.6](https://github.com/thedjcody/Voice-AI/releases/tag/v2.0.6)

- Added 26 TTS variants with built-in or fixed voices and model-specific controls.
- Added a TTS filter and audio library mode; TTS recordings cannot create voice profiles or reuse instructions.
- Added support for cumulative incremental updates from 2.0.6 onward.

## 2.0.5

- Minor bug fixes.
- Fixed an issue where queued texts were not generated after the current text.

## 2.0.4

- Generation progress shows elapsed time and text blocks next to the backend.
- The audio library highlights generation time in green and identifies voice cloning or voice design.
- The generation queue supports editing pending text and closes when cleared.
- Model downloads and generation jobs are separate; unrelated models can be removed without interrupting downloads.
- Server startup is protected and shutdown requires confirmation.
- Profile, download, and deletion dialogs have been simplified and reorganized.
- MoE Disk is restricted to compatible Drama 3 models, with VRAM warnings.
- Only one application instance can run at a time.
- The Split section explains how to divide long text into blocks; technical guidance remains available.
- Removed redundant tooltips from primary controls and the duplicate MoE Disk explanation.
- Future updates automatically reopen the app and show the release changelog once.

## 2.0.3

- Match the main text editor font size to the voice description, substantially enlarge the description field, and put the localized model guidance inside the field as placeholder text.
- Simplify both profile creation entry points, align the Profiles and Create Profile dialogs, and place playback directly between Choose file and Create profile.
- Show the localized server-on status and the complete active model name.
- Display the word count without the character count in the main text editor.
- Move the voice language selector beside the seed controls and place the tag guide immediately before the seed test button.
- Correct Generate so it uses the selected model instead of resuming a paused job from a different model; keep the old jobs in the queue.
- Replace Generate with Cancel while a generation is running, remove the separate generation row and last-generation time, and retain live batch progress in the queue.
- Keep adaptive voice models loaded when switching between cloning and voice design; choose the conditioning per request rather than restarting the server.
- Show the update notification once per session; dismissing or postponing it suppresses automatic reminders until restart while manual checks remain available.

## 2.0.2

- Minor bug fixes.
- Added an integrated automatic update system.

## 2.0.1

- Minor bug fixes.
- Improved interface translations and completed localized tooltips in all 101 interface languages.

## 2.0.0

Voice AI moves to Rust on Windows, powered by [audio.cpp](https://github.com/0xShug0/audio.cpp). The installer and portable edition both include the speech engine. Python is no longer required to run the app.

### Voice creation and generation

- Preview a reference before saving a profile, or create one directly from a Voice Design recording.
- Queue scripts with individual seeds, compare up to 50 variations and track elapsed time across a batch.
- Name WAV files from the first five words and reuse text, instructions and seeds from the library.
- Seek on the waveform and press Space to play or pause a selected recording.

### Models, downloads and hardware

- Browse 112 variants, filter by task and check languages, licenses and GPU memory requirements.
- Download in parallel parts with SHA-256 verification. Pause to keep progress or cancel to remove partial files.
- Run multiple instances with separate server ports. View live logs in the editor and configure CPU, Vulkan, CUDA or HIP.

### Interface and storage

- Added 101 interface locales, searchable language lists and contextual help.
- Added an optional desktop shortcut and a configurable installation folder.
- The installer keeps its data in `%LOCALAPPDATA%\\Voice AI Rust`; the portable edition stores data beside the executable.
- Before uninstalling the MSI, close the application and back up the entire data folder outside the installation location. Uninstall removes local recordings, profiles and downloaded models. The legacy Python library is not imported automatically.

## 1.2.1

- Restored missing default voices and notification audio after upgrades.

## 1.2.0

- Added the model manager, background downloads, voice profiles, multilingual controls and local generation queues.
