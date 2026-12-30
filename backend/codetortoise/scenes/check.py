"""What code can check of an animated scene (spec 2026-12-25-animated-scenes §5): limits, names, places, and what it
says about the lines it shows. `problems` answers in words for the model that wrote the scene, which gets them back to
mend it.

Passing is not being true: whether the lines run in this order, and whether a computed value is right, is for a second
model to judge. So code refuses only what surely contradicts the line; a needless refusal costs an idea. And whatever a
model writes, checking it never raises.
"""
from __future__ import annotations

import functools
import re
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from fractions import Fraction
from itertools import pairwise
from pathlib import PurePath

import tree_sitter as ts
from pydantic import BaseModel

from codetortoise.cparse import CPP_EXTS, _parser_for, is_source, parse_source
from codetortoise.guided.stacks import Stack
from codetortoise.linediff import matched_opcodes
from codetortoise.scenes import room
from codetortoise.scenes.model import Act, Excerpt, Layout, Move, Run, Scene, Step, Thing, Value

SECONDS, THINGS, VALUES, LINES, ACTORS = 30, 60, 4, 14, 4          # of an act (§3); the values and lines of a scene
STEPS, CONFIRM = (3, 6), (1, 4)
TEXT = 90                                                       # characters of a step's text: a line or two under the picture
COLUMNS, ROWS = 8, 5
IN_ONE_PLACE, IN_THE_PANEL, LANES, CELLS = 4, 8, 8, 100            # more could be drawn, but not seen at once
IN_ONE_LANE, IN_THE_LANES = 8, 24
LABEL = {"box": 14, "dot": 4, "label": 40, "bar": 40}
NAME = 40                                                       # characters of a slot's, a count's or the panel's name
_AS_CLAIM = re.compile(r"\b(?:the |its )?authors? (?:says?|claims?)\b|\baccording to the author\b", re.I)
_ABOUT = 1e-6                                                      # seconds: what adding decimals may be off by


class Row(BaseModel):
    """A row of the diff shown: a line with its numbers in the two files, None where that version doesn't have it."""
    excerpt: int
    old: int | None
    new: int | None
    text: str


@dataclass
class Files:
    """The changed files by path: the lines of each version, and the line numbers of each that the model was shown."""
    old: dict[str, list[str]]
    new: dict[str, list[str]]
    given: dict[str, tuple[set[int], set[int]]]
    stacks: list[Stack] = field(default_factory=list)      # the call paths offered for the lines given
    before: bool | None = None        # whether a scene has to have a Before; None: when it shows removed lines


# ------------------------------------------------------------------ the code shown
Span = tuple[int, int] | None
Change = tuple[int, int, int, int]                  # old lines i1 to i2 became new lines j1 to j2: from 0, ends out


def rows(scene: Scene, files: Files) -> list[Row]:
    """The code of a scene as one diff, excerpt after excerpt. Cut from the diff of the whole files, so that a line is
    marked as changed only if it is, whatever the ranges are."""
    return [r for n, e in enumerate(scene.code) for r in _rows(n, e, files)]


def texts_of(rows: Iterable[Row]) -> tuple[list[str], list[str]]:
    """A file, old and new, of which only these rows are known: each at its numbers, and nothing on the lines between."""
    out: tuple[list[str], list[str]] = [], []
    for r in rows:
        for lines, n in zip(out, (r.old, r.new), strict=True):
            if n is not None:
                lines += [""] * (n - len(lines))
                lines[n - 1] = r.text
    return out


def _rows(n: int, e: Excerpt, files: Files) -> Iterator[Row]:
    old, new = files.old.get(e.path, []), files.new.get(e.path, [])
    i = j = 0
    for i1, i2, j1, j2 in [*_changes(e, old, new), (len(old), len(old), len(new), len(new))]:
        for a, b in _near(e, i, j, i1 - i):
            yield Row(excerpt=n, old=a if _in(a, e.old) else None, new=b if _in(b, e.new) else None, text=new[b - 1])
        yield from (Row(excerpt=n, old=a, new=None, text=old[a - 1]) for a in _within(i1, i2, e.old))
        yield from (Row(excerpt=n, old=None, new=b, text=new[b - 1]) for b in _within(j1, j2, e.new))
        i, j = i2, j2


def _in(n: int, span: Span) -> bool:
    return span is not None and span[0] <= n <= span[1]


def _within(first: int, last: int, span: Span) -> range:
    """The line numbers, from 1, of the lines first to last (from 0, last out) that are in a range."""
    return range(max(first + 1, span[0]), min(last, span[1]) + 1) if span else range(0)


def _near(e: Excerpt, i: int, j: int, length: int) -> Iterator[tuple[int, int]]:
    """The numbers of those pairs of unchanged lines, `length` of them after old line i and new line j, that have a
    line in the excerpt."""
    in_old, in_new = _within(i, i + length, e.old), _within(j, j + length, e.new)
    for k in sorted({*(a - i for a in in_old), *(b - j for b in in_new)}):
        yield i + k, j + k


@functools.lru_cache(maxsize=64)
def _diff(old: tuple[str, ...], new: tuple[str, ...]) -> tuple[Change, ...]:
    return tuple(op[1:] for op in matched_opcodes(list(old), list(new)) if op[0] != "equal")


