"""Tests use synthetic audio, an isolated output folder and a simulated backend."""

import json
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from voice_ai.audio_processing import (
    WAV_CODECS,
    concat_wavs_with_pause,
    save_server_wav,
    wav_duration_seconds,
    wav_is_complete,
)
from voice_ai.config import JOB_MANIFEST, PROJECT, TEMP_ROOT_NAME
from voice_ai.jobs import job_part_path
from voice_ai.models import drama3_session_options
from voice_ai.metadata import read_wav_info, write_wav_tags
from voice_ai.monitor import speed
from voice_ai.text import parse_number, split_text_chunks
from voice_ai.ui.library import owned_output
from voice_ai.ui.main_window import VoiceAIApp
from voice_ai.ui.waveform import read_peaks


def write_pcm(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as f:
        f.setparams((1, 2, 44100, 0, "NONE", "NONE"))
        f.writeframes(b"\x00\x00" * 11025 + b"\x00\x40" * 11025)


class TempCase(unittest.TestCase):
    def setUp(self):
        (PROJECT / "build").mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=PROJECT / "build")
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)


class CoreTests(unittest.TestCase):
    def test_settings_validation(self):
        for invalid in ["NaN", "inf", "-inf", ""]:
            with self.assertRaises(ValueError):
                parse_number(invalid, "top_p")
        with self.assertRaises(ValueError):
            parse_number("2.5", "threads", int)
        self.assertEqual(parse_number("0,8", "top_p"), 0.8)

    def test_tags(self):
        text = "Uno. [susurro] Dos. [grito] Tres."
        self.assertEqual(split_text_chunks(text, 45, True), ["Uno.", "[susurro] Dos.", "[grito] Tres."])
        self.assertEqual(split_text_chunks(text, 45, False), [text])

    def test_models_are_separated(self):
        self.assertNotEqual(
            drama3_session_options({"moe_disk_experts": False}),
            drama3_session_options({"moe_disk_experts": True}),
        )

    def test_speed(self):
        self.assertEqual(speed(30, 10), "3.00×")
        self.assertEqual(speed(11, 0), "—")


