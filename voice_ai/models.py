import os
from pathlib import Path

from voice_ai.model_profiles import add_profiles

# ---------------------------------------------------------------------------
# Modelos que sabe manejar el programa.
# ---------------------------------------------------------------------------
MODEL_PROFILES = {
    "higgs": {
        "label": "Higgs Audio v3 TTS 4B",
        "family": "higgs_audio_tts",
        "task": "clon",
        "voice_ref": True,  # clona una voz a partir de un WAV de referencia
        "instructions": False,
        "language": False,
    },
    "qwen_vd": {
        "label": "Qwen3-TTS VoiceDesign 1.7B",
        "family": "qwen3_tts",
        "task": "vdes",
        "voice_ref": False,  # la voz se describe con texto, no hay WAV de referencia
        "instructions": True,
        "instruct_key": "instruct",
        "language": True,  # muestra la lista de idioma junto a las instrucciones de voz
        "language_key": "language",
    },
    # BreezeTTS 2 (segun su documentacion): clona la voz de un WAV (--voice-ref) + su transcripcion
    # (--reference-text) y admite una instruccion de estilo OPCIONAL con --request-option instruct=...
    # Idiomas del modelo: chino e ingles (no hay lista de idioma).
    "breeze": {
        "label": "BreezeTTS 2",
        "adaptive_design": True,
        "family": "breeze_tts",
        "task": "clon",
        "voice_ref": True,
        "ref_text_required": True,  # con audio de referencia hace falta su transcripcion
        "ref_prefill": False,  # reference_prefill_mode es una opcion de sesion de Higgs, no de Breeze
        "instructions": True,
        "instructions_required": False,  # vacio = el modelo usa "Speak clearly and naturally."
        "instruct_key": "instruct",
        "instr_tip": "Cómo debe hablar la voz clonada: estilo, ritmo, emoción… Es opcional; vacío = «Speak clearly and naturally.»",
        "language": False,
        "repetition_penalty": False,  # no figura entre las opciones de Breeze
    },
}

# VoxCPM2 clona el WAV de referencia; la emocion/estilo va entre parentesis al principio del texto.
MODEL_PROFILES["voxcpm2"] = {
    "label": "VoxCPM2",
    "adaptive_design": True,
    "family": "voxcpm2",
    "task": "clon",
    "voice_ref": True,
    "ref_text": False,  # con la transcripcion pasaria a «ultimate clone», que no esta pensado para dar estilo
    "ref_prefill": False,
    "instructions": True,
    "instructions_required": False,
    "instr_in_text": True,
    "instr_tip": "VoxCPM2 clona tu voz y habla con esta emoción, ritmo y estilo. Vacío = sin indicación.",
    "language": False,
    "repetition_penalty": False,
    "sampling": False,  # no usa temperature, top_p ni top_k
    "rate": 48000,  # el resto de modelos trabaja a 24 kHz
}


# Drama 3 (Fish Audio): clona el WAV + su transcripcion; el estilo se dirige con etiquetas [..] en el texto.
MODEL_PROFILES["drama3"] = {
    "label": "Drama 3",
    "family": "fish_drama3",
    "task": "clon",
    "voice_ref": True,
    "ref_text_required": True,
    "ref_prefill": False,
    "instructions": True,
    "instructions_required": False,
    "instr_in_text": True,
    "instr_wrap": "[{}] ",
    "instr_tip": "Se pone entre corchetes al principio de cada bloque. También puedes escribir etiquetas "
    "como [whispers] o [sighs] dentro del texto. Vacío = sin indicación.",
    "language": False,
    "repetition_penalty": False,
    "sampling_keys": ("temperature",),  # top_p y top_k quedan en los del modelo: un top_k bajo lo atasca
    # Un bloque entero en una sola pasada, para que la indicacion cubra todo el bloque.
    "request_options": {"text_chunk_size": "400"},
    "rate": 44100,
}


def synthesis_task(profile, cfg):
    if profile["family"] in {"cosyvoice3", "index_tts2"} and cfg.get("instructions"):
        return "tts"
    if profile.get("adaptive_design") and cfg.get("voice_mode") == "design":
        return "vdes"
    return profile["task"]


