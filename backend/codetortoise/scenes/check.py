"""What code can check of an animated scene (spec 2026-12-25-animated-scenes §5): limits, names, places, and what it
says about the lines it shows. `problems` answers in words for the model that wrote the scene, which gets them back to
mend it.

Passing is not being true: whether the lines run in this order, and whether a computed value is right, is for a second
model to judge. So where code can't be sure that a value contradicts its line, it says nothing.
"""
from __future__ import annotations

import functools
import re
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

import tree_sitter as ts
from pydantic import BaseModel

from codetortoise.cparse import _parser_for, is_source
from codetortoise.linediff import matched_opcodes
from codetortoise.scenes.model import Act, Excerpt, Layout, Run, Scene, Step, Thing

SECONDS, THINGS, VALUES, LINES, ACTORS = 30, 60, 8, 14, 4          # of an act (§3); the values and lines of a scene
STEPS, CONFIRM = (3, 8), (1, 4)
COLUMNS, ROWS = 8, 5
IN_ONE_PLACE = 4
LABEL = {"box": 14, "dot": 4, "label": 40}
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


# ------------------------------------------------------------------ the code shown
def rows(scene: Scene, files: Files) -> list[Row]:
    """The code of a scene as one diff, excerpt after excerpt."""
    out = []
    for n, e in enumerate(scene.code):
        old, a = _cut(files.old.get(e.path, []), e.old)
        new, b = _cut(files.new.get(e.path, []), e.new)
        for tag, i1, i2, j1, j2 in matched_opcodes(old, new):
            if tag == "equal":
                out += [Row(excerpt=n, old=a + i1 + k, new=b + j1 + k, text=new[j1 + k]) for k in range(i2 - i1)]
            else:
                out += [Row(excerpt=n, old=a + i, new=None, text=old[i]) for i in range(i1, i2)]
                out += [Row(excerpt=n, old=None, new=b + j, text=new[j]) for j in range(j1, j2)]
    return out


def _cut(lines: list[str], span: tuple[int, int] | None) -> tuple[list[str], int]:
    """The lines of a range, and the number of the first."""
    first = max(span[0], 1) if span else 1
    return (lines[first - 1:max(span[1], 0)] if span else []), first


def _not_given(n: int, e: Excerpt, files: Files) -> Iterator[str]:
    if not e.old and not e.new:
        yield f"excerpt {n} has neither old nor new lines of {e.path}."
    given_old, given_new = files.given.get(e.path, (set(), set()))
    for version, span, given in (("old", e.old, given_old), ("new", e.new, given_new)):
        if span and span[0] > span[1]:
            yield f"excerpt {n} has {version} lines {span[0]} to {span[1]} of {e.path}: the first is after the last."
        elif span and (span[1] - span[0] >= len(given) or not given.issuperset(range(span[0], span[1] + 1))):
            yield (f"excerpt {n} has {version} lines {span[0]} to {span[1]} of {e.path}, and not all of them are among "
                   "the lines you were given.")


