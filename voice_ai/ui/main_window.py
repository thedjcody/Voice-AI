import atexit
import logging
import os
import queue
import shutil
import threading
import tkinter as tk
from pathlib import Path

from voice_ai.audio_engine import AudioEngine
from voice_ai.config import DATA, DEFAULT_OUT_DIR, DEFAULTS
from voice_ai.desktop import register_app_id, set_window_icons
from voice_ai.download_queue import DownloadQueue
from voice_ai.generation import GenerationMixin
from voice_ai.jobs import JobsMixin
from voice_ai.models import VC_DEFAULTS, VEVO_DEFAULTS, VOX_DEFAULTS
from voice_ai.optional import DND_BASES, np, sd
from voice_ai.preferences import PreferencesMixin
from voice_ai.queue_manager import QueueMixin
from voice_ai.server import AudioServer
from voice_ai.translations import set_ui_language, tr
from voice_ai.ui.dialogs import DialogMixin
from voice_ai.ui.layout import LayoutMixin
from voice_ai.ui.library import LibraryMixin
from voice_ai.ui.modals import ModalManager
from voice_ai.ui.model_manager import ModelManagerMixin
from voice_ai.ui.player import PlayerMixin
from voice_ai.ui.profiles import ProfilesMixin
from voice_ai.ui.settings import SettingsMixin
from voice_ai.ui.status import StatusMixin
from voice_ai.ui.theme import ThemeMixin