def _changes(e: Excerpt, old: list[str], new: list[str]) -> list[Change]:
    """The changes of a file, each laid where it fits the excerpt best. Lines put in before a line like their own first
    one can as well be said to start one line later: a new function above another that opens with "/**" too."""
    out = list(_diff(tuple(old), tuple(new)))
    for x, (i1, i2, j1, j2) in enumerate(out):
        if i1 < i2 and j1 < j2:
            continue
        text, a, b = (new, j1, j2) if i1 == i2 else (old, i1, i2)

        def torn(i: int, j: int) -> int:            # of an unchanged line, from 0: the excerpt has only one of its two
            return _in(i + 1, e.old) != _in(j + 1, e.new)

        best = slide = gain = 0
        for k in range(1, i1 - (out[x - 1][1] if x else 0) + 1):
            if text[a - k] != text[b - k]:
                break
            gain += torn(i1 - k, j1 - k) - torn(i2 - k, j2 - k)
            if gain > best:
                best, slide = gain, -k
        gain = 0
        for k in range((out[x + 1][0] if x + 1 < len(out) else len(old)) - i2):
            if text[a + k] != text[b + k]:
                break
            gain += torn(i2 + k, j2 + k) - torn(i1 + k, j1 + k)
            if gain > best:
                best, slide = gain, k + 1
        out[x] = (i1 + slide, i2 + slide, j1 + slide, j2 + slide)
    return out


def _not_given(n: int, e: Excerpt, files: Files) -> Iterator[str]:
    if not e.old and not e.new:
        yield f"excerpt {n} has neither old nor new lines of {e.path}."
    for version, span in (("old", e.old), ("new", e.new)):
        if span and span[0] > span[1]:
            yield f"excerpt {n} has {version} lines {span[0]} to {span[1]} of {e.path}: the first is after the last."
        elif not _given(e.path, version, span, files):
            yield (f"excerpt {n} has {version} lines {span[0]} to {span[1]} of {e.path}, and not all of them are among "
                   "the lines you were given.")


def _given(path: str, version: str, span: Span, files: Files) -> bool:
    given = files.given.get(path, (set(), set()))[version == "new"]
    return not span or span[1] - span[0] < len(given) and given.issuperset(range(span[0], span[1] + 1))


def _torn(n: int, e: Excerpt, files: Files) -> Iterator[str]:
    """An unchanged line that only one of the two ranges holds would be shown as added or removed."""
    old, new = files.old.get(e.path, []), files.new.get(e.path, [])
    pairs, i, j = [], 0, 0
    for i1, i2, j1, j2 in [*_changes(e, old, new), (len(old), len(old), len(new), len(new))]:
        pairs += zip(range(i + 1, i1 + 1), range(j + 1, j1 + 1), strict=True)
        i, j = i2, j2
    torn = next(((a, b) for a, b in pairs if _in(a, e.old) != _in(b, e.new)), None)
    if not torn:
        return
    here, there = f"old line {torn[0]}", f"new line {torn[1]}"
    if not _in(torn[0], e.old):
        here, there = there, here
    whole = e
    while True:                                     # a range that takes in a line may take in others whose pair is out
        a = [a for a, b in pairs if _in(b, whole.new)] + list(whole.old or ())
        b = [b for a, b in pairs if _in(a, whole.old)] + list(whole.new or ())
        wider = Excerpt(path=e.path, old=(min(a), max(a)) if a else None, new=(min(b), max(b)) if b else None)
        if wider == whole:
            break
        whole = wider
    spans = [(v, span) for v, span, had in (("old", whole.old, e.old), ("new", whole.new, e.new)) if span != had]
    fits = len([*_rows(n, whole, files)]) <= LINES and all(_given(e.path, v, span, files) for v, span in spans)
    give = " and ".join(f"{v} lines {span[0]} to {span[1]}" for v, span in spans if span)
    yield (f"{here} is unchanged; it is {there}, which excerpt {n} leaves out. "
           f"Give {give if fits else 'ranges that both hold every unchanged line'}.")


_QUOTE = r'(?:u8|[uUL])?R"(?P<mark>[^()\\\s]{0,16})\(.*?\)(?P=mark)"|(?:u8|[uUL])?"(?:\\.|[^"\\\n])*"'
_NOT_CODE = _QUOTE + r"|(?:u8|[uUL])?'(?:\\.|[^'\\\n])*'|/\*.*?(?:\*/|\Z)|//(?:\\\n|[^\n])*"
# a number, whole, or a name; behind a number's dot only digits, an exponent or a suffix are its own: self.0.flags
_WORDS = (r"\d(?:[eEpP][-+]\d|\w|'(?=\w)|\.(?=\d|[eE][-+]?\d|[0-9a-fA-F]+[pP][-+]?\d|[fFlL](?!\w)))*"
          r"|(?P<name>[^\W\d]\w*)")
_IN_C, _IN_ANY = re.compile(f"{_NOT_CODE}|{_WORDS}", re.S), re.compile(_WORDS)
_KEYWORDS = frozenset("""auto break case char const continue default do double else enum extern float for goto if inline
    int long register restrict return short signed sizeof static struct switch typedef union unsigned void volatile
    while""".split())
