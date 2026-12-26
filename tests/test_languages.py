"""Locale defaults and model variants."""

import unittest
from unittest.mock import patch

from voice_ai.languages import (
    AUTO,
    interface_language,
    model_languages,
    preferred_model_language,
    request_language,
)
from voice_ai.models import catalog_profile, synthesis_uses


class LanguageTests(unittest.TestCase):
    def test_ui_locale_and_manual_override(self):
        with patch("voice_ai.languages.system_language", return_value="pt-br"):
            self.assertEqual(interface_language(AUTO, ("es", "pt", "en")), "pt")
            self.assertEqual(interface_language("es", ("es", "pt", "en")), "es")
        with patch("voice_ai.languages.system_language", return_value="ja-jp"):
            self.assertEqual(interface_language(AUTO, ("es", "pt", "en")), "en")

    def test_model_locale_and_fallback(self):
        qwen = "qwen3-tts-12hz-1.7b-voicedesign-bf16.gguf"
        with patch("voice_ai.languages.system_language", return_value="pt-br"):
            self.assertEqual(request_language(AUTO, catalog_profile(qwen), qwen), "Portuguese")
            self.assertEqual(request_language("Español", catalog_profile(qwen), qwen), "Spanish")
            self.assertEqual(preferred_model_language(AUTO, ["pt-PT", "pt-BR", "en"]), "pt-BR")
        with patch("voice_ai.languages.system_language", return_value="ca-es"):
            self.assertEqual(request_language(AUTO, catalog_profile(qwen), qwen), "English")
            japanese = "irodori-tts-v4-small-q8_0.gguf"
            self.assertEqual(request_language(AUTO, catalog_profile(japanese), japanese), "ja")
        name = "pocket-tts-spanish-q8_0.gguf"
        profile = catalog_profile(name)
        self.assertEqual(model_languages(profile, name), ("es",))
        self.assertEqual(request_language(AUTO, profile, name), "")

    def test_model_uses_are_variant_specific(self):
        cases = {
            "qwen3-tts-12hz-1.7b-voicedesign-bf16.gguf": ("Diseño de voz",),
            "qwen3-tts-12hz-1.7b-base-bf16.gguf": ("Clonación",),
            "fireredtts3-instruct-q8_0.gguf": ("Clonación", "Diseño de voz"),
            "irodori-tts-v4-small-q8_0.gguf": ("Clonación", "Diseño de voz"),
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(synthesis_uses(catalog_profile(name)), expected)
