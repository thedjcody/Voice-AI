"""Compile the static x64 bootstrapper and create a self-repairing portable ZIP."""

import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

from release import BUILD, BUNDLE, PORTABLE, ROOT, VERSION, ZIP, file_groups, sha256


def write_manifest():
    lines = []
    parts = []
    for group, files in file_groups().items():
        index = json.loads((BUILD / (group + ".json")).read_bytes())
        lines.append(f"static const Item {group}[] = {{")
        for key, file in files:
            name = file.relative_to(BUNDLE).as_posix()
            if str(file) != index["files"][key][0]:
                raise ValueError(name)
            digest = index["files"][key][1]
            lines.append(
                f'    {{L"{key}", L"{name}", {file.stat().st_size}, L"{digest}"}},'
            )
        lines.append("};")
        parts.append(
            f'    {{L"{group}", L"{index["cab"]}", {group}, std::size({group})}},'
        )
    lines.extend(["static const Cabinet packs[] = {", *parts, "};"])
    (BUILD / "payload.h").write_text("\n".join(lines), encoding="utf8")


def compile_launcher():
    where = (
        Path(os.environ["ProgramFiles(x86)"])
        / "Microsoft Visual Studio/Installer/vswhere.exe"
    )
    vs = subprocess.check_output(
        [
            where,
            "-latest",
            "-products",
            "*",
            "-requires",
            "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
            "-property",
            "installationPath",
        ],
        text=True,
    ).strip()
    tools = Path(vs) / "Common7/Tools/VsDevCmd.bat"
    icon = (ROOT / "assets/voice_ai.ico").as_posix()
    (BUILD / "portable.rc").write_text(
        f'''1 ICON "{icon}"
1 VERSIONINFO
 FILEVERSION {VERSION.replace(".", ",")},0
 PRODUCTVERSION {VERSION.replace(".", ",")},0
 FILEOS 0x40004
 FILETYPE 1
BEGIN
 BLOCK "StringFileInfo"
 BEGIN
  BLOCK "040904b0"
  BEGIN
   VALUE "FileDescription", "Voice AI Portable"
   VALUE "FileVersion", "{VERSION}"
   VALUE "ProductName", "Voice AI"
   VALUE "ProductVersion", "{VERSION}"
  END
 END
 BLOCK "VarFileInfo"
 BEGIN
  VALUE "Translation", 0x409, 1200
 END
END
''',
        encoding="utf8",
    )
    command = (
        f'call "{tools}" -no_logo -arch=x64 -host_arch=x64 && '
        "rc /nologo portable.rc && "
        f'cl /nologo /O2 /MT /std:c++17 /W4 /EHsc /utf-8 /I. "{ROOT / "packaging/portable.cpp"}" '
        "portable.res /link /SUBSYSTEM:WINDOWS /OUT:portable.exe "
        "user32.lib shell32.lib ole32.lib uuid.lib setupapi.lib bcrypt.lib"
    )
    subprocess.run(command, cwd=BUILD, shell=True, check=True)
    shutil.copy2(BUILD / "portable.exe", PORTABLE / "Voice AI.exe")


def package():
    write_manifest()
    compile_launcher()
    shutil.copy2(BUNDLE / "NOTICE.txt", PORTABLE)
    files = [PORTABLE / "Voice AI.exe", PORTABLE / "NOTICE.txt"]
    files += [PORTABLE / "packages" / (name + ".cab") for name in file_groups()]
    with zipfile.ZipFile(ZIP, "w", compression=zipfile.ZIP_STORED) as archive:
        for file in files:
            archive.write(file, file.relative_to(PORTABLE.parent))
    print(f"{ZIP} - {ZIP.stat().st_size:,} bytes\nSHA256 {sha256(ZIP)}", flush=True)


if __name__ == "__main__":
    package()
