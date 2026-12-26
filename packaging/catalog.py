"""Genera el catálogo fijado a dos revisiones de HF. Ejecutar desde la raíz con los metadatos en build."""

import json
import re
from pathlib import Path

ROOT = Path("build")
BASE = ROOT / "upstream"
hf = json.loads((ROOT / "hfc.json").read_bytes())
drama = json.loads((ROOT / "drama.json").read_bytes())
card = (ROOT / "hfcard.md").read_text(encoding="utf8")
target = Path("assets/models.json")
# Las fichas de los autores detallan idiomas que audio.cpp indica solo como "auto" o "multilingual".
previous = json.loads(target.read_bytes())["families"] if target.is_file() else {}
folders = {}
for line in card.splitlines():
    cols = [c.strip(" " + chr(96)) for c in line.split("|")]
    if len(cols) >= 6 and cols[1].endswith("-GGUF"):
        folders[cols[1]] = (cols[2], re.sub(r"\[(.*?)\]\(.*?\)", r"\1", cols[4]))
entries = {}
profiles = {}
for repo in [hf, drama]:
    paths = {x["rfilename"]: x for x in repo["siblings"]}
    for path, item in paths.items():
        if not path.endswith(".gguf"):
            continue
        folder = path.split("/")[0]
        if repo is drama:
            fam, lic = "fish_drama3", "LICENSE · AevionLabs / Fish Audio"
        else:
            fam, lic = folders[folder]
            # Edición de audio, vídeo y canto no son síntesis de habla a partir de texto.
            if folder in {"DotTTS-Edit-GGUF", "MiniMax-H3-Q4-GGUF"} or "finetune/" in path:
                continue
        spec = json.loads((BASE / "model_specs" / (fam + ".json")).read_bytes())
        # VibeVoice y Vevo2 usan la tarea tts con una voz de referencia.
        if fam not in {"vibevoice", "vevo2"} and not set(spec["tasks"]) & {"clone", "design"}:
            continue
        if "-customvoice-" in path.lower():
            continue
        files = [path]
        parent = Path(path).parent.as_posix()
        if fam in ("pocket_tts", "pocket_tts_small"):
            files.append(
                next(x for x in paths if x.startswith(parent + "/embeddings/") and x.endswith(".safetensors"))
            )
        if fam == "miotts":
            files.append(next(x for x in paths if x.startswith("MioCodec-") and x.endswith("-q8_0.gguf")))
        name = Path(path).name.lower()
        assert name not in entries
        entries[name] = dict(
            family=fam,
            license=lic,
            files=[dict(path=x, size=paths[x]["size"], sha256=paths[x]["lfs"]["sha256"]) for x in files],
        )
        doc = next(
            (
                f"{d}/{fam}.md"
                for d in ("models", "community_models")
                if (BASE / "docs" / d / (fam + ".md")).exists()
            ),
            "tts.md",
        )
        profiles[fam] = dict(
            label=spec["display_name"],
            doc=doc,
            languages=previous.get(fam, {}).get("languages", spec.get("languages", [])),
            options=[
                x["name"]
                for x in spec["options"].get("request", [])
                if x["name"]
                in {
                    "language",
                    "voice_id",
                    "max_tokens",
                    "temperature",
                    "top_k",
                    "top_p",
                    "repetition_penalty",
                    "instruct",
                }
            ],
        )
catalog = dict(revisions={x["id"]: x["sha"] for x in (hf, drama)}, families=profiles, models=entries)
target.write_text(json.dumps(catalog, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
print(len(profiles), len(entries), sum(x["size"] for model in entries.values() for x in model["files"]) / 1e9)
