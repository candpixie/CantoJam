"""Repair lyrics against a melody that is already written.

`check` says which syllables fight the tune. That is the diagnosis. This is the
treatment, offered two ways for every clash:

1. Move a note. The smallest shift of either note at the clash that clears it
   without starting a new one. The words stay exactly as written.
2. Swap a word. Whole dictionary words only, drawn from what Cantopop
   lyricists actually sang and constrained by the notes on both sides.

The line is cut into words first (forward longest match against the word
list), and a swap always replaces whole words, so a hint never splits a word
in half: for 如果可以穿越時空 a clash inside 可以 is fixed by replacing 可以,
never 以 alone or the boundary-crossing 以穿. Multi-character candidates must
be dictionary words (rime-cantonese, CC BY 4.0), which drops corpus fragments
such as 的感. Whether a swap keeps the meaning is still the writer's call: the
tool ranks by how often lyricists sang a word, not by what it means.
"""

import json
import os

from .check import check, parse_melody
from .contour import note_name
from .jyutping import Lexicon, tone_of
from .lexicon import Lexicon as WordList
from .model import ToneModel

DATA = os.path.join(os.path.dirname(__file__), "data")
_WORDS = None
MAX_WORD = 4
# Note moves tried, smallest first, up to a perfect fifth either way.
MOVES = sorted((d for d in range(-7, 8) if d), key=lambda d: (abs(d), d))


def dictionary_words():
    """The rime-cantonese word set, 2 to 4 characters, loaded once."""
    global _WORDS
    if _WORDS is None:
        with open(os.path.join(DATA, "words.json"), encoding="utf-8") as f:
            _WORDS = frozenset(json.load(f))
    return _WORDS


def segment(chars, words=None):
    """Cut a line into words by forward longest match.

    Returns (start, length) spans. Characters that start no known word stand
    alone. 如果可以穿越時空 -> 如果 可以 穿越 時空.
    """
    words = dictionary_words() if words is None else words
    spans, i = [], 0
    while i < len(chars):
        length = 1
        for n in range(min(MAX_WORD, len(chars) - i), 1, -1):
            if "".join(chars[i:i + n]) in words:
                length = n
                break
        spans.append((i, length))
        i += length
    return spans


def note_moves(text, pitches, index, lexicon, model):
    """Shift one of the two notes at a clash, smallest move first.

    A move counts only if the clash at ``index`` clears and nothing new breaks:
    no new violation and no new rare move anywhere in the line.
    """
    base = check(text, pitches, lexicon=lexicon, model=model)
    before_bad = {r["index"] for r in base["rows"] if r["violation"]}
    before_odd = {r["index"] for r in base["rows"] if r["unusual"]}
    # Try the corpus's own interval for this tone pair first: it is the move
    # lyricists actually made, and it lands on a scale step far more often than
    # the smallest possible nudge does. Then fall back to the smallest move.
    rows = base["rows"]
    median = None
    if rows[index]["tone"] and rows[index - 1]["tone"]:
        median = model.suggested_interval(rows[index - 1]["tone"],
                                          rows[index]["tone"])
    out = []
    for at in (index, index - 1):
        if at < 0:
            continue
        preferred = []
        if median is not None:
            target = (pitches[index - 1] + median if at == index
                      else pitches[index] - median)
            if target != pitches[at]:
                preferred = [round(target - pitches[at])]
        for delta in preferred + [d for d in MOVES if d not in preferred]:
            trial = list(pitches)
            trial[at] += delta
            result = check(text, trial, lexicon=lexicon, model=model)
            bad = {r["index"] for r in result["rows"] if r["violation"]}
            odd = {r["index"] for r in result["rows"] if r["unusual"]}
            if index in bad or index in odd:
                continue
            if bad - before_bad or odd - before_odd:
                continue
            out.append({"index": at, "from": note_name(pitches[at]),
                        "to": note_name(trial[at]), "delta": delta,
                        "corpus_median": delta in preferred})
            break
    # Corpus-median moves first, then the smaller move.
    out.sort(key=lambda m: (not m["corpus_median"], abs(m["delta"])))
    return out


