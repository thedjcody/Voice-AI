import random
import threading
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import ttk

from voice_ai.config import MAX_SEED, BACKENDS, DEFAULT_OUT_DIR, DEFAULT_SERVER_PORT
from voice_ai.metadata import read_test_seeds, test_seed_file
from voice_ai import downloads
from voice_ai.languages import request_language
from voice_ai.hardware import ENGINE, GIB, adapters, detect_server, resolve_route
from voice_ai.models import (
    DEFAULT_INSTR_TIP,
    MODEL_CATALOG,
    MODEL_PROFILES,
    MODEL_SEARCH_DEPTH,
    VC_DEFAULTS,
    VC_PARAMS,
    VC_ROUTES,
    VEVO_DEFAULTS,
    VEVO_PARAMS,
    VEVO_PITCH,
    VEVO_ROUTES,
    VOX_DEFAULTS,
    VOX_PARAMS,
    find_model_files,
    list_gguf_files,
    model_key,
    model_picker_label,
    model_profile_key,
    model_short_name,
)
from voice_ai.text import parse_number
from voice_ai.translations import tr, ui_language_names
from voice_ai.ui.tooltip import Tooltip
from voice_ai.voice_guidance import guidance


class SettingsMixin:
    def _build_advanced_panel(self, parent: ttk.Frame) -> None:
        head = ttk.Frame(parent, style="Card.TFrame")
        head.pack(fill=tk.X, pady=(0, 10))
        self._ui(
            ttk.Label(head, style="Section.TLabel"),
            "Opciones avanzadas",
            "Cada cambio de las opciones se guarda automáticamente.",
        ).pack(side=tk.LEFT)
        self._ui(ttk.Button(head, style="Accent.TButton", command=self._toggle_advanced), "Cerrar").pack(
            side=tk.RIGHT, padx=(16, 0)
        )
        self._ui(
            ttk.Label(head, style="Muted.TLabel"),
            "Los cambios se guardan solos",
            "Cada cambio de las opciones se guarda automáticamente.",
        ).pack(side=tk.RIGHT)
        lang_box = ttk.Frame(head, style="Card.TFrame")
        lang_box.pack(side=tk.RIGHT, padx=(0, 24))
        ui_lang_tip = "Idioma de la interfaz: cambia los textos y las ayudas de todo el programa."
        self._ui(ttk.Label(lang_box, style="Muted.TLabel"), "Idioma", ui_lang_tip).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        self.ui_lang_combo = self._combo(lang_box, self.ui_lang_display_var, ui_language_names(), width=20)
        self.ui_lang_combo.pack(side=tk.LEFT)
        self.ui_lang_combo.bind("<<ComboboxSelected>>", self._on_ui_language_selected)
        self._tip(self.ui_lang_combo, ui_lang_tip)
        self._sync_ui_lang_combo()

        nb = ttk.Notebook(parent, style="Settings.TNotebook")
        nb.pack(fill=tk.BOTH, expand=True)
        self._settings_pages = {}
        self._settings_canvases = []
        self.notebook = nb
        tab_tips = [
            "Ubicación del programa de voz, las carpetas, ffmpeg y el puerto del servidor.",
            "Parámetros del modelo (temperatura, top_p…), hilos y dispositivo.",
            "Formato, nivel y sonido de aviso del audio generado.",
            "Cómo se divide el texto largo y qué hacer con los archivos temporales.",
            "Ajustes de la conversión de voz con Seed-VC.",
            "Ajustes de la conversión de voz con Vevo2.",
            "Ajustes de generación de VoxCPM2.",
        ]

        def tab_tip() -> str:
            """Ayuda de la pestana que hay bajo el raton (vacia si el raton esta fuera de las pestanas)."""
            try:
                x = nb.winfo_pointerx() - nb.winfo_rootx()
                y = nb.winfo_pointery() - nb.winfo_rooty()
                idx = int(nb.index(f"@{x},{y}"))
            except (tk.TclError, ValueError):
                return ""
            return tr(tab_tips[idx]) if 0 <= idx < len(tab_tips) else ""

        Tooltip(nb, tab_tip, self._t, track_motion=True)

        def make_tab(title: str) -> ttk.Frame:
            page = ttk.Frame(nb, style="Card.TFrame")
            canvas = tk.Canvas(page, bd=0, highlightthickness=0, yscrollincrement=22)
            scroll = ttk.Scrollbar(page, orient="vertical", command=canvas.yview)
            canvas.configure(yscrollcommand=scroll.set)
            scroll.pack(side=tk.RIGHT, fill=tk.Y)
            canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            frame = ttk.Frame(canvas, style="Card.TFrame", padding=(26, 16))
            frame.columnconfigure(0, minsize=155)
            window_id = canvas.create_window(0, 0, anchor="nw", window=frame)
            frame.bind("<Configure>", lambda _: canvas.configure(scrollregion=canvas.bbox("all")))
            canvas.bind("<Configure>", lambda event: canvas.itemconfigure(window_id, width=event.width))
            page.scroll_canvas = canvas
            nb.add(page, text=tr(title))
            self._settings_pages[frame] = page
            self._settings_canvases.append(canvas)
            self._tabs.append((page, title))
            return frame

        # --- Rutas ---
        tab_paths = make_tab("Rutas")
        tab_paths.columnconfigure(1, weight=1)
        self._path_row(
            tab_paths,
            0,
            0,
            "Servidor",
            self.server_exe_var,
            self._browse_server,
            "Ejecutable del servidor local de audio.cpp.",
            "Buscar audiocpp_server.exe en el disco.",
        )
        self._path_row(
            tab_paths,
            1,
            0,
            "Salida",
            self.out_dir_var,
            self._browse_out_dir,
            "Carpeta donde se guardan los audios generados.",
            "Elegir la carpeta de salida.",
        )
        self._path_row(
            tab_paths,
            3,
            0,
            "ffmpeg",
            self.ffmpeg_var,
            self._browse_ffmpeg,
            "Ruta de ffmpeg (o solo «ffmpeg» si está en el PATH). Se usa para unir bloques y reproducir.",
            "Buscar ffmpeg.exe en el disco.",
        )
        self._path_row(
            tab_paths,
            4,
            0,
            "Carp. modelos",
            self.model_var,
            self._browse_model,
            "Carpeta con los modelos .gguf. También se buscan en sus subcarpetas.",
            "Elegir la carpeta de los modelos.",
        )

        self._path_row(
            tab_paths,
            2,
            0,
            "Guardados",
            self.saved_dir_var,
            self._browse_saved_dir,
            "Carpeta para los audios que quieres conservar. «Borrar todos» no la toca.",
            "Elegir la carpeta de guardados.",
        )
        port_tip = (
            "Puerto en el que escucha audiocpp_server (predeterminado: 9877). "
            "Si lo cambias con el servidor encendido, se reinicia en la siguiente generación."
        )
        self._ui(ttk.Label(tab_paths, style="Muted.TLabel"), "Puerto servidor", port_tip).grid(
            row=5, column=0, sticky=tk.W, pady=4, padx=(0, 8)
        )
        port_entry = ttk.Entry(tab_paths, textvariable=self.server_port_var, width=9)
        port_entry.grid(row=5, column=1, sticky=tk.W, pady=4)
        port_entry.bind("<Button-3>", self._on_entry_menu)
        self._tip(port_entry, port_tip)

        # --- Generacion ---
        tab_gen = make_tab("Generación")
        tab_gen.columnconfigure(1, weight=1)
        self._param_row(
            tab_gen,
            0,
            0,
            "max_new_tokens",
            self.max_tokens_var,
            "Máximo de tokens de audio que se generan en cada bloque. Más tokens permiten audios más largos.",
        )
        self._param_row(
            tab_gen,
            1,
            0,
            "temperature",
            self.temperature_var,
            "Aleatoriedad de la voz. Valores bajos: más estable y monótona; "
            "altos: más expresiva pero con más riesgo de fallos.",
        )
        self._param_row(
            tab_gen,
            2,
            0,
            "top_p",
            self.top_p_var,
            "Solo se consideran las opciones más probables cuya probabilidad suma este valor (entre 0 y 1).",
        )
        self._param_row(
            tab_gen,
            3,
            0,
            "top_k",
            self.top_k_var,
            "En cada paso solo se consideran las K opciones más probables.",
        )
        self._param_row(
            tab_gen,
            4,
            0,
            "rep_penalty",
            self.rep_penalty_var,
            "Penalización por repetir. Por encima de 1 evita que la voz se repita o se atasque.",
        )
        self._param_row(tab_gen, 5, 0, "threads", self.threads_var, "Hilos de CPU que usa el motor.")
        self._combo_row(
            tab_gen,
            6,
            0,
            "backend",
            self.backend_var,
            BACKENDS,
            "Auto elige el motor según la tarjeta. ROCm usa el backend HIP.",
        )
        self._param_row(
            tab_gen,
            7,
            0,
            "device",
            self.device_var,
            "Número del dispositivo (GPU/CPU) que se usa. Mira la lista con «Ver dispositivos».",
        )
        self._ui(
            ttk.Button(tab_gen, style="Ghost.TButton", command=self._list_devices),
            "Ver dispositivos",
            "Muestra en la consola los dispositivos que detecta el motor.",
        ).grid(row=9, column=1, sticky=tk.W, pady=(14, 4))
        self.backend_info = ttk.Label(tab_gen, style="Muted.TLabel", wraplength=590)
        self.backend_info.grid(row=10, column=0, columnspan=2, sticky=tk.W, pady=(8, 4))

        # --- Audio ---
        tab_audio = make_tab("Audio")
        tab_audio.columnconfigure(1, weight=1)
        self._combo_row(
            tab_audio,
            0,
            0,
            "out_format",
            self.out_format_var,
            ["pcm16", "pcm24", "float32"],
            "Formato del WAV generado: pcm16 (16 bits), pcm24 (24 bits) o float32.",
        )
        self._combo_row(
            tab_audio,
            1,
            0,
            "peak_policy",
            self.peak_policy_var,
            ["lookahead", "hard_clip"],
            "Cómo se evitan los picos que saturan: lookahead (suave, con anticipación) "
            "o hard_clip (recorte brusco).",
        )
        self._param_row(
            tab_audio,
            2,
            0,
            "ceiling_dbfs",
            self.ceiling_dbfs_var,
            "Nivel máximo permitido en dBFS (0 o menos). Con -1 el audio nunca pasa de -1 dBFS.",
        )
        self._combo_row(
            tab_audio,
            3,
            0,
            "ref_prefill",
            self.ref_prefill_var,
            ["auto", "exact"],
            "Cómo se usa la voz de referencia: auto lo decide el motor; exact la usa tal cual.",
        )
        sound_tip = "Sonido al terminar: sin sonido, uno de Windows o uno propio."
        self._ui(ttk.Label(tab_audio, style="Muted.TLabel"), "Sonido fin", sound_tip).grid(
            row=4, column=0, sticky=tk.W, pady=4, padx=(0, 8)
        )
        sf = ttk.Frame(tab_audio, style="Card.TFrame")
        sf.grid(row=4, column=1, sticky=tk.EW, pady=4)
        self.sound_combo = self._combo(sf, self.notify_sound_choice_var, [], width=30)
        self.sound_combo.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.sound_combo.bind("<<ComboboxSelected>>", self._on_sound_combo_selected)
        self._tip(self.sound_combo, sound_tip)
        self._ui(
            ttk.Button(sf, style="Ghost.TButton", width=8, command=self._preview_notify_sound),
            "Probar",
            "Escucha el sonido elegido.",
        ).pack(side=tk.LEFT, padx=(8, 0))
        self._ui(
            ttk.Button(sf, style="Ghost.TButton", width=9, command=self._browse_notify_sound),
            "Elegir",
            "Elegir un archivo WAV propio como sonido de aviso.",
        ).pack(side=tk.LEFT, padx=(6, 0))
        self._ui(
            ttk.Button(sf, style="Ghost.TButton", width=11, command=self._load_windows_media_sounds),
            "Recargar",
            "Vuelve a leer la lista de sonidos de Windows.",
        ).pack(side=tk.LEFT, padx=(6, 0))

        # --- Bloques ---
        tab_chunks = make_tab("Bloques y archivos")
        tab_chunks.columnconfigure(1, weight=1)
        chk_a = ttk.Frame(tab_chunks, style="Card.TFrame")
        chk_a.grid(row=0, column=0, columnspan=8, sticky=tk.W, pady=(0, 6))
        self._ui(
            ttk.Checkbutton(chk_a, variable=self.longform_chunking_var),
            "longform_chunking (dividir texto largo)",
            "Divide un texto largo en bloques, los genera por separado y los une en un solo audio.",
        ).pack(side=tk.LEFT, padx=(0, 18))
        self._ui(
            ttk.Checkbutton(chk_a, text="tag_chunk", variable=self.tag_chunk_var),
            None,
            "Además de por frases, corta el texto antes de cada etiqueta entre corchetes, "
            "por ejemplo [susurro].",
        ).pack(side=tk.LEFT, padx=(0, 18))
        self._param_row(
            tab_chunks,
            1,
            0,
            "words_per_chunk",
            self.words_per_chunk_var,
            "Número máximo aproximado de palabras en cada bloque.",
        )
        self._param_row(
            tab_chunks,
            2,
            0,
            "pause_between_chunks",
            self.pause_between_chunks_var,
            "Segundos de silencio que se añaden entre bloques al unirlos.",
        )
        chk_b = ttk.Frame(tab_chunks, style="Card.TFrame")
        chk_b.grid(row=3, column=0, columnspan=8, sticky=tk.W, pady=(6, 0))
        self._ui(
            ttk.Checkbutton(chk_b, variable=self.cleanup_temp_var),
            "Borrar temporales",
            "Elimina los archivos temporales de la generación cuando termina.",
        ).pack(side=tk.LEFT, padx=(0, 18))
        self._ui(
            ttk.Checkbutton(chk_b, variable=self.verbose_log_var),
            "Log detallado (--log)",
            "Pide al motor más detalle en la consola (--log).",
        ).pack(side=tk.LEFT, padx=(0, 18))
        self._ui(
            ttk.Checkbutton(chk_b, variable=self.moe_disk_var),
            "moe_disk_experts",
            "En modelos MoE compatibles, lee parte de los expertos desde el SSD. Reduce el uso de VRAM y la velocidad de generación.",
        ).pack(side=tk.LEFT)

        self.seed_tests_window = tk.Toplevel(self)
        self.seed_tests_window.withdraw()
        self.seed_tests_window.protocol("WM_DELETE_WINDOW", self._close_seed_tests)
        self.seed_tests_window.bind("<Escape>", self._close_seed_tests)
        seed_tests = ttk.Frame(self.seed_tests_window, style="Card.TFrame", padding=20)
        seed_tests.pack(fill="both", expand=True)
        self._build_seed_tests(seed_tests)

        # --- Seed-VC (solo visible con un modelo Seed-VC) ---
        self.vc_tab = make_tab("Seed-VC")
        self._build_vc_tab(self.vc_tab)
        self.vevo_tab = make_tab("Vevo2")
        self._build_vevo_tab(self.vevo_tab)
        self.vox_tab = make_tab("VoxCPM2")
        self._build_vox_tab(self.vox_tab)

        def wheel(event):
            if isinstance(event.widget, ttk.Combobox):
                return None
            selected = nb.select()
            if selected:
                nb.nametowidget(selected).scroll_canvas.yview_scroll(-int(event.delta / 120), "units")
                return "break"
            return None

        parent.winfo_toplevel().bind("<MouseWheel>", wheel, add="+")

    def _build_vc_tab(self, tab: ttk.Frame) -> None:
        self._combo_row(
            tab,
            0,
            0,
            "Ruta",
            self.vc_route_var,
            VC_ROUTES,
            "v1_whisper: voz hablada de más calidad. v1_xlsr: más ligera. v2: también cambia acento y rasgos.",
        )
        tab.grid_slaves(row=0, column=1)[0].configure(width=22)
        self.vc_entries = {}
        for i, (key, _option, label, routes, tip) in enumerate(VC_PARAMS):
            row, col = i + 1, 0
            self._param_row(tab, i + 1, 0, label, self.vc_vars[key], tip)
            self.vc_entries[key] = (tab.grid_slaves(row=row, column=col + 1)[0], routes)

        def reset() -> None:
            for key, value in VC_DEFAULTS.items():
                self.vc_vars[key].set(value)

        self._ui(ttk.Button(tab, style="Ghost.TButton", command=reset), "Valores predeterminados").grid(
            row=len(VC_PARAMS) + 1, column=0, columnspan=2, sticky=tk.W, pady=(8, 0)
        )
        self.vc_route_var.trace_add("write", lambda *_: self._sync_vc_entries())
        self._sync_vc_entries()

    def _sync_vc_entries(self) -> None:
        """Apaga los campos que la ruta elegida no usa."""
        version = self.vc_route_var.get()[:2]
        for entry, routes in self.vc_entries.values():
            entry.state(["!disabled" if version in routes else "disabled"])

    def _build_vevo_tab(self, tab: ttk.Frame) -> None:
        self._combo_row(
            tab,
            0,
            0,
            "Ruta",
            self.vevo_vars["vevo_route"],
            VEVO_ROUTES,
            "style_preserved: conserva la forma de hablar de Qwen (recomendada). style_converted: además recibe el texto (puede ayudar con la pronunciación).",
        )
        tab.grid_slaves(row=0, column=1)[0].configure(width=18)
        self._combo_row(
            tab,
            1,
            0,
            "Ajuste de tono",
            self.vevo_vars["vevo_pitch"],
            VEVO_PITCH,
            "Acerca el tono de Qwen al de tu voz. auto = lo que decida el modelo según la ruta.",
        )
        for i, (key, _option, label, tip) in enumerate(VEVO_PARAMS):
            self._param_row(tab, 2 + i, 0, label, self.vevo_vars[key], tip)

        def reset() -> None:
            for key, value in VEVO_DEFAULTS.items():
                self.vevo_vars[key].set(value)

        self._ui(ttk.Button(tab, style="Ghost.TButton", command=reset), "Valores predeterminados").grid(
            row=len(VEVO_PARAMS) + 2, column=0, columnspan=2, sticky=tk.W, pady=(8, 0)
        )

    def _build_vox_tab(self, tab: ttk.Frame) -> None:
        for i, (key, _option, label, tip) in enumerate(VOX_PARAMS):
            self._param_row(tab, i, 0, label, self.vox_vars[key], tip)

        def reset() -> None:
            for key, value in VOX_DEFAULTS.items():
                self.vox_vars[key].set(value)

        self._ui(ttk.Button(tab, style="Ghost.TButton", command=reset), "Valores predeterminados").grid(
            row=len(VOX_PARAMS), column=0, columnspan=2, sticky=tk.W, pady=(8, 0)
        )

    def _open_seed_tests(self, _event=None):
        self.seed_tests_window.title(tr("Probar semillas"))
        self._update_test_info()
        self.modals.show(self.seed_tests_window)

    def _close_seed_tests(self, _event=None):
        self.modals.close(self.seed_tests_window, destroy=False)

    def _build_seed_tests(self, tab: ttk.Frame) -> None:
        self._ui(
            ttk.Label(tab, style="Muted.TLabel"),
            "Cantidad de semillas",
            "Pruebas de semillas con el mismo texto.",
        ).grid(row=0, column=0, sticky=tk.W, pady=4, padx=(0, 8))
        ttk.Entry(tab, textvariable=self.test_count_var, width=9).grid(
            row=0, column=1, sticky=tk.W, padx=(0, 12), pady=4
        )
        self._ui(
            ttk.Button(tab, style="Ghost.TButton", command=self._start_seed_test),
            "Generar prueba",
            "Genera el texto del guion una vez con cada semilla nueva.",
        ).grid(row=0, column=2, sticky=tk.W, pady=4)
        self.test_info = ttk.Label(tab, style="Muted.TLabel")
        self.test_info.grid(row=1, column=0, columnspan=3, sticky=tk.W, pady=4)
        self.voice_ref_var.trace_add("write", lambda *_: self._update_test_info())
        self._ui(ttk.Button(tab, style="Ghost.TButton", command=self._close_seed_tests), "Cerrar").grid(
            row=2, column=2, sticky="e", pady=(10, 0)
        )
        self._update_test_info()

    def _update_test_info(self) -> None:
        profile = MODEL_PROFILES[self._current_profile_key()]
        voice = self.voice_ref_var.get().strip()
        if self._designing(profile) or (profile["task"] == "vdes" and not profile.get("vc")):
            voice = self.voice_instr_var.get().strip()
        path = test_seed_file(voice)
        try:
            text = tr(
                "Semillas ya usadas con esta voz: {n} · {file}", n=len(read_test_seeds(path)), file=path.name
            )
        except ValueError:
            text = tr("No se puede leer {file}: revísalo o bórralo.", file=path.name)
        self.test_info.configure(text=text)

    def _combo(self, parent, var: tk.StringVar, values: list[str], width: int = 10) -> ttk.Combobox:
        cb = ttk.Combobox(parent, textvariable=var, values=values, state="readonly", width=width)
        self.comboboxes.append(cb)
        return cb

    def _on_entry_menu(self, event) -> None:
        """Clic derecho en un campo: seleccionar todo, copiar y, si se puede escribir, cortar y pegar."""
        entry = event.widget
        entry.focus_set()
        t = self._t()
        menu = tk.Menu(
            self,
            tearoff=False,
            bg=t["input"],
            fg=t["fg"],
            activebackground=t["select"],
            activeforeground=t["fg"],
        )

        def select_all() -> None:
            entry.selection_range(0, tk.END)
            entry.icursor(tk.END)

        menu.add_command(label=tr("Seleccionar todo"), command=select_all)
        menu.add_command(label=tr("Copiar"), command=lambda: entry.event_generate("<<Copy>>"))
        if str(entry.cget("state")) != "readonly":
            menu.add_command(label=tr("Cortar"), command=lambda: entry.event_generate("<<Cut>>"))
            menu.add_command(label=tr("Pegar"), command=lambda: entry.event_generate("<<Paste>>"))
        menu.tk_popup(event.x_root, event.y_root)

    def _fast_entry_scroll(self, entry) -> None:
        """Seleccionar arrastrando hacia un borde desplaza el texto al momento y rapido; la rueda tambien."""
        edge = 40  # zona, en pixeles desde cada borde, donde ya empieza a desplazarse
        drag = {"anchor": 0, "x": 0, "job": None}

        def select_to_pointer() -> None:
            x, width = drag["x"], entry.winfo_width()
            pos = entry.index(f"@{max(0, min(x, width))}")
            if x >= width - 4 and entry.xview()[1] >= 1.0:
                pos = entry.index(tk.END)
            entry.selection_range(min(drag["anchor"], pos), max(drag["anchor"], pos))
            entry.icursor(pos)

        def step() -> None:
            drag["job"] = None
            x, width = drag["x"], entry.winfo_width()
            over = x - edge if x < edge else max(0, x - (width - edge))
            if over:
                chars = 2 + abs(over) // 5  # cuanto mas lejos, mas rapido
                entry.xview_scroll(chars if over > 0 else -chars, "units")
                select_to_pointer()
                drag["job"] = entry.after(25, step)

        def stop(_event=None) -> None:
            if drag["job"] is not None:
                entry.after_cancel(drag["job"])
                drag["job"] = None

        def press(event) -> None:
            stop()
            drag["anchor"] = entry.index(f"@{event.x}")

        def motion(event) -> str:
            drag["x"] = event.x
            select_to_pointer()
            if drag["job"] is None:
                step()
            return "break"  # sustituye al arrastre de Tk, que es mas lento

        def wheel(event) -> str:
            entry.xview_scroll(-10 if event.delta > 0 else 10, "units")
            return "break"

        entry.bind("<ButtonPress-1>", press, add="+")
        entry.bind("<B1-Motion>", motion)
        entry.bind("<B1-Leave>", lambda _e: "break")
        entry.bind("<ButtonRelease-1>", stop, add="+")
        entry.bind("<MouseWheel>", wheel)

    def _path_row(
        self,
        parent: ttk.Frame,
        row: int,
        col: int,
        label: str,
        var: tk.StringVar,
        cmd,
        tip: str,
        button_tip: str | None = None,
    ) -> None:
        self._ui(ttk.Label(parent, style="Muted.TLabel"), label, tip).grid(
            row=row, column=col, sticky=tk.W, pady=4, padx=(0, 8)
        )
        # Las rutas se eligen con su boton; solo se escribe en los campos sin el.
        entry = ttk.Entry(parent, textvariable=var, state="readonly" if cmd else "normal")
        entry.bind("<Button-3>", self._on_entry_menu)
        self._fast_entry_scroll(entry)
        self._tip(entry, tip)
        if cmd is None:
            entry.grid(row=row, column=col + 1, columnspan=2, sticky=tk.EW, pady=4)
            return
        entry.grid(row=row, column=col + 1, sticky=tk.EW, padx=(0, 6), pady=4)
        self._ui(
            ttk.Button(parent, style="Ghost.TButton", width=9, command=cmd), "Elegir", button_tip or tip
        ).grid(row=row, column=col + 2, pady=4)

    def _param_row(
        self, parent: ttk.Frame, row: int, col: int, label: str, var: tk.StringVar, tip: str
    ) -> None:
        self._ui(ttk.Label(parent, style="Muted.TLabel"), label, tip).grid(
            row=row, column=col, sticky=tk.W, pady=4, padx=(0, 8)
        )
        entry = ttk.Entry(parent, textvariable=var, width=9)
        entry.grid(row=row, column=col + 1, sticky=tk.W, pady=4)
        self._tip(entry, tip)

    def _combo_row(
        self,
        parent: ttk.Frame,
        row: int,
        col: int,
        label: str,
        var: tk.StringVar,
        values: list[str],
        tip: str,
    ) -> None:
        self._ui(ttk.Label(parent, style="Muted.TLabel"), label, tip).grid(
            row=row, column=col, sticky=tk.W, pady=4, padx=(0, 8)
        )
        combo = self._combo(parent, var, values, width=26)
        combo.grid(row=row, column=col + 1, sticky=tk.W, pady=4)
        self._tip(combo, tip)

    # ------------------------------------------------------------------
    # Paneles, tema y detalles de interfaz
    # ------------------------------------------------------------------

    def _browse_ffmpeg(self) -> None:
        path = self.modals.askopenfilename(filetypes=[(tr("Ejecutable"), "*.exe"), (tr("Todos"), "*.*")])
        if path:
            self.ffmpeg_var.set(path)

    def _schedule_backend_preview(self, *_):
        if pending := getattr(self, "_backend_timer", None):
            self.after_cancel(pending)
        self._backend_timer = self.after(400, self._refresh_backend_preview)

    def _refresh_backend_preview(self, *_):
        self._backend_timer = None
        if not hasattr(self, "backend_info") or self._closing:
            return
        server_exe, backend, index = self.server_exe_var.get(), self.backend_var.get(), self.device_var.get()
        self.backend_info.configure(text=tr("Comprobando el dispositivo…"))

        def work():
            route = resolve_route(server_exe, backend, index)
            self._post(lambda: self._show_backend_preview(route, (server_exe, backend, index)))

        threading.Thread(target=work, daemon=True).start()

    def _show_backend_preview(self, route, inputs):
        if inputs != (self.server_exe_var.get(), self.backend_var.get(), self.device_var.get()):
            return
        self.compute_route = route
        if route:
            device = route.device
            text = f"{device.backend.upper()} {device.index} · {device.name}"
            if route.adapter:
                gpu = route.adapter
                text += " · " + tr(
                    "VRAM {dedicated:.1f} GiB · Compartida {shared:.1f} GiB",
                    dedicated=gpu.dedicated / GIB,
                    shared=gpu.shared / GIB,
                )
        else:
            text = tr("El motor no detectó un dispositivo para ese backend.")
        self.backend_info.configure(text=text)
        self._update_format()

    def _list_devices(self) -> None:
        server_exe = self.server_exe_var.get().strip()

        def show(lines):
            if self._closing:
                return
            report = "\n".join(lines)
            self._append_log(report)
            self.modals.showinfo(tr("Ver dispositivos"), report)

        def work():
            paths = [
                Path(server_exe),
                *(ENGINE / name / "audiocpp_server.exe" for name in ("cuda", "hip", "v099", "cpu")),
            ]
            lines = []
            for engine in dict.fromkeys(path.resolve() for path in paths if path.is_file()):
                lines.append(f"{engine.parent.name} · {engine.name}")
                devices = detect_server(engine)
                lines.extend(f"  {d.backend.upper()}:{d.index} {d.name} [{d.kind}]" for d in devices)
                if not devices:
                    lines.append("  " + tr("El motor no detectó un dispositivo para ese backend."))
            for gpu in adapters():
                lines.append(
                    f"{gpu.name} · "
                    + tr(
                        "VRAM {dedicated:.1f} GiB · Compartida {shared:.1f} GiB",
                        dedicated=gpu.dedicated / GIB,
                        shared=gpu.shared / GIB,
                    )
                )
            self._post(lambda: show(lines or [tr("(sin salida)")]))

        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------------
    # Lista de modelos (los .gguf que haya en la carpeta de modelos)
    # ------------------------------------------------------------------
    def _models_folder(self) -> Path:
        path = Path(self.model_var.get().strip() or ".")
        return path.parent if path.is_file() else path

    def _current_profile_key(self) -> str:
        return model_profile_key(self.model_file_var.get())

    def _available_models(self):
        base = self._models_folder()
        models = {model_key(f): f for f in find_model_files(base)}
        for f in find_model_files(downloads.MODELS):
            models[model_key(f)] = str(downloads.MODELS / f)
        return list(models.values())

    def _picker_label(self, filename):
        full = model_picker_label(filename)
        font = tkfont.Font(root=self, font=self.model_combo.cget("font"))
        width = self.model_combo.winfo_width()
        if font.measure(full) > (width if width > 1 else 520) - 30:
            return model_picker_label(filename, compact=True)
        return full

    def _refresh_models(self) -> None:
        """Vuelve a leer la carpeta y deja en la lista solo los modelos que existen."""
        files = self._available_models()
        self._models_sig = tuple(files)
        names = [self._picker_label(f) for f in files]
        self._model_by_display = dict(zip(names, files))
        if list(self.model_combo["values"]) != names:
            self.model_combo["values"] = names
        current = self.model_file_var.get().strip().lower()
        chosen = next(
            (f for f in files if f.lower() == current),
            next((f for f in files if model_key(f) == model_key(current)), files[0] if files else ""),
        )
        if chosen != self.model_file_var.get():
            self.model_file_var.set(chosen)
        self.model_display_var.set(
            self._picker_label(chosen) if chosen else tr("(sin modelos en la carpeta)")
        )
        self.model_combo.configure(state="readonly" if files else "disabled")
        self._sync_model_ui()

    def _poll_models(self) -> None:
        if self._closing:
            return
        if tuple(self._available_models()) != self._models_sig:
            self._refresh_models()
            self._append_log(tr("Modelos detectados: {n}.", n=len(self._models_sig)))
        self.after(2000, self._poll_models)

    def _on_model_selected(self, _event=None) -> None:
        chosen = self._model_by_display.get(self.model_display_var.get(), "")
        if not chosen or chosen == self.model_file_var.get():
            return
        self.model_file_var.set(chosen)
        self.model_display_var.set(self._picker_label(chosen))
        self._sync_model_ui()
        if self.server_wanted and not self.is_running:
            self._load_selected_server()

    def _mode_profile(self, profile):
        if not profile.get("adaptive_design"):
            return profile
        design = self._designing(profile)
        style = profile["family"] in {"breeze_tts", "voxcpm2", "irodori_tts_v5"}
        return dict(
            profile,
            instructions=design or style,
            instructions_required=design,
            instr_tip=DEFAULT_INSTR_TIP if design else profile.get("instr_tip", DEFAULT_INSTR_TIP),
        )

    def _sync_model_ui(self) -> None:
        """Muestra el cuadro de instrucciones solo si el modelo elegido las usa."""
        profile = MODEL_PROFILES[self._current_profile_key()]
        self._sync_voice_lang_combo()
        self._update_format()
        body = self.editor_body
        if "vc_tab" in self.__dict__:
            self.notebook.tab(
                self._settings_pages[self.vc_tab],
                state="normal" if profile.get("vc") == "seed_vc" else "hidden",
            )
            self.notebook.tab(
                self._settings_pages[self.vevo_tab],
                state="normal" if profile.get("vc") == "vevo2" else "hidden",
            )
            self.notebook.tab(
                self._settings_pages[self.vox_tab],
                state="normal" if profile["family"] == "voxcpm2" else "hidden",
            )
        design = self._designing(profile)
        self.mode_switch.pack_forget()
        profile = self._mode_profile(profile)
        self.lang_frame.pack_forget()
        self.instr_label.pack_forget()
        self.tags_button.pack_forget()
        info = guidance(profile)
        if info:
            help_key = info.help
            if design and profile["family"] in {"breeze_tts", "voxcpm2", "firered_audio"}:
                help_key = "Describe el timbre, la edad y la forma de hablar. Ejemplo: A soft, low voice speaking slowly."
            elif not design and profile["family"] == "omnivoice":
                help_key = "Usa el perfil de voz seleccionado y escribe las etiquetas de sonido en el guion."
            self.instr_help.configure(text=tr(help_key))
            self.instr_help.grid()
            if info.tags or info.presets:
                self.tags_button.configure(text=tr("Etiquetas" if info.tags else "Estilo"))
                self.tags_button.pack(side=tk.RIGHT, padx=(0, 6))
        else:
            self.instr_help.grid_remove()
        if profile.get("adaptive_design"):
            self._draw_voice_mode()
            self.mode_switch.pack(side=tk.RIGHT, padx=(0, 6))
        if info is not None or profile["instructions"] or profile.get("language"):
            self.instr_label.pack(side=tk.LEFT)
            if not profile["instructions"]:
                self.instr_label.pack_forget()
                self.instr_wrap.grid_remove()
                body.rowconfigure(1, weight=0, uniform="")
            else:
                self.instr_wrap.grid()
            # Idioma: solo los modelos que lo admiten. Etiqueta y ayuda: segun lo que hagan las instrucciones.
            if profile.get("language"):
                if profile["instructions"]:
                    self.lang_frame.pack(side=tk.LEFT, before=self.instr_label)
                else:
                    self.lang_frame.pack(side=tk.LEFT)
            else:
                self.lang_frame.pack_forget()
            label_key = (
                "Descripción de voz" if design or profile["task"] == "vdes" else "Instrucciones de voz"
            )
            self._instr_tip_key = profile.get("instr_tip", DEFAULT_INSTR_TIP)
            self._i18n = [e for e in self._i18n if e[0] is not self.instr_label]
            self._i18n.append((self.instr_label, "text", label_key))
            self.instr_label.configure(text=tr(label_key))
            body.rowconfigure(0, weight=3, uniform="editor" if profile["instructions"] else "")
            if profile["instructions"]:
                body.rowconfigure(1, weight=2, uniform="editor")
            self.instr_box.grid()
            if profile.get("vc"):
                names = [
                    model_short_name(f)
                    for f in self._model_by_display.values()
                    if model_profile_key(f) == "qwen_vd"
                ]
                self.vc_qwen_combo["values"] = names
                if names and self.vc_qwen_var.get() not in names:
                    self.vc_qwen_var.set(names[0])
                self.vc_frame.grid()
            else:
                self.vc_frame.grid_remove()
        else:
            self.instr_box.grid_remove()
            body.rowconfigure(0, weight=1, uniform="")
            body.rowconfigure(1, weight=0, uniform="")

    def _show_voice_tags(self):
        info = guidance(MODEL_PROFILES[self._current_profile_key()])
        if not info or not (info.tags or info.presets):
            return
        title = tr("Etiquetas predefinidas" if info.tags else "Estilos predefinidos")
        win = tk.Toplevel(self)
        win.withdraw()
        win.title(title)
        win.resizable(False, False)
        self._voice_tags_window = win
        panel = ttk.Frame(win, style="Card.TFrame", padding=(20, 16))
        panel.pack(fill=tk.BOTH, expand=True)
        ttk.Label(panel, text=title, style="Section.TLabel").pack(anchor=tk.W)
        ttk.Label(
            panel,
            text=tr("Inserta una etiqueta compatible en la posición del cursor." if info.tags else info.help),
            style="Muted.TLabel",
            wraplength=380,
        ).pack(anchor=tk.W, pady=(4, 10))
        choices = ttk.Frame(panel, style="Card.TFrame")
        choices.pack(fill=tk.X)
        choices.columnconfigure((0, 1), weight=1)

        def insert(tag):
            self.modals.close(win)
            if info.tags:
                self._insert_voice_tag(tag)
            else:
                self.instr_area.replace("1.0", "end-1c", tag)
                self._sync_instr_var()
                self.instr_area.focus_set()

        first = None
        for i, tag in enumerate(info.tags or info.presets):
            button = ttk.Button(
                choices, text=tag, style="Ghost.TButton", command=lambda value=tag: insert(value)
            )
            button.grid(row=i // 2, column=i % 2, sticky=tk.EW, padx=(0, 8), pady=(0, 6))
            if first is None:
                first = button
        win.protocol("WM_DELETE_WINDOW", lambda: self.modals.close(win))
        win.bind("<Escape>", lambda _: self.modals.close(win))
        self.modals.show(win, focus=first)

    def _insert_voice_tag(self, tag):
        self.text_area.focus_set()
        index = self.text_area.index(tk.INSERT)
        if "></" in tag:
            self.text_area.insert(index, tag)
            self.text_area.mark_set(tk.INSERT, f"{index}+{tag.index('></') + 1}c")
        else:
            self.text_area.insert(index, tag + " ")
        self._update_word_count()

    def _sync_instr_var(self) -> None:
        self.voice_instr_var.set(self.instr_area.get("1.0", "end-1c"))

    # ------------------------------------------------------------------
    # Cronometro de la generacion (junto a la semilla)
    # ------------------------------------------------------------------

    def _browse_server(self) -> None:
        path = self.modals.askopenfilename(filetypes=[(tr("Ejecutable"), "*.exe")])
        if path:
            self.server_exe_var.set(path)

    def _browse_model(self) -> None:
        current = self._models_folder()
        path = self.modals.askdirectory(
            title=tr("Carpeta con los modelos (.gguf)"),
            initialdir=str(current) if current.is_dir() else None,
        )
        if not path:
            return
        if not find_model_files(Path(path)):
            seen = list_gguf_files(Path(path))
            if seen:
                detail = tr("Archivos .gguf que veo, pero que no reconozco:\n\n") + "\n".join(seen)
            else:
                detail = tr(
                    "No veo ningún archivo .gguf en esa carpeta ni en sus subcarpetas (hasta {n} niveles).",
                    n=MODEL_SEARCH_DEPTH,
                )
            self.modals.showwarning(
                tr("Modelos"),
                tr(
                    "Carpeta: {path}\n\n{detail}\n\nBusco estos nombres exactos:\n\n",
                    path=path,
                    detail=detail,
                )
                + "\n".join(MODEL_CATALOG),
            )
            return
        self.model_var.set(path)
        self._refresh_models()

    # ------------------------------------------------------------------
    # Validación de los ajustes de generación
    # ------------------------------------------------------------------

    def _server_port(self) -> int:
        """Puerto elegido en Rutas, validado (vacio = el predeterminado)."""
        raw = self.server_port_var.get().strip() or DEFAULT_SERVER_PORT
        return parse_number(raw, tr("Puerto servidor"), int, minimum=1, maximum=65535)

    def _collect_settings(self, require_instructions: bool = True) -> dict:
        """Lee y valida todos los parametros en el hilo de la interfaz (Tk no es thread-safe)."""
        fixed_seed = self.post_mode_var.get() != "randomize"
        model_file = self.model_file_var.get().strip()
        if not model_file:
            raise ValueError(
                tr(
                    "No hay ningún modelo en la carpeta de modelos.\n\nIndica la carpeta en Opciones avanzadas > Rutas > Carp. modelos."
                )
            )
        profile_key = model_profile_key(model_file)
        profile = self._mode_profile(MODEL_PROFILES[profile_key])
        design = self._designing(profile) or (profile["task"] == "vdes" and not profile.get("vc"))
        instructions = self.instr_area.get("1.0", "end-1c").strip() if profile["instructions"] else ""
        if (
            require_instructions
            and profile["instructions"]
            and profile.get("instructions_required", True)
            and not instructions
        ):
            raise ValueError(
                tr(
                    "Escribe las instrucciones de voz en el campo de descripción para que {label} cree la voz.",
                    label=profile["label"],
                )
            )
        info = guidance(profile)
        if instructions and info and info.presets and instructions not in info.presets:
            raise ValueError(tr("Elige una de las opciones del botón Estilo."))
        language = request_language(self.voice_lang_var.get(), profile, model_file)
        cfg: dict = {
            "server_exe": self.server_exe_var.get().strip(),
            "model": str(self._models_folder()),
            "model_file": model_file,
            "profile": profile_key,
            "instructions": instructions,
            "language": language,
            "voice_ref": (self.voice_ref_var.get().strip() if not design else ""),
            "voice_mode": "design" if design else "clone",
            "reference_text": "" if design else self.reference_text_var.get().strip(),
            "out_dir": Path(self.out_dir_var.get().strip() or DEFAULT_OUT_DIR),
            "ffmpeg": self.ffmpeg_var.get().strip() or "ffmpeg",
            "server_port": self._server_port(),
            "backend": self.backend_var.get().strip() or "auto",
            "device": self.device_var.get().strip() or "0",
            "out_format": self.out_format_var.get().strip() or "pcm16",
            "peak_policy": self.peak_policy_var.get().strip() or "lookahead",
            "ref_prefill": self.ref_prefill_var.get().strip() or "auto",
            "threads": parse_number(self.threads_var.get(), "threads", int, minimum=1),
            "ceiling_dbfs": parse_number(self.ceiling_dbfs_var.get(), "ceiling_dbfs", maximum=0.0),
            "fixed_seed": fixed_seed,
            "post_mode": self.post_mode_var.get(),
            "longform": bool(self.longform_chunking_var.get()),
            "tag_chunk": bool(self.tag_chunk_var.get()),
            "words_per_chunk": parse_number(
                self.words_per_chunk_var.get(), "words_per_chunk", int, minimum=5
            ),
            "pause": parse_number(self.pause_between_chunks_var.get(), "pause_between_chunks", minimum=0.0),
            "moe_disk_experts": bool(self.moe_disk_var.get()),
            "cleanup_temp": bool(self.cleanup_temp_var.get()),
            "verbose_log": bool(self.verbose_log_var.get()),
        }
        if profile.get("vc"):
            cfg["vc_qwen"] = self.vc_qwen_var.get()
        if profile.get("vc") == "vevo2":
            cfg["vevo_route"] = self.vevo_vars["vevo_route"].get() or VEVO_ROUTES[0]
            cfg["vevo_pitch"] = self.vevo_vars["vevo_pitch"].get() or VEVO_PITCH[0]
            for key, _option, label, _tip in VEVO_PARAMS:
                whole = key in ("vevo_steps", "vevo_shift")
                cfg[key] = parse_number(
                    self.vevo_vars[key].get(),
                    tr(label),
                    int if whole else float,
                    minimum=1 if key == "vevo_steps" else None if key == "vevo_shift" else 0,
                )
            if cfg["vevo_chunk_sec"] > 0 and cfg["vevo_fade_sec"] >= cfg["vevo_chunk_sec"]:
                raise ValueError(tr("El fundido debe ser menor que el tamaño del trozo."))
        if profile["family"] == "voxcpm2":
            cfg["vox_steps"] = parse_number(self.vox_vars["vox_steps"].get(), tr("Pasos"), int, minimum=1)
            cfg["vox_cfg"] = parse_number(self.vox_vars["vox_cfg"].get(), tr("Guía"), float, minimum=0)
        if profile.get("vc") == "seed_vc":
            cfg["vc_route"] = self.vc_route_var.get() or VC_ROUTES[0]
            for key, _option, label, routes, _tip in VC_PARAMS:
                if cfg["vc_route"][:2] not in routes:
                    continue
                cfg[key] = parse_number(
                    self.vc_vars[key].get(),
                    tr(label),
                    int if key == "vc_steps" else float,
                    minimum=1 if key == "vc_steps" else None,
                    exclusive_min=False,
                )
            if cfg.get("vc_duration", 1.0) <= 0:
                raise ValueError(tr("La duración debe ser mayor que 0."))
        cfg["max_tokens"] = parse_number(self.max_tokens_var.get(), "max_new_tokens", int, minimum=1)
        cfg["temperature"] = parse_number(self.temperature_var.get(), "temperature", minimum=0.0)
        cfg["top_p"] = parse_number(
            self.top_p_var.get(), "top_p", minimum=0.0, maximum=1.0, exclusive_min=True
        )
        cfg["top_k"] = parse_number(self.top_k_var.get(), "top_k", int, minimum=1)
        cfg["rep_penalty"] = parse_number(
            self.rep_penalty_var.get(), "rep_penalty", minimum=0.0, exclusive_min=True
        )
        if fixed_seed:
            cfg["seed"] = parse_number(self.seed_var.get(), tr("semilla"), int, minimum=0, maximum=MAX_SEED)
        else:
            cfg["seed"] = random.randint(1, MAX_SEED)
        return cfg
