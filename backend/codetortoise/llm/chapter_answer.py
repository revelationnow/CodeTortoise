"""The checks on a chapter a model wrote (spec 2026-12-24-guided-read §5.3, §5.4, §7). Each part of the answer stands or
falls alone. What the model leaves out is added by rules: every open check, every place, and what isn't known. The rules
on what a text may say (`Checker`) hold for the read's opening too."""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterator
from dataclasses import dataclass, field, replace
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, Field, WithJsonSchema

from codetortoise.guided.answers import asks_for
from codetortoise.guided.facts import ChapterFacts, function_of, known_of
from codetortoise.guided.gaps import gaps
from codetortoise.guided.model import (
    ASKED,
    KIND_TOLD,
    Also,
    Ask,
    Chapter,
    ClReasons,
    Connection,
    Dispute,
    More,
    Point,
    Said,
    Topic,
    point_key,
)
from codetortoise.guided.places import Cause, Place
from codetortoise.llm.chapter_prompt import Asked, check_ids, flat, label_of
from codetortoise.llm.chapter_words import (
    READ,
    READ_NOT_TESTS,
    RULES,
    Claim,
    check_slip,
    claims,
    code_in,
    complaint,
    denies,
    every_time,
    gap_slip,
    handled,
    held,
    in_code_read,
    is_named,
    lines_named,
    mask,
    names_in,
    numbers,
    numbers_shown,
    our_limit,
    sentences,
    speaks_of_handling,
    tells_past,
    ties,
)
from codetortoise.llm.style import LONG_SENTENCE, check_style, internal_words, is_about_prompt
from codetortoise.llm.texts import first_words
from codetortoise.reading import Check

MAX_CONNECTIONS = 4
MAX_DISPUTES = 2
RESTS = "This rests partly on what the change's author says."
MAX_POINTS = 3                        # by the model; those on missing reasons come on top
MAX_TO_CHECK = 2
MAX_UNKNOWN = 2
TITLE, TEXT = 60, 220                 # characters of a title, and of each text under it: a slide has room for no more
QUOTED = 120                          # characters of an author's words in a question
TOLD = 2                              # sentences of each text under a title
SOLUTION_WORDS = 25                   # in a sentence of the solution
KINDS = ("fix", "new", "changed", "cleanup")
POINTS = ("fix", "check", "note")     # what a model may call a point
SENTENCES = {"connection": 3, "dispute": 2, "to_check": 2, "unknown": 2, "headline": 1, "system": 2, "pass": 1}
VERDICTS = ("copes", "ignores", "side_effect", "unclear")
QUOTED_WORDS = 3                      # a quotation of this many words has to be one
_LITERAL = re.compile(r"""[-+]?\d|["']""")

MAY_LOSE = ("issue", "solution", "connection")          # texts that may be cut short: they still tell something
ALONE = ("kind", "issue", "solution", "headline")       # an answer has one of each
TopicSlot = Literal["issue", "solution"]
Slot = Literal["kind", "issue", "solution", "point", "connection", "dispute", "to_check", "unknown", "headline", "system", "pass",
               "title", "ask"]        # the last two are looked at by themselves, and belong to an issue, a solution or a point


# ------------------------------------------------------------------ the answer
def _ids(v: Any) -> list[str]:
    return [i.strip() for i in (v if isinstance(v, list) else [v]) if isinstance(i, str) and i.strip()]


def statements(v: Any) -> list:
    """The objects of a list in an answer; one object alone counts as a list of it."""
    return [i for i in v if isinstance(i, dict)] if isinstance(v, list) else [v] if isinstance(v, dict) else []


def yes_or_no(v: Any) -> bool | None:
    """None, which is no verdict, for anything but a clear one."""
    return {"true": True, "false": False}.get(v.strip().lower()) if isinstance(v, str) else v if isinstance(v, bool) else None


def by_id(says: str) -> Callable[[Any], list]:
    """The entries of a list, or of an object that has them, or what they say, under their ids."""
    def read(v: Any) -> list:
        if isinstance(v, dict) and says not in v:
            v = [(e if isinstance(e, dict) else {says: e}) | {"id": i} for i, e in v.items()]
        return statements(v)
    return read


Text = Annotated[str, BeforeValidator(lambda v: " ".join(v.split()) if isinstance(v, str) else "")]
Ids = Annotated[list[str], BeforeValidator(_ids), WithJsonSchema({"type": "array", "items": {"type": "string"}})]


class _Said(BaseModel):               # a wrong type in any of these costs that value, not the answer
    text: Text = ""
    cites: Ids = Field(default_factory=list)

    @property
    def key(self) -> tuple:
        """What makes an entry of another answer this one again."""
        return (self.text,)

    def rows(self) -> list[str]:
        """Its sentences."""
        return sentences(self.text)

    def kept(self, n: int) -> _Said:
        """With its first `n` sentences alone."""
        return self.model_copy(update={"text": " ".join(self.rows()[:n])})

    def each(self, change: Callable[[str], str]) -> _Said:
        return self.model_copy(update={"text": change(self.text)})


Statement = _Said                     # for other modules: the model is given the class's own name, in the schema


class _Connection(Statement):
    cause: Text = ""
    place: Text = ""
    verdict: Annotated[Text, WithJsonSchema({"type": "string", "enum": list(VERDICTS)})] = ""
    checks: Ids = Field(default_factory=list)

    @property
    def key(self) -> tuple:
        return self.cause, self.place


class _Dispute(Statement):
    quote: Text = ""

    @property
    def key(self) -> tuple:
        return (self.quote,)


class _Topic(BaseModel):              # used as a `Statement` is, which has one text
    title: Text = ""
    what: Text = ""
    hit: Text = ""
    cites: Ids = Field(default_factory=list)

    @property
    def text(self) -> str:
        """What it says under its title."""
        return f"{self.what} {self.hit}".strip()

    @property
    def key(self) -> tuple:
        return (self.text,)

    def rows(self) -> list[str]:
        return [*sentences(self.what), *sentences(self.hit)]

    def kept(self, n: int) -> _Topic:
        what, hit = sentences(self.what), sentences(self.hit)
        return self.model_copy(update={"what": " ".join(what[:n]), "hit": " ".join(hit[:max(0, n - len(what))])})

    def each(self, change: Callable[[str], str]) -> _Topic:
        return self.model_copy(update={k: change(getattr(self, k)) for k in ("title", "what", "hit")})


class _Point(_Topic):
    kind: Annotated[Text, WithJsonSchema({"type": "string", "enum": list(POINTS)})] = ""
    ask: Text = ""
    checks: Ids = Field(default_factory=list)
    places: Ids = Field(default_factory=list)

    @property
    def key(self) -> tuple:
        """Two harms may rest on one check: then the code tells them apart."""
        return (*sorted(set(self.checks)), "", *sorted({*self.cites, *self.places})) if self.checks else super().key

    def each(self, change: Callable[[str], str]) -> _Point:
        return super().each(change).model_copy(update={"ask": change(self.ask)})


