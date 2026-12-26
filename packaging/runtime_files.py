"""Stage the application-local native libraries and the model servers."""

import os
import shutil
from pathlib import Path

from release import BUNDLE, ROOT


def stage_engine():
    dest = BUNDLE / "_internal"
    engine = dest / "engine"
    for version in ("", "cpu", "v099", "cuda", "hip"):
        source = ROOT / "engine" / version
        target = engine / version
        target.mkdir(exist_ok=True, parents=True)
        for file in [source / "audiocpp_server.exe", source / "LICENSE", *source.glob("*.dll")]:
            shutil.copy2(file, target)
        shutil.copytree(source / "model_specs", target / "model_specs", dirs_exist_ok=True)
    vulkan = Path(os.environ["SystemRoot"]) / "System32/vulkan-1.dll"
    for target in (engine, engine / "v099"):
        shutil.copy2(vulkan, target)
    # The HIP backend uses the two import names used by ROCm and TheRock.
    rocm = Path(os.environ.get("HIP_PATH", "C:/Program Files/AMD/ROCm/7.2"))
    hip = engine / "hip"
    for lib in ("hipblas", "hipblaslt", "rocblas"):
        shutil.copy2(rocm / "bin" / (lib + ".dll"), hip)
        shutil.copy2(rocm / "share/doc" / lib / "LICENSE.md", hip / (lib + "-LICENSE.md"))
    shutil.copy2(hip / "hipblaslt.dll", hip / "libhipblaslt.dll")
    for lib in ("hipblaslt", "rocblas"):
        shutil.copytree(rocm / "bin" / lib / "library", hip / lib / "library", dirs_exist_ok=True)
    espeak = Path(os.environ["ProgramFiles"]) / "eSpeak NG"
    shutil.copy2(espeak / "libespeak-ng.dll", engine)
    shutil.copytree(espeak / "espeak-ng-data", engine / "espeak-ng-data", dirs_exist_ok=True)


if __name__ == "__main__":
    stage_engine()
