"""Whether the words of a scene fit on its stage without being broken in the middle (spec 2026-12-25-animated-scenes
§5).

The page (frontend/src/scenes/words.ts and layout.ts) lays a scene out so that nothing covers anything else, and breaks
a line only between words or at a joint: refs/heads/topic, tx_give_up, giveUp. In narrow columns a long word may still
have no room. This reckons with the same letters and the same narrowest layout, so that such a scene is refused and no
other. The two are held together by tests: the table of letters, and the cases in limits.json.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator

from codetortoise.scenes.model import Act, Scene, Thing

STAGE, EDGE, GAP, LINKED = 400, 2, 4, 22                   # units, as in layout.ts
SMALLEST, LARGEST, NARROWEST, PAD = 10, 13, 28, 2
PANEL = STAGE - 48
WIDTHS = [                                                 # of a letter, of its size: words.ts
    (" ijl.,:;'!`\u2032", 0.28),
    ("fI()[]-", 0.36),
    ("rt/|{}\"\u2033", 0.42),
    ("cszkvxyJ_*", 0.53),
    ("aeFL?$+=<>^~0123456789", 0.57),
    ("bdghnopqu#", 0.62),
    ("ABEKPRSTVXYZ", 0.68),
    ("wCDGHNOQU&", 0.79),
    ("mMW%", 0.94),
]
_EM = {c: em for letters, em in WIDTHS for c in letters}
_EAST = "[\u2e80-\u9fff\uac00-\ud7a3\uff00-\uffef\U00020000-\U0003ffff]"
_SIGNS = re.compile(r"[/_\-.,:(=]+")
_LED = re.compile(r"/([._\-]+)$")     # signs that a name after a slash starts with
_JOINT = re.compile(rf"(?<=[a-z0-9])(?=[A-Z])|(?<={_EAST})|(?={_EAST})")


def _em(letter: str) -> float:
    code = ord(letter)
    return _EM.get(letter) or (1.4 if code >= 0x1F000 else 1.02 if code >= 0x1100 else 0.8)


def _letters(text: str) -> Iterator[str]:
    """What a reader takes for one letter each: without accents of their own, and a joined picture as its first."""
    joined = False
    for c in text:
        if c == "\u200d":
            joined = True
        elif unicodedata.category(c) not in ("Mn", "Me", "Cf") and not 0x1F3FB <= ord(c) <= 0x1F3FF:
            if not joined:
                yield c
            joined = False


def _reckon(text: str, size: int, bold: bool = False) -> float:
    return sum(map(_em, _letters(text))) * size * (1.1 if bold else 1)


def _pieces(word: str) -> list[str]:
    """What a word can be broken into without tearing it, as words.ts does: after the signs between two parts of a name, in a path
    before those that the next name starts with, and as the last resort after those."""
    at = {m.start() for m in _JOINT.finditer(word)}
    for m in _SIGNS.finditer(word):
        if m.end() < len(word):
            at.add(m.end())
            if led := m.start() and _LED.search(m[0]):
                at.add(m.start() + led.start(1))
    ends = sorted({0, *at, len(word)})
    return [word[a:b] for a, b in zip(ends, ends[1:], strict=False)]


def _widest(text: str, bold: bool = False) -> tuple[float, str]:
    """The piece of `text` that needs the most room when no word is torn, and how much, in the smallest letters."""
    pieces = [p for word in text.split() for p in _pieces(word)]
    return max(((_reckon(p, SMALLEST, bold), p) for p in pieces), default=(0, ""))


def too_narrow(scene: Scene) -> Iterator[str]:
    """Each place whose words would be torn, in words for the model."""
    layout, acts = scene.layout, [a for a in (scene.before, scene.now) if a]
    said = [(t, at, *_need(t, labels)) for act in acts for t, at, labels in _stays(act)]
    if layout.panel:
        inside = [(need, word) for _, at, need, word in said if at <= {"panel"}]
        yield from _narrow("the panel", PANEL, [*inside, _widest(layout.panel, bold=True)])
    out = [(t, at - {"panel"}, need, word) for t, at, need, word in said if at - {"panel"}]
    words = [(need, word) for _, _, need, word in out]
    linked = _linked(acts)
    if layout.kind == "lanes":
        names = [_widest(s.name, bold=True) for s in layout.slots]
        yield from _narrow("the names of lanes: their column", 130, names)
        column = max([42, *(min(_reckon(s.name, LARGEST, bold=True), max(80, min(130, need)))
                            for s, (need, _) in zip(layout.slots, names, strict=True))])
        yield from _narrow("a lane", STAGE - 8 - 18 - column, words)
    elif layout.kind == "grid":
        across = max(1, min(4, layout.cells))
        yield from _narrow("a cell of the grid", min(120, (STAGE - 40) / across) - (LINKED if linked else 5), words)
        yield from _narrow("a count", 170, [_widest(name, bold=True) for name in layout.counts.values()])
    elif layout.kind == "graph":
        cells = {}
        for _, at, need, word in out:
            for slot in at:
                if re.fullmatch("[0-7],[0-4]", slot):
                    col, row = map(int, slot.split(","))
                    cells[row, col] = max(cells.get((row, col), (0, "")), (need, word))
        joined = {(tuple(map(int, a.split(",")))[::-1], tuple(map(int, b.split(",")))[::-1]) for a, b in linked
                  if re.fullmatch("[0-7],[0-4]", a) and re.fullmatch("[0-7],[0-4]", b)}
        yield from _columns(cells, joined)
    else:
        cells = {}
        for s in layout.slots:
            if 0 <= s.col < 8 and 0 <= s.row < 5:
                here = [(need, word) for _, at, need, word in out if s.id in at]
                need, word = max([_widest(s.name, bold=True), *here])
                cells[s.row, s.col] = (max(NARROWEST, need) + 6, word)
        yield from _columns(cells, set())


def _narrow(what: str, room: float, words: list[tuple[float, str]]) -> Iterator[str]:
    need, word = max(words, default=(0, ""))
    if need > room + 1e-6:
        plural = "are" if what.startswith("the names") else "is"
        yield f'{what} {plural} too narrow for "{word}", which would be broken in the middle. Use shorter words.'


def _need(t: Thing, labels: set[str]) -> tuple[float, str]:
    need, word = max(_widest(label) for label in labels)
    if t.kind == "label":
        return max(need, min(NARROWEST, max(_reckon(label, LARGEST) for label in labels))), word
    return max(NARROWEST, need + (2 * PAD if word and t.kind in ("box", "dot") else 0)), word


def _stays(act: Act) -> Iterator[tuple[Thing, set[str], set[str]]]:
    """Each thing but the links, with the slots it is seen in and all that its label says."""
    now = {t.id: t.model_copy() for t in act.things if t.kind != "link"}
    at = {i: {t.at} if t.shown else set() for i, t in now.items()}
    labels = {i: {t.label} for i, t in now.items()}
    for s in act.steps:
        for m in sorted(s.moves, key=lambda m: m.after):
            t = now.get(m.thing)
            if t is None:
                continue
            if m.do == "label":
                labels[t.id].add(m.to)
            elif m.do in ("appear", "disappear"):
                t.shown = m.do == "appear"
            elif m.do == "go":
                t.at = m.to
            if t.shown:
                at[t.id].add(t.at)
    for t in now.values():
        yield t, at[t.id], labels[t.id]


def _linked(acts: list[Act]) -> set[tuple[str, str]]:
    """Pairs of slots with a link from one to the other, whenever."""
    out = set()
    for act in acts:
        at = {t.id: slots - {"panel"} for t, slots, _ in _stays(act)}
        out |= {(a, b) for t in act.things if t.ends for a in at.get(t.ends[0], ()) for b in at.get(t.ends[1], ())}
    return out


def _columns(cells: dict[tuple[int, int], tuple[float, str]],
             joined: set[tuple[tuple[int, int], ...]]) -> Iterator[str]:
    """`cells`: how wide each (row, col) is at least, and its widest word. The columns stand where every row has room,
    as in layout.ts; so this looks for the longest way from the left edge of the stage to the right one."""
    if not cells:
        return
    cols = range(min(c for _, c in cells), max(c for _, c in cells) + 1)
    links = False                                   # whether one takes room between neighbours
    low = {c: EDGE + max([w / 2 for (_, col), (w, _) in cells.items() if col == c], default=0) for c in cols}
    for c in cols:
        if c - 1 in low:
            low[c] = max(low[c], low[c - 1] + 8)
        for (row, col), (w, _) in cells.items():
            before = [b for r, b in cells if r == row and b < c]
            if col == c and before:
                b = max(before)
                gap = LINKED if {((row, b), (row, c)), ((row, c), (row, b))} & joined else GAP
                links |= gap == LINKED
                low[c] = max(low[c], low[b] + (cells[row, b][0] + w) / 2 + gap)
    if any(low[c] + w / 2 > STAGE - EDGE + 1e-6 for (_, c), (w, _) in cells.items()):
        words = dict.fromkeys(word for _, word in sorted(cells.values(), reverse=True) if word)
        yield (f"{len(cols)} columns are too narrow for the words " + ", ".join(f'"{w}"' for w in list(words)[:3])
               + ": some would be broken in the middle. Use shorter words"
               + (", fewer columns or fewer links side by side." if links else " or fewer columns."))