def statement(v: Any) -> Any:
    """An object of an answer; a bare text counts as one without cites."""
    return v if isinstance(v, dict | Statement) else {"text": v} if isinstance(v, str) else None


def _topic(v: Any) -> Any:
    """A bare text counts as one without title and cites."""
    return v if isinstance(v, dict | _Topic) else {"what": v} if isinstance(v, str) else None


class Answer(BaseModel):
    kind: Annotated[Text, WithJsonSchema({"type": "string", "enum": list(KINDS)})] = ""
    issue: Annotated[_Topic | None, BeforeValidator(_topic)] = None
    solution: Annotated[_Topic | None, BeforeValidator(_topic)] = None
    points: Annotated[list[_Point], BeforeValidator(statements)] = Field(default_factory=list)
    connections: Annotated[list[_Connection], BeforeValidator(statements)] = Field(default_factory=list)
    disputes: Annotated[list[_Dispute], BeforeValidator(statements)] = Field(default_factory=list)
    to_check: Annotated[list[Statement], BeforeValidator(statements)] = Field(default_factory=list)
    unknown: Annotated[list[Statement], BeforeValidator(statements)] = Field(default_factory=list)


@dataclass
class Problem:
    """Something wrong with one part of an answer. One of style, an uncovered absolute word, a claim told as a fact or a
    title that can't stand (which code can mend) never costs the part."""
    part: str                         # "solution", "connection 2"
    reason: str
    style: bool = False
    absolute: bool = False
    theirs: bool = False              # it tells a person's claim as a fact, which code can mend too
    title: bool = False               # its title can't stand: the text under it gives another
    length: bool = False              # of style, and only that a sentence is long: no reason to ask again (R38)
    too_wide: int | None = None       # the sentence whose claim about all code the listed places or facts go against

    @property
    def costs(self) -> bool:
        """Whether it can cost the part."""
        return not (self.style or self.absolute or self.theirs or self.title)


@dataclass
class Piece:
    """One part of an answer with what is wrong with it."""
    slot: Slot
    name: str                         # as `Problem.part`
    said: Statement | _Topic | None       # None: it is missing
    problems: list[Problem] = field(default_factory=list)
    uncovered: dict[int, str] = field(default_factory=dict)         # sentence with an absolute word nothing covers -> its limit
    limits: dict[int, list[int]] = field(default_factory=dict)      # sentence -> where "outside tests" goes in it
    proven: bool = True               # a connection's verdict follows from the listed facts alone, whatever its text says
    theirs: bool = False              # code says at its end that it rests on a person's words (ruling R7 of task 2b)
    cut: str = ""                     # which of its sentences were taken out, and why
    title: str = ""                   # as the reader sees it; "": the text under it has to give one
    ask: str = ""                     # a point's question, as the reader sees it
    shares: bool = False              # another point of its answer rests on the same checks

    @property
    def rank(self) -> int:
        """0: right; 1: a slip of style; 2: something else that code can mend; 3: it can't be kept."""
        return max((3 if p.costs else 1 if p.style else 2 for p in self.problems), default=0)

    @property
    def tells(self) -> bool:
        """Whether it gives the reader something. What kind of change it is says nothing by itself."""
        return self.rank < 3 and self.slot != "kind"

    @property
    def same(self) -> tuple:
        """What makes a part of another answer this one again."""
        return (self.slot, *(self.said.key if self.said is not None else ("",)))

    @property
    def why(self) -> str:
        """What keeps it out of the read."""
        return f"{self.name}: " + "; ".join(q.reason for q in self.problems if q.costs)

    @property
    def text(self) -> str:
        """Its text as the reader sees it: the sentences with an absolute word nothing covers are limited to the code
        that was read, and what is said of all code leaves tests out, as the facts and the listed places do (R47). One that
        still tells a person's claim as a fact ends on whose it is."""
        whose = f" {RESTS}" if self.theirs else ""
        return (" ".join(self.rows()) if self.uncovered or self.limits else self.said.text) + whose

    def rows(self) -> list[str]:
        """Its sentences as the reader sees them."""
        out = []
        for i, s in enumerate(self.said.rows()):
            for at in sorted(self.limits.get(i, ()), reverse=True):
                s = f"{s[:at]} outside tests{s[at:]}"
            out.append(in_code_read(s, self.uncovered[i]) if i in self.uncovered else s)
        return out

    def told(self) -> tuple[str, str]:
        """What stands under its title."""
        rows, n = self.rows(), len(sentences(self.said.what))
        return laid_out(rows[:n], rows[n:], self.theirs)

    def answers(self, other: Piece) -> bool:
        """Whether this is another wording of a part: the same effect and place, the same checks, else the same facts."""
        if self.slot != other.slot or self.said is None or other.said is None:
            return self.slot == other.slot
        if self.slot in ALONE or self.same == other.same:
            return True
        if self.slot == "point" and self.said.checks and not other.shares and set(self.said.checks) == set(other.said.checks):
            return True
        return all(s.key == (s.text,) for s in (self.said, other.said)) and set(self.said.cites) == set(other.said.cites)


def laid_out(what: list[str], hit: list[str], theirs: bool) -> tuple[str, str]:
    """The two texts under a title, each within its limits. That it rests on a person's words (`theirs`) stands at the end of the
    one with room for that, else in place of the last sentence."""
    both = [what, hit]
    at = next((k for k in (1, 0) if both[k] and fits([*both[k], RESTS])), int(bool(both[1]))) if theirs else None
    return _fitted(what, RESTS if at == 0 else ""), _fitted(hit, RESTS if at == 1 else "")


def said_in(topic: Topic | None) -> list[str]:
    """The title and the sentences of an issue or a solution."""
    return [topic.title, *(s for s in (*sentences(topic.what), *sentences(topic.hit)) if s != RESTS)] if topic is not None else []


def fits(rows: list[str]) -> bool:
    return len(rows) <= TOLD and len(" ".join(rows)) <= TEXT


def _fitted(rows: list[str], end: str = "") -> str:
    """The first sentences that fit, and `end`. One alone that is too long is cut at a word, unless code has limited what it
    claims: without the limit it would claim too much, so it goes."""
    tail = [end] if end else []
    while rows and not fits([*rows, *tail]):
        if len(rows) == 1:
            limited = READ in rows[0] or READ_NOT_TESTS in rows[0]
            rows = [] if limited else [first_words(rows[0], TEXT - len(" ".join(["", *tail])))]
            break
        rows = rows[:-1]
    return " ".join([*rows, *tail])


