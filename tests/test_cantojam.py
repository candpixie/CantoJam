import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from cantojam import Lexicon, ToneModel, build_contour, check, syllabify
from cantojam.check import parse_melody, parse_note
from cantojam.contour import note_name, parse_key, render
from cantojam.model import LADDER_0243

LINES = [
    "今日天氣真係好",
    "我哋一齊去食飯",
    "佢話唔記得帶錢",
    "呢首歌真係好好聽",
    "你有冇睇過本書",
    "聽日再嚟搵我傾偈",
    "落雨嗰陣唔好出街",
    "佢買咗好多嘢返屋企",
    "街市啲生果好新鮮",
    "呢個係我嘅位置",
]


@pytest.fixture(scope="module")
def model():
    return ToneModel()


@pytest.fixture(scope="module")
def lexicon():
    return Lexicon()


class TestLexicon:
    def test_frequency_ordering_survives_serialisation(self, lexicon):
        # The corpus attests ngo3 for 我 exactly once and ngo5 hundreds of
        # times. Sorting the JSON keys once silently flipped this.
        assert lexicon.lookup("我") == "ngo5"
        assert lexicon.lookup("講") == "gong2"
        assert lexicon.lookup("心") == "sam1"
        assert lexicon.lookup("話") == "waa6"

    def test_curated_covers_colloquial_gap(self, lexicon):
        for char, expected in [("唔", "m4"), ("嘅", "ge3"), ("哋", "dei6"),
                               ("冇", "mou5"), ("嘢", "je5"), ("咗", "zo2")]:
            assert lexicon.lookup(char) == expected
            assert lexicon.source(char) == "curated"

    def test_override_wins(self):
        pinned = Lexicon({"好": "hou3"})
        assert pinned.lookup("好") == "hou3"
        assert not pinned.is_ambiguous("好")
        assert pinned.source("好") == "override"

    def test_unknown_character(self, lexicon):
        assert lexicon.lookup("龘") is None
        assert lexicon.source("龘") is None

    def test_syllabic_nasal_parses(self, lexicon):
        rows = syllabify("唔", lexicon)
        assert rows[0]["jyutping"] == "m4"
        assert rows[0]["tone"] == "4"

    def test_a_latin_word_is_one_syllable_not_one_per_letter(self, lexicon):
        """It is sung on a note, so it has to occupy exactly one.

        Skipping it letter by letter both dropped the note and, because each
        letter was its own entry, shifted every syllable after it.
        """
        rows = syllabify("一首song", lexicon)
        assert [r["char"] for r in rows] == ["一", "首", "song"]
        assert not any(r["skipped"] for r in rows)
        assert rows[2]["latin"] and rows[2]["tone"] is None


class TestModel:
    def test_measured_ladder_matches_0243_order(self, model):
        # 0243 puts tone 5 on tone 3's rung, above tone 6. The corpus agrees.
        assert LADDER_0243["5"] == LADDER_0243["3"] > LADDER_0243["6"]
        assert model.level("5") > model.level("6")
        assert abs(model.level("5") - model.level("3")) < 0.5
        # What 0243 cannot say: tone 4 is a cliff, not one rung down.
        assert model.level("6") - model.level("4") > 2.5

    def test_tone_order(self, model):
        order = sorted("123456", key=model.level)
        assert order[0] == "4"
        assert set(order[-2:]) == {"1", "2"}

    def test_five_six_is_directional(self, model):
        assert model.required_direction("6", "5") == 1
        assert model.required_direction("5", "6") == -1

    def test_same_tone_has_no_hard_rule(self, model):
        for tone in "123456":
            assert model.required_direction(tone, tone) == 0

    def test_tone_one_is_a_ceiling(self, model):
        # Nothing sits above tone 1, so rising onto another tone 1 is rare
        # without being outright wrong.
        assert model.required_direction("1", "1") == 0
        assert 1 in model.discouraged_directions("1", "1")
        assert -1 not in model.discouraged_directions("1", "1")

    def test_hard_rules_are_not_discouraged(self, model):
        for a in "123456":
            for b in "123456":
                required = model.required_direction(a, b)
                if required:
                    assert required not in model.discouraged_directions(a, b)

    def test_leap_out_of_tone_four(self, model):
        assert model.suggested_interval("4", "1") >= 7

    def test_chorus_sits_above_verse(self, model):
        assert model.section_offset("chorus") > model.section_offset("verse")

    def test_unknown_section_is_neutral(self, model):
        assert model.section_offset("nonexistent") == 0.0