_CPP_KEYWORDS = _KEYWORDS | frozenset("""bool catch class const_cast constexpr decltype delete dynamic_cast explicit
    false friend mutable namespace new noexcept nullptr operator private protected public reinterpret_cast static_cast
    template throw true try typeid typename using virtual wchar_t""".split())
_INDEX = r"\[(?:[^\[\]]|\[(?:[^\[\]]|\[[^\[\]]*\])*\])*\]"                        # a[b[c[0]]], and no deeper
_PATH = re.compile(rf"[*&(\s]*[^\W\d]\w*(?:\s*(?:\)|(?:->|\.|::)\s*[^\W\d]\w*|{_INDEX}))*\s*")


def _names(shown: list[Row], scene: Scene, files: Files) -> set[str]:
    """The names in the code shown. The files are read whole, as a comment may begin above the lines shown."""
    lines = {(version, scene.code[r.excerpt].path, n)
             for r in shown for version, n in (("old", r.old), ("new", r.new)) if n}
    out: set[str] = set()
    for version, path in {(version, path) for version, path, _ in lines}:
        text = "\n".join((files.old if version == "old" else files.new)[path])
        skip: frozenset[str] = frozenset()
        if is_source(path):                         # a header may be C, where "new" is a name like any other
            skip = _CPP_KEYWORDS if PurePath(path).suffix.lower() in CPP_EXTS else _KEYWORDS
        line, at = 1, 0
        for m in (_IN_C if is_source(path) else _IN_ANY).finditer(text):
            if m["name"] and m["name"] not in skip:
                line, at = line + text.count("\n", at, m.start()), m.start()
                if (version, path, line) in lines:
                    out.add(m["name"])
    return out


# ------------------------------------------------------------------ the whole scene
def problems(scene: Scene, files: Files) -> list[str]:
    """What is wrong with a scene, [] when nothing is: "Before, step 3: …", "Now: …" or "The scene: …"."""
    shown = rows(scene, files)
    wrong = {n for n, e in enumerate(scene.code) if any(_not_given(n, e, files))}
    names = None if wrong or not scene.code else _names(shown, scene, files)
    out = [f"The scene: {p}" for p in dict.fromkeys(_whole(scene, files, shown, wrong))]
    for title, act in (("Before", scene.before), ("Now", scene.now)):
        if not act:
            continue
        steps: dict[str, list[int]] = {}
        for n, p in _ActCheck(scene, act, files, names, wrong).found():
            if n not in steps.setdefault(p, []):
                steps[p].append(n)
        for p, (n, *more) in steps.items():         # a fault that many steps share is told once
            also = f" The same in step{'s' * (len(more) > 1)} {' and '.join(map(str, more))}." if more else ""
            out.append(f"{title}{f', step {n}' if n else ''}: {p}{also}")
    return out


def _whole(scene: Scene, files: Files, shown: list[Row], wrong: set[int]) -> Iterator[str]:
    """`wrong`: the excerpts whose ranges can't be shown."""
    torn = [p for n, e in enumerate(scene.code) if n not in wrong for p in _torn(n, e, files)]
    for n in sorted(wrong):
        yield from _not_given(n, scene.code[n], files)
    yield from torn
    steps = [s for act in (scene.before, scene.now) if act for s in act.steps]
    if not scene.code and any(any(r.line is not None for r in s.runs) or any(v.code for v in s.values) for s in steps):
        yield "its code is empty, but lines run or values name the code. Give at least one excerpt."
    if len(shown) > LINES:
        yield f"it shows {len(shown)} lines of code. At most {LINES} fit."
    if scene.before is None and files.before:
        yield "Before is missing. Show the same situation in the old code first."
    elif scene.before is None and files.before is None and any(r.new is None for r in shown) and not torn:
        # torn: they may not be removed
        yield "Before is missing, though the code shown has removed lines."
    listed = {(v.actor, v.name) for act in (scene.before, scene.now) if act for s in act.steps for v in s.values}
    if len(listed) > VALUES:
        yield f"it lists {len(listed)} values, counting each actor's and those of both acts. At most {VALUES} fit."
    if not CONFIRM[0] <= len(scene.confirm) <= CONFIRM[1]:
        yield f"it has {len(scene.confirm)} sentences to confirm. It needs {CONFIRM[0]} to {CONFIRM[1]}."
    for n, c in enumerate(scene.confirm):
        if plain(c) in map(plain, scene.confirm[:n]):
            yield f'it asks twice to confirm "{c}".'
    kind = scene.layout.kind
    if kind == "grid" and scene.layout.cells < 1:
        yield "a grid needs cells: say how many."
    if kind == "grid" and scene.layout.cells > CELLS:
        yield f"the grid has {scene.layout.cells} cells. At most {CELLS} fit."
    if kind == "lanes" and len(scene.layout.slots) > LANES:
        yield f"it has {len(scene.layout.slots)} lanes. At most {LANES} fit."
    if scene.layout.counts and kind != "grid":
        this = "graph" if kind == "graph" else f"layout of {kind}"
        yield f"only a grid counts looks, and this is a {this}. Leave counts out."
    if kind in ("lanes", "places") and not scene.layout.slots:
        yield f"{kind} needs slots, and has none."
    if any(s.id == "panel" for s in scene.layout.slots):
        yield 'a slot can\'t have the id "panel", which means the panel of text.'
    for i in _twice(s.id for s in scene.layout.slots):
        yield f'two slots have the id "{i}".'
    if kind == "places":
        for s in scene.layout.slots:
            if not (0 <= s.col < COLUMNS and 0 <= s.row < ROWS):
                yield f'the place "{s.id}" is off the board: col is 0 to {COLUMNS - 1} and row 0 to {ROWS - 1}.'
        cells: dict[tuple[int, int], list[str]] = {}
        for s in scene.layout.slots:
            cells.setdefault((s.col, s.row), []).append(f'"{s.id}"')
        for (col, row), here in cells.items():
            if len(here) > 1:
                all_ = "both" if len(here) == 2 else "all"
                yield (f"the places {' and '.join(here)} are {all_} at col {col}, row {row}. "
                       "Give each a cell of its own.")
    names = [(f'the name of "{s.id}"', s.name) for s in scene.layout.slots]
    names += [(f'the count of "{look}"', name) for look, name in scene.layout.counts.items()]
    for what, name in [*names, ("the panel's title", scene.layout.panel)]:
        if len(name) > NAME:
            yield f"{what} has {len(name)} characters. At most {NAME} fit."
    yield from room.too_narrow(scene)


