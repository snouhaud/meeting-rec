import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from meeting_rec import review

NOTE = """---
date: 2026-12-18
---

# Réunion

**Date :** 2026-12-18 10:03 | **Durée :** 1 min

---

[00:00:00] **Participant 1:** On a ouvert le MCP sur la partie clique sens on prime.

[00:00:10] **Moi:** Et pour les L et m, euh, ça marche?

[00:00:20] **Participant 2:** Oui.
"""


@pytest.fixture
def server():
    """Faux serveur compatible OpenAI ; `answer` fixe les corrections renvoyées."""
    answer = {"corrections": []}
    seen = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"data": []}')

        def do_POST(self):
            seen.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()
            msg = {"choices": [{"message": {"content": json.dumps(answer, ensure_ascii=False)}}]}
            self.wfile.write(json.dumps(msg).encode())

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/v1", answer, seen
    srv.shutdown()


def test_review_applies_close_fixes_and_rejects_rewrites(server, tmp_path):
    url, answer, seen = server
    answer["corrections"] = [
        {"n": 1, "texte": "On a ouvert le MCP sur la partie Qlik Sense on-prem."},
        {"n": 2, "texte": "Résumé : question sur les modèles."},  # réécriture : refusée
        {"n": 9, "texte": "tour inexistant"},
    ]
    note = tmp_path / "r.md"
    note.write_text(NOTE, encoding="utf-8")
    assert review.review_note(note, url, ["Qlik Sense", "on-prem"]) == 1
    out = note.read_text(encoding="utf-8")
    assert "**Participant 1:** On a ouvert le MCP sur la partie Qlik Sense on-prem." in out
    assert "**Moi:** Et pour les L et m, euh, ça marche?" in out
    assert "**Transcription brute :** [[r.brut]]" in out and out.startswith("---\ndate")
    assert (tmp_path / "r.brut.md").read_text(encoding="utf-8") == NOTE
    sent = seen[0]["messages"]
    assert "Qlik Sense" in sent[0]["content"] and '"n": 3' in sent[1]["content"]


def test_review_twice_keeps_first_raw(server, tmp_path):
    url, answer, _ = server
    note = tmp_path / "r.md"
    note.write_text(NOTE, encoding="utf-8")
    review.review_note(note, url, [])
    review.review_note(note, url, [])
    out = note.read_text(encoding="utf-8")
    assert out.count("Transcription brute") == 1
    assert (tmp_path / "r.brut.md").read_text(encoding="utf-8") == NOTE


def test_review_without_server_leaves_note(tmp_path):
    note = tmp_path / "r.md"
    note.write_text(NOTE, encoding="utf-8")
    with pytest.raises(review.Unavailable):
        review.review_note(note, "http://127.0.0.1:9/v1", [])
    assert note.read_text(encoding="utf-8") == NOTE
    assert not (tmp_path / "r.brut.md").exists()


def test_accept():
    assert review.accept("le clique sens", "le Qlik Sense")
    assert not review.accept("même", "même")
    assert not review.accept("une longue phrase de la réunion avec des détails", "Résumé.")
