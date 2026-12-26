import re
import time
import tkinter as tk
from pathlib import Path

from voice_ai.audio_processing import wav_duration_seconds
from voice_ai.config import SAMPLING_TAGS
from voice_ai.metadata import read_wav_info, same_folder, save_copy
from voice_ai.optional import DND_FILES, TkinterDnD
from voice_ai.profile_audio import source_identity
from voice_ai.text import format_duration, format_gen_time, format_mmss
from voice_ai.translations import tr
from voice_ai.ui.theme import LIB_COLUMNS, LIB_TITLES


def owned_output(path: Path, folder: Path, info: dict) -> bool:
    """Only remove exports registered by this copy that have not been replaced."""
    try:
        stat = path.stat()
        return (
            not path.is_symlink()
            and path.parent.resolve() == folder.resolve()
            and info.get("voice_ai_file") == [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns]
        )
    except OSError:
        return False


class LibraryMixin:
    def _refresh_library(self) -> None:
        self._refresh_pending_jobs()
        self._update_lib_headings()  # tambien cambia el idioma de los titulos
        out_dir = Path(self.out_dir_var.get())
        index = self._selected_index()
        keep = self.generated_files[index] if index is not None else None
        self.file_tree.delete(*self.file_tree.get_children())
        self.generated_files.clear()
        if not out_dir.exists():
            self._library_selected()
            return

        files = sorted(out_dir.glob("*.wav"), key=lambda p: p.stat().st_mtime, reverse=True)
        rows: list[tuple[Path, tuple]] = []
        for f in files:
            if f.name.startswith("_"):
                continue
            key = str(f.resolve())
            tags = read_wav_info(f) if (key not in self.audio_info or key not in self.audio_previews) else {}
            info = self.audio_info.get(key) or tags
            label = self.audio_previews.get(key) or tags.get("title") or f.stem
            seconds = wav_duration_seconds(f)
            clock = format_duration(seconds) if seconds is not None else "--:--"
            try:  # fecha y hora de generacion (la de creacion del WAV)
                made = time.strftime("%d/%m/%Y %H:%M", time.localtime(f.stat().st_mtime))
            except (OSError, ValueError):
                made = "--/--/---- --:--"
            took = info.get("seconds") or None
            seed = str(info.get("seed") or "")
            rows.append((f, (made, clock, format_gen_time(took) if took else "—", seed or "—", label)))

        for i, (path, values) in enumerate(rows):
            self.generated_files.append(path)
            self.file_tree.insert("", tk.END, iid=str(i), values=values)
            if keep is not None and path == keep:
                self.file_tree.selection_set(str(i))
                self.file_tree.focus(str(i))
                self.file_tree.see(str(i))
        if rows and not self.file_tree.selection():
            self.file_tree.selection_set("0")
        self._library_selected()

    def _library_selected(self, _event=None):
        self._stripe_rows()
        self.library_count.configure(text=str(len(self.generated_files)))
        if not self.generated_files:
            self.empty_state.place(relx=0.5, rely=0.52, anchor="center")
        else:
            self.empty_state.place_forget()
        index = self._selected_index()
        path = self.generated_files[index] if index is not None else None
        if self.waveform.path != path:
            if self.player_source_wav and self.player_source_wav != path:
                self._stop_playback(reset_pos=True)
                self.player_source_wav = None
            self.player_duration = (wav_duration_seconds(path) or 0) if path else 0
            self.seek_scale.configure(to=max(0.01, self.player_duration))
            self.seek_var.set(0.0)
            self.time_cur_label.configure(text="00:00")
            self.time_tot_label.configure(text=format_mmss(self.player_duration))
        self.waveform.select(path)

    # ---- columnas y colores de la lista
    def _selected_index(self) -> int | None:
        """Posicion en generated_files del audio elegido (no es su posicion en pantalla)."""
        sel = self.file_tree.selection()
        if not sel or int(sel[0]) >= len(self.generated_files):
            return None
        return int(sel[0])

    def _stripe_rows(self) -> None:
        """Alterna el color de las filas segun la posicion en que se ven."""
        selected = set(self.file_tree.selection())
        for i, row in enumerate(self.file_tree.get_children()):
            # la fila elegida va sin etiqueta para que se vea el color de seleccion
            tags = () if row in selected else ("odd" if i % 2 else "even",)
            self.file_tree.item(row, tags=tags)

    def _update_lib_headings(self) -> None:
        for c in LIB_COLUMNS:
            self.file_tree.heading(c, text=tr(LIB_TITLES[c]))

    def _lib_column_at(self, x: int) -> str | None:
        shown = self.file_tree.identify_column(x)  # "#1", "#2"... segun lo que se ve
        if not shown:
            return None
        index = int(shown[1:]) - 1
        cols = list(self.file_tree.cget("displaycolumns"))
        return str(cols[index]) if 0 <= index < len(cols) else None

    def _on_tree_double_click(self, event) -> None:
        if self.file_tree.identify_row(event.y):  # no reproducir al pulsar en la cabecera
            self._play_selected()

    def _on_lib_press(self, event) -> None:
        self._drag = None
        if event.num == 3:
            self._on_lib_menu(event)
            return
        if event.num != 1:
            return
        self.file_tree.focus_set()  # asi la barra espaciadora reproduce/detiene
        if self.file_tree.identify_region(event.x, event.y) == "heading":
            self._drag = self._lib_column_at(event.x)

    def _on_lib_drag(self, _event) -> None:
        if self._drag:
            self.file_tree.configure(cursor="sb_h_double_arrow")

    def _on_lib_release(self, event) -> None:
        col, self._drag = self._drag, None
        self.file_tree.configure(cursor="")
        if not col:
            return
        target = self._lib_column_at(event.x)
        if target is None or target == col:
            return
        cols = [str(c) for c in self.file_tree.cget("displaycolumns")]
        where = cols.index(target)  # soltar sobre otra columna: moverla alli
        cols.remove(col)
        cols.insert(where, col)
        self.file_tree.configure(displaycolumns=cols)
        self.lib_columns_var.set(",".join(cols))

    def _on_lib_menu(self, event) -> None:
        row = self.file_tree.identify_row(event.y)
        if not row:
            return
        self.file_tree.selection_set(row)
        t = self._t()
        menu = tk.Menu(
            self,
            tearoff=False,
            bg=t["input"],
            fg=t["fg"],
            activebackground=t["select"],
            activeforeground=t["fg"],
        )
        menu.add_command(label=tr("Usar texto"), command=self._use_audio_text)
        menu.add_command(label=tr("Usar semilla"), command=self._use_audio_seed)
        source = self.generated_files[int(row)]
        instructions = read_wav_info(source).get("instructions")
        menu.add_command(
            label=tr("Usar instrucciones"),
            state="normal" if instructions else "disabled",
            command=lambda: self._use_instructions(instructions),
        )
        menu.add_separator()
        menu.add_command(label=tr("Crear perfil"), command=lambda: self._create_profile_from_audio(source))
        menu.tk_popup(event.x_root, event.y_root)

    def _create_profile_from_audio(self, source: Path) -> None:
        if self._pd:
            return
        try:
            identity = source_identity(source)
            text, _ = self._audio_data(source, identity=identity)
        except OSError as exc:
            self.modals.showerror(tr("Error"), str(exc))
            return
        if not text or not text.strip():
            self.modals.showinfo(
                tr("Audios"),
                tr(
                    "Este audio no tiene texto guardado. Puedes crear el perfil desde Perfiles y escribir la transcripción."
                ),
            )
            return
        self._open_library_profile_dialog(source, text, identity)

    def _audio_data(self, path: Path, *, identity=None) -> tuple[str | None, int | None]:
        """Texto y semilla con los que se creo el audio (None en lo que no se sepa)."""
        with self.meta_lock:
            info = dict(self.audio_info.get(str(path.resolve())) or {})
        if identity is not None and "voice_ai_file" in info and info["voice_ai_file"] != list(identity):
            info = {}
        if not info.get("text") or not info.get("seed"):
            tags = read_wav_info(path)
            info = {**tags, **{key: value for key, value in info.items() if value or value == 0}}
        number = re.match(r"\d+", str(info.get("seed") or ""))  # puede terminar en "+"
        return info.get("text") or None, int(number.group()) if number else None

    def _set_seed(self, seed: int) -> None:
        self.seed_var.set(str(seed))
        self.post_mode_var.set("fixed")
        self._sync_seed_state()

    def _use_instructions(self, instructions):
        if not instructions:
            return
        from voice_ai.models import MODEL_PROFILES

        if (
            MODEL_PROFILES[self._current_profile_key()].get("adaptive_design")
            and not self.design_mode_var.get()
        ):
            self._toggle_voice_mode()
        self.instr_area.replace("1.0", "end", instructions)
        self._sync_instr_var()

    def _use_audio_seed(self) -> None:
        index = self._selected_index()
        if index is None:
            return
        seed = self._audio_data(self.generated_files[index])[1]
        if seed is None:
            self.modals.showinfo(tr("Audios"), tr("Este audio no tiene guardada la semilla."))
            return
        self._set_seed(seed)

    def _use_audio_text(self) -> None:
        index = self._selected_index()
        if index is None:
            self.modals.showinfo(tr("Audios"), tr("Selecciona un audio primero."))
            return
        text = self._audio_data(self.generated_files[index])[0]
        if text is None:
            self.modals.showinfo(tr("Audios"), tr("Este audio no tiene guardado el texto."))
            return
        self._set_script(text)

    def _set_script(self, text: str) -> None:
        self.text_area.edit_separator()
        self.text_area.replace("1.0", tk.END, text)  # Ctrl+Z recupera lo anterior
        self._update_word_count()

    # ---- Arrastrar un WAV a la ventana
    def _enable_file_drop(self) -> None:
        if TkinterDnD is None:
            self._append_log(
                tr(
                    "Para arrastrar archivos WAV a la ventana instala 'tkinterdnd2' (pip install tkinterdnd2)."
                )
            )
            return
        try:
            TkinterDnD._require(self)
            self.drop_target_register(DND_FILES)
            self.dnd_bind("<<Drop>>", self._on_file_drop)
        except (RuntimeError, tk.TclError) as exc:
            self._append_log(tr("No se pudo activar el arrastre de archivos ({exc}).", exc=exc))

    def _on_file_drop(self, event):
        if self.modals.active is not self:
            return "refuse_drop"
        wavs = [Path(p) for p in self.tk.splitlist(event.data) if p.lower().endswith(".wav")]
        if not wavs:
            self._append_log(tr("Suelta un archivo .wav para cargar sus datos."))
        else:
            if len(wavs) > 1:
                self._append_log(tr("Se cargó solo el primero de los {n} archivos.", n=len(wavs)))
            self._load_wav_settings(wavs[0])
        return event.action

    def _load_wav_settings(self, path: Path) -> None:
        """Pone el texto, la semilla, temperature, top_p y top_k guardados en el WAV; lo que falte no se toca."""
        with self.meta_lock:
            known = dict(self.audio_info.get(str(path.resolve())) or {})
        info = {**read_wav_info(path), **known}
        loaded: list[str] = []
        missing: list[str] = []

        if info.get("text"):
            self._set_script(info["text"])
            loaded.append(tr("texto"))
        else:
            missing.append(tr("texto"))

        if info.get("instructions"):
            self.instr_area.delete("1.0", tk.END)
            self.instr_area.insert("1.0", info["instructions"])
            self._sync_instr_var()
            loaded.append(tr("Instrucciones de voz"))

        seed = str(info.get("seed") or "")
        number = re.match(r"\d+", seed)
        if number:
            self._set_seed(int(number.group()))
            loaded.append(tr("semilla"))
            if seed.endswith("+"):
                self._append_log(tr("La semilla cambiaba entre bloques: se puso la primera."))
        else:
            missing.append(tr("semilla"))

        for _label, key in SAMPLING_TAGS:
            if info.get(key):
                getattr(self, f"{key}_var").set(str(info[key]))
                loaded.append(key)
            else:
                missing.append(key)

        if loaded:
            self._append_log(tr("Cargado de {name}: {list}", name=path.name, list=", ".join(loaded)))
        if missing:
            self._append_log(tr("No se detectó en {name}: {list}", name=path.name, list=", ".join(missing)))

    def _browse_saved_dir(self) -> None:
        path = self.modals.askdirectory()
        if path:
            self.saved_dir_var.set(path)

    def _saved_is_output(self) -> bool:
        saved = self.saved_dir_var.get().strip()
        return bool(saved) and same_folder(saved, self.out_dir_var.get().strip() or ".")

    def _save_selected_audio(self) -> None:
        index = self._selected_index()
        if index is None:
            self.modals.showinfo(tr("Audios"), tr("Selecciona un archivo para guardar."))
            return
        folder = self.saved_dir_var.get().strip()
        if not folder or self._saved_is_output():
            self.modals.showerror(
                tr("Error"),
                tr("Elige una carpeta de guardados distinta de la de salida (Opciones avanzadas)."),
            )
            return
        wav_path = self.generated_files[index]
        try:
            save_copy(wav_path, Path(folder))
        except OSError as exc:
            self.modals.showerror(
                tr("Error"), tr("No se pudo guardar {name}:\n{exc}", name=wav_path.name, exc=exc)
            )
            return
        self.save_btn.configure(text=tr("Guardado ✓"))
        self.after(1500, lambda: self.save_btn.configure(text=tr("Guardar")))

    def _delete_selected_audio(self) -> None:
        index = self._selected_index()
        if index is None:
            self.modals.showinfo(tr("Audios"), tr("Selecciona un archivo para borrar."))
            return
        wav_path = self.generated_files[index]
        if not self.modals.askyesno(tr("Confirmar borrado"), tr("Borrar '{name}'?", name=wav_path.name)):
            return
        if self.player_source_wav == wav_path:
            self._stop_playback(reset_pos=True)
            self.player_source_wav = None
            self.player_decoded_wav = None
        try:
            if wav_path.exists():
                wav_path.unlink()
        except Exception as exc:
            self.modals.showerror(
                tr("Error"), tr("No se pudo borrar {name}:\n{exc}", name=wav_path.name, exc=exc)
            )
            return
        self._remove_audio_previews([wav_path])
        self._refresh_library()

    def _delete_all_audios(self) -> None:
        if not self.generated_files:
            return
        out_dir = Path(self.out_dir_var.get())

        def owned(p):
            return owned_output(p, out_dir, self.audio_info.get(str(p.resolve()), {}))

        targets = [p for p in self.generated_files if owned(p)]
        total = len(targets)
        if not total:
            self.modals.showinfo("Voice AI", tr("No hay exportaciones propias para borrar."))
            return
        if self._saved_is_output():
            self.modals.showerror(
                tr("Error"),
                tr("Elige una carpeta de guardados distinta de la de salida (Opciones avanzadas)."),
            )
            return
        if not self.modals.askyesno(
            tr("Confirmar borrado"),
            tr("Borrar los {total} archivos generados en:\n{out_dir}?", total=total, out_dir=out_dir),
        ):
            return
        self._stop_playback(reset_pos=True)
        self.player_source_wav = None
        self.player_decoded_wav = None

        errors: list[str] = []
        deleted_paths: list[Path] = []
        for wav_path in targets:
            if not owned(wav_path):
                continue
            try:
                if wav_path.exists():
                    wav_path.unlink()
                deleted_paths.append(wav_path)
            except Exception as exc:
                errors.append(f"{wav_path.name}: {exc}")

        self._remove_audio_previews(deleted_paths)
        self._refresh_library()
        if errors:
            self.modals.showerror(tr("Borrado incompleto"), "\n".join(errors))