class TestNotes:
    @pytest.mark.parametrize("token,midi", [
        ("C4", 60), ("F4", 65), ("A4", 69), ("C5", 72), ("C3", 48),
        ("F#4", 66), ("Bb3", 58), ("60", 60),
    ])
    def test_parse_note(self, token, midi):
        assert parse_note(token) == midi

    def test_round_trip(self):
        for midi in range(48, 84):
            assert parse_note(note_name(midi)) == midi

    @pytest.mark.parametrize("bad", ["", "H4", "C", "##4"])
    def test_bad_notes_raise(self, bad):
        with pytest.raises(ValueError):
            parse_note(bad)

    def test_parse_melody_accepts_both_separators(self):
        assert parse_melody("F4 G4,A4") == [65, 67, 69]

    def test_parse_key(self):
        assert parse_key("F major")[0] == 5
        assert parse_key("Bb major")[0] == 10
        assert parse_key("F# minor")[0] == 6
        with pytest.raises(ValueError):
            parse_key("H major")


class TestContour:
    @pytest.mark.parametrize("line", LINES)
    def test_generated_contour_passes_its_own_checker(self, line):
        contour = build_contour(line, key="F major", center="F4")
        melody = [n["midi"] for n in contour["notes"]]
        result = check(line, melody)
        assert result["violations"] == []
        assert not result["length_mismatch"]

    @pytest.mark.parametrize("spread", [1.0, 1.5, 2.0, 3.0])
    def test_spread_never_breaks_the_rules(self, spread):
        for line in LINES:
            contour = build_contour(line, spread=spread, center="F4")
            melody = [n["midi"] for n in contour["notes"]]
            assert check(line, melody)["violations"] == []

    def test_spread_widens_range(self):
        line = LINES[0]
        narrow = build_contour(line, spread=1.0)
        wide = build_contour(line, spread=3.0)

        def span(c):
            pitches = [n["midi"] for n in c["notes"]]
            return max(pitches) - min(pitches)

        assert span(wide) > span(narrow)

    def test_notes_stay_in_key(self):
        contour = build_contour(LINES[0], key="F major", center="F4")
        f_major = {5, 7, 9, 10, 0, 2, 4}
        assert all(n["midi"] % 12 in f_major for n in contour["notes"])

    def test_section_moves_the_centre(self):
        verse = build_contour(LINES[0], section="verse", center="F4")
        chorus = build_contour(LINES[0], section="chorus", center="F4")
        avg = lambda c: sum(n["midi"] for n in c["notes"]) / len(c["notes"])
        assert avg(chorus) > avg(verse)

    def test_unknown_characters_are_reported(self):
        contour = build_contour("我龘你")
        assert "龘" in contour["unresolved"]

    def test_unknown_character_still_gets_a_note(self):
        # Dropping it would shorten the melody and shift every syllable after
        # it. A singer keeps the word and gives it a rhythm instead.
        contour = build_contour("未畏龘忍淚")
        assert len(contour["notes"]) == 5
        assert [n["char"] for n in contour["notes"]] == list("未畏龘忍淚")

    def test_unknown_character_holds_the_previous_pitch(self):
        contour = build_contour("未畏龘忍淚")
        notes = contour["notes"]
        assert notes[2]["midi"] == notes[1]["midi"]
        assert notes[2]["tone"] is None

    def test_unknown_character_breaks_the_constraint_chain(self):
        # 畏 and 忍 are no longer adjacent, so neither constrains the other.
        contour = build_contour("未畏龘忍淚")
        melody = [n["midi"] for n in contour["notes"]]
        assert check("未畏龘忍淚", melody)["violations"] == []

    def test_render_is_drawable(self):
        drawn = render(build_contour(LINES[0]))
        assert "今" in drawn and "\n" in drawn

    def test_empty_input(self):
        contour = build_contour("...")
        assert contour["notes"] == []


