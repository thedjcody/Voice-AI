"""Centrado, bloqueo y fondo de los diálogos de Voice AI."""

import logging
import os
import tkinter as tk
from dataclasses import dataclass
from tkinter import filedialog, ttk

from PIL import Image, ImageFilter, ImageGrab, ImageTk

from voice_ai.desktop import center_native_picker
from voice_ai.translations import tr


def soften(image: Image.Image) -> Image.Image:
    """Desenfoque suave a media resolución y un velo oscuro del 26 %."""
    small = image.reduce(2).filter(ImageFilter.GaussianBlur(1.05))
    return small.point(lambda c: c * 0.74).resize(image.size, Image.Resampling.BILINEAR)


def _cover(owner):
    # PrintWindow solo lee el área cliente de esta ventana. La imagen nunca sale de memoria.
    if os.name != "nt" or not owner.winfo_viewable():
        return None
    try:
        frame = ImageGrab.grab(window=owner.winfo_id())
        image = ImageTk.PhotoImage(soften(frame), master=owner)
        cover = tk.Label(owner, image=image, bg="#0a0b10", bd=0, highlightthickness=0, takefocus=False)
        cover.image = image
        cover.place(x=0, y=0, relwidth=1, relheight=1)
        cover.lift()
        owner.update_idletasks()
        return cover
    except (OSError, ValueError, tk.TclError):
        logging.exception("No se pudo desenfocar la ventana")
        return None


@dataclass
class _Layer:
    owner: tk.Misc
    window: tk.Toplevel
    focus: tk.Misc | None
    cover: tk.Label | None
    pending_destroy: bool | None = None


