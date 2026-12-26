import threading
import time
import tkinter as tk
from tkinter import ttk

from voice_ai.monitor import monitor
from voice_ai.text import format_mmss
from voice_ai.translations import tr


class StatusMixin:
    def _build_meter(self):
        self.monitor_stop = threading.Event()
        footer = ttk.Frame(self, style="App.TFrame", padding=(24, 6, 24, 14))
        footer.pack(side=tk.BOTTOM, fill=tk.X)
        self.resource_label = ttk.Label(footer, text="CPU  —       RAM  —       VRAM  —", style="Foot.TLabel")
        self.resource_label.pack(side=tk.LEFT)
        self._tip(self.resource_label, "Uso del sistema. VRAM suma todos los adaptadores de Windows.")
        self.speed_label = ttk.Label(footer, style="Speed.TLabel")
        self.speed_label.pack(side=tk.RIGHT)
        self._tip(self.speed_label, "Segundos de audio por segundo de generación. 1× equivale a tiempo real.")
        self._speed_value = "—"
        self._set_speed(self._speed_value)
        threading.Thread(
            target=monitor,
            args=(self.monitor_stop, lambda r: self._post(lambda: self._show_resources(r))),
            daemon=True,
        ).start()

    def _set_speed(self, value):
        self._speed_value = value
        self.speed_label.configure(text=f"{tr('Velocidad')}   {value}")

    def _show_resources(self, r):
        def gib(n):
            return "—" if n is None else f"{n / 2**30:.1f}"

        self.resource_label.configure(
            text=(
                f"CPU   {r.cpu:.0f}%       RAM   {gib(r.used)} / {gib(r.total)} GiB       "
                f"VRAM   {gib(r.dedicated)} GiB       {tr('GPU compartida')}   {gib(r.shared)} GiB"
            )
        )

    def _last_time_label_text(self) -> str:
        info = self._last_time_info
        if not info:
            return tr("Última generación: —")
        elapsed, n_jobs = info
        text = tr("Última generación: {time} ({secs} s)", time=format_mmss(elapsed), secs=f"{elapsed:.1f}")
        if n_jobs > 1:
            text += tr(" · {n} textos", n=n_jobs)
        return text

    def _tick_timer(self) -> None:
        if self._gen_t0 is None:
            return
        elapsed = time.perf_counter() - self._gen_t0
        total = self._gen_total
        part = self._gen_part
        if total:
            text = tr(
                "Generando {part}/{total}: {time}",
                part=max(1, min(part, total)),
                total=total,
                time=format_mmss(elapsed),
            )
        else:
            text = tr("Generando: {time}", time=format_mmss(elapsed))
        self.last_time_label.configure(text=text)
        self._timer_job = self.after(250, self._tick_timer)

    def _finish_timer(self, info) -> None:
        self._gen_t0 = None
        if self._timer_job is not None:
            try:
                self.after_cancel(self._timer_job)
            except Exception:
                pass
            self._timer_job = None
        if info is not None:
            self._last_time_info = info
        self.last_time_label.configure(text=self._last_time_label_text())

    # ------------------------------------------------------------------
    # Alineacion de las tarjetas Guion / Audios
    # ------------------------------------------------------------------

    def _clear_log(self) -> None:
        self.log_area.configure(state=tk.NORMAL)
        self.log_area.delete("1.0", tk.END)
        self.log_area.configure(state=tk.DISABLED)

    def _append_log(self, msg: str) -> None:
        # Hora en la que ocurre el mensaje (no en la que se dibuja), en cada linea con texto.
        stamp = time.strftime("[%H:%M:%S] ")
        text = "\n".join(stamp + line if line.strip() else line for line in str(msg).split("\n"))

        def _write() -> None:
            self.log_area.configure(state=tk.NORMAL)
            self.log_area.insert(tk.END, text + "\n")
            self.log_area.see(tk.END)
            self.log_area.configure(state=tk.DISABLED)

        self._post(_write)

    def _boot_server(self, cfg: dict) -> None:
        """Arranca el servidor en otro hilo; si falla, avisa."""
        epoch = self._server_epoch
        restart = self._restart_server

        def wanted() -> bool:
            return self.server_wanted and epoch == self._server_epoch

        def run() -> None:
            try:
                self.server.start(cfg, wanted, restart=restart)
            except Exception as exc:
                reason = str(exc)
                if wanted():
                    self._append_log(f"ERROR: {reason}")
                    self._post(lambda: self._server_lost(reason) if wanted() else None)
            else:
                self._post(lambda: self._server_started() if wanted() else None)

        threading.Thread(target=run, daemon=True).start()

    def _server_started(self) -> None:
        """Avisa (texto y sonido elegido) una sola vez por cada servidor que arranca."""
        self._boot_signature = None
        proc = self.server.proc
        if (
            proc is not None
            and proc is not self._announced_server
            and self.server_wanted
            and self.server.ready
        ):
            self._announced_server = proc
            self._server_notice_until = time.time() + 8
            self._append_log(tr("Servidor iniciado"))
            self._play_notify_sound()
        self._sync_server_btn()
        if self._waiting_server:
            self._on_job_done(False)

    def _request_server(self, cfg, *, restart=False):
        signature = self.server._plan(cfg)[3]
        if not restart and self.server_wanted and signature == self._boot_signature:
            return
        self.server_wanted = True
        self._server_epoch += 1
        self._boot_signature = signature
        self._restart_server = restart
        self._boot_server(cfg)
        self._sync_server_btn()

    def _on_server_button(self) -> None:
        if self.server_wanted:
            if self.is_running:
                if not self.modals.askyesno(
                    tr("Apagar servidor"), tr("Hay una generación en curso. ¿Detenerla y apagar el servidor?")
                ):
                    return
                if self.is_running:
                    self._stop_generation()
            self._waiting_server = False
            self._next_server = None
            self._boot_signature = None
            self.server_wanted = False
            self._server_epoch += 1
            self.server.stop()
            self._append_log(tr("Servidor apagado."))
            self._sync_server_btn()
            return
        self._load_selected_server()

    def _load_selected_server(self):
        try:
            cfg = self._collect_settings(require_instructions=False)
        except ValueError as exc:
            self.modals.showwarning(tr("Revisa los parametros"), str(exc))
            return
        # La descripción de la voz se envía con cada petición de generación.
        if not self._resolve_model(cfg):
            return
        if self.is_running or (self._waiting_server and self.job_queue):
            # Una petición ya en cola sigue necesitando su propio modelo.
            self._next_server = cfg
        else:
            self._next_server = None
            self._request_server(cfg, restart=True)

    def _server_lost(self, reason: str = "") -> None:
        """Se cayo o no arranco: apaga, detiene la cola y avisa una sola vez."""
        if not self.server_wanted or self._closing:
            return
        self.server_wanted = False
        self._waiting_server = False
        self._boot_signature = None
        self._server_epoch += 1
        self.server.stop()
        message = (
            tr("No se pudo iniciar el servidor.") + "\n" + reason
            if reason
            else tr("El servidor se ha cerrado inesperadamente.")
        )
        if self.is_running or self.job_queue:
            self._halt_queue = True
            message += "\n\n" + tr(
                "La generación y la cola quedan detenidas. Los bloques terminados se conservan (botón «Reanudar»)."
            )
        self._append_log(message)
        self._sync_server_btn()
        self.modals.showwarning(tr("Servidor caído"), message)

    def _sync_server_btn(self) -> None:
        if "server_btn" not in self.__dict__:
            return
        starting = self.server_wanted and (self._boot_signature is not None or not self.server.ready)
        on = self.server_wanted and not starting and self.server.running()
        self.mode_pill.configure(
            foreground=self._t()["good" if on else "accent" if starting else "danger"],
            text="●   "
            + (tr("Servidor") if on else tr("Conectando…") if starting else tr("Servidor apagado"))
        )
        self.server_btn.configure(
            text=tr("Apagar servidor" if on else "Iniciar servidor"),
            style="Danger.TButton" if on else "Ghost.TButton",
            state=tk.DISABLED if starting else tk.NORMAL,
        )
        if self._gen_t0 is None:
            if starting:
                text = tr("Iniciando servidor…")
            elif on and time.time() < self._server_notice_until:
                text = tr("Servidor iniciado")
            else:
                text = self._last_time_label_text()
            self.last_time_label.configure(text=text)

    def _poll_server(self) -> None:
        """Cada segundo comprueba que el servidor siga vivo."""
        if self._closing:
            return
        self.after(1000, self._poll_server)
        if (
            self.server_wanted
            and self._boot_signature is None
            and self.server.ready
            and not self.server.running()
        ):
            self._server_lost()
        self._sync_server_btn()
