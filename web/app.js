import * as cj from "./cantojam.js";
import * as share from "./share.js";

const DEFAULT_LYRICS = `今日天氣真係好
我哋一齊去食飯
佢話唔記得帶錢
呢首歌真係好好聽`;

const el = (id) => document.getElementById(id);
const state = {
  key: "F major",
  center: "F4",
  section: "",
  spread: 2,
  tempo: 92,
  lines: [],          // { text, sung, pitches, edited }
  slot: null,         // { lineIndex, start } chosen for the word finder
};

// ------------------------------------------------------------------ layout

const COL = 46;       // horizontal spacing between syllables
const ROW = 15;       // vertical spacing between scale degrees
const PAD_X = 40;
const PAD_TOP = 22;
const LABEL_H = 34;   // room under the staff for character and jyutping

function allowedPitches() {
  const { tonic, scale } = cj.parseKey(state.key);
  let centre = cj.parseNote(state.center);
  if (state.section) centre += cj.sectionOffset(state.section);
  return cj.scalePitches(tonic, scale, Math.round(centre - 18),
                         Math.round(centre + 18));
}

// -------------------------------------------------------------- lyric state

function rebuildLines({ keepEdits = true } = {}) {
  const texts = el("lyrics").value.split("\n")
    .map((t) => t.trim()).filter(Boolean);

  state.lines = texts.map((text, i) => {
    const previous = state.lines[i];
    // Every syllable the model does not skip gets a note, including one the
    // lexicon cannot read. buildContour and check both count them, so dropping
    // them here would shift the grid, the slot list and the word finder by one
    // for every unreadable character in the line.
    const sung = cj.syllabify(text).filter((s) => !s.skipped);
    const unresolved = sung.filter((s) => !s.tone).map((s) => s.char);

    // Text equality is deliberately not required. When the melody is the fixed
    // thing and the words are being rewritten to fit it, redrafting on every
    // word swap would throw away the melody the writer came in with.
    const reusable = keepEdits && previous && previous.edited &&
                     previous.pitches.length === sung.length;
    const pitches = reusable
      ? previous.pitches.slice()
      : cj.buildContour(text, {
          key: state.key, center: state.center,
          section: state.section || null, spread: state.spread,
        }).notes.map((n) => n.midi);

    return { text, sung, unresolved, pitches, edited: reusable };
  });
}

function redraft(index = null) {
  state.lines.forEach((line, i) => {
    if (index !== null && i !== index) return;
    line.pitches = cj.buildContour(line.text, {
      key: state.key, center: state.center,
      section: state.section || null, spread: state.spread,
    }).notes.map((n) => n.midi);
    line.edited = false;
  });
  render();
  scheduleSave();
}

// ------------------------------------------------------------------ render

function svgEl(name, attrs = {}) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", name);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  return node;
}

function analyse(line) {
  return cj.check(line.text, line.pitches);
}

function render() {
  const host = el("lines");
  host.textContent = "";

  if (!state.lines.length) {
    const empty = document.createElement("p");
    empty.className = "hint";
    empty.textContent = "Type some lyrics above to begin.";
    host.append(empty);
    return;
  }

  state.lines.forEach((line, index) => {
    const result = analyse(line);
    const card = document.createElement("div");
    card.className = "line";

    // --- header
    const head = document.createElement("div");
    head.className = "line-head";
    const text = document.createElement("span");
    text.className = "line-text";
    text.textContent = line.text;
    const actions = document.createElement("div");
    actions.className = "line-actions";

    const playBtn = document.createElement("button");
    playBtn.textContent = "Play";
    playBtn.onclick = () => playLine(index);
    const redraftBtn = document.createElement("button");
    redraftBtn.textContent = "Redraft";
    redraftBtn.title = "Rebuild this line from its tones, discarding edits";
    redraftBtn.onclick = () => redraft(index);
    actions.append(playBtn, redraftBtn);

    const status = document.createElement("span");
    if (result.violations.length) {
      status.className = "line-status bad";
      status.textContent = `${result.violations.length} against the tones`;
    } else if (result.unusual.length) {
      status.className = "line-status warn";
      status.textContent = `${result.unusual.length} unusual`;
    } else {
      status.className = "line-status ok";
      status.textContent = "sits right";
    }
    head.append(text, actions, status);
    card.append(head);

    // --- grid
    const scroll = document.createElement("div");
    scroll.className = "grid-scroll";
    scroll.append(buildGrid(line, index, result));
    card.append(scroll);

    // --- messages
    const messages = document.createElement("div");
    messages.className = "messages";
    for (const row of [...result.violations, ...result.unusual]) {
      const msg = document.createElement("div");
      msg.className = `msg ${row.violation ? "violation" : "unusual"}`;
      msg.textContent = row.message;
      messages.append(msg);
    }
    if (line.unresolved.length) {
      const msg = document.createElement("div");
      msg.className = "msg info";
      msg.innerHTML = `Not in the lexicon, so left out of the melody: ` +
        `<span class="han">${line.unresolved.join(" ")}</span>. ` +
        `The corpus is mostly 書面語, so colloquial characters can be missing.`;
      messages.append(msg);
    }
    if (messages.children.length) card.append(messages);

    host.append(card);
  });
}

