"""Transcription (Cohere, Canary ou Parakeet), séparation des intervenants, retrait de l'écho."""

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
FILLER = re.compile(r"(?i)(uh|um|mm+|hm+|yeah|oh|ah|euh|hein)[.!?,…]*")
# Silence ajouté autour de chaque passage : sans lui, Cohere perd souvent le dernier mot.
PAD = 0.5
# Plus court morceau de parole attribué à une autre voix que celle du passage qui l'entoure :
# en dessous, le modèle manque de contexte et invente du texte.
MIN_TURN = 2.0
# Voix entendue moins longtemps que ça : rattachée à la voix la plus ressemblante.
MIN_VOICE = 10.0


def make_recognizer(s: Settings):
    import sherpa_onnx

    if s.language == "auto":
        m = models.path(models.PARAKEET)
        return sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=str(m / "encoder.int8.onnx"), decoder=str(m / "decoder.int8.onnx"),
            joiner=str(m / "joiner.int8.onnx"), tokens=str(m / "tokens.txt"),
            num_threads=s.threads, model_type="nemo_transducer"), "parakeet-tdt-0.6b-v3"
    if s.model == "cohere":
        m = models.path(models.COHERE)
        return sherpa_onnx.OfflineRecognizer.from_cohere_transcribe(
            encoder=str(m / "encoder.int8.onnx"), decoder=str(m / "decoder.int8.onnx"),
            tokens=str(m / "tokens.txt"), language=s.language, num_threads=s.threads), \
            f"cohere-transcribe ({s.language})"
    m = models.path(models.CANARY)
    return sherpa_onnx.OfflineRecognizer.from_nemo_canary(
        encoder=str(m / "encoder.int8.onnx"), decoder=str(m / "decoder.int8.onnx"),
        tokens=str(m / "tokens.txt"), src_lang=s.language, tgt_lang=s.language,
        num_threads=s.threads), f"canary-180m-flash ({s.language})"


def diarize(samples: np.ndarray, s: Settings) -> list[Turn]:
    """Tours de parole (début, fin, n° d'intervenant, numérotés dans l'ordre d'arrivée).
    Les empreintes vocales restent en mémoire, rien n'est enregistré.

    Le regroupement de sherpa-onnx découpe une même personne en dizaines de « voix » (103 sur
    une réunion d'une heure avec une demi-douzaine de personnes) : on le laisse découper finement, puis
    `merge_voices` réunit les voix qui se ressemblent. Avec `speakers` connu, sherpa-onnx
    regroupe directement en ce nombre de voix."""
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
    turns = [(r.start, r.end, r.speaker) for r in sd.process(samples).sort_by_start_time()]
    if not s.speakers:
        turns = merge_voices(turns, voice_prints(samples, turns, s), s.diarize_threshold)
    return renumber(turns)


def voice_prints(samples: np.ndarray, turns: list[Turn], s: Settings) -> dict[int, np.ndarray]:
    """Une empreinte normalisée par voix, calculée sur ses plus longs passages (60 s au plus)."""
    import sherpa_onnx as so

    ex = so.SpeakerEmbeddingExtractor(so.SpeakerEmbeddingExtractorConfig(
        model=str(models.path(models.VOICE)), num_threads=s.threads))
    prints = {}
    for spk in sorted({t[2] for t in turns}):
        pcm, total = [], 0.0
        for a, b, _ in sorted((t for t in turns if t[2] == spk), key=lambda t: t[0] - t[1]):
            pcm.append(samples[int(a * SR):int(b * SR)])
            total += b - a
            if total > 60:
                break
        st = ex.create_stream()
        st.accept_waveform(SR, np.concatenate(pcm))
        st.input_finished()
        e = np.array(ex.compute(st), dtype=np.float32)
        prints[spk] = e / (np.linalg.norm(e) or 1.0)
    return prints


