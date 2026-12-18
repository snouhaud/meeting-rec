import datetime as dt

from meeting_rec import note, transcribe
from meeting_rec.log import fmt_dur, fmt_ts


def seg(start, end, who, text):
    return {"start": start, "end": end, "who": who, "text": text}


def test_drop_echo_removes_speaker_bleed():
    others = [seg(5, 10, "Participant 1", "Pour tester la qualité de votre appel, enregistrez un message.")]
    mine = [
        seg(5.5, 10, "Moi", "Pour tester la qualité de votre appel enregistrez un message"),
        seg(12, 15, "Moi", "Bonjour à tous, on commence."),
    ]
    kept = transcribe.drop_echo(mine, others)
    assert [m["text"] for m in kept] == ["Bonjour à tous, on commence."]


def test_drop_echo_keeps_distant_repetition():
    # Même phrase, mais 20 s plus tard (le test Teams qui rejoue le message) : pas un écho.
    others = [seg(30, 35, "Participant 2", "C'est un test de transcription.")]
    mine = [seg(5, 9, "Moi", "C'est un test de transcription.")]
    assert transcribe.drop_echo(mine, others) == mine


def test_join_turns_merges_close_segments_of_same_speaker():
    out = transcribe.join_turns([
        seg(0, 3, "A", "Bonjour."), seg(3.5, 6, "A", "Ça va ?"), seg(6.2, 8, "B", "Oui."),
        seg(20, 22, "B", "Plus tard."),
    ])
    assert [(t["who"], t["text"]) for t in out] == [("A", "Bonjour. Ça va ?"), ("B", "Oui."), ("B", "Plus tard.")]


def test_join_turns_caps_block_length():
    segs = [seg(i * 10, i * 10 + 9, "A", f"p{i}") for i in range(8)]
    assert len(transcribe.join_turns(segs)) > 1


def test_who_and_labels():
    turns = [(0.0, 10.0, 0), (10.0, 20.0, 1)]
    assert transcribe.who(turns, 1, 4, "Participants") == "Participant 1"
    assert transcribe.who(turns, 12, 19, "Participants") == "Participant 2"
    # Aucun recouvrement : la voix la plus proche.
    assert transcribe.who(turns, 20.5, 21, "Participants") == "Participant 2"


def test_split_on_turns():
    turns = [(0.0, 28.0, 0), (28.0, 37.0, 1)]
    assert transcribe.split_on_turns(22.0, 37.0, turns) == [(22.0, 28.0), (28.0, 37.0)]
    assert transcribe.split_on_turns(1.0, 5.0, None) == [(1.0, 5.0)]


def test_filler():
    assert transcribe.FILLER.fullmatch("Uh.")
    assert transcribe.FILLER.fullmatch("Euh")
    assert not transcribe.FILLER.fullmatch("Oui, tout à fait.")


def test_corrections(tmp_path):
    f = tmp_path / "corrections.txt"
    f.write_text("# commentaire\nO Marshi => Omarchy\nTIMS => Teams\n", encoding="utf-8")
    rules = transcribe.load_corrections(f)
    assert transcribe.apply_corrections("Sous o marshi avec TIMS et timsy", rules) == "Sous Omarchy avec Teams et timsy"
    assert transcribe.load_corrections(tmp_path / "absent.txt") == []


def test_note_render():
    started = dt.datetime(2026, 12, 2, 12, 24)
    md = note.render("Point projet", started, 125, "canary-180m-flash (fr)",
                     [seg(7, 10, "Participant 1", "Bonjour.")], "attachments/audio/x.wav")
    assert md.startswith("---\ndate: 2026-12-02\ntime: \"12:24\"\nduration: \"00:02:05\"\n")
    assert 'audio: "[[attachments/audio/x.wav]]"' in md
    assert "# Point projet" in md
    assert "[00:00:07] **Participant 1:** Bonjour." in md
    assert "audio:" not in note.render("x", started, 1, "e", [], None)


def test_slugify():
    assert note.slugify("Point projet / client: X", "fb") == "Point-projet-client-X"
    assert note.slugify("///", "fb") == "fb"


def test_formats():
    assert fmt_ts(3725) == "01:02:05"
    assert fmt_dur(42) == "42 s"
    assert fmt_dur(125) == "2 min 05 s"
    assert fmt_dur(3700) == "1 h 01 min"


def test_split_on_turns_keeps_short_interjections():
    # « Oui. » de 0,8 s au milieu d'un long passage : pas de découpe, il est laissé à la voix qui l'entoure.
    turns = [(0.0, 10.0, 0), (10.2, 11.0, 1), (11.0, 20.0, 0)]
    assert transcribe.split_on_turns(0.0, 20.0, turns) == [(0.0, 20.0)]
    # Une vraie réponse de 6 s est coupée, au milieu du silence entre les deux voix.
    turns = [(0.0, 10.0, 0), (10.4, 16.0, 1)]
    assert transcribe.split_on_turns(0.0, 16.0, turns) == [(0.0, 10.2), (10.2, 16.0)]
    # Un débris d'une autre voix au bord du passage rejoint son voisin.
    assert transcribe.split_on_turns(0.0, 8.0, [(0.0, 0.7, 3), (0.7, 8.0, 0)]) == [(0.0, 8.0)]


def test_merge_voices_and_renumber():
    import numpy as np
    a, b = np.array([1.0, 0.0]), np.array([0.0, 1.0])
    near_a = np.array([0.95, 0.31]) / np.linalg.norm([0.95, 0.31])
    prints = {5: a, 7: near_a, 2: b, 9: near_a}
    turns = [(0, 30, 5), (30, 50, 2), (50, 80, 7), (80, 82, 9)]  # 9 : 2 s seulement
    merged = transcribe.merge_voices(turns, prints, threshold=0.5)
    assert merged[0][2] == merged[2][2] == merged[3][2] != merged[1][2]
    assert transcribe.renumber(merged) == [(0, 30, 0), (30, 50, 1), (50, 80, 0), (80, 82, 0)]
    # Seuil au-dessus de la ressemblance : les voix restent séparées.
    kept = transcribe.merge_voices(turns, prints, threshold=0.99)
    assert len({t[2] for t in kept}) == 3


def test_join_turns_drops_period_at_vad_cut():
    out = transcribe.join_turns([seg(0, 3, "A", "On a ouvert le MCP pour."), seg(3.2, 6, "A", "rendre accessible."),
                                 seg(6.5, 8, "A", "Voilà."), seg(8.2, 9, "A", "Euh...")])
    assert out[0]["text"] == "On a ouvert le MCP pour rendre accessible. Voilà. Euh..."
