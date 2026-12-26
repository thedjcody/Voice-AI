"""Offline installation check, run before opening the editor or creating user data."""

import ctypes
import os
import subprocess
import tempfile
import traceback

from voice_ai.config import DEFAULT_FFMPEG, NO_WINDOW, RESOURCES


def _check():
    import ssl
    import tkinter as tk

    import numpy
    import psutil
    import requests
    import sounddevice
    from PIL import Image, ImageTk
    from tkinterdnd2 import TkinterDnD

    from voice_ai.translations import PACKS

    root = tk.Tk()
    root.withdraw()
    try:
        TkinterDnD._require(root)
        with Image.open(RESOURCES / "assets/voice_ai.png") as image:
            ImageTk.PhotoImage(image, master=root)
        root.update_idletasks()
    finally:
        root.destroy()
    if not {"es", "pt", "en"} <= PACKS.keys():
        raise RuntimeError("Missing language resources")
    ssl.create_default_context(cafile=requests.certs.where())
    numpy.zeros(8, dtype="float32").sum()
    psutil.virtual_memory()
    sounddevice.get_portaudio_version()
    engine = RESOURCES / "engine"
    with os.add_dll_directory(str(engine)):
        ctypes.CDLL(str(engine / "libespeak-ng.dll"))
    if not (engine / "espeak-ng-data/phontab").is_file():
        raise FileNotFoundError("espeak-ng-data")
    for backend in ("cuda", "hip", "cpu", "v099", ""):
        server = engine / backend / "audiocpp_server.exe"
        if not server.is_file():
            raise FileNotFoundError(server)
        # No se exige una tarjeta de un fabricante concreto para instalar la aplicación.
        if backend not in ("hip", "cuda"):
            subprocess.run(
                [str(server), "--list-devices"],
                cwd=server.parent,
                capture_output=True,
                check=True,
                timeout=30,
                creationflags=NO_WINDOW,
            )
    from voice_ai.metadata import read_wav_info

    for name in ("Man.wav", "Woman.wav", "notification.wav"):
        media = RESOURCES / "assets/defaults" / name
        if name != "notification.wav" and not read_wav_info(media).get("text"):
            raise RuntimeError(f"Missing transcript: {name}")
        subprocess.run(
            [DEFAULT_FFMPEG, "-v", "error", "-xerror", "-i", str(media), "-f", "null", "-"],
            capture_output=True,
            check=True,
            timeout=30,
            creationflags=NO_WINDOW,
        )


def check_runtime():
    """Return an exit status for MSI and the portable launcher, even with no console."""
    try:
        _check()
    except Exception:
        with tempfile.NamedTemporaryFile(
            prefix="VoiceAI-check-",
            suffix=".log",
            mode="w",
            encoding="utf8",
            delete=False,
        ) as stream:
            traceback.print_exc(file=stream)
        return 1
    return 0
