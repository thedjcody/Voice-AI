"""Regresión de la cola de descargas, metadatos, idiomas y rutas de síntesis."""

import ast
import queue
import shutil
import string
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from voice_ai import downloads
from voice_ai.catalog import PACKAGES
from voice_ai.config import DEFAULT_MEDIA, PROJECT
from voice_ai.download_queue import DownloadQueue
from voice_ai.generation import GenerationMixin
from voice_ai.hardware import GIB
from voice_ai.languages import language_summary, model_languages
from voice_ai.metadata import read_wav_info
from voice_ai.models import catalog_profile, model_request_options, synthesis_task, synthesis_uses
from voice_ai.queue_manager import QueueMixin
from voice_ai.translations import PACKS, set_ui_language
from voice_ai.voice_guidance import TAG_GUIDES, TIPS


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.events = queue.Queue()
        self.queue = DownloadQueue(self.events.put, Mock())
        self.enterContext(patch.object(downloads, "installed", return_value=False))
        self.names = list(PACKAGES)[:3]

    def test_cancel_active_and_waiting(self):
        started = threading.Event()
        calls = []

        def install(name, cancel, report):
            calls.append(name)
            if name == self.names[0]:
                started.set()
                if cancel.wait(4):
                    raise downloads.Cancelled()
            else:
                report(123, 200, False)

        with patch.object(downloads, "install", install), patch.object(downloads, "remove") as remove:
            for name in self.names * 2:
                self.queue.add(name)
            self.assertTrue(started.wait(2))
            self.assertEqual(calls, self.names[:1])
            self.queue.cancel(self.names[1])
            self.queue.cancel(self.names[0])
            while self.queue.tasks:
                self.events.get(timeout=3)()
            self.assertEqual(calls, self.names[::2])
            self.assertEqual(self.queue.last[1], "Modelo instalado")
            remove.assert_called_once_with(self.names[0], partial=True)

    def test_queue_continues_on_error(self):
        with patch.object(downloads, "install", side_effect=[OSError("disk"), None]):
            for name in self.names[:2]:
                self.queue.add(name)
            self.events.get(timeout=3)()
            self.assertEqual(self.queue.last[2], "disk")
            self.assertEqual(self.queue.active.name, self.names[1])
            self.events.get(timeout=3)()
            self.assertFalse(self.queue.tasks)

    def test_reject_unexpected_range(self):
        with patch.object(downloads._connections, "session", create=True) as session:
            response = session.get.return_value.__enter__.return_value
            response.status_code = 206
            response.headers = {"Content-Range": "bytes 10-19/20"}
            with self.assertRaises(OSError):
                downloads._transfer("https://example.invalid", 0, 10, 20, Mock(), Mock())
            response.iter_content.assert_not_called()

    def test_parallelism(self):
        self.assertEqual(len(downloads._pieces(48 * downloads.BLOCK)), 12)
        self.assertEqual(downloads._pieces(19000), [(0, 19000)])


class ModelTests(unittest.TestCase):
    def test_catalog_and_dual_modes(self):
        for name in PACKAGES:
            profile = catalog_profile(name)
            uses = synthesis_uses(profile)
            self.assertTrue(uses and set(uses) <= {"Clonación", "Diseño de voz"}, name)
            langs = model_languages(profile, name)
            self.assertTrue(langs, name)
            self.assertFalse({"auto", "multilingual"}.intersection(langs))
            if len(uses) == 2:
                with self.subTest(name=name):
                    self.assertEqual(synthesis_task(profile, dict(voice_mode="design")), "vdes")
                    self.assertEqual(synthesis_task(profile, dict(voice_mode="clone")), "clon")
        self.assertNotIn("qwen3-tts-12hz-1.7b-customvoice-bf16.gguf", PACKAGES)
        self.assertEqual(synthesis_uses(catalog_profile("irodori-tts-v5-small-mf-q8_0.gguf")), ("Clonación",))
        fire = catalog_profile("fireredtts3-instruct-orig.gguf")
        self.assertEqual(
            model_request_options(fire, dict(voice_mode="design"))["template_name"], "voice_design"
        )
        self.assertEqual(
            model_request_options(fire, dict(voice_mode="clone"))["template_name"], "instruct_tts"
        )

    def test_memory_prompt(self):
        app = QueueMixin()
        app.modals = Mock()
        app.moe_disk_var = Mock()
        app.modals.askyesno.return_value = True
        path = Mock()
        path.stat.return_value.st_size = 8 * GIB
        gpu = SimpleNamespace(name="gpu", dedicated=4 * GIB)
        cfg = dict(moe_disk_experts=False)
        app._check_model_memory(cfg, gpu, path, "voxcpm2")
        app.modals.askyesno.assert_not_called()
        app.modals.showwarning.assert_called_once()
        app._check_model_memory(cfg, gpu, path, "fish_drama3")
        self.assertTrue(cfg["moe_disk_experts"])
        app.moe_disk_var.set.assert_called_once_with(True)

    def test_supported_languages_independent_of_system(self):
        set_ui_language("es")
        with patch("voice_ai.languages.system_language", return_value="pt-br"):
            name = "omnivoice-q8_0.gguf"
            self.assertEqual(
                language_summary(catalog_profile(name), name),
                "Inglés, Portugués, Francés, Ruso, Español  +641",
            )
            name = "english-2m-f32.gguf"
            self.assertEqual(language_summary(catalog_profile(name), name), "Inglés")
            name = "index-tts2-f16.gguf"
            self.assertEqual(model_languages(catalog_profile(name), name), ("zh", "en"))

    def test_translation_files(self):
        keys = set(TIPS.values()) | {guide.help for guide in TAG_GUIDES.values()}
        for path in (PROJECT / "voice_ai").rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "tr" and node.args:
                    keys.update(
                        n.value
                        for n in ast.walk(node.args[0])
                        if isinstance(n, ast.Constant) and isinstance(n.value, str)
                    )

        def fields(value):
            return sorted((name, spec) for _, name, spec, _ in string.Formatter().parse(value) if name)

        for lang in PACKS:
            pack = PACKS[lang]
            self.assertFalse(keys - pack["strings"].keys())
            self.assertEqual(pack["strings"].keys(), PACKS["es"]["strings"].keys())
            self.assertEqual(pack["languages"].keys(), PACKS["es"]["languages"].keys())
            for key, value in pack["strings"].items():
                self.assertTrue(value.strip(), (lang, key))
                self.assertEqual(fields(key), fields(value), (lang, key))

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg")
    def test_instructions_survive_wav_round_trip(self):
        with tempfile.TemporaryDirectory(dir=PROJECT / "build") as tmp:
            recording = Path(tmp) / "voice.wav"
            shutil.copyfile(DEFAULT_MEDIA / "Man.wav", recording)
            style = "Voz cálida\nRitmo lento = 0.9; 日本語"
            job = {"cfg": {"instructions": style, "ffmpeg": "ffmpeg"}}
            GenerationMixin()._tag_final_wav(job, recording, "Lectura", 2, [23])
            info = read_wav_info(recording)
            self.assertEqual(info["instructions"], style)
            self.assertEqual(info["text"], "Lectura")
