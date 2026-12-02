"""Note Markdown (format compatible tapeback : « [hh:mm:ss] **Nom:** texte »)."""

from __future__ import annotations

import datetime as dt
import re

from meeting_rec.log import fmt_dur, fmt_ts


def slugify(name: str, fallback: str) -> str:
    slug = re.sub(r"[^\w.-]+", "-", name).strip("-.")
    return slug[:120] or fallback


def render(name: str, started: dt.datetime, duration: float, engine: str,
           turns: list[dict], audio_link: str | None) -> str:
    lines = [f"[{fmt_ts(t['start'])}] **{t['who']}:** {t['text']}" for t in turns]
    front = [
        "---",
        f"date: {started:%Y-%m-%d}",
        f'time: "{started:%H:%M}"',
        f'duration: "{fmt_ts(duration)}"',
    ]
    if audio_link:
        front.append(f'audio: "[[{audio_link}]]"')
    front += [
        f"engine: {engine}",
        "tags:",
        "  - meeting",
        "  - transcript",
        "---",
    ]
    title = name.replace("\n", " ").strip() or f"Réunion du {started:%Y-%m-%d %H:%M}"
    return (
        "\n".join(front) + "\n\n"
        f"# {title}\n\n"
        f"**Date :** {started:%Y-%m-%d %H:%M} | **Durée :** {fmt_dur(duration)}\n\n---\n\n"
        + "\n\n".join(lines) + "\n"
    )