function buildGrid(line, lineIndex, result) {
  const allowed = allowedPitches();
  const n = line.pitches.length;
  const width = PAD_X * 2 + Math.max(1, n - 1) * COL;

  const used = line.pitches.length ? line.pitches : [cj.parseNote(state.center)];
  const lowIdx = Math.max(0, allowed.indexOf(Math.min(...used)) - 1);
  const highIdx = Math.min(allowed.length - 1,
                           allowed.indexOf(Math.max(...used)) + 1);
  const rows = allowed.slice(lowIdx, highIdx + 1).reverse();
  const height = PAD_TOP * 2 + (rows.length - 1) * ROW + LABEL_H;

  const svg = svgEl("svg", {
    class: "grid", width, height, viewBox: `0 0 ${width} ${height}`,
    role: "group", "aria-label": `melody for ${line.text}`,
  });

  const y = (midi) => PAD_TOP + rows.indexOf(midi) * ROW;
  const x = (i) => PAD_X + i * COL;
  const { tonic } = cj.parseKey(state.key);

  // staff lines
  rows.forEach((midi) => {
    const isTonic = ((midi - tonic) % 12 + 12) % 12 === 0;
    svg.append(svgEl("line", {
      class: `staff${isTonic ? " tonic" : ""}`,
      x1: 8, x2: width - 8, y1: y(midi), y2: y(midi),
    }));
    if (isTonic) {
      const label = svgEl("text", {
        class: "octave-label", x: 4, y: y(midi) - 3,
      });
      label.textContent = cj.noteName(midi);
      svg.append(label);
    }
  });

  // connectors, drawn before notes so notes sit on top
  for (let i = 1; i < n; i += 1) {
    const row = result.rows[i] || {};
    const cls = row.violation ? "violation" : row.unusual ? "unusual" : "";
    const coords = {
      x1: x(i - 1), y1: y(line.pitches[i - 1]),
      x2: x(i), y2: y(line.pitches[i]),
    };
    svg.append(svgEl("line", { class: `conn ${cls}`, ...coords }));
    if (row.message) {
      const hit = svgEl("line", { class: "hit", ...coords });
      const title = svgEl("title");
      title.textContent = row.message;
      hit.append(title);
      svg.append(hit);
    }
  }

  // notes
  line.sung.forEach((syllable, i) => {
    const bad = result.rows[i] && result.rows[i].violation;
    const group = svgEl("g", {
      class: `note${line.edited ? " edited" : ""}${bad ? " bad" : ""}`,
      tabindex: 0, role: "slider",
      "aria-label": `${syllable.char} ${syllable.jyutping || "reading unknown"}` +
                    `, ${cj.noteName(line.pitches[i])}`,
      "aria-valuenow": line.pitches[i],
      "data-line": lineIndex, "data-index": i,
    });
    group.append(svgEl("circle", { cx: x(i), cy: y(line.pitches[i]), r: 7 }));

    const han = svgEl("text", { class: "han", x: x(i), y: height - 20 });
    han.textContent = syllable.char;
    const meta = svgEl("text", { class: "meta", x: x(i), y: height - 7 });
    meta.textContent = syllable.jyutping || "?";
    svg.append(group, han, meta);
    // Label a note only when the pitch actually changes. Labelling every one
    // buries the contour under text.
    if (i === 0 || line.pitches[i] !== line.pitches[i - 1]) {
      const pitch = svgEl("text", {
        class: "pitch", x: x(i), y: y(line.pitches[i]) - 13,
      });
      pitch.textContent = cj.noteName(line.pitches[i]);
      svg.append(pitch);
    }
    group.append(svgEl("circle", {
      cx: x(i), cy: y(line.pitches[i]), r: 14, fill: "transparent",
    }));

    if (state.slot && state.slot.lineIndex === lineIndex) {
      const { start } = state.slot;
      const len = parseInt(el("wlen").value, 10);
      if (i >= start && i < start + len) group.classList.add("slot");
    }
    attachDrag(group, allowed, lineIndex, i);
    group.addEventListener("click", (event) => {
      if (event.detail === 0) return;   // ignore synthetic clicks after drag
      state.slot = { lineIndex, start: i };
      syncSlotSelect();
      render();
      runFinder();
      document.getElementById("finder").scrollIntoView({ behavior: "smooth",
                                                        block: "nearest" });
    });
  });

  return svg;
}

