"""Identidad de Voice AI para la barra de tareas de Windows."""

import ctypes
import logging
import os
import threading
from contextlib import contextmanager
from ctypes import wintypes

from voice_ai.config import RESOURCES

APP_ID = "Astra.VoiceAI.Desktop"
ICON = str(RESOURCES / "assets" / "voice_ai.ico")


def register_app_id():
    """Windows debe conocer la identidad antes de que Tk cree la primera ventana."""
    if os.name != "nt":
        return
    set_id = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
    set_id.argtypes = [wintypes.LPCWSTR]
    set_id.restype = ctypes.c_long
    result = set_id(APP_ID)
    if result:
        logging.warning("AppUserModelID: HRESULT %#x", result)


def set_window_icons(root):
    root.iconbitmap(default=ICON)
    root.iconbitmap(ICON)
    if os.name != "nt":
        return

    # Tk utiliza un mismo HICON para los dos tamaños en algunas versiones.
    # Asignamos al marco nativo la variante del ICO que corresponde a cada uso.
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    load = user32.LoadImageW
    load.argtypes = [
        wintypes.HINSTANCE,
        wintypes.LPCWSTR,
        wintypes.UINT,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    load.restype = wintypes.HICON
    send = user32.SendMessageW
    send.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    send.restype = ctypes.c_ssize_t
    user32.DestroyIcon.argtypes = [wintypes.HICON]
    hwnd = int(root.frame(), 0)
    owned = []
    for kind, metric in ((0, 49), (1, 11)):  # ICON_SMALL / ICON_BIG, SM_CXSMICON / SM_CXICON
        size = user32.GetSystemMetrics(metric)
        handle = load(None, ICON, 1, size, size, 0x0010)  # IMAGE_ICON, LR_LOADFROMFILE
        if handle:
            send(hwnd, 0x0080, kind, handle)  # WM_SETICON
            owned.append(handle)
        else:
            logging.warning("LoadImageW: %s", ctypes.get_last_error())

    def release(event):
        if event.widget is root:
            for handle in owned:
                user32.DestroyIcon(handle)
            owned.clear()

    root.bind("<Destroy>", release, add="+")


@contextmanager
def center_native_picker(owner):
    """Centra el selector nativo de archivos de esta ventana al aparecer en Windows."""
    if os.name != "nt":
        yield
        return

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    hwnd = wintypes.HWND(int(owner.frame(), 0))
    cx = owner.winfo_rootx() + owner.winfo_width() // 2
    cy = owner.winfo_rooty() + owner.winfo_height() // 2
    user32.GetWindow.restype = wintypes.HWND
    user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    stop = threading.Event()

    def position():
        # El bucle del selector es nativo. Este hilo no llama a Tk ni cambia otras aplicaciones.
        name = ctypes.create_unicode_buffer(64)
        rect = wintypes.RECT()
        pid = wintypes.DWORD()
        for _ in range(200):
            if stop.wait(0.015):
                return
            popup = wintypes.HWND(user32.GetWindow(hwnd, 6))  # GW_ENABLEDPOPUP
            if not popup or popup.value == hwnd.value or not user32.IsWindowVisible(popup):
                continue
            user32.GetWindowThreadProcessId(popup, ctypes.byref(pid))
            if pid.value != os.getpid() or user32.GetWindow(popup, 4) != hwnd.value:  # GW_OWNER
                continue
            user32.GetClassNameW(popup, name, len(name))
            if name.value != "#32770" or not user32.GetWindowRect(popup, ctypes.byref(rect)):
                continue
            x = cx - (rect.right - rect.left) // 2
            y = cy - (rect.bottom - rect.top) // 2
            # Conserva el tamaño, el orden y el foco elegidos por Windows.
            if not stop.is_set():
                user32.SetWindowPos(popup, None, x, y, 0, 0, 0x4015)
            return

    worker = threading.Thread(target=position, daemon=True)
    worker.start()
    try:
        yield
    finally:
        stop.set()
        worker.join(timeout=0.1)


@contextmanager
def single_instance(name="Local\\Astra.VoiceAI.Instance"):
    """Mutex de sesión que Windows libera aunque Voice AI se cierre de golpe."""
    if os.name != "nt":
        yield True
        return
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateMutexW
    create.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    create.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = create(None, False, name)
    error = ctypes.get_last_error()
    if not handle:
        raise ctypes.WinError(error)
    try:
        yield error != 183  # ERROR_ALREADY_EXISTS
    finally:
        kernel.CloseHandle(handle)


_WINDOW_PROPERTY = "Astra.VoiceAI.Primary"


def mark_primary_window(root):
    if os.name == "nt":
        set_prop = ctypes.windll.user32.SetPropW
        set_prop.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.HANDLE]
        set_prop(int(root.frame(), 0), _WINDOW_PROPERTY, 1)


def bring_primary_to_front():
    if os.name != "nt":
        return
    user = ctypes.windll.user32
    user.GetPropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
    user.GetPropW.restype = wintypes.HANDLE
    user.GetLastActivePopup.argtypes = [wintypes.HWND]
    user.GetLastActivePopup.restype = wintypes.HWND
    user.IsIconic.argtypes = [wintypes.HWND]
    user.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user.SetForegroundWindow.argtypes = [wintypes.HWND]

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def find(hwnd, _):
        if not user.GetPropW(hwnd, _WINDOW_PROPERTY):
            return True
        if user.IsIconic(hwnd):
            user.ShowWindow(hwnd, 9)  # SW_RESTORE
        user.SetForegroundWindow(user.GetLastActivePopup(hwnd) or hwnd)
        return False

    user.EnumWindows(find, 0)
