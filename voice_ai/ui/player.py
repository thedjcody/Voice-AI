import os
import time
from pathlib import Path

from voice_ai.audio_processing import (
    decode_audio_f32_mono,
    decode_wav_pcm16_mono_24k,
    playback_rate,
    write_sliced_wav,
)
from voice_ai.config import DEFAULTS, NO_SOUND, WINDOWS_MEDIA_DIR
from voice_ai.optional import winsound
from voice_ai.text import format_mmss
from voice_ai.translations import tr


class PlayerMixin:
    def _load_windows_media_sounds(self) -> None:
        self.media_sounds.clear()
        names: list[str] = [tr("Sin sonido"), tr("(Sistema por defecto)")]
        if WINDOWS_MEDIA_DIR.exists():
            wavs = sorted(WINDOWS_MEDIA_DIR.glob("*.wav"), key=lambda p: p.name.lower())
            for p in wavs:
                self.media_sounds[p.name] = p
                names.append(p.name)

        bundled = Path(DEFAULTS["notify_sound_path"])
        self.media_sounds[bundled.name] = bundled
        if bundled.name not in names:
            names.insert(2, bundled.name)
        self.sound_combo["values"] = names
        current_path = self.notify_sound_path_var.get().strip()
        self._syncing_sound_combo = True
        try:
            if current_path == NO_SOUND:
                self.notify_sound_choice_var.set(tr("Sin sonido"))
            elif not current_path:
                self.notify_sound_choice_var.set(tr("(Sistema por defecto)"))
            else:
                p = Path(current_path)
                if p.parent.resolve() == WINDOWS_MEDIA_DIR.resolve() and p.name in self.media_sounds:
                    self.notify_sound_choice_var.set(p.name)
                else:
                    self.media_sounds[p.name] = p
                    self.sound_combo["values"] = names if p.name in names else names + [p.name]
                    self.notify_sound_choice_var.set(p.name)
        except Exception:
            self.notify_sound_choice_var.set(tr("(Sistema por defecto)"))
        finally:
            self._syncing_sound_combo = False

    def _on_sound_combo_selected(self, _event=None) -> None:
        if self._syncing_sound_combo:
            return
        choice = self.notify_sound_choice_var.get()
        if choice == tr("Sin sonido"):
            self.notify_sound_path_var.set(NO_SOUND)
        elif choice == tr("(Sistema por defecto)") or not choice:
            self.notify_sound_path_var.set("")
        elif choice in self.media_sounds:
            self.notify_sound_path_var.set(str(self.media_sounds[choice]))
        self._preview_notify_sound()

    def _browse_notify_sound(self) -> None:
        initial = str(WINDOWS_MEDIA_DIR) if WINDOWS_MEDIA_DIR.exists() else str(Path.home())
        path = self.modals.askopenfilename(initialdir=initial, filetypes=[(tr("WAV audio"), "*.wav")])
        if path:
            p = Path(path)
            self.notify_sound_path_var.set(str(p))
            self.media_sounds[p.name] = p
            vals = list(self.sound_combo["values"])
            if p.name not in vals:
                self.sound_combo["values"] = vals + [p.name]
            self._syncing_sound_combo = True
            self.notify_sound_choice_var.set(p.name)
            self._syncing_sound_combo = False
            self._preview_notify_sound()

    def _play_notify_sound(self, force: bool = False) -> None:
        if winsound is None:
            return
        custom = self.notify_sound_path_var.get().strip()
        if custom == NO_SOUND:
            winsound.PlaySound(None, 0)
            return
        if custom:
            p = Path(custom)
            if p.exists():
                winsound.PlaySound(None, 0)
                winsound.PlaySound(str(p), winsound.SND_FILENAME | winsound.SND_ASYNC)
                return
            if force:
                self.modals.showwarning(
                    tr("Aviso"),
                    tr("No se encontro el archivo de sonido:\n{path}", path=custom),
                )
                return
        winsound.PlaySound(None, 0)
        winsound.MessageBeep(winsound.MB_OK)

    def _preview_notify_sound(self) -> None:
        if self.engine is None:
            self._stop_playback(reset_pos=False)
        self._play_notify_sound(force=True)

    @staticmethod
    def _file_sig(path: Path) -> tuple | None:
        try:
            st = path.stat()
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def _setup_player_controls(self) -> None:
        """Atajos de teclado y aviso si falta el reproductor completo."""
        if self.engine is None:
            self._append_log(
                tr(
                    "Reproductor basico: instala 'sounddevice' y 'numpy' (pip install sounddevice numpy) para tener saltos instantaneos."
                )
            )
        self.bind("<space>", self._on_space_key)
        self.bind("<Left>", lambda _e: self._on_arrow_key(-5.0))
        self.bind("<Right>", lambda _e: self._on_arrow_key(5.0))

    def _prepare_player_source(self, wav_path: Path) -> bool:
        self._preview_reset()
        sig = self._file_sig(wav_path)
        if self.engine is not None:
            self.engine.refresh_output()  # sigue la salida predeterminada que haya ahora
            if self.player_source_wav == wav_path and self.player_source_sig == sig and self.engine.loaded:
                return True
            ffmpeg_exe = self.ffmpeg_var.get().strip() or "ffmpeg"
            try:
                rate = playback_rate(wav_path)
                data = decode_audio_f32_mono(ffmpeg_exe, wav_path, rate)
                if data.size == 0:
                    raise RuntimeError(tr("El audio esta vacio."))
                self.engine.load(data, rate)
            except Exception as exc:
                self.modals.showerror(tr("Error de audio"), tr("No se pudo cargar el audio:\n{exc}", exc=exc))
                return False
            self.player_decoded_wav = None
            self.player_rate = rate
            duration = self.engine.media_duration()
        else:
            if (
                self.player_source_wav == wav_path
                and self.player_source_sig == sig
                and self.player_decoded_wav
                and self.player_decoded_wav.exists()
            ):
                return True
            self.player_tmp_dir.mkdir(parents=True, exist_ok=True)
            decoded = self.player_tmp_dir / "_player_decoded.wav"
            ffmpeg_exe = self.ffmpeg_var.get().strip() or "ffmpeg"
            try:
                rate, duration = decode_wav_pcm16_mono_24k(
                    ffmpeg_exe, wav_path, decoded, playback_rate(wav_path)
                )
            except Exception as exc:
                self.modals.showerror(
                    tr("Error de audio"), tr("No se pudo decodificar el WAV:\n{exc}", exc=exc)
                )
                return False
            self.player_decoded_wav = decoded
            self.player_rate = rate

        self.waveform.select(wav_path)
        self.player_source_wav = wav_path
        self.player_source_sig = sig
        self.player_duration = max(0.01, duration)
        self.player_position = 0.0
        self.seek_scale.configure(from_=0.0, to=self.player_duration)
        self.seek_var.set(0.0)
        self.time_tot_label.configure(text=format_mmss(self.player_duration))
        self.time_cur_label.configure(text="00:00")
        return True

    @property
    def player_playing(self) -> bool:
        return self._player_playing

    @player_playing.setter
    def player_playing(self, value: bool) -> None:
        self._player_playing = value
        self._sync_play_btn()

    def _sync_play_btn(self) -> None:
        button = self.__dict__.get("play_btn")  # aun no existe mientras se crea la ventana
        if button is not None:
            button.configure(
                text=tr("Detener" if self._player_playing else "Reproducir"),
                style="Danger.TButton" if self._player_playing else "Accent.TButton",
            )

    def _play_from(self, start_sec: float) -> None:
        clamped = min(max(0.0, start_sec), self.player_duration)
        if self.engine is not None:
            if not self.engine.loaded:
                return
            self._cancel_player_tick()
            try:
                self.engine.play(clamped)
            except Exception as exc:
                self.player_playing = False
                self.modals.showerror(
                    tr("Error de audio"), tr("No se pudo abrir la salida de audio:\n{exc}", exc=exc)
                )
                return
            self.player_position = clamped
            self.player_playing = True
            self.seek_var.set(clamped)
            self.time_cur_label.configure(text=format_mmss(clamped))
            self._schedule_player_tick()
            return

        if not self.player_decoded_wav or not self.player_decoded_wav.exists():
            return
        if winsound is None:
            return
        winsound.PlaySound(None, 0)
        self._cancel_player_tick()

        self.player_tmp_dir.mkdir(parents=True, exist_ok=True)
        slice_path = self.player_tmp_dir / f"_player_slice_{int(time.perf_counter() * 1000)}.wav"
        for old_slice in self.player_tmp_dir.glob("_player_slice_*.wav"):
            try:
                old_slice.unlink()
            except Exception:
                pass

        write_sliced_wav(self.player_decoded_wav, slice_path, clamped, self.player_rate)
        self.player_position = clamped
        self.player_anchor_pos = clamped
        self.player_anchor_wall = time.perf_counter()
        self.player_playing = True
        self.seek_var.set(clamped)
        self.time_cur_label.configure(text=format_mmss(clamped))
        winsound.PlaySound(str(slice_path), winsound.SND_FILENAME | winsound.SND_ASYNC)
        self._schedule_player_tick()

    def _play_selected(self) -> None:
        index = self._selected_index()
        if index is None:
            return
        wav_path = self.generated_files[index]
        if not wav_path.exists():
            return
        if self.player_source_wav == wav_path and not self.player_playing and self.player_position > 0:
            if self._prepare_player_source(wav_path):  # el usuario movio la barra estando detenido
                self._play_from(self.player_position)
            return
        self._stop_playback(reset_pos=True)
        if self._prepare_player_source(wav_path):
            self._play_from(0.0)

    def _toggle_play_stop(self) -> None:
        if self.player_playing:
            self._stop_playback(reset_pos=True)
            return
        if self._selected_index() is None and self.generated_files:
            self.file_tree.selection_set(self.file_tree.get_children()[0])  # el que se ve primero
        self._play_selected()

    def _skip_seconds(self, delta: float) -> None:
        if self.player_source_wav is None or self.player_duration <= 0:
            return
        if self.engine is not None and self.player_playing:
            current = self.engine.media_position()
        else:
            current = self.player_position
        pos = min(max(0.0, current + delta), self.player_duration)
        self.player_position = pos
        self.seek_var.set(pos)
        self.time_cur_label.configure(text=format_mmss(pos))
        if self.player_playing:
            self._play_from(pos)

    def _focus_class(self) -> str:
        try:
            widget = self.focus_get()
            return widget.winfo_class() if widget is not None else ""
        except Exception:
            return ""

    def _on_space_key(self, _event=None):
        if self._focus_class() in {
            "Text",
            "Entry",
            "TEntry",
            "TCombobox",
            "TSpinbox",
            "TButton",
            "TCheckbutton",
            "TRadiobutton",
            "TNotebook",
        }:
            return None
        self._toggle_play_stop()
        return "break"

    def _on_arrow_key(self, delta: float):
        if self._focus_class() in {"Text", "Entry", "TEntry", "TCombobox", "TSpinbox", "TScale", "TNotebook"}:
            return None
        self._skip_seconds(delta)
        return "break"

    def _stop_playback(self, reset_pos: bool = True) -> None:
        self._preview_reset()
        self.player_playing = False
        if self.engine is not None:
            self.engine.pause()
            if reset_pos:
                self.engine.seek_media(0.0)
        elif winsound is not None:
            winsound.PlaySound(None, 0)
        self._cancel_player_tick()
        if reset_pos:
            self.player_position = 0.0
            self.seek_var.set(0.0)
            self.time_cur_label.configure(text="00:00")

    def _cancel_player_tick(self) -> None:
        if self.player_timer_id is not None:
            self.after_cancel(self.player_timer_id)
            self.player_timer_id = None

    def _schedule_player_tick(self) -> None:
        self._cancel_player_tick()
        self.player_timer_id = self.after(80 if self.engine is not None else 120, self._player_tick)

    def _player_tick(self) -> None:
        if not self.player_playing:
            return
        if self.engine is not None:
            pos = self.engine.media_position()
            if self.engine.ended:
                self._stop_playback(reset_pos=True)
                return
        else:
            elapsed = time.perf_counter() - self.player_anchor_wall
            pos = self.player_anchor_pos + elapsed
            if pos >= self.player_duration:
                self._stop_playback(reset_pos=True)
                return
        self.player_position = pos
        if not self.player_seeking:
            self.seek_var.set(pos)
        self.time_cur_label.configure(text=format_mmss(pos))
        self._schedule_player_tick()

    def _on_seek_press(self, event) -> None:
        self.player_seeking = True
        self.player_was_playing_before_seek = self.player_playing
        self._cancel_player_tick()
        if self.engine is not None:
            self.engine.pause()
        elif winsound is not None:
            winsound.PlaySound(None, 0)
        self._seek_from_widget_event(event)

    def _seek_from_widget_event(self, event) -> None:
        if self.player_duration <= 0:
            return
        width = max(1, event.widget.winfo_width())
        frac = min(max(0.0, event.x / float(width)), 1.0)
        pos = frac * self.player_duration
        self.seek_var.set(pos)
        self.player_position = pos
        self.time_cur_label.configure(text=format_mmss(pos))

    def _on_seek_drag(self, value: str) -> None:
        if self.player_duration <= 0:
            return
        try:
            pos = float(value)
        except ValueError:
            return
        self.time_cur_label.configure(text=format_mmss(pos))

    def _on_seek_release(self, event) -> None:
        if self.player_duration <= 0:
            self.player_seeking = False
            return
        width = max(1, event.widget.winfo_width())
        frac = min(max(0.0, event.x / float(width)), 1.0)
        pos = frac * self.player_duration
        self.player_seeking = False
        self.player_position = pos
        self.seek_var.set(pos)
        self.time_cur_label.configure(text=format_mmss(pos))

        if self.player_source_wav is None:
            index = self._selected_index()
            if index is not None and self._prepare_player_source(self.generated_files[index]):
                self._play_from(pos)
                return

        if self.player_was_playing_before_seek:
            self._play_from(pos)

    def _open_out_dir(self) -> None:
        out_dir = Path(self.out_dir_var.get())
        out_dir.mkdir(parents=True, exist_ok=True)
        os.startfile(str(out_dir))
