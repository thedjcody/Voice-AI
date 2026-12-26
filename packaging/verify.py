"""Exercise the actual MSI image and portable ZIP in isolated, disposable directories."""

import argparse
import json
import os
import subprocess
import tempfile
import zipfile
from pathlib import Path

from release import BUILD, BUNDLE, MSI, ROOT, VERSION, ZIP, sha256


def clean_environment():
    windows = Path(os.environ["SystemRoot"])
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(
            ("PYTHON", "HIP_", "ROCM", "CUDA_", "TCL_", "TK_", "ESPEAK", "AUDIOCPP_")
        )
    }
    env.update(
        TEMP=str(BUILD),
        TMP=str(BUILD),
        PATH=os.pathsep.join((str(windows / "System32"), str(windows))),
    )
    return env


def compare_files(folder, *, portable=False):
    files = {p.relative_to(BUNDLE) for p in BUNDLE.rglob("*") if p.is_file()}
    actual = {
        p.relative_to(folder)
        for p in folder.rglob("*")
        if p.is_file()
        and not (portable and p.parent == folder and p.name.startswith("."))
    }
    if files != actual:
        raise RuntimeError(
            f"Missing: {list(files - actual)[:5]}. Extra: {list(actual - files)[:5]}"
        )
    for name in files:
        if sha256(BUNDLE / name) != sha256(folder / name):
            raise RuntimeError(f"File mismatch: {name}")
    print(f"{len(files)} files match by SHA-256", flush=True)


def run_app(app, argument, env):
    result = subprocess.run(
        [str(app / "Voice AI.exe"), argument],
        cwd=app,
        env=env,
        timeout=300,
    )
    if result.returncode:
        for item in (app / "bootstrap-error.log", app / "data/voice_ai.log"):
            if item.exists():
                print(item.read_text(encoding="utf8", errors="replace")[-1200:])
        result.check_returncode()


def check_settings(app):
    log = (app / "data/voice_ai.log").read_text(encoding="utf8")
    if "ERROR" in log:
        raise RuntimeError(log)
    cfg = json.loads((app / "data/voice_ai_config.json").read_bytes())
    for name in (
        "out_dir",
        "saved_dir",
        "ffmpeg",
        "server_exe",
        "model",
        "notify_sound_path",
        "voice_ref",
    ):
        if not Path(cfg[name]).resolve().is_relative_to(app):
            raise RuntimeError(f"External path: {name}")
    if [p["name"] for p in cfg["voice_profiles"]] != ["Man", "Woman"]:
        raise RuntimeError("Missing default profiles")
    for profile in cfg["voice_profiles"]:
        if not profile["text"] or not Path(profile["path"]).is_file():
            raise RuntimeError("Invalid default profile")
        if sha256(Path(profile["path"])) != sha256(ROOT / "assets/defaults" / (profile["name"] + ".wav")):
            raise RuntimeError("Default profile audio changed")
    if sha256(Path(cfg["notify_sound_path"])) != sha256(ROOT / "assets/defaults/notification.wav"):
        raise RuntimeError("Notification audio changed")
    print("Tk, private paths, both voices and notification verified", flush=True)


def verify_upgrade(app, env):
    config = app / "data/voice_ai_config.json"
    cfg = json.loads(config.read_bytes())
    cfg.pop("default_media_initialized", None)
    cfg.update(voice_profiles=[], voice_profile="", voice_ref="", notify_sound_path="")
    config.write_text(json.dumps(cfg), encoding="utf8")
    (app / "profiles/Man.wav").unlink()
    run_app(app, "--smoke-test", env)
    check_settings(app)
    if len(list((app / "profiles").glob("*.wav"))) != 2:
        raise RuntimeError("Duplicate voice on upgrade")
    print("Legacy settings upgraded without duplicate profiles", flush=True)


def verify_msi(folder, env):
    print("Extracting Windows Installer image", flush=True)
    subprocess.run(
        [
            str(Path(env["SYSTEMROOT"]) / "System32/msiexec.exe"),
            "/a",
            str(MSI),
            "/qn",
            "TARGETDIR=" + str(folder),
            "/L*v",
            str(BUILD / "verify-msi.log"),
        ],
        check=True,
        env=env,
        timeout=420,
    )
    app = folder / "Programs" / "Voice AI"
    compare_files(app)
    run_app(app, "--check-runtime", env)
    run_app(app, "--smoke-test", env)
    check_settings(app)
    verify_upgrade(app, env)
    registered = set()
    # The CLI is a development tool only. Use the matching source engines for the catalogue audit.
    for variant in ("v099", "cpu"):
        source = ROOT / "engine" / variant
        report = subprocess.check_output(
            [str(source / "audiocpp_cli.exe"), "--list-loaders"],
            env=env,
            cwd=source,
            encoding="utf8",
            timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        registered.update(
            line.split(": ", 1)[0] for line in report.splitlines() if ": " in line
        )
    catalog = json.loads((app / "_internal/assets/models.json").read_bytes())
    missing = set(catalog["families"]) - registered
    if missing:
        raise RuntimeError(f"Missing families: {sorted(missing)}")
    print(f"{len(catalog['families'])} model families verified")
    for variant in ("", "v099", "cpu", "cuda", "hip"):
        server = app / "_internal/engine" / variant / "audiocpp_server.exe"
        result = subprocess.run(
            [str(server), "--list-devices"],
            cwd=server.parent,
            env=env,
            check=True,
            capture_output=True,
            timeout=45,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        print(
            variant or "base",
            result.stdout.decode(errors="replace").splitlines()[0],
            flush=True,
        )


def verify_portable(folder, env):
    print("Opening clean portable ZIP", flush=True)
    with zipfile.ZipFile(ZIP) as archive:
        archive.extractall(folder)
    app = folder / "Voice AI"
    run_app(app, "--smoke-test", env)
    runtime = app / "_runtime"
    compare_files(runtime, portable=True)
    check_settings(app)
    verify_upgrade(app, env)
    damaged = [
        "python314.dll",
        "assets/defaults/notification.wav",
        "assets/defaults/Woman.wav",
        "_tk_data/tk.tcl",
        "_tcl_data/init.tcl",
        "engine/cpu/audiocpp_server.exe",
    ]
    for filename in damaged:
        (runtime / "_internal" / filename).unlink()
    moved = folder / "Voz portátil"
    app.rename(moved)
    run_app(moved, "--smoke-test", env)
    check_settings(moved)
    for filename in damaged:
        path = Path("_internal") / filename
        if sha256(moved / "_runtime" / path) != sha256(BUNDLE / path):
            raise RuntimeError(f"Unrepaired: {filename}")
    print(
        "Offline recovery of Python, Tcl/Tk and server after moving the application verified",
        flush=True,
    )


def verify(target):
    env = clean_environment()
    for name, check in [("msi", verify_msi), ("portable", verify_portable)]:
        if target in (name, "all"):
            with tempfile.TemporaryDirectory(
                dir=ROOT / "build", prefix="qa_"
            ) as folder:
                check(Path(folder), env)
    sums = "".join(f"{sha256(path)}  {path.name}\n" for path in (MSI, ZIP))
    (MSI.parent / f"Voice-AI-{VERSION}-SHA256.txt").write_text(sums, encoding="ascii")
    print(sums)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "target", nargs="?", default="all", choices=("msi", "portable", "all")
    )
    verify(parser.parse_args().target)
