import random
import tkinter as tk
from pathlib import Path
from tkinter import ttk

from voice_ai.audio_processing import wav_is_complete
from voice_ai.jobs import job_part_path
from voice_ai.server import remove_tree
from voice_ai.text import first_n_words, split_text_chunks
from voice_ai.translations import tr


class DialogMixin:
    def _open_queue_dialog(self) -> None:
        if not self.job_queue or self._qd:
            return
        t = self._t()
        win = tk.Toplevel(self)
        win.withdraw()  # se muestra ya colocada en el centro
        win.title(tr("Textos en cola"))
        win.configure(bg=t["bg"])
        win.minsize(640, 480)
        card = ttk.Frame(win, style="Card.TFrame", padding=16)
        card.pack(fill=tk.BOTH, expand=True)
        ttk.Label(card, text=tr("Textos en cola"), style="Section.TLabel").pack(anchor=tk.W, pady=(0, 10))

        def button(parent, text, command, style="Ghost.TButton"):
            return ttk.Button(parent, text=tr(text), style=style, command=command)

        def framed(parent):
            wrap = tk.Frame(parent, highlightthickness=0, bd=0, padx=1, pady=1, bg=t["border"])
            scroll = ttk.Scrollbar(wrap, orient=tk.VERTICAL)
            scroll.pack(side=tk.RIGHT, fill=tk.Y)
            return wrap, scroll

        bottom = ttk.Frame(card, style="Card.TFrame")
        bottom.pack(side=tk.BOTTOM, fill=tk.X, pady=(12, 0))
        button(bottom, "Vaciar la cola", self._qd_empty, "Danger.TButton").pack(side=tk.LEFT)
        button(bottom, "Cerrar", self._qd_close).pack(side=tk.RIGHT)
        save_btn = button(bottom, "Guardar cambios", self._qd_save, "Accent.TButton")
        save_btn.pack(side=tk.RIGHT, padx=(0, 6))

        list_wrap, list_scroll = framed(card)
        list_wrap.pack(fill=tk.X)
        lb = tk.Listbox(
            list_wrap,
            height=7,
            font=("Segoe UI", 10),
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            selectborderwidth=0,
            activestyle="none",
            exportselection=False,
            bg=t["input"],
            fg=t["fg"],
            selectbackground=t["select"],
            selectforeground=t["fg"],
            yscrollcommand=list_scroll.set,
        )
        lb.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        list_scroll.configure(command=lb.yview)

        actions = ttk.Frame(card, style="Card.TFrame")
        actions.pack(fill=tk.X, pady=(8, 8))
        up_btn = button(actions, "Subir", lambda: self._qd_move(-1))
        up_btn.pack(side=tk.LEFT)
        down_btn = button(actions, "Bajar", lambda: self._qd_move(1))
        down_btn.pack(side=tk.LEFT, padx=(6, 0))
        del_btn = button(actions, "Quitar", self._qd_delete, "Danger.TButton")
        del_btn.pack(side=tk.LEFT, padx=(6, 0))

        note = ttk.Label(card, style="Muted.TLabel", wraplength=720, justify=tk.LEFT)
        note.pack(side=tk.BOTTOM, anchor=tk.W, pady=(8, 0))
        text_wrap, text_scroll = framed(card)
        text_wrap.pack(fill=tk.BOTH, expand=True)
        area = tk.Text(
            text_wrap,
            height=8,
            wrap=tk.WORD,
            font=("Segoe UI", 11),
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            padx=12,
            pady=10,
            undo=True,
            bg=t["input"],
            fg=t["fg"],
            insertbackground=t["fg"],
            selectbackground=t["select"],
            selectforeground=t["fg"],
            yscrollcommand=text_scroll.set,
        )
        area.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        text_scroll.configure(command=area.yview)

        self._qd = {
            "win": win,
            "lb": lb,
            "text": area,
            "note": note,
            "job": None,
            "buttons": (up_btn, down_btn, del_btn),
            "save": save_btn,
        }
        lb.bind("<<ListboxSelect>>", self._qd_on_select)
        win.protocol("WM_DELETE_WINDOW", self._qd_close)
        win.bind("<Escape>", lambda _e: self._qd_close())
        self._qd_load(self.job_queue[0])
        self._qd_fill()

        self.modals.show(win, focus=area, size=(820, 600))

    def _qd_position(self, job: dict | None) -> int:
        """Posicion del trabajo en la cola (-1 si ya no esta)."""
        return next((i for i, other in enumerate(self.job_queue) if other is job), -1)

    def _qd_fill(self) -> None:
        lb = self._qd["lb"]
        top = lb.yview()[0]
        lb.delete(0, tk.END)
        for number, job in enumerate(self.job_queue, 1):
            line = tr(
                "{n}.  {text}  ·  {words} palabras",
                n=number,
                text=first_n_words(job["text"], 10),
                words=len(job["text"].split()),
            )
            if job["resumed"]:
                line += tr("  ·  reanudar")
            lb.insert(tk.END, f"  {line}")
        lb.yview_moveto(top)
        idx = self._qd_position(self._qd["job"])
        if idx >= 0:
            lb.selection_set(idx)
            lb.see(idx)

    def _qd_load(self, job: dict | None, note: str = "") -> None:
        """Muestra el texto de un trabajo en el editor de la ventana (None = ninguno)."""
        self._qd["job"] = job
        area = self._qd["text"]
        editable = job is not None and not job["resumed"]
        area.configure(state=tk.NORMAL)
        area.delete("1.0", tk.END)
        if job is not None:
            area.insert("1.0", job["text"])
        area.edit_reset()
        area.configure(state=tk.NORMAL if editable else tk.DISABLED)
        for btn in self._qd["buttons"]:
            btn.configure(state=tk.NORMAL if job is not None else tk.DISABLED)
        self._qd["save"].configure(state=tk.NORMAL if editable else tk.DISABLED)
        if not note:
            if job is not None and job["resumed"]:
                note = tr("Este texto se está reanudando: se puede mover o quitar, pero no editar.")
            else:
                note = tr("Los cambios se guardan con «Guardar cambios», al elegir otro texto o al cerrar.")
        self._qd["note"].configure(text=note)

    def _qd_edited(self) -> str | None:
        """Texto del editor si es distinto del guardado en el trabajo; si no, None."""
        job = self._qd.get("job")
        if job is None or job["resumed"]:
            return None
        text = self._qd["text"].get("1.0", "end-1c").strip()
        return text if text != job["text"].strip() else None

    def _qd_save(self) -> bool:
        """Guarda lo editado y vuelve a dividirlo en bloques. False si no se pudo."""
        text = self._qd_edited()
        if text is None:
            return True
        job = self._qd["job"]
        if not text:
            self.modals.showwarning(
                tr("Aviso"),
                tr("El texto no puede quedar vacío. Usa «Quitar» si no lo quieres."),
            )
            return False
        cfg = job["cfg"]
        chunks = (
            split_text_chunks(text, words_per_chunk=cfg["words_per_chunk"], tag_chunk=cfg["tag_chunk"])
            if cfg["longform"]
            else [text]
        )
        if not chunks or not self._check_environment(cfg, len(chunks)):
            return False
        job["text"], job["chunks"] = text, chunks
        if job["seeds"] and not cfg.get("test_seed_file"):
            job["seeds"] = None
        if job["seeds"]:  # prueba de semillas: la misma semilla en todos los bloques
            job["seeds"] = [job["seeds"][0]] * len(chunks)
        if self._qd:
            self._qd_fill()
        return True

    def _qd_on_select(self, _event=None) -> None:
        sel = self._qd["lb"].curselection()
        if not sel or sel[0] >= len(self.job_queue):
            return
        job = self.job_queue[sel[0]]
        if job is self._qd["job"]:
            return
        if not self._qd_save():
            self._qd_fill()  # vuelve a marcar el que se estaba editando
            return
        self._qd_load(job)
        self._qd_fill()

    def _qd_move(self, step: int) -> None:
        if not self._qd_save():
            return
        idx = self._qd_position(self._qd["job"])
        new = idx + step
        if idx < 0 or not 0 <= new < len(self.job_queue):
            return
        queue_ = self.job_queue
        queue_[idx], queue_[new] = queue_[new], queue_[idx]
        self._qd_fill()

    def _qd_delete(self) -> None:
        job = self._qd["job"]
        if job is None:
            return
        ok = self.modals.askyesno(
            tr("Quitar"),
            tr("¿Quitar este texto de la cola?\n\n{text}", text=first_n_words(job["text"], 12)),
        )
        if not self._qd:
            return
        idx = self._qd_position(job)  # la cola puede haber avanzado mientras se preguntaba
        if not ok or idx < 0:
            return
        del self.job_queue[idx]
        self._drop_queued_job(job)
        if not self.job_queue:
            self._qd_destroy()
        else:
            self._qd_load(self.job_queue[min(idx, len(self.job_queue) - 1)])
        self._sync_gen_buttons()
        self._refresh_pending_jobs()

    def _qd_empty(self) -> None:
        if not self.job_queue:
            return
        ok = self.modals.askyesno(
            tr("Vaciar la cola"),
            tr("¿Quitar los {n} textos de la cola?", n=len(self.job_queue)),
        )
        if not self._qd:
            return
        if ok:
            self._qd_destroy()
            self._clear_job_queue()

    def _qd_sync(self) -> None:
        """Refresca la ventana cuando la cola cambia desde fuera (p. ej. empieza el siguiente)."""
        if not self._qd:
            return
        job = self._qd["job"]
        if job is None or self._qd_position(job) >= 0:
            self._qd_fill()
            return
        edited = self._qd_edited()
        if edited:
            self.clipboard_clear()
            self.clipboard_append(edited)
            note = tr(
                "Ese texto empezó a generarse antes de guardar: tu versión editada está en el portapapeles."
            )
        else:
            note = tr("El texto que estabas viendo ya empezó a generarse.")
        self._qd_load(self.job_queue[0] if self.job_queue else None, note)
        self._qd_fill()

    def _qd_close(self) -> None:
        if not self._qd:
            return
        if not self._qd_save():
            if not self.modals.askyesno(
                tr("Cerrar"),
                tr("Los cambios no se han guardado. ¿Cerrar de todos modos?"),
            ):
                return
        self._qd_destroy()

    def _qd_destroy(self) -> None:
        win = self._qd.get("win")
        self._qd = {}
        if win is not None:
            self.modals.close(win)

    def _open_resume_dialog(self) -> None:
        self._refresh_pending_jobs()
        if not self.pending_jobs:
            self.modals.showinfo(tr("Reanudar"), tr("No hay generaciones a medias."))
            return
        win = self._rd.get("win")
        if win is not None and win.winfo_exists():
            win.lift()
            return
        t = self._t()
        win = tk.Toplevel(self)
        win.withdraw()
        win.title(tr("Generaciones a medias"))
        win.configure(bg=t["bg"])
        win.minsize(640, 420)
        card = ttk.Frame(win, style="Card.TFrame", padding=16)
        card.pack(fill=tk.BOTH, expand=True)
        ttk.Label(card, text=tr("Generaciones a medias"), style="Section.TLabel").pack(anchor=tk.W)
        ttk.Label(
            card,
            text=tr(
                "Los bloques ya generados se conservan. «Continuar» solo genera los que faltan y une el "
                "audio, con los ajustes originales de ese trabajo. «Regenerar» repite el bloque elegido con "
                "una semilla nueva."
            ),
            style="Muted.TLabel",
            wraplength=720,
            justify=tk.LEFT,
        ).pack(anchor=tk.W, pady=(4, 10))
        job_var = tk.StringVar()
        cb = ttk.Combobox(card, textvariable=job_var, state="readonly")
        cb.pack(fill=tk.X, pady=(0, 10))
        cb.bind("<<ComboboxSelected>>", lambda _e: self._rd_fill_blocks())
        self._tip(cb, "Generación a medias que quieres gestionar.")

        btns = ttk.Frame(card, style="Card.TFrame")
        btns.pack(side=tk.BOTTOM, fill=tk.X, pady=(12, 0))
        wrap = tk.Frame(card, highlightthickness=0, bd=0, padx=1, pady=1, bg=t["border"])
        wrap.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        lb = tk.Listbox(
            wrap,
            font=("Segoe UI", 10),
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            selectborderwidth=0,
            activestyle="none",
            exportselection=False,
            bg=t["input"],
            fg=t["fg"],
            selectbackground=t["select"],
            selectforeground=t["fg"],
        )
        scroll = ttk.Scrollbar(wrap, orient=tk.VERTICAL, command=lb.yview)
        lb.configure(yscrollcommand=scroll.set)
        lb.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._tip(lb, "Bloques de la generación: ✓ ya generado, ✗ pendiente.")
        scroll.pack(side=tk.RIGHT, fill=tk.Y)

        self._tip(
            ttk.Button(btns, text=tr("Cerrar"), style="Ghost.TButton", command=self._rd_close),
            "Cierra esta ventana.",
        ).pack(side=tk.RIGHT)
        self._tip(
            ttk.Button(btns, text=tr("Continuar"), style="Accent.TButton", command=self._rd_continue),
            "Genera solo los bloques que faltan y une el audio.",
        ).pack(side=tk.RIGHT, padx=(0, 6))
        self._tip(
            ttk.Button(btns, text=tr("Regenerar bloque"), style="Ghost.TButton", command=self._rd_regenerate),
            "Repite el bloque seleccionado con una semilla nueva y une el audio.",
        ).pack(side=tk.RIGHT, padx=(0, 6))
        self._tip(
            ttk.Button(btns, text=tr("Escuchar bloque"), style="Ghost.TButton", command=self._rd_listen),
            "Reproduce el bloque seleccionado.",
        ).pack(side=tk.RIGHT, padx=(0, 6))
        self._tip(
            ttk.Button(btns, text=tr("Descartar"), style="Danger.TButton", command=self._rd_discard),
            "Borra los bloques ya generados de esta generación.",
        ).pack(side=tk.LEFT)

        self._rd = {"win": win, "cb": cb, "var": job_var, "lb": lb, "job_key": None}
        win.protocol("WM_DELETE_WINDOW", self._rd_close)
        win.bind("<Escape>", lambda _e: self._rd_close())
        self._rd_fill()
        self.modals.show(win, focus=lb, size=(780, 540))

    def _rd_close(self) -> None:
        win = self._rd.get("win")
        self._rd = {}
        if win is not None:
            self.modals.close(win)

    def _rd_alive(self) -> bool:
        win = self._rd.get("win")
        return win is not None and bool(win.winfo_exists())

    def _sync_resume_dialog(self) -> None:
        if not self._rd_alive():
            return
        if not self.pending_jobs:
            self._rd_close()
            return
        self._rd_fill()

    def _rd_selected_job(self) -> dict | None:
        cb = self._rd.get("cb")
        if cb is None:
            return None
        idx = cb.current()
        return self.pending_jobs[idx] if 0 <= idx < len(self.pending_jobs) else None

    def _rd_fill(self) -> None:
        cb = self._rd["cb"]
        keep = self._rd.get("job_key")
        cb.configure(
            values=[
                tr(
                    "{text}  ·  {done}/{total} bloques",
                    text=first_n_words(j["text"], 7),
                    done=j["done"],
                    total=len(j["chunks"]),
                )
                for j in self.pending_jobs
            ]
        )
        idx = 0
        for i, job in enumerate(self.pending_jobs):
            if self._dir_key(job["dir"]) == keep:
                idx = i
                break
        cb.current(idx)
        self._rd_fill_blocks()

    def _rd_fill_blocks(self) -> None:
        lb = self._rd["lb"]
        sel = lb.curselection()
        lb.delete(0, tk.END)
        job = self._rd_selected_job()
        if job is None:
            return
        self._rd["job_key"] = self._dir_key(job["dir"])
        for i, chunk in enumerate(job["chunks"]):
            ok = wav_is_complete(job_part_path(job["dir"], i))
            lb.insert(tk.END, f"  {'✓' if ok else '✗'}  {i + 1:02d}  ·  {first_n_words(chunk, 10)}")
        if sel and sel[0] < lb.size():
            lb.selection_set(sel[0])

    def _rd_block_index(self) -> int | None:
        sel = self._rd["lb"].curselection()
        if not sel:
            self.modals.showinfo(
                tr("Bloques"),
                tr("Selecciona un bloque de la lista."),
            )
            return None
        return int(sel[0])

    def _rd_listen(self) -> None:
        job = self._rd_selected_job()
        idx = self._rd_block_index() if job is not None else None
        if job is None or idx is None:
            return
        part = job_part_path(job["dir"], idx)
        if not wav_is_complete(part):
            self.modals.showinfo(
                tr("Bloques"),
                tr("Ese bloque todavia no se ha generado."),
            )
            return
        self._stop_playback(reset_pos=True)
        if self._prepare_player_source(part):
            self._play_from(0.0)

    def _rd_regenerate(self) -> None:
        job = self._rd_selected_job()
        idx = self._rd_block_index() if job is not None else None
        if job is None or idx is None:
            return
        if not self.modals.askyesno(
            tr("Regenerar bloque"),
            tr(
                "Se repetira el bloque {n} con una semilla nueva y despues se unira el audio.\n¿Continuar?",
                n=idx + 1,
            ),
        ):
            return
        part = job_part_path(job["dir"], idx)
        if self.player_source_wav == part:
            self._stop_playback(reset_pos=True)
            self.player_source_wav = None
        retry = dict(job, seeds=list(job["seeds"]), cfg=dict(job["cfg"]), retry_index=idx)
        retry["seeds"][idx] = random.randint(1, 2_147_483_647)
        self._resume_job(retry)

    def _rd_continue(self) -> None:
        job = self._rd_selected_job()
        if job is not None:
            self._resume_job(job)

    def _rd_discard(self) -> None:
        job = self._rd_selected_job()
        if job is None:
            return
        if not self.modals.askyesno(
            tr("Descartar"),
            tr(
                "Se borraran los {done} bloques ya generados de:\n{text}\n¿Descartar?",
                done=job["done"],
                text=first_n_words(job["text"], 10),
            ),
        ):
            return
        if self.player_source_wav is not None and self._dir_key(
            self.player_source_wav.parent
        ) == self._dir_key(job["dir"]):
            self._stop_playback(reset_pos=True)
            self.player_source_wav = None
        remove_tree(job["dir"])
        self._refresh_pending_jobs()

    def _resume_job(self, job: dict) -> None:
        """Continua un trabajo a medias: reutiliza sus bloques y genera solo los que faltan."""
        cfg = job["cfg"]
        cfg["out_dir"] = Path(cfg["out_dir"])
        try:
            cfg["server_port"] = self._server_port()  # el puerto actual, no el del manifiesto
        except ValueError as exc:
            self.modals.showwarning(tr("Revisa los parametros"), str(exc))
            return
        if not self._check_environment(cfg, len(job["chunks"])):
            return
        self._rd_close()
        self._active_job_dirs.add(self._dir_key(job["dir"]))
        if self.is_running:
            self.job_queue.append(job)
            self._sync_gen_buttons()
            self._append_log(
                tr(
                    "En cola (reanudar, n.º {n}): {text}",
                    n=len(self.job_queue),
                    text=first_n_words(job["text"], 8),
                )
            )
            self._refresh_pending_jobs()
            return
        self._launch_batch([job])