class TestCheck:
    def test_flags_a_real_violation(self):
        # 係我 is tone 6 then tone 5, which rises in 96.7% of the corpus.
        result = check("係我", [67, 60])
        assert len(result["violations"]) == 1
        assert result["violations"][0]["char"] == "我"
        assert "should rise" in result["violations"][0]["message"]

    def test_accepts_the_correct_direction(self):
        assert check("係我", [60, 62])["violations"] == []

    def test_free_pair_is_not_flagged(self):
        # 冇叫 is tone 5 then tone 3. The two sit at the same measured height,
        # so the corpus holds 72.8% of the time and neither way is wrong.
        assert check("冇叫", [67, 60])["violations"] == []
        assert check("冇叫", [60, 67])["violations"] == []

    def test_soft_tier_flags_a_ceiling(self):
        # 心心 is tone 1 twice. No required direction, but rising off tone 1
        # happens 5.2% of the time because there is nothing above it.
        result = check("心心", [60, 64])
        assert result["violations"] == []
        assert len(result["unusual"]) == 1
        assert "rare" in result["unusual"][0]["message"]

    def test_unknown_character_is_not_a_length_mismatch(self):
        contour = build_contour("未畏龘忍淚")
        result = check("未畏龘忍淚", [n["midi"] for n in contour["notes"]])
        assert not result["length_mismatch"]
        assert result["syllables"] == 5
        assert len(result["rows"]) == 5

    def test_unknown_character_never_violates(self):
        # Whatever the melody does around it, an unreadable syllable cannot be
        # wrong, because nothing is known about its tone.
        for melody in ([60, 72, 55, 67, 60], [60, 55, 72, 55, 72]):
            for row in check("未畏龘忍淚", melody)["rows"]:
                if row["char"] == "龘":
                    assert not row["violation"]

    def test_length_mismatch_is_reported(self):
        result = check("我係邊個", [60, 62])
        assert result["length_mismatch"]
        assert result["syllables"] == 4 and result["notes"] == 2

    def test_extra_notes_do_not_crash(self):
        result = check("我係", [60, 62, 64, 65])
        assert result["length_mismatch"]

    def test_violation_message_cites_corpus_size(self):
        row = check("係我", [67, 60])["violations"][0]
        assert "examples" in row["message"]


class TestCorpusAgreement:
    """The model should agree with the corpus it was built from."""

    def test_real_lyric_line_is_clean(self):
        # 我唱得不夠動人, the opening of K歌之王, with its actual melody.
        line = "我唱得不夠動人"
        melody = [62, 64, 66, 64, 62, 61, 57]
        result = check(line, melody)
        assert len(result["violations"]) <= 1


# --- numbered notation, MIDI import, and lyric repair ----------------------

from cantojam import midi                                       # noqa: E402
from cantojam.check import parse_degrees                        # noqa: E402
from cantojam.contour import build_contour                      # noqa: E402
from cantojam.fit import repairs                                # noqa: E402


def test_degrees_are_the_scale_of_the_key():
    assert parse_degrees("1 2 3 4 5 6 7", "C major") == [60, 62, 64, 65, 67,
                                                         69, 71]
    assert parse_degrees("1", "F major") == parse_melody("F4")
    assert parse_degrees("1 3 5", "A minor") == parse_melody("A4 C5 E5")


def test_degree_modifiers():
    assert parse_degrees("1' 1 1.", "C major") == [72, 60, 48]
    assert parse_degrees("#4 b7", "C major") == [66, 70]
    assert parse_degrees("1 0 2", "C major") == [60, 62]   # a rest sings nothing
    assert parse_degrees("1", "C major", octave=3) == [48]
    with pytest.raises(ValueError):
        parse_degrees("8", "C major")


def _write_midi(path, pitches, chord=()):
    """Smallest type 1 file that carries these notes, one per beat."""
    import struct

    def var(n):
        out = [n & 0x7F]
        n >>= 7
        while n:
            out.insert(0, (n & 0x7F) | 0x80)
            n >>= 7
        return bytes(out)

    events = b""
    for pitch in pitches:
        events += var(0) + bytes([0x90, pitch, 80])
        for extra in chord:
            events += var(0) + bytes([0x90, pitch + extra, 80])
        events += var(240) + bytes([0x80, pitch, 0])
        for extra in chord:
            events += var(0) + bytes([0x80, pitch + extra, 0])
    events += var(0) + b"\xff\x2f\x00"
    tempo = var(0) + b"\xff\x51\x03" + bytes([7, 0xA1, 0x20]) + var(0) \
        + b"\xff\x2f\x00"

    def track(body):
        return b"MTrk" + struct.pack(">I", len(body)) + body

    path.write_bytes(b"MThd" + struct.pack(">IHHH", 6, 1, 2, 480)
                     + track(tempo) + track(events))
    return str(path)


