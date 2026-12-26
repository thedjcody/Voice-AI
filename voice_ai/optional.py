try:
    import winsound
except ImportError:
    winsound = None

try:
    import numpy as np
    import sounddevice as sd
except Exception:  # sin estas librerias el programa usa el reproductor basico (winsound)
    np = None
    sd = None

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD

    DND_BASES: tuple = (TkinterDnD.DnDWrapper,)
except ImportError:  # sin esta libreria no se pueden arrastrar archivos a la ventana
    DND_FILES = None
    TkinterDnD = None
    DND_BASES = ()
