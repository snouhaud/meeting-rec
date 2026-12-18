"""Test de bout en bout : télécharge les modèles et transcrit un vrai enregistrement.

Lancé à part (pytest -m models) : ≈ 200 Mo de modèles, mis en cache par la CI.
"""

import os
from pathlib import Path

import pytest

from meeting_rec import config, models, pipeline


@pytest.mark.models
def test_transcribe_sample(tmp_path, monkeypatch):
    monkeypatch.setenv("MEETING_REC_VAULT", str(tmp_path / "coffre"))
    monkeypatch.setenv("MEETING_REC_LANGUAGE", "en")
    monkeypatch.setenv("MEETING_REC_MODEL", "canary")  # léger pour la CI (Cohere ≈ 1,7 Go)
    s = config.load()
    models.ensure(s)
    sample = models.path(models.CANARY) / "test_wavs" / "en.wav"
    out = pipeline.run_file(sample, "sample", s)
    assert out and out.exists()
    text = out.read_text(encoding="utf-8").lower()
    assert "**participant" in text
    assert len(text.split("---")[-1].split()) > 10, text
    assert (tmp_path / "coffre" / "attachments" / "audio" / "sample.wav").exists()
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        Path(os.environ["GITHUB_STEP_SUMMARY"]).write_text("```\n" + out.read_text(encoding="utf-8") + "\n```\n")
