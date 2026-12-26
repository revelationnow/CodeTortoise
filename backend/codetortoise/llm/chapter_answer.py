"""The checks on a chapter a model wrote (spec 2026-12-24-guided-read §5.3, §5.4, §7). Each part of the answer stands or
falls alone. What the model leaves out is added by rules: every open check, every place, and what isn't known. The rules
on what a text may say (`Checker`) hold for the read's opening too."""
from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, Field, WithJsonSchema

from codetortoise.guided.facts import ChapterFacts, function_of
from codetortoise.guided.model import Also, Chapter, Connection, Dispute, More, Question, Said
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
    ties,
)
from codetortoise.llm.style import check_style, internal_words, is_about_prompt
from codetortoise.reading import Check

MAX_CONNECTIONS = 4
MAX_DISPUTES = 2
RESTS = "This rests partly on what the change's author says."
MAX_QUESTIONS = 3
MAX_TO_CHECK = 2
MAX_UNKNOWN = 2
NOW_WORDS = 25                        # in a sentence of "now"
SENTENCES = {"before": 4, "now": 4, "connection": 3, "dispute": 2, "question": 2, "to_check": 2, "unknown": 2, "headline": 1,
             "whole": 4, "system": 2, "pass": 1}
VERDICTS = ("copes", "ignores", "side_effect", "unclear")
QUOTED_WORDS = 3                      # a quotation of this many words has to be one
_LITERAL = re.compile(r"""[-+]?\d|["']""")

MAY_LOSE = ("before", "now", "connection", "whole")     # texts that may be cut short: they still tell something
Slot = Literal["before", "now", "connection", "dispute", "question", "to_check", "unknown", "headline", "whole", "system", "pass"]


# ------------------------------------------------------------------ the answer
def _ids(v: Any) -> list[str]:
    return [i.strip() for i in (v if isinstance(v, list) else [v]) if isinstance(i, str) and i.strip()]


def statements(v: Any) -> list:
    """The objects of a list in an answer; one object alone counts as a list of it."""
    return [i for i in v if isinstance(i, dict)] if isinstance(v, list) else [v] if isinstance(v, dict) else []


Text = Annotated[str, BeforeValidator(lambda v: " ".join(v.split()) if isinstance(v, str) else "")]
Ids = Annotated[list[str], BeforeValidator(_ids), WithJsonSchema({"type": "array", "items": {"type": "string"}})]


class _Said(BaseModel):               # a wrong type in any of these costs that value, not the answer
    text: Text = ""
    cites: Ids = Field(default_factory=list)

    @property
    def key(self) -> tuple:
        """What makes an entry of another answer this one again."""
        return (self.text,)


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


class _Question(Statement):
    checks: Ids = Field(default_factory=list)

    @property
    def key(self) -> tuple:
        return tuple(sorted(set(self.checks))) or super().key


def statement(v: Any) -> Any:
    """An object of an answer; a bare text counts as one without cites."""
    return v if isinstance(v, dict | Statement) else {"text": v} if isinstance(v, str) else None


class Answer(BaseModel):
    before: Annotated[Statement | None, BeforeValidator(statement)] = None
    now: Annotated[Statement | None, BeforeValidator(statement)] = None
    connections: Annotated[list[_Connection], BeforeValidator(statements)] = Field(default_factory=list)
    disputes: Annotated[list[_Dispute], BeforeValidator(statements)] = Field(default_factory=list)
    questions: Annotated[list[_Question], BeforeValidator(statements)] = Field(default_factory=list)
    to_check: Annotated[list[Statement], BeforeValidator(statements)] = Field(default_factory=list)
    unknown: Annotated[list[Statement], BeforeValidator(statements)] = Field(default_factory=list)


