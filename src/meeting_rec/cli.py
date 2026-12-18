"""Ligne de commande : meeting-rec start | stop | process | retranscribe | list | review | status | setup |
doctor | config."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import signal
import sys
import time
from pathlib import Path

from meeting_rec import __version__, capture, config, models, notify, pipeline, recordings, state
from meeting_rec.config import CONFIG_DIR, DATA_DIR, SESSIONS_DIR, STATE_DIR
from meeting_rec.log import fmt_dur, say


def _overrides(a: argparse.Namespace) -> dict:
    return {
        "language": getattr(a, "language", None),
        "speakers": getattr(a, "speakers", None),
        "diarize": "0" if getattr(a, "no_diarize", False) else None,
        "model": getattr(a, "model", None),
        "review": "1" if getattr(a, "review", False) else ("0" if getattr(a, "no_review", False) else None),
    }


# ---------------------------------------------------------------- start / stop


def cmd_start(a: argparse.Namespace) -> int:
    if busy := state.busy():
        sys.exit(f"Déjà en cours ({busy['state']}) : « meeting-rec stop » pour arrêter.")
    s = config.load(_overrides(a))
    models.ensure(s)  # téléchargés avant la réunion plutôt qu'après

    started = dt.datetime.now()
    stamp = started.strftime("%Y-%m-%d_%H-%M-%S")
    name = " ".join(a.name).strip() or stamp
    session = SESSIONS_DIR / stamp
    session.mkdir(parents=True, exist_ok=True)
    rec = capture.for_platform(session)
    warnings = rec.warnings()
    for w in warnings:
        say(f"⚠️  {w}")

    stop_file = state.stop_request_file(session)
    stop_file.unlink(missing_ok=True)
    stopping: list[float] = []

    def on_signal(*_):
        # Ctrl+C peut arriver en double (terminal + lanceur) : on ignore les répétitions 3 s,
        # ensuite un nouveau Ctrl+C interrompt la transcription.
        if stopping and time.time() - stopping[0] > 3:
            raise KeyboardInterrupt
        if not stopping:
            stopping.append(time.time())

    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)

    rec.start()
    state.write(state="recording", pid=os.getpid(), name=name, started_at=started.isoformat(timespec="seconds"),
                session=str(session), stage=None, progress=0, error=None, warnings=warnings)
    say(f"● Enregistrement : {name}  (Ctrl+C ou « meeting-rec stop » pour arrêter et transcrire)")
    try:
        while not stopping and not stop_file.exists() and rec.alive():
            time.sleep(0.3)
        if not stopping:
            stopping.append(time.time())
        rec.stop()
        say(f"■ Arrêté après {fmt_dur(time.time() - started.timestamp())}.")
        state.write(state="transcribing", stage="load", progress=0)
        out = pipeline.run_session(session, name, started, s, track=True)
    except BaseException as e:
        msg = "Interrompu." if isinstance(e, KeyboardInterrupt) else str(e) or type(e).__name__
        state.write(state="error", pid=None, error=msg)
        say(f"Fichiers conservés dans {session}")
        if a.notify:
            notify.send("Réunion non transcrite", f"{msg} Audio conservé dans {session}")
        raise
    if out is None:
        # Pas une panne : on revient au repos ; la notification et le terminal préviennent.
        state.write(state="idle", pid=None, stage=None, error="Aucune parole détectée.")
        say(f"Fichiers conservés dans {session}")
        if a.notify:
            notify.send("Aucune parole détectée",
                        "Vérifier le micro et la sortie audio de l'application (meeting-rec doctor).")
        return 1
    state.write(state="idle", pid=None, stage=None, progress=100, last_note=str(out), error=None)
    shutil.rmtree(session, ignore_errors=True)
    if a.notify:
        notify.send("Compte rendu prêt", name, open_path=out)
    return 0


def cmd_stop(a: argparse.Namespace) -> int:
    data = state.busy()
    if not data or data.get("state") != "recording":
        if data:
            say("Transcription en cours : rien à arrêter.")
            return 0
        sys.exit("Aucun enregistrement en cours.")
    state.stop_request_file(data["session"]).touch()
    say("Arrêt demandé : la transcription commence.")
    if a.wait:
        while (d := state.read()).get("state") in state.BUSY:
            time.sleep(1)
        if d.get("state") == "error":
            sys.exit(f"Erreur : {d.get('error')}")
        print(d.get("last_note", ""))
    return 0


# ---------------------------------------------------------------- process


def cmd_process(a: argparse.Namespace) -> int:
    f = Path(a.file).expanduser()
    if not f.exists():
        sys.exit(f"Fichier introuvable : {f}")
    s = config.load(_overrides(a))
    return 0 if pipeline.run_file(f, a.name, s) else 1


def _interrupt(*_) -> None:
    raise KeyboardInterrupt


def cmd_retranscribe(a: argparse.Namespace) -> int:
    """Refait la transcription d'un enregistrement du coffre ; sa note est remplacée, l'ancienne
    version gardée dans <note>.ancien.md. Suivi dans state.json comme un enregistrement."""
    f = Path(a.file).expanduser()
    if not f.is_file():
        sys.exit(f"Fichier introuvable : {f}")
    if busy := state.busy():
        sys.exit(f"Déjà en cours ({busy['state']}) : attendre la fin.")
    s = config.load(_overrides(a))
    note = recordings.notes_by_audio(s).get(f.resolve())
    title, started = recordings.note_meta(note) if note else (None, None)
    name = title or f.stem
    signal.signal(signal.SIGTERM, _interrupt)  # systemctl stop : état « error » plutôt qu'orphelin
    state.write(state="transcribing", pid=os.getpid(), name=name, started_at=None, session=None,
                stage="load", progress=0, error=None, warnings=[])
    say(f"Retranscription de « {name} »" + (f" (remplace {note.name})" if note else ""))
    try:
        out = pipeline.run_file(f, name, s, track=True, started=started, note_path=note)
    except BaseException as e:
        msg = "Interrompu." if isinstance(e, KeyboardInterrupt) else str(e) or type(e).__name__
        state.write(state="error", pid=None, error=msg)
        if a.notify:
            notify.send("Retranscription échouée", f"{name} : {msg}")
        raise
    if out is None:
        state.write(state="idle", pid=None, stage=None, error="Aucune parole détectée.")
        if a.notify:
            notify.send("Aucune parole détectée", name)
        return 1
    state.write(state="idle", pid=None, stage=None, progress=100, last_note=str(out), error=None)
    if a.notify:
        notify.send("Transcription refaite", name, open_path=out)
    return 0


def cmd_list(a: argparse.Namespace) -> int:
    items = recordings.listing(config.load(), a.limit)
    if a.json:
        print(json.dumps(items, ensure_ascii=False))
        return 0
    for r in items:
        dur = fmt_dur(r["duration"]) if r["duration"] is not None else "?"
        print(f"{r['started_at'].replace('T', ' ')}  {dur:>14}  {r['name']}\n    {r['audio']}"
              + (f"\n    {r['note']}" if r["note"] else "\n    (pas de note)"))
    return 0


def cmd_review(a: argparse.Namespace) -> int:
    f = Path(a.note).expanduser()
    if not f.exists():
        sys.exit(f"Note introuvable : {f}")
    s = config.load({"review_url": a.url})
    return 0 if pipeline.relire(f, s) else 1


# ---------------------------------------------------------------- status / setup / doctor / config


def cmd_status(a: argparse.Namespace) -> int:
    data = state.read()
    if a.json:
        s = config.load()
        data["models_missing"] = models.missing(s)
        data["notes_dir"] = str(s.notes_path)
        data["version"] = __version__
        print(json.dumps(data, ensure_ascii=False))
        return 0
    st = data.get("state", "idle")
    if st == "recording":
        since = dt.datetime.fromisoformat(data["started_at"])
        say(f"● Enregistrement « {data.get('name')} » depuis {fmt_dur((dt.datetime.now() - since).total_seconds())}")
    elif st == "transcribing":
        say(f"Transcription « {data.get('name')} » : {data.get('progress', 0)} % ({data.get('stage')})")
    elif st == "error":
        say(f"Dernière erreur : {data.get('error')}")
    else:
        say("Au repos.")
    if data.get("last_note"):
        say(f"Dernière note : {data['last_note']}")
    return 0


def cmd_setup(a: argparse.Namespace) -> int:
    s = config.load(_overrides(a))
    models.ensure(s)
    say(f"✓ Modèles prêts dans {models.MODELS_DIR}")
    if a.audiotee:
        from meeting_rec.capture.soundcard_capture import install_audiotee
        say(f"✓ audiotee installé : {install_audiotee()}")
    return 0


def cmd_doctor(a: argparse.Namespace) -> int:
    s = config.load()
    ok = True
    say(f"meeting-rec {__version__} — {sys.platform}, Python {sys.version.split()[0]}")
    say(f"Réglages : {CONFIG_DIR / 'config.toml'}")
    say(f"Notes : {s.notes_path}   Langue : {s.language}   Modèle : {models.asr(s)}   "
        f"Séparation : {'oui' if s.diarize else 'non'}")
    if s.review:
        from meeting_rec import review
        try:
            review.check(s.review_url)
            say(f"✓ Relecture : LLM joignable sur {s.review_url}")
        except review.Unavailable as e:
            say(f"⚠️  Relecture : {e} (la note sera écrite sans relecture)")
    missing = models.missing(s)
    if missing:
        ok = False
        say(f"✗ Modèles manquants : {', '.join(missing)} → meeting-rec setup")
    else:
        say("✓ Modèles présents")
    try:
        warnings = capture.for_platform(STATE_DIR).warnings()
    except SystemExit as e:
        warnings, ok = [str(e)], False
    for w in warnings:
        ok = False
        say(f"⚠️  {w}")
    if sys.platform.startswith("linux") and shutil.which("pactl"):
        import subprocess
        run = lambda *c: subprocess.run(["pactl", *c], capture_output=True, text=True).stdout.strip()  # noqa: E731
        src = run("get-default-source")
        say(f"Micro : {src} — {run('get-source-volume', src).splitlines()[0] if src else '?'}")
        say(f"Sortie enregistrée : {run('get-default-sink')}.monitor")
    if not warnings:
        say("✓ Capture audio : rien à signaler")
    return 0 if ok else 1


def cmd_config(a: argparse.Namespace) -> int:
    f = CONFIG_DIR / "config.toml"
    if not f.exists():
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        f.write_text(config.CONFIG_TEMPLATE, encoding="utf-8")
        say(f"Créé : {f}")
    gloss = config.glossary_file()
    if not gloss.exists():
        gloss.write_text("# Glossaire pour la relecture par le LLM (review = 1) : un terme par ligne, "
                         "écrit correctement.\n# Noms de produits, de clients, sigles, mots anglais "
                         "du métier… Exemples :\n# Kubernetes\n# on-prem\n", encoding="utf-8")
    corr = config.corrections_file()
    if not corr.exists():
        corr.write_text("# Corrections appliquées aux transcriptions : « mal reconnu => correct », "
                        "une par ligne (majuscules ignorées)\n", encoding="utf-8")
    s = config.load()
    print(f"config       {f}\ncorrections  {corr}\nglossaire    {gloss}\nmodèles      {models.MODELS_DIR}\n"
          f"état         {STATE_DIR}\ndonnées      {DATA_DIR}\nnotes        {s.notes_path}\naudio        {s.audio_path}")
    return 0


# ---------------------------------------------------------------- main


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="meeting-rec",
        description="Enregistre une réunion (micro + son de l'ordinateur) et la transcrit en local, "
                    "intervenants séparés, en note Markdown.")
    p.add_argument("--version", action="version", version=f"meeting-rec {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    def tuning(sp):
        sp.add_argument("--language", "-l", choices=config.LANGS, help="langue imposée, ou auto")
        sp.add_argument("--speakers", "-n", type=int, help="nombre de participants s'il est connu")
        sp.add_argument("--no-diarize", action="store_true", help="ne pas séparer les participants")
        sp.add_argument("--model", "-m", choices=config.MODELS, help="modèle pour une langue imposée")
        sp.add_argument("--review", action="store_true", help="relire avec le LLM local (voir review_url)")
        sp.add_argument("--no-review", action="store_true", help="ne pas relire avec le LLM local")

    sp = sub.add_parser("start", help="enregistrer ; Ctrl+C ou « meeting-rec stop » pour arrêter et transcrire")
    sp.add_argument("name", nargs="*", help="nom de la réunion")
    sp.add_argument("--notify", action="store_true",
                    help="notification de bureau à la fin (bouton « Ouvrir » la note)")
    tuning(sp)
    sp.set_defaults(func=cmd_start)

    sp = sub.add_parser("stop", help="arrêter l'enregistrement en cours")
    sp.add_argument("--wait", action="store_true", help="attendre la note et afficher son chemin")
    sp.set_defaults(func=cmd_stop)

    sp = sub.add_parser("process", help="transcrire un fichier (stéréo : micro à gauche, participants à droite)")
    sp.add_argument("file")
    sp.add_argument("name", nargs="?", help="nom de la réunion (défaut : nom du fichier)")
    tuning(sp)
    sp.set_defaults(func=cmd_process)

    sp = sub.add_parser("retranscribe", help="refaire la transcription d'un enregistrement (remplace sa note, "
                                             "garde l'ancienne en .ancien.md)")
    sp.add_argument("file")
    sp.add_argument("--notify", action="store_true", help="notification de bureau à la fin")
    tuning(sp)
    sp.set_defaults(func=cmd_retranscribe)

    sp = sub.add_parser("list", help="derniers enregistrements du coffre et leurs notes")
    sp.add_argument("--json", action="store_true")
    sp.add_argument("--limit", "-n", type=int, default=8)
    sp.set_defaults(func=cmd_list)

    sp = sub.add_parser("review", help="relire une note avec le LLM local (corrige le jargon)")
    sp.add_argument("note")
    sp.add_argument("--url", help="API compatible OpenAI (défaut : review_url des réglages)")
    sp.set_defaults(func=cmd_review)

    sp = sub.add_parser("status", help="état : repos, enregistrement, transcription")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=cmd_status)

    sp = sub.add_parser("setup", help="télécharger les modèles")
    tuning(sp)
    sp.add_argument("--audiotee", action="store_true", help="macOS : installer audiotee (son de l'ordinateur)")
    sp.set_defaults(func=cmd_setup)

    sub.add_parser("doctor", help="vérifier micro, son de l'ordinateur et modèles").set_defaults(func=cmd_doctor)
    sub.add_parser("config", help="créer et afficher les fichiers de réglages").set_defaults(func=cmd_config)
    return p


def main() -> None:
    if sys.platform == "win32":
        for stream in (sys.stdout, sys.stderr):
            stream.reconfigure(encoding="utf-8")
    a = build_parser().parse_args()
    try:
        sys.exit(a.func(a))
    except KeyboardInterrupt:
        sys.exit(130)
