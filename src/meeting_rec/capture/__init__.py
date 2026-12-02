"""Enregistrement du micro et du son de l'ordinateur, un module par système.

Chaque enregistreur écrit deux fichiers WAV mono 16 kHz dans le dossier de session :
`mic.wav` (micro par défaut) et `system.wav` (ce que joue la sortie audio par défaut).
"""

from __future__ import annotations

import sys
from pathlib import Path


class Capture:
    def __init__(self, session: Path):
        self.session = session
        self.mic_path = session / "mic.wav"
        self.system_path = session / "system.wav"

    def warnings(self) -> list[str]:
        """Problèmes détectés avant de démarrer (sortie audio, outil manquant…)."""
        return []

    def start(self) -> None:
        raise NotImplementedError

    def alive(self) -> bool:
        """Faux si un enregistreur s'est arrêté tout seul."""
        return True

    def stop(self) -> None:
        raise NotImplementedError


def for_platform(session: Path) -> Capture:
    if sys.platform.startswith("linux"):
        from meeting_rec.capture.linux import PulseCapture
        return PulseCapture(session)
    if sys.platform == "win32":
        from meeting_rec.capture.soundcard_capture import WindowsCapture
        return WindowsCapture(session)
    if sys.platform == "darwin":
        from meeting_rec.capture.soundcard_capture import MacCapture
        return MacCapture(session)
    raise SystemExit(f"Système non pris en charge : {sys.platform}")