# ------------------------------------------------------------------ what was shown
_CODE = re.compile(r"`[^`]*`")
_LEX = re.compile(r"\w+|[^\w\s]")
_QUOTE = re.compile(r'"[^"]*"|“[^”]*”')
# words only code has: uart_send, Uart::errors, HalReset, halReset, Uart.reset
_JOINED = re.compile(r"\w*[^\W_]_\w+|\w+(?:(?:::|->)\w+)+|\b[a-z]+[A-Z]\w*|\b(?:[A-Z][a-z0-9]+){2,}\b"
                     r"|\b[^\W\d]\w+(?:\.[^\W\d]\w+)+")
# NAME=1, NAME 1, -DNAME=1
_SETTING = re.compile(r"(?:-D ?)?(?P<name>[^\W\d]\w*)(?:(?P<sign> ?= ?| )(?P<value>-?\w+(?:\.\w+)?|\"[^\"]*\"))?")
_VALUE_ENDS = r"""(?=[ \t]*(?:$|[,;)}\]"'`]|//|/\*|\\\s*$|\.(?:\s|$)))"""
_NO_MORE = r"(?=\s)(?![ \t]+(?!//|/\*)[-+*/%<>=&|^?])"      # a space, and no operator that goes on with the value
_LISTED_ID = re.compile(r"[A-Z]\d+")                    # only one the prompt lists counts as ours
_ASIDE = re.compile(r"\s*[(\[]((?:[A-Z]\d+)(?:(?:,| and|, and|;)\s*[A-Z]\d+)*)[)\]]")
_CL = re.compile(r"\bCLs?\s*#?(\d+)", re.I)


def _lexed(text: str) -> str:
    """Its words and signs, each between separators, so that a run of whole ones can be looked for."""
    return "".join("\0" + "\0".join(_LEX.findall(row)) + "\0" for row in text.splitlines()) or "\0"


class Shown:
    """What the prompt showed, ready to look names up in."""

    def __init__(self, asked: Asked):
        self.asked = asked
        self.code = _lexed(asked.shown)
        self.words = "\0" + "\0".join(w.casefold() for w in re.findall(r"\w+", asked.own)) + "\0"
        self.tokens = set(re.findall(r"\w+", asked.shown))
        self.own = set(re.findall(r"\w+", asked.own))
        self.numbers = numbers_shown(asked.shown)

    def has(self, code: str) -> bool:
        def there(seq: list[str]) -> bool:
            return "\0" + "\0".join(seq) + "\0" in self.code
        seq, m = _LEX.findall(code), _SETTING.fullmatch(code.strip())
        whole = m is not None and "=" in (m["sign"] or "")               # `LIMIT=1` isn't shown by "LIMIT = 1.5"
        if not seq or not whole and there(seq):
            return True
        return m is not None and (self.set_to(m["name"], m["value"]) if m["value"] else there(["-", f"D{m['name']}"]))

    def set_to(self, name: str, value: str) -> bool:
        """Whether a line shown gives a name this very value, whichever way it writes them."""
        n, v = re.escape(name), re.escape(value)
        if value.lstrip("-")[:1].isdigit():                # 64u is 64, but 0x1f isn't 0x1
            v += "[uUlL]*" if "x" in value.lower() else "[uUlLfF]*"
        return re.search(rf"#\s*define\s+{n}\s+{v}{_VALUE_ENDS}|(?<!\w)-D{n}={v}(?=\s)"
                         rf"|(?:(?<!\w)|(?<!\w)-D){n}(?:={v}(?:{_NO_MORE}|{_VALUE_ENDS})|\s*=\s*{v}{_VALUE_ENDS})"
                         rf"|\bset\s*\(\s*{n}\s+{v}(?=[\s)])", self.asked.shown, re.M) is not None

    def unseen(self, text: str) -> list[str]:
        """The names, expressions and quotations that weren't shown. Whole words count: `send` isn't shown by `uart_send`."""
        out = [f"`{code}`" for code in code_in(text) if not self.has(code)]
        rest = _CODE.sub(" ", text)
        for m in _QUOTE.finditer(rest):
            seq = [w.casefold() for w in re.findall(r"\w+", m.group())]
            if len(seq) >= QUOTED_WORDS and "\0" + "\0".join(seq) + "\0" not in self.words:
                out.append(m.group())
        out += [name for name in _JOINED.findall(rest) if not self.has(name)]
        return list(dict.fromkeys([*out, *(f"CL {n}" for n in _CL.findall(rest) if n not in self.tokens)]))

    def uncounted(self, text: str) -> list[str]:
        """The numerals that weren't shown and are no plain count of the listed places (R26, R29). A line number has to be
        one of a line shown."""
        most = max(1, sum(i[0] == "L" for i in self.asked.ids))
        rest, lines = lines_named(_CL.sub(" ", _CODE.sub(" ", text)))
        return list(dict.fromkeys([*(f"line {n}" for n in sorted(lines - self.asked.lines)),
                                   *(said for said, n in numbers(rest)
                                     if n not in self.numbers and not (0 <= n <= most and n == int(n)))]))

    def internal(self, text: str) -> list[str]:
        """The words only we use: those of `internal_words`, and every id the prompt lists."""
        ids = [i for i in _LISTED_ID.findall(" ".join(re.findall(r"\w+", text))) if i in self.asked.ids and i not in self.own]
        return list(dict.fromkeys([*internal_words(text, self.asked.own), *ids]))

    def plain(self, text: str) -> str:
        """The text without ids given in brackets, "(E2, A1)": they say what it rests on, which `cites` holds."""
        def drop(m: re.Match) -> str:
            ids = _LISTED_ID.findall(m.group(1))
            return "" if all(i in self.asked.ids and i not in self.own for i in ids) else m.group()
        return _ASIDE.sub(drop, text)


# ------------------------------------------------------------------ one part
@dataclass
class _Found:
    """A claim a sentence makes about all code, and what the facts say of it."""
    claim: Claim
    does: list[bool | None] | None    # of what is done with a result: whether each listed caller does it. None: about other things
    covered: bool                     # a cited fact is about that very thing


