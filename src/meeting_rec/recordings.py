"""Enregistrements du coffre et notes qui leur correspondent (pour les retranscrire)."""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

import soundfile as sf

from meeting_rec.config import Settings

AUDIO = {".wav", ".flac", ".ogg", ".opus", ".mp3", ".m4a", ".mp4", ".webm"}
OLD = ".ancien"   # <note>.ancien.md : la version remplacée par une retranscription
AUDIO_LINE = re.compile(r'^audio:\s*"?\[\[(.+?)\]\]"?\s*$')


def is_side_note(p: Path) -> bool:
    """Copies à côté d'une note : <note>.brut.md, <note>.ancien.md, <note>.ancien.brut.md."""
    return p.stem.endswith((".brut", OLD))


def old_path(note: Path) -> Path:
    return note.with_name(note.stem + OLD + note.suffix)


def _front(note: Path) -> list[str]:
    """En-tête YAML et titre : les 40 premières lignes suffisent."""
    try:
        with note.open(encoding="utf-8") as f:
            return [next(f, "").rstrip("\n") for _ in range(40)]
    except OSError:
        return []


def notes_by_audio(s: Settings) -> dict[Path, Path]:
    """Fichier audio (chemin résolu) → note qui le cite dans son en-tête."""
    out: dict[Path, Path] = {}
    if not s.notes_path.is_dir():
        return out
    for note in sorted(s.notes_path.glob("*.md")):
        if is_side_note(note):
            continue
        for line in _front(note):
            if m := AUDIO_LINE.match(line):
                p = Path(m.group(1))
                out[(p if p.is_absolute() else s.vault / p).resolve()] = note
                break
    return out


def note_meta(note: Path) -> tuple[str | None, dt.datetime | None]:
    """Titre et début de la réunion lus dans la note."""
    title = date = time = None
    for line in _front(note):
        if line.startswith("date:") and not date:
            date = line[5:].strip().strip('"')
        elif line.startswith("time:") and not time:
            time = line[5:].strip().strip('"')
        elif line.startswith("# ") and not title:
            title = line[2:].strip()
    try:
        started = dt.datetime.fromisoformat(f"{date} {time or '00:00'}") if date else None
    except ValueError:
        started = None
    return title, started


def duration(path: Path) -> float | None:
    try:
        return sf.info(str(path)).duration
    except (RuntimeError, sf.LibsndfileError):
        return None


def listing(s: Settings, limit: int = 8) -> list[dict]:
    """Les derniers enregistrements du dossier audio, du plus récent au plus ancien."""
    if not s.audio_path.is_dir():
        return []
    files = [p for p in s.audio_path.iterdir() if p.is_file() and p.suffix.lower() in AUDIO]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    notes = notes_by_audio(s)
    out = []
    for p in files[:max(0, limit)]:
        note = notes.get(p.resolve())
        title, started = note_meta(note) if note else (None, None)
        dur = duration(p)
        if started is None:
            started = dt.datetime.fromtimestamp(p.stat().st_mtime) - dt.timedelta(seconds=dur or 0)
        out.append({
            "audio": str(p.resolve()),
            "name": title or p.stem,
            "started_at": started.isoformat(timespec="minutes"),
            "duration": round(dur) if dur is not None else None,
            "note": str(note) if note else None,
        })
    return out
