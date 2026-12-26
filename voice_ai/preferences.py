import json
import logging
import os
import shutil
import tkinter as tk
from pathlib import Path

from voice_ai.config import (
    BACKENDS,
    CONFIG_FILE,
    DEFAULT_REFERENCE_TEXT,
    DEFAULTS,
    DEFAULTS_VERSION,
    FROZEN,
    PROJECT,
    NO_SOUND,
    RESET_KEYS,
)
from voice_ai.metadata import format_seed_label
from voice_ai.text import first_n_words
from voice_ai.languages import AUTO, language_tag
from voice_ai.translations import UI_LANGUAGES, tr


class PreferencesMixin:
    def _var_map(self) -> dict[str, tk.Variable]:
        return {
            "ui_language": self.ui_lang_var,
            "show_advanced": self.show_advanced_var,
            "show_log": self.show_log_var,
            "verbose_log": self.verbose_log_var,
            "moe_disk_experts": self.moe_disk_var,
            "cleanup_temp": self.cleanup_temp_var,
            "notify_sound_path": self.notify_sound_path_var,
            "server_exe": self.server_exe_var,
            "model": self.model_var,
            "model_file": self.model_file_var,
            "design_mode": self.design_mode_var,
            "voice_instructions": self.voice_instr_var,
            "voice_language": self.voice_lang_var,
            "vc_qwen": self.vc_qwen_var,
            "vc_route": self.vc_route_var,
            **self.vc_vars,
            **self.vevo_vars,
            **self.vox_vars,
            "voice_ref": self.voice_ref_var,
            "reference_text": self.reference_text_var,
            "voice_profile": self.voice_profile_var,
            "out_dir": self.out_dir_var,
            "saved_dir": self.saved_dir_var,
            "ffmpeg": self.ffmpeg_var,
            "server_port": self.server_port_var,
            "backend": self.backend_var,
            "device": self.device_var,
            "threads": self.threads_var,
            "out_format": self.out_format_var,
            "peak_policy": self.peak_policy_var,
            "ceiling_dbfs": self.ceiling_dbfs_var,
            "ref_prefill": self.ref_prefill_var,
            "max_tokens": self.max_tokens_var,
            "temperature": self.temperature_var,
            "top_p": self.top_p_var,
            "top_k": self.top_k_var,
            "rep_penalty": self.rep_penalty_var,
            "fixed_seed": self.fixed_seed_var,
            "seed": self.seed_var,
            "post_mode": self.post_mode_var,
            "longform_chunking": self.longform_chunking_var,
            "words_per_chunk": self.words_per_chunk_var,
            "test_count": self.test_count_var,
            "tag_chunk": self.tag_chunk_var,
            "pause_between_chunks": self.pause_between_chunks_var,
            "lib_columns": self.lib_columns_var,
        }

    def _load_or_init_config(self) -> None:
        self._welcome_pending = not CONFIG_FILE.exists()
        self._design_hint_seen = False
        if self._welcome_pending:
            self._init_voice_profiles(None)
            self._save_config()
            return
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("formato no valido")
        except Exception:
            try:  # se guarda una copia antes de que el proximo guardado lo sustituya
                shutil.copy2(CONFIG_FILE, CONFIG_FILE.with_suffix(".bak"))
            except OSError:
                pass
            self._init_voice_profiles(None)
            return
        if FROZEN and data.get("runtime_root"):
            self._relocate_paths(data, Path(data["runtime_root"]))
        self._welcome_pending = bool(data.get("welcome_pending", False))
        self._design_hint_seen = bool(data.get("design_hint_seen", False))
        migrate_media = not data.get("default_media_initialized")
        sound = str(data.get("notify_sound_path") or "").strip()
        if (migrate_media and not sound) or (
            sound
            and sound != NO_SOUND
            and (
                Path(sound).name.casefold() == "windows proximity notification.wav"
                or not Path(sound).is_file()
            )
        ):
            data["notify_sound_path"] = DEFAULTS["notify_sound_path"]
        previews = data.get("audio_previews")
        if isinstance(previews, dict):
            self.audio_previews = {str(k): str(v) for k, v in previews.items()}
        infos = data.get("audio_info")
        if isinstance(infos, dict):
            self.audio_info = {str(k): dict(v) for k, v in infos.items() if isinstance(v, dict)}
        if data.get("defaults_version") != DEFAULTS_VERSION:
            data = {k: v for k, v in data.items() if k not in RESET_KEYS}
        vmap = self._var_map()
        for key, var in vmap.items():
            if key not in data:
                continue
            if isinstance(var, tk.BooleanVar):
                if isinstance(data[key], bool):
                    var.set(data[key])
            else:
                var.set(str(data[key]))
        if self.post_mode_var.get() not in ("fixed", "increment", "randomize") or (
            self.post_mode_var.get() == "fixed" and not self.fixed_seed_var.get()
        ):
            self.post_mode_var.set("randomize")
        if data.get("notify_sound") is False:  # ajuste antiguo: aviso desactivado
            self.notify_sound_path_var.set(NO_SOUND)
        self._initial_random_seed = data.get("initial_random_seed") is True
        # Las versiones anteriores guardaban Vulkan aun cuando no se eligió manualmente.
        backend = self.backend_var.get()
        if backend not in BACKENDS or (backend == "vulkan" and not data.get("backend_user_choice")):
            self.backend_var.set(DEFAULTS["backend"])
        if not self.reference_text_var.get().strip():
            self.reference_text_var.set(DEFAULT_REFERENCE_TEXT)
        if self.ui_lang_var.get() not in (*UI_LANGUAGES, AUTO):
            self.ui_lang_var.set(AUTO)
        self.voice_lang_var.set(language_tag(self.voice_lang_var.get()) or AUTO)
        self._init_voice_profiles(data.get("voice_profiles"), migrate=migrate_media)
        if migrate_media:
            self._save_config()

    @staticmethod
    def _relocate_paths(data, previous):
        if previous == PROJECT or not previous.is_absolute():
            return

        def local(value):
            if isinstance(value, str) and value and Path(value).is_relative_to(previous):
                relative = Path(value).relative_to(previous)
                if ".." not in relative.parts:
                    return str(PROJECT / relative)
            return value

        for key in (
            "out_dir",
            "saved_dir",
            "model",
            "model_file",
            "voice_ref",
            "notify_sound_path",
            "server_exe",
            "ffmpeg",
        ):
            if key in data:
                data[key] = local(data[key])
        for profile in data.get("voice_profiles") or ():
            if isinstance(profile, dict) and "path" in profile:
                profile["path"] = local(profile["path"])
        for key in ("audio_previews", "audio_info"):
            if isinstance(data.get(key), dict):
                data[key] = {local(name): item for name, item in data[key].items()}

    def _save_config(self) -> bool:
        if self._saving_config:
            return False
        self._saving_config = True
        try:
            vmap = self._var_map()
            data = {k: v.get() for k, v in vmap.items()}
            data["defaults_version"] = DEFAULTS_VERSION
            data["default_media_initialized"] = True
            data["welcome_pending"] = self._welcome_pending
            data["design_hint_seen"] = self._design_hint_seen
            if FROZEN:
                data["runtime_root"] = str(PROJECT)
            data["initial_random_seed"] = self._initial_random_seed
            data["backend_user_choice"] = True
            with self.meta_lock:
                data["audio_previews"] = dict(self.audio_previews)
                data["audio_info"] = {k: dict(v) for k, v in self.audio_info.items()}
            data["voice_profiles"] = [dict(p) for p in self.voice_profiles]
            CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = CONFIG_FILE.with_suffix(".tmp")  # se escribe aparte: un corte no estropea los perfiles
            with tmp.open("wb") as stream:
                stream.write(json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8"))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, CONFIG_FILE)
            return True
        except Exception:
            logging.exception("No se pudo guardar la configuración")
            self._append_log(tr("Error al guardar los ajustes. Revisa la carpeta de datos."))
            return False
        finally:
            self._saving_config = False

    def _schedule_save(self) -> None:
        if self._save_after is not None:
            try:
                self.after_cancel(self._save_after)
            except Exception:
                pass
        self._save_after = self.after(500, self._save_config_now)

    def _save_config_now(self) -> None:
        self._save_after = None
        self._save_config()

    def _bind_autosave(self) -> None:
        for var in self._var_map().values():
            var.trace_add("write", lambda *_args: self._schedule_save())

    def _record_audio_preview(
        self,
        out_dir: Path,
        filename: str,
        source_text: str,
        seconds: float | None = None,
        seeds=None,
    ) -> None:
        with self.meta_lock:
            key = str((out_dir / filename).resolve())
            self.audio_previews[key] = first_n_words(source_text, 8)
            info: dict = {}
            stat = (out_dir / filename).stat()
            info["voice_ai_file"] = [
                stat.st_dev,
                stat.st_ino,
                stat.st_size,
                stat.st_mtime_ns,
            ]
            if seconds is not None and seconds > 0:
                info["seconds"] = round(float(seconds), 1)
            info["text"] = source_text  # para poder reutilizarlo aunque fallen las etiquetas
            seed_label = format_seed_label(seeds) if seeds is not None else ""
            if seed_label:
                info["seed"] = seed_label
            if info:
                self.audio_info[key] = info
        self._post(self._save_config)

    def _remove_audio_previews(self, paths: list[Path] | None = None) -> None:
        with self.meta_lock:
            if paths is None:
                self.audio_previews.clear()
                self.audio_info.clear()
            else:
                for p in paths:
                    self.audio_previews.pop(str(p.resolve()), None)
                    self.audio_info.pop(str(p.resolve()), None)
        self._post(self._save_config)