class Checker:
    """Holds each part of an answer against the facts and against what the prompt showed."""

    def __init__(self, facts: ChapterFacts, asked: Asked):
        self.facts, self.asked, self.shown = facts, asked, Shown(asked)
        self.keys = {i: k for i, k in check_ids(facts).items() if i in asked.ids}
        self.called = {c.node for c in facts.causes} | {q.about for q in facts.places if q.kind == "call"}
        self.functions = {c.node for c in facts.causes if c.kind != "declaration"}
        self.reasons = {f"R{i}": r for i, r in enumerate(facts.why, 1) if f"R{i}" in asked.ids}
        # what shows the code as it was: old lines, those that a changed function had already, and what it returned
        had = {(s.path, s.label) for s in facts.code if s.side == "before"}
        self.old = asked.ids & {*(s.id for s in facts.code if s.side == "before" or (s.path, s.label) not in had
                                  and len({*s.changed, *s.others}) < len(s.rows)),
                                *(a.id for a in facts.covered if a.kind == "returns")}

    def pieces(self, out: Answer) -> list[Piece]:
        found = [Piece("kind", "kind", Statement(text=out.kind))]
        for slot in ("issue", "solution"):
            said = getattr(out, slot)
            said = said if said is not None and said.text else None
            if said is None and slot == "issue" and (out.kind == "cleanup" or not self.old and not self.reasons):
                continue                                   # there may be nothing to tell, or nothing that bears it out
            found.append(Piece(slot, slot, said))
        for slot, items in (("point", out.points), ("connection", out.connections), ("dispute", out.disputes),
                            ("to_check", out.to_check), ("unknown", out.unknown)):
            found += [Piece(slot, f"{slot} {i}", said) for i, said in enumerate(items, 1)]
        rests = Counter(frozenset(p.said.checks) for p in found if p.slot == "point")
        seen: set[tuple] = set()
        for p in found:
            p.shares = p.slot == "point" and rests[frozenset(p.said.checks)] > 1
            if p.said is not None:
                p.said = p.said.each(self.shown.plain)
            self.check(p)
            if p.slot == "connection" and p.rank < 3:
                if p.same in seen:
                    self.wrong(p, "joins the same effect and place as another connection")
                seen.add(p.same)
            if p.slot == "dispute" and p.rank < 3:
                if p.same in seen:
                    self.wrong(p, "quotes the same words as another dispute")
                seen.add(p.same)
        return found

    @staticmethod
    def wrong(p: Piece, reason: str, **kind) -> None:
        p.problems.append(Problem(p.name, reason, **kind))

    def check(self, p: Piece) -> None:
        said = p.said
        if p.slot == "kind":
            if said.text not in KINDS:
                self.wrong(p, f"has to be one of {', '.join(KINDS)}")
            return
        if said is None and p.slot == "issue":
            self.wrong(p, 'is missing, it has no text. Only a "cleanup" whose old code did nothing wrong can go without. For '
                          '"changed", tell neutrally what the old code did, and leave "hit" empty')
            return
        if said is None or not (said.what if isinstance(said, _Topic) else said.text):
            self.wrong(p, "it has no text")
            return
        cited = [*said.cites, *getattr(said, "checks", ()), *getattr(said, "places", ())]
        for i in dict.fromkeys(i for i in cited if i not in self.asked.ids):
            self.wrong(p, f'cites {flat(i, 40)}, which is not listed')
        if any(i not in self.keys for i in getattr(said, "checks", ()) if i in self.asked.ids):
            self.wrong(p, 'names something other than a K id in "checks"')
        if not isinstance(said, _Connection) and not cited:
            self.wrong(p, "cites nothing")
        if p.slot == "issue" and said.cites and not (self.old | self.reasons.keys()) & set(said.cites):
            self.wrong(p, "cites neither old code nor a reason (R), so nothing shows that it was so")
        elif p.slot == "solution" and said.cites and all(i[0] in "KDR" for i in said.cites):
            self.wrong(p, "cites only open checks and people's words, which prove nothing")
        elif p.slot in ("issue", "solution", "point", "connection") and not as_theirs(said.text) and any(
                i[0] == "D" or i in self.reasons and self.reasons[i].source != "code" for i in said.cites):
            p.theirs = True
            self.wrong(p, 'rests on what a person says (D, R) and tells it as a fact: write "The author says …", or, when the code '
                          "shows it, cite the code alone", theirs=True)
        if slip := gap_slip(said.text) if p.slot == "unknown" else check_slip(said.text) if p.slot == "to_check" else "":
            self.wrong(p, slip)
        if isinstance(said, _Dispute):
            self.dispute(p, said)
        if p.slot in ("issue", "solution", "point", "connection"):
            self.complaint(p, said, said.text)
        if isinstance(said, _Topic):
            self.topic(p, said)
        if isinstance(said, _Point):
            self.point(p, said)
        cause = self.connection(p, said) if isinstance(said, _Connection) else None
        self.prose(p, cause)

    def complaint(self, p: Piece, said: Statement | _Topic, text: str, title: bool = False) -> bool:
        """That somebody complained or asked is told only when a cited reason tells of that, or as what the author says in a
        cited text that does. Whether `text`, one of the entry's, tells it without."""
        who = complaint(text)
        given = any(r.names_who or r.kind == "noticed" or complaint(r.text) or complaint(r.quote)
                    for i, r in self.reasons.items() if i in said.cites)
        if not who or given or as_theirs(said.text) and any(complaint(self.asked.people.get(i, "")) for i in said.cites):
            return False
        self.wrong(p, f'says "{who}", but it cites no reason (R) that tells of that', title=title)
        return True

    def topic(self, p: Piece, said: _Topic) -> None:
        """Its title, by itself, and the lengths of what stands under it."""
        for name in ("what", "hit"):
            text = getattr(said, name)
            if len(sentences(text)) > TOLD:
                self.wrong(p, f'has more than {TOLD} sentences in "{name}"', style=True)
            if len(text) > TEXT:
                self.wrong(p, f'has {len(text)} characters in "{name}": {TEXT} characters is the most', style=True)
        if p.slot == "issue" and not tells_past(said.what):
            self.wrong(p, "tells of the present: tell what the old code did, in the past tense", style=True)
        alone = self.alone("title", said.title, said.cites) if said.title else None
        if alone is None:
            self.wrong(p, "has no title", title=True)
            return
        for q in alone.problems:
            self.wrong(p, f"in its title: {q.reason}", style=q.style, title=not q.style)
        unfounded = self.complaint(p, said, said.title, title=True)
        p.title = "" if unfounded or alone.rank > 1 else alone.text          # it has no room for the limit a wide claim needs
        if len(said.title) > TITLE:
            self.wrong(p, f"has a title of {len(said.title)} characters: {TITLE} characters is the most", style=True)

    def point(self, p: Piece, said: _Point) -> None:
        if said.kind not in POINTS:
            self.wrong(p, f'has the kind "{flat(said.kind, 40)}"; it has to be one of {", ".join(POINTS)}')
        if any(i[0] != "L" for i in said.places if i in self.asked.ids):
            self.wrong(p, 'names something other than an L id in "places"')
        if (cited := [*said.cites, *said.checks, *said.places]) and all(i[0] not in "CEHL" for i in cited):
            self.wrong(p, "cites no code (C, E, H or L) that shows it")
        rows = sentences(said.ask)
        if (rows or said.kind != "note") and (len(rows) != 1 or "?" not in mask(said.ask)):
            self.wrong(p, 'has to ask 1 question in "ask", and nothing else', style=True)
        if rows:
            alone = self.alone("ask", said.ask, said.cites)
            p.problems += [replace(q, part=p.name, reason=f"in its question: {q.reason}", too_wide=None) for q in alone.problems]
            p.ask = _fitted([s for s in alone.rows() if "?" in mask(s)][:1])
            self.complaint(p, said, said.ask)

    def alone(self, slot: Slot, text: str, cites: list[str]) -> Piece:
        """A title or a question, looked at by itself: it claims nothing for the text beside it."""
        p = Piece(slot, slot, Statement(text=text, cites=cites))
        self.prose(p)
        return p

    def dispute(self, p: Piece, said: _Dispute) -> None:
        """The quoted words are the author's, and a cited line of code names something they or the sentence speak of."""
        quote = _spaced(said.quote).strip("\"“”")
        bare = _spaced(quote.replace("`", ""))
        if not bare or not any(bare in _spaced(c.author_text.replace("`", "")) for c in self.facts.batch.cls):
            self.wrong(p, 'has a "quote" that isn\'t in an author\'s description in those words')
        elif len(re.findall(r"\w+", quote)) < QUOTED_WORDS:
            self.wrong(p, 'has a "quote" too short to say anything')
        p.said = said.model_copy(update={"quote": quote})
        cited = {w for s in (*self.facts.code, *self.facts.around, *self.facts.behind) if s.id in said.cites for row in s.rows
                 for w in re.findall(r"\w+", row)}
        if not cited:
            self.wrong(p, "cites no code (C, H or L) that shows it")
        elif not cited & (_code_names(quote) | _code_names(said.text)):
            self.wrong(p, "cites code that names nothing the quote or the sentence speaks of")

    def prose(self, p: Piece, cause: Cause | None = None) -> None:
        """What holds for any text a reader sees: its words, its style, and what each sentence claims."""
        self.words(p, p.said)
        for i, s in enumerate(p.said.rows()):
            self.unknown_result(p, s)
            self.values(p, s, cause)
            if cause is not None and (cause.when or cause.conditional) and (
                    word := every_time(s, cause.id in self.facts.place(p.said.place).unreachable)):
                self.wrong(p, f'says "{word}", but {cause.id} only happens under a condition')
            if p.slot != "ask" or not s.rstrip("\"')]”’").endswith("?"):       # a question claims nothing
                s = held(s) if p.slot == "to_check" else s
                self.known_result(p, s)
                self.claimed(p, i, s, cause)

    def words(self, p: Piece, said: Statement | _Topic) -> None:
        text = said.text
        if text.count("`") % 2:
            self.wrong(p, "has a backtick without its pair")
        if unseen := self.shown.unseen(text):
            self.wrong(p, f"names {', '.join(unseen[:5])}, which the facts don't show in those words")
        if hidden := self.shown.internal(text):
            for slip in (False, True):
                if mine := [f'"{w}"' for w in hidden if is_about_prompt(w) == slip]:
                    self.wrong(p, "uses " + ", ".join(mine) + (", which the reader has never seen: speak of the code shown here"
                                                               if slip else ", which the reader doesn't know"), style=slip)
        if made_up := self.shown.uncounted(text):
            self.wrong(p, f"says {', '.join(made_up[:5])}, a number the facts don't show")
        for slip in check_style(text, "explanation"):
            self.wrong(p, slip, style=True, length=slip == LONG_SENTENCE)
        if p.slot in SENTENCES and len(sentences(text)) > SENTENCES[p.slot]:
            self.wrong(p, f"has more than {SENTENCES[p.slot]} sentences", style=True)
        if p.slot == "solution" and any(len(mask(s).split()) > SOLUTION_WORDS for s in said.rows()):
            self.wrong(p, f"has a sentence of more than {SOLUTION_WORDS} words: tell one fact in each", style=True, length=True)

    def connection(self, p: Piece, said: _Connection) -> Cause | None:
        """Its cause, when it joins two listed facts that belong together; its verdict is held against what is known."""
        cause, place = self.facts.cause(said.cause), self.facts.place(said.place)
        if cause is None or place is None or not {said.cause, said.place} <= self.asked.ids:
            self.wrong(p, f'joins {flat(said.cause, 40) or "nothing"} to {flat(said.place, 40) or "nothing"}, but '
                          '"cause" has to be a listed E id and "place" a listed L id')
            return None
        if not self.facts.joins(cause, place):
            self.wrong(p, f"{said.cause} is not an effect of what {said.place} uses, or can't reach it that way")
            return None
        wrong = self.verdict(said.verdict, cause, place)
        p.proven = said.verdict == "ignores" or said.verdict == "copes" and cause.id in place.unreachable
        if wrong:
            self.wrong(p, wrong)
        elif not_known(cause, place):
            p.said = said.model_copy(update={"text": f"`{place.label}` calls `{self.facts.names[place.about]}` here, but how "
                                                     "it handles the result isn't known."})
        return cause

    def verdict(self, verdict: str, cause: Cause, place: Place) -> str:
        """What is wrong with a verdict, by what is known of the place; "" when nothing is."""
        ruled = cause.id in place.unreachable
        result = cause.kind in ("returns", "body") or cause.id in self.facts.new_type       # it changes what comes back (R30)
        carries = cause.kind == "returns" and bool(_returned(cause.at.text)) or \
            cause.id in self.facts.new_type and not _VOID.search(cause.at.text)              # its result can tell of it (R52)
        drops = place.handling == "ignored" and carries
        if verdict not in VERDICTS:
            return f'has the verdict "{flat(verdict, 40)}"; it has to be one of {", ".join(VERDICTS)}'
        if ruled and verdict in ("side_effect", "unclear"):
            return f"the arguments at {place.id} rule out {cause.id}, so it can't happen there"
        if not_known(cause, place) and verdict != "unclear":
            return f'how {place.id} handles the result is unknown, so the verdict can only be "unclear"'
        if verdict == "ignores" and not drops:
            return f'"ignores" is for a thrown away result that could tell of the effect; at {place.id} the result is ' \
                   f'"{place.handling}" and {cause.id} ' + ("changes it" if carries else "is not known to change it")
        if verdict == "copes" and drops:
            return f'the result at {place.id} is ignored, so the verdict is "ignores", also when its arguments rule the effect out'
        if verdict == "copes" and not ruled and (cause.kind == "writes" or result and place.handling == "unknown"):
            return f"nothing listed shows that {place.id} copes with {cause.id}"
        return ""

    # -------------------------------------------------------------- one sentence
    def ids_named(self, sentence: str) -> dict[str, list[str]]:
        """The names a sentence gives -> the listed functions and fields each can mean."""
        return {n: [i for i, full in self.facts.names.items() if is_named(n, full)] for n in names_in(sentence)}

    def unknown_result(self, p: Piece, s: str) -> None:
        """How a place handles a result that is unknown can't be told, by whatever part speaks of the place."""
        if RULES["unsure"].search(mask(s)):
            return
        named = names_in(s)
        for q in self.facts.places:
            here = isinstance(p.said, _Connection) and p.said.place == q.id
            if q.handling == "unknown" and q.kind != "use" and (here or any(is_named(n, q.label) for n in named)) and \
                    speaks_of_handling(s):
                self.wrong(p, f"says how the result is handled in `{q.label}`, which is unknown")
                return

    def known_result(self, p: Piece, s: str) -> None:
        """A caller's own handling is known: a sentence that says the opposite of it is wrong. Not asked of a function whose
        calls are handled differently, or of one this review changes when the sentence is about before."""
        calls: dict[str, list[Place]] = defaultdict(list)
        for q in self.facts.places:
            if q.kind == "call":
                calls[q.label].append(q)
        for label, mine in calls.items():
            if len({q.handling.split()[0] for q in mine}) > 1 or p.slot == "issue" and mine[0].changed:
                continue
            here = isinstance(p.said, _Connection) and any(p.said.place == q.id for q in mine)
            values = [_returned(c.at.text) for c in self.facts.causes if c.kind == "returns" and c.node in {q.about for q in mine}]
            if any(denies(s, label, q.handling, self.facts.names[q.about], values, here) for q in mine):
                self.wrong(p, f'says the opposite of what `{label}` does with the result, which is "{mine[0].handling}"')

    def values(self, p: Piece, s: str, cause: Cause | None) -> None:
        """What a sentence says of returned values: one that may be old isn't new, and a new one was not returned before."""
        returns = [c for c in self.facts.causes if c.kind == "returns" and c.id in self.asked.ids and _returned(c.at.text)]
        bare = mask(s)
        if not returns:
            return
        ids = {i for hits in self.ids_named(s).values() for i in hits}
        given = {_returned(c) for c in code_in(s)}
        said = [c for c in returns if _returned(c.at.text) in given or
                re.search(rf"(?<![\w.-]){re.escape(_returned(c.at.text))}(?![\w.])", _CODE.sub(" ", s))]
        if RULES["new"].search(bare):
            about = said or [c for c in returns if c.node in ids] or [c for c in returns if c is cause or c.id in p.said.cites] \
                or returns
            if not any(c.new_value for c in about):
                self.wrong(p, f"calls the value of `{flat(about[0].at.text, 80)}` new, but it may have been returned before")
        if RULES["past"].search(bare) and (p.slot == "issue" or RULES["before"].search(bare)) and \
                not RULES["negative"].search(bare) and (new := [c for c in said if c.new_value]):
            self.wrong(p, f"says that the value of `{flat(new[0].at.text, 80)}` was returned before this change; it never was")

    def claimed(self, p: Piece, i: int, s: str, cause: Cause | None) -> None:
        """What a sentence claims about all code has to agree with the listed places. It also needs a cited fact about that very
        thing, or words that limit it to what is listed or to the code this review has read (R31)."""
        ids = self.ids_named(s)
        fns = {j for hits in ids.values() for j in hits if j in self.called}
        at = [q for q in self.facts.places if q.kind == "call" and q.about in
              (fns or ({cause.node} if cause is not None else {c.node for c in self.facts.causes}))]
        fn_names = {n for n, hits in ids.items() if fns.intersection(hits)}
        found = []
        for c in claims(s):
            does = handled(c, [q.handling for q in at], fn_names) if at else None
            if wrong := self.contradicted(c, does, s, ids, at if fns else []):
                self.wrong(p, f'says "{c.word}"{", " if wrong.startswith("but") else " "}{wrong}', too_wide=i)
                return
            found.append(_Found(c, does, self.covered(p.said.cites, c, does is not None, ids, s)))
        self.limited(p, i, s, found)

    def limited(self, p: Piece, i: int, s: str, found: list[_Found]) -> None:
        """What a sentence whose claims agree with the listed places still needs: "outside tests" where it says more than is
        known, and a limit to the code that was read where no cited fact covers a claim."""
        bare, ours = mask(s), our_limit(s)
        by_words = RULES["limited"].search(bare) is not None                # our own, or the code shown, which is what it is
        wide = [f for f in found if not f.claim.not_tests and (ours is not None or not by_words)]
        nowhere = [f for f in wide if f.claim.at is None]
        if any(f.covered for f in nowhere) and ours is None:
            self.wrong(p, f'says "{nowhere[0].claim.word}" of tests too, which the facts leave out', too_wide=i)
            return
        if at := {f.claim.at for f in wide} if not nowhere else {ours} - {None}:
            p.limits[i] = sorted(at)
        if by_words:
            return
        word = next((f.claim.word for f in found if not f.covered), "")
        never = any(f.covered and f.claim.word.lower().startswith("never") for f in found) and \
            len(RULES["ever"].findall(bare)) == 1          # "`tx` is never read", which a fact covers
        if not word and not never and not self.local(p, s):
            word = RULES["ever"].search(bare).group()
        if word:
            p.uncovered[i] = READ_NOT_TESTS if nowhere else READ
            self.wrong(p, f'says "{word}" without citing an A fact about that very thing', absolute=True)

    def contradicted(self, c: Claim, does: list[bool | None] | None, s: str, ids: dict[str, list[str]],
                     called: list[Place]) -> str:
        """How a claim goes against what is listed; "" when it doesn't. `does`: whether each listed caller does what it says."""
        said = RULES["not tests"].sub(" ", mask(s))
        if c.kind != "ever" and RULES["tests"].search(RULES["tests may"].sub(" ", said) if c.not_tests else said):
            return "of tests too, which the facts leave out"
        if does is not None:
            fits = {"every": all(does), "none": not any(does), "one": sum(map(bool, does)) == 1}[c.kind]
            return "" if fits and None not in does else \
                "about what is done with the result, but the listed places don't bear it out"
        if c.kind != "none" or c.excepts or c.others:
            return ""
        reads = [q for q in self.facts.places if q.kind == "reads" and any(q.about in hits for hits in ids.values())]
        one = {"call": called, "read": reads}.get(c.verb.lower()[:4], [])
        if c.about:                                        # "nobody else reads `errors`, and nobody reads `tx`" is about each alone
            one = [q for q in one if any(q.about in ids.get(n, ()) for n in c.about)]
        one = [q for q in one if not any(is_named(n, q.label) for n in c.left_out)]
        return f"but {one[0].id} is one" if one else ""

    def local(self, p: Piece, s: str) -> bool:
        """Whether "always" and "never", if a sentence has them, are about one function whose whole code is shown, or about
        a call whose literal argument is shown: such a claim stands without a fact (R25)."""
        m = RULES["ever"].search(mask(s))
        if m is None:
            return True
        place = self.facts.place(p.said.place) if isinstance(p.said, _Connection) else None
        by = re.match(r" \w+ by (`[^`]*`)", s[m.end():])   # "was never written by `f`" is about f
        before = re.sub(r", (?:as|like) [^,]*,", " ", s[:m.start()])     # an example is not what it is about
        for name in names_in(by.group(1) if by else before):             # else the first function or field before the word
            if place is not None and is_named(name, place.label):
                return any(_LITERAL.match(a) for a in place.args) or any(is_named(name, w) for w in self.asked.whole)
            hits = [i for i, full in self.facts.names.items() if is_named(name, full)]
            if any(is_named(name, w) for w in self.asked.whole):
                return True
            if hits or any(is_named(name, q.label) for q in self.facts.places):
                return False
        return True

    def covered(self, cites: list[str], c: Claim, does: bool, ids: dict[str, list[str]], s: str) -> bool:
        """Whether the cited facts cover a claim: a callers fact who calls its function, and what those callers do with the
        result once the listed ones agree; a reads fact that nobody reads its field, one fact for each name."""
        cited = [a for a in self.asked.covered if a.id in cites]

        def by(name: str, want: str) -> bool:
            return len(ids[name]) <= 1 and any(a.kind == want and any(is_named(name, f) for f in a.names) for a in cited)
        if c.excepts or c.left_out:
            return False
        fns = [n for n in ids if any(i in self.called for i in ids[n]) or by(n, "callers")]
        rest = [n for n in ids if n not in fns]
        if does:
            changed = {k.node for k in self.facts.causes if k.node in self.functions}
            alone = not fns and len(changed) == 1 and any(a.kind == "callers" and a.about in changed for a in cited)
            return alone or bool(fns) and all(by(n, "callers") for n in fns)
        verb = c.verb.lower()[:4]
        if verb == "call":
            return c.kind == "none" and bool(fns) and not rest and all(by(n, "callers") for n in fns)
        return verb == "read" and c.kind == "none" and bool(rest) and all(by(n, "reads") for n in rest)


