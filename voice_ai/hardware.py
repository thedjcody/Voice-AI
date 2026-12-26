"""Adaptadores de Windows y rutas de cálculo que audio.cpp puede abrir."""

import ctypes as ct
import os
import re
import subprocess
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from uuid import UUID

from voice_ai.config import NO_WINDOW, RESOURCES

ENGINE = RESOURCES / "engine"
GIB = 1024**3


@dataclass(frozen=True)
class Adapter:
    name: str
    vendor: int
    integrated: bool
    dedicated: int
    shared: int

    @property
    def preferred(self):
        if self.integrated:
            return "vulkan"
        return {0x10DE: "cuda", 0x1002: "hip", 0x1022: "hip"}.get(self.vendor, "vulkan")


def _guid(text):
    return (ct.c_byte * 16).from_buffer_copy(UUID(text).bytes_le)


def _method(obj, index, result, *args):
    vtable = ct.cast(obj, ct.POINTER(ct.POINTER(ct.c_void_p))).contents
    return ct.WINFUNCTYPE(result, ct.c_void_p, *args)(vtable[index])


def _release(handle):
    if handle:
        _method(handle, 2, ct.c_uint32)(handle)


@lru_cache(maxsize=1)
def adapters():
    if os.name != "nt":
        return ()
    factory, listing = ct.c_void_p(), ct.c_void_p()
    try:
        create = ct.WinDLL("dxcore").DXCoreCreateAdapterFactory
        create.argtypes = (ct.c_void_p, ct.POINTER(ct.c_void_p))
        create.restype = ct.c_long
        if create(_guid("78ee5945-c36e-4b13-a669-005dd11c0f06"), ct.byref(factory)) < 0:
            return ()
        make_list = _method(factory, 3, ct.c_long, ct.c_uint32, ct.c_void_p, ct.c_void_p, ct.c_void_p)
        if (
            make_list(
                factory,
                1,
                _guid("8c47866b-7583-450d-f0f0-6bada895af4b"),
                _guid("526c7776-40e9-459b-b711-f32ad76dfc28"),
                ct.byref(listing),
            )
            < 0
        ):
            return ()
        result = []
        count = _method(listing, 4, ct.c_uint32)(listing)
        get_adapter = _method(listing, 3, ct.c_long, ct.c_uint32, ct.c_void_p, ct.c_void_p)
        for index in range(count):
            handle = ct.c_void_p()
            if (
                get_adapter(listing, index, _guid("f0db4c7f-fe5a-42a2-bd62-f2a6cf6fc83e"), ct.byref(handle))
                < 0
            ):
                continue
            try:
                if adapter := _read_adapter(handle):
                    result.append(adapter)
            finally:
                _release(handle)
        return tuple(result)
    except (AttributeError, OSError):
        return ()
    finally:
        _release(listing)
        _release(factory)


def _read_adapter(handle):
    get = _method(handle, 6, ct.c_long, ct.c_uint32, ct.c_size_t, ct.c_void_p)

    def property_value(key, value):
        return get(handle, key, ct.sizeof(value), ct.byref(value)) >= 0

    physical, integrated = ct.c_bool(), ct.c_bool()
    if not property_value(11, physical) or not physical.value:
        return None
    property_value(12, integrated)
    dedicated, shared = ct.c_uint64(), ct.c_uint64()
    # DXCore devuelve capacidades de 64 bits por adaptador, no el consumo agregado de PDH.
    property_value(7, dedicated)
    property_value(9, shared)
    ids = (ct.c_uint32 * 4)()
    property_value(3, ids)
    size = ct.c_size_t()
    method = _method(handle, 7, ct.c_long, ct.c_uint32, ct.c_void_p)
    if method(handle, 2, ct.byref(size)) < 0 or not 0 < size.value < 32768:
        return None
    description = ct.create_string_buffer(size.value)
    if not property_value(2, description):
        return None
    return Adapter(
        description.value.decode("utf-8", "replace"), ids[0], integrated.value, dedicated.value, shared.value
    )


@dataclass(frozen=True)
class Device:
    backend: str
    index: str
    name: str
    kind: str


def parse_devices(output):
    pattern = r'(?im)^(cpu|cuda|hip|rocm|vulkan):(\d+)\s+"([^"]+)"\s+\[([^\]]+)\]'
    return tuple(
        Device(canonical_backend(backend), index, name.strip(), kind.upper())
        for backend, index, name, kind in re.findall(pattern, output)
    )


def canonical_backend(name):
    name = name.lower().strip()
    return "hip" if name == "rocm" else name


def detect_server(server_exe):
    path = Path(server_exe).resolve()
    try:
        return _detect_server(path, path.stat().st_mtime_ns)
    except OSError:
        return ()


@lru_cache(maxsize=24)
def _detect_server(path, _mtime):
    try:
        proc = subprocess.run(
            [str(path), "--list-devices"],
            cwd=path.parent,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=NO_WINDOW,
            timeout=7,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ()
    return parse_devices(proc.stdout + "\n" + proc.stderr) if proc.returncode == 0 else ()


def adapter_for(dev, available):
    if dev is None or dev.backend == "cpu":
        return None

    def normalize(label):
        return "".join(re.findall(r"[a-z0-9]+", label.lower().split("(")[0]))

    target = normalize(dev.name)
    matches = [a for a in available if normalize(a.name) in target or target in normalize(a.name)]
    return matches[0] if len(matches) == 1 else available[0] if len(available) == 1 else None


@dataclass(frozen=True)
class Route:
    server_exe: Path
    device: Device
    adapter: Adapter | None


def resolve_route(server_exe, backend, device, *, preferred_server=None, available=None):
    """Devuelve una ruta real. En modo manual exige el backend y el índice elegidos."""
    available = adapters() if available is None else available
    primary = max(available, default=None, key=lambda a: (not a.integrated, a.dedicated))
    requested = canonical_backend(backend)
    if requested == "auto":
        preferred = primary.preferred if primary else "vulkan"
        order = dict.fromkeys((preferred, "vulkan", "cpu"))
    else:
        order = (requested,)
    for mode in order:
        candidates = [preferred_server, server_exe]
        if mode in ("hip", "cuda"):
            candidates.insert(0, ENGINE / mode / "audiocpp_server.exe")
        elif mode == "vulkan":
            candidates.append(ENGINE / "v099" / "audiocpp_server.exe")
        for candidate in dict.fromkeys(c for c in candidates if c):
            choices = [d for d in detect_server(candidate) if d.backend == mode]
            if requested != "auto":
                chosen = next((d for d in choices if d.index == device), None)
            else:
                chosen = next((d for d in choices if primary and adapter_for(d, available) == primary), None)
                if chosen is None and choices:
                    chosen = next((d for d in choices if d.kind == "GPU"), choices[0])
            if chosen:
                return Route(Path(candidate).resolve(), chosen, adapter_for(chosen, available))
    return None


def assess_memory(model_bytes, adapter, cpu=False):
    """Estima el peso que compite por memoria; el pico real depende del motor y el modelo."""
    if cpu:
        return "CPU"
    if not adapter or not (adapter.dedicated or adapter.shared):
        return "Sin datos de GPU"
    if model_bytes > adapter.dedicated + adapter.shared:
        return "Supera VRAM y memoria compartida"
    if model_bytes > adapter.dedicated:
        return "Supera la VRAM dedicada"
    if model_bytes >= adapter.dedicated * 0.80:
        return "VRAM ajustada"
    return "Dentro de la VRAM por tamaño"
