"""Background code (spec 2026-12-24-guided-read §5.3): code that the change leaves alone and its story runs through. An author's
statement of how the code behaves is held against it, so it comes from the whole code base: the functions that a person's text
names, then whatever writes, then whatever reads, a field or global that a changed line uses. Rules only, no AI.

The rules here are the same for a review, whose analysis knows which field is meant, and for a bare git clone, where only
names can be compared. `Lookup` is all they ask of either."""
from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass, field, replace
from typing import Literal, Protocol

from codetortoise import linediff
from codetortoise.board import _Ctx, is_test_path
from codetortoise.cparse import FuncDef, _declared, _txt, parse_source
from codetortoise.gates import Sources, _word
from codetortoise.guided.facts import HEAD, SMALL, ChapterFacts, _spans
from codetortoise.guided.lookup import Look
from codetortoise.guided.model import Snippet
from codetortoise.guided.source import _call_of, _Code, _declared_by, _within
from codetortoise.index.symbols import SymbolIndex
from codetortoise.reading import rel_path

NAMED = 10                            # functions shown because a text names them: a long message names about as many
ALIKE = 3                             # functions of one name; of more, nobody can tell which is meant
USED = 6                              # fields and globals looked for: a change rarely hangs on more
WRITES, READS = 5, 4                  # further functions shown for each of them. Who sets a value tells more than who reads it
NEAR = 6                              # lines kept each side of a use in a long function
MOST = 60                             # lines shown of one long function
ROWS = 320                            # and of all together: about a tenth of a prompt, so that the change stays its subject
WIDE = 8                              # files that name it: a name in more is followed only where it is likely the same thing
FILES = 60                            # files parsed for one name; a name in more is most often several things

How = Literal["writes", "may write", "reads"]
_ASIDE = re.compile(r"(?:^|/)(?:docs?|documentation|examples?|samples?|demos?)/", re.I)       # code that shows, not does
_ORDER: tuple[How, ...] = ("writes", "may write", "reads")
_PLURAL = {"writes": "write", "may write": "may write", "reads": "read"}


@dataclass(frozen=True)
class Used:
    """A field or global that a changed line uses."""
    name: str
    key: str = ""                     # what the analysis knows it by; "": only its name is known
    kind: Literal["field", "global"] = "field"
    records: frozenset[str] = frozenset()                  # the types whose field it is, as far as known


@dataclass(frozen=True)
class Hit:
    """A line that uses one."""
    path: str                         # as the lookup names files
    line: int
    how: How
    sure: bool = False                # the analysis says that it is the same one; else its name is the same
    record: str = ""                  # the type whose field it is there, where the text says so


class Lookup(Protocol):
    """Where background code is looked for. No file of tests comes from it."""
    src: Sources

    def code(self, path: str) -> _Code:
        """A file as it is after the change."""

    def used(self) -> list[Used]:
        """What the changed lines of the batch use, that which they write first."""

    def resolved(self, u: Used) -> tuple[list[Hit], set[tuple[str, int]]]:
        """The uses that the analysis is sure of, and every line where it knows what the name means."""

    def naming(self, u: Used) -> Collection[str]:
        """The files that may use it by its name."""

    def defining(self, name: str) -> Collection[str]:
        """The files that may define a function or macro of this name."""


# ------------------------------------------------------------------ one file
@dataclass(frozen=True)
class _Fn:
    """A function or a macro; `name` "": lines outside both."""
    path: str
    first: int
    last: int
    name: str


def functions(path: str, text: str) -> list[FuncDef]:
    """A file's functions. Behind a macro, one may be read with its type before its name: the type is dropped."""
    def last(name: str) -> str:
        return (name.split() or [""])[-1]
    return [replace(f, qualname=last(f.qualname), name=last(f.name)) for f in parse_source(path, text, "auto").functions]


_DEFINE = re.compile(r"[ \t]*#[ \t]*define[ \t]+(\w+)")