def not_known(cause: Cause, place: Place) -> bool:
    """Whether what a place does with a changed result can't be told at all (R28)."""
    return cause.kind == "returns" and place.kind == "call" and place.handling == "unknown" and cause.id not in place.unreachable


_VOID = re.compile(r"\bvoid(?:\s+\w+)*?\s+[\w:~]+\s*\(")            # `void f(`, not `void *f(`


# "The author says it keeps the tag", "The commit message doesn't only claim …", "By the description, …"
_WHO = r"(?:authors?|creators?|owners?|messages?|changelists?|descriptions?|comments?|CLs?\s*#?\d+)"
_SAYS = (r"(?:sa(?:ys?|id)|claim(?:s|ed)?|writes?|wrote|explain(?:s|ed)?|describe[sd]?|states?|stated"
         r"|(?:g(?:ives?|ave)|call(?:s|ed)?)(?!\s+xx))(?!\s+(?:nothing|no\b))")  # not "calls `reply`": code is blanked out as "xx…"
_AS_THEIRS = re.compile(rf"\b(?:{_WHO}(?:\s+in\s+the\s+(?:change|code))?(?:\s+(?:also|then|only|itself|even|further))?\s+{_SAYS}"
                        rf"|according\s+to\b|by\s+(?:the|its)\s+(?:\w+\s+)?(?:description|message))\b", re.I)


