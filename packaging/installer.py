"""Create a self-contained, per-user Windows MSI with Python 3.12 x64."""

import msilib as m
import tempfile
import uuid
from msilib import schema, sequence

from cabinets import prepare
from installer_ui import add_installer_ui
from release import BUILD, BUNDLE, MSI as OUTPUT, PORTABLE, VERSION, file_groups

tempfile.tempdir = str(BUILD)
UPGRADE = "{BD61B6B2-D223-4FCE-8DAD-5EC84A078D60}"


def guid(name):
    return "{" + str(uuid.uuid5(uuid.UUID(UPGRADE), name)).upper() + "}"


def main():
    if not m.AMD64 or not (BUNDLE / "Voice AI.exe").is_file():
        raise RuntimeError("Falta el paquete x64")
    groups = file_groups()
    prepare(groups)
    app_id = "Astra.VoiceAI.Desktop"
    if (
        sum(p.stat().st_size for p in (PORTABLE / "packages").glob("*.cab"))
        > 2**31 - 16_000_000
    ):
        raise RuntimeError("MSI exceeds the Windows Installer database size limit.")
    db = m.init_database(
        str(OUTPUT), schema, "Voice AI", guid(VERSION), VERSION, "Voice AI"
    )
    si = db.GetSummaryInformation(20)
    si.SetProperty(m.PID_PAGECOUNT, 500)
    si.SetProperty(
        m.PID_WORDCOUNT, 10
    )  # long names, compressed, no elevated privileges
    si.Persist()
    m.add_data(
        db,
        "Property",
        [
            ("UpgradeCode", UPGRADE),
            ("INSTALLLEVEL", "1"),
            # La actualización elimina el paquete anterior antes de copiar el nuevo.
            # Copia también las DLL con versión cuya instalación se calculó con el archivo aún presente.
            ("REINSTALLMODE", "amus"),
            ("ARPNOMODIFY", "1"),
            ("SecureCustomProperties", "VOICEAI_PREVIOUS"),
            ("ARPPRODUCTICON", "VoiceAI.ico"),
        ],
    )
    m.add_data(
        db,
        "Icon",
        [("VoiceAI.ico", m.Binary(str(BUNDLE / "_internal/assets/voice_ai.ico")))],
    )
    # El acceso de Inicio y el proceso deben tener la misma identidad para agruparse en la barra.
    db.OpenView(
        "CREATE TABLE MsiShortcutProperty ("
        "MsiShortcutProperty CHAR(72) NOT NULL, Shortcut_ CHAR(72) NOT NULL, "
        "PropertyKey CHAR(255) NOT NULL, PropVariantValue CHAR(255) NOT NULL "
        "PRIMARY KEY MsiShortcutProperty)"
    ).Execute(None)
    m.add_data(
        db,
        "MsiShortcutProperty",
        [("VoiceAIIdentity", "StartVoiceAI", "System.AppUserModel.ID", app_id)],
    )
    m.add_data(
        db, "Upgrade", [(UPGRADE, None, VERSION, None, 0, None, "VOICEAI_PREVIOUS")]
    )
    # Actualiza la versión instalada sin tocar los perfiles y las exportaciones.
    steps = [
        (action, cond, 1501 if action == "RemoveExistingProducts" else pos)
        for action, cond, pos in sequence.InstallExecuteSequence
    ]
    steps.append(("SetInstallLocation", "NOT Installed", 1050))
    steps.append(
        ("CheckRuntime", 'NOT (REMOVE~="ALL") AND NOT UPGRADINGPRODUCTCODE', 5750)
    )
    m.add_data(
        db,
        "RegLocator",
        [
            (
                "WindowsBuildNumber",
                2,
                r"SOFTWARE\Microsoft\Windows NT\CurrentVersion",
                "CurrentBuildNumber",
                18,
            )
        ],
    )
    m.add_data(db, "AppSearch", [("VOICEAI_WINBUILD", "WindowsBuildNumber")])
    m.add_data(
        db,
        "LaunchCondition",
        [
            (
                "Installed OR (VersionNT64 AND VOICEAI_WINBUILD >= 10240)",
                "Voice AI requires Windows 10 or 11 (64-bit).",
            )
        ],
    )
    steps = [(a, c, 50 if a == "AppSearch" else pos) for a, c, pos in steps]
    m.add_data(db, "InstallExecuteSequence", steps)
    m.add_data(db, "AdminExecuteSequence", sequence.AdminExecuteSequence)
    m.add_data(db, "AdminUISequence", [r for r in sequence.AdminUISequence if r[2] > 0])
    m.add_data(
        db,
        "Directory",
        [
            ("TARGETDIR", None, "SourceDir"),
            ("LocalAppDataFolder", "TARGETDIR", "."),
            ("ProgramsDir", "LocalAppDataFolder", "Programs"),
            ("INSTALLDIR", "ProgramsDir", "VOICEAI|Voice AI"),
            ("ProgramMenuFolder", "TARGETDIR", "."),
        ],
    )
    m.add_data(
        db,
        "Feature",
        [("VoiceAI", None, "Voice AI", "Voice AI", 1, 1, "INSTALLDIR", 0)],
    )
    dirs = {BUNDLE: "INSTALLDIR"}
    for i, path in enumerate(sorted(p for p in BUNDLE.rglob("*") if p.is_dir())):
        dirs[path] = f"D{i:05}"
        m.add_data(
            db, "Directory", [(dirs[path], dirs[path.parent], f"D{i:05}|{path.name}")]
        )
    seq = 0
    for number, (name, files) in enumerate(groups.items(), 1):
        cab = name + ".cab"
        m.add_data(
            db, "Media", [(number, seq + len(files), None, "#" + cab, None, None)]
        )
        m.add_stream(db, cab, str(PORTABLE / "packages" / cab))
        for key, path in files:
            seq += 1
            comp = "C" + key[1:]
            relative = path.relative_to(BUNDLE).as_posix()
            m.add_data(
                db,
                "Component",
                [(comp, guid(relative), dirs[path.parent], 256, None, key)],
            )
            m.add_data(db, "FeatureComponents", [("VoiceAI", comp)])
            m.add_data(
                db,
                "File",
                [
                    (
                        key,
                        comp,
                        f"{key}|{path.name}",
                        path.stat().st_size,
                        None,
                        None,
                        512,
                        seq,
                    )
                ],
            )
            if relative == "Voice AI.exe":
                add_installer_ui(db, key)
                m.add_data(
                    db,
                    "Shortcut",
                    [
                        (
                            "StartVoiceAI",
                            "ProgramMenuFolder",
                            "VOICEAI|Voice AI",
                            comp,
                            "VoiceAI",
                            None,
                            "Voice AI",
                            None,
                            "VoiceAI.ico",
                            0,
                            1,
                            "INSTALLDIR",
                        )
                    ],
                )
        db.Commit()
    print(f"{OUTPUT} — {seq} files, {OUTPUT.stat().st_size:,} bytes", flush=True)


if __name__ == "__main__":
    main()