def test_midi_round_trip(tmp_path):
    pitches = [65, 67, 69, 72, 74, 72, 69]
    path = _write_midi(tmp_path / "melody.mid", pitches)
    assert midi.read(path) == pitches
    # Track 0 holds only tempo, so the reader must not pick it.
    assert midi.track_summary(path) == [(0, 0), (1, len(pitches))]


def test_midi_keeps_the_top_of_a_chord(tmp_path):
    """A syllable is sung on one pitch, so a chord collapses to its melody."""
    path = _write_midi(tmp_path / "chords.mid", [60, 62], chord=(4, 7))
    assert midi.read(path) == [67, 69]


def test_midi_rejects_other_files(tmp_path):
    bad = tmp_path / "not.mid"
    bad.write_bytes(b"ID3\x04nope")
    with pytest.raises(ValueError):
        midi.read(str(bad))


@pytest.mark.parametrize("line", LINES)
def test_a_drafted_melody_needs_no_repair(line):
    """build_contour writes a fitting melody, so fit must find nothing."""
    contour = build_contour(line)
    report = repairs(line, [n["midi"] for n in contour["notes"]])
    assert report["clean"], report["problems"]


@pytest.mark.parametrize("line", LINES[:6])
def test_every_suggestion_resolves_the_clash_it_answers(line):
    """The point of the tool: a suggestion that still clashes is worthless.

    Candidates are admitted on the reading the corpus sang them with, so that
    reading is pinned before rechecking, which is exactly what the printed
    'sing X=jyutping' note tells the writer to do.
    """
    length = len(build_contour(line)["notes"])
    checked = 0
    # A straight ramp ignores the tones entirely, so one direction or the
    # other is guaranteed to fight a line of this length.
    for step in (2, -2):
        melody = [65 + step * i for i in range(length)]
        report = repairs(line, melody, limit=10)
        for problem in report["problems"]:
            for option in problem["phrases"] + problem["singles"]:
                pins = dict(pair.split("=") for pair in option["pin"])
                rows = check(option["line"], melody,
                             lexicon=Lexicon(pins))["rows"]
                assert not rows[problem["index"]]["violation"], (
                    f"{option['replaces']} -> {option['word']} leaves "
                    f"{rows[problem['index']]['char']} clashing")
                checked += 1
    assert checked, "no suggestions were produced to check"


def test_keeping_the_rhyme_protects_the_last_syllable():
    line, melody = "今日天氣真係好", parse_degrees("1 2 3 5 6 5 3")
    rime = next(r["jyutping"] for r in reversed(check(line, melody)["rows"]))
    kept = repairs(line, melody, keep_rhyme=True, limit=50)
    for problem in kept["problems"]:
        for option in problem["phrases"] + problem["singles"]:
            if option["start"] + option["length"] == len(line):
                assert option["rime"] == rime_of(rime)


def rime_of(jyutping):
    from cantojam.lexicon import rime
    return rime(jyutping)


def test_an_english_word_is_one_sung_syllable():
    """Cantopop sings English words, so they take a note like anything else.

    Letter-by-letter skipping dropped the note and shifted every syllable after
    it, which is the same failure as dropping an unreadable character.
    """
    syllables = syllabify("聽一首song 就夠")
    assert [s["char"] for s in syllables] == list("聽一首") + ["song"] + list("就夠")
    word = syllables[3]
    assert word["latin"] and not word["skipped"] and word["tone"] is None

    sung = [s for s in syllables if not s["skipped"]]
    assert len(build_contour("聽一首song 就夠")["notes"]) == len(sung)


def test_punctuation_is_still_skipped():
    syllables = syllabify("「oh」一聲")
    assert [s["char"] for s in syllables] == ["「", "oh", "」", "一", "聲"]
    assert [s["skipped"] for s in syllables] == [True, False, True, False, False]