def plain(text: str) -> str:
    """A sentence without its capitals, spacing and full stop, to tell whether two are the same. Its signs count: -1 isn't 1."""
    return " ".join(text.casefold().split()).rstrip(".")


def _twice(ids: Iterable[str]) -> list[str]:
    return [i for i, n in Counter(ids).items() if n > 1]


# ------------------------------------------------------------------ one act
def _is_slot(at: str, layout: Layout) -> bool:
    """Whether a thing can be there. True where the layout has no slot at all or its panel isn't clear: that is told of
    the layout, once, and not of each thing."""
    if at == "panel":
        return bool(layout.panel) or any(s.id == "panel" for s in layout.slots)
    if layout.kind == "grid" and layout.cells < 1 or layout.kind in ("lanes", "places") and not layout.slots:
        return True
    if layout.kind == "graph":
        return bool(re.fullmatch(f"[0-{COLUMNS - 1}],[0-{ROWS - 1}]", at))
    if layout.kind == "grid":                       # "7" but not "07": two things in one cell must name it alike
        return bool(re.fullmatch(r"0|[1-9][0-9]{0,5}", at)) and int(at) < layout.cells
    return any(s.id == at for s in layout.slots)


def _slots(layout: Layout) -> str:
    """What `_is_slot` accepts, for the model."""
    if layout.kind == "graph":
        out = f'"col,row" from "0,0" to "{COLUMNS - 1},{ROWS - 1}"'
    elif layout.kind == "grid":
        out = f'a cell from "0" to "{layout.cells - 1}"'
    else:
        out = "one of " + ", ".join(f'"{s.id}"' for s in layout.slots)
    return out + (' or "panel"' if layout.panel else "")


