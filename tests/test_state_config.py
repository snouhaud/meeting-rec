import importlib
import os

import numpy as np
import pytest
import soundfile as sf


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    """Dossiers isolés : réglages, état et données dans tmp_path."""
    from meeting_rec import config, state
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(state, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(state, "STATE_FILE", tmp_path / "state" / "state.json")
    for k in list(os.environ):
        if k.startswith("MEETING_REC_"):
            monkeypatch.delenv(k)
    return tmp_path


def test_state_roundtrip(dirs):
    from meeting_rec import state
    assert state.read()["state"] == "idle"
    state.write(state="recording", pid=os.getpid(), name="Réunion")
    d = state.read()
    assert d["state"] == "recording" and d["name"] == "Réunion" and "updated_at" in d
    assert state.busy()


def test_state_dead_pid_resets(dirs):
    from meeting_rec import state
    state.write(state="recording", pid=999_999_999)
    assert state.read()["state"] == "idle"
    state.write(state="transcribing", pid=999_999_999)
    assert state.read()["state"] == "error"


def test_state_corrupt_file(dirs):
    from meeting_rec import state
    state.STATE_DIR.mkdir(parents=True)
    state.STATE_FILE.write_text("{pas du json", encoding="utf-8")
    assert state.read()["state"] == "idle"


def test_config_priority(dirs, monkeypatch):
    from meeting_rec import config
    config.CONFIG_DIR.mkdir(parents=True)
    (config.CONFIG_DIR / "env").write_text("MEETING_REC_LANG=en\nMEETING_REC_SPEAKERS=3\n", encoding="utf-8")
    (config.CONFIG_DIR / "config.toml").write_text('vault = "~/coffre"\nspeakers = 2\n', encoding="utf-8")
    s = config.load()
    assert s.language == "en"          # ancien fichier env, nom LANG accepté
    assert s.speakers == 2             # config.toml passe avant env
    assert s.vault.name == "coffre"
    monkeypatch.setenv("MEETING_REC_LANGUAGE", "de")
    assert config.load().language == "de"
    assert config.load({"language": "fr", "diarize": "0"}).diarize is False


def test_config_rejects_bad_language(dirs, monkeypatch):
    from meeting_rec import config
    monkeypatch.setenv("MEETING_REC_LANGUAGE", "it")
    with pytest.raises(SystemExit):
        config.load()


def test_aligned_writer_fills_gaps(tmp_path):
    from meeting_rec.audio_io import SR
    from meeting_rec.capture.aligned import AlignedWriter
    now = [0.0]
    w = AlignedWriter(tmp_path / "a.wav", t0=0.0, clock=lambda: now[0])
    now[0] = 1.0
    w.write(np.ones(SR, dtype=np.float32) * 0.5)     # 1 s livrée à t = 1 s : à l'heure
    now[0] = 3.0
    w.pad_to_now()                                     # 2 s sans rien (loopback muet)
    now[0] = 4.0
    w.write(np.ones(SR, dtype=np.float32) * 0.5)
    w.close()
    data, sr = sf.read(tmp_path / "a.wav")
    assert sr == SR and abs(len(data) - 4 * SR) < 0.3 * SR
    assert abs(data[:SR]).mean() > 0.4 and abs(data[int(1.5 * SR):int(2.5 * SR)]).max() == 0


def test_audio_io_resample_and_stereo(tmp_path):
    from meeting_rec import audio_io
    t = np.arange(48000) / 48000
    sf.write(tmp_path / "x.wav", np.stack([np.sin(2 * np.pi * 440 * t)] * 2, axis=1), 48000)
    a = audio_io.load(tmp_path / "x.wav")
    assert a.shape == (16000, 2) and a.dtype == np.float32
    st = audio_io.stereo(np.ones(10, np.float32), np.ones(5, np.float32))
    assert st.shape == (10, 2) and st[7, 1] == 0


def test_cli_parser():
    cli = importlib.import_module("meeting_rec.cli")
    a = cli.build_parser().parse_args(["start", "Point", "projet", "-l", "en", "-n", "3"])
    assert a.name == ["Point", "projet"] and a.language == "en" and a.speakers == 3


def test_recordings_listing_and_note_replacement(dirs, monkeypatch):
    import datetime as dt
    from meeting_rec import config, pipeline, recordings, review
    monkeypatch.setenv("MEETING_REC_VAULT", str(dirs / "coffre"))
    s = config.load()
    s.audio_path.mkdir(parents=True)
    s.notes_path.mkdir(parents=True)
    wav = s.audio_path / "2026-12-18_10-03-40.wav"
    sf.write(str(wav), np.zeros((16000 * 3, 2), dtype=np.float32), 16000)
    (s.audio_path / "orphelin.flac").write_bytes(b"")  # illisible : durée inconnue, pas de plantage
    note = s.notes_path / "Point-projet.md"
    note.write_text('---\ndate: 2026-12-18\ntime: "10:03"\n'
                    'audio: "[[attachments/audio/2026-12-18_10-03-40.wav]]"\n---\n\n# Point projet\n\ntexte v1\n',
                    encoding="utf-8")
    review.raw_path(note).write_text("brut v1", encoding="utf-8")
    (s.notes_path / "Point-projet.ancien.md").write_text("v0", encoding="utf-8")

    items = {i["audio"]: i for i in recordings.listing(s)}
    it = items[str(wav.resolve())]
    assert (it["name"], it["started_at"], it["duration"], it["note"]) == \
        ("Point projet", "2026-12-18T10:03", 3, str(note))
    assert items[str((s.audio_path / "orphelin.flac").resolve())]["note"] is None
    assert recordings.note_meta(note) == ("Point projet", dt.datetime(2026, 12, 18, 10, 3))

    pipeline.replace_note(note)
    assert not note.exists() and not review.raw_path(note).exists()
    assert (s.notes_path / "Point-projet.ancien.md").read_text(encoding="utf-8").endswith("texte v1\n")
    assert (s.notes_path / "Point-projet.ancien.brut.md").read_text(encoding="utf-8") == "brut v1"
    # Les copies ne sont pas prises pour des notes d'enregistrement.
    note.write_text("v2", encoding="utf-8")
    pipeline.replace_note(note)
    assert not (s.notes_path / "Point-projet.ancien.brut.md").exists()
