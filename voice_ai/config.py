import os
import subprocess
import sys
from pathlib import Path

from voice_ai.languages import AUTO
from voice_ai.models import (
    VC_DEFAULTS,
    VC_ROUTES,
    VEVO_DEFAULTS,
    VOX_DEFAULTS,
)

FROZEN = getattr(sys, "frozen", False)
PROJECT = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parents[1]
RESOURCES = Path(getattr(sys, "_MEIPASS", PROJECT))
if FROZEN and PROJECT.name == "_runtime" and (PROJECT.parent / "Voice AI.exe").is_file():
    PROJECT = PROJECT.parent
DATA = PROJECT / "data"
PROFILE_DIR = PROJECT / "profiles"
DEFAULT_MEDIA = RESOURCES / "assets" / "defaults"
DEFAULT_SEED = 123456
MAX_SEED = 2_147_483_647
CONFIG_FILE = DATA / "voice_ai_config.json"
TEST_SEEDS_DIR = DATA / "test_seeds"
DEFAULT_OUT_DIR = str(DATA / "exports")
DEFAULT_SAVED_DIR = str(DATA / "saved")
ENGINE = RESOURCES / "engine" / "audiocpp_server.exe"
DEFAULT_SERVER = str(ENGINE)
DEFAULT_MODEL = str(PROJECT / "models")
DEFAULT_REFERENCE_TEXT = ""
DEFAULT_VOICE_REF = ""
DEFAULT_FFMPEG = str(RESOURCES / "ffmpeg" / "ffmpeg.exe") if FROZEN else "ffmpeg"
WINDOWS_MEDIA_DIR = Path(r"C:\Windows\Media")
NO_SOUND = "none"  # valor de notify_sound_path para no sonar al terminar
# (nombre dentro de las etiquetas del WAV, clave del ajuste)
SAMPLING_TAGS = (("Temperature", "temperature"), ("Top P", "top_p"), ("Top K", "top_k"))
TEMP_ROOT_NAME = "_voice_ai_jobs"  # carpeta de trabajo dentro de la carpeta de salida
JOB_MANIFEST = "job.json"  # estado de una generacion, para poder reanudarla
ENGINE_RATE = 24000  # frecuencia a la que se decodifica el audio del reproductor
DEFAULT_THREADS = str(os.cpu_count() or 4)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DEFAULT_SERVER_PORT = 9877  # puerto de audiocpp_server (Opciones avanzadas > Rutas)
BACKENDS = ["auto", "vulkan", "cpu", "cuda", "hip", "rocm"]
DEFAULTS_VERSION = 2
# Con un JSON de una version anterior, estos ajustes vuelven una vez a su valor predeterminado.
RESET_KEYS = (
    "seed",
    "fixed_seed",
    "post_mode",
    "longform_chunking",
    "backend",
    "temperature",
    "top_p",
    "top_k",
    "max_tokens",
)
DEFAULTS = {
    "ui_language": AUTO,
    "show_advanced": False,
    "show_log": False,
    "verbose_log": False,
    "moe_disk_experts": False,
    "cleanup_temp": True,
    "notify_sound_path": str(DEFAULT_MEDIA / "notification.wav"),
    "server_exe": DEFAULT_SERVER,
    "model": DEFAULT_MODEL,
    "model_file": "",
    "voice_instructions": "",
    "voice_language": AUTO,
    "vc_qwen": "",
    "vc_route": VC_ROUTES[0],
    **VC_DEFAULTS,
    **VEVO_DEFAULTS,
    **VOX_DEFAULTS,
    "voice_ref": DEFAULT_VOICE_REF,
    "reference_text": DEFAULT_REFERENCE_TEXT,
    "voice_profile": "",  # nombre del perfil de voz elegido
    "out_dir": DEFAULT_OUT_DIR,
    "saved_dir": DEFAULT_SAVED_DIR,
    "ffmpeg": DEFAULT_FFMPEG,
    "server_port": str(DEFAULT_SERVER_PORT),
    "backend": "auto",
    "device": "0",
    "threads": DEFAULT_THREADS,
    "out_format": "pcm16",
    "peak_policy": "lookahead",
    "ceiling_dbfs": "-1.0",
    "ref_prefill": "auto",
    "max_tokens": "4096",
    "temperature": "1.00",
    "top_p": "0.95",
    "top_k": "50",
    "rep_penalty": "1.10",
    "fixed_seed": False,
    "seed": str(DEFAULT_SEED),
    "post_mode": "randomize",
    "design_mode": False,
    "longform_chunking": False,
    "words_per_chunk": "45",
    "test_count": "5",
    "tag_chunk": False,
    "pause_between_chunks": "0.15",
    "lib_columns": "date,duration,took,seed,text",  # orden de las columnas de la lista
}