def merge_voices(turns: list[Turn], prints: dict[int, np.ndarray], threshold: float) -> list[Turn]:
    """Réunit les voix dont les empreintes se ressemblent (lien moyen, similarité cosinus ≥
    `threshold`) ; les voix entendues moins de MIN_VOICE s rejoignent la plus ressemblante."""
    spoken: dict[int, float] = {}
    for a, b, spk in turns:
        spoken[spk] = spoken.get(spk, 0.0) + b - a
    big = [k for k in sorted(spoken) if spoken[k] >= MIN_VOICE and k in prints]
    if not big:
        return turns
    sim = {(i, j): float(prints[i] @ prints[j]) for i in prints for j in prints}
    link = lambda g, h: sum(sim[i, j] for i in g for j in h) / (len(g) * len(h))  # noqa: E731
    groups = [[k] for k in big]
    while len(groups) > 1:
        score, i, j = max((link(groups[i], groups[j]), i, j)
                          for i in range(len(groups)) for j in range(i + 1, len(groups)))
        if score < threshold:
            break
        groups[i] += groups.pop(j)
    owner = {k: g[0] for g in groups for k in g}
    for k in spoken:
        if k not in owner:
            owner[k] = max(groups, key=lambda g: link([k], g) if k in prints else 0.0)[0]
    return [(a, b, owner[spk]) for a, b, spk in turns]


def renumber(turns: list[Turn]) -> list[Turn]:
    """Numérote les voix dans l'ordre de leur première prise de parole."""
    order: dict[int, int] = {}
    for _, _, spk in sorted(turns):
        order.setdefault(spk, len(order))
    return [(a, b, order[spk]) for a, b, spk in turns]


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


def split_on_turns(start: float, end: float, turns: list[Turn] | None,
                   min_len: float = MIN_TURN) -> list[tuple[float, float]]:
    """Coupe [start, end] aux changements d'intervenant, sans laisser de morceau de moins de
    `min_len` secondes : une courte intervention est laissée à la voix qui l'entoure."""
    runs: list[list] = []  # [début, fin, voix], voix consécutives identiques fusionnées
    for a, b, spk in sorted(turns or []):
        a, b = max(a, start), min(b, end)
        if b <= a:
            continue
        if runs and runs[-1][2] == spk:
            runs[-1][1] = max(runs[-1][1], b)
        elif not runs or b > runs[-1][1]:
            runs.append([max(a, runs[-1][1]) if runs else a, b, spk])
    if len(runs) < 2:
        return [(start, end)]
    # Limites entre voix : au milieu du silence qui les sépare ; bords étendus au passage.
    bounds = [start] + [(p[1] + n[0]) / 2 if n[0] > p[1] else n[0] for p, n in zip(runs, runs[1:])] + [end]
    pieces = [[a, b, r[2]] for a, b, r in zip(bounds, bounds[1:], runs)]
    while len(pieces) > 1:
        i = min(range(len(pieces)), key=lambda k: pieces[k][1] - pieces[k][0])
        if pieces[i][1] - pieces[i][0] >= min_len:
            break
        # le plus court morceau rejoint son voisin le plus long
        j = i - 1 if i == len(pieces) - 1 or (i > 0 and pieces[i - 1][1] - pieces[i - 1][0]
                                               >= pieces[i + 1][1] - pieces[i + 1][0]) else i + 1
        lo, hi = min(i, j), max(i, j)
        pieces[lo:hi + 1] = [[pieces[lo][0], pieces[hi][1], pieces[j][2]]]
        k = 1
        while k < len(pieces):  # voisins devenus identiques
            if pieces[k][2] == pieces[k - 1][2]:
                pieces[k - 1][1] = pieces.pop(k)[1]
            else:
                k += 1
    return [(a, b) for a, b, _ in pieces]


def transcribe(samples: np.ndarray, recognizer, label: str, turns: list[Turn] | None = None,
               progress: Progress | None = None) -> list[dict]:
    """Découpe la parole (VAD), coupe aux changements d'intervenant si `turns`, puis transcrit."""
    import sherpa_onnx

    c = sherpa_onnx.VadModelConfig()
    c.silero_vad.model = str(models.path(models.VAD))
    c.silero_vad.min_silence_duration = 0.5
    c.silero_vad.min_speech_duration = 0.3
    c.silero_vad.max_speech_duration = 25
    c.sample_rate = SR
    vad = sherpa_onnx.VoiceActivityDetector(c, buffer_size_in_seconds=60)
    win = c.silero_vad.window_size
    segs: list[dict] = []
    total = len(samples)

    pad = np.zeros(int(PAD * SR), dtype=np.float32)

    def decode(start: float, pcm: np.ndarray) -> None:
        st = recognizer.create_stream()
        st.accept_waveform(SR, np.concatenate([pad, pcm, pad]))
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
            # Point ajouté par le modèle à la coupure d'une phrase en cours (« pour. rendre »).
            if s["text"][:1].islower() and p["text"].endswith(".") and not p["text"].endswith(".."):
                p["text"] = p["text"][:-1]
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
