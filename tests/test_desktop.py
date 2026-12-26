"""Exercise the real Tk layout and queue. The simulated server returns temporary PCM."""

import json
import os
import shutil
import tempfile
import time
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from voice_ai.config import DEFAULTS, DEFAULTS_VERSION, PROJECT
from voice_ai.metadata import read_wav_info
from voice_ai.models import MODEL_CATALOG, MODEL_PROFILES
from voice_ai.ui.main_window import VoiceAIApp


@unittest.skipUnless(os.name == "nt" and shutil.which("ffmpeg"), "Windows desktop and FFmpeg")
class DesktopTests(unittest.TestCase):
    def test_generation_and_seek(self):
        (PROJECT / "build").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=PROJECT / "build") as directory:
            root = Path(directory)
            models = root / "models"
            models.mkdir()
            choices = {}
            for name, (profile, _) in MODEL_CATALOG.items():
                if not profile.startswith("gguf:"):
                    choices.setdefault(profile, name)
            for name in choices.values():
                (models / name).touch()
            ref = root / "ref.wav"
            with wave.open(str(ref), "wb") as audio:
                audio.setparams((1, 2, 24000, 0, "NONE", "NONE"))
                audio.writeframes(b"\0\0" * 12000)
            cfg = dict(
                DEFAULTS,
                defaults_version=DEFAULTS_VERSION,
                model=str(models),
                model_file=choices["higgs"],
                voice_ref=str(ref),
                reference_text="Reference",
                voice_instructions="Calm and warm.",
                saved_dir=str(root / "saved"),
                out_dir=str(root / "exports"),
                longform_chunking=True,
                words_per_chunk="5",
                notify_sound_path="none",
            )
            file = root / "settings.json"
            file.write_text(json.dumps(cfg), encoding="utf8")
            errors = []

            with (
                patch("voice_ai.preferences.CONFIG_FILE", file),
                patch("voice_ai.ui.modals.ModalManager.askyesno", return_value=True),
                patch("voice_ai.downloads.MODELS", root / "managed_models"),
                patch.object(VoiceAIApp, "_position_window", lambda self: self.withdraw()),
                patch.object(VoiceAIApp, "report_callback_exception", lambda self, *a: errors.append(a)),
                patch(
                    "voice_ai.ui.modals.ModalManager.showerror", side_effect=lambda *a, **kw: errors.append(a)
                ),
                patch(
                    "voice_ai.ui.modals.ModalManager.showwarning",
                    side_effect=lambda *a, **kw: errors.append(a),
                ),
            ):
                app = VoiceAIApp()
                try:

                    def start(cfg, wanted, **kwargs):
                        if wanted():
                            app.server._signature = app.server._plan(cfg)[3]
                            app.server.ready = True

                    app.server.start = start
                    app.server.running = lambda: app.server.ready
                    app.server.generate = lambda *_: ref.read_bytes()
                    self.assertEqual(set(choices), {p for p in MODEL_PROFILES if not p.startswith("gguf:")})
                    for lang in ("pt", "en", "es"):
                        app.ui_lang_var.set(lang)
                        app._apply_language()
                    self.assertFalse(hasattr(app, "theme_btn"))
                    self.assertEqual(app._t()["bg"], "#0e0f15")
                    for profile, name in choices.items():
                        app.model_file_var.set(name)
                        app._sync_model_ui()
                        settings = app._collect_settings()
                        self.assertEqual(settings["profile"], profile)
                        self.assertTrue(app._check_environment(settings, 1), errors)
                        self.assertEqual(Path(settings["server_exe"]).name, "audiocpp_server.exe")
                        self.assertEqual(app._server_request(settings, "Example", 5)["seed"], 5)
                        app.server._plan(settings)
                    app.model_file_var.set(choices["higgs"])
                    app._sync_model_ui()
                    app._set_script("Uno dos tres cuatro cinco. Seis siete.")
                    app._start_generation()
                    deadline = time.monotonic() + 12
                    while (app.is_running or not app.waveform.peaks) and time.monotonic() < deadline:
                        app.update()
                        time.sleep(0.02)
                    self.assertFalse(errors, errors)
                    self.assertFalse(app.is_running)
                    self.assertEqual(len(app.generated_files), 1)
                    self.assertGreater(len(app.waveform.peaks), 10)
                    self.assertAlmostEqual(app.player_duration, 1.15, places=3)
                    self.assertIn("×", app._speed_value)
                    self.assertEqual(
                        read_wav_info(app.generated_files[0])["text"],
                        "Uno dos tres cuatro cinco. Seis siete.",
                    )
                    event = SimpleNamespace(widget=SimpleNamespace(winfo_width=lambda: 200), x=100)
                    app.waveform.press(event)
                    app.waveform.release(event)
                    self.assertAlmostEqual(app.player_position, app.player_duration / 2, places=2)
                    self.assertFalse(errors, errors)
                finally:
                    for timer in app.tk.call("after", "info"):
                        app.tk.call("after", "cancel", timer)
                    app._on_close()
