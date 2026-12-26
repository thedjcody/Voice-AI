import tkinter as tk


class Tooltip:
    """Ayuda emergente: aparece al dejar el raton quieto sobre un widget y se oculta al salir o al hacer clic.

    `text` y `theme` son funciones: el texto se pide en el momento de mostrarla (asi sigue al idioma
    elegido) y los colores salen del tema actual.
    """

    DELAY_MS = 500

    def __init__(self, widget, text, theme, track_motion: bool = False) -> None:
        self.widget = widget
        self.text = text
        self.theme = theme
        self._job = None
        self._tip = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")
        widget.bind("<KeyPress>", self._hide, add="+")
        widget.bind("<Destroy>", self._hide, add="+")
        if track_motion:  # para widgets con zonas distintas (las pestañas)
            widget.bind("<Motion>", self._schedule, add="+")

    def _schedule(self, _event=None) -> None:
        self._hide()
        try:
            self._job = self.widget.after(self.DELAY_MS, self._show)
        except tk.TclError:
            self._job = None

    def _hide(self, _event=None) -> None:
        if self._job is not None:
            try:
                self.widget.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None
        if self._tip is not None:
            try:
                self._tip.destroy()
            except tk.TclError:
                pass
            self._tip = None

    def _show(self) -> None:
        self._job = None
        try:
            if not self.widget.winfo_exists() or not self.widget.winfo_viewable():
                return
            top = self.widget.winfo_toplevel()
            if top.tk.call("tk", "windowingsystem") == "win32" and top.attributes("-disabled"):
                return
            text = self.text() if callable(self.text) else str(self.text)
            if not text:
                return
            colors = self.theme()
            tip = tk.Toplevel(self.widget)
            self._tip = tip
            tip.wm_overrideredirect(True)
            try:
                tip.attributes("-topmost", True)
            except tk.TclError:
                pass
            frame = tk.Frame(tip, bg=colors["muted"], padx=1, pady=1)
            frame.pack()
            tk.Label(
                frame,
                text=text,
                justify=tk.LEFT,
                wraplength=360,
                bg=colors["input"],
                fg=colors["fg"],
                font=("Segoe UI", 9),
                padx=10,
                pady=6,
            ).pack()
            tip.update_idletasks()
            width, height = tip.winfo_reqwidth(), tip.winfo_reqheight()
            pointer_x, pointer_y = self.widget.winfo_pointerx(), self.widget.winfo_pointery()
            x, y = pointer_x + 14, pointer_y + 20
            screen_w, screen_h = tip.winfo_screenwidth(), tip.winfo_screenheight()
            if x + width > screen_w - 8:
                x = max(0, screen_w - width - 8)
            if y + height > screen_h - 8:
                y = max(0, pointer_y - height - 14)
            tip.wm_geometry(f"+{x}+{y}")
        except tk.TclError:
            self._hide()
