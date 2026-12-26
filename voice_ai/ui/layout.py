import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

from voice_ai.config import MAX_SEED, RESOURCES
from voice_ai.models import (
    DEFAULT_INSTR_LABEL,
    DEFAULT_INSTR_TIP,
    model_picker_label,
)
from voice_ai.text import chunk_spans
from voice_ai.translations import tr
from voice_ai.ui.theme import LIB_COLUMNS
from voice_ai.ui.tooltip import Tooltip
from voice_ai.ui.waveform import Waveform


class LayoutMixin:
    def _build_ui(self) -> None:
        self.style = ttk.Style(self)
        try:
            self.style.theme_use("clam")
        except tk.TclError:
            pass

        self.comboboxes: list[ttk.Combobox] = []
        self.separators: list[tk.Frame] = []
        self.focus_wraps: list[tuple[tk.Widget, tk.Frame]] = []
        self.option_add("*TCombobox*Listbox.font", ("Segoe UI", 10))

        header = ttk.Frame(self, style="App.TFrame", padding=(20, 11, 20, 10))
        header.pack(fill=tk.X)

        title_wrap = ttk.Frame(header, style="App.TFrame")
        title_wrap.pack(side=tk.LEFT)
        self.brand = tk.PhotoImage(file=str(RESOURCES / "assets/voice_ai.png"))
        ttk.Label(title_wrap, image=self.brand, style="Header.TLabel").pack(side=tk.LEFT, padx=(0, 11))
        ttk.Label(title_wrap, text="Voice AI", style="Title.TLabel").pack(side=tk.LEFT)

        self.mode_pill = ttk.Label(title_wrap, style="Badge.TLabel")
        self.mode_pill.pack(side=tk.LEFT, padx=(16, 0), pady=(4, 0))
        controls = ttk.Frame(header, style="App.TFrame")
        controls.pack(side=tk.RIGHT)
        self.server_btn = ttk.Button(controls, style="Ghost.TButton", command=self._on_server_button)
        self.server_btn.pack(side=tk.LEFT, padx=(0, 8))
        self._tip(
            self.server_btn,
            "Con el servidor encendido el modelo elegido queda cargado entre generaciones.",
        )
        self.adv_btn = ttk.Button(controls, style="Ghost.TButton", command=self._toggle_advanced)
        self.adv_btn.pack(side=tk.LEFT, padx=(0, 8))
        self._tip(
            self.adv_btn,
            "Muestra u oculta el panel de opciones avanzadas: rutas, generación, audio, bloques e idioma.",
        )
        self.log_btn = ttk.Button(controls, style="Ghost.TButton", command=self._toggle_log)
        self.log_btn.pack(side=tk.LEFT)
        self._tip(self.log_btn, "Muestra u oculta la consola con lo que escribe el motor mientras genera.")

        sep = tk.Frame(self, height=1, bd=0)
        sep.pack(fill=tk.X)
        self.separators.append(sep)

        self._build_meter()
        body = ttk.Frame(self, style="App.TFrame", padding=(18, 12, 18, 8))
        body.pack(fill=tk.BOTH, expand=True)

        # ---- Consola ----
        self.log_card = ttk.Frame(body, style="Card.TFrame", padding=14)
        log_top = ttk.Frame(self.log_card, style="Card.TFrame")
        log_top.pack(fill=tk.X, pady=(0, 8))
        self._ui(
            ttk.Label(log_top, style="Section.TLabel"),
            "Salida del motor",
            "Mensajes del servidor durante la generación.",
        ).pack(side=tk.LEFT)
        self._ui(
            ttk.Button(log_top, style="Ghost.TButton", command=self._clear_log),
            "Limpiar",
            "Borra el contenido de la consola.",
        ).pack(side=tk.RIGHT)

        log_wrap = tk.Frame(self.log_card, highlightthickness=0, bd=0, padx=1, pady=1)
        log_wrap.pack(fill=tk.BOTH, expand=True)
        self.log_wrap = log_wrap
        self.log_area = tk.Text(
            log_wrap,
            height=5,
            wrap=tk.WORD,
            font=("Consolas", 9),
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            padx=10,
            pady=8,
            state=tk.DISABLED,
        )
        log_scroll = ttk.Scrollbar(log_wrap, orient=tk.VERTICAL, command=self.log_area.yview)
        self.log_area.configure(yscrollcommand=log_scroll.set)
        self.log_area.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        log_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self._tip(
            self.log_area, "Consola: aquí aparecen el progreso, los avisos y los errores de la generación."
        )

        # ---- Opciones avanzadas ----
        self.settings_window = tk.Toplevel(self)
        self.settings_window.withdraw()
        self.settings_window.protocol("WM_DELETE_WINDOW", self._toggle_advanced)
        self.settings_window.bind("<Escape>", lambda _e: self._toggle_advanced())
        self.settings_window.resizable(True, True)
        self.settings_window.minsize(760, 430)
        self.adv_card = ttk.Frame(self.settings_window, style="Card.TFrame", padding=(22, 18))
        self.adv_card.pack(fill=tk.BOTH, expand=True)
        self._build_advanced_panel(self.adv_card)
        self.settings_window.iconbitmap(str(RESOURCES / "assets/voice_ai.ico"))
        self._build_profiles_window()

        # Modelo y modo de voz.
        toolbar = ttk.Frame(body, style="Card.TFrame", padding=(12, 9))
        toolbar.pack(fill=tk.X, pady=(0, 14))
        self.model_browser = self._ui(
            ttk.Button(toolbar, style="Ghost.TButton", command=self._browse_model), "Elegir carpeta"
        )
        self._ui(ttk.Label(toolbar, style="Muted.TLabel"), "Modelo").pack(side=tk.LEFT, padx=(0, 10))
        self.model_combo = self._combo(toolbar, self.model_display_var, [], 36)
        self.model_combo.configure(postcommand=self._refresh_models)
        self.model_combo.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.model_combo.bind("<<ComboboxSelected>>", self._on_model_selected)
        Tooltip(
            self.model_combo,
            lambda: (
                model_picker_label(self.model_file_var.get())
                if self.model_file_var.get()
                else self.model_display_var.get()
            ),
            self._t,
        )
        self.model_combo.bind("<Configure>", self._resize_model_picker)
        self.models_button = ttk.Button(toolbar, style="Ghost.TButton", command=self._open_model_manager)
        self.models_button.pack(side=tk.LEFT, padx=(8, 0))
        self._downloads_changed(False)
        self.format_label = ttk.Label(header, style="Header.TLabel")
        self.format_label.pack(side=tk.LEFT, padx=(16, 0))
        for var in (self.out_format_var, self.backend_var, self.model_file_var):
            var.trace_add("write", self._update_format)

        # ---- Area de trabajo ----
        self.workspace = ttk.Frame(body, style="App.TFrame")
        self.workspace.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self.workspace.columnconfigure(0, weight=1, uniform="ws")
        self.workspace.columnconfigure(1, weight=1, uniform="ws")
        self.workspace.rowconfigure(0, weight=1)

        editor_card = ttk.Frame(self.workspace, style="Card.TFrame", padding=16)
        editor_card.grid(row=0, column=0, sticky=tk.NSEW, padx=(0, 6))

        editor_top = ttk.Frame(editor_card, style="Card.TFrame")
        editor_top.pack(side=tk.TOP, fill=tk.X, pady=(0, 10))
        self._editor_top = editor_top
        self._ui(
            ttk.Label(editor_top, style="Section.TLabel"), "Guion", "Texto que se convertirá en voz."
        ).pack(side=tk.LEFT)

        # «Ver cola»: solo activo si hay textos esperando (ver _sync_gen_buttons).
        self.view_queue_btn = self._ui(
            ttk.Button(editor_top, style="Ghost.TButton", command=self._open_queue_dialog, state=tk.DISABLED),
            tip="Abre la cola para editar, mover o quitar los textos que esperan.",
        )
        self.view_queue_btn.pack(side=tk.RIGHT)
        self._ui(
            ttk.Button(editor_top, style="Ghost.TButton", command=self._clear_text),
            "Limpiar",
            "Borra todo el guion.",
        ).pack(side=tk.RIGHT, padx=(0, 6))
        self.tags_button = self._ui(
            ttk.Button(editor_top, style="Ghost.TButton", command=self._show_voice_tags),
            "Etiquetas",
            "Abre las opciones predefinidas del modelo.",
        )
        self.mode_switch = tk.Canvas(
            editor_top,
            height=34,
            highlightthickness=0,
            bd=0,
            bg=self._t()["card"],
            cursor="hand2",
            takefocus=True,
        )
        for key in ("<Button-1>", "<space>", "<Return>"):
            self.mode_switch.bind(key, self._toggle_voice_mode)
        self.mode_switch.bind("<FocusIn>", lambda _: self._draw_voice_mode())
        self.mode_switch.bind("<FocusOut>", lambda _: self._draw_voice_mode())
        self._tip(self.mode_switch, "Cambiar entre clonación y diseño de voz")
        # La fila de generacion se empaqueta ANTES que el editor para que nunca desaparezca.
        gen_row = ttk.Frame(editor_card, style="Card.TFrame")
        gen_row.pack(side=tk.BOTTOM, fill=tk.X, pady=(12, 0))
        self._gen_row = gen_row

        editor_body = ttk.Frame(editor_card, style="Card.TFrame")
        editor_body.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        editor_body.columnconfigure(0, weight=1)
        editor_body.rowconfigure(0, weight=1)
        self.editor_body = editor_body

        text_wrap = tk.Frame(editor_body, highlightthickness=0, bd=0, padx=1, pady=1)
        text_wrap.grid(row=0, column=0, sticky=tk.NSEW)
        self.words_label = ttk.Label(editor_body, text="", style="Muted.TLabel")
        self.words_label.grid(row=2, column=0, sticky="w", pady=(4, 0))
        self.text_wrap = text_wrap
        self.text_area = tk.Text(
            text_wrap,
            height=1,  # el tamano real lo reparte la rejilla
            wrap=tk.WORD,
            font=("Segoe UI", 11),
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            padx=14,
            pady=12,
            spacing1=2,
            spacing3=2,
            undo=True,
        )
        text_scroll = ttk.Scrollbar(text_wrap, orient=tk.VERTICAL, command=self.text_area.yview)
        self.text_area.configure(yscrollcommand=text_scroll.set)
        self.text_area.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        text_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.editor_hint = self._ui(
            ttk.Label(text_wrap, style="Hint.TLabel"), "Escribe o pega aquí tu guion…"
        )
        self.editor_hint.bind("<Button-1>", lambda _e: self.text_area.focus_set())
        self.text_area.bind("<<Modified>>", self._editor_changed)
        self.text_area.bind("<<Paste>>", lambda _e: self.after(50, self._after_new_text))
        self.text_area.bind("<<Cut>>", lambda _e: self.after(50, self._update_word_count))
        self.text_area.bind("<Control-Return>", self._on_ctrl_enter)
        self.focus_wraps.append((self.text_area, text_wrap))
        self._tip(
            self.text_area, "Escribe o pega aquí el texto a convertir en voz. Ctrl+Enter genera el audio."
        )

        # Instrucciones de voz (solo para modelos VoiceDesign): ~40 % de la altura del editor.
        instr_box = ttk.Frame(editor_body, style="Card.TFrame")
        instr_box.grid(row=1, column=0, sticky=tk.NSEW, pady=(10, 0))
        instr_box.columnconfigure(0, weight=1)
        instr_box.rowconfigure(1, weight=1)
        self.instr_box = instr_box
        instr_head = ttk.Frame(instr_box, style="Card.TFrame")
        instr_head.grid(row=0, column=0, sticky=tk.EW, pady=(0, 4))
        voice_lang_tip = "Idioma en el que habla la voz (solo para modelos que lo admiten)."
        self.lang_frame = ttk.Frame(instr_head, style="Card.TFrame")
        self.lang_frame.pack(side=tk.LEFT)
        self._ui(ttk.Label(self.lang_frame, style="Muted.TLabel"), "Idioma de la voz", voice_lang_tip).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        self.lang_combo = ttk.Combobox(
            self.lang_frame,
            textvariable=self.voice_lang_display_var,
            values=[],
            state="readonly",
            width=21,
        )
        self.comboboxes.append(self.lang_combo)
        self.lang_combo.pack(side=tk.LEFT, padx=(0, 14))
        self.lang_combo.bind("<<ComboboxSelected>>", self._on_voice_lang_selected)
        self._tip(self.lang_combo, voice_lang_tip)
        self._sync_voice_lang_combo()
        self._instr_tip_key = DEFAULT_INSTR_TIP
        instr_label = self._ui(ttk.Label(instr_head, style="Muted.TLabel"), DEFAULT_INSTR_LABEL)
        Tooltip(instr_label, lambda: tr(self._instr_tip_key), self._t)
        instr_label.pack(side=tk.LEFT)
        self.instr_label = instr_label
        instr_wrap = tk.Frame(instr_box, highlightthickness=0, bd=0, padx=1, pady=1)
        instr_wrap.grid(row=1, column=0, sticky=tk.NSEW)
        self.instr_wrap = instr_wrap
        self.instr_help = ttk.Label(instr_box, style="Muted.TLabel", justify=tk.LEFT, wraplength=430)
        self.instr_help.grid(row=3, column=0, sticky=tk.EW, pady=(6, 0))
        instr_box.bind(
            "<Configure>",
            lambda event: self.instr_help.configure(wraplength=max(180, event.width - 8)),
            add="+",
        )
        self.vc_frame = ttk.Frame(instr_box, style="Card.TFrame")
        self.vc_frame.grid(row=2, column=0, sticky=tk.W, pady=(6, 0))
        self._ui(ttk.Label(self.vc_frame, style="Muted.TLabel"), "Modelo Qwen").pack(
            side=tk.LEFT, padx=(0, 6)
        )
        self.vc_qwen_combo = self._combo(self.vc_frame, self.vc_qwen_var, [], 22)
        self.vc_qwen_combo.pack(side=tk.LEFT)
        self.instr_area = tk.Text(
            instr_wrap,
            height=1,
            wrap=tk.WORD,
            font=("Segoe UI", 10),
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            padx=12,
            pady=8,
            undo=True,
        )
        instr_scroll = ttk.Scrollbar(instr_wrap, orient=tk.VERTICAL, command=self.instr_area.yview)
        self.instr_area.configure(yscrollcommand=instr_scroll.set)
        self.instr_area.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        instr_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.instr_area.insert("1.0", self.voice_instr_var.get())
        self.instr_area.bind("<KeyRelease>", lambda _e: self._sync_instr_var())
        self.instr_area.bind("<<Paste>>", lambda _e: self.after(50, self._sync_instr_var))
        self.instr_area.bind("<<Cut>>", lambda _e: self.after(50, self._sync_instr_var))
        self.instr_area.bind("<Control-Return>", self._on_ctrl_enter)
        self.focus_wraps.append((self.instr_area, instr_wrap))
        Tooltip(self.instr_area, lambda: tr(self._instr_tip_key), self._t)

        actions = ttk.Frame(gen_row, style="Card.TFrame")
        actions.pack(side=tk.BOTTOM, fill=tk.X)
        seed_row = ttk.Frame(gen_row, style="Card.TFrame")
        seed_row.pack(side=tk.TOP, fill=tk.X, pady=(0, 8))
        self._ui(ttk.Label(seed_row, style="Muted.TLabel"), "Semilla").pack(side=tk.LEFT, padx=(0, 6))
        self.seed_mode_combo = self._combo(seed_row, tk.StringVar(master=self), [], 11)
        self.seed_mode_combo.pack(side=tk.LEFT)
        self.seed_mode_combo.bind("<<ComboboxSelected>>", self._choose_seed_mode)
        self.seed_entry = ttk.Entry(seed_row, textvariable=self.seed_var, width=len(str(MAX_SEED)) + 1)
        self.seed_entry.pack(side=tk.LEFT, padx=(8, 0))
        self._tip(self.seed_entry, "Número de la semilla. Cámbialo para obtener otra versión de la voz.")
        self._sync_seed_state()

        # Reservar espacio para los botones y dar al selector el ancho restante.
        self.gen_btn = self._ui(
            ttk.Button(actions, style="Accent.TButton", width=10, command=self._on_gen_button),
            tip="Genera el texto del guion y los que estén en cola (Ctrl+Enter). "
            "Mientras genera, detiene la generación; la cola se conserva.",
        )
        self.gen_btn.pack(side=tk.RIGHT)
        self.queue_btn = self._ui(
            ttk.Button(actions, style="Ghost.TButton", command=self._add_to_queue),
            tip="Guarda el texto en la cola y vacía el guion.",
        )
        self.queue_btn.pack(side=tk.RIGHT, padx=(0, 8))
        self.profiles_btn = self._ui(
            ttk.Button(actions, style="Ghost.TButton", command=self._show_profiles), "Perfiles"
        )
        self.profiles_btn.pack(side=tk.RIGHT, padx=(8, 8))
        self._ui(ttk.Label(actions, style="Muted.TLabel"), "Voz").pack(side=tk.LEFT, padx=(0, 8))
        self.quick_voice = self._combo(
            actions, self.voice_profile_var, [p["name"] for p in self.voice_profiles], 10
        )
        self.quick_voice.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.quick_voice.bind("<<ComboboxSelected>>", self._on_profile_selected)
        self._sync_gen_buttons()
        gen_status = seed_row
        test_link = self._ui(
            ttk.Label(editor_body, style="Muted.TLabel", cursor="hand2", takefocus=True),
            "Probar semillas",
            "Pruebas de semillas con el mismo texto.",
        )
        test_link.grid(row=2, column=0, sticky="e", pady=(4, 0))
        test_link.bind("<Button-1>", self._open_seed_tests)
        test_link.bind("<Return>", self._open_seed_tests)
        self.last_time_label = ttk.Label(gen_status, text=self._last_time_label_text(), style="Muted.TLabel")
        self.last_time_label.pack(side=tk.LEFT, padx=(12, 0))
        self._tip(self.last_time_label, "Tiempo de la última generación, o progreso de la que está en curso.")
        # Solo se muestra cuando hay una generacion a medias (ver _refresh_pending_jobs).
        self.resume_btn = ttk.Button(
            gen_status, text=tr("Reanudar"), style="Ghost.TButton", command=self._open_resume_dialog
        )
        self._tip(
            self.resume_btn,
            "Hay generaciones a medias: púlsalo para continuarlas, regenerar bloques o descartarlas.",
        )
        # ---- Biblioteca de audios ----
        lib_card = ttk.Frame(self.workspace, style="Card.TFrame", padding=16)
        lib_card.grid(row=0, column=1, sticky=tk.NSEW, padx=(6, 0))

        lib_top = ttk.Frame(lib_card, style="Card.TFrame")
        lib_top.pack(side=tk.TOP, fill=tk.X, pady=(0, 10))
        self._lib_top = lib_top
        self.library_count = ttk.Label(lib_top, style="Count.TLabel")
        self._ui(
            ttk.Label(lib_top, style="Section.TLabel"), "Audios", "Audios generados en la carpeta de salida."
        ).pack(side=tk.LEFT)
        self.library_count.pack(side=tk.LEFT, padx=(10, 0))
        self._ui(
            ttk.Button(lib_top, style="Ghost.TButton", command=self._delete_all_audios),
            "Borrar propios",
            "Solo se borran exportaciones registradas por Voice AI.",
        ).pack(side=tk.RIGHT)
        self._ui(
            ttk.Button(lib_top, style="Danger.TButton", command=self._delete_selected_audio),
            "Borrar",
            "Borra el audio seleccionado.",
        ).pack(side=tk.RIGHT, padx=(0, 6))
        self._ui(
            ttk.Button(lib_top, style="Ghost.TButton", command=self._refresh_library),
            "Actualizar",
            "Vuelve a leer la carpeta de salida y actualiza la lista.",
        ).pack(side=tk.RIGHT, padx=(0, 6))
        player_box = ttk.Frame(lib_card, style="Card.TFrame")
        player_box.pack(side=tk.BOTTOM, fill=tk.X, pady=(12, 0))
        self._player_box = player_box

        list_wrap = tk.Frame(lib_card, highlightthickness=0, bd=0, padx=1, pady=1)
        list_wrap.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self.list_wrap = list_wrap
        self.file_tree = ttk.Treeview(
            list_wrap, columns=LIB_COLUMNS, show="headings", height=5, selectmode="browse"
        )
        font = tkfont.Font(family="Segoe UI", size=10)
        for col, sample, anchor in (
            ("date", "00/00/0000 00:00", tk.W),
            ("duration", "Duración", tk.E),
            ("took", "00 min 00 s", tk.E),
            ("seed", "0000000000+", tk.E),
            ("text", "0" * 14, tk.W),
        ):
            width = font.measure(sample) + 16
            self.file_tree.column(
                col,
                width=width,
                minwidth=65 if col == "text" else width,
                anchor=anchor,
                stretch=col == "text",
            )
            self.file_tree.heading(col, anchor=anchor)
        saved = [c for c in self.lib_columns_var.get().split(",") if c in LIB_COLUMNS]
        saved = list(dict.fromkeys(saved + list(LIB_COLUMNS)))  # sin repetidas ni faltantes
        self.file_tree.configure(displaycolumns=saved)
        self._update_lib_headings()
        list_scroll = ttk.Scrollbar(list_wrap, orient=tk.VERTICAL, command=self.file_tree.yview)
        self.file_tree.configure(yscrollcommand=list_scroll.set)
        self.file_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        list_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.file_tree.bind("<Double-Button-1>", self._on_tree_double_click)
        self.file_tree.bind("<<TreeviewSelect>>", self._library_selected)
        self.empty_state = tk.Frame(list_wrap, bd=0)
        self.empty_mark = tk.Canvas(self.empty_state, width=98, height=54, highlightthickness=0)
        self.empty_mark.pack()
        self._ui(ttk.Label(self.empty_state, style="Empty.TLabel"), "Tu biblioteca está vacía").pack(
            pady=(8, 4)
        )
        self._ui(
            ttk.Label(self.empty_state, style="Hint.TLabel"), "Tus audios aparecerán aquí al generarlos."
        ).pack()
        self.focus_wraps.append((self.file_tree, list_wrap))
        self._tip(
            self.file_tree,
            "Audios generados, los más nuevos primero. Doble clic para reproducir.",
        )
        self.file_tree.bind("<ButtonPress>", self._on_lib_press, add="+")
        self.file_tree.bind("<B1-Motion>", self._on_lib_drag)
        self.file_tree.bind("<ButtonRelease-1>", self._on_lib_release)

        # Una sola fila: botones | tiempo - barra - tiempo | Abrir carpeta.
        # Asi esta tarjeta mide lo mismo que la fila de la semilla y no queda hueco a la izquierda.
        self.seek_var = tk.DoubleVar(value=0.0)
        self.waveform = Waveform(player_box, self)
        self.waveform.pack(fill=tk.X, pady=(0, 4))
        timeline = ttk.Frame(player_box, style="Card.TFrame")
        timeline.pack(fill=tk.X, pady=(0, 6))
        player_row = ttk.Frame(player_box, style="Card.TFrame")
        player_row.pack(fill=tk.X)
        # Un solo boton: «Reproducir» y, mientras suena, «Detener» en rojo (ver _sync_play_btn).
        self.play_btn = self._ui(
            ttk.Button(player_row, style="Accent.TButton", width=11, command=self._toggle_play_stop),
            tip="Reproduce o detiene el audio seleccionado. Atajo: barra espaciadora.",
        )
        self.play_btn.pack(side=tk.LEFT, padx=(0, 6))
        self._sync_play_btn()
        # Lo de la derecha se empaqueta antes que la barra: si falta sitio, se encoge la barra.
        self._ui(
            ttk.Button(player_row, style="Ghost.TButton", command=self._open_out_dir),
            "Abrir carpeta",
            "Abre la carpeta de salida en el Explorador.",
        ).pack(side=tk.RIGHT, padx=(12, 0))
        self.save_btn = self._ui(
            ttk.Button(player_row, style="Ghost.TButton", width=10, command=self._save_selected_audio),
            "Guardar",
            "Copia el audio seleccionado a la carpeta de guardados.",
        )
        self.save_btn.pack(side=tk.RIGHT, padx=(12, 0))
        self.time_tot_label = ttk.Label(timeline, text="00:00", style="Muted.TLabel", width=6, anchor=tk.E)
        self.time_tot_label.pack(side=tk.RIGHT)
        self._tip(self.time_tot_label, "Duración total del audio.")
        self.time_cur_label = ttk.Label(timeline, text="00:00", style="Muted.TLabel", width=6)
        self.time_cur_label.pack(side=tk.LEFT)
        self._tip(self.time_cur_label, "Posición actual de la reproducción.")

        self.seek_scale = ttk.Scale(
            timeline,
            from_=0.0,
            to=100.0,
            orient=tk.HORIZONTAL,
            variable=self.seek_var,
            command=self._on_seek_drag,
        )
        self.seek_scale.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=8)
        self.seek_scale.bind("<ButtonPress-1>", self._on_seek_press)
        self.seek_scale.bind("<ButtonRelease-1>", self._on_seek_release)
        self._tip(
            self.seek_scale,
            "Barra de reproducción: haz clic o arrastra para saltar a otro punto. Flechas ← y →: ±5 s.",
        )

        self._update_word_count()
        self._sync_model_ui()
        self.text_area.focus_set()

    # ------------------------------------------------------------------
    # Panel de opciones avanzadas (pestanas compactas)
    # ------------------------------------------------------------------

    def _sync_drawers(self) -> None:
        self.log_card.pack_forget()
        self.settings_window.title("Voice AI  ·  " + tr("Opciones avanzadas"))

        if self.show_log_var.get():
            self.log_card.pack(side=tk.BOTTOM, fill=tk.X, pady=(12, 0), before=self.workspace)
            self.log_btn.configure(text=tr("Ocultar consola"))
        else:
            self.log_btn.configure(text=tr("Consola"))

        if self.show_advanced_var.get():
            self._show_settings()
            self.adv_btn.configure(text=tr("Ocultar opciones"))
        else:
            self._hide_settings()
            self.adv_btn.configure(text=tr("Opciones avanzadas"))

    def _show_settings(self):
        if not self.modals.is_open(self.settings_window):
            self.update_idletasks()
            width = min(980, max(760, self.winfo_width() - 34))
            height = min(560, max(430, self.winfo_height() - 40))
            self.modals.show(self.settings_window, focus=self.notebook, size=(width, height))
            self._refresh_backend_preview()

    def _hide_settings(self):
        self.modals.close(self.settings_window, destroy=False)

    def _toggle_advanced(self) -> None:
        if self._pd:
            self._pd["win"].lift()
            return
        self.show_advanced_var.set(not self.show_advanced_var.get())
        self._sync_drawers()

    def _toggle_log(self) -> None:
        self.show_log_var.set(not self.show_log_var.get())
        self._sync_drawers()

    def _editor_changed(self, _event):
        if self.text_area.edit_modified():
            self.text_area.edit_modified(False)
            self._update_word_count()

    def _update_format(self, *_):
        from voice_ai.models import MODEL_PROFILES

        profile = MODEL_PROFILES[self._current_profile_key()]
        rate = profile.get("rate", 24000)
        rate_text = f"    /    {rate / 1000:g} kHz" if rate else ""
        from voice_ai.model_profiles import CPU_FAMILIES

        backend = self.backend_var.get()
        if profile["family"] in CPU_FAMILIES:
            backend = "cpu"
        elif backend == "auto" and self.compute_route:
            backend = f"{self.compute_route.device.backend} · Auto"
        backend = backend.upper()
        self.format_label.configure(text=f"{backend}{rate_text}    /    {self.out_format_var.get().upper()}")
        usable = (profile["voice_ref"] and not self._designing(profile)) or profile.get("vc")
        self.quick_voice.configure(state="readonly" if usable else "disabled")
        if not self.model_file_var.get():
            self.model_browser.pack(side=tk.LEFT, after=self.model_combo, padx=(8, 0))
        else:
            self.model_browser.pack_forget()

    def _resize_model_picker(self, _event):
        if name := self.model_file_var.get():
            label = self._picker_label(name)
            if self.model_display_var.get() != label:
                self.model_display_var.set(label)

    def _designing(self, profile):
        return bool(profile.get("adaptive_design") and self.design_mode_var.get())

    def _toggle_voice_mode(self, _event=None):
        self.design_mode_var.set(not self.design_mode_var.get())
        self._sync_model_ui()
        return "break"

    def _draw_voice_mode(self):
        switch = self.mode_switch
        colors = self._t()
        design = self.design_mode_var.get()
        font = tkfont.nametofont("TkDefaultFont")
        names = (tr("Modo clonación"), tr("Modo diseño de voz"))
        width = max(map(font.measure, names)) + 24
        switch.configure(width=width)
        switch.delete("all")
        track = colors["accent"] if design else colors["good"]
        for x in (1, width - 15):
            for y in (1, 19):
                switch.create_oval(x, y, x + 14, y + 14, fill=track, outline="")
        switch.create_rectangle(8, 1, width - 8, 33, fill=track, outline="")
        switch.create_rectangle(1, 8, width - 1, 26, fill=track, outline="")
        switch.create_text(width // 2, 17, text=names[int(design)], fill=colors["bg"], font=font)
        if switch.focus_get() == switch:
            switch.create_line(10, 29, width - 10, 29, fill=colors["bg"])

    SEED_MODES = ("fixed", "increment", "randomize")

    def _choose_seed_mode(self, _event=None):
        self.post_mode_var.set(self.SEED_MODES[self.seed_mode_combo.current()])
        self._sync_seed_state()

    def _sync_seed_state(self) -> None:
        mode = self.post_mode_var.get()
        self.fixed_seed_var.set(mode == "fixed")
        self.seed_mode_combo.configure(values=[tr("Fija"), tr("Incrementar"), tr("Aleatoria")])
        self.seed_mode_combo.current(self.SEED_MODES.index(mode))
        self.seed_entry.configure(state=tk.DISABLED if mode == "randomize" else tk.NORMAL)

    def _advance_seed(self, job):
        cfg = job["cfg"]
        if self.post_mode_var.get() == cfg["post_mode"] and (
            cfg["post_mode"] == "randomize" or self.seed_var.get() == str(job["seeds"][0])
        ):
            self.seed_var.set(str(job["final_seed"]))

    def _update_word_count(self) -> None:
        text = self.text_area.get("1.0", tk.END)
        count = len(text.split())
        if text.strip():
            self.editor_hint.place_forget()
        else:
            self.editor_hint.place(x=16, y=14)
        label = tr("{n} palabra" if count == 1 else "{n} palabras", n=count)
        self.words_label.configure(text=label + self._mark_chunks(text))

    def _mark_chunks(self, text: str) -> str:
        """Colorea en el editor un bloque si y otro no. Devuelve el resumen para la etiqueta."""
        self.text_area.tag_remove("chunk", "1.0", tk.END)
        if not self.longform_chunking_var.get():
            return ""
        try:
            limit = int(self.words_per_chunk_var.get().strip())
        except ValueError:
            return ""
        if limit < 5:
            return ""
        spans, mid = chunk_spans(text, limit, bool(self.tag_chunk_var.get()))
        for start, end in spans[::2]:
            self.text_area.tag_add("chunk", f"1.0+{start}c", f"1.0+{end}c")
        if not spans:
            return ""
        summary = " · " + tr("Bloques: {n}", n=len(spans))
        if mid:
            summary += " · " + tr("Cortes a media frase: {n}", n=mid)
        return summary

    def _on_ctrl_enter(self, _event=None) -> str:
        self._start_generation()
        return "break"

    def _sync_gen_buttons(self) -> None:
        if "queue_btn" not in self.__dict__:
            return
        self.gen_btn.configure(
            text=tr("Detener" if self.is_running else "Generar"),
            style="Danger.TButton" if self.is_running else "Accent.TButton",
            state=tk.NORMAL,
        )
        self.queue_btn.configure(text=tr("Agregar a la cola"))
        count = f" ({len(self.job_queue)})" if self.job_queue else ""
        self.view_queue_btn.configure(
            text=tr("Ver cola") + count, state=tk.NORMAL if self.job_queue else tk.DISABLED
        )
        self._qd_sync()