class ModalManager:
    """Cada diálogo suspende solo a su padre. Al salir se restaura la capa anterior."""

    def __init__(self, root):
        self.root = root
        self._layers: list[_Layer] = []

    @property
    def active(self):
        return self._layers[-1].window if self._layers else self.root

    def is_open(self, window):
        return any(layer.window is window for layer in self._layers)

    def show(self, window, *, focus=None, size=None):
        if self.is_open(window):
            self.active.lift()
            return
        owner = self.active
        window.configure(background=self.root._t()["card"])
        window.transient(owner)
        self.root._apply_dwm_titlebar(window)
        owner.update_idletasks()
        width, height = size or (window.winfo_reqwidth(), window.winfo_reqheight())
        x = owner.winfo_rootx() + (owner.winfo_width() - width) // 2
        y = owner.winfo_rooty() + (owner.winfo_height() - height) // 2
        geometry = f"{width}x{height}" if size else ""
        window.geometry(f"{geometry}+{x}+{y}")
        layer = _Layer(owner, window, owner.focus_get(), _cover(owner))
        self._layers.append(layer)
        try:
            window.deiconify()
            window.lift()
            window.update_idletasks()
            # Compensa la barra de título de Windows con las dimensiones reales de cada ventana.
            dx = (
                owner.winfo_rootx()
                + owner.winfo_width() // 2
                - window.winfo_rootx()
                - window.winfo_width() // 2
            )
            dy = (
                owner.winfo_rooty()
                + owner.winfo_height() // 2
                - window.winfo_rooty()
                - window.winfo_height() // 2
            )
            if dx or dy:
                window.geometry(f"+{window.winfo_x() + dx}+{window.winfo_y() + dy}")
            window.grab_set()
            if os.name == "nt":
                owner.attributes("-disabled", True)
            (focus or window).focus_set()
        except Exception:
            self.close(window, destroy=False)
            raise

    def close(self, window, *, destroy=True):
        if not self.is_open(window):
            return
        if window is not self.active:
            # El motor puede terminar un trabajo mientras hay una confirmación encima.
            for layer in self._layers:
                if layer.window is window:
                    layer.pending_destroy = destroy
            return
        layer = self._layers.pop()
        owner = layer.owner
        if os.name == "nt":
            owner.attributes("-disabled", False)
        window.grab_release()
        window.withdraw()
        if layer.cover is not None:
            layer.cover.destroy()
            layer.cover.image = None
        if destroy:
            window.destroy()
        if self._layers:
            pending = self._layers[-1].pending_destroy
            if pending is not None:
                self.close(owner, destroy=pending)
                return
            owner.grab_set()
        target = layer.focus
        if target is None or not target.winfo_exists() or target.winfo_toplevel() is not owner:
            target = self.root.text_area if owner is self.root else owner
        target.focus_set()

    def _prompt(self, title, message, *, kind, confirm=False, default=True):
        """Avisos y confirmaciones de la aplicación, con texto desplazable para errores largos."""
        win = tk.Toplevel(self.active)
        win.withdraw()
        win.title("Voice AI")
        win.resizable(False, False)
        colors = self.root._t()
        win.configure(bg=colors["card"])
        body = ttk.Frame(win, style="Card.TFrame", padding=(24, 20))
        body.pack(fill="both", expand=True)
        heading = ttk.Frame(body, style="Card.TFrame")
        heading.pack(fill="x", pady=(0, 12))
        color = colors["danger" if kind == "error" else "accent"]
        tk.Frame(heading, width=3, background=color).pack(side="left", fill="y", padx=(0, 10))
        ttk.Label(heading, text=title, style="Section.TLabel", wraplength=425).pack(side="left")
        label = ttk.Label(body, text=message, wraplength=440, justify="left", width=-58)
        label.pack(fill="x")
        if label.winfo_reqheight() > 245:
            label.destroy()
            scroll_area = ttk.Frame(body, style="Card.TFrame")
            scroll_area.pack(fill="both", expand=True)
            text = tk.Text(
                scroll_area,
                width=54,
                height=12,
                wrap="word",
                bd=0,
                highlightthickness=0,
                background=colors["card"],
                foreground=colors["fg"],
                font=("Segoe UI", 10),
            )
            scroll = ttk.Scrollbar(scroll_area, command=text.yview)
            text.insert("1.0", message)
            text.configure(state="disabled", yscrollcommand=scroll.set)
            scroll.pack(side="right", fill="y")
            text.pack(side="left", fill="both", expand=True)
        buttons = ttk.Frame(body, style="Card.TFrame")
        buttons.pack(fill="x", pady=(20, 0))
        answer = False

        def finish(accepted):
            nonlocal answer
            answer = accepted
            self.close(win)

        yes = ttk.Button(
            buttons,
            text=tr("Sí" if confirm else "Aceptar"),
            style="Accent.TButton",
            command=lambda: finish(True),
        )
        yes.pack(side="right")
        initial = yes
        if confirm:
            no = ttk.Button(buttons, text=tr("No"), style="Ghost.TButton", command=lambda: finish(False))
            no.pack(side="right", padx=(0, 8))
            if not default:
                initial = no
        win.protocol("WM_DELETE_WINDOW", lambda: finish(False))
        win.bind("<Escape>", lambda _event: finish(False))
        win.bind("<Return>", lambda event: finish(event.widget is yes))
        self.show(win, focus=initial)
        win.wait_window()
        return answer

    def showerror(self, title, message):
        self._prompt(title, message, kind="error")

    def showwarning(self, title, message):
        self._prompt(title, message, kind="warning")

    def showinfo(self, title, message):
        self._prompt(title, message, kind="info")

    def askyesno(self, title, message, *, default=True):
        return self._prompt(title, message, kind="question", confirm=True, default=default)

    def _pick(self, chooser, options):
        # Windows bloquea al propietario del selector. Mantenemos el resto de la pila intacta.
        owner = self.active
        previous = owner.focus_get()
        cover = _cover(owner)
        try:
            with center_native_picker(owner):
                return chooser(parent=owner, **options)
        finally:
            if cover is not None:
                cover.destroy()
                cover.image = None
            if owner.winfo_exists() and self.active is owner:
                if owner is not self.root:
                    owner.grab_set()
                if previous is not None and previous.winfo_exists():
                    previous.focus_set()

    def askopenfilename(self, **options):
        return self._pick(filedialog.askopenfilename, options)

    def askdirectory(self, **options):
        return self._pick(filedialog.askdirectory, options)