def _macros(code: _Code) -> list[_Fn]:
    out = []
    for n, row in enumerate(code.rows, 1):
        if m := _DEFINE.match(row):
            last = n
            while last < len(code.rows) and code.rows[last - 1].rstrip().endswith("\\"):
                last += 1
            out.append(_Fn(code.path, n, last, m[1]))
    return out


_WRITTEN = r"\s*(?:\[[^\]]*\]\s*)?(?:(?:[-+*/%&|^]|<<|>>)?=(?!=)|\+\+|--)"


def how_used(node, src: bytes, name: str) -> How | None:
    """What an expression does to the field or variable that `node` names; None where it is declared or called."""
    if node.type == "preproc_arg":                         # a macro's body isn't parsed
        body = _txt(src, node)
        word = rf"\b{re.escape(name)}\b"
        return "writes" if re.search(rf"{word}\)?{_WRITTEN}|(?:\+\+|--)[\w.>()*-]*{word}", body) else "reads"
    if (of := _declared_by(node)) is not None:
        outside = of.type == "init_declarator" and not _inside(of)
        return "writes" if outside else None               # `int limit = 64;`
    if _call_of(node) is not None:
        return None
    n, up = node, node.parent
    while up is not None:
        if up.type == "field_expression" and up.child_by_field_name("field").id != n.id and _call_of(
                up.child_by_field_name("field")) is not None:
            return "may write" if up.child_by_field_name("operator").type == "." else "reads"      # a method called on it
        if up.type == "field_designator":
            return "writes"
        if up.type == "init_declarator" and up.child_by_field_name("declarator").type == "reference_declarator" or \
                up.type == "pointer_expression" and up.child_by_field_name("operator").type == "&":
            return "may write"
        if up.type not in ("field_expression", "parenthesized_expression", "subscript_expression", "qualified_identifier") or \
                up.type == "subscript_expression" and up.child_by_field_name("argument").id != n.id:
            break
        n, up = up, up.parent
    if up is not None and (up.type == "update_expression" or up.type == "assignment_expression"
                           and up.child_by_field_name("left").id == n.id):
        return "writes"
    return "reads"


def _inside(node):
    """The function round a node."""
    while node is not None and node.type != "function_definition":
        node = node.parent
    return node


def _type_name(node, src: bytes) -> str:
    """The name of a plain type; "" for a template, `auto` and others whose fields the text doesn't tell."""
    if node is not None and node.type in ("struct_specifier", "union_specifier", "class_specifier"):
        node = node.child_by_field_name("name")
    if node is None or node.type not in ("type_identifier", "qualified_identifier"):
        return ""
    said = _txt(src, node).split("::")[-1].strip()
    return said if re.fullmatch(r"\w+", said) else ""


def declared_type(fn, name: str, src: bytes) -> str | None:
    """The type of a function's variable or parameter, "" when it can't be told; None when it has none of that name."""
    for d in _within(fn, {"declaration", "parameter_declaration", "optional_parameter_declaration", "for_range_loop"}):
        for of in d.children_by_field_name("declarator"):
            if (n := _declared(of)) is not None and _txt(src, n) == name:
                return _type_name(d.child_by_field_name("type"), src)
    return None


def record_of(node, src: bytes) -> str:
    """The type whose field `node` names, when it is read from a variable that the function itself declares."""
    up, fn = node.parent, _inside(node)
    if fn is None or up is None or up.type != "field_expression" or up.child_by_field_name("field").id != node.id:
        return ""
    of = up.child_by_field_name("argument")
    return declared_type(fn, _txt(src, of), src) or "" if of.type == "identifier" else ""


def _member(node) -> bool:
    """Whether a name is that of a field of the object before it."""
    up = node.parent
    return up is not None and (up.type == "field_designator" or up.type == "field_expression"
                               and up.child_by_field_name("field").id == node.id)


def hits_in(code: _Code, name: str) -> Iterator[Hit]:
    """The lines of a file that use a field, or a variable from outside the function, of this name; of several
    uses on a line, the one that says most."""
    for line, row in enumerate(code.rows, 1):
        if name not in row:
            continue
        found = [(how, n) for n in code.mentions(name, line) if (how := how_used(n, code.src, name)) is not None
                 and (_member(n) or (fn := _inside(n)) is None or declared_type(fn, name, code.src) is None)]
        if found:
            how, n = min(found, key=lambda f: _ORDER.index(f[0]))
            yield Hit(code.path, line, how, record=record_of(n, code.src))