_NOT_CODE = re.compile(r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|/\*.*?(?:\*/|\Z)|//[^\n]*', re.S)
_NAME = re.compile(r"[A-Za-z_]\w*")


def _names(shown: list[Row], scene: Scene, files: Files) -> set[str]:
    """The names in the code shown. The files are read whole, as a comment may begin above the lines shown."""
    out: set[str] = set()
    for version, side in (("old", files.old), ("new", files.new)):
        code = {path: _NOT_CODE.sub(lambda m: re.sub(r"[^\n]", " ", m[0]), "\n".join(side.get(path, []))).split("\n")
                for path in {e.path for e in scene.code}}
        for r in shown:
            if n := getattr(r, version):
                out.update(_NAME.findall(code[scene.code[r.excerpt].path][n - 1]))
    return out


# ------------------------------------------------------------------ the whole scene
def problems(scene: Scene, files: Files) -> list[str]:
    """What is wrong with a scene, [] when nothing is: "Before, step 3: …", "Now: …" or "The scene: …"."""
    shown = rows(scene, files)
    names = _names(shown, scene, files)
    out = [f"The scene: {p}" for p in _whole(scene, files, shown)]
    for title, act in (("Before", scene.before), ("Now", scene.now)):
        if act:
            out += [f"{title}{f', step {n}' if n else ''}: {p}" for n, p in _ActCheck(scene, act, files, names).found()]
    return out


def _whole(scene: Scene, files: Files, shown: list[Row]) -> Iterator[str]:
    for n, e in enumerate(scene.code):
        yield from _not_given(n, e, files)
    if len(shown) > LINES:
        yield f"it shows {len(shown)} lines of code. At most {LINES} fit."
    if scene.before is None and any(r.new is None for r in shown):
        yield "Before is missing, though the code shown has removed lines."
    listed = {(v.actor, v.name) for act in (scene.before, scene.now) if act for s in act.steps for v in s.values}
    if len(listed) > VALUES:
        yield f"it lists {len(listed)} values, counting each actor's and those of both acts. At most {VALUES} fit."
    if not CONFIRM[0] <= len(scene.confirm) <= CONFIRM[1]:
        yield f"it has {len(scene.confirm)} sentences to confirm. It needs {CONFIRM[0]} to {CONFIRM[1]}."
    for i in _twice(s.id for s in scene.layout.slots):
        yield f'two slots have the id "{i}".'
    if scene.layout.kind == "places":
        for s in scene.layout.slots:
            if not (0 <= s.col < COLUMNS and 0 <= s.row < ROWS):
                yield f'the place "{s.id}" is off the board: col is 0 to {COLUMNS - 1} and row 0 to {ROWS - 1}.'


def _twice(ids: Iterable[str]) -> list[str]:
    return [i for i, n in Counter(ids).items() if n > 1]


# ------------------------------------------------------------------ one act
def _is_slot(at: str, layout: Layout) -> bool:
    if at == "panel":
        return bool(layout.panel)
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

    def __init__(self, scene: Scene, act: Act, files: Files, names: set[str]) -> None:
        self.scene, self.act, self.names = scene, act, names
        self.version = "old" if act is scene.before else "new"
        self.lines = files.old if act is scene.before else files.new
        self.things = {t.id: t for t in act.things}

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
        for n, s in enumerate(act.steps, 1):
            yield from ((n, p) for p in self._step(s, bool(actors)))
        yield from self._at_rest()
        yield from self._against_the_lines(bool(actors))

    def _thing(self, t: Thing) -> Iterator[str]:
        for end in t.ends or ():
            if end not in self.things or self.things[end].kind == "link":
                yield f'the link "{t.id}" ends at "{end}", which is no box, dot, bar or label of this act.'
        if t.kind != "link" and not _is_slot(t.at, self.scene.layout):
            yield f'"{t.id}" is at "{t.at}", which is no slot. Use {_slots(self.scene.layout)}.'
        yield from self._label(t.kind, t.label)

    @staticmethod
    def _label(kind: str, label: str) -> Iterator[str]:
        if len(label) > LABEL.get(kind, len(label)):
            yield f'the label "{label}" has {len(label)} characters. At most {LABEL[kind]} fit on a {kind}.'

    def _step(self, s: Step, has_actors: bool) -> Iterator[str]:
        late = s.takes + _ABOUT
        if "creator" in (s.source, *(v.source for v in s.values)):
            yield 'only the creator\'s own words have the source "creator". Use code, field or illustration.'
        for thing in dict.fromkeys([*(m.thing for m in s.moves), *(r.thing for r in s.runs if r.thing)]):
            if thing not in self.things:
                yield f'there is no thing "{thing}" in this act.'
        for m in s.moves:
            if m.after + m.takes > late:
                yield (f'a move of "{m.thing}" ends {m.after + m.takes:g} seconds into the step, '
                       f"which takes {s.takes:g}.")
            if m.do == "go" and not _is_slot(m.to, self.scene.layout):
                yield f'"{m.thing}" goes to "{m.to}", which is no slot. Use {_slots(self.scene.layout)}.'
            if m.do == "label" and m.thing in self.things:
                yield from self._label(self.things[m.thing].kind, m.to)
        for r in s.runs:
            if r.after > late:
                yield f"a run starts {r.after:g} seconds into the step, which takes {s.takes:g}."
            if has_actors and not r.actor:
                yield "a run names no actor, though others in this act do."
            yield from self._run(r)
        if s.source == "code" and all(r.line is None for r in s.runs):
            yield "its source is code, but no line runs in it."
        for v in s.values:
            if v.after > late:
                yield f'the value "{v.name}" starts {v.after:g} seconds into the step, which takes {s.takes:g}.'
            if v.code and v.code not in self.names:
                yield f'"{v.code}" isn\'t a name in the code shown.'
            if v.source == "code" and not v.code:
                yield f'the value "{v.name}" comes from the code, but has no code name.'

    def _run(self, r: Run) -> Iterator[str]:
        if r.line is None:
            return
        if not 0 <= r.excerpt < len(self.scene.code):
            yield f"there is no excerpt {r.excerpt}. They are numbered from 0."
            return
        span = getattr(self.scene.code[r.excerpt], self.version)
        if not span:
            yield f"line {r.line} isn't among the {self.version} lines of excerpt {r.excerpt}: it has none."
        elif not span[0] <= r.line <= span[1]:
            yield f"line {r.line} isn't among the {self.version} lines of excerpt {r.excerpt}, {span[0]} to {span[1]}."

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
            if t.kind != "link" and t.at != "panel":
                slots.setdefault(t.at, []).append(t)
        for at, here in slots.items():
            solid = [t.id for t in here if t.kind in ("box", "dot")]
            if self.scene.layout.kind in ("graph", "grid") and len(solid) > 1:
                both = " and ".join(f'"{i}"' for i in solid)
                all_ = "both" if len(solid) == 2 else "all"
                yield (at, *solid), f'{both} are {all_} at "{at}" at the end. One cell holds one.'
            if self.scene.layout.kind == "places" and len(here) > IN_ONE_PLACE:
                yield (at,), f'{len(here)} things rest at "{at}" at the end. At most {IN_ONE_PLACE} fit.'

    def _against_the_lines(self, has_actors: bool) -> Iterator[tuple[int, str]]:
        """Each value whose running line sets that name to another number or string."""
        starts, t = [], 0.0
        for s in self.act.steps:
            starts.append(t)
            t += s.takes
        runs = [(a + r.after, r) for a, s in zip(starts, self.act.steps, strict=True) for r in s.runs]
        runs.sort(key=lambda x: x[0])
        for n, (a, s) in enumerate(zip(starts, self.act.steps, strict=True), 1):
            for v in s.values:
                own = [r for at, r in runs if at <= a + v.after + _ABOUT and r.actor == (v.actor if has_actors else "")]
                if not v.code or not own or own[-1].line is None or not 0 <= own[-1].excerpt < len(self.scene.code):
                    continue
                path, line = self.scene.code[own[-1].excerpt].path, own[-1].line
                literal = _assigned(path, "\n".join(self.lines.get(path, []))).get((line, v.code))
                if literal and not _says(v.value, literal):
                    of = f" of {v.actor}" if v.actor else ""
                    yield n, (f'the value "{v.name}"{of} is "{v.value}", but line {line}, which runs then, '
                              f"sets {v.code} to {literal}.")


# ------------------------------------------------------------------ a value against its line
_MAY_NOT_RUN = {"if_statement", "else_clause", "case_statement", "for_statement", "for_range_loop", "while_statement",
                "do_statement", "ERROR"}

_TARGET = {"assignment_expression": "left", "init_declarator": "declarator", "update_expression": "argument"}


@functools.lru_cache(maxsize=64)
def _assigned(path: str, text: str) -> dict[tuple[int, str], str]:
    """The number or string that a line surely leaves in a variable, by line and name, as written."""
    out: dict[tuple[int, str], str | None] = {}
    if not is_source(path):
        return {}
    todo = [_parser_for(path).parse(text.encode()).root_node]
    while todo:                                     # in the order of the text: a later assignment on a line wins
        node = todo.pop()
        todo.extend(reversed(node.children))
        target = _TARGET.get(node.type)
        name = _variable(node.child_by_field_name(target)) if target else ""
        if name:
            literal = _literal(node) if _surely_runs(node) else None
            out.update({(line + 1, name): literal for line in range(node.start_point[0], node.end_point[0] + 1)})
    return {k: v for k, v in out.items() if v}


def _variable(node: ts.Node | None) -> str:
    """The variable that is set; "" for a field, an element or what a pointer points to."""
    while node and node.type in ("pointer_declarator", "array_declarator"):
        node = node.child_by_field_name("declarator")
    return node.text.decode() if node and node.type == "identifier" else ""


def _literal(node: ts.Node) -> str | None:
    value = node.child_by_field_name("right" if node.type == "assignment_expression" else "value")
    operator = node.child_by_field_name("operator")
    if not value or operator and operator.type != "=":
        return None
    text = value.text.decode()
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
        before = up.prev_sibling
        if up.type in _MAY_NOT_RUN or before and before.type == "ERROR" and before.end_point[0] == row:
            return False
        up = up.parent
    return True


_SAID = re.compile(r"(?<!\w)-?(?:0[xX][0-9a-fA-F]+|\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][-+]?\d+)?)")


def _says(value: str, literal: str) -> bool:
    """Whether a value as shown ("8 slots") is the literal: its first number, or the string, quoted or not."""
    if literal.endswith('"'):
        return value in (literal, literal[literal.index('"') + 1:-1])
    said = _SAID.search(value)
    return bool(said) and _number(said[0].replace(",", "")) == _number(literal)


def _number(text: str) -> Decimal | None:
    """A C number, whichever way it is written; None for anything else."""
    t = text.replace("'", "").replace(" ", "").lower()
    sign, t = (-1, t[1:]) if t.startswith("-") else (1, t)
    try:
        if re.fullmatch(r"0(?:x[0-9a-f]+|b[01]+)[ulz]*", t):
            return Decimal(sign * int(t.rstrip("ulz"), 0))
        if re.fullmatch(r"0[0-7]+[ulz]*", t):
            return Decimal(sign * int(t.rstrip("ulz"), 8))
        return sign * Decimal(t.rstrip("ulzf")) if t[:1].isdigit() or t[:1] == "." else None
    except InvalidOperation:
        return None
