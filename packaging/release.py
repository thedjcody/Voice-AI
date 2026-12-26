"""Shared release paths and content checks. No dependency on user preferences."""

import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = "1.2.0"
BUILD = ROOT / "build" / ("release-" + VERSION)
BUNDLE = BUILD / "Voice AI"
DIST = ROOT / "dist"
PORTABLE = DIST / ("portable-" + VERSION) / "Voice AI"
MSI = DIST / f"Voice-AI-{VERSION}-x64.msi"
ZIP = DIST / f"Voice-AI-{VERSION}-portable-x64.zip"
CAB_NAMES = ("core", "engine", "cuda", "hip", "blas")


def sha256(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def cabinet_group(relative):
    if relative.startswith("_internal/engine/hip/"):
        return "blas" if "/library/" in relative else "hip"
    if relative.startswith("_internal/engine/cuda/"):
        return "cuda"
    return "engine" if relative.startswith("_internal/engine/") else "core"


def file_groups():
    files = {name: [] for name in CAB_NAMES}
    media = {"Man.wav", "Woman.wav", "notification.wav"}
    for path in sorted(BUNDLE.rglob("*")):
        if not path.is_file():
            continue
        name = path.relative_to(BUNDLE).as_posix()
        if (
            not (name.startswith("_internal/") or name in ("Voice AI.exe", "NOTICE.txt"))
            or path.suffix.lower() in {".gguf", ".log"}
            or (path.suffix.lower() == ".wav" and name != "_internal/assets/defaults/" + path.name)
            or (path.suffix.lower() == ".wav" and path.name not in media)
            or path.name in {"voice_ai_config.json", "higgs_studio_config.json"}
        ):
            raise RuntimeError(f"Unexpected local file: {name}")
        group = cabinet_group(name)
        files[group].append((f"F{CAB_NAMES.index(group)}{len(files[group]):05}", path))
    return files