def engine_process_options(exe):
    from voice_ai.config import RESOURCES

    path = Path(exe)
    opts = {}
    if path.parent == RESOURCES / "engine" / "cpu":
        opts["cwd"] = path.parent
    if os.name == "nt":
        root = RESOURCES / "engine"
        if not (root / "libespeak-ng.dll").is_file():
            root = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "eSpeak NG"
        env = os.environ.copy()
        if (root / "libespeak-ng.dll").is_file():
            env.update(
                PATH=str(root) + os.pathsep + env.get("PATH", ""),
                AUDIOCPP_ESPEAK_LIBRARY=str(root / "libespeak-ng.dll"),
                AUDIOCPP_ESPEAK_DATA=str(root / "espeak-ng-data"),
                ESPEAK_DATA_PATH=str(root),
            )
        if (path.parent / "rocblas/library").is_dir():
            env.update(
                ROCBLAS_TENSILE_LIBPATH=str(path.parent / "rocblas/library"),
                HIPBLASLT_TENSILE_LIBPATH=str(path.parent / "hipblaslt/library"),
            )
        opts["env"] = env
    return opts


def model_session_options(profile, cfg):
    if profile["family"] == "miotts":
        codec = Path(cfg["model_path"]).with_name("miocodec-25hz-44khz-v2-q8_0.gguf")
        return {"miotts.codec_model_path": str(codec.resolve())}
    return {}


def uses_style_option(profile, cfg):
    return profile["family"] == "irodori_tts_v5" and bool(cfg.get("voice_ref"))


def model_request_options(profile, cfg):
    options = dict(profile.get("request_options", {}))
    if profile["family"] == "cosyvoice3" and cfg.get("instructions"):
        options["template_name"] = "instruct"
    if uses_style_option(profile, cfg) and cfg.get("instructions"):
        options["style_instruct"] = cfg["instructions"]
    if profile["family"] in {"firered_audio", "fireredtts3"} and profile.get("adaptive_design"):
        cloning = "tts_clone" if profile["family"] == "firered_audio" else "instruct_tts"
        options["template_name"] = "voice_design" if cfg.get("voice_mode") == "design" else cloning
    if profile["family"] == "irodori_tts" and cfg.get("voice_ref"):
        options["no_ref"] = "false"
    if profile["family"] == "vibevoice" and cfg.get("voice_ref"):
        options["voice_samples"] = str(Path(cfg["voice_ref"]).resolve())
    return options


def sampling_keys(profile: dict) -> tuple:
    """Ajustes de muestreo que se envian a este modelo."""
    if not profile.get("sampling", True):
        return ()
    return profile.get("sampling_keys", ("temperature", "top_p", "top_k"))


def drama3_session_options(cfg: dict) -> dict:
    """Opciones de sesión para el modelo MoE."""
    # El audio se decodifica por tramos para que la memoria no crezca con la longitud del bloque.
    options = {"fish_drama3.codec_window_frames": "32"}
    if cfg.get("moe_disk_experts", False):
        options.update(
            {"moe_disk_experts": "true", "moe_expert_cache_size": "8", "moe_cpu_expert_layers": "0"}
        )
    return options


def styled_text(cfg: dict, text: str) -> str:
    """Antepone la indicacion de estilo al texto en los modelos que la leen asi."""
    if not MODEL_PROFILES[cfg["profile"]].get("instr_in_text"):
        return text
    profile = MODEL_PROFILES[cfg["profile"]]
    style = " ".join(str(cfg.get("instructions") or "").split()).strip("()[] ")
    return profile.get("instr_wrap", "({})").format(style) + text if style else text


# Qwen crea la voz y Seed-VC la convierte a la voz del WAV de referencia (dos modelos).
MODEL_PROFILES["seedvc"] = {
    **MODEL_PROFILES["qwen_vd"],
    "label": "Qwen3 VoiceDesign + Seed-VC",
    "vc": "seed_vc",  # motor de conversion
}
# Igual, pero convirtiendo con Vevo2 (conserva el estilo de Qwen).
MODEL_PROFILES["vevo2"] = {
    **MODEL_PROFILES["seedvc"],
    "label": "Qwen3 VoiceDesign + Vevo2",
    "vc": "vevo2",
}
VC_ROUTES = ["v2_vc", "v1_xlsr_hift_vc", "v1_whisper_bigvgan_vc"]