def _aliases(code: _Code) -> Iterator[tuple[str, str]]:
    """The names that a `typedef` in a file makes for a type."""
    for d in _within(code.tree.root_node, {"type_definition"}):
        for of in d.children_by_field_name("declarator"):
            if (old := _type_name(d.child_by_field_name("type"), code.src)) and of.type == "type_identifier":
                yield old, _txt(code.src, of)


# ------------------------------------------------------------------ what people name
_NAMES = re.compile(r"(?P<name>[A-Za-z_]\w*(?:::~?\w+)*)(?P<call>\s?\()?")
_LIKE_CODE = re.compile(r"_|::|[a-z][A-Z]|[A-Z][a-z0-9]+[A-Z]")
_TICKED = re.compile(r"`([^`\n]*)`")


def names_in_text(text: str) -> list[str]:
    """The words of a person's text that may be a function's name, in their order: written as only code is, in backticks, or
    with a bracket right behind."""
    ticked = {m["name"] for t in _TICKED.findall(text) for m in _NAMES.finditer(t)}
    return list(dict.fromkeys(m["name"] for m in _NAMES.finditer(text)
                              if m["call"] == "(" or m["name"] in ticked or _LIKE_CODE.search(m["name"])))


# ------------------------------------------------------------------ the gathering
@dataclass
class _Shown:
    """A function to show, and what for."""
    fn: _Fn
    named: str = ""                   # by whom
    part: bool = False                # it changes, and the batch's own code shows only some of it
    uses: dict[tuple[str, How], list[Hit]] = field(default_factory=lambda: defaultdict(list))

    @property
    def lines(self) -> list[int]:
        """Of its uses, those that write first."""
        return list(dict.fromkeys(h.line for how in _ORDER for (_, is_), hits in self.uses.items() if is_ == how for h in hits))

    def label(self, cut: int) -> str:
        what = [self.named] if self.named else []
        for how in _ORDER:
            for by in (False, True):
                mine = [f"`{n}`" for (n, is_), hits in self.uses.items() if is_ == how and all(not h.sure for h in hits) == by]
                if mine:
                    what.append(f"{how} {', '.join(mine)}" + " (by name)" * by)
        if cut:
            what.append(f"{cut} more line{'s' * (cut > 1)} of it that use{'s' * (cut == 1)} this")
        name = f"more of {self.fn.name}, which changes" if self.part else self.fn.name
        return ", ".join([*([name] if name else []), "; ".join(what)])


