import os
import shutil
import subprocess
import wave
from pathlib import Path

from voice_ai.config import ENGINE_RATE, NO_WINDOW
from voice_ai.optional import np
from voice_ai.translations import tr


def ffmpeg_available(exe: str) -> bool:
    return bool(shutil.which(exe)) or Path(exe).is_file()


def run_ffmpeg(cmd: list[str]) -> None:
    try:
        subprocess.run(cmd, check=True, capture_output=True, creationflags=NO_WINDOW)
    except FileNotFoundError:
        raise RuntimeError(
            tr("No se encontro ffmpeg ('{exe}'). Indica su ruta en Opciones avanzadas > Rutas.", exe=cmd[0])
        ) from None
    except subprocess.CalledProcessError as exc:
        tail = (exc.stderr or b"").decode("utf-8", "replace").strip().splitlines()[-3:]
        raise RuntimeError(tr("ffmpeg fallo: ") + " | ".join(tail)) from None


_WAV_DURATION_CACHE: dict = {}


def wav_duration_seconds(path: Path) -> float | None:
    """Duracion de un WAV leyendo solo su cabecera (vale para pcm16, pcm24 y float32)."""
    try:
        st = path.stat()
        signature = (st.st_mtime_ns, st.st_size)
        cached = _WAV_DURATION_CACHE.get(str(path))
        if cached and cached[0] == signature:
            return cached[1]
        duration = None
        with open(path, "rb") as fh:
            head = fh.read(12)
            if len(head) == 12 and head[:4] == b"RIFF" and head[8:12] == b"WAVE":
                byte_rate = 0
                while True:
                    chunk = fh.read(8)
                    if len(chunk) < 8:
                        break
                    chunk_id = chunk[:4]
                    size = int.from_bytes(chunk[4:], "little")
                    if chunk_id == b"fmt ":
                        fmt = fh.read(size)
                        if len(fmt) >= 12:
                            byte_rate = int.from_bytes(fmt[8:12], "little")
                        if size % 2:
                            fh.read(1)
                    elif chunk_id == b"data":
                        remaining = st.st_size - fh.tell()
                        if size == 0xFFFFFFFF or size > remaining:
                            size = remaining
                        if byte_rate > 0:
                            duration = size / byte_rate
                        break
                    else:
                        fh.seek(size + (size % 2), 1)
        _WAV_DURATION_CACHE[str(path)] = (signature, duration)
        return duration
    except OSError:
        return None


def wav_is_complete(path: Path) -> bool:
    """True si el WAV existe, tiene datos y no esta cortado (los datos declarados caben en el archivo).

    Una cabecera con tamano 0 o 0xFFFFFFFF se toma como "desconocido" y se acepta si hay datos.
    """
    try:
        size_on_disk = path.stat().st_size
        with open(path, "rb") as fh:
            head = fh.read(12)
            if len(head) != 12 or head[:4] != b"RIFF" or head[8:12] != b"WAVE":
                return False
            while True:
                chunk = fh.read(8)
                if len(chunk) < 8:
                    return False
                chunk_id = chunk[:4]
                size = int.from_bytes(chunk[4:], "little")
                if chunk_id == b"data":
                    remaining = size_on_disk - fh.tell()
                    if remaining <= 0:
                        return False
                    if size in (0, 0xFFFFFFFF):
                        return True
                    return size <= remaining
                fh.seek(size + (size % 2), 1)
    except OSError:
        return False


WAV_CODECS = {"pcm16": "pcm_s16le", "pcm24": "pcm_s24le", "float32": "pcm_f32le"}


def build_silence_wav(
    ffmpeg_exe: str, seconds: float, out_path: Path, sample_rate: int = 24000, out_format: str = "pcm16"
) -> None:
    cmd = [
        ffmpeg_exe,
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"anullsrc=r={sample_rate}:cl=mono",
        "-t",
        f"{seconds:.6f}",
        "-c:a",
        WAV_CODECS[out_format],
        str(out_path),
    ]
    run_ffmpeg(cmd)


def wav_sample_rate(path: Path) -> int:
    # El bloque puede venir de cualquier modelo y estar codificado en PCM o float.
    with path.open("rb") as stream:
        if stream.read(4) not in (b"RIFF", b"RF64"):
            raise ValueError("WAV inválido")
        stream.seek(12)
        while len(header := stream.read(8)) == 8:
            size = int.from_bytes(header[4:], "little")
            if header[:4] == b"fmt " and size >= 16:
                return int.from_bytes(stream.read(8)[4:8], "little")
            stream.seek(size + size % 2, 1)
    raise ValueError("WAV sin formato")


