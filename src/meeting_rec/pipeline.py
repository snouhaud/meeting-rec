"""Audio → note : séparation des intervenants, transcription, retrait de l'écho, note."""

from __future__ import annotations

import datetime as dt
import shutil
import time
from pathlib import Path

import numpy as np

from meeting_rec import audio_io, models, note, recordings, review, state, transcribe
from meeting_rec.audio_io import SR
from meeting_rec.config import Settings, corrections_file, glossary_file
from meeting_rec.log import fmt_dur, say


def _unique(path: Path) -> Path:
    if not path.exists():
        return path
    for i in range(2, 1000):
        p = path.with_name(f"{path.stem}-{i}{path.suffix}")
        if not p.exists():
            return p
    raise SystemExit(f"Trop de fichiers nommés {path.stem}*")


class Reporter:
    """Affiche la progression et la reporte dans state.json pour les interfaces."""

    def __init__(self, track: bool):
        self.track = track
        self.shown = -1

    def stage(self, name: str, lo: float, hi: float):
        def cb(frac: float) -> None:
            pct = int(lo + (hi - lo) * frac)
            if pct // 10 != self.shown // 10:
                say(f"  {pct} %")
            self.shown = pct
            if self.track:
                state.write(stage=name, progress=pct)
        cb(0.0)
        return cb


def run(mic: np.ndarray | None, system: np.ndarray, name: str, started: dt.datetime,
        s: Settings, audio_src: Path | None = None, stereo_out: np.ndarray | None = None,
        track: bool = False, note_path: Path | None = None) -> Path | None:
    """Transcrit et écrit la note. `audio_src` : fichier à joindre tel quel ;
    `stereo_out` : audio à enregistrer dans le coffre (enregistrement d'une session) ;
    `note_path` : note à remplacer (retranscription), l'ancienne passe en <note>.ancien.md."""
    models.ensure(s)
    duration = max(len(system), len(mic) if mic is not None else 0) / SR
    recognizer, engine = transcribe.make_recognizer(s)
    rep = Reporter(track)
    t0 = time.time()
    say(f"Transcription de {fmt_dur(duration)} d'audio avec {engine}…")

    turns = None
    split = 25 if mic is not None else 30
    end = 90 if s.review else 95
    if s.diarize:
        say("Séparation des intervenants…")
        cb = rep.stage("diarize", 0, split)
        turns = transcribe.diarize(system, s)
        cb(1.0)
        say(f"  {len({t[2] for t in turns})} intervenant(s) détecté(s).")
    if mic is not None:
        mine = transcribe.transcribe(mic, recognizer, s.me, progress=rep.stage("me", split, 55))
        theirs = transcribe.transcribe(system, recognizer, s.others, turns, rep.stage("others", 55, end))
        segs = transcribe.drop_echo(mine, theirs) + theirs
    else:
        segs = transcribe.transcribe(system, recognizer, s.others, turns, rep.stage("others", split, end))
    say(f"Transcrit en {fmt_dur(time.time() - t0)}.")
    if not segs:
        say("Aucune parole détectée : vérifier le micro, le volume, et la sortie audio de l'application "
            "(meeting-rec doctor).")
        return None

    rules = transcribe.load_corrections(corrections_file())
    turns_out = transcribe.join_turns(segs)
    for t in turns_out:
        t["text"] = transcribe.apply_corrections(t["text"], rules)

    slug = note.slugify(name, started.strftime("%Y-%m-%d_%H-%M-%S"))
    audio_link = None
    if s.keep_audio:
        s.audio_path.mkdir(parents=True, exist_ok=True)
        if audio_src is not None and audio_src.resolve().parent == s.audio_path.resolve():
            audio_file = audio_src  # déjà dans le coffre : pas de copie
        elif audio_src is not None:
            audio_file = _unique(s.audio_path / f"{slug}{audio_src.suffix.lower()}")
            shutil.copy2(audio_src, audio_file)
        else:
            audio_file = _unique(s.audio_path / f"{slug}.wav")
            audio_io.save(audio_file, stereo_out)
        try:
            audio_link = audio_file.resolve().relative_to(s.vault.resolve()).as_posix()
        except ValueError:
            audio_link = str(audio_file)

    s.notes_path.mkdir(parents=True, exist_ok=True)
    if note_path is not None:
        out = note_path
        replace_note(out)
    else:
        out = _unique(s.notes_path / f"{slug}.md")
    out.write_text(note.render(name, started, duration, engine, turns_out, audio_link), encoding="utf-8")
    if s.review:
        relire(out, s, rep.stage("review", end, 99))
    say(f"✓ Note : {out}")
    return out


def replace_note(note: Path) -> None:
    """Met la note et sa transcription brute de côté avant d'écrire la nouvelle version
    (une seule génération gardée : <note>.ancien.md, <note>.ancien.brut.md)."""
    old = recordings.old_path(note)
    for src, dst in ((note, old), (review.raw_path(note), review.raw_path(old))):
        if src.exists():
            src.replace(dst)
        else:
            dst.unlink(missing_ok=True)  # pas de brut d'une génération plus ancienne


def relire(out: Path, s: Settings, progress=None) -> bool:
    """Relecture par le LLM local ; sans serveur, la note reste telle quelle."""
    say(f"Relecture par le LLM ({s.review_url})…")
    try:
        review.review_note(out, s.review_url, review.load_glossary(glossary_file()), progress)
        return True
    except review.Unavailable as e:
        say(f"⚠️  Relecture sautée : {e}. Plus tard : meeting-rec review « {out} »")
        return False


def run_file(path: Path, name: str | None, s: Settings, track: bool = False,
             started: dt.datetime | None = None, note_path: Path | None = None) -> Path | None:
    """Fichier existant : stéréo = micro à gauche, participants à droite ; mono = tout le monde."""
    audio = audio_io.load(path)
    duration = len(audio) / SR
    if started is None:
        started = dt.datetime.fromtimestamp(path.stat().st_mtime) - dt.timedelta(seconds=duration)
    if audio.shape[1] >= 2:
        mic, system = np.ascontiguousarray(audio[:, 0]), np.ascontiguousarray(audio[:, -1])
    else:
        mic, system = None, np.ascontiguousarray(audio[:, 0])
    return run(mic, system, name or path.stem, started, s, audio_src=path, track=track, note_path=note_path)


def run_session(session: Path, name: str, started: dt.datetime, s: Settings,
                track: bool = False) -> Path | None:
    mic = audio_io.load_mono(session / "mic.wav")
    system = audio_io.load_mono(session / "system.wav")
    both = audio_io.stereo(mic, system)
    return run(np.ascontiguousarray(both[:, 0]), np.ascontiguousarray(both[:, 1]), name, started, s,
               stereo_out=both, track=track)
