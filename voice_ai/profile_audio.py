"""Archivos WAV de los perfiles guardados junto a la aplicación."""

import os
import re
import shutil
import stat
from itertools import count
from pathlib import Path

from voice_ai.text import filename_from_first_words
from voice_ai.translations import tr


def wav_identity(info: os.stat_result) -> tuple[int, int, int, int]:
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def source_identity(path: Path) -> tuple[int, int, int, int]:
    info = path.lstat()
    if path.suffix.lower() != ".wav" or not stat.S_ISREG(info.st_mode):
        raise OSError(tr("Elige un archivo WAV que exista."))
    return wav_identity(info)


def verify_profile_source(path: Path, expected: tuple[int, int, int, int]) -> None:
    if source_identity(path) != expected:
        raise OSError(tr("El WAV cambió desde que lo seleccionaste. Vuelve a elegir el audio."))


def copy_profile_audio(source: Path, folder: Path, name: str, identity: tuple[int, int, int, int]) -> Path:
    """Crea un WAV independiente y nunca escribe sobre un perfil existente."""
    stem = Path(filename_from_first_words(name, 20)).stem[:96].rstrip(" .") or "voz"
    if re.fullmatch(r"CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]", stem.partition(".")[0], re.I):
        stem = "voz_" + stem
    folder.mkdir(parents=True, exist_ok=True)
    verify_profile_source(source, identity)
    with source.open("rb") as original:
        if wav_identity(os.fstat(original.fileno())) != identity:
            raise OSError(tr("El WAV cambió desde que lo seleccionaste. Vuelve a elegir el audio."))
        for index in count(1):
            target = folder / (f"{stem}.wav" if index == 1 else f"{stem}_{index}.wav")
            try:
                output = target.open("xb")
            except FileExistsError:
                continue
            try:
                with output:
                    shutil.copyfileobj(original, output, length=1024 * 1024)
                    output.flush()
                    os.fsync(output.fileno())
                verify_profile_source(source, identity)
            except BaseException:
                target.unlink(missing_ok=True)
                raise
            return target
