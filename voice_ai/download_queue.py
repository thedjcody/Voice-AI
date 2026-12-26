"""Cola FIFO de modelos. El hilo de la interfaz conserva todo el estado visible."""

import threading
import time
from dataclasses import dataclass, field

from voice_ai import downloads
from voice_ai.catalog import size_bytes


@dataclass
class Transfer:
    name: str
    total: int
    cancel: threading.Event = field(default_factory=threading.Event)
    state: str = "En espera"
    done: int = 0
    speed: float = 0
    started: float = 0
    initial: int | None = None
    pause: bool = False


class DownloadQueue:
    def __init__(self, post, changed):
        self.post = post
        self.changed = changed
        self.tasks: dict[str, Transfer] = {}
        self.last = None
        self.active = None
        self.closed = False

    def add(self, name):
        if self.closed or name in self.tasks or downloads.installed(name):
            return
        self.tasks[name] = Transfer(name, size_bytes(name))
        self._advance()

    def cancel(self, name, *, pause=False):
        task = self.tasks.get(name)
        if task is None:
            return
        if task is self.active:
            task.pause = pause
            task.state = "Pausando…" if pause else "Cancelando…"
            task.cancel.set()
        else:
            del self.tasks[name]
        self.changed(True)

    def shutdown(self):
        self.closed = True
        if self.active:
            self.active.cancel.set()

    def _advance(self):
        if self.closed:
            return
        if not self.active and self.tasks:
            self.active = next(iter(self.tasks.values()))
            self.active.started = time.monotonic()
            self.active.state = "Descargando"
            threading.Thread(target=self._work, args=(self.active,), daemon=True).start()
        self.changed(True)

    def _work(self, task):
        def report(done, total, verifying):
            self.post(lambda: self._progress(task, done, verifying))

        result, error = "Modelo instalado", ""
        try:
            downloads.install(task.name, task.cancel, report)
        except downloads.Cancelled:
            result = "Descarga pausada" if task.pause else "Descarga cancelada"
            if not self.closed and not task.pause:
                try:
                    downloads.remove(task.name, partial=True)
                except (OSError, ValueError) as exc:
                    error = str(exc)
        except Exception as exc:
            result, error = "Descarga interrumpida", str(exc)
        self.post(lambda: self._finish(task, result, error))

    def _progress(self, task, done, verifying):
        if self.active is not task or task.cancel.is_set():
            return
        if task.initial is None:
            task.initial = done
        task.state = "Verificando" if verifying else "Descargando"
        task.done = done
        task.speed = max(0, done - task.initial) / max(0.1, time.monotonic() - task.started) / 1e6
        self.changed(False)

    def _finish(self, task, result, error):
        self.last = (task.name, result, error)
        self.tasks.pop(task.name)
        self.active = None
        self._advance()