class _Finder:
    def __init__(self, facts: ChapterFacts, look: Lookup):
        self.facts, self.look = facts, look
        self.held: dict[str, set[int]] = defaultdict(set)  # the new lines that `code` shows, and that stand round a place
        self.round: dict[str, set[int]] = defaultdict(set)
        for into, some in ((self.held, facts.code), (self.round, facts.around)):
            for s in some:
                if s.side == "after":
                    into[s.path].update(range(s.first, s.first + len(s.rows)))
        self.near = {s.path for s in facts.code}
        self.words = {w for c in facts.batch.cls for w in re.findall(r"\w+", c.author_text)}
        self.dirs = {p.rpartition("/")[0] for p in self.near}
        self.fns: dict[str, list[_Fn]] = {}
        self.found: dict[_Fn, _Shown] = {}                 # in the order they are shown
        self.left: list[str] = []
        self._naming: dict[Used, list[str]] = {}

    def in_file(self, path: str) -> list[_Fn]:
        if path not in self.fns:
            code = self.look.code(path)
            fns = functions(code.path, code.text)
            self.fns[path] = [*(_Fn(path, f.start_line, f.end_line, f.qualname) for f in fns), *_macros(code)]
        return self.fns[path]

    def holder(self, h: Hit) -> _Fn:
        """The innermost function or macro a line is in; the line alone when it is in none."""
        return min((f for f in self.in_file(h.path) if f.first <= h.line <= f.last), key=lambda f: f.last - f.first,
                   default=_Fn(h.path, h.line, h.line, ""))

    def naming(self, u: Used) -> list[str]:
        """The files that may use it, the nearest to the change first."""
        if u not in self._naming:
            self._naming[u] = sorted(self.look.naming(u), key=self.distance)
        return self._naming[u]

    def aside(self, path: str) -> bool:
        """Whether a file only shows or tells how the code is used; one beside the change is as good as any."""
        return self.distance(path)[0] == 2 and _ASIDE.search(self.look.code(path).rel) is not None

    def distance(self, path: str) -> tuple[int, str]:
        rel = self.look.code(path).rel
        return (0 if rel in self.near else 1 if rel.rpartition("/")[0] in self.dirs else 2), rel

    def hold(self, fn: _Fn) -> bool:
        """Whether `code` shows all of a function."""
        return self.held[self.look.code(fn.path).rel].issuperset(range(fn.first, fn.last + 1))

    def changes(self, fn: _Fn) -> bool:
        """Whether `code` shows a function as one that changes."""
        rel = self.look.code(fn.path).rel
        return any(
            s.path == rel and s.first <= fn.last and fn.first < s.first + len(s.rows)
            and fn.name.split("::")[-1] in {n.split("::")[-1].strip() for n in s.label.split(",")} for s in self.facts.code)

    # -------------------------------------------------------------- the functions a text names
    def named(self) -> list[_Shown]:
        texts = [(c.author_text, "named by the author") for c in self.facts.batch.cls]
        texts += [(self.facts.context, "named by the review's owner")]
        texts += [(f"{r.text}\n{r.quote}", "named in the reason given") for r in self.facts.why]
        out: dict[_Fn, _Shown] = {}
        for text, by in texts:
            for name in names_in_text(text):
                fns = self.defined(name)
                if len(fns) > ALIKE:
                    self.left.append(f"`{name}`, which names {len(fns)} functions")
                    continue
                for fn in fns:
                    if not self.hold(fn):
                        out.setdefault(fn, _Shown(fn, by, part=self.changes(fn)))
        self.left = list(dict.fromkeys(self.left))
        return list(out.values())

    def defined(self, name: str) -> list[_Fn]:
        """The functions, or else the macros, that a name can mean: of several, those in the changed files. One that the text
        gives a class has to be of that class, and a class's name alone doesn't mean its constructor."""
        last = name.split("::")[-1]
        all_ = [f for path in sorted(self.look.defining(last)) for f in self.in_file(path)
                if f"::{f.name}".endswith(f"::{name}") and ("::" in name or not f.name.endswith(f"{last}::{last}"))]
        return ([f for f in all_ if self.look.code(f.path).rel in self.near]
                or [f for f in all_ if not self.aside(f.path)] or all_)

    def rest(self, s: _Shown, used: set[str]) -> None:
        """In a named function that changes, finds the lines not shown yet that use what the change uses or the text speaks
        of. A plain word of the text counts as the name of a field only."""
        code = self.look.code(s.fn.path)
        said = {n.split("::")[-1] for c in self.facts.batch.cls for n in names_in_text(c.author_text)}
        for line in range(s.fn.first, s.fn.last + 1):
            if line in self.held[code.rel]:
                continue
            for name in dict.fromkeys(w for w in re.findall(r"\w+", code.rows[line - 1]) if w in self.words or w in used):
                nodes = code.mentions(name, line)
                if name not in used and name not in said and not any(map(_member, nodes)):
                    continue
                if hows := [how for n in nodes if (how := how_used(n, code.src, name)) is not None]:
                    s.uses[(name, min(hows, key=_ORDER.index))].append(Hit(s.fn.path, line, "reads"))

    # -------------------------------------------------------------- the places that use the same
    def hits(self, u: Used) -> list[Hit]:
        """Its uses that aren't shown yet, those surely or most likely of the same field first."""
        sure, known = self.look.resolved(u)
        paths = self.naming(u)
        if len(paths) > FILES:
            n = len(paths) - FILES
            self.left.append(f"{_many(n, 'more file')} that name{'s' * (n == 1)} a `{u.name}`")
        records, alias, by_name = set(u.records), [], []
        for path in paths[:FILES]:
            code = self.look.code(path)
            alias += _aliases(code)
            by_name += [h for h in hits_in(code, u.name) if (path, h.line) not in known]
        for _ in range(2):                                 # a name for a name
            records |= {n for pair in alias if records.intersection(pair) for n in pair}
        # in C, a variable of another type has another field; in C++ the type may be a base or a derived one
        other = [h for h in by_name if h.record and records and h.record not in records and h.path.endswith(".c")]
        if other:
            n = len({self.holder(h) for h in other})
            self.left.append(f"{_many(n, 'place')} that use{'s' * (n == 1)} a "
                             f"`{u.name}` of another type")
        likely = [h for h in by_name if h not in other]
        if len(paths) > WIDE:
            # the change's own folder tells nothing either when it is as crowded, as where a project has but one
            beside = sum(self.distance(p)[0] == 1 for p in paths) <= WIDE
            far = [h for h in likely if h.record not in records and self.distance(h.path)[0] > beside]
            likely = [h for h in likely if h not in far]
            if n := len({self.holder(h) for h in far}):
                self.left.append(f"{_many(n, 'place')} that use{'s' * (n == 1)} a `{u.name}`, a name in too many files to tell "
                                 "whose it is")
        ranked = sorted({(h.path, h.line): h for h in [*likely, *sure]}.values(), key=lambda h: (
            self.aside(h.path), not h.sure, h.record not in records, self.distance(h.path), h.line))
        return [h for h in ranked if not self.shown(h)]

    def shown(self, h: Hit) -> bool:
        rel = self.look.code(h.path).rel
        return h.line in self.held[rel] or h.how == "reads" and h.line in self.round[rel]

    def gather(self) -> list[_Shown]:
        named = self.named()
        by_fn = {s.fn: s for s in named}
        # what the author speaks of first, then what is named in fewer files: it is more surely the same
        uses = sorted(self.look.used(), key=lambda u: (u.name not in self.words, len(self.naming(u))))
        for s in named:
            if s.part:
                self.rest(s, {u.name for u in uses})
        if len(uses) > USED:
            self.left.append(f"what else uses {_many(len(uses) - USED, 'more field or global', 'more fields and globals')}")
        rest: dict[How, list[list[_Shown]]] = {how: [] for how in _ORDER}      # by field, its functions
        for u in uses[:USED]:
            apart: dict[_Fn, _Shown] = {}
            for h in self.hits(u):
                fn = self.holder(h)
                s = by_fn.get(fn) or apart.setdefault(fn, _Shown(fn))
                if not s.part:                             # `rest` has them
                    s.uses[(u.name, h.how)].append(h)
            for how in _ORDER:
                rest[how].append([s for s in apart.values() if min((h for _, h in s.uses), key=_ORDER.index) == how])
        for s in [s for s in named if s.part and not s.uses]:
            self.left.append(f"the rest of `{s.fn.name}`, which a text names")
            named.remove(s)
        named.sort(key=lambda s: (self.aside(s.fn.path), not s.uses))          # those that use the same field first of all
        if len(named) > NAMED:
            self.left.append(f"{_many(len(named) - NAMED, 'more function')} that a text names")
        for s in named[:NAMED]:
            self.found[s.fn] = s
        caps = (("writes", WRITES), ("may write", WRITES), ("reads", READS))
        for aside in (False, True):                        # code that only shows how it is used waits for all of the rest
            for how, most in caps:
                for k in range(most):                      # a place of each field in turn
                    for of in rest[how]:
                        if k < len(of) and self.aside(of[k].fn.path) == aside:
                            self.add(of[k])
        for how, most in caps:
            for u, of in zip(uses, rest[how], strict=False):
                if more := len(of[most:]):
                    self.left.append(f"{_many(more, 'more place')} that {how if more == 1 else _PLURAL[how]} `{u.name}`")
        return list(self.found.values())

    def add(self, s: _Shown) -> None:
        """A function may use several of the fields: it is shown once."""
        mine = self.found.setdefault(s.fn, s)
        if mine is not s:
            for of, hits in s.uses.items():
                mine.uses[of] += hits

    # -------------------------------------------------------------- their lines
    def lines(self, s: _Shown, words: set[str]) -> tuple[set[int], int]:
        """Which lines are shown of a function, and how many of those that use something aren't. `words`: what else its lines
        may name to be worth showing."""
        a, b, count = s.fn.first, s.fn.last, len(self.look.code(s.fn.path).rows)
        if not s.fn.name:
            return set(range(max(1, a - NEAR // 2), min(count, b + NEAR // 2) + 1)), 0
        if b - a < SMALL and not s.part:
            return set(range(a, b + 1)), 0
        rows = self.look.code(s.fn.path).rows
        keep = set(range(a, min(a + HEAD, b + 1)))
        about = s.lines
        others = words - {s.fn.name.split("::")[-1]} if s.named else set()
        more = [n for n in range(a + 1, b + 1) if n not in about and others.intersection(re.findall(r"\w+", rows[n - 1]))]
        if s.part:                                         # what of it the batch's own code shows isn't shown again
            held = self.held[self.look.code(s.fn.path).rel]
            keep, more = keep - held, []
        else:
            held = set()
        for n in [*about, *more]:
            new = keep | set(range(max(a, n - NEAR), min(b, n + NEAR) + 1)) - held
            if len(new) <= MOST:
                keep = new
        if not about and not more:
            keep = set(range(a, a + SMALL))
        return keep, sum(n not in keep for n in about)

    def snippets(self) -> list[Snippet]:
        """In the order found, as many as fit. Those of one function share an id."""
        shown = self.gather()
        said = {s.fn.name.split("::")[-1] for s in shown if s.named} | {n for s in shown for n, _ in s.uses} | {
            n.split("::")[-1].strip() for c in self.facts.code for n in c.label.split(",")}
        said.discard("")
        out: list[Snippet] = []
        room, n, gone = ROWS, 0, 0
        for s in shown:
            keep, cut = self.lines(s, said)
            if len(keep) > room:
                gone += 1
                continue
            room -= len(keep)
            n += 1
            code = self.look.code(s.fn.path)
            changed = {k for *_, j1, j2 in (op for op in linediff.opcodes(self.look.src.text(s.fn.path, "before"), code.text)
                                            if op[0] != "equal") for k in range(j1 + 1, j2 + 1)}
            for a, b in _spans(keep):
                rows = code.rows[a - 1:b]
                out.append(Snippet(id=f"H{n}", path=code.rel, side="after", first=a, rows=rows, cls=[None] * len(rows),
                                   others=[k for k in range(a, b + 1) if k in changed], label=s.label(cut)))
        if gone:
            self.left.append(f"{_many(gone, 'more function')} behind the change")
        self.left.sort(key=lambda t: not re.match(r"\d+ more places? that (?:may )?write", t))          # it tells the most
        return out


def _many(n: int, noun: str, nouns: str = "") -> str:
    return f"{n} {noun if n == 1 else nouns or noun + 's'}"


def with_background(facts: ChapterFacts, look: Lookup) -> ChapterFacts:
    """The facts with the code behind the change, H1… Unchanged code given twice is given as H alone, unless a place needs it."""
    f = _Finder(facts, look)
    behind = f.snippets()
    held: dict[str, set[int]] = defaultdict(set)
    for s in behind:
        held[s.path].update(range(s.first, s.first + len(s.rows)))
    around = [s for s in facts.around if facts.place(s.id) is not None
              or not held[s.path].issuperset(range(s.first, s.first + len(s.rows)))]
    texts = dict(facts.texts)
    for path in {fn.path: None for fn in f.found}:
        code = look.code(path)
        if code.rel in held and code.rel not in texts:
            texts[code.rel] = (linediff.lines(look.src.text(path, "before")), code.rows)
    return facts.model_copy(update={"behind": behind, "behind_left": f.left, "around": around, "texts": texts})


# ------------------------------------------------------------------ a review's own analysis
class Analysed:
    """`Lookup` for a stored review: its parsed facts tell which field is meant, and the symbol index knows the files nobody
    parsed, by name. `changed`: the lines of the batch, by (workspace-relative path, side)."""

    def __init__(self, x: _Ctx, look: Look, index: SymbolIndex | None, files: Collection[str],
                 changed: dict[tuple[str, str], set[int]]):
        self.x, self.look, self.index, self.files, self.changed = x, look, index, files, changed
        self.src = look.src

    def code(self, path: str) -> _Code:
        return self.look.code(path)

    def ours(self, paths: Iterable[str]) -> list[str]:
        """Those outside tests that can still be read."""
        return [p for p in dict.fromkeys(paths) if not is_test_path(rel_path(self.x, p)) and self.src.text(p)]

    def used(self) -> list[Used]:
        x, out = self.x, {}
        for side, fields, facts in (("after", x.fields_after, x.c.after), ("before", x.fields_before, x.c.before)):
            def mine(a, side=side) -> bool:
                return a.line in self.changed.get((rel_path(x, a.file), side), ())
            for a in filter(mine, fields):
                u = Used(a.field_name, "" if a.confidence == "heuristic" or a.field.startswith("name:") else a.field,
                         records=frozenset(re.findall(r"^(?:.*\W)?(\w+)$", a.record)))
                out.setdefault(u, []).append(a.mode)
            for g in filter(mine, (g for fx in facts for g in fx.globals)):
                out.setdefault(Used(g.var_name, g.var, "global"), []).append(g.mode)
        known = {u.name for u in out if u.key}
        return sorted((u for u in out if u.key or u.name not in known), key=lambda u: "write" not in out[u])

    def resolved(self, u: Used) -> tuple[list[Hit], set[tuple[str, int]]]:
        if not u.key:                                      # not known which one is meant: any of its name may be
            return [], set()
        if u.kind == "global":
            every = [g for fx in self.x.c.after for g in fx.globals if g.var_name == u.name]
            same = [g for g in every if g.var == u.key]
        else:
            every = [a for a in self.look.accesses[1].get(u.name, ()) if a.confidence != "heuristic"]
            same = [a for a in every if a.field == u.key]
            # C gives one key to the fields of two files' own structs of one name: the declaration tells them apart
            at = {(a.record_file, a.decl_line) for a in same if a.line in self.changed.get((rel_path(self.x, a.file), "after"), ())}
            same = [a for a in same if not at or (a.record_file, a.decl_line) in at]
        ours = set(self.ours(a.file for a in same))
        by_line: dict[tuple[str, int], Hit] = {}
        for a in same:
            how: How = {"write": "writes", "may_write": "may write", "read": "reads"}[a.mode]
            old = by_line.get((a.file, a.line))
            if a.file in ours and (old is None or _ORDER.index(how) < _ORDER.index(old.how)):
                by_line[(a.file, a.line)] = Hit(a.file, a.line, how, sure=True)
        return list(by_line.values()), {(a.file, a.line) for a in every}

    def naming(self, u: Used) -> Collection[str]:
        if u.kind == "global" and u.key and not u.key.startswith("c:@"):       # a static one
            return ()
        if u.kind == "field" and self.index is not None:
            return self.ours(r.path for r in self.index.member_refs(u.name))
        word = _word(u.name)
        return [p for p in self.ours(self.files)
                if u.name in (text := self.src.text(p)) and word.search(text.encode("utf-8", "replace"))]

    def defining(self, name: str) -> Collection[str]:
        found = [f.file for f in self.x.fa.values() if f.name == name]
        found += [d.path for d in self.index.defs(name)] if self.index is not None else []
        if not found:
            define = re.compile(rf"^[ \t]*#[ \t]*define[ \t]+{re.escape(name)}\b", re.M)
            found = [p for p in self.files if name in (text := self.src.text(p)) and define.search(text)]
        return self.ours(found)
