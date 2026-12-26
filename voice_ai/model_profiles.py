"""Opciones de audio.cpp por familia y variante del GGUF."""

from voice_ai.catalog import FAMILIES, PACKAGES

CPU_FAMILIES = {"neutts_mini", "voxtream3"}
REQUIRED_TEXT = {
    "cosyvoice3",
    "dots_tts",
    "firered_audio",
    "voxmel_tts",
    "m5_tts",
    "qwen3_tts",
    "fireredtts3",
}
REFERENCE_TEXT = REQUIRED_TEXT | {
    "fish_audio",
    "kitten_tts2",
    "moss_tts_nano",
    "neutts_mini",
    "omnivoice",
    "plapre",
    "voxcpm1",
}
DESIGN = {"maya1", "moss_voicegen"}
RATES = {"irodori_tts": 48000, "irodori_tts_v5": 48000, "voxcpm1": 16000}


def profile_for(name, package):
    family = package["family"]
    data = FAMILIES[family]
    options = set(data["options"])
    design = family in DESIGN or (family == "qwen3_tts" and "voicedesign" in name)
    adaptive_design = (
        family in {"omnivoice", "firered_audio"}
        or (family == "fireredtts3" and "-instruct-" in name)
        or (family == "irodori_tts" and "500m-v3" not in name)
        or (family == "irodori_tts_v5" and "-mf-" not in name)
    )
    # Vevo2 y VibeVoice procesan el WAV de referencia por la tarea tts del servidor.
    task = "vdes" if design else "tts" if family in {"vevo2", "vibevoice"} else "clon"
    instructions = design or adaptive_design or family in {"index_tts2", "cosyvoice3", "irodori_tts_v5"}
    request_options = {}
    if family == "cosyvoice3":
        request_options["template_name"] = "zero_shot"
    if family == "firered_audio":
        request_options["template_name"] = "tts_clone"
    if family == "irodori_tts":
        request_options["no_ref"] = "true"
    if family == "vevo2":
        request_options["route"] = "zero_shot_tts"
    languages = data["languages"]
    default_language = "ja" if family.startswith("irodori") else "en" if "en" in languages else ""
    return dict(
        label=data["label"],
        family=family,
        task=task,
        voice_ref=not design,
        ref_text=family in REFERENCE_TEXT,
        ref_text_required=family in REQUIRED_TEXT and not design,
        ref_prefill=False,
        instructions=instructions,
        instructions_required=design,
        instruct_key="emotion" if family == "index_tts2" else "instruct",
        adaptive_design=adaptive_design,
        language="language" in options and not family.startswith("irodori"),
        default_language=default_language,
        language_key="language" if "language" in options else "",
        request_options=request_options,
        rate=RATES.get(family),
        sampling_keys=tuple(k for k in ("temperature", "top_p", "top_k") if k in options),
        repetition_penalty="repetition_penalty" in options,
        max_tokens="max_tokens" in options,
        managed_profile=True,
    )


def add_profiles(profiles, names):
    for name, package in PACKAGES.items():
        if name in names and package["family"] != "vevo2":
            continue
        family = package["family"]
        key = f"gguf:{name}"
        if family == "fish_drama3":
            profiles[key] = profiles["drama3"]
        elif family == "higgs_audio_tts":
            profiles[key] = profiles["higgs"]
        elif family == "breeze_tts":
            profiles[key] = profiles["breeze"]
        elif family == "qwen3_tts" and "voicedesign" in name:
            profiles[key] = profiles["qwen_vd"]
        else:
            profiles[key] = profile_for(name, package)
        if family != "vevo2":
            names[name] = (key, name.removesuffix(".gguf"))
