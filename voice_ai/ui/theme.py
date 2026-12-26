import ctypes
import os
import tkinter as tk
import tkinter.font as tkfont

from voice_ai.languages import AUTO, language_label, language_tag, model_languages, preferred_model_language
from voice_ai.models import MODEL_PROFILES
from voice_ai.translations import UI_LANGUAGE_CHOICES, set_ui_language, tr, ui_language_names
from voice_ai.ui.tooltip import Tooltip

LIB_COLUMNS = ("date", "duration", "took", "seed", "text")
LIB_TITLES = {
    "date": "Fecha y hora",
    "duration": "Duración",
    "took": "Tardó",
    "seed": "Semilla",
    "text": "Texto",
}

DARK = dict(
    bg="#0e0f15",
    card="#191b24",
    input="#12141c",
    stripe="#161923",
    chunk="#292641",
    fg="#f1f1fb",
    muted="#a0a5ba",
    accent="#af9aff",
    accent_hover="#c5b6ff",
    accent_fg="#18122e",
    border="#2b2e3c",
    select="#393359",
    hover="#34364a",
    danger="#ff8899",
    scroll="#393d51",
    scroll_hover="#545c76",
    wave="#7771a7",
    good="#64dfc7",
    button="#272a38",
)


class ThemeMixin:
    def _apply_dwm_titlebar(self, win=None) -> None:
        if os.name != "nt":
            return
        try:
            win = win or self
            win.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
            val = ctypes.c_int(1)
            for attr in (20, 19):
                res = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attr, ctypes.byref(val), ctypes.sizeof(val)
                )
                if res == 0:
                    break
            border = ctypes.c_uint(0xFFFFFFFE)  # DWMWA_COLOR_NONE en Windows 11
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(border), ctypes.sizeof(border))
        except Exception:
            pass

    def _t(self) -> dict:
        return DARK

    def _ui(self, widget, text: str | None = None, tip: str | None = None):
        """Registra un widget: su texto se vuelve a traducir al cambiar de idioma y se le añade su ayuda."""
        if text is not None:
            self._i18n.append((widget, "text", text))
            widget.configure(text=tr(text))
        if tip is not None:
            self._tip(widget, tip)
        return widget

    def _tip(self, widget, tip: str):
        """Ayuda emergente (tooltip) para un widget; el texto se traduce en el momento de mostrarla."""
        Tooltip(widget, lambda key=tip: tr(key), self._t)
        return widget

    # ------------------------------------------------------------------
    # Idioma de la interfaz
    # ------------------------------------------------------------------
    def _sync_ui_lang_combo(self) -> None:
        names = ui_language_names()
        self.ui_lang_combo["values"] = names
        code = self.ui_lang_var.get()
        self.ui_lang_display_var.set(
            names[UI_LANGUAGE_CHOICES.index(code)] if code in UI_LANGUAGE_CHOICES else names[0]
        )

    def _on_ui_language_selected(self, _event=None) -> None:
        idx = self.ui_lang_combo.current()
        if 0 <= idx < len(UI_LANGUAGE_CHOICES):
            self.ui_lang_var.set(UI_LANGUAGE_CHOICES[idx])
            self._apply_language()
        self.ui_lang_combo.focus_set()

    def _sync_voice_lang_combo(self) -> None:
        profile = MODEL_PROFILES[self._current_profile_key()]
        supported = model_languages(profile, self.model_file_var.get())
        codes = tuple(code for code in supported if "+" not in code and code not in ("multilingual", AUTO))
        if not codes:
            codes = ("en", "es", "pt", "fr", "de", "ja", "ko", "zh", "ru", "it")
        self._voice_language_choices = (AUTO, *codes)
        effective = preferred_model_language(self.voice_lang_var.get(), supported)
        automatic = preferred_model_language(AUTO, supported)
        label = tr("Equipo: {language}", language=language_label(automatic or "en"))
        labels = [label, *(language_label(code) for code in codes)]
        self.lang_combo["values"] = labels
        preference = language_tag(self.voice_lang_var.get())
        if preference in ("", AUTO):
            self.lang_combo.current(0)
        elif effective in codes:
            self.lang_combo.current(codes.index(effective) + 1)
        else:
            self.voice_lang_display_var.set(language_label(effective or "en"))

    def _on_voice_lang_selected(self, _event=None) -> None:
        idx = self.lang_combo.current()
        if 0 <= idx < len(self._voice_language_choices):
            self.voice_lang_var.set(self._voice_language_choices[idx])

    def _apply_language(self) -> None:
        """Pasa toda la interfaz al idioma elegido sin reiniciar: textos, listas, pestanas y ayudas."""
        set_ui_language(self.ui_lang_var.get())
        self._set_speed(self._speed_value)
        self._sync_play_btn()
        self._sync_preview_btns()
        self._sync_gen_buttons()
        self._sync_server_btn()
        self._rd_close()  # la ventana de "generaciones a medias" se vuelve a abrir ya traducida
        alive = []
        for widget, option, key in self._i18n:
            try:
                widget.configure(**{option: tr(key)})
            except tk.TclError:
                continue  # el widget ya no existe
            alive.append((widget, option, key))
        self._i18n = alive
        for frame, key in self._tabs:
            try:
                self.notebook.tab(frame, text=f"  {tr(key)}  ")
            except tk.TclError:
                pass
        self._sync_ui_lang_combo()
        self._sync_seed_state()
        self._downloads_changed(False)
        self._sync_voice_lang_combo()
        self._refresh_models()
        self._load_windows_media_sounds()
        self._sync_drawers()
        self._apply_theme()
        self._update_word_count()
        if self._gen_t0 is None:  # si se esta generando, el cronometro ya se reescribe solo
            self.last_time_label.configure(text=self._last_time_label_text())
        self._refresh_library()  # reescribe la lista de audios y el boton «Reanudar»

    def _style_combobox_popdowns(self, t: dict) -> None:
        """La lista desplegable de un Combobox es un widget Tk clasico: hay que tenerlo en cuenta."""
        self.option_add("*TCombobox*Listbox.background", t["input"])
        self.option_add("*TCombobox*Listbox.foreground", t["fg"])
        self.option_add("*TCombobox*Listbox.selectBackground", t["select"])
        self.option_add("*TCombobox*Listbox.selectForeground", t["fg"])
        for cb in self.comboboxes:
            try:
                popdown = str(self.tk.call("ttk::combobox::PopdownWindow", str(cb)))
                self.tk.call(
                    f"{popdown}.f.l",
                    "configure",
                    "-background",
                    t["input"],
                    "-foreground",
                    t["fg"],
                    "-selectbackground",
                    t["select"],
                    "-selectforeground",
                    t["fg"],
                    "-highlightthickness",
                    0,
                    "-borderwidth",
                    0,
                    "-relief",
                    "flat",
                )
            except tk.TclError:
                pass

    def _on_focus_wrap(self, wrap: tk.Frame, focused: bool) -> None:
        t = self._t()
        wrap.configure(bg=t["accent"] if focused else t["border"])

    def _apply_theme(self) -> None:
        t = self._t()
        s = self.style
        self.configure(bg=t["bg"])
        self._apply_dwm_titlebar()

        # Valores por defecto para todos los widgets ttk
        s.configure(
            ".",
            background=t["card"],
            foreground=t["fg"],
            bordercolor=t["border"],
            lightcolor=t["border"],
            darkcolor=t["border"],
            troughcolor=t["input"],
            focuscolor=t["card"],
            selectbackground=t["select"],
            selectforeground=t["fg"],
            insertcolor=t["fg"],
            fieldbackground=t["input"],
            font=("Segoe UI", 9),
        )
        s.map(".", foreground=[("disabled", t["muted"])])

        s.configure("App.TFrame", background=t["bg"])
        s.configure("Card.TFrame", background=t["card"])
        s.configure("TLabel", background=t["card"], foreground=t["fg"])
        s.configure("Title.TLabel", background=t["bg"], foreground=t["fg"], font=("Segoe UI", 18, "bold"))
        s.configure("Section.TLabel", background=t["card"], foreground=t["fg"], font=("Segoe UI", 11, "bold"))
        s.configure("Muted.TLabel", background=t["card"], foreground=t["muted"], font=("Segoe UI", 9))

        # Campos de texto
        s.configure(
            "TEntry",
            fieldbackground=t["input"],
            foreground=t["fg"],
            bordercolor=t["border"],
            lightcolor=t["border"],
            darkcolor=t["border"],
            insertcolor=t["fg"],
            selectbackground=t["select"],
            selectforeground=t["fg"],
            padding=(8, 6),
        )
        s.map(
            "TEntry",
            fieldbackground=[("disabled", t["card"]), ("readonly", t["input"])],
            foreground=[("disabled", t["muted"])],
            bordercolor=[("focus", t["accent"]), ("hover", t["muted"])],
            lightcolor=[("focus", t["accent"])],
            darkcolor=[("focus", t["accent"])],
        )

        # Combobox (campo + flecha + lista desplegable)
        s.configure(
            "TCombobox",
            fieldbackground=t["input"],
            background=t["input"],
            foreground=t["fg"],
            bordercolor=t["border"],
            lightcolor=t["border"],
            darkcolor=t["border"],
            arrowcolor=t["muted"],
            arrowsize=14,
            selectbackground=t["input"],
            selectforeground=t["fg"],
            padding=(6, 5),
        )
        s.map(
            "TCombobox",
            fieldbackground=[("disabled", t["card"]), ("readonly", t["input"])],
            foreground=[("disabled", t["muted"]), ("readonly", t["fg"])],
            background=[("active", t["hover"]), ("pressed", t["hover"]), ("readonly", t["input"])],
            selectbackground=[("readonly", t["input"]), ("focus", t["input"])],
            selectforeground=[("readonly", t["fg"]), ("focus", t["fg"])],
            arrowcolor=[("active", t["fg"]), ("pressed", t["accent"])],
            bordercolor=[("focus", t["accent"])],
            lightcolor=[("focus", t["accent"])],
            darkcolor=[("focus", t["accent"])],
        )
        s.configure("ComboboxPopdownFrame", background=t["border"], bordercolor=t["border"])
        self._style_combobox_popdowns(t)

        # Botones
        s.configure(
            "Ghost.TButton",
            background=t["input"],
            foreground=t["fg"],
            bordercolor=t["border"],
            lightcolor=t["input"],
            darkcolor=t["input"],
            focuscolor=t["input"],
            relief="flat",
            font=("Segoe UI", 9),
            padding=(12, 6),
        )
        s.map(
            "Ghost.TButton",
            background=[("pressed", t["select"]), ("active", t["hover"]), ("disabled", t["card"])],
            lightcolor=[("pressed", t["select"]), ("active", t["hover"])],
            darkcolor=[("pressed", t["select"]), ("active", t["hover"])],
            bordercolor=[("active", t["muted"]), ("disabled", t["border"])],
            foreground=[("disabled", t["muted"])],
            relief=[("pressed", "flat")],
        )
        s.configure(
            "Danger.TButton",
            background=t["input"],
            foreground=t["danger"],
            bordercolor=t["border"],
            lightcolor=t["input"],
            darkcolor=t["input"],
            focuscolor=t["input"],
            relief="flat",
            font=("Segoe UI", 9),
            padding=(12, 6),
        )
        s.map(
            "Danger.TButton",
            background=[("pressed", t["danger"]), ("active", t["danger"]), ("disabled", t["card"])],
            lightcolor=[("pressed", t["danger"]), ("active", t["danger"])],
            darkcolor=[("pressed", t["danger"]), ("active", t["danger"])],
            bordercolor=[("active", t["danger"]), ("disabled", t["border"])],
            foreground=[("active", "#ffffff"), ("pressed", "#ffffff"), ("disabled", t["muted"])],
            relief=[("pressed", "flat")],
        )
        s.configure(
            "Accent.TButton",
            background=t["accent"],
            foreground=t["accent_fg"],
            bordercolor=t["accent"],
            lightcolor=t["accent"],
            darkcolor=t["accent"],
            focuscolor=t["accent"],
            relief="flat",
            font=("Segoe UI", 9, "bold"),
            padding=(16, 7),
        )
        s.map(
            "Accent.TButton",
            background=[
                ("pressed", t["accent_hover"]),
                ("active", t["accent_hover"]),
                ("disabled", t["border"]),
            ],
            lightcolor=[
                ("pressed", t["accent_hover"]),
                ("active", t["accent_hover"]),
                ("disabled", t["border"]),
            ],
            darkcolor=[
                ("pressed", t["accent_hover"]),
                ("active", t["accent_hover"]),
                ("disabled", t["border"]),
            ],
            bordercolor=[("active", t["accent_hover"]), ("disabled", t["border"])],
            foreground=[("disabled", t["muted"])],
            relief=[("pressed", "flat")],
        )

        # Casillas de verificacion
        s.configure(
            "TCheckbutton",
            background=t["card"],
            foreground=t["fg"],
            indicatorbackground=t["input"],
            indicatorforeground=t["accent_fg"],
            upperbordercolor=t["muted"],
            lowerbordercolor=t["muted"],
            font=("Segoe UI", 9),
            padding=(2, 2),
        )
        s.map(
            "TCheckbutton",
            background=[("active", t["card"])],
            foreground=[("disabled", t["muted"])],
            indicatorbackground=[
                ("disabled", t["card"]),
                ("selected", t["accent"]),
                ("pressed", t["select"]),
                ("active", t["hover"]),
            ],
            indicatorforeground=[("selected", t["accent_fg"])],
            upperbordercolor=[("selected", t["accent"]), ("active", t["accent"])],
            lowerbordercolor=[("selected", t["accent"]), ("active", t["accent"])],
        )

        # Pestanas
        s.configure(
            "TNotebook",
            background=t["card"],
            bordercolor=t["border"],
            lightcolor=t["card"],
            darkcolor=t["card"],
            tabmargins=(0, 0, 0, 0),
        )
        s.configure(
            "TNotebook.Tab",
            background=t["input"],
            foreground=t["muted"],
            bordercolor=t["border"],
            lightcolor=t["input"],
            darkcolor=t["input"],
            padding=(10, 6),
            font=("Segoe UI", 9, "bold"),
        )
        s.map(
            "TNotebook.Tab",
            background=[("selected", t["card"]), ("active", t["hover"])],
            foreground=[("selected", t["accent"]), ("active", t["fg"])],
            lightcolor=[("selected", t["card"])],
            darkcolor=[("selected", t["card"])],
            expand=[("selected", (0, 0, 0, 0))],
        )

        s.configure("Settings.TNotebook", tabposition="wn", tabmargins=(0, 6, 12, 0))
        s.configure("Settings.TNotebook.Tab", width=17, padding=(12, 10))

        # Barras de desplazamiento
        s.configure(
            "TScrollbar",
            background=t["scroll"],
            troughcolor=t["input"],
            bordercolor=t["input"],
            lightcolor=t["scroll"],
            darkcolor=t["scroll"],
            arrowcolor=t["muted"],
            gripcount=0,
            arrowsize=12,
            relief="flat",
        )
        s.map(
            "TScrollbar",
            background=[("pressed", t["accent"]), ("active", t["scroll_hover"])],
            lightcolor=[("pressed", t["accent"]), ("active", t["scroll_hover"])],
            darkcolor=[("pressed", t["accent"]), ("active", t["scroll_hover"])],
            arrowcolor=[("active", t["fg"])],
        )

        # Barra de reproduccion y progreso
        s.configure(
            "Horizontal.TScale",
            background=t["accent"],
            troughcolor=t["input"],
            bordercolor=t["border"],
            lightcolor=t["accent"],
            darkcolor=t["accent"],
        )
        s.map(
            "Horizontal.TScale",
            background=[("active", t["accent_hover"])],
            lightcolor=[("active", t["accent_hover"])],
            darkcolor=[("active", t["accent_hover"])],
        )

        # Widgets Tk clasicos (marcos de borde, texto, lista)
        for sep in self.separators:
            sep.configure(bg=t["border"])
        for wrap in (self.text_wrap, self.instr_wrap, self.list_wrap, self.log_wrap):
            wrap.configure(bg=t["border"])
        for widget, wrap in self.focus_wraps:
            for ev in ("<FocusIn>", "<FocusOut>"):
                widget.unbind(ev)
            widget.bind("<FocusIn>", lambda _e, w=wrap: self._on_focus_wrap(w, True), add="+")
            widget.bind("<FocusOut>", lambda _e, w=wrap: self._on_focus_wrap(w, False), add="+")

        for widget in (self.text_area, self.instr_area, self.log_area):
            widget.configure(
                bg=t["input"],
                fg=t["fg"],
                insertbackground=t["fg"],
                selectbackground=t["select"],
                selectforeground=t["fg"],
                inactiveselectbackground=t["select"],
            )
        self.text_area.tag_configure("chunk", background=t["chunk"])
        self.text_area.tag_raise("sel")  # la seleccion se sigue viendo encima del color

        s = self.style
        s.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])  # sin borde propio
        s.configure(
            "Treeview",
            background=t["input"],
            fieldbackground=t["input"],
            foreground=t["fg"],
            borderwidth=0,
            font=("Segoe UI", 10),
            rowheight=tkfont.Font(family="Segoe UI", size=10).metrics("linespace") + 14,
        )
        s.map("Treeview", background=[("selected", t["select"])], foreground=[("selected", t["fg"])])
        s.configure(
            "Treeview.Heading",
            background=t["card"],
            foreground=t["muted"],
            bordercolor=t["border"],
            lightcolor=t["card"],
            darkcolor=t["card"],
            relief="flat",
            font=("Segoe UI", 9),
            padding=(4, 2),
        )
        s.map("Treeview.Heading", background=[("active", t["hover"])])
        self.file_tree.tag_configure("even", background=t["input"])
        self.file_tree.tag_configure("odd", background=t["stripe"])

        # Los estilos recien aplicados cambian el tamano de los botones: alinear DESPUES del tema.
        self._style_studio(t)
        self._align_cards()

    def _style_studio(self, t):
        s = self.style
        s.configure("Header.TLabel", background=t["bg"])
        s.configure("Badge.TLabel", background=t["bg"], foreground=t["good"], font=("Segoe UI Semibold", 10))
        s.configure(
            "Count.TLabel", background=t["card"], foreground=t["accent"], font=("Segoe UI Semibold", 10)
        )
        s.configure("Hint.TLabel", background=t["input"], foreground=t["muted"], font=("Segoe UI", 10))
        s.configure("Empty.TLabel", background=t["input"], foreground=t["fg"], font=("Segoe UI Semibold", 13))
        s.configure("Foot.TLabel", background=t["bg"], foreground=t["muted"], font=("Segoe UI", 9))
        s.configure("Speed.TLabel", background=t["bg"], foreground=t["good"], font=("Segoe UI Semibold", 10))
        s.configure("Section.TLabel", font=("Segoe UI Semibold", 14))
        s.configure("Treeview.Heading", padding=(4, 8))
        self.empty_state.configure(bg=t["input"])
        self.empty_mark.configure(bg=t["input"])
        self.empty_mark.delete("all")
        for i, height in enumerate((6, 14, 26, 13, 34, 45, 21, 35, 16, 9, 4)):
            x = 9 + i * 8
            self.empty_mark.create_line(
                x,
                27 - height / 2,
                x,
                27 + height / 2,
                capstyle="round",
                width=4,
                fill=t["accent"] if 3 <= i <= 7 else t["wave"],
            )
        for canvas in self._settings_canvases:
            canvas.configure(bg=t["card"])
        self._apply_dwm_titlebar(self.settings_window)
        self.waveform.draw()
        self._round_buttons(t)

    def _round_buttons(self, theme):
        """Bordes escalables nativos de ttk."""
        from PIL import Image, ImageDraw, ImageTk

        if "_button_images" not in self.__dict__:
            self._button_images = {}
        for name, bg, hover, down in (
            ("Ghost", "button", "hover", "select"),
            ("Accent", "accent", "accent_hover", "accent_hover"),
            ("Danger", "button", "danger", "danger"),
        ):
            element = f"Voice{name}.button"
            if element not in self._button_images:
                images = []
                for fill in (bg, hover, down, "border"):
                    bitmap = Image.new("RGBA", (88, 88))
                    ImageDraw.Draw(bitmap).rounded_rectangle((0, 0, 87, 87), radius=28, fill=theme[fill])
                    images.append(ImageTk.PhotoImage(bitmap.resize((22, 22), Image.Resampling.LANCZOS)))
                self._button_images[element] = images
                normal, over, pressed, disabled = images
                self.style.element_create(
                    element,
                    "image",
                    normal,
                    ("disabled", disabled),
                    ("pressed", pressed),
                    ("active", over),
                    border=8,
                    sticky="nsew",
                )
            self.style.layout(
                name + ".TButton",
                [
                    (
                        element,
                        {
                            "sticky": "nswe",
                            "children": [
                                (
                                    "Button.padding",
                                    {"sticky": "nswe", "children": [("Button.label", {"sticky": "nswe"})]},
                                )
                            ],
                        },
                    )
                ],
            )
            style = name + ".TButton"
            self.style.configure(
                style, padding=(6, 2), width=0, background=theme["card"], font=("Segoe UI Semibold", 9)
            )
            self.style.map(style, background=[("active", theme["card"]), ("disabled", theme["card"])])

    def _align_cards(self) -> None:
        """Iguala la altura de las filas superior e inferior de las dos tarjetas
        para que el guion y la lista de audios tengan el mismo tamano y el mismo corte.

        Se mide DESPUES de aplicar los estilos (los botones ya tienen su relleno final);
        si se midiera antes, la fila inferior (Reproducir, Generar...) quedaba cortada.
        """
        pairs = ((self._editor_top, self._lib_top),)
        for frame in (f for pair in pairs for f in pair):
            frame.pack_propagate(True)
            frame.configure(height=0)
        self.update_idletasks()
        for a, b in pairs:
            height = max(a.winfo_reqheight(), b.winfo_reqheight())
            for frame in (a, b):
                frame.configure(height=height)
                frame.pack_propagate(False)
