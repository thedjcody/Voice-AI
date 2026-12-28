"""Validate the localized release notes before creating any distribution package."""
import json
import re
from pathlib import Path

def validate_release_notes(root, version):
    path = root / "assets" / "release-notes.json"
    if not path.is_file():
        raise ValueError("Prepare approved localized assets/release-notes.json before packaging")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("version") != version:
        raise ValueError("Release notes version does not match Cargo.toml")
    notes = data.get("notes")
    locales = {f.stem for f in (root / "assets" / "languages").glob("*.json")}
    if not isinstance(notes, dict) or set(notes) != locales:
        raise ValueError("Release notes must cover exactly all interface locales")
    count = len(notes.get("en", []))
    if not 0 < count <= 100:
        raise ValueError("Invalid English release notes")
    for lang, entries in notes.items():
        if not isinstance(entries, list) or len(entries) != count or any(
            not isinstance(text, str) or not text.strip() or len(text) > 4000 or "\ufffd" in text
            for text in entries
        ):
            raise ValueError(f"Invalid or incomplete release notes for {lang}")
    return data

if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    version = re.search(r'^version\s*=\s*"([^"]+)"', (root / "Cargo.toml").read_text(), re.M).group(1)
    notes = validate_release_notes(root, version)
    print(f"Validated {version} release notes in {len(notes['notes'])} locales")