class _ActCheck:
    """One act's faults, each with the number of its step, or 0 for the act."""

    def __init__(self, scene: Scene, act: Act, files: Files, names: set[str] | None, wrong: set[int]) -> None:
        """`names`: those in the code shown, None when that can't be told; `wrong`: the excerpts that can't be shown."""
        self.scene, self.act, self.names, self.wrong = scene, act, names, wrong
        self.version = "old" if act is scene.before else "new"
        self.stacks = {s.id: s for s in files.stacks if s.side == ("before" if self.version == "old" else "after")}
        self.lines = files.old if act is scene.before else files.new
        self.things = {t.id: t for t in act.things}
        self.running = {r.actor for s in act.steps for r in s.runs if r.line is not None}

    def found(self) -> Iterator[tuple[int, str]]:
        act = self.act
        takes = sum(s.takes for s in act.steps)
        if takes > SECONDS + _ABOUT:
            yield 0, f"it lasts {takes:g} seconds. At most {SECONDS} are allowed."
        if len(act.things) > THINGS:
            yield 0, f"it has {len(act.things)} things. At most {THINGS} are allowed."
        if not STEPS[0] <= len(act.steps) <= STEPS[1]:
            yield 0, f"it has {len(act.steps)} steps. It needs {STEPS[0]} to {STEPS[1]}."
        if not any(s.moves for s in act.steps):
            yield 0, "nothing moves in any step."
        actors = {r.actor for s in act.steps for r in s.runs if r.actor}
        if len(actors) > ACTORS:
            yield 0, f"{len(actors)} actors run code. At most {ACTORS} can."
        for i in _twice(t.id for t in act.things):
            yield 0, f'two things have the id "{i}".'
        for t in act.things:
            yield from ((0, p) for p in self._thing(t))
        ran = False
        for n, s in enumerate(act.steps, 1):
            ran = ran or any(r.line is not None for r in s.runs)
            yield from ((n, p) for p in self._step(s, bool(actors), ran))
        yield from self._at_rest()
        yield from self._against_the_lines()

    def _thing(self, t: Thing) -> Iterator[str]:
        for end in t.ends or ():
            if end not in self.things or self.things[end].kind == "link":
                yield f'the link "{t.id}" ends at "{end}", which is no box, dot, bar or label of this act.'
        if t.ends and t.ends[0] == t.ends[1]:
            yield f'the link "{t.id}" has "{t.ends[0]}" at both ends. A link joins two things.'
        if t.kind != "link" and not _is_slot(t.at, self.scene.layout):
            yield f'"{t.id}" is at "{t.at}", which is no slot. Use {_slots(self.scene.layout)}.'
        if t.kind == "link" and t.label:
            yield f'the link "{t.id}" has a label, and a link shows none. Put the words in a label beside it.'
        yield from self._label(t.kind, t.label)

    @staticmethod
    def _label(kind: str, label: str) -> Iterator[str]:
        if len(label) > LABEL.get(kind, len(label)):
            yield f'the label "{label}" has {len(label)} characters. At most {LABEL[kind]} fit on a {kind}.'

    def _step(self, s: Step, has_actors: bool, ran: bool) -> Iterator[str]:
        """`ran`: a line of the code has run by its end. A step may tell what came of lines that ran before it."""
        late = s.takes + _ABOUT
        if len(s.text) > TEXT:
            yield f"its text has {len(s.text)} characters. At most {TEXT} fit."
        if "creator" in (s.source, *(v.source for v in s.values)):
            yield 'only the creator\'s own words have the source "creator". Use code, field or illustration.'
        for thing in dict.fromkeys([*(m.thing for m in s.moves), *(r.thing for r in s.runs if r.thing)]):
            if thing not in self.things:
                yield f'there is no thing "{thing}" in this act.'
        for m in s.moves:
            if m.after + m.takes > late:
                yield (f'a move of "{m.thing}" ends {m.after + m.takes:g} seconds into the step, '
                       f"which takes {s.takes:g}.")
            kind = self.things[m.thing].kind if m.thing in self.things else ""
            if m.do == "grow" and kind not in ("", "bar"):
                yield f'"{m.thing}" is a {kind}, which can\'t grow. Only a bar gets longer.'
            if m.do == "go" and kind == "link":
                yield f'"{m.thing}" is a link, which goes nowhere itself. Move its ends.'
            elif m.do == "go" and not _is_slot(m.to, self.scene.layout):
                yield f'"{m.thing}" goes to "{m.to}", which is no slot. Use {_slots(self.scene.layout)}.'
            if m.do == "label" and kind == "link":
                yield f'the link "{m.thing}" gets a label, and a link shows none. Put the words in a label beside it.'
            elif m.do == "label":
                yield from self._label(kind, m.to)
        yield from self._overlapping(s.moves)
        for r in s.runs:
            if r.after > late:
                yield f"a run starts {r.after:g} seconds into the step, which takes {s.takes:g}."
            if has_actors and not r.actor:
                yield "a run names no actor, though others in this act do."
            yield from self._run(r)
        if s.source == "code" and _AS_CLAIM.search(s.text):
            yield "its source is code, but it tells what the author says. That is a claim from the field, to confirm."
        if s.source == "code" and not ran:
            yield "its source is code, but no line runs in it or before it."
        for v in s.values:
            if v.after > late:
                yield f'the value "{v.name}" starts {v.after:g} seconds into the step, which takes {s.takes:g}.'
            yield from self._code_name(v)
            if v.source == "code" and not v.code:
                yield f'the value "{v.name}" comes from the code, but has no code name.'

    @staticmethod
    def _overlapping(moves: list[Move]) -> Iterator[str]:
        """Two at once would leave open where the thing is, or how it looks."""
        kinds: dict[tuple[str, str], list[Move]] = {}
        for m in sorted(moves, key=lambda m: m.after):
            kinds.setdefault((m.thing, m.do), []).append(m)
        for (thing, do), same in kinds.items():
            if any(b.after < a.after + a.takes - _ABOUT or b.after - a.after < _ABOUT for a, b in pairwise(same)):
                yield f'two "{do}" moves of "{thing}" overlap. Start each when the one before has ended.'

    def _code_name(self, v: Value) -> Iterator[str]:
        if not v.code:
            return
        if v.actor and v.actor not in self.running:
            yield (f'the value "{v.name}" of {v.actor} has a code name, but {v.actor} runs no line in this act. '
                   "Name an actor that does, or leave the code name out.")
        if self.names is None:
            return
        if not _PATH.fullmatch(v.code):
            yield f'"{v.code}" is no name in the code: give a variable\'s name, or a path such as s->len.'
            return
        for name in dict.fromkeys(m["name"] for m in _IN_ANY.finditer(v.code) if m["name"]):
            if name not in self.names:
                yield f'"{name}" isn\'t a name in the code shown.'

    def _run(self, r: Run) -> Iterator[str]:
        if r.line is None and r.stack:
            yield f'no line runs, and yet there is a call path, "{r.stack}". Leave "stack" out.'
        if r.line is None or r.excerpt in self.wrong or not self.scene.code:
            return
        if not 0 <= r.excerpt < len(self.scene.code):
            yield f"there is no excerpt {r.excerpt}. They are numbered from 0."
            return
        span = getattr(self.scene.code[r.excerpt], self.version)
        if not span:
            yield f"line {r.line} isn't among the {self.version} lines of excerpt {r.excerpt}: it has none."
        elif not span[0] <= r.line <= span[1]:
            yield f"line {r.line} isn't among the {self.version} lines of excerpt {r.excerpt}, {span[0]} to {span[1]}."
        else:
            yield from self._led_to(r, self.scene.code[r.excerpt].path)

    def _led_to(self, r: Run, path: str) -> Iterator[str]:
        """The call path that a line names ends in the function that the line is in. A line may name none: those offered are a few
        of those there are, and a false one is worse than none."""
        text = "\n".join(self.lines.get(path, []))
        if not r.stack:
            return
        stack, line = self.stacks.get(r.stack), f"line {r.line} of {path}"
        if stack and _ends_at(stack, path, text, r.line):
            return
        right = [f'"{s.id}"' for s in self.stacks.values() if _ends_at(s, path, text, r.line)]
        use = f"Use {' or '.join(right)} if this situation gets there by it, or leave \"stack\" out." if right else \
            'Leave "stack" out.'
        if stack:
            end = stack.frames[-1]
            of = f" of {end.path}" if end.path != path else ""
            where = f"in {end.name}{of}" if end.name else f"outside the functions{of or f' of {path}'}"
            yield f'{line} is not {where}, where the call path "{r.stack}" ends. {use}'
        else:
            yield f'there is no call path "{r.stack}" for {line} in the {self.version} code. {use}'

    def _at_rest(self) -> Iterator[tuple[int, str]]:
        """What the end of each step shows where it can't be drawn. A fault that stays is told once."""
        now = {t.id: t.model_copy() for t in self.act.things}
        told: set[tuple[str, ...]] = set()
        for n, s in enumerate(self.act.steps, 1):
            for m in sorted(s.moves, key=lambda m: m.after):
                if m.thing in now:
                    if m.do in ("appear", "disappear"):
                        now[m.thing].shown = m.do == "appear"
                    elif m.do == "go":
                        now[m.thing].at = m.to
            for key, p in self._covered([t for t in now.values() if t.shown], now):
                if key not in told:
                    told.add(key)
                    yield n, p

    def _covered(self, shown: list[Thing], now: dict[str, Thing]) -> Iterator[tuple[tuple[str, ...], str]]:
        """Each with what tells it from another fault."""
        slots: dict[str, list[Thing]] = {}
        for t in shown:
            for end in t.ends or ():
                if end in now and not now[end].shown:
                    yield (t.id, end), f'the link "{t.id}" is shown, but its end "{end}" isn\'t.'
            if t.kind != "link":
                slots.setdefault(t.at, []).append(t)
        panel = slots.pop("panel", [])
        if len(panel) > IN_THE_PANEL:
            yield ("panel",), f"{len(panel)} things rest in the panel at the end. At most {IN_THE_PANEL} fit."
        if self.scene.layout.kind == "lanes" and (n := sum(map(len, slots.values()))) > IN_THE_LANES:
            yield ("lanes",), f"{n} things rest in the lanes at the end. At most {IN_THE_LANES} fit."
        for at, here in slots.items():
            if self.scene.layout.kind == "lanes" and len(here) > IN_ONE_LANE:
                yield (at,), f'{len(here)} things rest in the lane "{at}" at the end. At most {IN_ONE_LANE} fit.'
            solid = [t.id for t in here if t.kind in ("box", "dot")]
            if self.scene.layout.kind in ("graph", "grid") and len(solid) > 1:
                both = " and ".join(f'"{i}"' for i in solid)
                all_ = "both" if len(solid) == 2 else "all"
                yield (at, *solid), f'{both} are {all_} at "{at}" at the end. One cell holds one.'
            if self.scene.layout.kind == "places" and len(here) > IN_ONE_PLACE:
                yield (at,), f'{len(here)} things rest at "{at}" at the end. At most {IN_ONE_PLACE} fit.'

    def _against_the_lines(self) -> Iterator[tuple[int, str]]:
        """Each value that a line sets to another number or string. An old value may still stand when its line starts,
        so only the last one before the actor's next run counts."""
        events, start = [], 0.0
        for n, s in enumerate(self.act.steps, 1):
            events += [(start + x.after, n, x) for x in (*s.runs, *s.values)]
            start += s.takes
        events.sort(key=lambda e: (round(e[0], 5), isinstance(e[2], Value)))      # at one moment, the run comes first
        only = next(iter(self.running)) if len(self.running) == 1 else ""
        run: dict[str, Run] = {}
        last: dict[tuple[str, str], tuple[int, Value, Run]] = {}
        for _, n, x in events:
            if isinstance(x, Run):
                yield from self._contradicting([v for k, v in last.items() if k[0] == x.actor])
                last = {k: v for k, v in last.items() if k[0] != x.actor}
                run[x.actor] = x
            elif x.code and (actor := x.actor or only) in run:
                last[actor, x.name] = (n, x, run[actor])
        yield from self._contradicting(last.values())

    def _contradicting(self, values: Iterable[tuple[int, Value, Run]]) -> Iterator[tuple[int, str]]:
        for n, v, r in values:
            if r.line is None or not 0 <= r.excerpt < len(self.scene.code):
                continue
            path = self.scene.code[r.excerpt].path
            literal = _assigned(path, "\n".join(self.lines.get(path, []))).get((r.line, v.code.strip()))
            if literal and _contradicts(v.value, literal):
                of = f" of {v.actor}" if v.actor else ""
                yield n, (f'the value "{v.name}"{of} is "{v.value}", but line {r.line}, which runs then, '
                          f"sets {v.code} to {literal}.")


