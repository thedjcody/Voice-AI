"""Voice AI desktop application."""

import logging
import sys
from logging.handlers import RotatingFileHandler

from voice_ai.config import DATA
from voice_ai.desktop import bring_primary_to_front, mark_primary_window, single_instance


def main():
    if "--check-runtime" in sys.argv:
        from voice_ai.runtime_check import check_runtime

        sys.exit(check_runtime())
    if "--smoke-test" in sys.argv:
        _run()
        return
    with single_instance() as acquired:
        if not acquired:
            bring_primary_to_front()
            return
        _run()


def _run():
    DATA.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        handlers=[
            RotatingFileHandler(DATA / "voice_ai.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
        ],
        format="%(asctime)s %(levelname)s %(message)s",
        level=logging.WARNING,
    )
    try:
        from voice_ai.ui.main_window import VoiceAIApp

        app = VoiceAIApp()
        mark_primary_window(app)
        if "--smoke-test" in sys.argv:
            app.update_idletasks()
            app.update()
            app._on_close()
            return
        if app._welcome_pending:
            app.after(400, app._show_welcome)
        app.mainloop()
    except Exception:
        logging.exception("Error al iniciar Voice AI")
        raise


if __name__ == "__main__":
    main()