@dataclass
class Problem:
    """Something wrong with one part of an answer. One of style, an uncovered absolute word or a claim told as a
    fact (which code can mend) never costs the part."""
    part: str                         # "now", "connection 2"
    reason: str
    style: bool = False
    absolute: bool = False
    theirs: bool = False              # it tells a person's claim as a fact, which code can mend too
    too_wide: int | None = None       # the sentence whose claim about all code the listed places or facts go against

    @property
    def costs(self) -> bool:
        """Whether it can cost the part."""
        return not (self.style or self.absolute or self.theirs)


@dataclass
class Piece:
    """One part of an answer with what is wrong with it."""
    slot: Slot
    name: str                         # as `Problem.part`
    said: Statement | None                # None: it is missing
    problems: list[Problem] = field(default_factory=list)
    uncovered: dict[int, str] = field(default_factory=dict)         # sentence with an absolute word nothing covers -> its limit
    limits: dict[int, list[int]] = field(default_factory=dict)      # sentence -> where "outside tests" goes in it
    proven: bool = True               # a connection's verdict follows from the listed facts alone, whatever its text says
    theirs: bool = False              # code says at its end that it rests on a person's words (ruling R7 of task 2b)
    cut: str = ""                     # which of its sentences were taken out, and why

    @property
    def rank(self) -> int:
        """0: right; 1: a slip of style; 2: an uncovered absolute word, or a claim told as a fact; 3: it can't be kept."""
        return max((1 if p.style else 2 if p.absolute or p.theirs else 3 for p in self.problems), default=0)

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
        if not self.uncovered and not self.limits:
            return self.said.text + whose
        out = []
        for i, s in enumerate(sentences(self.said.text)):
            for at in sorted(self.limits.get(i, ()), reverse=True):
                s = f"{s[:at]} outside tests{s[at:]}"
            out.append(in_code_read(s, self.uncovered[i]) if i in self.uncovered else s)
        return " ".join(out) + whose

    def answers(self, other: Piece) -> bool:
        """Whether this is another wording of a part: the same effect and place, the same checks, else the same facts."""
        if self.slot != other.slot or self.said is None or other.said is None:
            return self.slot == other.slot
        if self.slot in ("before", "now", "headline", "whole") or self.same == other.same:
            return True
        return all(s.key == (s.text,) for s in (self.said, other.said)) and set(self.said.cites) == set(other.said.cites)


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

    def pieces(self, out: Answer) -> list[Piece]:
        found: list[Piece] = []
        adds = all(s.side == "after" for s in self.facts.code)
        for slot in ("before", "now"):
            said = getattr(out, slot)
            if said is None and slot == "before" and adds:
                continue                                   # nothing old is changed: there may be nothing to tell
            found.append(Piece(slot, slot, said if said is not None and said.text else None))
        for slot, items in (("connection", out.connections), ("dispute", out.disputes), ("question", out.questions),
                            ("to_check", out.to_check), ("unknown", out.unknown)):
            found += [Piece(slot, f"{slot} {i}", said) for i, said in enumerate(items, 1)]
        seen: set[tuple] = set()
        for p in found:
            if p.said is not None:
                p.said = p.said.model_copy(update={"text": self.shown.plain(p.said.text)})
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
        if said is None or not said.text:
            self.wrong(p, "it has no text")
            return
        cited = [*said.cites, *getattr(said, "checks", ())]
        for i in dict.fromkeys(i for i in cited if i not in self.asked.ids):
            self.wrong(p, f'cites {flat(i, 40)}, which is not listed')
        if any(i not in self.keys for i in getattr(said, "checks", ()) if i in self.asked.ids):
            self.wrong(p, 'names something other than a K id in "checks"')
        if not isinstance(said, _Connection) and not cited:
            self.wrong(p, "cites nothing")
        if p.slot in ("before", "now") and said.cites and all(i[0] in "KD" for i in said.cites):
            self.wrong(p, "cites only open checks and people's words, which prove nothing")
        elif p.slot in ("before", "now", "connection") and any(i[0] == "D" for i in said.cites) \
                and not as_theirs(said.text):
            p.theirs = True
            self.wrong(p, 'rests on what a person says (D) and tells it as a fact: write "The author says …", or, when the code '
                          "shows it, cite the code alone", theirs=True)
        if slip := gap_slip(said.text) if p.slot == "unknown" else check_slip(said.text) if p.slot == "to_check" else "":
            self.wrong(p, slip)
        if isinstance(said, _Dispute):
            self.dispute(p, said)
        cause = self.connection(p, said) if isinstance(said, _Connection) else None
        self.prose(p, cause)

    def dispute(self, p: Piece, said: _Dispute) -> None:
        """The quoted words are the author's, and a cited line of code names something they or the sentence speak of."""
        quote = _spaced(said.quote).strip("\"“”")
        bare = _spaced(quote.replace("`", ""))
        if not bare or not any(bare in _spaced(c.author_text.replace("`", "")) for c in self.facts.batch.cls):
            self.wrong(p, 'has a "quote" that isn\'t in an author\'s description in those words')
        elif len(re.findall(r"\w+", quote)) < QUOTED_WORDS:
            self.wrong(p, 'has a "quote" too short to say anything')
        p.said = said.model_copy(update={"quote": quote})
        given = [(s.id, _COMMENT.sub(" ", row)) for s in (*self.facts.code, *self.facts.around, *self.facts.behind)
                 for row in s.rows]
        cited = {w for i, row in given if i in said.cites for w in re.findall(r"\w+", row)}
        if not cited:
            self.wrong(p, "cites no code (C, H or L) that shows it")
            return
        # what the quote speaks of: names only code has, and plain words that are a field's name in the code given
        fields = {w for _, row in given for w in re.findall(r"(?:->|\.)\s*([^\W\d]\w*)", row)}
        about = _code_names(quote) | fields.intersection(re.findall(r"\w+", quote))
        both = about.intersection(re.findall(r"\w+", said.text))
        if about and not both:
            self.wrong(p, f"says nothing of {_ticked(about)}, which the quote speaks of: name what both are about")
        elif both and not both & cited:
            self.wrong(p, f"cites code that nowhere names {_ticked(both)}")
        elif not about and not _code_names(said.text) & cited:       # nobody can tell what the quote means
            self.wrong(p, "cites code that names nothing the quote or the sentence speaks of")

    def prose(self, p: Piece, cause: Cause | None = None) -> None:
        """What holds for any text a reader sees: its words, its style, and what each sentence claims."""
        self.words(p, p.said)
        for i, s in enumerate(sentences(p.said.text)):
            self.unknown_result(p, s)
            self.values(p, s, cause)
            if cause is not None and (cause.when or cause.conditional) and (
                    word := every_time(s, cause.id in self.facts.place(p.said.place).unreachable)):
                self.wrong(p, f'says "{word}", but {cause.id} only happens under a condition')
            if p.slot != "question" or not s.rstrip("\"')]”’").endswith("?"):       # a question claims nothing
                s = held(s) if p.slot == "to_check" else s
                self.known_result(p, s)
                self.claimed(p, i, s, cause)

    def words(self, p: Piece, said: Statement) -> None:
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
            self.wrong(p, slip, style=True)
        if len(sentences(text)) > SENTENCES[p.slot]:
            self.wrong(p, f"has more than {SENTENCES[p.slot]} sentences", style=True)
        if p.slot == "now" and any(len(mask(s).split()) > NOW_WORDS for s in sentences(text)):
            self.wrong(p, f"has a sentence of more than {NOW_WORDS} words: tell one fact in each", style=True)
        if p.slot == "question" and "?" not in mask(text):
            self.wrong(p, "asks nothing", style=True)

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
            if len({q.handling.split()[0] for q in mine}) > 1 or p.slot == "before" and mine[0].changed:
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
        if RULES["past"].search(bare) and (p.slot == "before" or RULES["before"].search(bare)) and \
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
_COMMENT = re.compile(r"/\*.*?(?:\*/|$)|//.*|^\s*\*\s.*")


