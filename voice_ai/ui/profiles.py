import re
import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk

from voice_ai.audio_processing import (
    decode_audio_f32_mono,
    decode_wav_pcm16_mono_24k,
    playback_rate,
)
from voice_ai.config import DEFAULT_MEDIA, PROFILE_DIR
from voice_ai.metadata import read_wav_info, save_copy
from voice_ai.optional import winsound
from voice_ai.profile_audio import copy_profile_audio, source_identity, verify_profile_source
from voice_ai.translations import tr


class ProfilesMixin:
    def _init_voice_profiles(self, saved, *, migrate=False) -> None:
        """Añade los ejemplos una sola vez y repara sus copias sin sustituir voces propias."""
        profiles: list[dict] = []
        if isinstance(saved, list):
            seen: set[str] = set()
            for item in saved:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name") or "").strip()
                if name and name.casefold() not in seen:
                    seen.add(name.casefold())
                    profiles.append(
                        {
                            "name": name,
                            "text": str(item.get("text") or ""),
                            "path": str(item.get("path") or ""),
                        }
                    )
        else:
            path = self.voice_ref_var.get().strip()
            if path:
                name = re.split(r"[\\/]", path)[-1].rsplit(".", 1)[0] or "Voz"
                profiles.append({"name": name, "text": self.reference_text_var.get().strip(), "path": path})

        for name in ("Man", "Woman"):
            entry = next((item for item in profiles if item["name"].casefold() == name.casefold()), None)
            if entry is None and isinstance(saved, list) and not migrate:
                continue  # Borrado deliberado después de importar los perfiles de fábrica.
            wav = DEFAULT_MEDIA / f"{name}.wav"
            if entry is not None:
                current = Path(entry["path"])
                if current.is_file() and current != wav:
                    if not entry["text"].strip():
                        entry["text"] = read_wav_info(current).get("text", "")
                    continue
                if entry["path"] and current.name.casefold() != wav.name.casefold():
                    continue
            text = read_wav_info(wav).get("text")
            if not text:
                continue
            try:
                stored, _ = save_copy(wav, PROFILE_DIR)
            except OSError:
                stored = wav
            if entry is None:
                profiles.append({"name": name, "text": text, "path": str(stored)})
            else:
                entry.update(path=str(stored), text=text)
        self.voice_profiles = profiles
        chosen = self._find_profile(self.voice_profile_var.get())
        self._apply_voice_profile(chosen or (profiles[0] if profiles else None))

    def _find_profile(self, name: str) -> dict | None:
        return next((p for p in self.voice_profiles if p["name"] == name), None)

    def _apply_voice_profile(self, profile: dict | None) -> None:
        """Deja el perfil como voz activa: su WAV y su texto de referencia."""
        self.voice_profile_var.set(profile["name"] if profile else "")
        self.voice_ref_var.set(profile["path"] if profile else "")
        self.reference_text_var.set(profile["text"] if profile else "")

    def _build_profiles_window(self):
        win = tk.Toplevel(self, background=self._t()["card"])
        win.withdraw()
        win.minsize(620, 225)
        win.protocol("WM_DELETE_WINDOW", self._hide_profiles)
        win.bind("<Escape>", lambda _: self._hide_profiles())
        self.profiles_window = win

        card = ttk.Frame(win, padding=(24, 20), style="Card.TFrame")
        card.pack(fill=tk.BOTH, expand=True)
        header = ttk.Frame(card, style="Card.TFrame")
        header.pack(fill=tk.X, pady=(0, 18))
        self._ui(ttk.Label(header, style="Section.TLabel"), "Perfiles").pack(side=tk.LEFT)
        self._ui(ttk.Button(header, style="Ghost.TButton", command=self._hide_profiles), "Cerrar").pack(
            side=tk.RIGHT
        )
        fields = ttk.Frame(card, style="Card.TFrame")
        fields.pack(fill=tk.X)
        self._build_profiles_tab(fields)

    def _show_profiles(self):
        self.profiles_window.title("Voice AI · " + tr("Perfiles"))
        self.modals.show(self.profiles_window, focus=self.profile_combo, size=(760, 242))

    def _hide_profiles(self):
        if self.modals.active is self.profiles_window:
            self._stop_playback()
            self.modals.close(self.profiles_window, destroy=False)

    def _build_profiles_tab(self, tab: ttk.Frame) -> None:
        tab.columnconfigure(1, weight=1)
        tip = "Elige la voz que se va a clonar. El WAV y el texto de referencia cambian solos."
        self._ui(ttk.Label(tab, style="Muted.TLabel"), "Perfil", tip).grid(
            row=0, column=0, sticky=tk.W, pady=4, padx=(0, 8)
        )
        row = ttk.Frame(tab, style="Card.TFrame")
        row.grid(row=0, column=1, sticky=tk.EW, pady=4)
        self.profile_combo = self._combo(row, self.voice_profile_var, [], width=34)
        self.profile_combo.pack(side=tk.LEFT)
        self.profile_combo.bind("<<ComboboxSelected>>", self._on_profile_selected)
        self._tip(self.profile_combo, tip)

        self.profile_play_btn = ttk.Button(row, style="Ghost.TButton", width=10)
        self.profile_play_btn.configure(
            command=lambda: self._toggle_preview(self.profile_play_btn, self.voice_ref_var.get())
        )
        self.profile_play_btn.pack(side=tk.LEFT, padx=(8, 0))
        self._tip(self.profile_play_btn, "Escucha o detiene el WAV de referencia.")

        self._ui(
            ttk.Button(row, style="Accent.TButton", command=lambda: self._open_profile_dialog(False)),
            "Crear perfil",
            "Crea un perfil con su nombre, texto de referencia y WAV.",
        ).pack(side=tk.LEFT, padx=(16, 0))
        self.profile_edit_btn = self._ui(
            ttk.Button(row, style="Ghost.TButton", command=lambda: self._open_profile_dialog(True)),
            "Editar",
            "Corrige el nombre, el texto de referencia o la ruta del perfil elegido.",
        )
        self.profile_edit_btn.pack(side=tk.LEFT, padx=(6, 0))
        self.profile_del_btn = self._ui(
            ttk.Button(row, style="Danger.TButton", command=self._delete_profile),
            "Borrar",
            "Borra el perfil elegido. El archivo WAV no se toca.",
        )
        self.profile_del_btn.pack(side=tk.LEFT, padx=(6, 0))

        # Solo lectura: se corrigen con «Editar», para que siempre coincidan con el perfil.
        for r, label, var, field_tip in (
            (
                1,
                "Voz ref.",
                self.voice_ref_var,
                "Archivo WAV con la voz que se quiere clonar (voz de referencia).",
            ),
            (
                2,
                "Texto ref.",
                self.reference_text_var,
                "Texto que se dice en la voz de referencia. Ayuda a clonar mejor la voz; puede quedar vacío.",
            ),
        ):
            self._ui(ttk.Label(tab, style="Muted.TLabel"), label, field_tip).grid(
                row=r, column=0, sticky=tk.W, pady=4, padx=(0, 8)
            )
            entry = ttk.Entry(tab, textvariable=var, state="readonly")
            entry.grid(row=r, column=1, sticky=tk.EW, pady=4)
            entry.bind("<Button-3>", self._on_entry_menu)
            self._fast_entry_scroll(entry)
            self._tip(entry, field_tip)
        self._sync_profiles_ui()
        self._sync_preview_btns()

    def _sync_profiles_ui(self) -> None:
        self.profile_combo["values"] = [p["name"] for p in self.voice_profiles]
        if "quick_voice" in self.__dict__:
            self.quick_voice["values"] = self.profile_combo["values"]
        state = tk.NORMAL if self.voice_profiles else tk.DISABLED
        for button in (self.profile_play_btn, self.profile_edit_btn, self.profile_del_btn):
            button.configure(state=state)

    def _on_profile_selected(self, _event=None) -> None:
        profile = self._find_profile(self.voice_profile_var.get())
        if profile is None:
            return
        if self._preview_btn is not None:
            self._stop_playback()
        self._apply_voice_profile(profile)

    def _delete_profile(self) -> None:
        profile = self._find_profile(self.voice_profile_var.get())
        if profile is None or not self.modals.askyesno(
            tr("Borrar"),
            tr(
                "¿Eliminar el perfil «{name}» y su copia de audio si ningún otro perfil la usa?",
                name=profile["name"],
            ),
        ):
            return
        path = Path(profile["path"])
        managed = (
            path.is_file()
            and not path.is_symlink()
            and path.parent.resolve() == PROFILE_DIR.resolve()
            and path.suffix.lower() == ".wav"
            and not any(
                other is not profile and Path(other["path"]).resolve() == path.resolve()
                for other in self.voice_profiles
            )
        )
        if managed and self._voice_in_pending_jobs(path.resolve()):
            self.modals.showwarning(tr("Aviso"), tr("El audio está en uso."))
            return
        self._stop_playback()
        index = self.voice_profiles.index(profile)
        self.voice_profiles.remove(profile)
        rest = self.voice_profiles
        self._apply_voice_profile(rest[min(index, len(rest) - 1)] if rest else None)
        self._sync_profiles_ui()
        if not self._save_config():
            self.voice_profiles.insert(index, profile)
            self._apply_voice_profile(profile)
            self._sync_profiles_ui()
        elif managed:
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                self.modals.showerror(tr("Error"), str(exc))

    def _open_profile_dialog(self, edit: bool) -> None:
        profile = self._find_profile(self.voice_profile_var.get()) if edit else None
        if self._pd or (edit and profile is None):
            return
        self._stop_playback()
        t = self._t()
        title = tr("Editar perfil" if edit else "Crear perfil")
        win = tk.Toplevel(self.modals.active)
        win.withdraw()  # se muestra ya colocada en el centro
        win.title(title)
        win.configure(bg=t["bg"])
        card = ttk.Frame(win, style="Card.TFrame", padding=16)
        card.pack(fill=tk.BOTH, expand=True)
        card.columnconfigure(1, weight=1)
        card.rowconfigure(2, weight=1)
        ttk.Label(card, text=title, style="Section.TLabel").grid(
            row=0, column=0, columnspan=3, sticky=tk.W, pady=(0, 10)
        )
        for r, label in ((1, "Nombre"), (2, "Texto ref."), (3, "Voz ref.")):
            ttk.Label(card, text=tr(label), style="Muted.TLabel").grid(
                row=r, column=0, sticky=tk.NW, pady=6, padx=(0, 10)
            )

        name_var = tk.StringVar(value=profile["name"] if profile else "")
        path_var = tk.StringVar(value=profile["path"] if profile else "")
        name_entry = ttk.Entry(card, textvariable=name_var)
        name_entry.grid(row=1, column=1, columnspan=2, sticky=tk.EW, pady=4)

        wrap = tk.Frame(card, highlightthickness=0, bd=0, padx=1, pady=1, bg=t["border"])
        wrap.grid(row=2, column=1, columnspan=2, sticky=tk.NSEW, pady=4)
        area = tk.Text(
            wrap,
            height=5,
            width=1,
            wrap=tk.WORD,
            font=("Segoe UI", 10),
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            padx=10,
            pady=8,
            undo=True,
            bg=t["input"],
            fg=t["fg"],
            insertbackground=t["fg"],
            selectbackground=t["select"],
            selectforeground=t["fg"],
        )
        scroll = ttk.Scrollbar(wrap, orient=tk.VERTICAL, command=area.yview)
        area.configure(yscrollcommand=scroll.set)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        area.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        if profile:
            area.insert("1.0", profile["text"])
        area.edit_reset()

        path_entry = ttk.Entry(card, textvariable=path_var)
        path_entry.grid(row=3, column=1, sticky=tk.EW, pady=4, padx=(0, 6))
        for entry in (name_entry, path_entry):
            entry.bind("<Button-3>", self._on_entry_menu)
            entry.bind("<Return>", lambda _e: self._save_profile_dialog())

        def choose() -> None:
            path = self.modals.askopenfilename(filetypes=[(tr("WAV audio"), "*.wav")])
            if path:
                path_var.set(path)
                if not name_var.get().strip():
                    name_var.set(Path(path).stem)

        ttk.Button(card, text=tr("Elegir"), style="Ghost.TButton", width=9, command=choose).grid(
            row=3, column=2, pady=4
        )

        ttk.Label(
            card,
            text=tr("Al guardar, el WAV elegido se copia a profiles y se conserva el original."),
            style="Muted.TLabel",
            wraplength=560,
        ).grid(row=4, column=0, columnspan=3, sticky=tk.W, pady=(4, 0))

        bottom = ttk.Frame(card, style="Card.TFrame")
        bottom.grid(row=5, column=0, columnspan=3, sticky=tk.EW, pady=(14, 0))
        play = ttk.Button(bottom, style="Ghost.TButton", width=10)
        play.configure(command=lambda: self._toggle_preview(play, path_var.get()))
        play.pack(side=tk.LEFT)
        ttk.Button(
            bottom, text=tr("Cancelar"), style="Ghost.TButton", command=self._close_profile_dialog
        ).pack(side=tk.RIGHT)
        ttk.Button(
            bottom, text=tr("Guardar"), style="Accent.TButton", command=self._save_profile_dialog
        ).pack(side=tk.RIGHT, padx=(0, 6))

        self._pd = {
            "win": win,
            "profile": profile,
            "name": name_var,
            "path": path_var,
            "text": area,
            "play": play,
        }
        self._pd["initial"] = self._profile_dialog_values()
        path_var.trace_add(
            "write", lambda *_: self._stop_playback() if self._preview_btn is not None else None
        )
        self._sync_preview_btns()
        win.protocol("WM_DELETE_WINDOW", self._close_profile_dialog)
        win.bind("<Escape>", lambda _e: self._close_profile_dialog())

        win.minsize(640, 360)
        self.modals.show(win, focus=name_entry, size=(640, 360))

    def _open_library_profile_dialog(
        self, source: Path, text: str, identity: tuple[int, int, int, int]
    ) -> None:
        win = tk.Toplevel(self.modals.active)
        win.withdraw()
        win.title(tr("Crear perfil"))
        win.resizable(False, False)
        card = ttk.Frame(win, style="Card.TFrame", padding=20)
        card.pack(fill=tk.BOTH, expand=True)
        ttk.Label(card, text=tr("Crear perfil"), style="Section.TLabel").pack(anchor=tk.W)
        ttk.Label(
            card,
            text=tr("Se usará el texto guardado y el WAV se moverá de Audios a la carpeta profiles."),
            style="Muted.TLabel",
            wraplength=425,
        ).pack(anchor=tk.W, pady=(7, 12))
        ttk.Label(card, text=tr("Nombre"), style="Muted.TLabel").pack(anchor=tk.W)
        name = tk.StringVar(master=win)
        entry = ttk.Entry(card, textvariable=name)
        entry.pack(fill=tk.X, pady=(4, 12))
        actions = ttk.Frame(card, style="Card.TFrame")
        actions.pack(fill=tk.X)
        ttk.Button(
            actions, text=tr("Crear y mover"), style="Accent.TButton", command=self._save_profile_dialog
        ).pack(side=tk.RIGHT)
        ttk.Button(
            actions, text=tr("Cancelar"), style="Ghost.TButton", command=self._destroy_profile_dialog
        ).pack(side=tk.RIGHT, padx=(0, 8))
        self._pd = {
            "win": win,
            "profile": None,
            "name": name,
            "path": tk.StringVar(master=win, value=str(source)),
            "library_text": text.strip(),
            "move_identity": identity,
        }
        win.protocol("WM_DELETE_WINDOW", self._destroy_profile_dialog)
        win.bind("<Escape>", lambda _: self._destroy_profile_dialog())
        entry.bind("<Return>", lambda _: self._save_profile_dialog())
        self.modals.show(win, focus=entry, size=(510, 240))

    def _profile_dialog_values(self) -> tuple[str, str, str]:
        """Nombre, texto y ruta tal como se van a guardar."""
        pd = self._pd
        return (
            pd["name"].get().strip(),
            pd["library_text"] if "library_text" in pd else " ".join(pd["text"].get("1.0", "end-1c").split()),
            pd["path"].get().strip().strip('"'),  # «Copiar como ruta» de Windows pone comillas
        )

    def _save_profile_dialog(self) -> None:
        if not self._pd:
            return
        current = self._pd["profile"]
        name, text, path = self._profile_dialog_values()
        error = ""
        if not name:
            error = tr("Escribe el nombre del perfil.")
        elif any(p is not current and p["name"].casefold() == name.casefold() for p in self.voice_profiles):
            error = tr("Ya hay un perfil llamado «{name}».", name=name)
        elif not path.lower().endswith(".wav") or not Path(path).is_file():
            error = tr("Elige un archivo WAV que exista.")
        if error:
            self.modals.showwarning(
                tr("Aviso"),
                error,
            )
            return
        identity = self._pd.get("move_identity")
        selected = Path(path)
        source = selected.parent.resolve() / selected.name if identity is not None else selected.resolve()
        if identity is not None and self._voice_in_pending_jobs(source):
            self.modals.showwarning(
                tr("Aviso"),
                tr(
                    "Este WAV se usa como referencia en una generación pendiente. Termina ese trabajo antes de moverlo."
                ),
            )
            return
        target = None
        try:
            if current is None or Path(current["path"]).resolve() != source:
                target = copy_profile_audio(source, PROFILE_DIR, name, identity or source_identity(source))
        except OSError as exc:
            self.modals.showerror(tr("Error"), tr("No se pudo guardar el WAV del perfil: {error}", error=exc))
            return
        self._commit_profile(name, text, str(target) if target else path, current, target, source, identity)

    def _voice_in_pending_jobs(self, source: Path) -> bool:
        for job in (*self.job_queue, *self._running_jobs, *self.pending_jobs):
            reference = job.get("cfg", {}).get("voice_ref")
            if reference and Path(reference).resolve() == source:
                return True
        return False

    def _commit_profile(self, name, text, path, current, target, source, identity):
        previous_selection = self._find_profile(self.voice_profile_var.get())
        new = current is None
        current = {} if new else current
        previous_values = current.copy()
        if new:
            self.voice_profiles.append(current)
        relinked = []
        if identity is not None:
            for profile in self.voice_profiles:
                if profile is not current and profile["path"] and Path(profile["path"]).resolve() == source:
                    relinked.append((profile, profile["path"]))
                    profile["path"] = path
        current.update(name=name, text=text, path=path)
        self._apply_voice_profile(current)
        if not self._save_config():
            for profile, old_path in relinked:
                profile["path"] = old_path
            if new:
                self.voice_profiles.remove(current)
            else:
                current.update(previous_values)
            self._apply_voice_profile(previous_selection)
            if target:
                try:
                    target.unlink(missing_ok=True)
                except OSError as exc:
                    self._append_log(str(exc))
            self.modals.showerror(
                tr("Error"), tr("No se pudo guardar el perfil. El WAV original sigue disponible.")
            )
            return
        self._sync_profiles_ui()
        self._update_test_info()
        self._destroy_profile_dialog()
        if identity is not None:
            self._finish_profile_move(source, identity)

    def _finish_profile_move(self, source, identity):
        """Retira el original solo después de guardar correctamente el perfil."""
        if self.player_source_wav is not None and self.player_source_wav.resolve() == source:
            self.player_source_wav = self.player_source_sig = self.player_decoded_wav = None
        try:
            with self.meta_lock:
                verify_profile_source(source, identity)
                source.unlink()
                self._remove_audio_previews([source])
        except OSError as exc:
            self.modals.showwarning(
                tr("Aviso"),
                tr("Se creó el perfil, pero no se pudo retirar el WAV original: {error}", error=exc),
            )
            return
        self._refresh_library()

    def _close_profile_dialog(self) -> None:
        if not self._pd:
            return
        if self._profile_dialog_values() != self._pd["initial"] and not self.modals.askyesno(
            tr("Cerrar"),
            tr("Los cambios no se han guardado. ¿Cerrar de todos modos?"),
        ):
            return
        self._destroy_profile_dialog()

    def _destroy_profile_dialog(self) -> None:
        self._stop_playback()
        win = self._pd.get("win")
        self._pd = {}
        if win is not None:
            self.modals.close(win)

    # ---- Escuchar la voz de referencia ----
    def _sync_preview_btns(self) -> None:
        for button in (self.__dict__.get("profile_play_btn"), self._pd.get("play")):
            if button is None:
                continue
            playing = button is self._preview_btn
            button.configure(
                text=tr("Detener" if playing else "Escuchar"),
                style="Danger.TButton" if playing else "Ghost.TButton",
            )

    def _preview_reset(self) -> None:
        """Calla la voz de referencia, si esta sonando, y repone su boton."""
        if self._preview_btn is None:
            return
        self._preview_btn = None
        if self._preview_timer is not None:
            self.after_cancel(self._preview_timer)
            self._preview_timer = None
        if self.engine is not None:
            self.engine.pause()
        elif winsound is not None:
            winsound.PlaySound(None, winsound.SND_PURGE)
        self._sync_preview_btns()

    def _toggle_preview(self, button, raw_path: str) -> None:
        if self._preview_btn is button:
            self._stop_playback()
            return
        self._stop_playback()
        raw_path = raw_path.strip().strip('"')
        path = Path(raw_path)
        if not raw_path or not path.is_file():
            self.modals.showwarning(
                tr("Aviso"),
                tr("No se encontro el WAV de referencia:\n{path}", path=raw_path),
            )
            return
        # El reproductor de la lista tendra que volver a cargar su audio.
        self.player_source_wav = self.player_source_sig = self.player_decoded_wav = None
        self.time_tot_label.configure(text="00:00")
        ffmpeg_exe = self.ffmpeg_var.get().strip() or "ffmpeg"
        end = 0.0
        try:
            if self.engine is not None:
                self.engine.refresh_output()
                rate = playback_rate(path)
                data = decode_audio_f32_mono(ffmpeg_exe, path, rate)
                if data.size == 0:
                    raise RuntimeError(tr("El audio esta vacio."))
                self.engine.load(data, rate)
                self.engine.play(0.0)
            elif winsound is not None:
                self.player_tmp_dir.mkdir(parents=True, exist_ok=True)
                decoded = self.player_tmp_dir / "_preview.wav"
                _rate, duration = decode_wav_pcm16_mono_24k(ffmpeg_exe, path, decoded, playback_rate(path))
                winsound.PlaySound(str(decoded), winsound.SND_FILENAME | winsound.SND_ASYNC)
                end = time.perf_counter() + duration
            else:
                return
        except Exception as exc:
            self.modals.showerror(
                tr("Error de audio"),
                tr("No se pudo cargar el audio:\n{exc}", exc=exc),
            )
            return
        self._preview_btn = button
        self._sync_preview_btns()
        self._preview_tick(end)

    def _preview_tick(self, end: float) -> None:
        self._preview_timer = None
        if self._preview_btn is None:
            return
        if self.engine is not None:
            finished = self.engine.ended or not self.engine.playing
        else:
            finished = time.perf_counter() >= end
        if finished:
            self._preview_reset()
        else:
            self._preview_timer = self.after(100, self._preview_tick, end)