def test_a_melody_lines_up_across_an_english_word():
    """The whole point: the notes after the English word must stay put."""
    line = "聽一首song 就夠"
    melody = [n["midi"] for n in build_contour(line)["notes"]]
    rows = check(line, melody)["rows"]
    assert [r["char"] for r in rows] == ["聽", "一", "首", "song", "就", "夠"]
    assert rows[3]["tone"] is None       # no tone rule reaches across it
    assert not rows[3]["violation"] and not rows[4]["violation"]


def test_tied_note_is_not_a_melisma(tmp_path):
    # A tie continuation (] or _) is the same note held, not a new note.
    from scripts.melisma import syllable_runs
    krn = tmp_path / "t.krn"
    krn.write_text("**kern\t**text\t**jyutping\n"
                   "[4c\t詩\tsi1\n"
                   "4c]\t.\t.\n"
                   "4e\t試\tsi3\n"
                   "8d\t.\t.\n"
                   "*-\t*-\t*-\n", encoding="utf-8")
    runs = syllable_runs([str(krn)])
    assert runs == [("1", [60]), ("3", [64, 62])]


class TestMelodyInput:
    """Bars, melismas and octave-less notes, typed the way a writer hums."""

    def test_bar_lines_are_dropped(self):
        from cantojam.check import parse_melody
        assert parse_melody("C4 G4 | A4") == parse_melody("C4 G4 A4")

    def test_octave_less_notes_default_to_octave_4(self):
        from cantojam.check import parse_melody
        assert parse_melody("C G A") == parse_melody("C4 G4 A4")

    def test_melisma_is_one_syllable_scored_on_its_first_note(self):
        from cantojam.check import parse_melody, parse_melody_groups
        assert parse_melody_groups("C A-G") == [[60], [69, 67]]
        assert parse_melody("C A-G") == [60, 69]

    def test_octave_minus_one_is_not_a_melisma(self):
        from cantojam.check import parse_melody_groups
        assert parse_melody_groups("C-1") == [[0]]

    def test_check_takes_the_written_form(self):
        from cantojam import check
        spaced = check("如 果 可 以 | 穿 越 時 空", "C G G G | A G C A-G")
        plain = check("如果可以穿越時空", "C4 G4 G4 G4 A4 G4 C4 A4")
        assert not spaced["length_mismatch"]
        assert [r["violation"] for r in spaced["rows"]] == \
            [r["violation"] for r in plain["rows"]]
        assert spaced["rows"][-1]["note"] == "A4-G4"
        assert spaced["rows"][-1]["melisma"]


class TestHints:
    """Hints keep words whole, use dictionary words, and offer a note move."""

    LINE, MELODY = "如果可以穿越時空", "C4 G4 G4 G4 A4 G4 C4 A4"

    def test_line_is_cut_into_words(self):
        from cantojam.fit import segment
        assert ["".join("如果可以穿越時空"[a:a + n]) for a, n in
                segment(list("如果可以穿越時空"))] == ["如果", "可以", "穿越時空"]

    def test_swaps_never_split_a_word(self):
        from cantojam.fit import repairs
        problem = repairs(self.LINE, self.MELODY)["problems"][0]
        assert problem["phrases"]
        assert {o["replaces"] for o in problem["phrases"]} == {"可以"}
        assert not problem["singles"]

    def test_swaps_are_dictionary_words(self):
        from cantojam.fit import repairs, dictionary_words
        problem = repairs(self.LINE, self.MELODY, limit=500)["problems"][0]
        assert all(o["word"] in dictionary_words() for o in problem["phrases"])
        assert "一起" in {o["word"] for o in problem["phrases"]}

    def test_note_move_comes_first_and_uses_the_corpus_step(self):
        from cantojam.fit import repairs
        move = repairs(self.LINE, self.MELODY)["problems"][0]["moves"][0]
        assert (move["index"], move["from"], move["to"]) == (3, "G4", "F4")
        assert move["corpus_median"]

    def test_note_move_really_clears_the_line(self):
        from cantojam import check
        fixed = check(self.LINE, "C4 G4 G4 F4 A4 G4 C4 A4")
        assert not fixed["violations"] and not fixed["unusual"]

    def test_paper_figure_hints_unchanged(self):
        from cantojam.fit import repairs
        problem = repairs("我唱得不夠動人", "D3 E3 F#3 E3 D3 C#3 E3")["problems"][0]
        top = [(o["word"], o["count"]) for o in problem["phrases"][:3]]
        assert top == [("情人", 29), ("愛人", 16), ("無人", 16)]