# ------------------------------------------------------------------ a call path against its line
@functools.lru_cache(maxsize=64)
def _functions(path: str, text: str) -> tuple[tuple[str, int, int], ...]:
    """The functions of a file: name, first and last line."""
    return tuple((f.qualname, f.start_line, f.end_line) for f in parse_source(path, text, "auto").functions)


def _ends_at(stack: Stack, path: str, text: str, line: int) -> bool:
    """Whether a call path leads to the function that a line is in. True too where the text alone can't tell."""
    end = stack.frames[-1]
    if end.path != path:
        return False
    functions = _functions(path, text)
    inside = max((f for f in functions if f[1] <= line <= f[2]), key=lambda f: f[1], default=None)
    if inside is None or not end.name:
        return inside is None and not (end.name and any(_one_name(f[0], end.name) for f in functions))
    return _one_name(inside[0], end.name) or not any(_one_name(f[0], end.name) for f in functions)


def _one_name(a: str, b: str) -> bool:
    """Whether two names can be of one function: either may leave out the scopes round it."""
    a, b = (n.replace("(anonymous namespace)::", "") for n in (a, b))
    return a == b or a.endswith(f"::{b}") or b.endswith(f"::{a}")


# ------------------------------------------------------------------ a value against its line
_MAY_NOT_RUN = {"if_statement", "else_clause", "case_statement", "for_statement", "for_range_loop", "while_statement",
                "do_statement"}

