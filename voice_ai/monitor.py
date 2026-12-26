"""Métricas locales. PDH incluye adaptadores integrados y no necesita herramientas de NVIDIA."""

import ctypes as ct
import os
from ctypes import wintypes as wt
from dataclasses import dataclass

import psutil


class CounterValue(ct.Structure):
    _fields_ = [("status", wt.DWORD), ("value", ct.c_longlong)]


class CounterItem(ct.Structure):
    _fields_ = [("name", wt.LPWSTR), ("counter", CounterValue)]


class GpuMemory:
    """Suma el consumo del sistema por adaptador. Una consulta por hilo de monitorización."""

    def __init__(self):
        if os.name != "nt":
            raise OSError("PDH necesita Windows")
        self.lib = ct.WinDLL("pdh")
        self.query = wt.HANDLE()
        self.counters = []
        if self.lib.PdhOpenQueryW(None, 0, ct.byref(self.query)):
            raise OSError("PdhOpenQuery")
        for field in ("Dedicated Usage", "Shared Usage"):
            handle = wt.HANDLE()
            name = rf"\GPU Adapter Memory(*)\{field}"
            if self.lib.PdhAddEnglishCounterW(self.query, name, 0, ct.byref(handle)):
                self.close()
                raise OSError(field)
            self.counters.append(handle)

    def _bytes(self, handle):
        size, count = wt.DWORD(), wt.DWORD()
        args = (handle, 0x400, ct.byref(size), ct.byref(count))  # PDH_FMT_LARGE
        self.lib.PdhGetFormattedCounterArrayW(*args, None)
        if not size.value:
            return None
        buf = ct.create_string_buffer(size.value)
        if self.lib.PdhGetFormattedCounterArrayW(*args, buf):
            return None
        items = ct.cast(buf, ct.POINTER(CounterItem))
        values = [
            items[i].counter.value
            for i in range(count.value)
            if items[i].counter.status in (0, 1) and items[i].name != "_Total"
        ]
        return sum(values) if values else None

    def sample(self):
        if self.lib.PdhCollectQueryData(self.query):
            return None, None
        return tuple(self._bytes(c) for c in self.counters)

    def close(self):
        if self.query:
            self.lib.PdhCloseQuery(self.query)
            self.query = None


@dataclass(frozen=True)
class Resources:
    used: int
    total: int
    dedicated: int | None
    shared: int | None
    cpu: float


def monitor(stop, callback):
    try:
        gpu = GpuMemory()
    except (OSError, AttributeError):
        gpu = None
    try:
        while not stop.is_set():
            mem = psutil.virtual_memory()
            dedicated, shared = gpu.sample() if gpu else (None, None)
            callback(Resources(mem.total - mem.available, mem.total, dedicated, shared, psutil.cpu_percent()))
            if stop.wait(2):
                break
    finally:
        if gpu:
            gpu.close()


def speed(audio_seconds, generation_seconds):
    """Segundos de voz por segundo de cálculo."""
    if not audio_seconds or generation_seconds <= 0:
        return "—"
    return f"{audio_seconds / generation_seconds:.2f}×"
