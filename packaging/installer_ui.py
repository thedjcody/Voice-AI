"""Interactive Windows Installer dialogs. Quiet installs use the same execute sequence."""

import msilib as m
from msilib import sequence


def add_installer_ui(db, exe_key):
    m.add_data(
        db,
        "TextStyle",
        [
            ("Normal", "Segoe UI", 9, 0, 0),
            ("Title", "Segoe UI", 14, 0, 1),
        ],
    )
    m.add_data(db, "Property", [("DefaultUIFont", "Normal")])
    m.add_data(
        db,
        "CustomAction",
        [
            ("OpenVoiceAI", 34 + 64 + 128, "INSTALLDIR", '"[INSTALLDIR]Voice AI.exe" --from-installer'),
            ("CheckRuntime", 18 + 1024, exe_key, "--check-runtime"),
            ("SetInstallLocation", 51, "ARPINSTALLLOCATION", "[INSTALLDIR]"),
        ],
    )

    def dialog(name, default, cancel, heading, message):
        page = m.Dialog(db, name, 50, 50, 360, 180, 3, "[ProductName] Setup", default, default, cancel)
        page.text("Heading", 16, 12, 328, 24, 3, "{\\Title}" + heading)
        page.text("Message", 16, 45, 328, 66, 3, message)
        page.line("Footer", 0, 133, 360, 1)
        return page

    welcome = dialog(
        "Welcome",
        "Install",
        "Cancel",
        "Install Voice AI",
        "Voice AI [ProductVersion] will be installed for your Windows account. "
        "Setup includes and checks Python, Tcl/Tk, the audio engines and their libraries. "
        "Your models and recordings are kept when upgrading.",
    )
    welcome.pushbutton("Install", 210, 147, 64, 20, 3, "Install", "Cancel").event("EndDialog", "Return")
    welcome.pushbutton("Cancel", 282, 147, 64, 20, 3, "Cancel", "Install").event("EndDialog", "Exit")

    done = dialog(
        "ExitDialog",
        "Open",
        "Finish",
        "Voice AI is ready",
        "You can open Voice AI now or find it in the Windows Start menu.",
    )
    open_button = done.pushbutton("Open", 194, 147, 80, 20, 3, "Open Voice AI", "Finish")
    open_button.event("DoAction", "OpenVoiceAI", ordering=1)
    open_button.event("EndDialog", "Return", ordering=2)
    done.pushbutton("Finish", 282, 147, 64, 20, 3, "Finish", "Open").event("EndDialog", "Return")

    progress = m.Dialog(
        db, "ProgressDialog", 50, 50, 360, 155, 1, "[ProductName] Setup", "Heading", None, None
    )
    progress.text("Heading", 16, 12, 328, 24, 3, r"{\Title}Installing Voice AI")
    progress.text("Message", 16, 45, 328, 24, 3, "Installing the application and checking its dependencies.")
    bar = progress.control("Progress", "ProgressBar", 16, 76, 328, 13, 65537, None, None, None, None)
    bar.mapping("SetProgress", "Progress")

    for name, title, message, end in (
        ("FatalError", "Installation failed", "Windows Installer could not complete this operation.", "Exit"),
        ("UserExit", "Installation cancelled", "The operation was cancelled.", "Exit"),
    ):
        page = dialog(name, "Close", "Close", title, message)
        page.pushbutton("Close", 282, 147, 64, 20, 3, "Close", "Close").event("EndDialog", end)

    # Only run Welcome in full UI. App removal can still use the normal silent execute sequence.
    endings = {"ExitDialog": 'NOT (REMOVE="ALL")', "FatalError": None, "UserExit": None}
    steps = [
        (action, endings.get(action, condition), 50 if action == "AppSearch" else index)
        for action, condition, index in sequence.InstallUISequence
    ]
    steps.append(("Welcome", "UILevel = 5 AND NOT Installed AND NOT REMOVE", 1250))
    steps.append(("ProgressDialog", "UILevel = 5 AND NOT Installed AND NOT REMOVE", 1260))
    m.add_data(db, "InstallUISequence", steps)
