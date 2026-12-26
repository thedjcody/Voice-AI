"""Forma de onda decodificada en segundo plano y navegación sincronizada con el reproductor."""

import subprocess
import threading
import tkinter as tk
from pathlib import Path

import numpy as np

from voice_ai.audio_processing import wav_duration_seconds
from voice_ai.config import NO_WINDOW
from voice_ai.translations import tr


def read_peaks(path: Path, ffmpeg: str, cancel, bins=1000):
    duration = wav_duration_seconds(path)
    if not duration:
        return []
    # Resolución acotada aun con narraciones de varias horas.
    step = max(1, int(8000 * duration / bins + 0.9999))
    result = []
    cmd = [
        ffmpeg,
        "-nostdin",
        "-v",
        "error",
        "-i",
        str(path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "8000",
        "-f",
        "f32le",
        "-",
    ]
    with subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW
    ) as proc:
        try:
            while not cancel.is_set():
                block = proc.stdout.read(step * 4)
                if not block:
                    break
                result.append(float(np.max(np.abs(np.frombuffer(block, dtype="<f4")))))
            if cancel.is_set() or proc.wait() != 0:
                return []
        finally:
            if proc.poll() is None:
                proc.kill()
    return result


class Waveform(tk.Canvas):
    def __init__(self, master, app):
        super().__init__(master, height=68, width=20, bd=0, highlightthickness=0, cursor="hand2")
        self.app = app
        self.path = None
        self.signature = None
        self.peaks = []
        self.bars = []
        self.cancel = threading.Event()
        self.played = 0
        self.loading = False
        self.bind("<Configure>", self.draw)
        self.bind("<ButtonPress-1>", self.press)
        self.bind("<B1-Motion>", self.drag)
        self.bind("<ButtonRelease-1>", self.release)
        app.seek_var.trace_add("write", self.position)

    def select(self, path):
        sig = self.app._file_sig(path) if path else None
        if (path, sig) == (self.path, self.signature):
            return
        self.cancel.set()
        self.cancel = cancel = threading.Event()
        self.path, self.signature = path, sig
        self.peaks = []
        self.loading = bool(path)
        self.draw()
        if not path:
            return
        ffmpeg = self.app.ffmpeg_var.get().strip() or "ffmpeg"

        def collect():
            try:
                peaks = read_peaks(path, ffmpeg, cancel)
            except (OSError, ValueError):
                peaks = []
            if not cancel.is_set():
                self.app._post(lambda: self.loaded(cancel, peaks))

        threading.Thread(target=collect, daemon=True).start()

    def loaded(self, cancel, peaks):
        if cancel.is_set():
            return
        self.loading = False
        self.peaks = peaks
        self.draw()

    def draw(self, _event=None):
        t = self.app._t()
        self.configure(bg=t["input"])
        width, height = self.winfo_width(), self.winfo_height()
        self.delete("all")
        self.bars = []
        self.played = 0
        if width < 10:
            return
        if not self.peaks:
            label = (
                "Leyendo audio…"
                if self.loading
                else ("Vista previa no disponible" if self.path else "Selecciona un audio para ver la onda")
            )
            self.create_text(width / 2, height / 2, text=tr(label), fill=t["muted"], font=("Segoe UI", 9))
            return
        count = min(max(1, width // 4), len(self.peaks))
        peak = max(max(self.peaks), 0.00001)
        for i in range(count):
            a, b = (i * len(self.peaks) // count, (i + 1) * len(self.peaks) // count)
            level = max(self.peaks[a:b]) / peak
            r = max(1, level * (height / 2 - 6))
            x = (i + 0.5) * width / count
            self.bars.append(
                self.create_line(
                    x, height / 2 - r, x, height / 2 + r, width=2, capstyle="round", fill=t["wave"]
                )
            )
        self.cursor_line = self.create_line(0, 0, 0, height, fill=t["accent"], width=2)
        self.position()

    def position(self, *_):
        if not self.bars or self.app.player_duration <= 0:
            return
        fraction = max(0, min(1, self.app.seek_var.get() / self.app.player_duration))
        end = int(fraction * len(self.bars))
        t = self.app._t()
        for i in range(min(end, self.played), max(end, self.played)):
            self.itemconfigure(self.bars[i], fill=t["accent" if i < end else "wave"])
        self.played = end
        x = fraction * self.winfo_width()
        self.coords(self.cursor_line, x, 0, x, self.winfo_height())

    def press(self, event):
        if not self.path:
            return
        if self.app.player_source_wav != self.path and not self.app._prepare_player_source(self.path):
            return
        self.app._on_seek_press(event)
        self.drag(event)

    def drag(self, event):
        if self.app.player_seeking:
            self.app._seek_from_widget_event(event)

    def release(self, event):
        if self.app.player_seeking:
            self.app._on_seek_release(event)