VC_PARAMS = (
    (
        "vc_steps",
        "num_inference_steps",
        "Pasos",
        ("v1", "v2"),
        "Pasos de difusión (30 por defecto). Más pasos: más lento y quizá más limpio.",
    ),
    (
        "vc_duration",
        "duration_scale",
        "Duración",
        ("v1",),
        "Solo rutas v1. 1.0 = igual; 0.9 = más rápido; 1.1 = más lento.",
    ),
    (
        "vc_cfg",
        "inference_guidance_scale",
        "Guía v1",
        ("v1",),
        "Solo rutas v1. Cuánto se sigue a la voz de referencia (0.7 por defecto).",
    ),
    (
        "vc_intel",
        "intelligibility_guidance_scale",
        "Claridad v2",
        ("v2",),
        "Solo v2_vc. Súbelo si las palabras se entienden mal (0.7 por defecto).",
    ),
    (
        "vc_simil",
        "similarity_guidance_scale",
        "Parecido v2",
        ("v2",),
        "Solo v2_vc. Súbelo para parecerse más a tu voz; si suena artificial, prueba a bajarlo (0.7).",
    ),
)
VC_DEFAULTS = {"vc_steps": "30", "vc_duration": "1.0", "vc_cfg": "0.7", "vc_intel": "0.7", "vc_simil": "0.7"}


def vc_options(cfg: dict) -> dict:
    """Opciones de Seed-VC que aplican a la ruta elegida (los trabajos antiguos usan las predeterminadas)."""
    version = cfg["vc_route"][:2]
    return {
        option: cfg.get(key, float(VC_DEFAULTS[key]))
        for key, option, _label, routes, _tip in VC_PARAMS
        if version in routes
    }


VEVO_ROUTES = ["style_preserved_vc", "style_converted_vc"]
VEVO_PITCH = ["auto", "true", "false"]
VEVO_PARAMS = (
    (
        "vevo_steps",
        "num_inference_steps",
        "Pasos",
        "Pasos de flow-matching (32 por defecto). Más pasos: más lento y quizá más limpio.",
    ),
    (
        "vevo_shift",
        "source_shift_steps",
        "Semitonos",
        "Cambio de tono manual del audio de Qwen. 0 = automático si el ajuste de tono está activo.",
    ),
    (
        "vevo_ref_sec",
        "reference_duration_sec",
        "Recorte ref. (s)",
        "Usa solo los primeros segundos de tu voz de referencia. 0 = entera.",
    ),
    (
        "vevo_chunk_sec",
        "audio_chunk_duration_sec",
        "Trozos (s)",
        "Solo style_preserved_vc: convierte en trozos para gastar menos memoria. 0 = de una vez.",
    ),
    (
        "vevo_fade_sec",
        "cross_fade_duration_sec",
        "Fundido (s)",
        "Fundido entre trozos (1.0 por defecto). Debe ser menor que el tamaño del trozo.",
    ),
)
VEVO_DEFAULTS = {
    "vevo_steps": "32",
    "vevo_shift": "0",
    "vevo_ref_sec": "0",
    "vevo_chunk_sec": "0",
    "vevo_fade_sec": "1.0",
    "vevo_route": VEVO_ROUTES[0],
    "vevo_pitch": VEVO_PITCH[0],
}


def vevo_options(cfg: dict, text: str) -> dict:
    """Opciones de Vevo2 que se envian; las que estan en 0 o «auto» las decide el modelo."""
    opts = {"num_inference_steps": int(cfg["vevo_steps"])}
    if cfg["vevo_pitch"] != "auto":
        opts["use_pitch_shift"] = cfg["vevo_pitch"]
    if cfg["vevo_shift"]:
        opts["source_shift_steps"] = int(cfg["vevo_shift"])
    if cfg["vevo_ref_sec"] > 0:
        opts["reference_duration_sec"] = cfg["vevo_ref_sec"]
    if cfg["vevo_route"] == "style_converted_vc":
        opts["target_text"] = text
    elif cfg["vevo_chunk_sec"] > 0:
        opts["audio_chunk_duration_sec"] = cfg["vevo_chunk_sec"]
        opts["cross_fade_duration_sec"] = cfg["vevo_fade_sec"]
    return opts


