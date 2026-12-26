import base64
import http.client
import json
import os
import shutil
import signal
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from voice_ai.config import DATA, DEFAULT_SERVER_PORT, NO_WINDOW
from voice_ai.models import (
    MODEL_PROFILES,
    drama3_session_options,
    engine_process_options,
    model_session_options,
    synthesis_task,
)
from voice_ai.translations import tr


class ServerUnavailable(Exception):
    """El servidor no arranca o no responde."""


def port_is_free(port: int) -> bool:
    """True si nadie escucha en 127.0.0.1:port y se puede abrir."""
    with socket.socket() as probe:
        probe.settimeout(0.5)
        if probe.connect_ex(("127.0.0.1", port)) == 0:
            return False  # ya hay un programa respondiendo ahi
    try:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", port))
    except OSError:  # ocupado o reservado por el sistema
        return False
    return True


SERVER_CONFIG_NAME = "voice_ai_server.json"  # identifica los servidores lanzados por este programa


def find_orphan_servers() -> list[int]:
    """PID de los audiocpp_server lanzados por este programa que siguen vivos sin su programa (solo Windows).

    No incluye servidores abiertos a mano ni el de otra ventana del programa que siga en marcha.
    """
    if os.name != "nt":
        return []
    script = (
        "$all = Get-CimInstance Win32_Process; "
        "$all | Where-Object { $_.Name -eq 'audiocpp_server.exe' -and "
        f"$_.CommandLine -like '*{str(DATA).replace(chr(39), chr(39) * 2)}\\*_{SERVER_CONFIG_NAME}*' }} | "
        "ForEach-Object { $s = $_; "
        "$parent = $all | Where-Object { $_.ProcessId -eq $s.ParentProcessId -and "
        "$_.CreationDate -le $s.CreationDate }; "
        "if (-not $parent) { $s.ProcessId } }"
    )
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=30,
            creationflags=NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    return [int(line) for line in result.stdout.split() if line.isdigit()]


def remove_tree(path: Path) -> bool:
    """Borra una carpeta temporal; reintenta porque Windows o el antivirus pueden retener un archivo un instante."""
    for _ in range(8):
        shutil.rmtree(path, ignore_errors=True)
        if not path.exists():
            return True
        time.sleep(0.25)
    return False


