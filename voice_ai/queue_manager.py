import json
import os
import random
import threading
import time
import tkinter as tk
import uuid
from pathlib import Path

from voice_ai.audio_processing import ffmpeg_available
from voice_ai.config import MAX_SEED, DEFAULT_SEED, JOB_MANIFEST, RESOURCES, TEMP_ROOT_NAME
from voice_ai.hardware import resolve_route, GIB
from voice_ai.catalog import PACKAGES, size_bytes
from voice_ai.model_profiles import CPU_FAMILIES
from voice_ai.metadata import read_test_seeds, test_seed_file
from voice_ai.models import (
    MODEL_PROFILES,
    find_model_files,
    model_key,
    model_profile_key,
    model_short_name,
)
from voice_ai.text import (
    first_n_words,
    parse_number,
    split_text_chunks,
    text_similarity,
)
from voice_ai.translations import tr


class QueueMixin:
    def _start_seed_test(self) -> None:
        """Encola un audio por cada semilla nueva (nunca usada con esta voz)."""
        text = self.text_area.get("1.0", tk.END).strip()
        if not text:
            self.modals.showwarning(tr("Aviso"), tr("Escribe o pega un texto antes de generar."))
            return
        try:
            count = parse_number(
                self.test_count_var.get(), tr("Cantidad de semillas"), int, minimum=1, maximum=100
            )
        except ValueError as exc:
            self.modals.showwarning(tr("Revisa los parametros"), str(exc))
            return
        base = self._prepare_job(text)
        if base is None:
            return
        cfg = base["cfg"]
        # Modelos sin WAV de referencia: la "voz" son las instrucciones.
        voice = cfg["voice_ref"] or cfg["instructions"]
        path = test_seed_file(voice)
        try:
            used = {e["semilla"] for e in read_test_seeds(path)} | self._test_reserved
        except ValueError:
            self.modals.showerror(tr("Error"), tr("No se puede leer {file}: revísalo o bórralo.", file=path))
            return
        seeds: list[int] = []
        while len(seeds) < count:
            seed = random.randint(1, MAX_SEED)
            if seed not in used:
                used.add(seed)
                seeds.append(seed)
        self._close_seed_tests()
        self._test_reserved.update(seeds)
        cfg.update(test_seed_file=str(path), test_voice=voice)
        for seed in seeds:
            job = self._new_job(text, base["chunks"], dict(cfg))
            job["seeds"] = [seed] * len(job["chunks"])  # la misma semilla en todos los bloques
            self._active_job_dirs.add(self._dir_key(job["dir"]))
            self.job_queue.append(job)
        self._save_config()
        self._sync_gen_buttons()
        self._append_log(tr("Prueba de semillas") + " · " + ", ".join(map(str, seeds)))
        if not self.is_running:
            self.cancel_event.clear()
            self._halt_queue = False
            self._on_job_done(False)  # arranca la cola (una sola sesion si esta activada)

    def _record_test_seed(self, job: dict, wav: Path) -> None:
        cfg = job["cfg"]
        path = Path(cfg["test_seed_file"])
        voice = str(cfg.get("test_voice") or "")
        try:
            entries = read_test_seeds(path)
            entries.append(
                {
                    "semilla": job["seeds"][0],
                    "audio": wav.name,
                    "fecha": time.strftime("%d/%m/%Y %H:%M:%S"),
                    "modelo": cfg.get("model_label", ""),
                    "texto": first_n_words(job["text"], 8),
                }
            )
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps(
                    {"voz": Path(voice).name, "ruta": voice, "semillas": entries},
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            os.replace(tmp, path)
        except (ValueError, OSError) as exc:
            self._append_log(
                tr("No se pudo guardar la semilla en {name} ({error})", name=path.name, error=exc)
            )
        self._post(self._update_test_info)

    @staticmethod
    def _dir_key(path: Path) -> str:
        return os.path.normcase(os.path.abspath(str(path)))

    def _editor_text(self) -> str:
        return self.text_area.get("1.0", tk.END).strip()

    def _on_gen_button(self) -> None:
        if self.is_running:
            self._stop_generation()
        else:
            self._start_generation()

    def _start_generation(self) -> None:
        """Genera la cola y el texto del editor. Con una generacion en curso, el texto pasa a la cola."""
        if self.is_running:
            self._add_to_queue(clear=False)
            return
        text = self._editor_text()
        if not text and not self.job_queue:
            self.modals.showwarning(tr("Aviso"), tr("Escribe o pega un texto antes de generar."))
            return
        if text:
            if self.job_queue:
                if not self._add_to_queue(clear=False):
                    return
            else:
                job = self._prepare_job(text)
                if job is None:
                    return
                self._save_config()
                self._active_job_dirs.add(self._dir_key(job["dir"]))
                self.job_queue.append(job)
        self.cancel_event.clear()
        self._halt_queue = False
        self._on_job_done(False)

    def _add_to_queue(self, *, clear=True) -> bool:
        """Deja el texto del editor en la cola y vacia el editor. Devuelve True si se agrego."""
        text = self._editor_text()
        if not text:
            self.modals.showwarning(tr("Aviso"), tr("Escribe o pega un texto antes de generar."))
            return False
        found = self._find_repeated(text)
        if found and text != self._repeat_accepted:
            if not self.modals.askyesno(
                tr("Texto repetido"),
                tr(
                    "Este texto es un {percent}% igual al {other}.\n\n¿Agregarlo de todos modos?",
                    percent=found[0],
                    other=found[1],
                ),
                default=False,
            ):
                return False
        job = self._prepare_job(text)
        if job is None:
            return False
        self._save_config()
        self._active_job_dirs.add(self._dir_key(job["dir"]))
        self.job_queue.append(job)
        self._append_log(tr("En cola (n.º {n}): {text}", n=len(self.job_queue), text=first_n_words(text, 8)))
        self._repeat_accepted = ""
        if clear:
            self._clear_text()
        self._sync_gen_buttons()
        return True

    def _find_repeated(self, text: str):
        """(porcentaje, descripcion) del texto en cola o generandose que mas se parece, o None."""
        others = [(tr("n.º {n} de la cola", n=i), job) for i, job in enumerate(self.job_queue, 1)]
        if self.is_running:
            others += [(tr("que se está generando"), job) for job in self._running_jobs]
        best = None
        for name, job in others:
            ratio = text_similarity(text, job["text"].strip())
            if ratio and (best is None or ratio > best[0]):
                best = (ratio, f"{name}: «{first_n_words(job['text'], 8)}»")
        return None if best is None else (int(best[0] * 100), best[1])

    def _after_new_text(self) -> None:
        """Al pegar un texto: avisa enseguida si ya esta en la cola."""
        self._update_word_count()
        text = self._editor_text()
        found = self._find_repeated(text) if text else None
        if not found:
            return
        if self.modals.askyesno(
            tr("Texto repetido"),
            tr(
                "Este texto es un {percent}% igual al {other}.\n\n¿Conservarlo en el guion?",
                percent=found[0],
                other=found[1],
            ),
            default=False,
        ):
            self._repeat_accepted = text
        else:
            self._clear_text()

    # ---- Ventana de la cola ----

    def _prepare_job(self, text: str):
        """Valida todo en el hilo de la interfaz. Devuelve el trabajo (dict) o None si hay un problema."""
        try:
            cfg = self._collect_settings()
        except ValueError as exc:
            self.modals.showwarning(tr("Revisa los parametros"), str(exc))
            return None

        if cfg["longform"]:
            chunks = split_text_chunks(
                text, words_per_chunk=cfg["words_per_chunk"], tag_chunk=cfg["tag_chunk"]
            )
        else:
            chunks = [text]
        if not chunks:
            self.modals.showwarning(tr("Aviso"), tr("No hay texto que generar."))
            return None
        if not self._check_environment(cfg, len(chunks)):
            return None
        return self._new_job(text, chunks, cfg)

    def _resolve_model(self, cfg: dict) -> bool:
        """Localiza el motor y los modelos necesarios para cargar la sesión."""
        models_dir = Path(cfg["model"]) if cfg.get("model") else None
        if models_dir is not None and models_dir.is_file():
            models_dir = models_dir.parent
        if models_dir is None or (
            not models_dir.is_dir() and not Path(cfg.get("model_file") or ".").is_absolute()
        ):
            self.modals.showerror(
                tr("Error"),
                tr(
                    "No se encontro la carpeta de modelos:\n{path}\n\nElígela en Opciones avanzadas > Rutas.",
                    path=cfg.get("model"),
                ),
            )
            return False
        filename = cfg.get("model_file") or ""
        if not filename:  # trabajo guardado por una version anterior: usa el primer modelo que haya
            found = find_model_files(models_dir)
            filename = found[0] if found else ""
        model_path = models_dir / filename if filename else None
        if (
            model_path is not None and not model_path.is_file()
        ):  # trabajo antiguo: el modelo puede estar en una subcarpeta
            alt = next((f for f in find_model_files(models_dir) if model_key(f) == model_key(filename)), "")
            if alt:
                filename = alt
                model_path = models_dir / alt
        if model_path is None or not model_path.is_file():
            self.modals.showerror(
                tr("Modelo no encontrado"),
                tr(
                    "No se encontro el modelo '{name}' en:\n{folder}", name=filename or "?", folder=models_dir
                ),
            )
            return False
        profile_key = cfg.get("profile") or model_profile_key(filename)
        if profile_key not in MODEL_PROFILES:
            self.modals.showerror(tr("Error"), tr("Perfil de modelo desconocido: {key}", key=profile_key))
            return False
        profile = MODEL_PROFILES[profile_key]
        if profile.get("adaptive_design") and "voice_mode" not in cfg:
            cfg["voice_mode"] = "clone" if cfg.get("voice_ref") else "design"
        cfg["model"] = str(models_dir)
        cfg["model_file"] = filename
        cfg["model_path"] = str(model_path)
        cfg["model_label"] = model_short_name(filename)
        cfg["profile"] = profile_key
        family = profile["family"]
        cfg["server_exe"] = self.server_exe_var.get()
        if family in CPU_FAMILIES:
            cfg["server_exe"] = str(RESOURCES / "engine" / "cpu" / "audiocpp_server.exe")
            cfg["backend"], cfg["device"] = "cpu", "0"
        else:
            preferred = (
                RESOURCES / "engine" / "v099" / "audiocpp_server.exe"
                if profile.get("managed_profile")
                else None
            )
            route = resolve_route(
                cfg["server_exe"],
                cfg.get("backend", "auto"),
                str(cfg.get("device", "0")),
                preferred_server=preferred,
            )
            if route is None:
                self.modals.showerror(
                    tr("Error"),
                    tr(
                        "No hay un dispositivo {backend} {device} disponible. Revisa Generación > Ver dispositivos o usa auto.",
                        backend=cfg.get("backend", "auto"),
                        device=cfg.get("device", "0"),
                    ),
                )
                return False
            self._check_model_memory(cfg, route.adapter, model_path, family)
            cfg["server_exe"] = str(route.server_exe)
            cfg["backend"], cfg["device"] = route.device.backend, route.device.index
        if not Path(cfg["server_exe"]).is_file():
            self.modals.showerror(
                tr("Error"), tr("No se encontro audiocpp_server.exe:\n{path}", path=cfg["server_exe"])
            )
            return False
        if family == "miotts" and not (model_path.parent / "miocodec-25hz-44khz-v2-q8_0.gguf").is_file():
            self.modals.showerror(
                tr("Error"), tr("MioTTS necesita MioCodec junto al GGUF. Descarga el paquete desde Modelos.")
            )
            return False
        if profile.get("vc"):
            qwen = [f for f in find_model_files(models_dir) if model_profile_key(f) == "qwen_vd"]
            if not qwen or not ffmpeg_available(cfg["ffmpeg"]):
                self.modals.showerror(
                    tr("Error"),
                    tr("Vevo2 necesita un modelo Qwen VoiceDesign en la carpeta de modelos y ffmpeg.")
                    if profile["vc"] == "vevo2"
                    else tr("Seed-VC necesita un modelo Qwen VoiceDesign en la carpeta de modelos y ffmpeg."),
                )
                return False
            chosen = next((f for f in qwen if model_short_name(f) == cfg.get("vc_qwen")), qwen[0])
            cfg["vc_path"] = str(model_path)
            cfg["model_path"] = str(models_dir / chosen)
            cfg["model_label"] += f" ({cfg['vevo_route' if profile['vc'] == 'vevo2' else 'vc_route']})"
        return True

    def _check_model_memory(self, cfg, adapter, path, family):
        if not adapter or not adapter.dedicated:
            return
        key = model_key(str(path))
        size = path.stat().st_size
        if key in PACKAGES and size == PACKAGES[key]["files"][0]["size"]:
            size = size_bytes(key)
        if size <= adapter.dedicated:
            return
        compatible = family == "fish_drama3"
        if compatible and cfg.get("moe_disk_experts"):
            return
        warning = (str(path), adapter.name, adapter.dedicated, compatible)
        if warning == getattr(self, "_memory_warning", None):
            return
        self._memory_warning = warning
        message = tr(
            "El modelo ocupa {size:.1f} GiB y la GPU tiene {vram:.1f} GiB de VRAM dedicada. Es posible que no se cargue.",
            size=size / GIB,
            vram=adapter.dedicated / GIB,
        )
        if compatible:
            message += "\n\n" + tr(
                "¿Activar moe_disk_experts? El servidor leerá parte del modelo desde el SSD. Esto reduce el uso de VRAM y puede permitir que funcione, aunque la generación será más lenta."
            )
            if self.modals.askyesno(tr("Memoria de GPU"), message):
                self.moe_disk_var.set(True)
                cfg["moe_disk_experts"] = True
                self._memory_warning = None
        else:
            self.modals.showwarning(
                tr("Memoria de GPU"),
                message
                + "\n\n"
                + tr(
                    "Este modelo no admite moe_disk_experts. Puedes elegir una variante más pequeña o usar la CPU."
                ),
            )

    def _check_environment(self, cfg: dict, n_chunks: int) -> bool:
        """Valida también la voz y la salida al preparar o reanudar una generación."""
        if not self._resolve_model(cfg):
            return False
        profile = MODEL_PROFILES[cfg["profile"]]
        has_ref = bool(cfg.get("voice_ref")) and Path(cfg["voice_ref"]).is_file()
        design = profile.get("adaptive_design") and cfg.get("voice_mode") == "design"
        required_ref = (profile["voice_ref"] and not design) or profile.get("vc")
        if required_ref and not has_ref:
            self.modals.showerror(
                tr("Error"), tr("No se encontro el WAV de referencia:\n{path}", path=cfg["voice_ref"])
            )
            return False
        if (
            required_ref
            and profile.get("ref_text_required")
            and not str(cfg.get("reference_text") or "").strip()
        ):
            self.modals.showerror(
                tr("Error"),
                tr("Este modelo necesita la transcripción del WAV. Escríbela en «Texto ref.» en Perfiles."),
            )
            return False
        if (
            profile["instructions"]
            and (design or profile.get("instructions_required", True))
            and not str(cfg.get("instructions") or "").strip()
        ):
            self.modals.showerror(tr("Error"), tr("Faltan las instrucciones de voz."))
            return False
        if not ffmpeg_available(cfg["ffmpeg"]):
            self.modals.showerror(
                tr("Falta ffmpeg"),
                tr(
                    "No se encontro ffmpeg ('{exe}'). Indica su ruta en Opciones avanzadas > Rutas.",
                    exe=cfg["ffmpeg"],
                ),
            )
            return False
        try:
            Path(cfg["out_dir"]).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.modals.showerror(tr("Error"), tr("No se pudo crear la carpeta de salida:\n{exc}", exc=exc))
            return False
        return True

    def _new_job(self, text: str, chunks: list[str], cfg: dict) -> dict:
        stamp = time.strftime("%Y%m%d_%H%M%S")
        job_dir = Path(cfg["out_dir"]) / TEMP_ROOT_NAME / f"job_{stamp}_{uuid.uuid4().hex}"
        return {
            "text": text,
            "chunks": chunks,
            "cfg": cfg,
            "dir": job_dir,
            "created": stamp,
            "seeds": None,  # se asignan al lanzar (dependen de la semilla vigente)
            "gen_seconds": 0.0,  # tiempo acumulado de generacion de este audio
            "resumed": False,
            "delivered": False,
        }

    def _assign_job_seeds(self, jobs: list[dict]) -> None:
        """Semilla de cada bloque. Encadena los trabajos igual que si se lanzaran uno tras otro."""
        current: int | None = None
        for job in jobs:
            if job.get("seeds"):
                current = job.get("final_seed", current)
                continue  # trabajo reanudado: conserva sus semillas
            cfg = job["cfg"]
            if cfg["fixed_seed"] and cfg["post_mode"] == "fixed":
                cur = cfg["seed"]
            elif cfg["fixed_seed"]:
                if current is None:
                    try:
                        current = parse_number(
                            self.seed_var.get(), tr("semilla"), int, minimum=0, maximum=MAX_SEED
                        )
                    except ValueError:
                        current = cfg["seed"]
                cur = current
            elif getattr(self, "_initial_random_seed", False):
                cur = DEFAULT_SEED
                self._initial_random_seed = False
                self._schedule_save()
            else:
                cur = cfg["seed"]
            seeds: list[int] = []
            for _ in job["chunks"]:
                seeds.append(cur)
                if cfg["post_mode"] == "randomize":
                    cur = random.randint(1, MAX_SEED)
                elif cfg["post_mode"] == "increment":
                    cur = (cur + 1) % (MAX_SEED + 1)
            job["seeds"] = seeds
            job["final_seed"] = cur
            current = cur

    def _launch_batch(self, jobs: list[dict]) -> None:
        """Mantiene el trabajo editable en la cola hasta que el servidor esté listo."""
        cfg = jobs[0]["cfg"]
        if self._boot_signature is not None or not self.server.matches(cfg):
            self.job_queue[0:0] = jobs
            self._waiting_server = True
            self.is_running = False
            self._running_jobs = []
            self.cancel_event.clear()
            self._halt_queue = False
            self._sync_gen_buttons()
            self._request_server(cfg)
            return
        self._waiting_server = False
        self._assign_job_seeds(jobs)
        cfg0 = jobs[0]["cfg"]
        self.is_running = True
        self._running_jobs = list(jobs)
        self.cancel_event.clear()
        self._halt_queue = False
        self._batch_server_lost = False
        self._sync_gen_buttons()
        cfg0["t0"] = time.perf_counter()
        self._gen_t0 = cfg0["t0"]
        self._gen_total = sum(len(j["chunks"]) for j in jobs)
        self._gen_part = 1
        self._tick_timer()
        self._refresh_pending_jobs()
        threading.Thread(target=self._run_batch_worker, args=(jobs,), daemon=True).start()

    def _on_job_done(self, completed_ok: bool) -> None:
        """Ejecuta un guion por turno para poder editar y cancelar los siguientes."""
        if self._closing:
            return
        if self.job_queue and not self.cancel_event.is_set() and not self._halt_queue:
            self._launch_batch([self.job_queue.pop(0)])
            return
        self._waiting_server = False
        self._running_jobs = []
        cancelled = self.cancel_event.is_set()
        self.is_running = False
        self._sync_gen_buttons()
        if self._next_server:
            cfg, self._next_server = self._next_server, None
            if not self.server.matches(cfg):
                self._request_server(cfg, restart=True)
        if completed_ok and not cancelled:
            self._play_notify_sound()

    def _drop_queued_job(self, job: dict) -> None:
        self._active_job_dirs.discard(self._dir_key(job["dir"]))
        if not job.get("resumed"):
            (job["dir"] / JOB_MANIFEST).unlink(missing_ok=True)
        if job["cfg"].get("test_seed_file"):
            self._test_reserved.difference_update(job["seeds"])

    def _clear_job_queue(self) -> None:
        pending = len(self.job_queue)
        for job in self.job_queue:
            self._drop_queued_job(job)
        self.job_queue.clear()
        if not self._closing:
            self._sync_gen_buttons()
        if pending and not self._closing:
            self._refresh_pending_jobs()

    def _stop_generation(self) -> None:
        # La cola se conserva: esos textos ya no estan en el editor.
        self.gen_btn.configure(state=tk.DISABLED)  # hasta que el motor termine de cerrarse
        self.cancel_event.set()
        if any(j["cfg"].get("test_seed_file") for j in self._running_jobs):
            for job in [j for j in self.job_queue if j["cfg"].get("test_seed_file")]:
                self.job_queue.remove(job)
                self._active_job_dirs.discard(self._dir_key(job["dir"]))
                self._test_reserved.difference_update(job["seeds"])