// ------------------------------------------------------------------- drag

function attachDrag(group, allowed, lineIndex, noteIndex) {
  const line = state.lines[lineIndex];

  const move = (delta) => {
    const current = allowed.indexOf(line.pitches[noteIndex]);
    const base = current === -1
      ? allowed.findIndex((p) => p >= line.pitches[noteIndex])
      : current;
    const next = Math.max(0, Math.min(allowed.length - 1, base + delta));
    if (allowed[next] === line.pitches[noteIndex]) return;
    line.pitches[noteIndex] = allowed[next];
    line.edited = true;
    render();
    scheduleSave();
    const again = document.querySelector(
      `.note[data-line="${lineIndex}"][data-index="${noteIndex}"]`);
    if (again) again.focus({ preventScroll: true });
  };

  group.addEventListener("pointerdown", (event) => {
    event.preventDefault();
    group.setPointerCapture(event.pointerId);
    group.classList.add("dragging");
    const startY = event.clientY;
    const startPitch = line.pitches[noteIndex];

    const onMove = (moveEvent) => {
      const steps = Math.round((startY - moveEvent.clientY) / ROW);
      const from = allowed.indexOf(startPitch);
      if (from === -1) return;
      const target = Math.max(0, Math.min(allowed.length - 1, from + steps));
      if (allowed[target] === line.pitches[noteIndex]) return;
      line.pitches[noteIndex] = allowed[target];
      line.edited = true;
      render();
      scheduleSave();
    };
    const onUp = () => {
      group.classList.remove("dragging");
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      playPitch(line.pitches[noteIndex], 0.22);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  });

  group.addEventListener("keydown", (event) => {
    const step = event.shiftKey ? 7 : 1;
    if (event.key === "ArrowUp") { event.preventDefault(); move(step); }
    else if (event.key === "ArrowDown") { event.preventDefault(); move(-step); }
    else if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      playPitch(line.pitches[noteIndex], 0.3);
    }
  });
}

// ------------------------------------------------------------------ audio

let audio = null;
function ctx() {
  if (!audio) audio = new (window.AudioContext || window.webkitAudioContext)();
  if (audio.state === "suspended") audio.resume();
  return audio;
}

function playPitch(midi, duration = 0.3, at = 0) {
  const context = ctx();
  const start = context.currentTime + at;
  const osc = context.createOscillator();
  const gain = context.createGain();
  osc.type = "triangle";
  osc.frequency.value = 440 * Math.pow(2, (midi - 69) / 12);
  gain.gain.setValueAtTime(0.0001, start);
  gain.gain.exponentialRampToValueAtTime(0.22, start + 0.012);
  gain.gain.exponentialRampToValueAtTime(0.0001, start + duration);
  osc.connect(gain).connect(context.destination);
  osc.start(start);
  osc.stop(start + duration + 0.02);
}

let playTimers = [];
function stopPlayback() {
  playTimers.forEach(clearTimeout);
  playTimers = [];
  document.querySelectorAll(".note.playing")
    .forEach((n) => n.classList.remove("playing"));
}

