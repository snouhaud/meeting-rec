"""Transcription (Canary ou Parakeet), séparation des intervenants, retrait de l'écho."""

from __future__ import annotations

import difflib
import re
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np

from meeting_rec import models
from meeting_rec.audio_io import SR
from meeting_rec.config import Settings

Progress = Callable[[float], None]
Turn = tuple[float, float, int]

# Bruits transcrits seuls (« Uh. », « Yeah. », « Euh. »…)
FILLER = re.compile(r"(?i)(uh|um|mm+|hm+|yeah|oh|ah|euh|hein)[.!?,]*")


def make_recognizer(s: Settings):
    import sherpa_onnx

    if s.language == "auto":
        m = models.path(models.PARAKEET)
        return sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=str(m / "encoder.int8.onnx"), decoder=str(m / "decoder.int8.onnx"),
            joiner=str(m / "joiner.int8.onnx"), tokens=str(m / "tokens.txt"),
            num_threads=s.threads, model_type="nemo_transducer"), "parakeet-tdt-0.6b-v3"
    m = models.path(models.CANARY)
    return sherpa_onnx.OfflineRecognizer.from_nemo_canary(
        encoder=str(m / "encoder.int8.onnx"), decoder=str(m / "decoder.int8.onnx"),
        tokens=str(m / "tokens.txt"), src_lang=s.language, tgt_lang=s.language,
        num_threads=s.threads), f"canary-180m-flash ({s.language})"


def diarize(samples: np.ndarray, s: Settings) -> list[Turn]:
    """Tours de parole (début, fin, n° d'intervenant).
    Les empreintes vocales restent en mémoire, rien n'est enregistré."""
    import sherpa_onnx as so

    config = so.OfflineSpeakerDiarizationConfig(
        segmentation=so.OfflineSpeakerSegmentationModelConfig(
            pyannote=so.OfflineSpeakerSegmentationPyannoteModelConfig(
                model=str(models.path(models.SEGMENTATION) / "model.onnx")),
            num_threads=s.threads),
        embedding=so.SpeakerEmbeddingExtractorConfig(
            model=str(models.path(models.EMBEDDING)), num_threads=s.threads),
        clustering=so.FastClusteringConfig(num_clusters=s.speakers or -1, threshold=0.5),
        min_duration_on=0.3, min_duration_off=0.5)
    sd = so.OfflineSpeakerDiarization(config)
    return [(r.start, r.end, r.speaker) for r in sd.process(samples).sort_by_start_time()]


def speaker_label(label: str, n: int) -> str:
    """« Participants » + 0 → « Participant 1 »."""
    return f"{label[:-1] if label.endswith('s') else label} {n + 1}"


def who(turns: list[Turn], a: float, b: float, label: str) -> str:
    """Voix qui recouvre le plus le passage [a, b] ; à défaut, la plus proche dans le temps."""
    best, spk = -1e9, None
    for ta, tb, sp in turns:
        o = min(b, tb) - max(a, ta)
        if o > best:
            best, spk = o, sp
    return label if spk is None else speaker_label(label, spk)


def split_on_turns(start: float, end: float, turns: list[Turn] | None) -> list[tuple[float, float]]:
    """Coupe [start, end] aux changements d'intervenant (en gardant des morceaux > 0,3 s)."""
    cuts = sorted({t for a, b, _ in (turns or []) for t in (a, b)})
    bounds = [start] + [t for t in cuts if start + 0.3 < t < end - 0.3] + [end]
    return [(a, b) for a, b in zip(bounds, bounds[1:]) if b - a > 0.3]


def transcribe(samples: np.ndarray, recognizer, label: str, turns: list[Turn] | None = None,
               progress: Progress | None = None) -> list[dict]:
    """Découpe la parole (VAD), coupe aux changements d'intervenant si `turns`, puis transcrit."""
    import sherpa_onnx

    c = sherpa_onnx.VadModelConfig()
    c.silero_vad.model = str(models.path(models.VAD))
    c.silero_vad.min_silence_duration = 0.5
    c.silero_vad.min_speech_duration = 0.3
    c.silero_vad.max_speech_duration = 20
    c.sample_rate = SR
    vad = sherpa_onnx.VoiceActivityDetector(c, buffer_size_in_seconds=60)
    win = c.silero_vad.window_size
    segs: list[dict] = []
    total = len(samples)

    def decode(start: float, pcm: np.ndarray) -> None:
        st = recognizer.create_stream()
        st.accept_waveform(SR, pcm)
        recognizer.decode_stream(st)
        text = st.result.text.strip()
        if text and not FILLER.fullmatch(text):
            end = start + len(pcm) / SR
            segs.append({"start": start, "end": end, "text": text,
                         "who": who(turns, start, end, label) if turns else label})

    def drain() -> None:
        while not vad.empty():
            seg = vad.front
            pcm = np.array(seg.samples, dtype=np.float32)
            start = seg.start / SR
            for a, b in split_on_turns(start, start + len(pcm) / SR, turns):
                decode(a, pcm[int((a - start) * SR):int((b - start) * SR)])
            vad.pop()

    last = 0.0
    for i in range(0, total, win):
        vad.accept_waveform(samples[i:i + win])
        drain()
        if progress and time.time() - last > 1:
            progress(i / max(total, 1))
            last = time.time()
    vad.flush()
    drain()
    if progress:
        progress(1.0)
    return segs


def norm(t: str) -> str:
    return re.sub(r"[^\w ]", "", t.lower())


def drop_echo(mine: list[dict], others: list[dict]) -> list[dict]:
    """Retire du canal micro ce que le micro a capté des haut-parleurs (participants)."""
    kept = []
    for m in mine:
        near = " ".join(o["text"] for o in others if o["start"] < m["end"] + 2 and o["end"] > m["start"] - 2)
        if near:
            a, b = norm(m["text"]), norm(near)
            match = sum(x.size for x in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks())
            if a and match / len(a) > 0.6:
                continue
        kept.append(m)
    return kept


def join_turns(segs: list[dict]) -> list[dict]:
    """Regroupe les passages consécutifs d'une même voix (pause < 2 s, bloc < 60 s)."""
    out: list[dict] = []
    for s in sorted(segs, key=lambda s: s["start"]):
        p = out[-1] if out else None
        if p and p["who"] == s["who"] and s["start"] - p["end"] < 2.0 and s["end"] - p["start"] < 60:
            p["text"] += " " + s["text"]
            p["end"] = s["end"]
        else:
            out.append(dict(s))
    return out


def load_corrections(f: Path) -> list[tuple[re.Pattern, str]]:
    """Lignes « mal reconnu => correct » ; # pour un commentaire ; majuscules ignorées."""
    rules = []
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            if "=>" in line and not line.lstrip().startswith("#"):
                bad, good = (x.strip() for x in line.split("=>", 1))
                if bad:
                    rules.append((re.compile(rf"(?i)\b{re.escape(bad)}\b"), good))
    return rules


def apply_corrections(text: str, rules: list[tuple[re.Pattern, str]]) -> str:
    for pat, good in rules:
        text = pat.sub(good, text)
    return text
