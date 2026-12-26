"""Entrada compatible con el acceso anterior. La aplicación vive en voice_ai."""

from main import main
from voice_ai.ui.main_window import VoiceAIApp

HiggsStudioApp = VoiceAIApp

if __name__ == "__main__":
    main()
