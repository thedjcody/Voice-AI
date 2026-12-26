import tempfile
import unittest
from pathlib import Path

from voice_ai.config import PROJECT
from voice_ai.profile_audio import copy_profile_audio, source_identity


class ProfileAudioTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=PROJECT / "build")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "profiles"

    def test_filename_collisions_keep_each_source_and_each_profile(self):
        source_a = self.root / "one.wav"
        source_b = self.root / "two.wav"
        source_a.write_bytes(b"first")
        source_b.write_bytes(b"second")
        a = copy_profile_audio(source_a, self.folder, "Ana?", source_identity(source_a))
        b = copy_profile_audio(source_b, self.folder, "Ana*", source_identity(source_b))
        self.assertNotEqual(a, b)
        self.assertEqual(a.read_bytes(), source_a.read_bytes())
        self.assertEqual(b.read_bytes(), source_b.read_bytes())

    def test_replace_source_rejects_the_stale_selection(self):
        source = self.root / "generated.wav"
        source.write_bytes(b"old")
        identity = source_identity(source)
        source.write_bytes(b"new file")
        with self.assertRaises(OSError):
            copy_profile_audio(source, self.folder, "Voice", identity)
        self.assertEqual(source.read_bytes(), b"new file")
        self.assertEqual(list(self.folder.glob("*.wav")), [])
