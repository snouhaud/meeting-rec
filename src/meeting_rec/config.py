"""Dossiers et réglages.

Ordre de priorité : variable d'environnement MEETING_REC_<CLE> > config.toml > ancien
fichier `env` (CLE=valeur) > valeur par défaut.
"""

from __future__ import annotations

import os
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

import platformdirs

APP = "meeting-rec"
CONFIG_DIR = Path(platformdirs.user_config_dir(APP, appauthor=False))
DATA_DIR = Path(platformdirs.user_data_dir(APP, appauthor=False))
STATE_DIR = Path(platformdirs.user_state_dir(APP, appauthor=False))
# MEETING_REC_MODELS_DIR : modèles ailleurs (disque partagé, cache de CI).
MODELS_DIR = Path(os.environ.get("MEETING_REC_MODELS_DIR") or DATA_DIR / "models")
SESSIONS_DIR = STATE_DIR / "sessions"

LANGS = ("fr", "en", "es", "de", "auto")
MODELS = ("cohere", "canary")
DEFAULTS: dict[str, str] = {
    "vault": str(Path.home() / "Documents" / APP),
    "notes_dir": "meetings",
    "audio_dir": "attachments/audio",
    "language": "fr",
    "model": "cohere",
    "diarize": "1",
    "speakers": "0",
    "diarize_threshold": "0.5",
    "me": "Moi",
    "others": "Participants",
    "threads": str(min(8, os.cpu_count() or 4)),
    "keep_audio": "1",
    "review": "0",
    "review_url": "http://127.0.0.1:8080/v1",
}
# Anciens noms de variables (script d'origine) → clés actuelles.
ALIASES = {"lang": "language"}

CONFIG_TEMPLATE = """\
# Réglages de meeting-rec. Chaque ligne peut aussi être passée en variable
# d'environnement : MEETING_REC_<CLE en majuscules>, par exemple MEETING_REC_LANGUAGE=en.

# Dossier de sortie (un coffre Obsidian, par exemple). Les notes vont dans
# <vault>/<notes_dir>, l'audio dans <vault>/<audio_dir>.
# vault = "~/Documents/meeting-rec"
# notes_dir = "meetings"
# audio_dir = "attachments/audio"

# Langue imposée : fr, en, es, de (modèle Canary), ou auto (Parakeet v3, plus rapide,
# détection automatique, mais mélange parfois les langues).
# language = "fr"

# Modèle pour une langue imposée : cohere (Cohere Transcribe, le plus juste, ≈ 1,7 Go,
# ≈ 7 min de calcul par heure de parole sur 8 cœurs) ou canary (≈ 150 Mo, plus rapide,
# nettement moins précis).
# model = "cohere"

# Séparer les participants (Participant 1, 2…) : 1 ou 0. Nombre de participants s'il est
# connu (0 = détecté).
# diarize = 1
# speakers = 0
# Ressemblance (0 à 1) à partir de laquelle deux voix sont considérées comme la même
# personne : plus haut = plus de participants distincts.
# diarize_threshold = 0.5

# Noms affichés pour le micro et pour le son de l'ordinateur.
# me = "Moi"
# others = "Participants"

# Cœurs utilisés pour la transcription.
# threads = 8

# Conserver l'audio stéréo à côté de la note : 1 ou 0.
# keep_audio = 1

# Relecture par un LLM local (API compatible OpenAI, llama.cpp par exemple) : corrige le
# jargon à l'aide de glossaire.txt. La transcription brute reste dans <note>.brut.md.
# review = 0
# review_url = "http://127.0.0.1:8080/v1"
"""


def _bool(v: str) -> bool:
    return str(v).strip().lower() not in ("0", "false", "no", "non", "off", "")


@dataclass
class Settings:
    vault: Path
    notes_dir: str
    audio_dir: str
    language: str
    model: str
    diarize: bool
    speakers: int
    diarize_threshold: float
    me: str
    others: str
    threads: int
    keep_audio: bool
    review: bool = False
    review_url: str = DEFAULTS["review_url"]

    @property
    def notes_path(self) -> Path:
        return self.vault / self.notes_dir

    @property
    def audio_path(self) -> Path:
        return self.vault / self.audio_dir


def _read_toml() -> dict[str, str]:
    f = CONFIG_DIR / "config.toml"
    if not f.exists():
        return {}
    try:
        data = tomllib.loads(f.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        sys.exit(f"Erreur dans {f} : {e}")
    return {k.lower(): str(v) for k, v in data.items()}


def _read_env_file() -> dict[str, str]:
    """Ancien format du script : lignes MEETING_REC_CLE=valeur."""
    f = CONFIG_DIR / "env"
    out: dict[str, str] = {}
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                k = k.strip().upper()
                if k.startswith("MEETING_REC_"):
                    out[k[12:].lower()] = v.strip().strip('"')
    return out


def load(overrides: dict[str, str | None] | None = None) -> Settings:
    raw = dict(DEFAULTS)
    for source in (_read_env_file(), _read_toml()):
        for k, v in source.items():
            raw[ALIASES.get(k, k)] = v
    for k, v in os.environ.items():
        if k.startswith("MEETING_REC_") and k != "MEETING_REC_MODELS_DIR":
            key = k[12:].lower()
            raw[ALIASES.get(key, key)] = v
    for k, v in (overrides or {}).items():
        if v is not None:
            raw[k] = str(v)

    language = raw["language"].strip().lower()
    if language not in LANGS:
        sys.exit(f"Langue « {language} » inconnue : possibles {', '.join(LANGS)}.")
    model = raw["model"].strip().lower()
    if model not in MODELS:
        sys.exit(f"Modèle « {model} » inconnu : possibles {', '.join(MODELS)}.")
    try:
        speakers = max(0, int(raw["speakers"] or 0))
        threads = max(1, int(raw["threads"]))
        diarize_threshold = min(1.0, max(0.0, float(raw["diarize_threshold"])))
    except ValueError as e:
        sys.exit(f"Réglage invalide : {e}")
    return Settings(
        vault=Path(os.path.expandvars(os.path.expanduser(raw["vault"]))),
        notes_dir=raw["notes_dir"],
        audio_dir=raw["audio_dir"],
        language=language,
        model=model,
        diarize=_bool(raw["diarize"]),
        speakers=speakers,
        diarize_threshold=diarize_threshold,
        me=raw["me"],
        others=raw["others"],
        threads=threads,
        keep_audio=_bool(raw["keep_audio"]),
        review=_bool(raw["review"]),
        review_url=raw["review_url"].strip().rstrip("/"),
    )


def corrections_file() -> Path:
    return CONFIG_DIR / "corrections.txt"


def glossary_file() -> Path:
    return CONFIG_DIR / "glossaire.txt"
