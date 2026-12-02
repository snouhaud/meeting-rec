"""Fichier d'état partagé avec les interfaces (plugin Omarchy, etc.).

`state.json` dans le dossier d'état :
  state       idle | recording | transcribing | error
  pid         processus qui enregistre ou transcrit
  name        nom de la réunion
  started_at  début de l'enregistrement (ISO 8601, heure locale)
  session     dossier de la session en cours
  stage       étape de la transcription (diarize, me, others, note)
  progress    0 à 100
  last_note   chemin de la dernière note produite
  error       dernier message d'erreur
  updated_at  date de la dernière écriture
"""

from __future__ import annotations

import datetime as dt
import json
import os
import tempfile
from pathlib import Path

import psutil

from meeting_rec.config import STATE_DIR

STATE_FILE = STATE_DIR / "state.json"
BUSY = ("recording", "transcribing")


def read() -> dict:
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError
    except (OSError, ValueError):
        data = {"state": "idle"}
    # Processus disparu (plantage, redémarrage) : on revient au repos.
    if data.get("state") in BUSY and not alive(data.get("pid")):
        data.update(state="error" if data.get("state") == "transcribing" else "idle",
                    error=data.get("error") or "Processus interrompu.", pid=None)
    return data


def write(**fields) -> dict:
    """Met à jour l'état (écriture atomique : le plugin ne lit jamais un fichier à moitié)."""
    data = read()
    data.update(fields)
    data["updated_at"] = dt.datetime.now().isoformat(timespec="seconds")
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=STATE_DIR, prefix=".state-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE_FILE)
    return data


def alive(pid) -> bool:
    try:
        return bool(pid) and psutil.pid_exists(int(pid)) and int(pid) != 0
    except (TypeError, ValueError):
        return False


def busy() -> dict | None:
    data = read()
    return data if data.get("state") in BUSY else None


def stop_request_file(session: str | Path) -> Path:
    return Path(session) / "STOP"
