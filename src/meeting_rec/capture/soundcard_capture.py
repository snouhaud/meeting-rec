"""Windows et macOS : micro avec la bibliothèque soundcard.

- Windows : le son de l'ordinateur vient du « loopback » WASAPI de la sortie par défaut
  (aucun pilote à installer).
- macOS : le système ne permet pas de capter le son de sortie sans API dédiée. On utilise
  l'outil `audiotee` (Core Audio taps, macOS 14.2+) s'il est installé
  (`meeting-rec setup --audiotee`) ; sinon seul le micro est enregistré.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time

import numpy as np

from meeting_rec.audio_io import SR
from meeting_rec.capture import Capture
from meeting_rec.capture.aligned import AlignedWriter
from meeting_rec.config import DATA_DIR

DEVICE_RATE = 48000


def _com_init() -> None:
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.ole32.CoInitializeEx(None, 0)  # chaque thread doit initialiser COM


def record_device(get_device, writer: AlignedWriter, stop: threading.Event, errors: list) -> None:
    """Lit un périphérique soundcard jusqu'à `stop`, rééchantillonne en 16 kHz, écrit."""
    import soxr

    try:
        _com_init()
        device = get_device()
        resampler = soxr.ResampleStream(DEVICE_RATE, SR, 1, dtype="float32")
        # macOS refuse un blocksize au-delà de la plage du périphérique (souvent 480) : on garde son défaut.
        blocksize = DEVICE_RATE // 50 if sys.platform == "win32" else None
        with device.recorder(samplerate=DEVICE_RATE, blocksize=blocksize) as rec:
            while not stop.is_set():
                data = rec.record(numframes=None)  # ce qui est disponible, éventuellement rien
                if data is None or len(data) == 0:
                    writer.pad_to_now()
                    time.sleep(0.02)
                    continue
                mono = np.asarray(data, dtype=np.float32).mean(axis=1)
                writer.write(resampler.resample_chunk(mono))
    except Exception as e:  # remonté à l'utilisateur à la fin
        errors.append(f"{type(e).__name__}: {e}")
    finally:
        writer.close()


class _SoundcardCapture(Capture):
    def start(self) -> None:
        self.stop_event = threading.Event()
        self.errors: list[str] = []
        t0 = time.monotonic()
        self.threads: list[threading.Thread] = []
        self._start_mic(t0)
        self._start_system(t0)

    def _thread(self, target, *args) -> None:
        t = threading.Thread(target=target, args=args, daemon=True)
        t.start()
        self.threads.append(t)

    def _start_mic(self, t0: float) -> None:
        import soundcard as sc
        writer = AlignedWriter(self.mic_path, t0)
        self._thread(record_device, sc.default_microphone, writer, self.stop_event, self.errors)

    def _start_system(self, t0: float) -> None:
        raise NotImplementedError

    def alive(self) -> bool:
        return not self.errors

    def stop(self) -> None:
        self.stop_event.set()
        for t in self.threads:
            t.join(timeout=10)
        if self.errors:
            raise SystemExit("Erreur d'enregistrement : " + " ; ".join(self.errors))


class WindowsCapture(_SoundcardCapture):
    def _start_system(self, t0: float) -> None:
        import soundcard as sc

        def loopback():
            return sc.get_microphone(id=str(sc.default_speaker().name), include_loopback=True)

        writer = AlignedWriter(self.system_path, t0)
        self._thread(record_device, loopback, writer, self.stop_event, self.errors)


def audiotee_path() -> str | None:
    local = DATA_DIR / "bin" / "audiotee"
    return str(local) if local.exists() else shutil.which("audiotee")


class MacCapture(_SoundcardCapture):
    def warnings(self) -> list[str]:
        if not audiotee_path():
            return ["audiotee n'est pas installé : seul le micro sera enregistré, pas le son des "
                    "participants. Installer : meeting-rec setup --audiotee (macOS 14.2+, outils Xcode)."]
        return []

    def _start_system(self, t0: float) -> None:
        writer = AlignedWriter(self.system_path, t0)
        tool = audiotee_path()
        if not tool:
            # Canal vide mais présent, pour garder le même format stéréo.
            self._thread(self._silence, writer)
            return
        log = open(self.session / "audiotee.log", "wb")
        # Nouvelle session : Ctrl+C dans le terminal ne tue pas audiotee, c'est stop() qui l'arrête.
        self.tee = subprocess.Popen([tool, "--sample-rate", str(SR)], stdout=subprocess.PIPE, stderr=log,
                                    start_new_session=True)
        self._thread(self._read_tee, writer)

    def _silence(self, writer: AlignedWriter) -> None:
        while not self.stop_event.wait(0.5):
            writer.pad_to_now()
        writer.close()

    def _read_tee(self, writer: AlignedWriter) -> None:
        fd = self.tee.stdout.fileno()
        rest = b""
        try:
            while not self.stop_event.is_set():
                chunk = os.read(fd, 6400)
                if not chunk:
                    if self.stop_event.is_set():
                        break
                    if self.tee.poll() is not None:
                        self.errors.append("audiotee s'est arrêté (voir audiotee.log dans la session ; "
                                           "autoriser l'enregistrement audio du système dans Réglages).")
                        break
                    continue
                chunk = rest + chunk
                cut = len(chunk) - len(chunk) % 2
                rest = chunk[cut:]
                writer.write(np.frombuffer(chunk[:cut], dtype="<i2").astype(np.float32) / 32768)
        finally:
            writer.close()

    def stop(self) -> None:
        self.stop_event.set()  # avant d'arrêter audiotee : sa fin n'est alors pas une erreur
        tee = getattr(self, "tee", None)
        if tee and tee.poll() is None:
            tee.terminate()
        super().stop()


def install_audiotee() -> str:
    """Compile audiotee (Swift) dans le dossier de données. macOS uniquement."""
    if sys.platform != "darwin":
        raise SystemExit("audiotee ne sert que sous macOS.")
    for tool in ("git", "swift"):
        if not shutil.which(tool):
            raise SystemExit(f"{tool} est introuvable : installer les outils Xcode (xcode-select --install).")
    src = DATA_DIR / "src" / "audiotee"
    if src.exists():
        subprocess.run(["git", "-C", str(src), "pull", "--ff-only"], check=True)
    else:
        src.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "--depth", "1", "https://github.com/makeusabrew/audiotee", str(src)],
                       check=True)
    subprocess.run(["swift", "build", "-c", "release"], cwd=src, check=True)
    built = subprocess.run(["swift", "build", "-c", "release", "--show-bin-path"], cwd=src, check=True,
                           capture_output=True, text=True).stdout.strip()
    dest = DATA_DIR / "bin" / "audiotee"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(os.path.join(built, "audiotee"), dest)
    return str(dest)