def concat_wavs_with_pause(
    ffmpeg_exe: str,
    wav_files: list[Path],
    pause_seconds: float,
    final_out: Path,
    temp_dir: Path,
    sample_rate: int = 24000,
    out_format: str = "pcm16",
) -> None:
    if len(wav_files) == 1:
        final_out.write_bytes(wav_files[0].read_bytes())
        return

    list_file = temp_dir / "concat_list.txt"
    silence_file = temp_dir / "pause_silence.wav"
    use_pause = pause_seconds > 0.0
    if use_pause:
        build_silence_wav(ffmpeg_exe, pause_seconds, silence_file, sample_rate, out_format)

    lines: list[str] = []
    for idx, wav in enumerate(wav_files):
        escaped = str(wav.resolve()).replace("'", "'\\''")
        lines.append(f"file '{escaped}'")
        if use_pause and idx < len(wav_files) - 1:
            esc_sil = str(silence_file.resolve()).replace("'", "'\\''")
            lines.append(f"file '{esc_sil}'")

    list_file.write_text("\n".join(lines), encoding="utf-8")
    cmd = [
        ffmpeg_exe,
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(list_file),
        "-c:a",
        WAV_CODECS[out_format],
        str(final_out),
    ]
    run_ffmpeg(cmd)


def playback_rate(path: Path) -> int:
    """48000 (VoxCPM2) y 44100 (Drama 3) se respetan; ENGINE_RATE para todos los demas."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(4096)
    except OSError:
        return ENGINE_RATE
    i = head.find(b"fmt ")
    rate = int.from_bytes(head[i + 12 : i + 16], "little") if i >= 0 else 0
    return rate if rate in (44100, 48000) else ENGINE_RATE


def decode_wav_pcm16_mono_24k(
    ffmpeg_exe: str, src_wav: Path, dst_wav: Path, out_rate: int = 24000
) -> tuple[int, float]:
    cmd = [
        ffmpeg_exe,
        "-y",
        "-i",
        str(src_wav),
        "-ac",
        "1",
        "-ar",
        str(out_rate),
        "-c:a",
        "pcm_s16le",
        str(dst_wav),
    ]
    run_ffmpeg(cmd)
    with wave.open(str(dst_wav), "rb") as wf:
        frames = wf.getnframes()
        rate = wf.getframerate() or 24000
    return rate, frames / float(rate)


def write_sliced_wav(src_pcm_wav: Path, dst_wav: Path, start_sec: float, rate: int = 24000) -> None:
    with wave.open(str(src_pcm_wav), "rb") as wf:
        n_channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        framerate = wf.getframerate() or rate
        total_frames = wf.getnframes()
        start_frame = min(max(0, int(start_sec * framerate)), total_frames)
        wf.setpos(start_frame)
        pcm_data = wf.readframes(total_frames - start_frame)

    with wave.open(str(dst_wav), "wb") as out:
        out.setnchannels(n_channels)
        out.setsampwidth(sampwidth)
        out.setframerate(framerate)
        out.writeframes(pcm_data)


def decode_audio_f32_mono(ffmpeg_exe: str, src: Path, rate: int = ENGINE_RATE):
    """Decodifica cualquier audio a un array float32 mono (sin archivos temporales)."""
    cmd = [ffmpeg_exe, "-v", "error", "-i", str(src), "-vn", "-f", "f32le", "-ac", "1", "-ar", str(rate), "-"]
    try:
        proc = subprocess.run(cmd, capture_output=True, creationflags=NO_WINDOW)
    except FileNotFoundError:
        raise RuntimeError(
            tr(
                "No se encontro ffmpeg ('{exe}'). Indica su ruta en Opciones avanzadas > Rutas.",
                exe=ffmpeg_exe,
            )
        ) from None
    if proc.returncode != 0:
        tail = proc.stderr.decode("utf-8", "replace").strip().splitlines()[-3:]
        raise RuntimeError(tr("ffmpeg fallo: ") + " | ".join(tail))
    return np.frombuffer(proc.stdout, dtype="<f4").copy()


def save_server_wav(cfg: dict, data: bytes, part: Path) -> None:
    """Guarda un bloque del servidor con la ganancia, el limite de picos y el formato elegidos."""
    raw = part.with_name(part.stem + "_srv.wav")
    done = part.with_name(part.stem + "_out.wav")
    filters = []
    if cfg["peak_policy"] == "hard_clip":
        limit = 10 ** (cfg["ceiling_dbfs"] / 20)
        filters.append(f"aeval=clip(val(0)\\,-{limit:.9f}\\,{limit:.9f})")
    if cfg["peak_policy"] == "lookahead":
        limit = max(0.0625, min(1.0, 10 ** (cfg["ceiling_dbfs"] / 20)))
        filters.append(f"alimiter=limit={limit:.6f}:level=false")
    codec = {"pcm24": "pcm_s24le", "float32": "pcm_f32le"}.get(cfg["out_format"], "pcm_s16le")
    try:
        raw.write_bytes(data)
        if not filters and codec == "pcm_s16le":
            os.replace(raw, part)
            return
        cmd = [cfg["ffmpeg"], "-y", "-v", "error", "-i", str(raw)]
        if filters:
            cmd += ["-af", ",".join(filters)]
        cmd += ["-c:a", codec, str(done)]
        result = subprocess.run(cmd, capture_output=True, creationflags=NO_WINDOW)
        if result.returncode != 0:
            raise RuntimeError("ffmpeg: " + result.stderr.decode("utf-8", "replace").strip())
        os.replace(done, part)
    finally:
        raw.unlink(missing_ok=True)
        done.unlink(missing_ok=True)
