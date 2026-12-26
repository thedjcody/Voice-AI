"""Guías breves y controles de voz compatibles con el motor incluido en Astra."""

from dataclasses import dataclass

from voice_ai.translations import tr


@dataclass(frozen=True)
class Guidance:
    help: str
    tags: tuple[str, ...] = ()
    custom_tags: bool = False
    presets: tuple[str, ...] = ()


TAG_GUIDES = {
    "fish_drama3": Guidance(
        "Pon etiquetas en inglés justo antes del fragmento del guion. Ejemplo: [whispers] Habla bajito. "
        "Para una indicación general, escribe las palabras sin corchetes en el campo de instrucciones.",
        ("[whispers]", "[sighs]", "[laughs]"),
        True,
    ),
    "fish_audio": Guidance(
        "Escribe las indicaciones de forma libre, entre corchetes y dentro del guion. "
        "Ejemplo: [warm and happy] ¡Qué gusto verte!",
        custom_tags=True,
    ),
    "omnivoice": Guidance(
        "Describe la voz con rasgos separados por comas, como "
        "female, young adult, moderate pitch. Pon las etiquetas de sonido directamente en el guion.",
        ("[laughter]", "[sigh]", "[confirmation-en]", "[question-en]", "[surprise-ah]"),
    ),
    "irodori_tts_v5": Guidance(
        "Escribe la descripción de estilo en japonés. Ejemplo: ゆっくり穏やかに話す。 "
        "Usa etiquetas de ámbito en el guion, por ejemplo: <whisper>こんにちは。</whisper>.",
        ("[笑い]", "<whisper></whisper>", "<slow></slow>"),
    ),
}

TIPS = {
    "index_tts2": "Escribe una frase de ejemplo que exprese la emoción deseada. El modelo la usa para inferir "
    "el tono de la voz clonada. El guion que quieres oír va en el cuadro superior.",
    "cosyvoice3": "Conserva el WAV y su transcripción. Escribe una indicación aparte, por ejemplo: "
    "Speak warmly with clear articulation.",
    "qwen3_tts": "Escribe una descripción libre con timbre, edad aproximada, tono y ritmo. "
    "Ejemplo: A warm adult voice, mid-low pitch, speaking slowly. Deja el guion en el cuadro superior.",
    "breeze_tts": "Escribe una instrucción de estilo en inglés. Ejemplo: Speak slowly with a warm, calm tone. "
    "Mantén el WAV y su transcripción en el perfil de voz.",
    "voxcpm2": "Escribe la emoción o el estilo sin paréntesis. Voice AI los añade al principio del guion. "
    "Ejemplo: slightly faster, cheerful tone. Puedes dejarlo vacío para conservar el estilo de la referencia.",
    "irodori_tts": "Describe en japonés cómo debe sonar la voz. Ejemplo: 落ち着いた大人の男性。 "
    "La descripción se escribe sin corchetes en este campo.",
    "fireredtts3": "Describe la voz y la forma de hablar con texto libre, sin etiquetas en el guion. "
    "La variante Instruct acepta indicaciones como: Una voz joven, suave y un poco juguetona.",
    "moss_voicegen": "Describe en inglés o chino el timbre, la edad aproximada, la emoción y el ritmo. "
    "Ejemplo: A middle-aged woman with a gentle, low-pitched voice.",
    "maya1": "Describe la voz en inglés, con edad aproximada, timbre, acento y ritmo. "
    "Ejemplo: Warm adult voice with a conversational pace.",
}


def guidance(profile):
    family = profile["family"]
    if family in TAG_GUIDES:
        return TAG_GUIDES[family]
    if not profile.get("instructions"):
        return None
    return Guidance(
        TIPS.get(family, "Describe el timbre, el ritmo o la emoción en este cuadro. El guion va arriba.")
    )


def guidance_badges(profile):
    info = guidance(profile)
    badges = []
    if info and info.tags:
        badges.append("Etiquetas predefinidas")
    if info and info.custom_tags:
        badges.append("Etiquetas personalizadas")
    if info and info.presets:
        badges.append("Estilos predefinidos")
    elif profile.get("instructions"):
        badges.append("Instrucciones personalizadas")
    return tuple(badges)


ABBREVIATIONS = {
    "Etiquetas predefinidas": "Etiq. fijas",
    "Etiquetas personalizadas": "Etiq. libres",
    "Instrucciones personalizadas": "Instr. libres",
    "Estilos predefinidos": "Estilos fijos",
}


def control_summary(values):
    fixed, free = "Etiquetas predefinidas", "Etiquetas personalizadas"
    combined = fixed in values and free in values
    parts = [tr("Etiq. fijas/libres")] if combined else []
    parts.extend(tr(ABBREVIATIONS[b]) for b in values if not combined or b not in {fixed, free})
    return " · ".join(parts)