VOX_PARAMS = (
    (
        "vox_steps",
        "num_inference_steps",
        "Pasos",
        "Pasos de generación (10 por defecto). Más pasos: más lento y quizá más limpio.",
    ),
    (
        "vox_cfg",
        "guidance_scale",
        "Guía",
        "Cuánto se sigue el texto y la emoción (2.0 por defecto). Muy alto puede sonar forzado.",
    ),
)
VOX_DEFAULTS = {"vox_steps": "10", "vox_cfg": "2.0"}


def vox_options(cfg: dict) -> dict:
    """Opciones de VoxCPM2 (los trabajos guardados sin ellas usan las predeterminadas)."""
    return {
        "num_inference_steps": int(cfg.get("vox_steps", 10)),
        "guidance_scale": float(cfg.get("vox_cfg", 2.0)),
    }


DEFAULT_INSTR_LABEL = "Instrucciones de voz (ej.: mujer joven, voz suave y cálida, ritmo lento)"
DEFAULT_INSTR_TIP = "Describe cómo debe sonar la voz: edad, tono, ritmo, emoción…"

# Archivo .gguf (en minusculas) -> (perfil, nombre corto que se ve en la lista).
MODEL_CATALOG = {
    "higgs-audio-v3-tts-4b-bf16.gguf": ("higgs", "Higgs v3 bf16"),
    "higgs-audio-v3-tts-4b-q8_0.gguf": ("higgs", "Higgs v3 q8"),
    "qwen3-tts-12hz-1.7b-voicedesign-bf16.gguf": ("qwen_vd", "Qwen VoiceDesign bf16"),
    "qwen3-tts-12hz-1.7b-voicedesign-q8_0.gguf": ("qwen_vd", "Qwen VoiceDesign q8"),
    "breeze-tts-2-bf16.gguf": ("breeze", "Breeze TTS 2 bf16"),
    "breeze-tts-2-q8_0.gguf": ("breeze", "Breeze TTS 2 q8"),
    "breeze-tts-2-q4_k.gguf": ("breeze", "Breeze TTS 2 q4_k"),
    "breeze-tts-2-q4_0.gguf": ("breeze", "Breeze TTS 2 q4_0"),
    "seed-vc-mlx-q8_0.gguf": ("seedvc", "Qwen + Seed-VC q8"),
    "seed-vc-mlx-f16.gguf": ("seedvc", "Qwen + Seed-VC f16"),
    "seed-vc-mlx-orig.gguf": ("seedvc", "Qwen + Seed-VC orig"),
    "voxcpm2-bf16.gguf": ("voxcpm2", "VoxCPM2 bf16"),
    "voxcpm2-orig.gguf": ("voxcpm2", "VoxCPM2 orig"),
    "voxcpm2-q8_0.gguf": ("voxcpm2", "VoxCPM2 q8"),
    "vevo2-q8_0.gguf": ("vevo2", "Qwen + Vevo2 q8"),
    "vevo2-f16.gguf": ("vevo2", "Qwen + Vevo2 f16"),
    "vevo2-orig.gguf": ("vevo2", "Qwen + Vevo2 orig"),
    "drama-3-backbone-8bit-experts-q2_k.gguf": ("drama3", "Drama 3 Q2"),
    "drama-3-backbone-8bit-experts-q3_k_s.gguf": ("drama3", "Drama 3 Q3"),
    "drama-3-backbone-8bit-experts-q4_k_s.gguf": ("drama3", "Drama 3 Q4"),
    "drama-3-backbone-4bit-experts-q4_k_s.gguf": ("drama3", "Drama 3 4bit Q4"),
    "drama-3-backbone-8bit-f32-routers-experts-q4_k_s.gguf": ("drama3", "Drama 3 Q4 F32"),
    "drama-3-backbone-8bit-f32-routers-bf16-embed-head-experts-q4_k_s.gguf": (
        "drama3",
        "Drama 3 Q4 F32 BF16",
    ),
}

add_profiles(MODEL_PROFILES, MODEL_CATALOG)

# Niveles de subcarpetas que se recorren al buscar modelos dentro de la carpeta elegida.
MODEL_SEARCH_DEPTH = 4


def model_key(filename: str) -> str:
    """Nombre del archivo en minusculas, sin subcarpetas (clave del catalogo)."""
    return filename.replace("\\", "/").rsplit("/", 1)[-1].lower()


