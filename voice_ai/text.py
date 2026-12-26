import difflib
import math
import re
from pathlib import Path

from voice_ai.translations import tr

REPEAT_LIMIT = 0.75  # a partir de este parecido dos textos se consideran el mismo


def text_similarity(a: str, b: str) -> float:
    """Parecido de 0 a 1, caracter por caracter (mayusculas y espacios cuentan). 0 si no llega al limite."""
    if a == b:
        return 1.0
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    # las dos estimaciones rapidas descartan textos que no pueden llegar al limite
    if matcher.real_quick_ratio() < REPEAT_LIMIT or matcher.quick_ratio() < REPEAT_LIMIT:
        return 0.0
    ratio = matcher.ratio()
    return ratio if ratio >= REPEAT_LIMIT else 0.0


def parse_number(raw, label, kind=float, minimum=None, maximum=None, exclusive_min=False):
    text = str(raw).strip().replace(",", ".")
    if not text:
        raise ValueError(tr("'{label}' esta vacio.", label=label))
    try:
        value = float(text)
        if not math.isfinite(value) or (kind is int and not value.is_integer()):
            raise ValueError
        if kind is int:
            value = int(value)
    except ValueError:
        raise ValueError(
            tr("'{label}' debe ser un numero (ahora: {text}).", label=label, text=text)
        ) from None
    if minimum is not None and (value < minimum or (exclusive_min and value == minimum)):
        cmp = tr("mayor que") if exclusive_min else tr("como minimo")
        raise ValueError(tr("'{label}' debe ser {cmp} {limit}.", label=label, cmp=cmp, limit=f"{minimum:g}"))
    if maximum is not None and value > maximum:
        raise ValueError(tr("'{label}' debe ser como maximo {limit}.", label=label, limit=f"{maximum:g}"))
    return value


def first_n_words(text: str, count: int = 8) -> str:
    words = re.sub(r"\s+", " ", text.strip()).split()
    if not words:
        return tr("sin texto")
    snippet = " ".join(words[:count])
    return f"{snippet}..." if len(words) > count else snippet


def filename_from_first_words(text: str, count: int = 5) -> str:
    words = re.sub(r"\s+", " ", text.strip()).split()[:count]
    cleaned = [re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "", w).strip(" .") for w in words]
    cleaned = [w for w in cleaned if w]
    base = " ".join(cleaned) if cleaned else "audio"
    return f"{base[:120]}.wav"


def unique_wav_path(out_dir: Path, source_text: str) -> Path:
    base_name = filename_from_first_words(source_text, 5)
    candidate = out_dir / base_name
    if not candidate.exists():
        return candidate
    stem = candidate.stem
    idx = 2
    while True:
        alt = out_dir / f"{stem}_{idx}.wav"
        if not alt.exists():
            return alt
        idx += 1


def format_mmss(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    m, s = divmod(total, 60)
    return f"{m:02d}:{s:02d}"


def format_duration(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_gen_time(seconds: float) -> str:
    """Tiempo de generacion en texto corto: '45 s', '3 min 05 s', '1 h 02 min'."""
    total = max(0, int(round(seconds)))
    if total < 60:
        return f"{total} s"
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours} h {minutes:02d} min"
    return f"{minutes} min {secs:02d} s"


def split_text_chunks(text: str, words_per_chunk: int, tag_chunk: bool) -> list[str]:
    clean = re.sub(r"\r\n?", "\n", text).strip()
    if not clean:
        return []
    if tag_chunk:
        raw_parts = [p.strip() for p in re.split(r"(?=\[[^\]]+\])|\n+", clean) if p.strip()]
    else:
        raw_parts = [p.strip() for p in re.split(r"\n+", clean) if p.strip()]

    units: list[str] = []
    for part in raw_parts:
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", part) if s.strip()]
        units.extend(sentences if sentences else [part])

    limit = max(5, int(words_per_chunk))
    chunks: list[str] = []
    current: list[str] = []
    current_words = 0

    for unit in units:
        if tag_chunk and unit.startswith("[") and current:
            chunks.append(" ".join(current))
            current, current_words = [], 0
        u_words = unit.split()
        if len(u_words) > limit:
            if current:
                chunks.append(" ".join(current))
                current, current_words = [], 0
            for i in range(0, len(u_words), limit):
                chunks.append(" ".join(u_words[i : i + limit]))
            continue

        if current_words + len(u_words) > limit and current:
            chunks.append(" ".join(current))
            current = list(u_words)
            current_words = len(u_words)
        else:
            current.extend(u_words)
            current_words += len(u_words)

    if current:
        chunks.append(" ".join(current))
    return chunks


def chunk_spans(text: str, words_per_chunk: int, tag_chunk: bool) -> tuple[list[tuple[int, int]], int]:
    """Posicion (inicio, fin) de cada bloque dentro del texto y cuantos cortes caen a media frase."""
    spans: list[tuple[int, int]] = []
    pos = 0
    for chunk in split_text_chunks(text, words_per_chunk, tag_chunk):
        start = None
        for word in chunk.split():
            found = text.find(word, pos)
            if start is None:
                start = found
            pos = found + len(word)
        spans.append((start, pos))
    mid = 0
    for (_start, end), (following, _end) in zip(spans, spans[1:]):
        at_end = re.search(r"[.!?…][\"'»”’)\]]*$", text[:end])
        if not (at_end or "\n" in text[end:following] or (tag_chunk and text[following] == "[")):
            mid += 1
    return spans, mid