function playSequence(entries) {
  stopPlayback();
  const beat = 60 / state.tempo;
  entries.forEach(({ midi, lineIndex, noteIndex }, i) => {
    playPitch(midi, beat * 0.85, i * beat);
    playTimers.push(setTimeout(() => {
      document.querySelectorAll(".note.playing")
        .forEach((n) => n.classList.remove("playing"));
      const node = document.querySelector(
        `.note[data-line="${lineIndex}"][data-index="${noteIndex}"]`);
      if (node) node.classList.add("playing");
    }, i * beat * 1000));
  });
  playTimers.push(setTimeout(stopPlayback, entries.length * beat * 1000 + 300));
}

function playLine(index) {
  const line = state.lines[index];
  playSequence(line.pitches.map((midi, noteIndex) =>
    ({ midi, lineIndex: index, noteIndex })));
}

function playAll() {
  const entries = [];
  state.lines.forEach((line, lineIndex) => {
    line.pitches.forEach((midi, noteIndex) =>
      entries.push({ midi, lineIndex, noteIndex }));
  });
  playSequence(entries);
}

// ------------------------------------------------------------------- MIDI

function variableLength(value) {
  const bytes = [value & 0x7f];
  value >>= 7;
  while (value > 0) {
    bytes.unshift((value & 0x7f) | 0x80);
    value >>= 7;
  }
  return bytes;
}

function downloadMidi() {
  const TICKS = 480;
  const track = [];
  const push = (...bytes) => track.push(...bytes);

  // tempo meta event
  const usPerBeat = Math.round(60000000 / state.tempo);
  push(0x00, 0xff, 0x51, 0x03,
       (usPerBeat >> 16) & 0xff, (usPerBeat >> 8) & 0xff, usPerBeat & 0xff);

  let rest = 0;
  state.lines.forEach((line, lineIndex) => {
    line.pitches.forEach((midi) => {
      push(...variableLength(rest), 0x90, midi, 0x64);
      push(...variableLength(TICKS), 0x80, midi, 0x40);
      rest = 0;
    });
    if (lineIndex < state.lines.length - 1) rest = TICKS * 2;  // breath
  });
  push(0x00, 0xff, 0x2f, 0x00);

  const header = [0x4d, 0x54, 0x68, 0x64, 0, 0, 0, 6, 0, 0, 0, 1,
                  (TICKS >> 8) & 0xff, TICKS & 0xff];
  const length = track.length;
  const trackHeader = [0x4d, 0x54, 0x72, 0x6b,
                       (length >> 24) & 0xff, (length >> 16) & 0xff,
                       (length >> 8) & 0xff, length & 0xff];
  const blob = new Blob([new Uint8Array([...header, ...trackHeader, ...track])],
                        { type: "audio/midi" });

  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "cantojam.mid";
  link.click();
  URL.revokeObjectURL(url);
}

// -------------------------------------------------------------- reference

function buildReference() {
  el("corpus-note").textContent =
    `Measured from ${cj.corpusSongs} songs and ` +
    `${cj.corpusSyllables.toLocaleString()} sung syllables of Cantopop, ` +
    `2000 to 2020.`;

  const ladder = el("ladder");
  ladder.append(rowOf("th", ["tone", "name", "semitones vs median"]));
  Object.entries(cj.levels)
    .sort((a, b) => b[1] - a[1])
    .forEach(([tone, value]) => {
      const tr = document.createElement("tr");
      tr.append(cell("td", tone), cell("td", cj.TONE_NAMES[tone], "name"),
                cell("td", value > 0 ? `+${value.toFixed(2)}` : value.toFixed(2)));
      ladder.append(tr);
    });

  const pairs = el("pairs");
  pairs.append(rowOf("th", ["", ...[..."123456"].map((t) => `→ ${t}`)]));
  for (const first of "123456") {
    const tr = document.createElement("tr");
    tr.append(cell("th", first));
    for (const second of "123456") {
      const stats = cj.transition(first, second);
      const td = document.createElement("td");
      if (!stats) { td.textContent = "—"; tr.append(td); continue; }
      const required = cj.requiredDirection(first, second);
      const median = stats.median;
      td.textContent = `${median > 0 ? "+" : ""}${median}`;
      td.title = `${stats.n} examples: ${(stats.up * 100).toFixed(1)}% up, ` +
                 `${(stats.same * 100).toFixed(1)}% level, ` +
                 `${(stats.down * 100).toFixed(1)}% down`;
      if (required > 0) td.className = "rise";
      if (required < 0) td.className = "fall";
      if (required) td.style.fontWeight = "700";
      tr.append(td);
    }
    pairs.append(tr);
  }
}

