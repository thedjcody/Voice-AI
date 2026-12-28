# Changelog

## [2.0.3](https://github.com/thedjcody/Voice-AI/releases/tag/v2.0.3)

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
