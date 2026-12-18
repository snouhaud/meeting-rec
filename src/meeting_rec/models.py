"""Modèles sherpa-onnx : téléchargés une fois dans le dossier de données."""

from __future__ import annotations

import tarfile
import urllib.request
from pathlib import Path

from meeting_rec.config import MODELS_DIR, Settings
from meeting_rec.log import say

RELEASES = "https://github.com/k2-fsa/sherpa-onnx/releases/download"
VAD = "silero_vad.onnx"
PARAKEET = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8"
CANARY = "sherpa-onnx-nemo-canary-180m-flash-en-es-de-fr-int8"
COHERE = "sherpa-onnx-cohere-transcribe-14-lang-int8-2026-04-01"
SEGMENTATION = "sherpa-onnx-pyannote-segmentation-3-0"
EMBEDDING = "nemo_en_titanet_small.onnx"
# Empreinte de fusion des voix (une par participant) : sépare mieux les voix que titanet.
VOICE = "wespeaker_en_voxceleb_resnet34_LM.onnx"

# nom → (tag de la release, archive .tar.bz2 ?)
CATALOG = {
    VAD: ("asr-models", False),
    PARAKEET: ("asr-models", True),
    CANARY: ("asr-models", True),
    COHERE: ("asr-models", True),
    SEGMENTATION: ("speaker-segmentation-models", True),
    EMBEDDING: ("speaker-recongition-models", False),
    VOICE: ("speaker-recongition-models", False),
}


def asr(s: Settings) -> str:
    if s.language == "auto":
        return PARAKEET
    return COHERE if s.model == "cohere" else CANARY


def needed(s: Settings) -> list[str]:
    names = [VAD, asr(s)]
    if s.diarize:
        names += [SEGMENTATION, EMBEDDING, VOICE]
    return names


def missing(s: Settings) -> list[str]:
    return [n for n in needed(s) if not (MODELS_DIR / n).exists()]


def path(name: str) -> Path:
    return MODELS_DIR / name


def _progress(name: str):
    last = [-1]

    def hook(blocks: int, block_size: int, total: int) -> None:
        if total > 0:
            pct = min(100, blocks * block_size * 100 // total)
            if pct // 10 != last[0]:
                last[0] = pct // 10
                say(f"  {name} : {pct} %")

    return hook


def fetch(name: str) -> Path:
    target = MODELS_DIR / name
    if target.exists():
        return target
    tag, archive = CATALOG[name]
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    url = f"{RELEASES}/{tag}/{name}" + (".tar.bz2" if archive else "")
    tmp = MODELS_DIR / (name + ".part")
    say(f"Téléchargement de {name}…")
    try:
        urllib.request.urlretrieve(url, tmp, _progress(name))
        if archive:
            with tarfile.open(tmp) as t:
                t.extractall(MODELS_DIR, filter="data")
            tmp.unlink()
        else:
            tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)
    return target


def ensure(s: Settings) -> None:
    """Télécharge ce qu'il faut selon les réglages."""
    for name in needed(s):
        fetch(name)