def as_theirs(text: str) -> bool:
    """Whether a text says of a claim in it that a person makes it."""
    return _AS_THEIRS.search(mask(text)) is not None


def _code_names(text: str) -> set[str]:
    """The names in a text that are written as only code is."""
    return {w for c in (*code_in(text), *_JOINED.findall(_CODE.sub(" ", text)), *re.findall(r"\w+(?=\()", text))
            for w in re.findall(r"[^\W\d]\w*", c)}


def _spaced(text: str) -> str:
    return " ".join(text.split())


def _returned(code: str) -> str:
    """What a `return` gives back."""
    return re.sub(r"^return\b\s*|\s*;$", "", " ".join(code.split()))


def read(out: Answer, facts: ChapterFacts, asked: Asked) -> list[Piece]:
    """The parts of an answer, each checked on its own."""
    return Checker(facts, asked).pieces(out)


def cut(p: Piece) -> Piece | None:
    """The last resort for a text that can't be kept only because its last sentence claims too much about all code: the text
    without it, and without a question then left last (R50). None when anything else is wrong, when the sentence may limit or
    lean on what stands before it, when nothing is left, and for a connection whose verdict may have rested on it."""
    faults = [q for q in p.problems if q.costs]
    if not faults or p.slot not in MAY_LOSE or not p.proven or any(q.too_wide is None for q in faults):
        return None
    rows = p.said.rows()
    n = len(rows) - 1
    if any(q.too_wide != n for q in faults) or ties(rows[n]):
        return None
    while n and rows[n - 1].rstrip("\"')]”’").endswith("?"):
        n -= 1
    if not n:
        return None
    why = "; ".join(q.reason for q in faults)
    return replace(p, said=p.said.kept(n), problems=[],
                   uncovered={i: t for i, t in p.uncovered.items() if i < n}, limits={i: t for i, t in p.limits.items() if i < n},
                   cut=f"{p.name}, {len(rows) - n} of {len(rows)} sentences cut: {why}")