def find_model_files(folder: Path) -> list[str]:
    """Modelos conocidos (.gguf) en la carpeta y en sus subcarpetas (hasta MODEL_SEARCH_DEPTH niveles).

    Devuelve la ruta de cada archivo relativa a la carpeta (p. ej. 'higgs\\higgs-audio-v3-tts-4b-q8_0.gguf').
    Se recorre por niveles: si un modelo esta repetido, gana el que queda mas cerca de la raiz.
    """
    found: dict[str, str] = {}
    try:
        if folder.is_file():
            folder = folder.parent
        level = [str(folder)]
        for _depth in range(MODEL_SEARCH_DEPTH + 1):
            next_level: list[str] = []
            for directory in level:
                try:
                    with os.scandir(directory) as it:
                        entries = sorted(it, key=lambda e: e.name.lower())
                except OSError:
                    continue
                for entry in entries:
                    try:
                        if entry.is_file():
                            key = entry.name.lower()
                            if key in MODEL_CATALOG and key not in found:
                                found[key] = os.path.relpath(entry.path, folder)
                        elif entry.is_dir() and not entry.name.startswith("."):
                            next_level.append(entry.path)
                    except OSError:
                        continue
            if len(found) == len(MODEL_CATALOG) or not next_level:
                break
            level = next_level
    except OSError:
        return []
    return [found[key] for key in MODEL_CATALOG if key in found]


def list_gguf_files(folder: Path, limit: int = 20, depth: int = MODEL_SEARCH_DEPTH) -> list[str]:
    """Todos los .gguf (sean o no conocidos) en la carpeta y subcarpetas, para mostrarlos al usuario."""
    out: list[str] = []
    level = [str(folder)]
    for _ in range(depth + 1):
        next_level: list[str] = []
        for directory in level:
            try:
                with os.scandir(directory) as it:
                    entries = sorted(it, key=lambda e: e.name.lower())
            except OSError:
                continue
            for entry in entries:
                try:
                    if entry.is_file() and entry.name.lower().endswith(".gguf"):
                        out.append(os.path.relpath(entry.path, folder))
                    elif entry.is_dir() and not entry.name.startswith("."):
                        next_level.append(entry.path)
                except OSError:
                    continue
        if len(out) >= limit or not next_level:
            break
        level = next_level
    return out[:limit]


def managed_vevo_key(filename):
    key = model_key(filename)
    if MODEL_CATALOG.get(key, (None,))[0] == "vevo2":
        from voice_ai.downloads import MODELS

        if Path(filename).is_absolute() and Path(filename).resolve().is_relative_to(MODELS.resolve()):
            return f"gguf:{key}"
    return None


def model_short_name(filename: str) -> str:
    if managed_vevo_key(filename):
        return model_key(filename).removesuffix(".gguf")
    return MODEL_CATALOG.get(model_key(filename), ("", Path(filename).name))[1]


def model_profile_key(filename: str) -> str:
    if key := managed_vevo_key(filename):
        return key
    return MODEL_CATALOG.get(model_key(filename), ("higgs", ""))[0]


def synthesis_uses(profile):
    """Modos de voz habilitados en la aplicación para la variante elegida."""
    uses = []
    if profile["voice_ref"] or profile.get("vc"):
        uses.append("Clonación")
    if (profile["task"] == "vdes" and not profile.get("vc")) or profile.get("adaptive_design"):
        uses.append("Diseño de voz")
    return tuple(uses)


def model_picker_label(filename, *, compact=False):
    from voice_ai.translations import tr

    from voice_ai.voice_guidance import guidance_badges, control_summary

    profile = MODEL_PROFILES[model_profile_key(filename)]
    modes = " / ".join(map(tr, synthesis_uses(profile)))
    badges = guidance_badges(profile)
    extra = control_summary(badges) if compact else " · ".join(map(tr, badges))
    return " · ".join(part for part in (model_short_name(filename), modes, extra) if part)


def catalog_profile(name):
    # Vevo2 descargado permite TTS directo; el de una carpeta externa conserva la ruta Qwen + VC.
    return MODEL_PROFILES.get(f"gguf:{name}") or MODEL_PROFILES[model_profile_key(name)]
