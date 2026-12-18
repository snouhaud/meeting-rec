"""Relecture de la transcription par un LLM local (API compatible OpenAI : llama.cpp, Ollama…).

Le LLM ne corrige que les mots mal reconnus (jargon du glossaire, noms propres, sigles) et ne
renvoie que les tours qu'il change. Garde-fous : un tour trop réécrit est ignoré. La note
d'origine est conservée à côté, dans <note>.brut.md.
"""

from __future__ import annotations

import difflib
import json
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

from meeting_rec.log import say

LINE = re.compile(r"^(\[\d\d:\d\d:\d\d\] \*\*[^*]+:\*\* )(.*)$")
BATCH = 40          # tours par requête
MIN_RATIO = 0.6     # ressemblance minimale entre le tour d'origine et sa correction
RAW_SUFFIX = ".brut"

PROMPT = """Tu relis la transcription automatique d'une réunion en français. La reconnaissance \
vocale a mal transcrit des termes techniques, des noms de produits, des sigles et des mots \
anglais (par exemple « clique sens » pour « Qlik Sense », « on prime » pour « on-prem », \
« L et m » pour « LLM »).

Corrige UNIQUEMENT ces mots mal reconnus, en t'aidant du glossaire et du contexte :
- remplace un mot seulement par un terme qui se prononce presque pareil (« clique » → « Qlik ») ;
- ne remplace jamais un nom de produit ou d'organisation par un autre ;
- ne supprime aucun mot, même incompréhensible, et n'en ajoute pas ;
- ne résume pas, ne reformule pas, ne corrige ni le style ni la grammaire de l'oral, garde les \
hésitations (« euh ») ;
- dans le doute, ne change rien.

Glossaire (orthographe correcte) :
{glossary}

Réponds uniquement en JSON : {{"corrections": [{{"n": <numéro du tour>, "texte": "<tour \
corrigé en entier>"}}]}}, avec seulement les tours que tu modifies ({{"corrections": []}} si \
aucun)."""


class Unavailable(Exception):
    """Serveur absent ou réponse inutilisable."""


def load_glossary(f: Path) -> list[str]:
    if not f.exists():
        return []
    return [x.strip() for x in f.read_text(encoding="utf-8").splitlines()
            if x.strip() and not x.lstrip().startswith("#")]


def _post(url: str, body: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def check(base: str) -> None:
    try:
        with urllib.request.urlopen(f"{base}/models", timeout=5) as r:
            r.read()
    except (urllib.error.URLError, OSError) as e:
        raise Unavailable(f"pas de serveur LLM sur {base} ({getattr(e, 'reason', e)})") from None


def _ask(base: str, system: str, turns: list[tuple[int, str, str]]) -> dict[int, str]:
    user = "\n".join(json.dumps({"n": n, "qui": who, "texte": text}, ensure_ascii=False)
                     for n, who, text in turns)
    body = {
        "model": "local",
        "temperature": 0,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "response_format": {"type": "json_object"},
        # Qwen et apparentés : pas de raisonnement, la tâche est mécanique.
        "chat_template_kwargs": {"enable_thinking": False},
    }
    try:
        data = _post(f"{base}/chat/completions", body, timeout=900)
        content = data["choices"][0]["message"]["content"]
        content = re.sub(r"(?s)^.*?<\/think>|^```(?:json)?|```$", "", content.strip()).strip()
        out = json.loads(content).get("corrections", [])
        return {int(c["n"]): str(c["texte"]).strip() for c in out if "n" in c and "texte" in c}
    except (urllib.error.URLError, OSError) as e:
        raise Unavailable(f"le serveur LLM ne répond plus ({getattr(e, 'reason', e)})") from None
    except (KeyError, IndexError, TypeError, ValueError) as e:
        say(f"  réponse du LLM illisible, lot ignoré ({e})")
        return {}


def accept(before: str, after: str) -> bool:
    """La correction reste proche de l'original : pas de résumé ni de réécriture."""
    if not after or after == before:
        return False
    return difflib.SequenceMatcher(None, before.lower(), after.lower(), autojunk=False).ratio() >= MIN_RATIO


def review_text(text: str, base: str, glossary: list[str],
                progress: Callable[[float], None] | None = None) -> tuple[str, int]:
    """Relit les lignes « [hh:mm:ss] **Nom:** texte » d'une note ; renvoie (note, nb de tours changés)."""
    lines = text.split("\n")
    turns = [(i, m) for i, line in enumerate(lines) if (m := LINE.match(line))]
    system = PROMPT.format(glossary="\n".join(f"- {g}" for g in glossary) or "(vide)")
    changed = 0
    for k in range(0, len(turns), BATCH):
        batch = turns[k:k + BATCH]
        sent = [(n, m.group(1).split("**")[1].rstrip(":"), m.group(2)) for n, (_, m) in enumerate(batch, k + 1)]
        fixes = _ask(base, system, sent)
        for n, (i, m) in enumerate(batch, k + 1):
            if n in fixes and accept(m.group(2), fixes[n]):
                lines[i] = m.group(1) + fixes[n]
                changed += 1
        if progress:
            progress(min(1.0, (k + BATCH) / len(turns)))
    return "\n".join(lines), changed


def raw_path(note: Path) -> Path:
    return note.with_name(note.stem + RAW_SUFFIX + note.suffix)


def review_note(note: Path, base: str, glossary: list[str],
                progress: Callable[[float], None] | None = None) -> int:
    """Relit la note en place ; la version d'origine va dans <note>.brut.md (si absente).
    Lève Unavailable si le serveur ne répond pas : la note reste alors intacte."""
    check(base)
    original = note.read_text(encoding="utf-8")
    t0 = time.time()
    reviewed, changed = review_text(original, base, glossary, progress)
    raw = raw_path(note)
    if not raw.exists():
        raw.write_text(original, encoding="utf-8")
    link = f"**Transcription brute :** [[{raw.stem}]]"
    if link not in reviewed:
        # sous la ligne Date / Durée, avant le séparateur qui précède la transcription
        reviewed = reviewed.replace("\n\n---\n\n[", f"\n\n{link}\n\n---\n\n[", 1)
    note.write_text(reviewed, encoding="utf-8")
    say(f"Relu en {round(time.time() - t0)} s : {changed} tour(s) corrigé(s). Brut : {raw.name}")
    return changed