class AudioServer:
    """audiocpp_server en segundo plano: el modelo queda cargado hasta llamar a stop()."""

    def __init__(self, log) -> None:
        self._log = log
        self.proc: subprocess.Popen | None = None
        self.ready = False  # True desde que responde; si el proceso muere sigue True hasta stop()
        self._config_file = None
        self._signature = ""
        self._url = ""
        self._tail: list[str] = []
        self._lock = threading.Lock()  # un solo arranque a la vez
        self._orphan: threading.Thread | None = None  # peticion detenida que el servidor aun calcula
        self._http = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # sin proxy

    def running(self) -> bool:
        proc = self.proc
        return proc is not None and proc.poll() is None

    def stop(self) -> None:
        self.ready = False
        self._orphan = None
        proc, self.proc = self.proc, None
        config_file, self._config_file = self._config_file, None
        if config_file:
            try:
                config_file.unlink(missing_ok=True)
            except OSError:
                pass
        if proc is None or proc.poll() is not None:
            return
        try:
            proc.terminate()
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        except OSError:
            pass

    def _plan(self, cfg: dict) -> tuple[Path, dict, bool, str]:
        profile = MODEL_PROFILES[cfg["profile"]]
        exe = Path(cfg["server_exe"])
        model = {
            "id": "studio",
            "family": profile["family"],
            "path": os.path.abspath(cfg["model_path"]),
            "task": synthesis_task(profile, cfg),
            "mode": "offline",
        }
        if profile["voice_ref"] and profile.get("ref_prefill", True):
            if profile["family"] == "higgs_audio_tts":
                model["session_options"] = {"higgs_audio_tts.reference_prefill_mode": cfg["ref_prefill"]}
        if profile["family"] == "fish_drama3":
            model["session_options"] = drama3_session_options(cfg)
        if extra := model_session_options(profile, cfg):
            model.setdefault("session_options", {}).update(extra)
        settings = {
            "host": "127.0.0.1",
            "port": int(cfg.get("server_port") or DEFAULT_SERVER_PORT),
            "backend": cfg["backend"],
            "device": int(cfg["device"]),
            "threads": int(cfg["threads"]),
            "lazy_load": False,  # carga el modelo al iniciar, no en la primera generacion
            "models": [model],
        }
        if profile.get("vc"):
            settings["models"].append(
                {
                    "id": "vc",
                    "family": profile["vc"],
                    "path": os.path.abspath(cfg["vc_path"]),
                    "task": "vc",
                    "mode": "offline",
                    # Seed-VC conserva la primera ruta usada: al cambiarla se reinicia el servidor.
                    "default_request_options": {
                        "route": cfg["vevo_route" if profile["vc"] == "vevo2" else "vc_route"]
                    },
                }
            )
        verbose = bool(cfg.get("verbose_log"))
        return exe, settings, verbose, json.dumps([str(exe), settings, verbose], sort_keys=True)

    def matches(self, cfg: dict) -> bool:
        """True si el servidor esta activo y con este mismo modelo y ajustes."""
        return self.ready and self.running() and self._plan(cfg)[3] == self._signature

    def start(self, cfg: dict, wanted, *, restart=False) -> None:
        """Arranca (o reinicia con otros ajustes) y espera a que responda. wanted() False lo aborta."""
        with self._lock:
            if not wanted() or (not restart and self.matches(cfg)):
                return
            exe, settings, verbose, signature = self._plan(cfg)
            if not exe.is_file():
                raise ServerUnavailable(tr("No se encontró audiocpp_server.exe."))
            self.stop()
            if not port_is_free(settings["port"]):
                self._kill_orphans(settings["port"])
            if not wanted():
                return
            # Sin esta comprobacion, /health podria responderlo otro programa que ya ocupe el puerto.
            if not port_is_free(settings["port"]):
                raise ServerUnavailable(
                    tr(
                        "El puerto {port} no está disponible. Cierra el programa que lo usa o cambia el puerto en Opciones avanzadas > Rutas.",
                        port=settings["port"],
                    )
                )
            config_file = DATA / f"{os.getpid()}_{SERVER_CONFIG_NAME}"
            config_file.parent.mkdir(exist_ok=True, parents=True)
            config_file.write_text(json.dumps(settings, indent=2), encoding="utf-8")
            self._config_file = config_file
            cmd = [str(exe), "--config", str(config_file)] + (["--log"] if verbose else [])
            self._log(tr("Arrancando audiocpp_server..."))
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=NO_WINDOW,
                **engine_process_options(exe),
            )
            self.proc = proc
            self._signature = signature
            self._url = f"http://127.0.0.1:{settings['port']}"
            self._tail = []
            threading.Thread(target=self._drain, args=(proc, verbose), daemon=True).start()

            limit = time.time() + 300
            while time.time() < limit and proc.poll() is None and self.proc is proc and wanted():
                try:
                    with self._http.open(self._url + "/health", timeout=2):
                        if not wanted() or self.proc is not proc:
                            break
                        self.ready = True
                        return
                except (OSError, http.client.HTTPException):
                    time.sleep(0.3)
            if self.proc is proc:
                self.stop()
            if wanted():
                for line in self._tail:
                    self._log(line)
            raise ServerUnavailable(tr("El servidor no arrancó."))

    def _kill_orphans(self, port: int) -> None:
        """Cierra a la fuerza los servidores que quedaron abiertos si el programa se cerro de golpe."""
        killed = False
        for pid in find_orphan_servers():
            self._log(tr("Cerrando un audiocpp_server que quedó abierto (PID {pid})…", pid=pid))
            try:
                os.kill(pid, signal.SIGTERM)  # en Windows termina el proceso a la fuerza
                killed = True
            except OSError as exc:
                self._log(f"ERROR: {exc}")
        limit = time.time() + 5  # Windows tarda un instante en liberar el puerto
        while killed and time.time() < limit and not port_is_free(port):
            time.sleep(0.2)

    def _drain(self, proc: subprocess.Popen, verbose: bool) -> None:
        for line in proc.stdout:  # hay que leer siempre: si no, el servidor se bloquea
            line = line.rstrip()
            self._tail = (self._tail + [line])[-20:]
            if verbose:
                self._log(line)

    def generate(self, request: dict, cancel: threading.Event, model_id: str = "studio") -> bytes | None:
        """Devuelve el WAV, o None si se pulsa Detener (el servidor sigue encendido)."""
        orphan = self._orphan
        if orphan is not None and orphan.is_alive():
            self._log(tr("Esperando a que el servidor termine el bloque detenido…"))
            while orphan.is_alive():
                if cancel.is_set():
                    return None
                orphan.join(0.2)
        box: dict = {}

        def call() -> None:
            try:
                box["data"] = self._request(request, model_id)
            except Exception as exc:
                box["error"] = exc

        worker = threading.Thread(target=call, daemon=True)
        worker.start()
        while worker.is_alive():
            if cancel.is_set():
                self._orphan = worker  # no se corta la conexion: su resultado se descarta
                return None
            worker.join(0.1)
        if "error" in box:
            raise box["error"]
        return box["data"]

    def forget_reference(self, cancel: threading.Event) -> None:
        """Hace que Higgs olvide la cache de la voz de referencia antes de generar.

        El motor reutiliza esa cache entre generaciones y el audio cambia aunque la semilla sea la misma.
        Una peticion minima sin voz de referencia la borra,.
        Si la peticion minima termina en error no importa: la cache ya se ha borrado.
        """
        try:
            self.generate({"text": "a", "seed": 1, "max_tokens": 1}, cancel)
        except (RuntimeError, ServerUnavailable):
            pass  # si el servidor se ha caido, lo detecta la peticion siguiente

    def _request(self, request: dict, model_id: str) -> bytes:
        body = json.dumps({"model": model_id, "request": request}).encode("utf-8")
        req = urllib.request.Request(
            self._url + "/v1/tasks/run", data=body, headers={"Content-Type": "application/json"}
        )
        try:
            with self._http.open(req, timeout=1800) as resp:
                data = json.loads(resp.read())
            result = data.get("result", data)
            return base64.b64decode(result["audio"])
        except urllib.error.HTTPError as exc:
            raise RuntimeError(exc.read().decode("utf-8", "replace")) from exc
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise ServerUnavailable(f"{type(exc).__name__}: {exc}") from exc