# ------------------------------------------------------------------ the chapter
def _explains(k: Check, cause: Cause, place: Place, via: Place | None) -> bool:
    """Whether an open check is about what a connection joins. One that isn't stays listed on its own, so that a
    connection can't hide it."""
    return k.key in (*place.checks, *(via.checks if via is not None else ())) or \
        k.node is not None and k.node == place.node and k.related in (None, cause.node) or \
        k.node is not None and k.node == k.related == cause.node


def _more(facts: ChapterFacts, opened: list[Connection]) -> Iterator[More]:
    shown = {c.place for c in opened}
    like = {p.shape for p in facts.places if p.id in shown}
    by: dict[str, list[str]] = defaultdict(list)
    for p in facts.places:
        if p.id not in shown:
            by[p.shape].append(p.id)
    for shape in sorted(by, key=lambda s: s in like):
        yield More(places=by[shape], differs=shape not in like)


def _under(p: Piece, ch: Chapter, batch: str) -> tuple[str, str, str]:
    """A topic's or a point's title and texts, within their limits. What that leaves out is told to whoever works on the read.
    Without a title of its own it gets the first sentence that a cut leaves true, else the title of its batch, `batch`."""
    what, hit = p.told()
    ask = getattr(p.said, "ask", "")
    if any(s not in f"{what} {hit}" for s in p.rows()) or len(p.title) > TITLE or ask[:-1] not in p.ask:
        ch.dropped.append(f"{p.name}: too long, so the end of a text or a title is cut")
    rows = [s.removesuffix(".") for s in (*sentences(what), *sentences(hit)) if s != RESTS]
    fit = next((s for s in rows if len(s) <= TITLE or READ not in s and READ_NOT_TESTS not in s), batch)
    return first_words(p.title or fit, TITLE), what, hit


