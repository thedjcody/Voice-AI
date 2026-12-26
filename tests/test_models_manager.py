"""Pruebas del catálogo y del ciclo de vida de una descarga, con GGUF de prueba."""

import hashlib
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from voice_ai import downloads
from voice_ai.catalog import PACKAGES, REVISIONS, file_url
from voice_ai.config import PROJECT
from voice_ai.models import MODEL_CATALOG, MODEL_PROFILES, model_profile_key
from voice_ai.model_profiles import CPU_FAMILIES


class CatalogTests(unittest.TestCase):
    def test_every_variant_has_a_profile_and_a_pinned_source(self):
        self.assertEqual(sum(x["family"] == "fish_drama3" for x in PACKAGES.values()), 6)
        for name, package in PACKAGES.items():
            with self.subTest(model=name):
                self.assertIn(name, MODEL_CATALOG)
                profile = MODEL_PROFILES[model_profile_key(str(downloads.MODELS / name))]
                self.assertEqual(profile["family"], package["family"])
                self.assertIn(profile["task"], {"tts", "clon", "vdes"})
                for item in package["files"]:
                    self.assertTrue(item["size"] > 0)
                    self.assertRegex(item["sha256"], r"^[a-f0-9]{64}$")
                    self.assertTrue(
                        any(f"/resolve/{rev}/" in file_url(name, item) for rev in REVISIONS.values())
                    )

    def test_engines_register_every_family(self):
        loaders = {}
        for variant in ("v099", "cpu"):
            cwd = PROJECT / "engine" / variant
            exe = cwd / "audiocpp_cli.exe"
            if not exe.is_file():
                self.skipTest("Motores de Windows disponibles al compilar el instalador")
            raw = subprocess.check_output([str(exe), "--list-loaders"], cwd=cwd, text=True, timeout=30)
            loaders[variant] = dict(line.split(": ", 1) for line in raw.splitlines() if ": " in line)
        for name, package in PACKAGES.items():
            with self.subTest(model=name):
                family = package["family"]
                self.assertIn(
                    MODEL_PROFILES[model_profile_key(str(downloads.MODELS / name))]["task"] + " (offline",
                    loaders["cpu" if family in CPU_FAMILIES else "v099"][family],
                )


class DownloadTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=PROJECT / "build")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.name = "kale-tts-1-nano-f32.gguf"
        self.content = b"GGUF" + bytes(range(256)) * 33000
        data = dict(
            path=f"test/{self.name}", size=len(self.content), sha256=hashlib.sha256(self.content).hexdigest()
        )
        sidecar = b"example voice"
        self.sidecar = sidecar
        auxiliary = dict(
            path="test/embeddings/default.safetensors",
            size=len(sidecar),
            sha256=hashlib.sha256(sidecar).hexdigest(),
        )
        self.enterContext(patch.object(downloads, "MODELS", self.root))
        self.enterContext(patch.dict(PACKAGES, {self.name: dict(family="kale_tts", files=[data, auxiliary])}))
        self.cancel = threading.Event()
        self.seen = []

    def serve(self, url, start, end, total, write, check):
        self.seen.append((url, start, end))
        check()
        blob = self.content if url.endswith(".gguf") else self.sidecar
        write(blob[start:end])

    def test_install_and_safe_deletion(self):
        with patch.object(downloads, "_transfer", self.serve):
            path = downloads.install(self.name, self.cancel, lambda *_: None)
        self.assertGreater(len([x for x in self.seen if x[0].endswith(".gguf")]), 1)
        self.assertEqual(path.read_bytes(), self.content)
        self.assertEqual((path.parent / "embeddings/default.safetensors").read_bytes(), self.sidecar)
        self.assertTrue(downloads.installed(self.name))
        (path.parent / "private.txt").write_text("keep")
        downloads.remove(self.name)
        self.assertFalse(downloads.installed(self.name))
        self.assertTrue((path.parent / "private.txt").is_file())

    def test_resume_uses_completed_ranges(self):
        def interrupt(*args):
            self.serve(*args)
            self.cancel.set()

        with patch.object(downloads, "WORKERS", 1), patch.object(downloads, "_transfer", interrupt):
            with self.assertRaises(downloads.Cancelled):
                downloads.install(self.name, self.cancel, lambda *_: None)
        self.assertFalse(downloads.installed(self.name))
        self.assertEqual(len(self.seen), 1)
        first = self.seen.pop()
        self.cancel.clear()
        with patch.object(downloads, "WORKERS", 1), patch.object(downloads, "_transfer", self.serve):
            path = downloads.install(self.name, self.cancel, lambda *_: None)
        self.assertNotIn(first, self.seen)
        self.assertEqual(path.read_bytes(), self.content)

    def test_resume_from_inside_a_range(self):
        def interrupted(url, start, end, total, write, check):
            write(self.content[start : start + 4096])
            self.cancel.set()
            check()

        with patch.object(downloads, "WORKERS", 1):
            with patch.object(downloads, "_transfer", interrupted), self.assertRaises(downloads.Cancelled):
                downloads.install(self.name, self.cancel, lambda *_: None)
            self.cancel.clear()
            with patch.object(downloads, "_transfer", self.serve):
                result = downloads.install(self.name, self.cancel, lambda *_: None)
        self.assertEqual(self.seen[0][1], 4096)
        self.assertEqual(result.read_bytes(), self.content)

    def test_bad_hash_never_publishes(self):
        def corrupt(url, start, end, total, write, check):
            write(bytes(end - start))

        with patch.object(downloads, "_transfer", corrupt):
            with self.assertRaisesRegex(OSError, "SHA-256"):
                downloads.install(self.name, self.cancel, lambda *_: None)
        self.assertFalse(downloads.installed(self.name))
        self.assertFalse(downloads.folder(self.name, partial=True).joinpath(self.name).exists())

    def test_existing_model_without_receipt_cannot_be_removed(self):
        folder = downloads.folder(self.name)
        folder.mkdir()
        target = folder / self.name
        target.write_bytes(self.content)
        with self.assertRaises(OSError):
            downloads.remove(self.name)
        self.assertTrue(target.is_file())