_TARGET = {"assignment_expression": "left", "init_declarator": "declarator", "update_expression": "argument"}
_MORE = {"call_expression", "argument_list", "new_expression", "delete_expression", "return_statement",
         "goto_statement", "break_statement", "continue_statement", "throw_statement", "co_return_statement",
         "co_yield_statement", "co_await_expression", "gnu_asm_expression"}


@functools.lru_cache(maxsize=64)
def _assigned(path: str, text: str) -> dict[tuple[int, str], str]:
    """The number or string that a line surely leaves in a variable, by line and name, as written."""
    out: dict[tuple[int, str], str | None] = {}
    more: set[int] = set()                          # lines that may change it in another way, or not get to it
    if not is_source(path):
        return {}
    todo = [_parser_for(path).parse(text.encode(errors="replace")).root_node]
    while todo:                                     # in the order of the text: a later assignment on a line wins
        node = todo.pop()
        todo.extend(reversed(node.children))
        target = _TARGET.get(node.type)
        name = _variable(node.child_by_field_name(target)) if target else ""
        if name:
            literal = _literal(node) if _surely_runs(node) else None
            out.update({(line + 1, name): literal for line in range(node.start_point[0], node.end_point[0] + 1)})
        elif target or node.type in _MORE:
            more.update(range(node.start_point[0] + 1, node.end_point[0] + 2))
        elif node.type == "ERROR":                  # what the parser couldn't read; it may hold the whole file, with
            for bad in [c for c in node.children if not c.child_count] or [node]:         # statements it did read
                more.update(range(bad.start_point[0] + 1, bad.end_point[0] + 2))
    return {k: v for k, v in out.items() if v and k[0] not in more}


def _variable(node: ts.Node | None) -> str:
    """The variable that is set; "" for a field, an element or what a pointer points to."""
    while node and node.type in ("pointer_declarator", "array_declarator"):
        node = node.child_by_field_name("declarator")
    return node.text.decode(errors="replace") if node and node.type == "identifier" else ""


def _literal(node: ts.Node) -> str | None:
    value = node.child_by_field_name("right" if node.type == "assignment_expression" else "value")
    operator = node.child_by_field_name("operator")
    if not value or operator and operator.type != "=":
        return None
    text = value.text.decode(errors="replace")
    return text if value.type == "string_literal" or _number(text) is not None else None


def _surely_runs(node: ts.Node) -> bool:
    """Whether running the line means running this assignment: a statement of its own, with nothing on the same line
    that may skip it. A static variable is set once, not each time its line is reached."""
    while node.parent and node.parent.type == "comma_expression":
        node = node.parent
    statement = node.parent
    if not statement or statement.type not in ("expression_statement", "declaration"):
        return False
    if any(c.type == "storage_class_specifier" and c.text == b"static" for c in statement.children):
        return False
    row, up = statement.start_point[0], statement
    while up and up.start_point[0] == row:
        if up.type in _MAY_NOT_RUN:
            return False
        up = up.parent
    return True


_MINUS = re.compile(r"[\u2010-\u2013\u2212\ufe63\uff0d](?=[\d.])")
_SPACED = re.compile(r"(?<![\w.])\d{1,3}(?:[\s,.'\u2019_]\d{3})+(?!\d)")                   # 1 000 000
_SAID = re.compile(r"(?:(?<![\w.])[-+])?(?<![\w.])"
                   r"(?:0[xX][0-9a-fA-F]+|0[bB][01]+|(?:\d+[.,]?\d*|\.\d+)(?:[eE][-+]?\d+)?)")