function cell(tag, content, className) {
  const node = document.createElement(tag);
  node.textContent = content;
  if (className) node.className = className;
  return node;
}

function rowOf(tag, values) {
  const tr = document.createElement("tr");
  values.forEach((v) => tr.append(cell(tag, v)));
  return tr;
}

// ------------------------------------------------------------- persistence

function snapshot() {
  return {
    lyrics: el("lyrics").value,
    key: state.key, center: state.center, section: state.section,
    spread: state.spread, tempo: state.tempo, lines: state.lines,
  };
}

let saveTimer = null;
function scheduleSave() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => share.save(snapshot()), 400);
}

function restore(draft) {
  el("lyrics").value = draft.lyrics;
  state.key = draft.key;
  state.center = draft.center;
  state.section = draft.section;
  state.spread = draft.spread;
  state.tempo = draft.tempo;
  el("key").value = draft.key;
  el("center").value = draft.center;
  el("section").value = draft.section;
  el("spread").value = draft.spread;
  el("spread-out").textContent = Number(draft.spread).toFixed(1);
  el("tempo").value = draft.tempo;
  el("tempo-out").textContent = draft.tempo;

  rebuildLines({ keepEdits: false });
  // Reapply hand-edited melodies; unedited lines stay derived from the tones.
  (draft.pitches || []).forEach((pitches, i) => {
    if (!pitches || !state.lines[i]) return;
    if (pitches.length !== state.lines[i].pitches.length) return;
    state.lines[i].pitches = pitches.slice();
    state.lines[i].edited = true;
  });
  render();
}

async function copyShareLink() {
  const url = share.shareUrl(snapshot());
  const button = el("share");
  try {
    await navigator.clipboard.writeText(url);
    button.textContent = url.length > 1800 ? "Copied (long link)" : "Link copied";
  } catch (error) {
    // Clipboard needs a secure context and permission; fall back to the hash
    // so the user can copy from the address bar themselves.
    location.hash = `d=${share.encode(snapshot())}`;
    button.textContent = "Link in address bar";
  }
  setTimeout(() => { button.textContent = "Copy link"; }, 2200);
}

// ----------------------------------------------------------------- finder

function syncSlotSelect() {
  const select = el("slot");
  select.textContent = "";
  const anywhere = document.createElement("option");
  anywhere.value = "";
  anywhere.textContent = "anywhere";
  select.append(anywhere);

  state.lines.forEach((line, lineIndex) => {
    line.sung.forEach((syllable, i) => {
      const option = document.createElement("option");
      option.value = `${lineIndex}:${i}`;
      option.textContent = `line ${lineIndex + 1}, from ${syllable.char}`;
      select.append(option);
    });
  });
  select.value = state.slot ? `${state.slot.lineIndex}:${state.slot.start}` : "";
}

