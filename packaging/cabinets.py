"""Prepare the same compressed payload for Windows Installer and portable repair."""

import json
import os
import subprocess
import sys
from pathlib import Path

from release import BUILD, PORTABLE, file_groups, sha256


def create(group):
    import msilib

    package = PORTABLE / "packages" / (group + ".cab")
    package.parent.mkdir(exist_ok=True, parents=True)
    index = BUILD / (group + ".json")
    items = file_groups()[group]
    if not items or sum(path.stat().st_size for _, path in items) >= 2**31:
        raise RuntimeError(f"Invalid cabinet size: {group}")
    hashes = {key: [str(path), sha256(path)] for key, path in items}
    if index.is_file() and package.is_file():
        old = json.loads(index.read_bytes())
        if old["files"] == hashes and old["cab"] == sha256(package):
            print(f"{group} unchanged")
            return
    temp = BUILD / (group + ".tmp")
    temp.unlink(missing_ok=True)
    msilib.FCICreate(str(temp), [(str(file), key) for key, file in items])
    os.replace(temp, package)
    index.write_text(
        json.dumps({"cab": sha256(package), "files": hashes}), encoding="utf8"
    )
    print(f"{group}: {package.stat().st_size:,} bytes", flush=True)


def prepare(groups):
    jobs = [
        subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve()), name])
        for name in groups
    ]
    if any([job.wait() for job in jobs]):
        raise RuntimeError("Cabinet creation failed")


if __name__ == "__main__":
    if sys.argv[1] == "--engines":
        prepare(("engine", "hip", "blas", "cuda"))
    else:
        create(sys.argv[1])
