"""Notifications de bureau (option --notify) : Linux (notify-send) et macOS (osascript)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path


def _open(path: Path) -> None:
    opener = {"darwin": "open", "win32": None}.get(sys.platform, "xdg-open")
    if not opener or not shutil.which(opener):
        return
    cmd = [opener, str(path)]
    # Lancé comme service systemd (bouton de la barre Omarchy : systemd-run
    # --unit=meeting-rec), meeting-rec s'arrête juste après ce clic, et systemd
    # arrête avec lui tous les processus du service : xdg-open n'aurait pas le
    # temps d'ouvrir la note. On l'ouvre donc dans son propre service, en
    # attendant que systemd-run l'ait créé.
    if sys.platform.startswith("linux") and os.environ.get("INVOCATION_ID") and shutil.which("systemd-run"):
        subprocess.run(["systemd-run", "--user", "--collect", "--quiet", *cmd],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        return
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def send(title: str, body: str, open_path: Path | None = None) -> None:
    """Affiche une notification ; avec `open_path`, un bouton « Ouvrir » ouvre le fichier.
    Bloque jusqu'au clic ou à la fermeture de la notification (Linux)."""
    try:
        if sys.platform.startswith("linux") and shutil.which("notify-send"):
            cmd = ["notify-send", "--app-name=meeting-rec", title, body]
            if open_path:
                cmd[1:1] = ["--action=open=Ouvrir", "--wait", "--expire-time=60000"]
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            if open_path and out.stdout.strip() == "open":
                _open(open_path)
        elif sys.platform == "darwin":
            script = "on run argv\ndisplay notification (item 2 of argv) with title (item 1 of argv)\nend run"
            subprocess.run(["osascript", "-e", script, title, body], capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        pass  # une notification manquée ne doit pas faire échouer l'enregistrement