class BatchTests(TempCase):
    def setUp(self):
        super().setUp()
        a = self.app = object.__new__(VoiceAIApp)
        a.cancel_event = threading.Event()
        a.modals = Mock()
        a._active_job_dirs = set()
        a._running_jobs = []
        a.job_queue = []
        a._next_server = None
        a.is_running = a._closing = a._halt_queue = False
        a.server_wanted = a._batch_server_lost = False
        a.audio_info = {}
        a.audio_previews = {}
        a.meta_lock = threading.RLock()
        a._post = lambda f: f()
        a.seed_var = SimpleNamespace(get=lambda: "42", set=Mock())
        a.out_dir_var = SimpleNamespace(get=lambda: str(self.folder))
        for key in (
            "_tick_timer",
            "_append_log",
            "_refresh_library",
            "_refresh_pending_jobs",
            "_finish_timer",
            "_sync_gen_buttons",
            "_play_notify_sound",
            "_save_config",
            "_stop_playback",
            "_saved_is_output",
            "_set_speed",
            "gen_btn",
        ):
            setattr(a, key, Mock(return_value=False))

    def job(self, text, count=2, mode="increment"):
        cfg = dict(
            out_dir=self.folder,
            profile="drama3",
            model_file="demo.gguf",
            model=".",
            use_sequence=True,
            seed=42,
            fixed_seed=True,
            post_mode=mode,
            cleanup_temp=True,
            pause=0.15,
            ffmpeg="ffmpeg",
            out_format="pcm16",
            t0=time.perf_counter(),
        )
        return self.app._new_job(text, [text] * count, cfg)

    def test_increment(self):
        jobs = [self.job("A", 1), self.job("B", 2), self.job("C", 1)]
        self.app._assign_job_seeds(jobs)
        self.assertEqual([j["seeds"] for j in jobs], [[42], [43, 44], [45]])
        self.assertEqual(jobs[-1]["final_seed"], 46)

    def test_randomize(self):
        jobs = [self.job("A", 1, "randomize"), self.job("B", 1, "randomize")]
        with patch("voice_ai.queue_manager.random.randint", side_effect=[64, 123]):
            self.app._assign_job_seeds(jobs)
        self.assertEqual([j["seeds"] for j in jobs], [[42], [64]])
        self.assertEqual(jobs[1]["final_seed"], 123)

    def test_fixed_and_resume(self):
        jobs = [self.job("A", 2, "fixed"), self.job("B", 1)]
        jobs[1]["seeds"] = [666]
        self.app._assign_job_seeds(jobs)
        self.assertEqual([j["seeds"] for j in jobs], [[42, 42], [666]])

    def test_stop_batch_retains_order_and_restores_unstarted(self):
        a = self.app
        jobs = [self.job(t) for t in "ABC"]
        a._assign_job_seeds(jobs)
        a._active_job_dirs = {a._dir_key(j["dir"]) for j in jobs}
        a.job_queue.append(self.job("D"))
        a._running_jobs = jobs

        def stop(batch, pending, *_):
            write_pcm(job_part_path(jobs[0]["dir"], 0))
            a._stop_generation()

        a._run_server_parts = stop
        with patch.object(a.modals, "showerror") as error:
            a._run_batch_worker(jobs)
            error.assert_not_called()
        self.assertEqual([j["text"] for j in a.job_queue], list("BCD"))
        self.assertEqual([j["text"] for j in a._scan_pending_jobs()], ["A"])
        a._active_job_dirs.clear()
        self.assertEqual({j["text"] for j in a._scan_pending_jobs()}, set("ABC"))

    def test_cancel_retry_never_consumes_original(self):
        a = self.app
        job = self.job("A")
        a._assign_job_seeds([job])
        a._write_manifest(job)
        folder = job["dir"]
        first = job_part_path(folder, 0)
        write_pcm(first)
        original = first.read_bytes()
        manifest = (folder / JOB_MANIFEST).read_bytes()
        retry = dict(job, retry_index=0, seeds=[998, 43])
        a._stage_retry(retry)
        a._write_manifest(retry)
        a.cancel_event.set()
        a._settle_job_dir(retry)
        self.assertEqual(first.read_bytes(), original)
        self.assertEqual((folder / JOB_MANIFEST).read_bytes(), manifest)
        self.assertFalse(retry["dir"].exists())

    def test_wrong_environment_does_not_delete_original(self):
        a = self.app
        job = self.job("A")
        a._assign_job_seeds([job])
        a._write_manifest(job)
        path = job_part_path(job["dir"], 0)
        write_pcm(path)
        a._rd_selected_job = lambda: job
        a._rd_block_index = lambda: 0
        a._server_port = lambda: 9877
        a._rd = {"win": None}
        a.player_source_wav = None
        a._check_environment = lambda *_: False
        with patch.object(a.modals, "askyesno", return_value=True):
            a._rd_regenerate()
        self.assertTrue(wav_is_complete(path))
        self.assertEqual(job["seeds"], [42, 43])

    def test_mass_delete_preserves_foreign_and_modified_files(self):
        a = self.app
        ours, changed, foreign = [self.folder / (s + ".wav") for s in ("ours", "changed", "other")]
        a.generated_files = [ours, changed, foreign]
        for path in a.generated_files:
            write_pcm(path)
        for path in (ours, changed):
            a._record_audio_preview(self.folder, path.name, "text")
        changed.write_bytes(b"replaced")
        self.assertTrue(owned_output(ours, self.folder, a.audio_info[str(ours)]))
        with patch.object(a.modals, "askyesno", return_value=True):
            a._delete_all_audios()
        self.assertFalse(ours.exists())
        self.assertTrue(changed.exists() and foreign.exists())

    def test_cleanup_does_not_remove_unknown_content(self):
        path = self.folder / TEMP_ROOT_NAME / "job_old" / "foreign.wav"
        write_pcm(path)
        self.app._sweep_temp(self.folder)
        self.assertTrue(path.exists())


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requires FFmpeg and ffprobe")
class AudioTests(TempCase):
    def setUp(self):
        super().setUp()
        self.sample = self.folder / "prueba de voz.wav"
        write_pcm(self.sample)

    def test_waveform(self):
        peaks = read_peaks(self.sample, "ffmpeg", threading.Event(), 80)
        self.assertEqual(len(peaks), 80)
        self.assertLess(peaks[0], 0.001)
        self.assertGreater(peaks[-1], 0.45)

    def test_tags(self):
        write_wav_tags("ffmpeg", self.sample, {"title": "Prueba", "comment": "Semilla: 42\nTexto:\n¡Hola!"})
        tags = read_wav_info(self.sample)
        self.assertEqual(tags["seed"], "42")
        self.assertEqual(tags["text"], "¡Hola!")

    def test_server_wav(self):
        for policy in ("lookahead", "hard_clip"):
            cfg = dict(out_format="pcm24", peak_policy=policy, ceiling_dbfs=-1, ffmpeg="ffmpeg")
            out = self.folder / f"{policy}.wav"
            save_server_wav(cfg, self.sample.read_bytes(), out)
            self.assertTrue(wav_is_complete(out))

    def test_format_and_pause(self):
        for fmt, codec in WAV_CODECS.items():
            with self.subTest(fmt=fmt):
                part = self.folder / f"bloque_{fmt}.wav"
                subprocess.run(
                    ["ffmpeg", "-v", "error", "-i", str(self.sample), "-c:a", codec, str(part)], check=True
                )
                out = self.folder / f"final_{fmt}.wav"
                concat_wavs_with_pause("ffmpeg", [part, part], 0.15, out, self.folder, 44100, fmt)
                meta = json.loads(
                    subprocess.check_output(
                        [
                            "ffprobe",
                            "-v",
                            "error",
                            "-show_entries",
                            "stream=codec_name,sample_rate",
                            "-of",
                            "json",
                            str(out),
                        ]
                    )
                )["streams"][0]
                self.assertEqual(meta["codec_name"], codec)
                self.assertEqual(meta["sample_rate"], "44100")
                self.assertAlmostEqual(wav_duration_seconds(out), 1.15, places=4)


if __name__ == "__main__":
    unittest.main()
