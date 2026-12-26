"""Un JSON editable por idioma. Los textos ausentes usan la traducción inglesa."""

import json

from voice_ai.catalog import RESOURCES
from voice_ai.languages import AUTO, interface_language

LANGUAGE_DIR = RESOURCES / "assets" / "idiomas"


def _load_languages():
    result = {}
    for path in sorted(LANGUAGE_DIR.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if isinstance(data.get("name"), str) and isinstance(data.get("strings"), dict):
                result[path.stem] = data
        except (ValueError, OSError, AttributeError):
            continue
    return result


PACKS = _load_languages()
UI_LANGUAGES = sorted(PACKS, key=lambda code: PACKS[code]["name"].casefold())
UI_LANGUAGE_CHOICES = [AUTO, *UI_LANGUAGES]
_UI_LANG = "es"


def set_ui_language(code: str) -> None:
    global _UI_LANG
    _UI_LANG = interface_language(code, UI_LANGUAGES)


def ui_language_names() -> list[str]:
    return [tr("Idioma del equipo"), *(PACKS[code]["name"] for code in UI_LANGUAGES)]


def _translate(group, key):
    for code in (_UI_LANG, "en"):
        value = PACKS.get(code, {}).get(group, {}).get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def language_name(code):
    return _translate("languages", code)


def tr(text: str, /, **kwargs) -> str:
    value = _translate("strings", text) or text
    if not kwargs:
        return value
    try:
        return value.format(**kwargs)
    except (KeyError, ValueError, IndexError, AttributeError):
        return text.format(**kwargs)
