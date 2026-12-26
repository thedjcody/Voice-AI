"""Build the desktop bundle. Only runtime dependencies go into dist, never personal data."""

import argparse
from importlib import metadata
import os
from pathlib import Path
import shutil
import subprocess
import sys

from release import BUILD, BUNDLE, DIST, PORTABLE, ROOT
from runtime_files import stage_engine


def build(msi_python):
    os.chdir(ROOT)
    BUILD.mkdir(parents=True, exist_ok=True)
    DIST.mkdir(exist_ok=True)
    os.environ.update(
        TEMP=str(BUILD),
        TMP=str(BUILD),
        PYTHONDONTWRITEBYTECODE="1",
        PYINSTALLER_CONFIG_DIR=str(BUILD / "pyinstaller"),
    )
    for folder in (BUNDLE, PORTABLE):
        if any(
            (folder / key).exists()
            for key in ("data", "models", "profiles", "_runtime")
        ):
            raise RuntimeError(
                f"Hay datos de usuario en {folder}. Usa una carpeta de compilación limpia."
            )
    ffmpeg = Path(shutil.which("ffmpeg") or "ffmpeg.exe").resolve(strict=True)
    for line in (ROOT / "requirements.txt").read_text(encoding="utf8").splitlines():
        name, version = line.split("==")
        if metadata.version(name) != version:
            raise RuntimeError(line)
    subprocess.run([sys.executable, "-B", "packaging/brand.py"], check=True)
    subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--onedir",
            "--windowed",
            "--name",
            "Voice AI",
            "--icon",
            str(ROOT / "assets/voice_ai.ico"),
            "--specpath",
            str(BUILD),
            "--workpath",
            str(BUILD / "pyi"),
            "--distpath",
            str(BUILD / "frozen"),
            "--add-data",
            str(ROOT / "assets") + ":assets",
            "--collect-data",
            "tkinterdnd2",
            "--hidden-import",
            "PIL._tkinter_finder",
            "--exclude-module",
            "matplotlib",
            "--exclude-module",
            "pandas",
            "--exclude-module",
            "scipy",
            "--exclude-module",
            "IPython",
            "--exclude-module",
            "torch",
            "--exclude-module",
            "pytest",
            str(ROOT / "main.py"),
        ],
        check=True,
    )
    frozen = BUILD / "frozen" / "Voice AI"
    shutil.copytree(frozen, BUNDLE, dirs_exist_ok=True)
    dest = BUNDLE / "_internal"
    stage_engine()
    (dest / "ffmpeg").mkdir(exist_ok=True)
    shutil.copy2(ffmpeg, dest / "ffmpeg/ffmpeg.exe")
    shutil.copy2(ffmpeg.parent.parent / "LICENSE", dest / "ffmpeg/LICENSE")
    shutil.copy2(ROOT / "packaging/NOTICE.txt", BUNDLE)
    licenses = dest / "licenses"
    licenses.mkdir(exist_ok=True)
    shutil.copy2(Path(sys.base_prefix) / "LICENSE.txt", licenses / "Python.txt")
    shutil.copy2(Path(sys.base_prefix) / "tcl/tk8.6/license.terms", licenses / "Tk.txt")
    for name in (
        "numpy",
        "sounddevice",
        "pillow",
        "psutil",
        "tkinterdnd2",
        "requests",
        "cffi",
        "certifi",
        "idna",
        "urllib3",
        "charset-normalizer",
        "pyinstaller",
    ):
        dist = metadata.distribution(name)
        for item in dist.files or ():
            if "dist-info" in str(item) and item.name.lower().startswith(
                ("license", "copying")
            ):
                shutil.copy2(
                    dist.locate_file(item), licenses / (name + "-" + item.name)
                )
    subprocess.run([msi_python, "-B", str(ROOT / "packaging/installer.py")], check=True)
    subprocess.run(
        [sys.executable, "-B", str(ROOT / "packaging/portable.py")], check=True
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--msi-python",
        type=Path,
        help="Python 3.12 x64 con msilib",
        default=Path(os.environ["LOCALAPPDATA"])
        / "Programs/Python/Python312/python.exe",
    )
    build(parser.parse_args().msi_python)
