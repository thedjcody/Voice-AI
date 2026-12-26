"""Catálogo local de versiones inmutables. Solo los datos vienen del repositorio."""

import json
import sys
from pathlib import Path
from urllib.parse import quote

RESOURCES = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
_catalog = json.loads((RESOURCES / "assets/models.json").read_bytes())
PACKAGES = _catalog["models"]
FAMILIES = _catalog["families"]
REVISIONS = _catalog["revisions"]


def source(name):
    return (
        "aevionlabs/Drama-3-GGUF" if PACKAGES[name]["family"] == "fish_drama3" else "audio-cpp/audio.cpp-gguf"
    )


def file_url(name, file):
    repo = source(name)
    return f"https://huggingface.co/{repo}/resolve/{REVISIONS[repo]}/{quote(file['path'])}"


def relative_file(file):
    path = Path(file["path"])
    return Path("embeddings") / path.name if path.parent.name == "embeddings" else Path(path.name)


def size_bytes(name):
    return sum(item["size"] for item in PACKAGES[name]["files"])


def format_bytes(size):
    return f"{size / 1e9:.2f} GB" if size >= 1e9 else f"{size / 1e6:.1f} MB"