def as_theirs(text: str) -> bool:
    """Whether a text says of a claim in it that a person makes it."""
    return _AS_THEIRS.search(mask(text)) is not None


def _code_names(text: str) -> set[str]:
    """The names in a text that are written as only code is."""
    return {w for c in (*code_in(text), *_JOINED.findall(_CODE.sub(" ", text)), *re.findall(r"\w+(?=\()", text))
            for w in re.findall(r"[^\W\d]\w*", c)}


def _ticked(names: set[str]) -> str:
    return " or ".join(f"`{n}`" for n in sorted(names)[:3])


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
    rows = sentences(p.said.text)
    n = len(rows) - 1
    if any(q.too_wide != n for q in faults) or ties(rows[n]):
        return None
    while n and rows[n - 1].rstrip("\"')]”’").endswith("?"):
        n -= 1
    if not n:
        return None
    why = "; ".join(q.reason for q in faults)
    return Piece(p.slot, p.name, p.said.model_copy(update={"text": " ".join(rows[:n])}),
                 uncovered={i: t for i, t in p.uncovered.items() if i < n}, limits={i: t for i, t in p.limits.items() if i < n},
                 theirs=p.theirs,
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


def assemble(pieces: list[Piece], facts: ChapterFacts, asked: Asked) -> Chapter:
    """The chapter of an answer's valid parts, and everything it leaves out."""
    keys = check_ids(facts)
    ch = Chapter(batch=facts.batch.id, why=facts.why, rewritten=facts.rewritten, left_out=asked.left_out, causes=facts.causes,
                 places=facts.places, snippets=[*facts.code, *facts.around])
    said = 0
    for p in pieces:
        if p.rank == 3:
            ch.dropped.append(p.why)
            if p.slot in ("before", "now") and p.said is not None:
                ch.lost.append(p.slot)
            continue
        s, text, cites = p.said, p.text, list(dict.fromkeys(p.said.cites))
        if p.slot in ("before", "now"):
            setattr(ch, p.slot, Said(text=text, cites=cites))
            ch.lost += [p.slot] * bool(p.cut)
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
        elif p.slot == "question":
            if len(ch.questions) == MAX_QUESTIONS:
                ch.dropped.append(f"{p.name}: past the first {MAX_QUESTIONS}")
                continue
            ch.questions.append(Question(text=text, checks=[keys[i].key for i in dict.fromkeys(s.checks)], cites=cites))
        else:
            told, most = (ch.to_check, MAX_TO_CHECK) if p.slot == "to_check" else (ch.unknown, MAX_UNKNOWN)
            if len(told) == most:
                ch.dropped.append(f"{p.name}: past the first {most}")
                continue
            told.append(Said(text=text, cites=cites))
        if p.cut:
            ch.dropped.append(p.cut)
        said += 1
    ch.source = "model" if said else "none"
    cited = {i for part in (ch.before, ch.now, *ch.connections, *ch.disputes, *ch.questions, *ch.to_check, *ch.unknown) if part
             for i in part.cites}
    ch.behind = [s for s in facts.behind if s.id in cited]
    ch.unknown += [Said(text=k.text, checks=[k.key]) for k in facts.unknown if k.kind != "untested"]
    ch.untested = [Also(check=k.key, kind=k.kind, text=function_of(k), path=k.path, line=k.line) for k in facts.unknown
                   if k.kind == "untested"]
    ch.more = list(_more(facts, ch.connections))
    named = {k for part in (*ch.connections, *ch.questions) for k in part.checks}
    ch.also = [Also(check=k.key, kind=k.kind, text=k.text, path=k.path, line=k.line, label=label_of(k))
               for k in facts.offered if k.key not in named]
    return ch


def check_answer(out: Answer, facts: ChapterFacts, asked: Asked) -> tuple[Chapter, list[Problem]]:
    """The chapter an answer gives as it stands, and what is wrong with the answer. For tests: `write_chapter` takes the two
    steps apart, to ask again in between."""
    pieces = read(out, facts, asked)
    return assemble(pieces, facts, asked), [q for p in pieces for q in p.problems]
