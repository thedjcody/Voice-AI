import os
import re
import subprocess
import time
from pathlib import Path

from voice_ai.audio_processing import (
    concat_wavs_with_pause,
    run_ffmpeg,
    save_server_wav,
    wav_duration_seconds,
    wav_is_complete,
    wav_sample_rate,
)
from voice_ai.config import JOB_MANIFEST, SAMPLING_TAGS, TEMP_ROOT_NAME
from voice_ai.jobs import job_part_path
from voice_ai.metadata import format_seed_label, write_wav_tags
from voice_ai.models import (
    MODEL_PROFILES,
    model_short_name,
    model_request_options,
    uses_style_option,
    sampling_keys,
    styled_text,
    vc_options,
    vevo_options,
    vox_options,
)
from voice_ai.monitor import speed
from voice_ai.server import ServerUnavailable
from voice_ai.text import first_n_words, unique_wav_path
from voice_ai.translations import tr


class GenerationMixin:
    def _missing_parts(self, jobs: list[dict]) -> list[tuple[dict, int]]:
        missing: list[tuple[dict, int]] = []
        for job in jobs:
            if job.get("delivered"):
                continue
            for idx in range(len(job["chunks"])):
                if not wav_is_complete(job_part_path(job["dir"], idx)):
                    missing.append((job, idx))
        return missing

    def _server_request(self, cfg: dict, text: str, seed: int) -> dict:
        """Ajustes de un bloque segun lo que admite el modelo elegido."""
        profile = MODEL_PROFILES[cfg["profile"]]
        item = {"text": styled_text(cfg, text), "seed": seed}
        if profile.get("max_tokens", True):
            item["max_tokens"] = cfg["max_tokens"]
        for key in sampling_keys(profile):
            item[key] = cfg[key]
        if options := model_request_options(profile, cfg):
            item["options"] = options
        if profile.get("repetition_penalty", True):
            item["repetition_penalty"] = cfg["rep_penalty"]
        if profile["voice_ref"] and cfg.get("voice_ref") and profile["family"] != "vibevoice":
            item["voice_ref"] = os.path.abspath(cfg["voice_ref"])
            if cfg["reference_text"] and profile.get("ref_text", True):
                item["reference_text"] = cfg["reference_text"]
        if (
            profile["instructions"]
            and cfg.get("instructions")
            and not profile.get("instr_in_text")
            and not uses_style_option(profile, cfg)
        ):
            if profile["instruct_key"] == "instruct":
                item.setdefault("options", {})["instruct"] = cfg["instructions"]
            else:
                item[profile["instruct_key"]] = cfg["instructions"]
        if profile.get("language_key") and cfg.get("language"):
            item[profile["language_key"]] = cfg["language"]
        if profile["family"] == "voxcpm2":
            item["options"] = vox_options(cfg)
        return item

    def _vc_part(self, cfg: dict, part: Path, speak, convert) -> bool:
        """Qwen -> Seed-VC -> 24 kHz. El audio de Qwen se conserva para no repetirlo si falla Seed-VC."""
        qwen, raw, tmp = (part.with_name(f"{p}_{part.name}") for p in ("qwen", "seed", "tmp"))
        t0 = time.perf_counter()
        if not wav_is_complete(qwen) and not speak(qwen):
            return False
        t1 = time.perf_counter()
        if not convert(qwen, raw):
            return False
        t2 = time.perf_counter()
        # Seed-VC no devuelve 24 kHz; se iguala para poder unir los bloques y las pausas.
        codec = {"pcm24": "pcm_s24le", "float32": "pcm_f32le"}.get(cfg["out_format"], "pcm_s16le")
        run_ffmpeg(
            [
                cfg["ffmpeg"],
                "-y",
                "-v",
                "error",
                "-i",
                str(raw),
                "-ar",
                "24000",
                "-ac",
                "1",
                "-c:a",
                codec,
                str(tmp),
            ]
        )
        os.replace(tmp, part)
        raw.unlink(missing_ok=True)
        if MODEL_PROFILES[cfg["profile"]]["vc"] == "vevo2":
            name, route, opts = "Vevo2", cfg["vevo_route"], vevo_options(cfg, "")
            opts.pop("target_text", None)
        else:
            name, route, opts = "Seed-VC", cfg["vc_route"], vc_options(cfg)
        detail = ", ".join(f"{k}={v}" for k, v in opts.items())
        self._append_log(f"Qwen {t1 - t0:.1f} s + {name} {t2 - t1:.1f} s ({route}: {detail})")
        return True

    def _run_server_parts(self, pending: list[tuple[dict, int]], failures: dict[int, str], deliver) -> None:
        """Genera un bloque por petición en la sesión ya iniciada."""
        cancel = self.cancel_event
        cached_job = None  # generacion cuya cache de referencia se conserva entre bloques
        for k, (job, idx) in enumerate(pending):
            if cancel.is_set():
                return
            if id(job) in failures:
                continue
            cfg = job["cfg"]
            part = job_part_path(job["dir"], idx)
            seed = job["seeds"][idx]
            total = len(job["chunks"])
            request = self._server_request(cfg, job["chunks"][idx], seed)
            self._gen_part = k + 1
            t_part = time.perf_counter()
            try:
                part.unlink(missing_ok=True)
                if cancel.is_set():
                    return
                if not self.server_wanted or not self.server.matches(cfg):
                    self._lose_server_batch()
                    return
                self._append_log(f"[{idx + 1}/{total}] server seed={seed} -> {part.name}")

                def ask(body: dict, dst: Path, model_id: str = "studio") -> bool:
                    data = self.server.generate(body, cancel, model_id)
                    if data is None:
                        return False
                    save_server_wav(cfg, data, dst)
                    return True

                # La cache se vacia solo al empezar cada generacion: sus demas bloques la reutilizan.
                if MODEL_PROFILES[cfg["profile"]]["family"] == "higgs_audio_tts" and id(job) != cached_job:
                    self.server.forget_reference(cancel)
                    cached_job = id(job)
                    if cancel.is_set():
                        return

                if MODEL_PROFILES[cfg["profile"]].get("vc"):

                    def convert(src: Path, dst: Path) -> bool:
                        body = {
                            "audio": os.path.abspath(src),
                            "voice_ref": os.path.abspath(cfg["voice_ref"]),
                            "seed": seed,
                        }
                        if MODEL_PROFILES[cfg["profile"]]["vc"] == "vevo2":
                            body["options"] = {
                                "route": cfg["vevo_route"],
                                "target_voice": body["voice_ref"],
                                **vevo_options(cfg, job["chunks"][idx]),
                            }
                        else:
                            body["options"] = {"route": cfg["vc_route"], **vc_options(cfg)}
                        return ask(body, dst, "vc")

                    if not self._vc_part(cfg, part, lambda dst: ask(request, dst), convert):
                        return
                elif not ask(request, part):
                    return
                if not wav_is_complete(part):
                    raise ValueError("WAV")
                job["gen_seconds"] = float(job.get("gen_seconds") or 0.0) + (time.perf_counter() - t_part)
                deliver()
            except (ServerUnavailable, RuntimeError, OSError, ValueError) as exc:
                if cancel.is_set():
                    return
                self._append_log(f"ERROR: {exc}")
                if isinstance(exc, ServerUnavailable):
                    proc = self.server.proc
                    if proc is not None:
                        try:
                            proc.wait(timeout=2)  # al caerse tarda un instante en figurar como cerrado
                        except subprocess.TimeoutExpired:
                            pass
                    if not self.server.running():
                        self._lose_server_batch()
                        return
                reason = tr("audiocpp_server devolvió un error")
                failures[id(job)] = tr(
                    "{reason} en el bloque {idx}/{total}. Abre la consola para ver el detalle.",
                    reason=reason,
                    idx=idx + 1,
                    total=total,
                )

    def _lose_server_batch(self) -> None:
        self._batch_server_lost = True
        self._append_log(tr("Generación interrumpida: el servidor no está disponible."))
        self._post(self._server_lost)

    def _finalize_job(self, job: dict) -> bool:
        """Une los bloques (o mueve el unico bloque) al audio final."""
        cfg = job["cfg"]
        out_dir: Path = cfg["out_dir"]
        text = job["text"]
        parts = [job_part_path(job["dir"], i) for i in range(len(job["chunks"]))]
        final_wav = unique_wav_path(out_dir, text)
        try:
            if len(parts) == 1:
                os.replace(parts[0], final_wav)
            else:
                self._append_log(
                    tr("Uniendo {n} bloques con pausa {pause}s...", n=len(parts), pause=cfg["pause"])
                )
                concat_wavs_with_pause(
                    cfg["ffmpeg"],
                    parts,
                    cfg["pause"],
                    final_wav,
                    job["dir"],
                    wav_sample_rate(parts[0]),
                    cfg["out_format"],
                )
        except Exception:
            try:
                final_wav.unlink(missing_ok=True)  # no dejar un audio final a medias
            except OSError:
                pass
            raise
        job["delivered"] = True
        if cfg.get("test_seed_file"):
            self._record_test_seed(job, final_wav)
        seconds = float(job.get("gen_seconds") or 0.0)
        seeds = job.get("seeds") or []
        self._tag_final_wav(job, final_wav, text, seconds, seeds)
        result = speed(wav_duration_seconds(final_wav), seconds)
        self._post(lambda: self._set_speed(result))
        self._record_audio_preview(out_dir, final_wav.name, text, seconds=seconds, seeds=seeds)
        if cfg.get("voice_mode") == "design":
            self._post(self._show_design_hint)
        if seconds > 0:
            self._append_log(
                tr(
                    "Tiempo de generación: {secs} s · semilla {seed}",
                    secs=f"{seconds:.1f}",
                    seed=format_seed_label(seeds),
                )
            )
        self._append_log(tr("Archivo final: {path}", path=final_wav))
        return True

    def _tag_final_wav(self, job: dict, wav: Path, text: str, seconds: float, seeds) -> None:
        """Guarda en el propio WAV el texto usado, la semilla y el tiempo (si falla, el audio queda igual)."""
        cfg = job["cfg"]
        details = [f"Semilla: {format_seed_label(seeds)}"]
        if seconds > 0:
            details.append(f"Tiempo de generación: {seconds:.1f} s")
        for label, key in SAMPLING_TAGS:
            if cfg.get(key) is not None:
                details.append(f"{label}: {cfg[key]}")
        model = cfg.get("model_label") or model_short_name(str(cfg.get("model_file") or ""))
        if model:
            details.append(f"Modelo: {model}")
        if cfg.get("language"):
            details.append(f"Idioma: {cfg['language']}")
        if cfg.get("instructions"):
            details.append("Instrucciones de voz: " + re.sub(r"\s+", " ", str(cfg["instructions"])).strip())
        comment = "\n".join(details) + "\nTexto:\n" + text.strip()
        try:
            write_wav_tags(
                cfg["ffmpeg"],
                wav,
                {
                    "title": first_n_words(text, 8),
                    "comment": comment,
                    "ISBJ": cfg.get("instructions", ""),
                    "date": time.strftime("%Y-%m-%d"),
                },
            )
        except Exception as exc:
            self._append_log(tr("Aviso: no se pudieron guardar los metadatos en el audio ({exc}).", exc=exc))

    def _deliver_ready(self, jobs: list[dict], failures: dict[int, str], ok_jobs: set[int]) -> None:
        """Entrega cada audio en cuanto tiene todos sus bloques, sin esperar al resto del lote."""
        for job in jobs:
            if job.get("delivered") or id(job) in failures:
                continue
            completed = [
                job_part_path(job["dir"], i)
                for i in range(len(job["chunks"]))
                if wav_is_complete(job_part_path(job["dir"], i))
            ]
            if len(completed) < len(job["chunks"]):
                # Actualiza el factor de tiempo real con cada bloque ya medible.
                if completed and job.get("gen_seconds") and len(completed) != job.get("measured"):
                    job["measured"] = len(completed)
                    duration = sum(wav_duration_seconds(p) or 0 for p in completed)
                    value = speed(duration, job["gen_seconds"])
                    self._post(lambda v=value: self._set_speed(v))
                continue
            try:
                self._finalize_job(job)
                ok_jobs.add(id(job))
                (job["dir"] / JOB_MANIFEST).unlink(missing_ok=True)
            except Exception as exc:
                failures[id(job)] = str(exc)
                self._append_log(f"ERROR: {exc}")
            self._post(self._refresh_library)

    def _run_batch_worker(self, jobs: list[dict]) -> None:
        cfg0 = jobs[0]["cfg"]
        out_dir: Path = cfg0["out_dir"]
        temp_root = out_dir / TEMP_ROOT_NAME
        failures: dict[int, str] = {}
        ok_jobs: set[int] = set()

        try:
            temp_root.mkdir(parents=True, exist_ok=True)
            for job in jobs:
                self._stage_retry(job)
                self._write_manifest(job)

            self._append_log(
                tr(
                    "Modelo: {label} ({file}) en {folder}",
                    label=MODEL_PROFILES[cfg0["profile"]]["label"],
                    file=cfg0["model_file"],
                    folder=cfg0["model"],
                )
            )
            total_parts = sum(len(j["chunks"]) for j in jobs)
            pending = self._missing_parts(jobs)
            reused = total_parts - len(pending)
            if reused:
                self._append_log(
                    tr(
                        "Se reutilizan {reused} bloque(s) ya generados; faltan {pending}.",
                        reused=reused,
                        pending=len(pending),
                    )
                )
            self._gen_total = len(pending)
            self._gen_part = 1

            def deliver() -> None:
                self._deliver_ready(jobs, failures, ok_jobs)

            if pending and not self.cancel_event.is_set():
                self._run_server_parts(pending, failures, deliver)

            for job in jobs:
                if job["dir"].exists() and not job.get("delivered"):
                    try:
                        self._write_manifest(job)
                    except OSError:
                        pass

            fresh = [j for j in jobs if "final_seed" in j and not j["cfg"].get("test_seed_file")]
            if fresh and not self.cancel_event.is_set() and not self._batch_server_lost:
                self._post(lambda job=fresh[-1]: self._advance_seed(job))

            if self.cancel_event.is_set():
                self._append_log(tr("Ejecucion cancelada por el usuario."))
            else:
                deliver()  # bloques que ya estaban hechos (trabajos reanudados)
                for job in jobs:
                    if job.get("delivered") or id(job) in failures or self._batch_server_lost:
                        continue  # la caida del servidor ya se avisa
                    missing = [
                        i + 1
                        for i in range(len(job["chunks"]))
                        if not wav_is_complete(job_part_path(job["dir"], i))
                    ]
                    failures[id(job)] = tr("faltan los bloques {list}.", list=", ".join(map(str, missing)))
                    self._append_log(f"ERROR: {failures[id(job)]}")

        except Exception as exc:
            self._append_log(f"ERROR: {exc}")
            for job in jobs:
                if id(job) not in ok_jobs and not job.get("delivered"):
                    failures.setdefault(id(job), str(exc))
        finally:
            cancelled = self.cancel_event.is_set()
            all_ok = (not cancelled) and not failures and len(ok_jobs) == len(jobs)
            final_info = None
            if all_ok:
                final_info = (time.perf_counter() - cfg0["t0"], len(jobs))
            self._post(lambda info=final_info: self._finish_timer(info))
            try:
                notice = self._failure_notice(jobs, failures)
                for job in jobs:
                    self._settle_job_dir(job)
                if notice:
                    self._post(lambda m=notice: self.modals.showerror(tr("Error de generacion"), m))
                if cfg0.get("cleanup_temp", True):
                    self._sweep_temp(out_dir)
            except Exception as exc:
                self._append_log(tr("Aviso al cerrar el trabajo: {exc}", exc=exc))
            self._post(lambda js=jobs: self._release_jobs(js))
            self._post(self._refresh_library)
            self._post(lambda ok=all_ok: self._on_job_done(ok))