async function runFinder() {
  const results = el("finder-results");
  results.textContent = "";
  const meta = document.createElement("p");
  meta.className = "results-meta";
  meta.textContent = "loading the word list…";
  results.append(meta);

  await cj.loadWords();

  const length = parseInt(el("wlen").value, 10);
  const filters = {
    minCount: parseInt(el("mincount").value, 10),
    contains: el("contains").value.trim() || undefined,
    rimesWith: el("rhyme").value.trim() || undefined,
    tones: el("tonepat").value.trim() || undefined,
  };

  let hits;
  let where;
  if (state.slot && state.lines[state.slot.lineIndex]) {
    const line = state.lines[state.slot.lineIndex];
    const tones = line.sung.map((s) => s.tone);
    hits = cj.fitting(line.pitches, tones, state.slot.start, length, filters);
    const current = line.text.slice(state.slot.start, state.slot.start + length);
    where = `fitting the melody at line ${state.slot.lineIndex + 1} ` +
            `where ${current} currently sits`;
  } else {
    hits = cj.search({ ...filters, length, limit: null });
    where = "across the whole word list";
  }

  const shown = hits.slice(0, 300);
  meta.textContent = `${hits.length.toLocaleString()} ${where}` +
    (hits.length > shown.length ? `, showing the ${shown.length} most used` : "");

  if (!shown.length) {
    const none = document.createElement("p");
    none.className = "hint";
    none.textContent = "Nothing matches. Try a shorter word, a looser tone " +
      "pattern, or a different rhyme.";
    results.append(none);
    return;
  }

  const grid = document.createElement("div");
  grid.className = "results";
  for (const entry of shown) {
    const card = document.createElement("div");
    card.className = "word";
    card.title = `used ${entry.n}x in the corpus, tones ${entry.t}, ` +
                 `rimes on -${entry.r}. Click to drop it into the lyrics.`;
    card.innerHTML =
      `<span class="n">${entry.n}</span>` +
      `<div class="w">${entry.w}</div>` +
      `<div class="j">${entry.j}</div>` +
      `<div class="r">${entry.t} · -${entry.r}</div>`;
    card.onclick = () => insertWord(entry);
    grid.append(card);
  }
  results.append(grid);
}

function insertWord(entry) {
  if (!state.slot) return;
  const { lineIndex, start } = state.slot;
  const line = state.lines[lineIndex];
  if (!line) return;
  const texts = el("lyrics").value.split("\n");
  const rowIndex = texts.reduce((found, text, i) =>
    (found === -1 && text.trim() === line.text ? i : found), -1);
  if (rowIndex === -1) return;
  const original = texts[rowIndex].trim();
  texts[rowIndex] = original.slice(0, start) + entry.w +
                    original.slice(start + entry.w.length);
  el("lyrics").value = texts.join("\n");
  refresh({ keepEdits: true });
  syncSlotSelect();
  runFinder();
}


// ----------------------------------------------- a melody written elsewhere

/* Numbered notation or note names, whichever the writer reached for. A line
   of bare digits is 簡譜 far more often than it is MIDI note numbers, and
   guessing wrong is silent, so the digits decide it: 1-7 with the usual
   octave and accidental marks reads as degrees. */