def repairs(text, melody, keep_rhyme=True, min_count=2, limit=6,
            allow_unusual=False, lexicon=None, words=None, model=None,
            overrides=None):
    """Every clash in the line, each with a note move and word swaps.

    keep_rhyme  a swap touching the last syllable must keep the line's rime,
                because that is usually load bearing across the verse
    min_count   how often a candidate appears in the corpus; 1 admits hapaxes
    limit       options per bucket, words and single characters counted apart
    """
    model = model or ToneModel()
    lexicon = lexicon or Lexicon(overrides)
    words = words or WordList()
    dictionary = dictionary_words()

    pitches = parse_melody(melody)
    result = check(text, pitches, lexicon=lexicon, model=model)
    rows = result["rows"]
    tones = [row["tone"] for row in rows]
    here = [row["char"] for row in rows]
    last = len(rows) - 1
    rime = rows[last]["jyutping"] if rows and rows[last]["jyutping"] else None
    spans = segment(here, dictionary)
    span_of = {}
    for span in spans:
        for k in range(span[0], span[0] + span[1]):
            span_of[k] = span

    def reading_note(entry):
        """Which characters must take a reading other than the default.

        A candidate is admitted on the tones the corpus sang it with, but the
        checker reads a polyphone with its most frequent reading. 爲何 is
        offered as wai4 ho4 while 爲 defaults to wai6, and that one-tone
        difference is the difference between the line fitting and not. Roughly
        one suggestion in fifty, so worth naming rather than dropping.
        """
        pinned = []
        for char, syllable in zip(entry["w"], entry["j"].split()):
            if tone_of(syllable) != tone_of(lexicon.lookup(char) or ""):
                pinned.append(f"{char}={syllable}")
        return pinned

    problems = []
    for row in rows:
        if not (row["violation"] or row["unusual"]):
            continue
        i = row["index"]
        left, right = span_of[i - 1], span_of[i]
        windows = [left] if left == right else [
            left, right, (left[0], left[1] + right[1])]
        phrases, singles, seen = [], [], set()
        for start, length in windows:
            if start + length > len(rows):
                continue
            was = "".join(here[start:start + length])
            filters = {"min_count": min_count}
            if keep_rhyme and rime and start + length > last:
                filters["rimes_with"] = rime
            for entry in words.fitting(pitches, tones, start, length,
                                       model=model,
                                       allow_unusual=allow_unusual, **filters):
                key = (start, entry["w"])
                if entry["w"] == was or key in seen:
                    continue
                if length > 1 and entry["w"] not in dictionary:
                    continue
                seen.add(key)
                (singles if length == 1 else phrases).append({
                    "start": start, "length": length, "replaces": was,
                    "word": entry["w"], "jyutping": entry["j"],
                    "tones": entry["t"], "rime": entry["r"],
                    "count": entry["n"], "pin": reading_note(entry),
                    "line": "".join(here[:start]) + entry["w"]
                            + "".join(here[start + length:]),
                })
        # Least of the line disturbed first, then the most sung.
        phrases.sort(key=lambda o: (o["length"], -o["count"]))
        singles.sort(key=lambda o: -o["count"])
        problems.append({
            "index": i,
            "kind": "violation" if row["violation"] else "unusual",
            "message": row.get("message", ""),
            "moves": note_moves(text, pitches, i, lexicon, model),
            "phrases": phrases[:limit], "singles": singles[:limit],
            "phrase_total": len(phrases), "single_total": len(singles),
        })

    return {"check": result, "problems": problems,
            "clean": not problems, "line": text,
            "words": ["".join(here[a:a + n]) for a, n in spans]}


def _lines(options, total, limit, note=None):
    out = []
    if note:
        out.append(f"    {note}")
    for option in options:
        out.append(f"    {option['replaces']} -> {option['word']:<5} "
                   f"{option['jyutping']:<21} tones {option['tones']:<4} "
                   f"-{option['rime']:<5} {option['count']}x")
        pin = f"   sing {' '.join(option['pin'])}" if option["pin"] else ""
        out.append(f"        {option['line']}{pin}")
    if total > limit:
        out.append(f"    ... {total - limit} more, raise --limit")
    return out


def render(report):
    """The report as text, for the terminal."""
    result = report["check"]
    out = []
    if result["length_mismatch"]:
        out.append(f"warning: {result['syllables']} sung syllables but "
                   f"{result['notes']} notes. Line these up first, or every "
                   f"clash below is off by one.")

    for row in result["rows"]:
        mark = "X" if row["violation"] else "?" if row["unusual"] else " "
        interval = row.get("interval")
        step = f"{interval:+3d}" if interval is not None else "  ."
        out.append(f" {mark} {row['char']}  {row['jyutping'] or '?':<8} "
                   f"{row['note'] or '-':<4} {step}")

    if report["clean"]:
        out.append("\nnothing to fix. The lyrics already sit on this melody.")
        return "\n".join(out)

    for problem in report["problems"]:
        out.append(f"\n{'X' if problem['kind'] == 'violation' else '?'} "
                   f"{problem['message']}")
        rows = result["rows"]
        if problem["moves"]:
            out.append("    move a note, the words stay:")
            for move in problem["moves"]:
                out.append(f"    {rows[move['index']]['char']}  {move['from']} -> "
                           f"{move['to']}  ({move['delta']:+d})"
                           + ("  the corpus's usual step" if move["corpus_median"] else ""))
        if problem["phrases"]:
            out += _lines(problem["phrases"], problem["phrase_total"],
                          len(problem["phrases"]),
                          "or swap whole words (sung by the corpus's "
                          "lyricists, sense is yours to judge):")
        if problem["singles"]:
            out += _lines(problem["singles"], problem["single_total"],
                          len(problem["singles"]),
                          "or swap the single character:")
        if not (problem["moves"] or problem["phrases"] or problem["singles"]):
            out.append("    nothing fits here. Try --allow-unusual, "
                       "--min-count 1 or --no-keep-rhyme.")
    return "\n".join(out)
