"""Écriture d'un canal calée sur l'horloge.

Certaines sources ne livrent rien quand il n'y a pas de son (loopback WASAPI sous
Windows quand rien ne joue). Pour que le micro et le son de l'ordinateur restent alignés,
on comble les trous par du silence d'après le temps écoulé depuis le début commun.
"""

from __future__ import annotations

import time

import numpy as np
import soundfile as sf

from meeting_rec.audio_io import SR

MAX_DRIFT = 0.25  # secondes de retard tolérées avant d'insérer du silence


class AlignedWriter:
    def __init__(self, path, t0: float, clock=time.monotonic):
        self.file = sf.SoundFile(str(path), "w", SR, 1, "PCM_16")
        self.t0 = t0
        self.clock = clock
        self.written = 0

    def _fill(self, incoming: int) -> None:
        expected = int((self.clock() - self.t0) * SR)
        gap = expected - (self.written + incoming)
        if gap > MAX_DRIFT * SR:
            self.file.write(np.zeros(gap, dtype=np.float32))
            self.written += gap

    def write(self, mono: np.ndarray) -> None:
        if len(mono):
            self._fill(len(mono))
            self.file.write(mono.astype(np.float32, copy=False))
            self.written += len(mono)

    def pad_to_now(self) -> None:
        self._fill(0)

    def close(self) -> None:
        self.pad_to_now()
        self.file.close()
