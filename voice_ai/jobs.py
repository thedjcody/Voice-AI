import json
import os
import shutil
import tkinter as tk
import uuid
from pathlib import Path

from voice_ai.audio_processing import wav_is_complete
from voice_ai.config import DEFAULT_OUT_DIR, JOB_MANIFEST, TEMP_ROOT_NAME
from voice_ai.server import remove_tree
from voice_ai.text import first_n_words
from voice_ai.translations import tr


def job_part_path(job_dir: Path, idx: int) -> Path:
    return job_dir / f"part_{idx + 1:02d}.wav"


class JobsMixin:
    def _write_manifest(self, job: dict) -> None:
        """Guarda lo necesario para reanudar el trabajo: texto, bloques, semillas y ajustes."""
        cfg = {k: v for k, v in job["cfg"].items() if k != "t0"}
        data = {
            "version": 1,
            "created": job["created"],
            "text": job["text"],
            "chunks": job["chunks"],
            "seeds": job["seeds"],
            "gen_seconds": float(job.get("gen_seconds") or 0.0),
            "cfg": cfg,
        }
        job["dir"].mkdir(parents=True, exist_ok=True)
        target = job["dir"] / JOB_MANIFEST
        tmp = job["dir"] / (JOB_MANIFEST + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        os.replace(tmp, target)

    def _scan_pending_jobs(self) -> list[dict]:
        """Trabajos a medias de la carpeta de salida: tienen manifiesto incluso cuando todavía no se completó un bloque."""
        out_dir = Path(self.out_dir_var.get().strip() or DEFAULT_OUT_DIR)
        root = out_dir / TEMP_ROOT_NAME
        found: list[dict] = []
        if not root.is_dir():
            return found
        for manifest in sorted(root.glob(f"job_*/{JOB_MANIFEST}")):
            job_dir = manifest.parent
            if self._dir_key(job_dir) in self._active_job_dirs:
                continue
            try:
                data = json.loads(manifest.read_text(encoding="utf-8"))
                chunks = [str(c) for c in data["chunks"]]
                seeds = [int(x) for x in data["seeds"]]
                cfg = dict(data["cfg"])
                text = str(data["text"])
                elapsed = float(data.get("gen_seconds") or 0.0)
            except Exception:
                continue
            if not chunks or len(seeds) != len(chunks):
                continue
            done = sum(1 for i in range(len(chunks)) if wav_is_complete(job_part_path(job_dir, i)))
            cfg["out_dir"] = out_dir
            found.append(
                {
                    "text": text,
                    "chunks": chunks,
                    "seeds": seeds,
                    "gen_seconds": elapsed,
                    "cfg": cfg,
                    "dir": job_dir,
                    "created": str(data.get("created", "")),
                    "resumed": True,
                    "delivered": False,
                    "done": done,
                }
            )
        found.sort(key=lambda j: j["created"], reverse=True)
        return found

    def _refresh_pending_jobs(self) -> None:
        self.pending_jobs = self._scan_pending_jobs()
        if self.pending_jobs:
            first = self.pending_jobs[0]
            label = tr("Reanudar {done}/{total}", done=first["done"], total=len(first["chunks"]))
            if len(self.pending_jobs) > 1:
                label += f" (+{len(self.pending_jobs) - 1})"
            self.resume_btn.configure(text=label)
            if not self._resume_btn_shown:
                self.resume_btn.pack(side=tk.RIGHT, padx=(0, 8), before=self.last_time_label)
                self._resume_btn_shown = True
        elif self._resume_btn_shown:
            self.resume_btn.pack_forget()
            self._resume_btn_shown = False
        self._sync_resume_dialog()

    def _release_jobs(self, jobs: list[dict]) -> None:
        # Una parada no debe consumir los guiones del lote aún sin empezar.
        back = []
        for job in jobs:
            source = job.get("retry_source", job["dir"])
            if job.get("requeue"):
                job.pop("requeue")
                back.append(job)
            else:
                self._active_job_dirs.discard(self._dir_key(source))
        self.job_queue[0:0] = back

    def _stage_retry(self, job: dict) -> None:
        """Prepara una copia de trabajo. Los originales sobreviven a fallos y cancelaciones."""
        if "retry_index" not in job:
            return
        source = job["dir"]
        work = source.with_name("retry_" + uuid.uuid4().hex)
        work.mkdir()
        job.update(retry_source=source, dir=work)
        for i in range(len(job["chunks"])):
            part = job_part_path(source, i)
            if i != job["retry_index"] and wav_is_complete(part):
                shutil.copy2(part, work / part.name)

    def _sweep_temp(self, out_dir: Path) -> None:
        # Elimina solo la raíz vacía. Otra ventana puede estar creando un trabajo.
        try:
            (out_dir / TEMP_ROOT_NAME).rmdir()
        except OSError:
            pass

    def _settle_job_dir(self, job: dict) -> None:
        """Deja la carpeta del trabajo en su estado final: limpia si termino, conserva si quedo a medias."""
        job_dir: Path = job["dir"]
        if "retry_source" in job:
            source = job["retry_source"]
            if job.get("delivered"):
                (source / JOB_MANIFEST).unlink(missing_ok=True)
                if job["cfg"].get("cleanup_temp", True):
                    remove_tree(source)
            remove_tree(job_dir)
            return
        if "retry_index" in job:
            return
        if not job_dir.exists():
            return
        cleanup = bool(job["cfg"].get("cleanup_temp", True))
        manifest = job_dir / JOB_MANIFEST
        done = sum(1 for i in range(len(job["chunks"])) if wav_is_complete(job_part_path(job_dir, i)))
        # Una prueba de semillas detenida no se reanuda: sus bloques sobran.
        stopped_test = self.cancel_event.is_set() and bool(job["cfg"].get("test_seed_file"))
        if (
            not done
            and not job.get("delivered")
            and not job["cfg"].get("test_seed_file")
            and (self.cancel_event.is_set() or self._batch_server_lost)
        ):
            job["requeue"] = True
        if job.get("delivered") or stopped_test:
            try:
                manifest.unlink(missing_ok=True)
            except OSError:
                pass
            if cleanup:
                if remove_tree(job_dir):
                    self._append_log(tr("Temporales eliminados: {path}", path=job_dir))
                else:
                    self._append_log(tr("Aviso al borrar temporales: {exc}", exc=job_dir))
            return
        self._append_log(
            tr(
                "Se conservan {done}/{total} bloques para reanudar: {text}",
                done=done,
                total=len(job["chunks"]),
                text=first_n_words(job["text"], 6),
            )
        )

    def _failure_notice(self, jobs: list[dict], failures: dict[int, str]) -> str:
        failed = [j for j in jobs if id(j) in failures]
        if not failed:
            return ""
        if len(jobs) == 1:
            msg = failures[id(failed[0])]
        else:
            msg = "\n".join(f"• {first_n_words(j['text'], 6)}: {failures[id(j)]}" for j in failed)
        kept = any(
            wav_is_complete(job_part_path(j["dir"], i)) for j in failed for i in range(len(j["chunks"]))
        )
        if kept:
            msg += tr(
                "\n\nLos bloques ya generados se han guardado: usa «Reanudar» para continuar desde donde quedo."
            )
        return msg
