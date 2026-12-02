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
