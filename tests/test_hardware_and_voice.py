import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from voice_ai.desktop import single_instance
from voice_ai.generation import GenerationMixin
from voice_ai.hardware import Adapter, Device, GIB, assess_memory, parse_devices, resolve_route
from voice_ai.models import catalog_profile, model_request_options
from voice_ai.voice_guidance import guidance, guidance_badges


class HardwareTests(unittest.TestCase):
    def setUp(self):
        self.gpus = {
            "integrated": Adapter("AMD Radeon 760M Graphics", 0x1002, True, 2 * GIB, 10 * GIB),
            "amd": Adapter("AMD Radeon RX 9070", 0x1002, False, 16 * GIB, 12 * GIB),
            "nvidia": Adapter("NVIDIA GeForce RTX 5070", 0x10DE, False, 12 * GIB, 12 * GIB),
        }

    def test_auto_uses_specific_hardware_with_vulkan_fallback(self):
        old = Path("configured.exe")
        igpu = self.gpus["integrated"]
        for adapter, expected in [(igpu, "vulkan"), (self.gpus["amd"], "hip"), (self.gpus["nvidia"], "cuda")]:
            with self.subTest(adapter=adapter):

                def detect(path):
                    if path == old:
                        return (
                            Device("vulkan", "0", igpu.name, "IGPU"),
                            Device("vulkan", "1", adapter.name, "GPU"),
                        )
                    if Path(path).parent.name == expected and expected != "vulkan":
                        return (Device(expected, "2", adapter.name, "GPU"),)
                    return ()

                with patch("voice_ai.hardware.detect_server", side_effect=detect):
                    route = resolve_route(old, "auto", "0", available=(adapter,))
                    self.assertEqual(route.device.backend, expected)
                    self.assertEqual(route.adapter, adapter)
        amd = self.gpus["amd"]
        with patch(
            "voice_ai.hardware.detect_server",
            side_effect=lambda path: (Device("vulkan", "1", amd.name, "GPU"),) if path == old else (),
        ):
            self.assertEqual(resolve_route(old, "auto", "0", available=(igpu, amd)).device.index, "1")
            self.assertIsNone(resolve_route(old, "rocm", "0", available=(amd,)))

    def test_rocm_is_canonical_hip_and_capacity_is_per_gpu(self):
        adapter = self.gpus["amd"]
        devices = parse_devices('ROCm:1 "AMD Radeon RX 9070" [GPU]\nCUDA:0 "Other" [GPU]')
        with patch("voice_ai.hardware.detect_server", return_value=devices):
            route = resolve_route("server_exe.exe", "rocm", "1", available=(adapter,))
            self.assertEqual(route.device.backend, "hip")
            self.assertEqual(route.device.index, "1")
        self.assertEqual(assess_memory(13 * GIB, adapter), "VRAM ajustada")
        self.assertEqual(assess_memory(17 * GIB, adapter), "Supera la VRAM dedicada")
        self.assertEqual(assess_memory(29 * GIB, adapter), "Supera VRAM y memoria compartida")
        self.assertEqual(assess_memory(29 * GIB, adapter, cpu=True), "CPU")

    @unittest.skipUnless(os.name == "nt", "Windows mutex")
    def test_only_one_process_can_acquire_the_gui_mutex(self):
        name = "Local\\VoiceAI.Test." + uuid4().hex
        command = (
            "from voice_ai.desktop import single_instance\n"
            f"with single_instance({name!r}) as acquired: print(acquired)"
        )
        with single_instance(name) as primary:
            self.assertTrue(primary)
            result = subprocess.check_output([sys.executable, "-B", "-c", command], text=True, timeout=12)
            self.assertEqual(result.strip(), "False")
        result = subprocess.check_output([sys.executable, "-B", "-c", command], text=True, timeout=12)
        self.assertEqual(result.strip(), "True")


class GuidanceTests(unittest.TestCase):
    def test_guides_match_the_checkpoint(self):
        drama = catalog_profile("drama-3-backbone-8bit-experts-q2_k.gguf")
        fish = catalog_profile("fish-audio-s2-pro-q8_0.gguf")
        qwen = catalog_profile("qwen3-tts-12hz-1.7b-voicedesign-bf16.gguf")
        self.assertIn("[laughs]", guidance(drama).tags)
        self.assertTrue(guidance(fish).custom_tags)
        self.assertFalse(guidance(fish).tags)
        self.assertEqual(guidance_badges(qwen), ("Instrucciones personalizadas",))

    def test_irodori_reference_uses_style_instruct(self):
        name = "irodori-tts-v5-small-q8_0.gguf"
        profile = catalog_profile(name)
        cfg = dict(
            profile=f"gguf:{name}",
            voice_ref="voice.wav",
            reference_text="reference",
            instructions="ゆっくり穏やかに話す。",
        )
        self.assertEqual(model_request_options(profile, cfg)["style_instruct"], cfg["instructions"])
        self.assertNotIn("style_instruct", model_request_options(profile, dict(cfg, voice_ref="")))
        request = GenerationMixin()._server_request(cfg, "こんにちは", 1)
        self.assertEqual(request["options"]["style_instruct"], cfg["instructions"])
        self.assertNotIn("instruct", request["options"])
