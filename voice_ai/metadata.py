import filecmp
import hashlib
import json
import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path

from voice_ai.audio_processing import wav_is_complete
from voice_ai.config import NO_WINDOW, SAMPLING_TAGS, TEST_SEEDS_DIR
from voice_ai.translations import tr


def same_folder(a, b) -> bool:
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def save_copy(source: Path, folder: Path) -> tuple[Path, bool]:
    """Copia el archivo sin pisar otro. Devuelve (destino, False si ya estaba guardado)."""
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / source.name
    number = 2
    while dest.exists():
        if filecmp.cmp(source, dest, shallow=False):
            return dest, False
        dest = folder / f"{source.stem}__{number}{source.suffix}"
        number += 1
    shutil.copy2(source, dest)
    return dest, True


def test_seed_file(voice: str) -> Path:
    """JSON de la voz: nombre del archivo + huella de su ruta completa (dos 'voz.wav' distintos no se mezclan)."""
    full = os.path.normcase(os.path.abspath(voice))
    name = re.sub(r"[^\w\-]+", "_", Path(voice).stem)[:40] or "voz"
    return TEST_SEEDS_DIR / f"{name}_{hashlib.sha1(full.encode('utf-8')).hexdigest()[:8]}.json"


def read_test_seeds(path: Path) -> list[dict]:
    """Semillas guardadas. Si el archivo existe pero esta dañado lanza ValueError (no se sobrescribe)."""
    if not path.exists():
        return []
    try:
        return [
            dict(e, semilla=int(e["semilla"]))
            for e in json.loads(path.read_text(encoding="utf-8"))["semillas"]
        ]
    except (KeyError, TypeError, OSError) as exc:
        raise ValueError(str(exc)) from None


def format_seed_label(seeds) -> str:
    """Semilla del audio. Si los bloques usaron semillas distintas, se muestra la primera con un '+'."""
    try:
        values = [int(x) for x in seeds]
    except (TypeError, ValueError):
        return ""
    if not values:
        return ""
    return str(values[0]) + ("+" if len(set(values)) > 1 else "")


def _ffmetadata_escape(value: str) -> str:
    """Escapa un valor para un archivo FFMETADATA1 (=, ;, #, \\ y saltos de linea)."""
    value = value.replace("\\", "\\\\").replace("=", "\\=").replace(";", "\\;").replace("#", "\\#")
    return value.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\\\n")


def write_wav_tags(ffmpeg_exe: str, wav_path: Path, tags: dict[str, str]) -> None:
    """Guarda etiquetas (titulo, comentario...) dentro del WAV sin recodificar el audio. Lanza excepcion si falla."""
    token = uuid.uuid4().hex
    meta_file = wav_path.with_name(f"_tags_{token}.txt")
    tmp_wav = wav_path.with_name(f"_tagging_{token}.wav")
    try:
        lines = [";FFMETADATA1"] + [f"{k}={_ffmetadata_escape(v)}" for k, v in tags.items() if v]
        meta_file.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
        cmd = [
            ffmpeg_exe,
            "-y",
            "-v",
            "error",
            "-i",
            str(wav_path),
            "-i",
            str(meta_file),
            "-map",
            "0:a",
            "-map_metadata",
            "1",
            "-c",
            "copy",
            str(tmp_wav),
        ]
        try:
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=NO_WINDOW,
                timeout=120,
            )
        except FileNotFoundError as exc:
            raise RuntimeError(tr("no se encontro ffmpeg ('{exe}')", exe=ffmpeg_exe)) from exc
        if res.returncode != 0 or not wav_is_complete(tmp_wav):
            raise RuntimeError((res.stderr or tr("ffmpeg no pudo escribir las etiquetas")).strip()[:300])
        os.replace(tmp_wav, wav_path)
    finally:
        for leftover in (meta_file, tmp_wav):
            try:
                leftover.unlink(missing_ok=True)
            except OSError:
                pass


_WAV_INFO_CACHE: dict = {}


def read_wav_info(path: Path) -> dict:
    """Lee de las etiquetas del WAV: titulo, semilla y tiempo de generacion (si el audio las tiene)."""
    try:
        st = path.stat()
        signature = (st.st_mtime_ns, st.st_size)
        cached = _WAV_INFO_CACHE.get(str(path))
        if cached and cached[0] == signature:
            return cached[1]
        info: dict = {}
        with open(path, "rb") as fh:
            head = fh.read(12)
            if len(head) == 12 and head[:4] == b"RIFF" and head[8:12] == b"WAVE":
                while True:
                    chunk = fh.read(8)
                    if len(chunk) < 8:
                        break
                    chunk_id = chunk[:4]
                    size = int.from_bytes(chunk[4:], "little")
                    if chunk_id == b"LIST" and size <= 4_000_000:
                        body = fh.read(size)
                        if size % 2:
                            fh.read(1)
                        if body[:4] == b"INFO":
                            pos = 4
                            while pos + 8 <= len(body):
                                tag_id = body[pos : pos + 4]
                                tag_size = int.from_bytes(body[pos + 4 : pos + 8], "little")
                                raw = body[pos + 8 : pos + 8 + tag_size].split(b"\x00", 1)[0]
                                value = raw.decode("utf-8", errors="replace")
                                if tag_id == b"INAM":
                                    info["title"] = value
                                elif tag_id == b"ISBJ":
                                    info["instructions"] = value
                                elif tag_id == b"ICMT":
                                    _, mark, spoken = value.replace("\r\n", "\n").partition("\nTexto:\n")
                                    if mark:
                                        info["text"] = spoken.strip()
                                    for line in value.splitlines():
                                        if line.startswith("Texto:"):
                                            break
                                        if line.startswith("Semilla:"):
                                            info["seed"] = line.split(":", 1)[1].strip()
                                        elif line.startswith("Instrucciones de voz:"):
                                            info.setdefault("instructions", line.split(":", 1)[1].strip())
                                        elif line.startswith("Tiempo de generación:"):
                                            num = line.split(":", 1)[1].strip().split(" ")[0]
                                            try:
                                                info["seconds"] = float(num)
                                            except ValueError:
                                                pass
                                        for label, key in SAMPLING_TAGS:
                                            if line.startswith(f"{label}:"):
                                                info[key] = line.split(":", 1)[1].strip()
                                pos += 8 + tag_size + (tag_size % 2)
                    else:
                        fh.seek(size + (size % 2), 1)
        _WAV_INFO_CACHE[str(path)] = (signature, info)
        return info
    except OSError:
        return {}
