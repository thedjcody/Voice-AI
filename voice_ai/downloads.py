"""Instalación transaccional de un paquete GGUF, con reanudación por rangos."""

import hashlib
import json
import os
import shutil
import stat
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from pathlib import Path

import requests

from voice_ai.catalog import PACKAGES, file_url, relative_file, size_bytes
from voice_ai.config import PROJECT
from voice_ai.translations import tr

MODELS = PROJECT / "models"
WORKERS = 12
BLOCK = 1024 * 1024
RECEIPT = ".voice-ai.json"


class Cancelled(Exception):
    pass


def _safe(path):
    # No seguir enlaces, uniones de Windows ni archivos compartidos con otra ruta.
    try:
        info = path.lstat()
    except FileNotFoundError:
        return path
    if (
        stat.S_ISLNK(info.st_mode)
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        or (stat.S_ISREG(info.st_mode) and info.st_nlink > 1)
    ):
        raise OSError(tr("Ruta de modelo no segura."))
    return path


def _files(name):
    if name not in PACKAGES or Path(name).name != name:
        raise ValueError(name)
    return PACKAGES[name]["files"]


def folder(name, partial=False):
    files = _files(name)
    stem = Path(name).stem
    return _safe(_safe(MODELS) / (f".{stem}-{files[0]['sha256'][:12]}.part" if partial else stem))


def _path(directory, file):
    rel = relative_file(file)
    if rel.parent != Path("."):
        _safe(directory / rel.parent)
    return _safe(directory / rel)


def installed(name):
    base = folder(name)
    return base.is_dir() and all(
        _path(base, f).is_file() and _path(base, f).stat().st_size == f["size"] for f in _files(name)
    )


def _identity(name):
    return {"name": name, "files": [x["sha256"] for x in _files(name)]}


def _trusted(base, name):
    marker = _safe(base / RECEIPT)
    return marker.is_file() and json.loads(marker.read_bytes()) == _identity(name)


@contextmanager
def _exclusive(name):
    _safe(MODELS).mkdir(exist_ok=True)
    lock = _safe(MODELS / ("." + name + ".lock"))
    with lock.open("a+b") as f:
        if os.name == "nt":
            import msvcrt

            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            if os.name == "nt":
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def remove(name, partial=False):
    """Solo borra ficheros registrados en la instalación de esta aplicación."""
    with _exclusive(name):
        base = folder(name, partial)
        if not _trusted(base, name):
            raise OSError(tr("El paquete no pertenece a esta instalación."))
        paths = [_path(base, f) for f in _files(name)]
        for p in paths:
            if partial:
                _safe(p.with_suffix(p.suffix + ".ranges"))
            elif p.exists() and p.stat().st_size != next(
                f["size"] for f in _files(name) if relative_file(f).name == p.name
            ):
                raise OSError(tr("El archivo ha cambiado."))
        for p in paths:
            p.unlink(missing_ok=True)
            if partial:
                p.with_suffix(p.suffix + ".ranges").unlink(missing_ok=True)
        (base / RECEIPT).unlink()
        for directory in [base / "embeddings", base]:
            try:
                directory.rmdir()
            except OSError:
                pass


_connections = threading.local()


def _transfer(url, start, end, total, write, check):
    """Cada hilo reutiliza su conexión y escribe solo el rango solicitado."""
    if not hasattr(_connections, "session"):
        _connections.session = requests.Session()
    headers = {"Range": f"bytes={start}-{end - 1}", "Accept-Encoding": "identity"}
    check()
    with _connections.session.get(url, headers=headers, stream=True, timeout=(6, 10)) as response:
        check()
        if response.status_code >= 400:
            raise OSError(tr("No se pudo descargar el fragmento.") + f" (HTTP {response.status_code})")
        if response.status_code == 206:
            if response.headers.get("Content-Range") != f"bytes {start}-{end - 1}/{total}":
                raise OSError(tr("No se pudo descargar el fragmento."))
        elif response.status_code != 200 or start or end != total:
            raise OSError(tr("No se pudo descargar el fragmento."))
        for chunk in response.iter_content(128 * 1024):
            check()
            if len(chunk) > end - start:
                raise OSError(tr("No se pudo descargar el fragmento."))
            write(chunk)
            start += len(chunk)


def _check(cancel):
    if cancel.is_set():
        raise Cancelled()