function parseMelodyLine(text) {
  text = text.replace(/\|/g, " ");
  const tokens = text.replace(/,/g, " ").trim().split(/\s+/).filter(Boolean);
  if (!tokens.length) return [];
  const degreeish = tokens.every((t) => /^[#b♯♭]?[0-7]['^.,_]*$/.test(t));
  if (degreeish) {
    return cj.parseDegrees(text, state.key, cj.parseNote(state.center) >= 60 ? 4 : 3);
  }
  // Note names as a writer types them: 'A-G' is one syllable over two notes
  // (it sits on its first note, like the corpus model), and a bare letter
  // takes the octave of the centre note.
  const octave = Math.floor(cj.parseNote(state.center) / 12) - 1;
  return tokens.map((t) => {
    const first = t.split(/-(?=[A-Ga-g])/)[0];
    return /^[A-Ga-g][#b♯♭]*$/.test(first) ? cj.parseNote(first + octave) : cj.parseNote(first);
  });
}

function applyMelody(perLine, label) {
  const notes = [];
  let used = 0;
  state.lines.forEach((line, i) => {
    const wanted = line.pitches.length;
    const given = perLine[i] || [];
    if (!given.length) return;
    line.pitches = given.slice(0, wanted);
    while (line.pitches.length < wanted) {
      line.pitches.push(line.pitches[line.pitches.length - 1] ??
                        cj.parseNote(state.center));
    }
    line.edited = true;
    used += 1;
    if (given.length !== wanted) {
      notes.push(`line ${i + 1}: ${wanted} syllables but ${given.length} notes`);
    }
  });
  el("import-note").textContent = used
    ? `${label} onto ${used} line${used === 1 ? "" : "s"}.` +
      (notes.length ? ` Check ${notes.join("; ")}.` : "")
    : "No melody found to apply.";
  render();
  runFixer();
  scheduleSave();
}

function applyTypedMelody() {
  const rows = el("melody-in").value.split("\n");
  let parsed;
  try {
    parsed = rows.map((row) => (row.trim() ? parseMelodyLine(row) : []));
  } catch (error) {
    el("import-note").textContent = String(error.message || error);
    return;
  }
  applyMelody(parsed, "Melody applied");
}

async function loadMidiFile(file) {
  let pitches;
  try {
    pitches = cj.readMidi(await file.arrayBuffer());
  } catch (error) {
    el("import-note").textContent = `Could not read that file: ${error.message}`;
    return;
  }
  // The file has no idea where the lyric lines break, so hand the notes out in
  // order, as many as each line has syllables.
  const perLine = [];
  let at = 0;
  for (const line of state.lines) {
    perLine.push(pitches.slice(at, at + line.pitches.length));
    at += line.pitches.length;
  }
  el("melody-in").value = perLine
    .map((row) => row.map(cj.noteName).join(" ")).join("\n");
  const spare = pitches.length - at;
  applyMelody(perLine, `Read ${pitches.length} notes from ${file.name}` +
    (spare > 0 ? `, ${spare} left over` : "") + " and put them");
}

// ------------------------------------------------------ repair the lyrics

function swapButton(option, lineIndex) {
  const button = document.createElement("button");
  button.className = "swap";
  button.type = "button";
  const pin = option.pin.length
    ? `<span class="pin">sing ${option.pin.join(" ")}</span>` : "";
  button.innerHTML =
    `<span class="was">${option.replaces}</span> \u2192 ` +
    `<span class="now">${option.word}</span>` +
    `<span class="meta">${option.jyutping} · tones ${option.tones} · ` +
    `-${option.rime} · ${option.count}\u00d7</span>${pin}` +
    `<span class="after">${option.line}</span>`;
  button.onclick = () => replaceInLine(lineIndex, option);
  return button;
}

/* Shift one note and keep the words. The corpus's usual step for the pair is
   offered first; the move is checked so it breaks nothing else in the line. */
function moveButton(move, lineIndex, report) {
  const button = document.createElement("button");
  button.className = "swap";
  button.type = "button";
  const char = report.check.rows[move.index].char;
  button.innerHTML =
    `<span class="was">${char} ${move.from}</span> \u2192 ` +
    `<span class="now">${move.to}</span>` +
    `<span class="meta">${move.delta > 0 ? "+" : ""}${move.delta} · ` +
    `${move.corpusMedian ? "the step lyricists usually sing here" : "smallest move that clears it"}</span>`;
  button.onclick = () => {
    const line = state.lines[lineIndex];
    if (!line) return;
    line.pitches[move.index] += move.delta;
    line.edited = true;
    render();
    scheduleSave();
    runFixer();
  };
  return button;
}

function replaceInLine(lineIndex, option) {
  const line = state.lines[lineIndex];
  if (!line) return;
  const texts = el("lyrics").value.split("\n");
  const rowIndex = texts.reduce((found, text, i) =>
    (found === -1 && text.trim() === line.text ? i : found), -1);
  if (rowIndex === -1) return;
  texts[rowIndex] = option.line;
  el("lyrics").value = texts.join("\n");
  // The melody is the fixed thing here, so the edited pitches must survive.
  refresh({ keepEdits: true });
  syncSlotSelect();
  runFixer();
}

function runFixer() {
  const host = el("fixer-results");
  host.textContent = "";
  if (!cj.wordsLoaded()) {
    host.textContent = "Loading the word list\u2026";
    cj.loadWords().then(runFixer);
    return;
  }

  const options = {
    keepRhyme: el("keep-rhyme").checked,
    allowUnusual: el("fix-unusual").checked,
    minCount: parseInt(el("fix-min").value, 10),
    limit: 6,
  };

  let found = 0;
  state.lines.forEach((line, lineIndex) => {
    const report = cj.repairs(line.text, line.pitches, options);
    if (report.clean) return;
    found += report.problems.length;

    const heading = document.createElement("p");
    heading.className = "bucket";
    heading.textContent = `Line ${lineIndex + 1}: ${line.text}`;
    host.append(heading);

    for (const problem of report.problems) {
      const block = document.createElement("div");
      block.className = problem.kind === "violation" ? "problem" : "problem rare";
      const title = document.createElement("h3");
      const row = report.check.rows[problem.index];
      title.textContent = `${row.char} on ${row.note}`;
      const why = document.createElement("p");
      why.className = "why";
      why.textContent = problem.message;
      block.append(title, why);

      if (problem.moves.length) {
        const bucket = document.createElement("p");
        bucket.className = "bucket";
        bucket.textContent = "move a note, the words stay";
        block.append(bucket);
        for (const move of problem.moves) block.append(moveButton(move, lineIndex, report));
      }

      for (const [list, total, label] of [
        [problem.phrases, problem.phraseTotal,
         "or swap whole words, sense is yours to judge"],
        [problem.singles, problem.singleTotal,
         "or swap the single character"],
      ]) {
        if (!list.length) continue;
        const bucket = document.createElement("p");
        bucket.className = "bucket";
        bucket.textContent = total > list.length
          ? `${label} (${list.length} of ${total})` : label;
        block.append(bucket);
        for (const option of list) block.append(swapButton(option, lineIndex));
      }
      if (!problem.moves.length && !problem.phrases.length && !problem.singles.length) {
        const none = document.createElement("p");
        none.className = "why";
        none.textContent = "Nothing fits here. Try including rare moves, " +
          "lowering the minimum uses, or letting the rhyme change.";
        block.append(none);
      }
      host.append(block);
    }
  });

  if (!found) {
    host.textContent = "No clashes. The lyrics sit on this melody as written.";
  }
}

// ------------------------------------------------------------------- wire

function refresh({ keepEdits = true } = {}) {
  rebuildLines({ keepEdits });
  render();
  syncSlotSelect();
  scheduleSave();
  runFixer();
}

const incoming = share.readIncoming();
el("lyrics").value = incoming ? incoming.draft.lyrics : DEFAULT_LYRICS;
el("lyrics").addEventListener("input", () => refresh());

for (const id of ["key", "center", "section"]) {
  el(id).addEventListener("change", () => {
    state[id === "center" ? "center" : id] = el(id).value;
    refresh({ keepEdits: false });
  });
}
el("spread").addEventListener("input", () => {
  state.spread = parseFloat(el("spread").value);
  el("spread-out").textContent = state.spread.toFixed(1);
  refresh({ keepEdits: false });
});
el("tempo").addEventListener("input", () => {
  state.tempo = parseInt(el("tempo").value, 10);
  el("tempo-out").textContent = state.tempo;
});

el("find").onclick = runFinder;
el("slot").addEventListener("change", () => {
  const value = el("slot").value;
  state.slot = value
    ? { lineIndex: parseInt(value.split(":")[0], 10),
        start: parseInt(value.split(":")[1], 10) }
    : null;
  render();
  runFinder();
});
el("mincount").addEventListener("input", () => {
  el("mincount-out").textContent = el("mincount").value;
});
for (const id of ["wlen", "rhyme", "contains", "tonepat"]) {
  el(id).addEventListener("change", runFinder);
}

el("apply-melody").onclick = applyTypedMelody;
el("midi-in").addEventListener("change", (event) => {
  const [file] = event.target.files;
  if (file) loadMidiFile(file);
  event.target.value = "";
});
el("fix-min").addEventListener("input", () => {
  el("fix-min-out").textContent = el("fix-min").value;
  runFixer();
});
for (const id of ["keep-rhyme", "fix-unusual"]) {
  el(id).addEventListener("change", runFixer);
}

el("share").onclick = copyShareLink;
el("reset").onclick = () => {
  share.clear();
  location.hash = "";
  el("lyrics").value = DEFAULT_LYRICS;
  refresh({ keepEdits: false });
};
el("redraft").onclick = () => redraft();
el("play-all").onclick = playAll;
el("midi").onclick = downloadMidi;
el("theme").onclick = () => {
  const now = document.documentElement.getAttribute("data-theme");
  const next = now === "dark" ? "light"
    : now === "light" ? "dark"
    : matchMedia("(prefers-color-scheme: dark)").matches ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", next);
};

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") stopPlayback();
});

buildReference();
if (incoming) {
  restore(incoming.draft);
} else {
  refresh();
}
syncSlotSelect();

if (incoming && incoming.source === "link") {
  const note = document.createElement("p");
  note.className = "hint";
  note.textContent = "Opened from a shared link. Edits are saved in this " +
    "browser only, and never leave it.";
  el("lines").before(note);
}