def contradicted(d: Dispute, facts: ChapterFacts) -> Point:
    """What the creator is asked about a message that the code contradicts."""
    bare = _spaced(d.quote.replace("`", ""))
    cl = next((c.cl for c in facts.batch.cls if bare in _spaced(c.author_text.replace("`", ""))), None)
    return Point(key="", kind="reason", title="The code doesn't do what the message says", what=_fitted(sentences(d.text)),
                 ask=f"Is “{first_words(d.quote, QUOTED)}” still right?", cites=d.cites, cl=cl)


def answered_reasons(facts: ChapterFacts, found: list[ClReasons], given: Collection[tuple[int, str]]) -> list[Point]:
    """What the creator would be asked on why the batch was made, had they not answered these: the changelist and the kind of each.
    `found`: the reasons without their answers."""
    before = facts.model_copy(update={"why": [r for r in facts.why if r.source != "creator"], "gaps": gaps(facts.batch, found)})
    return [p for p in missing_reasons(before, []) if (p.cl, asks_for(p)) in given]


def missing_reasons(facts: ChapterFacts, disputes: list[Dispute]) -> Iterator[Point]:
    """What the creator is asked for the reason's sake: about each message that the code contradicts, and what the descriptions
    leave unsaid. Of a changelist that nobody worded a question for and no reason is given for, code asks, unless its
    changes explain themselves."""
    yield from (contradicted(d, facts) for d in disputes)
    for g in facts.gaps:
        given = any(g.cl in (None, r.cl) and not r.about and (r.kind == "trigger" if r.source == "creator" else
                                                              r.source == "description" and r.kind != "noticed") for r in facts.why)
        asks = list(zip(g.questions, g.cls, strict=True))
        if not given and not g.plain:
            asks += [(Ask(text=ASKED, about="trigger"), cl) for cl in g.of or [g.cl][:not asks] if cl not in g.cls]
        for q, cl in asks:
            whose, about = f"CL {cl}, missing" if len(facts.batch.cls) > 1 and cl else "Missing", KIND_TOLD[q.about]
            yield Point(key="", kind="reason", title=f"{whose}: {about[0].lower()}{about[1:]}", ask=q.text, cl=cl,
                        what=g.text or "The description doesn't answer this.")


def assemble(pieces: list[Piece], facts: ChapterFacts, asked: Asked) -> Chapter:
    """The chapter of an answer's valid parts, and everything it leaves out."""
    keys = check_ids(facts)
    ch = Chapter(batch=facts.batch.id, why=facts.why, rewritten=facts.rewritten, left_out=asked.left_out, causes=facts.causes,
                 places=facts.places, snippets=[*facts.code, *facts.around])
    for p in pieces:
        if p.rank == 3:
            ch.dropped.append(p.why)
            if p.slot in ("issue", "solution") and p.said is not None:
                ch.lost.append(p.slot)
            continue
        if p.slot == "kind":
            ch.kind = p.said.text
            continue
        s, text, cites = p.said, p.text, list(dict.fromkeys(p.said.cites))
        if p.slot == "point" and len(ch.points) == MAX_POINTS:
            ch.dropped.append(f"{p.name}: past the first {MAX_POINTS}")
            continue
        title, what, hit = _under(p, ch, facts.batch.title) if isinstance(s, _Topic) else ("", "", "")
        if isinstance(s, _Topic) and not what:             # its one sentence has no room for the limit it needs
            ch.lost += [p.slot] * (p.slot != "point")
            continue
        if p.slot in ("issue", "solution"):
            setattr(ch, p.slot, Topic(title=title, what=what, hit=hit, cites=cites))
            ch.lost += [p.slot] * bool(p.cut)
        elif p.slot == "point":
            ch.points.append(Point(key="", kind=s.kind, title=title, what=what, hit=hit, ask=p.ask, cites=cites,
                                   checks=[keys[i].key for i in dict.fromkeys(s.checks)], places=list(dict.fromkeys(s.places))))
        elif p.slot == "connection":
            if len(ch.connections) == MAX_CONNECTIONS:
                ch.dropped.append(f"{p.name}: past the first {MAX_CONNECTIONS}")
                continue
            cause, place = facts.cause(s.cause), facts.place(s.place)
            named = [keys[i] for i in dict.fromkeys(s.checks)]
            ch.connections.append(Connection(
                cause=s.cause, place=s.place, verdict=s.verdict, text=text, cites=cites, cut=bool(p.cut),
                checks=[k.key for k in named if _explains(k, cause, place, facts.place(place.via))]))
        elif p.slot == "dispute":
            if len(ch.disputes) == MAX_DISPUTES:
                ch.dropped.append(f"{p.name}: past the first {MAX_DISPUTES}")
                continue
            ch.disputes.append(Dispute(quote=s.quote, text=text, cites=cites))
        else:
            told, most = (ch.to_check, MAX_TO_CHECK) if p.slot == "to_check" else (ch.unknown, MAX_UNKNOWN)
            if len(told) == most:
                ch.dropped.append(f"{p.name}: past the first {most}")
                continue
            told.append(Said(text=text, cites=cites))
        if p.cut:
            ch.dropped.append(p.cut)
    ch.points += missing_reasons(facts, ch.disputes)
    ch.unknown += [Said(text=k.text, checks=[k.key]) for k in facts.unknown if k.kind != "untested"]
    ch.untested = [Also(check=k.key, kind=k.kind, text=function_of(k), path=k.path, line=k.line) for k in facts.unknown
                   if k.kind == "untested"]
    ch.more = list(_more(facts, ch.connections))
    settle(ch, facts)
    return ch


def settle(ch: Chapter, facts: ChapterFacts) -> None:
    """What follows from the texts and points that a chapter has, so also once some are taken out: whether it explains anything,
    the code behind the change that is cited, the points' keys and what code knows of them, and the open checks that nothing
    names."""
    parts = [p for p in (ch.issue, ch.solution, *ch.points, *ch.connections, *ch.disputes, *ch.to_check, *ch.unknown) if p]
    ch.source = "model" if any(not (isinstance(p, Point) and p.kind == "reason" or isinstance(p, Said) and p.checks)
                               for p in parts) else "none"  # the others are code's
    cited = {i for p in parts for i in p.cites}
    ch.behind = [s for s in facts.behind if s.id in cited]
    for p in ch.points:
        p.key, p.known = point_key(ch, p), known_of(p, facts)
    named = {k for part in (*ch.connections, *ch.points) for k in part.checks}
    ch.also = [Also(check=k.key, kind=k.kind, text=k.text, path=k.path, line=k.line, label=label_of(k))
               for k in facts.offered if k.key not in named]


def check_answer(out: Answer, facts: ChapterFacts, asked: Asked) -> tuple[Chapter, list[Problem]]:
    """The chapter an answer gives as it stands, and what is wrong with the answer. For tests: `write_chapter` takes the two
    steps apart, to ask again in between."""
    pieces = read(out, facts, asked)
    return assemble(pieces, facts, asked), [q for p in pieces for q in p.problems]