def _pieces(size):
    # Varias conexiones también en los modelos pequeños. Limita las peticiones en los de 25 GB.
    parts = min(WORKERS, max(1, size // (128 * 1024)))
    step = min(128 * BLOCK, (size + parts - 1) // parts)
    return [(start, min(start + step, size)) for start in range(0, size, step)]


def _fetch(name, file, base, cancel, progress):
    target = _path(base, file)
    target.parent.mkdir(exist_ok=True)
    state = _safe(target.with_suffix(target.suffix + ".ranges"))
    total = file["size"]
    ranges = _pieces(total)
    if not target.exists() or target.stat().st_size != total:
        state.unlink(missing_ok=True)
        with target.open("wb") as out:
            out.truncate(total)
    completed = {}
    if state.exists():
        for line in state.read_text(encoding="ascii").splitlines():
            left, _, right = line.partition("-")
            if left.isdecimal() and right.isdecimal():
                completed[int(left)] = int(right)
    counts = {start: min(end, max(start, completed.get(start, start))) - start for start, end in ranges}
    lock = threading.Lock()
    failed = threading.Event()
    url = file_url(name, file)

    def check():
        _check(cancel)
        _check(failed)

    def part(start, end):
        for attempt in range(4):
            check()
            with target.open("r+b", buffering=0) as out:
                offset = start + counts[start]
                out.seek(offset)

                def write(chunk):
                    if out.write(chunk) != len(chunk):
                        raise OSError(tr("No se pudo escribir el modelo."))
                    with lock:
                        counts[start] += len(chunk)
                        progress(sum(counts.values()), False)

                try:
                    _transfer(url, offset, end, total, write, check)
                    if counts[start] != end - start:
                        raise OSError(tr("Fragmento incompleto."))
                except OSError:
                    check()
                    if counts[start] == end - start:
                        with lock:
                            counts[start] = 0
                    if attempt == 3:
                        raise
                    cancel.wait(0.35 * 2**attempt)
                    continue
            with lock, state.open("a", encoding="ascii") as log:
                log.write(f"{start}-{end}\n")
            return

    # Cada conexión escribe en su posición final. No hace falta duplicar 25 GB para unir las partes.
    progress(sum(counts.values()), False)
    try:
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            pending = [pool.submit(part, start, end) for start, end in ranges if counts[start] < end - start]
            try:
                for result in as_completed(pending):
                    result.result()
            finally:
                failed.set()
                for result in pending:
                    result.cancel()
    except (Cancelled, OSError):
        # Todos los hilos han cerrado el archivo. También se puede retomar un rango a medias.
        with state.open("a", encoding="ascii") as log:
            for start, end in ranges:
                if 0 < counts[start] < end - start:
                    log.write(f"{start}-{start + counts[start]}\n")
        raise
    digest = hashlib.sha256()
    with target.open("rb") as stream:
        while chunk := stream.read(4 * BLOCK):
            _check(cancel)
            digest.update(chunk)
            progress(stream.tell(), True)
    if digest.hexdigest() != file["sha256"]:
        state.unlink(missing_ok=True)
        target.unlink()
        raise OSError(tr("La verificación SHA-256 falló. Vuelve a descargar el modelo."))


def install(name, cancel, report):
    """Publica el directorio completo solo cuando cada archivo coincide con su SHA-256."""
    with _exclusive(name):
        base, final = folder(name, True), folder(name)
        if final.exists():
            raise FileExistsError(final)
        if not base.exists():
            base.mkdir()
            (base / RECEIPT).write_text(json.dumps(_identity(name)), encoding="utf8")
        if not _trusted(base, name):
            raise OSError(tr("El paquete no pertenece a esta instalación."))
        needed = sum(f["size"] for f in _files(name) if not _path(base, f).exists())
        if shutil.disk_usage(base).free < needed + 32 * BLOCK:
            raise OSError(tr("Espacio insuficiente para el modelo."))
        done = 0
        total = size_bytes(name)
        last = 0.0

        def progress(current, verifying):
            nonlocal last
            now = time.monotonic()
            if now - last >= 0.12 or current == file["size"]:
                report(done + current, total, verifying)
                last = now

        for file in _files(name):
            _check(cancel)
            _fetch(name, file, base, cancel, progress)
            done += file["size"]
        _check(cancel)
        for f in _files(name):
            p = _path(base, f)
            p.with_suffix(p.suffix + ".ranges").unlink(missing_ok=True)
        if final.exists():
            raise FileExistsError(final)
        base.rename(final)
        return final / relative_file(_files(name)[0])
