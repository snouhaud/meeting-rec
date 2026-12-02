"""Linux : PipeWire ou PulseAudio, via parecord (paquet libpulse / pipewire-pulse)."""

from __future__ import annotations

import json
import shutil
import signal
import subprocess

from meeting_rec.audio_io import SR
from meeting_rec.capture import Capture


def _pactl_json(*args: str):
    out = subprocess.run(["pactl", "-f", "json", *args], capture_output=True, text=True, timeout=5)
    return json.loads(out.stdout)


class PulseCapture(Capture):
    procs: list[subprocess.Popen]

    def warnings(self) -> list[str]:
        if not shutil.which("parecord"):
            raise SystemExit("parecord est introuvable : installer le paquet libpulse (ou pulseaudio-utils).")
        return routing_warnings()

    def start(self) -> None:
        rec = ["parecord", "--file-format=wav", "--format=s16le", f"--rate={SR}", "--channels=1"]
        # Nouvelle session : Ctrl+C dans le terminal ne tue pas les enregistreurs,
        # c'est meeting-rec qui les arrête proprement (en-tête WAV finalisé).
        self.procs = [
            subprocess.Popen(rec + ["--device=@DEFAULT_SOURCE@", str(self.mic_path)], start_new_session=True),
            subprocess.Popen(rec + ["--device=@DEFAULT_MONITOR@", str(self.system_path)], start_new_session=True),
        ]

    def alive(self) -> bool:
        return all(p.poll() is None for p in self.procs)

    def stop(self) -> None:
        for p in self.procs:
            if p.poll() is None:
                p.send_signal(signal.SIGINT)
        for p in self.procs:
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()


def routing_warnings() -> list[str]:
    """Une application qui joue ailleurs que sur la sortie par défaut ne sera pas enregistrée."""
    if not shutil.which("pactl"):
        return []
    try:
        default = subprocess.run(["pactl", "get-default-sink"], capture_output=True, text=True,
                                 timeout=5).stdout.strip()
        sinks = {s["index"]: s["name"] for s in _pactl_json("list", "sinks")}
        inputs = _pactl_json("list", "sink-inputs")
    except Exception:
        return []
    out = []
    for i in inputs:
        sink = sinks.get(i.get("sink"))
        app = i.get("properties", {}).get("application.name", "?")
        # Les filtres (ex. audio_effect.* d'Asahi) renvoient vers la sortie par défaut.
        if sink and sink != default and not sink.startswith("audio_effect"):
            out.append(f"{app} joue sur {sink}, mais l'enregistrement suit la sortie par défaut "
                       f"({default}) : le son des participants ne serait pas enregistré. "
                       f"Corriger : pactl set-default-sink {sink} (ou « Par défaut » dans l'application).")
    return out
