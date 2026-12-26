"""Idiomas preferidos del equipo y selección compatible con cada modelo."""

import ctypes
import locale
import os
import re

from voice_ai.catalog import FAMILIES

AUTO = "auto"
VOICE_NAMES = {
    "en": "English",
    "es": "Español",
    "pt": "Português",
    "fr": "Français",
    "de": "Deutsch",
    "ja": "日本語",
    "ko": "한국어",
    "zh": "中文",
    "ru": "Русский",
    "it": "Italiano",
}
ENGLISH_NAMES = {
    "en": "English",
    "es": "Spanish",
    "pt": "Portuguese",
    "fr": "French",
    "de": "German",
    "ja": "Japanese",
    "ko": "Korean",
    "zh": "Chinese",
    "ru": "Russian",
    "it": "Italian",
    "ar": "Arabic",
    "tr": "Turkish",
    "id": "Indonesian",
    "nl": "Dutch",
    "vi": "Vietnamese",
    "uk": "Ukrainian",
    "th": "Thai",
    "pl": "Polish",
    "ro": "Romanian",
    "el": "Greek",
    "cs": "Czech",
    "fi": "Finnish",
    "hi": "Hindi",
    "yue": "Cantonese",
}
ALIASES = {name.casefold(): tag for tag, name in ENGLISH_NAMES.items()}
ALIASES.update({name.casefold(): tag for tag, name in VOICE_NAMES.items()})
ALIASES.update({"inglés": "en", "portugués br": "pt-br", "francés": "fr", "alemán": "de"})
POCKET = dict(english="en", spanish="es", portuguese="pt", french="fr", german="de", italian="it", greek="el")


def language_tag(value):
    key = value.strip().casefold().split(".", 1)[0].replace("_", "-")
    return ALIASES.get(key, key)


def system_language():
    if os.name == "nt":
        count = ctypes.c_ulong()
        size = ctypes.c_ulong()
        get_languages = ctypes.windll.kernel32.GetUserPreferredUILanguages
        # MUI_LANGUAGE_NAME. La lista devuelta está ordenada por preferencia del usuario.
        if get_languages(8, ctypes.byref(count), None, ctypes.byref(size)) and size.value:
            languages = ctypes.create_unicode_buffer(size.value)
            if get_languages(8, ctypes.byref(count), languages, ctypes.byref(size)):
                if languages.value:
                    return language_tag(languages.value)
    detected = locale.getlocale()[0]
    return language_tag(detected) if detected else "en"


def interface_language(preference, supported):
    if preference in supported:
        return preference
    tag = system_language().split("-", 1)[0]
    tag = {"fil": "tl", "no": "nb", "iw": "he"}.get(tag, tag)
    return tag if tag in supported else "en"


def model_languages(profile, filename):
    family = profile["family"]
    name = filename.lower().replace("\\", "/").rsplit("/", 1)[-1]
    if family == "pocket_tts":
        match = re.match(r"pocket-tts-([a-z]+)-", name)
        if match and (tag := POCKET.get(match[1])):
            return (tag,)
    if family == "index_tts2" and "2_5" not in name:
        return ("zh", "en")
    if profile.get("vc"):
        family = "qwen3_tts"
    return tuple(FAMILIES.get(family, {}).get("languages", ()))


def preferred_model_language(preference, languages):
    """Elige el dialecto exacto, un idioma afín, inglés o el idioma disponible."""
    choice = language_tag(preference)
    if not choice or choice == AUTO:
        choice = system_language()
    tags = {language_tag(name): name for name in languages}
    for base, alternative in (("ar", "arb"), ("ne", "npi"), ("zh", "cmn")):
        if alternative in tags:
            tags.setdefault(base, tags[alternative])
    if choice in tags:
        return tags[choice]

    for base in (choice.split("-", 1)[0], "en"):
        if base in tags:
            return tags[base]
        for tag in tags:
            if tag.startswith(base + "-"):
                return tags[tag]
    if languages and any("+" in name or name in ("multilingual", AUTO) for name in languages):
        return choice.split("-", 1)[0] if choice != AUTO else "en"
    return languages[0] if languages else ""


def request_language(preference, profile, filename):
    if not profile.get("language_key"):
        return ""
    language = preferred_model_language(preference, model_languages(profile, filename))
    if profile["family"] in {"qwen3_tts", "moss_voicegen"}:
        return ENGLISH_NAMES.get(language_tag(language), language)
    return language or profile.get("default_language", "")


def language_label(value):
    from voice_ai.translations import language_name

    tag = language_tag(value)
    base, _, variant = tag.partition("-")
    label = language_name(base) or VOICE_NAMES.get(base, ENGLISH_NAMES.get(base, base))
    return f"{label} ({variant.title()})" if variant else label


def language_summary(profile, filename):
    """Orden de presentación independiente del idioma de Windows y de la voz elegida."""
    languages = model_languages(profile, filename)
    if len(languages) <= 5:
        return ", ".join(map(language_label, languages))
    by_tag = {language_tag(code): code for code in languages if not code.startswith("ZH_")}
    main = [by_tag[k] for k in ("en", "pt", "fr", "ru", "es") if k in by_tag]
    if not main:
        main = list(languages[:2])
    remaining = len(by_tag) - len(main)
    return ", ".join(map(language_label, main)) + (f"  +{remaining}" if remaining else "")
