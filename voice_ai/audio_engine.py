import threading

from voice_ai.config import ENGINE_RATE
from voice_ai.optional import sd


class AudioEngine:
    """Reproductor en memoria con sounddevice (salida predeterminada del sistema) y saltos instantaneos."""

    def __init__(self) -> None:
        self.rate = ENGINE_RATE
        self.data = None  # audio cargado (float32 mono)
        self.pos = 0  # indice de la muestra actual
        self.playing = False
        self.ended = False
        self._stream = None
        self._lock = threading.Lock()

    @property
    def loaded(self) -> bool:
        return self.data is not None and len(self.data) > 0

    def load(self, data, rate: int) -> None:
        with self._lock:
            self.playing = False
            self.ended = False
            self.data = data
            self.rate = rate
            self.pos = 0

    def media_duration(self) -> float:
        return (len(self.data) / float(self.rate)) if self.loaded else 0.0

    def media_position(self) -> float:
        with self._lock:
            return self.pos / float(self.rate) if self.loaded else 0.0

    def seek_media(self, seconds: float) -> None:
        with self._lock:
            if self.data is None:
                return
            self.pos = min(int(max(0.0, seconds) * self.rate), len(self.data))
            self.ended = False

    def play(self, seconds: float | None = None) -> None:
        if seconds is not None:
            self.seek_media(seconds)
        if self._stream is None or int(self._stream.samplerate) != int(self.rate):
            self._close_stream()
            self._stream = sd.OutputStream(
                samplerate=self.rate, channels=1, dtype="float32", callback=self._callback
            )
        with self._lock:
            self.ended = False
            self.playing = True
        if not self._stream.active:
            self._stream.start()

    def pause(self) -> None:
        with self._lock:
            self.playing = False

    def refresh_output(self) -> None:
        """PortAudio fija la salida predeterminada al arrancar: se reinicia para seguir la del sistema."""
        self.close()
        try:
            sd._terminate()
            sd._initialize()
        except Exception:
            pass

    def _callback(self, outdata, frames, _time_info, _status) -> None:
        with self._lock:
            data = self.data
            if self.playing and data is not None:
                pos = self.pos
                count = max(0, min(frames, len(data) - pos))
                if count:
                    outdata[:count, 0] = data[pos : pos + count]
                    self.pos = pos + count
                if count < frames:
                    outdata[count:, 0] = 0.0
                if self.pos >= len(data):
                    self.playing = False
                    self.ended = True
                return
        outdata.fill(0.0)

    def _close_stream(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.abort()
                stream.close()
            except Exception:
                pass

    def close(self) -> None:
        with self._lock:
            self.playing = False
        self._close_stream()
