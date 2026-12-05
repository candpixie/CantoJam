"""Check an existing melody against the tones of its lyrics."""

import re

from .contour import PITCH_CLASS, note_name
from .jyutping import Lexicon, syllabify
from .model import ToneModel


def parse_note(token, default_octave=None):
    """'F4', 'C#5', 'Bb3', or a bare MIDI number -> MIDI number.

    With default_octave set, a bare letter like 'G' or 'F#' is read in that
    octave, so a writer can type 'C G G G' the way they hum it.
    """
    token = str(token).strip()
    if not token:
        raise ValueError("empty note")
    if token.lstrip("-").isdigit():
        return int(token)
    letter = token[0].upper()
    if letter not in PITCH_CLASS:
        raise ValueError(f"unknown note: {token}")
    body = token[1:]
    shift = 0
    while body and body[0] in "#b♯♭":
        shift += 1 if body[0] in "#♯" else -1
        body = body[1:]
    if not body and default_octave is not None:
        body = str(default_octave)
    if not body.lstrip("-").isdigit():
        raise ValueError(f"unknown note: {token}")
    return (int(body) + 1) * 12 + PITCH_CLASS[letter] + shift


def parse_melody_groups(melody, default_octave=4):
    """One list of notes per syllable.

    A string is split on whitespace or commas. '|' marks a bar or phrase break
    and is dropped. 'A-G' is a melisma: one syllable sung over several notes.
    Notes without an octave are read in default_octave.
    """
    if not isinstance(melody, str):
        return [list(n) if isinstance(n, (list, tuple)) else
                [n if isinstance(n, int) else parse_note(n, default_octave)]
                for n in melody]
    groups = []
    for token in melody.replace(",", " ").replace("|", " ").split():
        # split 'A-G' and 'A4-G4' but not 'C-1' (C in octave -1)
        parts = re.split(r"-(?=[A-Ga-g])", token)
        groups.append([parse_note(part, default_octave) for part in parts])
    return groups


def parse_melody(melody, default_octave=4):
    """Accept a list, or a string of notes. One MIDI number per syllable.

    A melisma counts as its first note, the same rule the corpus model is
    built with (scripts/melisma.py).
    """
    return [group[0] for group in parse_melody_groups(melody, default_octave)]


def check(text, melody, lexicon=None, model=None, overrides=None):
    """Compare a melody to the tone sequence of the lyrics it carries.

    Returns one row per syllable. A row is a violation when the corpus says the
    melody must move in a direction and this melody does the opposite.
    """
    model = model or ToneModel()
    lexicon = lexicon or Lexicon(overrides)
    groups = parse_melody_groups(melody)
    pitches = [group[0] for group in groups]
    # Toneless syllables still occupy a note, matching build_contour. They can
    # never be a violation and they break the constraint between their
    # neighbours, because nothing is known about what sits between them.
    sung = [s for s in syllabify(text, lexicon) if not s["skipped"]]

    rows = []
    for i, syllable in enumerate(sung):
        row = {
            "index": i,
            "char": syllable["char"],
            "jyutping": syllable["jyutping"],
            "tone": syllable["tone"],
            "midi": pitches[i] if i < len(pitches) else None,
            "note": ("-".join(note_name(n) for n in groups[i])
                     if i < len(groups) else None),
            "melisma": i < len(groups) and len(groups[i]) > 1,
            "violation": False,
            "unusual": False,
        }
        if (i and row["midi"] is not None and rows[i - 1]["midi"] is not None
                and syllable["tone"] and sung[i - 1]["tone"]):
            first, second = sung[i - 1]["tone"], syllable["tone"]
            interval = row["midi"] - rows[i - 1]["midi"]
            actual = (interval > 0) - (interval < 0)
            required = model.required_direction(first, second)
            stats = model.transition(first, second)
            pair = f"{sung[i-1]['char']}{syllable['char']} (tone {first}->{second})"
            did = "holds" if actual == 0 else "rises" if actual > 0 else "falls"
            row.update({
                "interval": interval,
                "actual": actual,
                "required": required,
                "corpus_median": model.suggested_interval(first, second),
                "confidence": model.confidence(first, second),
            })
            if required and actual != required:
                row["violation"] = True
                way = "rise" if required > 0 else "fall"
                row["message"] = (
                    f"{pair} should {way}; this melody {did}. Corpus median "
                    f"{model.suggested_interval(first, second):+g} semitones "
                    f"over {stats['n']} examples."
                )
            elif actual in model.discouraged_directions(first, second):
                row["unusual"] = True
                rate = stats[{1: "up", 0: "same", -1: "down"}[actual]]
                row["message"] = (
                    f"{pair} {did}, which the corpus does {rate:.1%} of the "
                    f"time across {stats['n']} examples. Singable, but rare."
                )
        rows.append(row)

    return {
        "rows": rows,
        "violations": [r for r in rows if r["violation"]],
        "unusual": [r for r in rows if r["unusual"]],
        "syllables": len(sung),
        "notes": len(pitches),
        "length_mismatch": len(pitches) != len(sung),
    }


DEGREE_STEPS = {"1": 0, "2": 1, "3": 2, "4": 3, "5": 4, "6": 5, "7": 6}


def parse_degrees(text, key="F major", octave=4):
    """Numbered notation (簡譜) -> MIDI numbers.

    '1 2 3 5' is do re mi sol. A trailing ' or ^ lifts an octave, a trailing
    . or , drops one, and a leading # or b bends the degree by a semitone.
    0 is a rest and is dropped, because a rest carries no syllable.

    Songwriters who sight-read 簡譜 can type a melody straight in, which is
    faster and less error prone than converting every note to a letter name.
    """
    from .contour import parse_key

    tonic, scale = parse_key(key)
    base = (octave + 1) * 12 + tonic
    out = []
    for token in str(text).replace(",", " ").split():
        shift = 0
        while token and token[0] in "#b♯♭":
            shift += 1 if token[0] in "#♯" else -1
            token = token[1:]
        jump = 0
        while token and token[-1] in "'^.,_":
            jump += 1 if token[-1] in "'^" else -1
            token = token[:-1]
        if token == "0":
            continue
        if token not in DEGREE_STEPS:
            raise ValueError(f"unknown scale degree: {token}")
        step = DEGREE_STEPS[token]
        out.append(base + scale[step % len(scale)]
                   + 12 * (step // len(scale) + jump) + shift)
    return out