_NOTHING = {"null", "nullptr", "nil", "none"}
_ZERO = _NOTHING | {"false", "zero"}
_CHARACTER = re.compile(r"'([^'\\])'")
# what makes a number stand for another one: 1 KB, 30 s, 5 %, 2^10, 1 << 10, 0-7, 1/2
_SCALED = re.compile(r"""\d\s*(?:(?:[kmgtp](?:i?b(?:ytes?|its?|ps)?|hz)?|b|bytes?|bits?|hz|%|percent
    |[nu\u00b5\u03bcm]?s|h|(?:nano|micro|milli)?sec(?:ond)?s?|min(?:ute)?s?|h(?:ou)?rs?|days?|weeks?|pages?
    |dozen|hundred|thousand|[mb]illion)
    (?!\w)|(?:[-*\u00d7^/+~\u2026]|<<|\.\.)\s*\d)""", re.X | re.I)
_LONGEST = 200                      # characters of a number or a value: past them, and past e999, nobody reckons
_HUGE = re.compile(r"^[^xX]*[eE][-+]?\d{4}")


def _contradicts(value: str, literal: str) -> bool:
    """Whether a value as shown ("8 slots") surely isn't the literal. Another way of saying it is right."""
    if len(value) > _LONGEST:
        return False
    if literal.endswith('"'):
        return _another_string(value, literal[literal.index('"') + 1:-1])
    wanted, value = _number(literal), _MINUS.sub("-", value.strip())
    if re.search(rf"(?<![\w.-]){re.escape(literal)}(?![\w.])", value):
        return False
    if value.casefold() in _ZERO:                   # -1 often stands for none
        return wanted != 0 and not (value.casefold() in _NOTHING and _same(Fraction(-1), wanted))
    said = [m[0] for m in _SAID.finditer(value)]
    if not said or _SCALED.search(value) or any(_HUGE.search(n) for n in said):    # 2 may stand for "connected"
        return False
    said += [re.sub(r"\D", "", m[0]) for m in _SPACED.finditer(value)]
    right = [wanted, *(Fraction(ord(c)) for c in _CHARACTER.findall(literal))]       # '5' is also 53
    return not any(_same(n, w) for text in said for n in _readings(text) for w in right)


def _readings(text: str) -> Iterator[Fraction | None]:
    """What a number in a value may be: as C reads it, or as people do, to whom 010 is ten and 0,5 a half."""
    yield _number(text)
    yield _number(text.rstrip(".,").replace(",", "."))
    yield _number(re.sub(r"^([-+]?)0+(?=\d)", r"\1", text))


def _same(said: Fraction | None, wanted: Fraction | None) -> bool:
    if said is None or wanted is None:
        return False
    if said == wanted:
        return True
    if said.denominator == wanted.denominator == 1:  # -1 in an unsigned variable
        return (said < 0) != (wanted < 0) and any((said - wanted) % 2**bits == 0 for bits in (8, 16, 32, 64))
    return said.denominator > 1 and any(said == round(wanted, places) for places in range(1, 10))   # 3.14 for 3.14159


_QUOTED = re.compile(r"""(["'`\u201c\u2018\u00ab])(.*)["'`\u201d\u2019\u00bb]""", re.S)
_ESCAPE = re.compile(r"\\(?:([\\\"'])|x[0-9a-fA-F]+|[0-7]{1,3}|u[0-9a-fA-F]{4}|.)", re.S)


def _another_string(value: str, literal: str) -> bool:
    """Whether a value surely isn't a string literal, given without its quotes. Part of it, or words on it, may be."""
    quoted = _QUOTED.fullmatch(value.strip())
    said = quoted[2] if quoted else value.strip()
    if said == literal:
        return False
    said, literal = _words(said), _words(literal)
    if not said or not literal:
        return bool(quoted) and said != literal
    return (bool(quoted) or " " not in said) and said not in literal and literal not in said


def _words(text: str) -> str:
    """A string without what its writing adds: escapes, line breaks, capitals, and the dots where it was cut."""
    return " ".join(_ESCAPE.sub(lambda m: m[1] or " ", text).casefold().rstrip("\u2026.").split())


def _number(text: str) -> Fraction | None:
    """A C number, whichever way it is written; None for anything else, and for one too long to reckon with."""
    t = text.replace("'", "").replace(" ", "").lower()
    if len(t) > _LONGEST or _HUGE.search(t):
        return None
    sign, t = (-1 if t.startswith("-") else 1), t.lstrip("+-")
    if re.fullmatch(r"0(?:x[0-9a-f]+|b[01]+)[ulz]*", t):
        return Fraction(sign * int(t.rstrip("ulz"), 0))
    if re.fullmatch(r"0[0-7]+[ulz]*", t):
        return Fraction(sign * int(t.rstrip("ulz"), 8))
    if m := re.fullmatch(r"((?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?)[ulzf]*", t):
        return sign * Fraction(m[1])
    return None