class VoiceAIApp(
    LayoutMixin,
    ModelManagerMixin,
    ThemeMixin,
    SettingsMixin,
    ProfilesMixin,
    LibraryMixin,
    PlayerMixin,
    DialogMixin,
    StatusMixin,
    PreferencesMixin,
    QueueMixin,
    JobsMixin,
    GenerationMixin,
    tk.Tk,
    *DND_BASES,
):
    def __init__(self) -> None:
        register_app_id()
        super().__init__()
        self.title("Voice AI")
        set_window_icons(self)
        self.geometry("1180x700")
        self.minsize(1040, 620)
        self._initial_random_seed = True

        self.modals = ModalManager(self)
        self.ui_lang_var = tk.StringVar(value=DEFAULTS["ui_language"])  # es / en / pt
        self.ui_lang_display_var = tk.StringVar()  # nombre del idioma tal como se ve en la lista
        self.voice_lang_display_var = tk.StringVar()
        self.show_advanced_var = tk.BooleanVar(value=DEFAULTS["show_advanced"])
        self.show_log_var = tk.BooleanVar(value=DEFAULTS["show_log"])
        self.verbose_log_var = tk.BooleanVar(value=DEFAULTS["verbose_log"])
        self.moe_disk_var = tk.BooleanVar(value=DEFAULTS["moe_disk_experts"])
        self.cleanup_temp_var = tk.BooleanVar(value=DEFAULTS["cleanup_temp"])
        self.notify_sound_path_var = tk.StringVar(value=DEFAULTS["notify_sound_path"])
        self.notify_sound_choice_var = tk.StringVar(value="")

        self.server_exe_var = tk.StringVar(value=DEFAULTS["server_exe"])
        self.model_var = tk.StringVar(value=DEFAULTS["model"])  # carpeta de modelos
        self.model_file_var = tk.StringVar(value=DEFAULTS["model_file"])  # archivo .gguf elegido
        self.model_display_var = tk.StringVar(value="")  # nombre corto que se ve en la lista
        self.voice_instr_var = tk.StringVar(value=DEFAULTS["voice_instructions"])
        self.design_mode_var = tk.BooleanVar(value=DEFAULTS["design_mode"])
        self.voice_lang_var = tk.StringVar(value=DEFAULTS["voice_language"])
        self.vc_qwen_var = tk.StringVar(value=DEFAULTS["vc_qwen"])
        self.vc_route_var = tk.StringVar(value=DEFAULTS["vc_route"])
        self.vc_vars = {k: tk.StringVar(value=v) for k, v in VC_DEFAULTS.items()}
        self.vevo_vars = {k: tk.StringVar(value=v) for k, v in VEVO_DEFAULTS.items()}
        self.vox_vars = {k: tk.StringVar(value=v) for k, v in VOX_DEFAULTS.items()}
        self.voice_ref_var = tk.StringVar(value=DEFAULTS["voice_ref"])
        self.reference_text_var = tk.StringVar(value=DEFAULTS["reference_text"])
        self.voice_profiles: list[dict] = []  # {"name", "text", "path"}
        self.voice_profile_var = tk.StringVar(value=DEFAULTS["voice_profile"])
        self._pd: dict = {}  # ventana de crear/editar perfil (vacio si esta cerrada)
        self._preview_btn = None  # boton «Escuchar» que esta sonando
        self._preview_timer: str | None = None
        self.out_dir_var = tk.StringVar(value=DEFAULTS["out_dir"])
        self.saved_dir_var = tk.StringVar(value=DEFAULTS["saved_dir"])
        self.ffmpeg_var = tk.StringVar(value=DEFAULTS["ffmpeg"])
        self.server_port_var = tk.StringVar(value=DEFAULTS["server_port"])

        self.backend_var = tk.StringVar(value=DEFAULTS["backend"])
        self.device_var = tk.StringVar(value=DEFAULTS["device"])
        self.threads_var = tk.StringVar(value=DEFAULTS["threads"])
        self.out_format_var = tk.StringVar(value=DEFAULTS["out_format"])
        self.peak_policy_var = tk.StringVar(value=DEFAULTS["peak_policy"])
        self.ceiling_dbfs_var = tk.StringVar(value=DEFAULTS["ceiling_dbfs"])
        self.ref_prefill_var = tk.StringVar(value=DEFAULTS["ref_prefill"])

        self.max_tokens_var = tk.StringVar(value=DEFAULTS["max_tokens"])
        self.temperature_var = tk.StringVar(value=DEFAULTS["temperature"])
        self.top_p_var = tk.StringVar(value=DEFAULTS["top_p"])
        self.top_k_var = tk.StringVar(value=DEFAULTS["top_k"])
        self.rep_penalty_var = tk.StringVar(value=DEFAULTS["rep_penalty"])

        self.fixed_seed_var = tk.BooleanVar(value=DEFAULTS["fixed_seed"])
        self.seed_var = tk.StringVar(value=DEFAULTS["seed"])
        self.post_mode_var = tk.StringVar(value=DEFAULTS["post_mode"])

        self.longform_chunking_var = tk.BooleanVar(value=DEFAULTS["longform_chunking"])
        self.test_count_var = tk.StringVar(value=DEFAULTS["test_count"])
        self._test_reserved: set[int] = set()  # semillas de prueba en cola o generadas en esta sesion
        self.words_per_chunk_var = tk.StringVar(value=DEFAULTS["words_per_chunk"])
        self.tag_chunk_var = tk.BooleanVar(value=DEFAULTS["tag_chunk"])
        self.pause_between_chunks_var = tk.StringVar(value=DEFAULTS["pause_between_chunks"])
        self.lib_columns_var = tk.StringVar(value=DEFAULTS["lib_columns"])
        self._drag: str | None = None  # columna que se esta arrastrando

        self.is_running = False
        self.cancel_event = threading.Event()
        self.generated_files: list[Path] = []
        self.audio_previews: dict[str, str] = {}
        self.audio_info: dict[
            str, dict
        ] = {}  # ruta del audio -> {"seconds": tiempo de generacion, "seed": semilla}
        self.media_sounds: dict[str, Path] = {}
        self.meta_lock = threading.RLock()
        self._saving_config = False
        self._save_after: str | None = None
        self._closing = False
        self._model_by_display: dict[str, str] = {}
        self._models_sig: tuple = ()
        self._gen_t0: float | None = None
        self.job_queue: list[dict] = []
        self._running_jobs: list[dict] = []
        self._repeat_accepted = ""  # texto repetido que ya se acepto al pegarlo
        self._gen_total = 0
        self._gen_part = 1
        self._timer_job: str | None = None
        self._last_time_info = None  # (segundos, textos) de la ultima generacion
        self.ui_queue: queue.Queue = queue.Queue()
        self.server = AudioServer(self._append_log)
        atexit.register(self.server.stop)
        self.server_wanted = False  # el usuario lo tiene encendido (o se esta encendiendo)
        self._server_epoch = 0  # cambia con cada encendido/apagado: descarta arranques viejos
        self._announced_server = None  # proceso cuyo arranque ya se aviso
        self._server_notice_until = 0.0  # hasta cuando se muestra «Servidor iniciado»
        self._waiting_server = False
        self._boot_signature = None
        self._restart_server = False
        self._next_server = None
        self._downloads_view = None
        self._queue_view = None
        self._last_download = None
        self.download_queue = DownloadQueue(self._post, self._downloads_changed)
        self._batch_server_lost = False
        self._halt_queue = False
        self._syncing_sound_combo = False
        self.player_tmp_dir = DATA / f"player_{os.getpid()}"

        self.player_source_wav: Path | None = None
        self.player_decoded_wav: Path | None = None
        self.player_rate: int = 24000
        self.player_duration: float = 0.0
        self.player_position: float = 0.0
        self.player_playing: bool = False
        self.player_anchor_wall: float = 0.0
        self.player_anchor_pos: float = 0.0
        self.player_seeking: bool = False
        self.player_was_playing_before_seek: bool = False
        self.player_timer_id: str | None = None
        self.player_source_sig: tuple | None = None
        self.engine = AudioEngine() if (sd is not None and np is not None) else None

        # Generaciones a medias (reanudar) y trabajos en curso o en cola.
        self.pending_jobs: list[dict] = []
        self._active_job_dirs: set[str] = set()
        self._resume_btn_shown = False
        self._rd: dict = {}
        self._qd: dict = {}  # ventana de la cola (vacio si esta cerrada)
        self._i18n: list[tuple] = []  # (widget, opcion, texto en español): se retraducen al cambiar de idioma
        self._tabs: list[tuple] = []  # (pestana, titulo en español)

        self.compute_route = None
        self._load_or_init_config()
        set_ui_language(self.ui_lang_var.get())
        self._build_ui()
        self._refresh_models()
        self._load_windows_media_sounds()
        self._bind_autosave()
        for var in (self.server_exe_var, self.backend_var, self.device_var):
            var.trace_add("write", self._schedule_backend_preview)
        self.after_idle(self._refresh_backend_preview)
        for var in (self.words_per_chunk_var, self.tag_chunk_var, self.longform_chunking_var):
            var.trace_add("write", lambda *_: self._update_word_count())
        self._apply_theme()
        self._setup_player_controls()
        if self.cleanup_temp_var.get():  # restos de un cierre inesperado
            self._sweep_temp(Path(self.out_dir_var.get().strip() or DEFAULT_OUT_DIR))
        self._refresh_library()
        self._position_window()
        self._sync_drawers()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._enable_file_drop()
        self.after(40, self._poll_ui_queue)
        self.after(2000, self._poll_models)
        self._sync_server_btn()
        self.after(1000, self._poll_server)

    def _position_window(self) -> None:
        self.update_idletasks()
        self.state("zoomed")

    def _show_welcome(self):
        if not self._welcome_pending or self._closing:
            return
        if self.modals.active is not self:
            self.after(350, self._show_welcome)
            return
        self._welcome_pending = False
        self._save_config()
        self._intro(
            tr("Bienvenido a Voice AI"),
            tr(
                "Para empezar, descarga un modelo. Elige clonación para usar una grabación o diseño de voz para crear una voz a partir de una descripción."
            ),
            welcome=True,
        )

    def _show_design_hint(self):
        if self._design_hint_seen or self._closing:
            return
        if self.modals.active is not self:
            self.after(350, self._show_design_hint)
            return
        self._design_hint_seen = True
        self._save_config()
        self._refresh_library()
        self._intro(
            tr("¿Quieres guardar esta voz para clonarla?"),
            tr(
                "Haz clic derecho en el audio generado y elige «Crear perfil». Ponle un nombre y podrás usarlo en modo clonación."
            ),
        )

    def _intro(self, title, message, welcome=False):
        from tkinter import ttk

        win = tk.Toplevel(self)
        win.withdraw()
        win.title("Voice AI")
        win.resizable(False, False)
        panel = ttk.Frame(win, style="Card.TFrame", padding=(32, 26))
        panel.pack(fill="both", expand=True)
        tk.Label(panel, image=self.brand, bg=self._t()["card"]).pack()
        ttk.Label(panel, text=title, style="Section.TLabel", justify="center", wraplength=410).pack(
            pady=(14, 8)
        )
        ttk.Label(
            panel, text=message, style="Muted.TLabel", justify="center", wraplength=395, font=("Segoe UI", 11)
        ).pack()
        buttons = ttk.Frame(panel, style="Card.TFrame")
        buttons.pack(pady=(22, 0))

        def close(open_models=False):
            self.modals.close(win)
            if open_models:
                self._open_model_manager()

        if welcome:
            ttk.Button(buttons, text=tr("Cerrar"), style="Ghost.TButton", command=close).pack(
                side="left", padx=(0, 8)
            )
        primary = ttk.Button(
            buttons,
            text=tr("Descargar modelos") if welcome else "OK",
            command=lambda: close(welcome),
            style="Accent.TButton",
        )
        primary.pack(side="left")
        win.protocol("WM_DELETE_WINDOW", close)
        win.bind("<Escape>", lambda _: close())
        win.bind("<Return>", lambda _: close(welcome))
        self.modals.show(win, focus=primary)

    def report_callback_exception(self, exc_type, value, tb):
        logging.error("Error de interfaz", exc_info=(exc_type, value, tb))
        self._append_log(f"ERROR: {value}")

    def _post(self, fn) -> None:
        """Encola una accion para que la ejecute el hilo de la interfaz (seguro desde otros hilos)."""
        self.ui_queue.put(fn)

    def _poll_ui_queue(self) -> None:
        if self._closing:
            return
        while True:
            try:
                fn = self.ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception:
                logging.exception("Error de interfaz en %r", fn)
        self.after(40, self._poll_ui_queue)

    def _browse_out_dir(self) -> None:
        path = self.modals.askdirectory()
        if path:
            self.out_dir_var.set(path)
            self._refresh_library()

    def _clear_text(self) -> None:
        self.text_area.delete("1.0", tk.END)
        self._update_word_count()

    def _on_close(self) -> None:
        if self.is_running:
            if not self.modals.askyesno(
                tr("Generacion en curso"),
                tr(
                    "Hay un audio generandose{queue}. ¿Cancelar y salir?",
                    queue=tr(" y {n} en cola", n=len(self.job_queue)) if self.job_queue else "",
                ),
            ):
                return
            self.cancel_event.set()
        elif self.job_queue and not self.modals.askyesno(
            tr("Cola sin generar"),
            tr("Guardar {n} textos en Reanudar y salir?", n=len(self.job_queue)),
        ):
            return
        # Al cerrar, incluso una cola todavía sin lanzar queda recuperable.
        pending = [
            job for job in self.job_queue if not job.get("resumed") and not job["cfg"].get("test_seed_file")
        ]
        try:
            self._assign_job_seeds(pending)
            for job in pending:
                self._write_manifest(job)
        except OSError as exc:
            self.modals.showerror("Voice AI", str(exc))
            return
        self._closing = True
        self.download_queue.shutdown()
        self.monitor_stop.set()
        self.waveform.cancel.set()
        self.server_wanted = False
        self.server.stop()
        self._stop_playback(reset_pos=True)
        if self.engine is not None:
            self.engine.close()
        out_dir = Path(self.out_dir_var.get())
        if self.cleanup_temp_var.get():
            self._sweep_temp(out_dir)
        try:
            if self.player_tmp_dir.exists():
                shutil.rmtree(self.player_tmp_dir, ignore_errors=True)
        except Exception:
            pass
        if self._save_after is not None:
            try:
                self.after_cancel(self._save_after)
            except Exception:
                pass
            self._save_after = None
        self._save_config()
        self.destroy()
