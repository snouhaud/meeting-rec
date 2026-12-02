"""Lecture et écriture audio sans dépendre de ffmpeg (Windows n'a rien à installer).

ffmpeg n'est utilisé que s'il est présent et que libsndfile ne sait pas lire le fichier
(m4a, mp4, vidéo…).
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf
import soxr

SR = 16000


def load(path: Path) -> np.ndarray:
    """Retourne l'audio en float32, 16 kHz, forme (échantillons, canaux)."""
    try:
        data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    except (sf.LibsndfileError, RuntimeError) as e:
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise SystemExit(
                f"Format non lu ({path.suffix}) : convertir en WAV, ou installer ffmpeg. ({e})"
            ) from None
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "audio.wav"
            subprocess.run([ffmpeg, "-loglevel", "error", "-y", "-i", str(path), "-vn", str(wav)], check=True)
            data, sr = sf.read(str(wav), dtype="float32", always_2d=True)
    if sr != SR:
        data = soxr.resample(data, sr, SR).astype(np.float32)
    return np.ascontiguousarray(data)


def load_mono(path: Path) -> np.ndarray:
    return np.ascontiguousarray(load(path).mean(axis=1, dtype=np.float32))


def stereo(left: np.ndarray, right: np.ndarray) -> np.ndarray:
    """Assemble deux canaux mono de longueurs éventuellement différentes."""
    n = max(len(left), len(right))
    out = np.zeros((n, 2), dtype=np.float32)
    out[: len(left), 0] = left
    out[: len(right), 1] = right
    return out


def save(path: Path, data: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), data, SR, subtype="PCM_16")
