"""The checks on a chapter a model wrote (spec 2026-12-24-guided-read §5.3, §5.4, §7). Each part of the answer stands or
falls alone. What the model leaves out is added by rules: every open check, every place, and what isn't known."""
from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, Field, WithJsonSchema

from codetortoise.guided.facts import ChapterFacts
from codetortoise.guided.model import Also, Chapter, Connection, More, Question, Said
from codetortoise.guided.places import Cause, Place
from codetortoise.llm.chapter_prompt import Asked, check_ids, flat, label_of
from codetortoise.llm.style import check_style, internal_words
from codetortoise.reading import Check

MAX_CONNECTIONS = 4
MAX_QUESTIONS = 3
MAX_UNKNOWN = 3
SENTENCES = {"before": 4, "now": 4, "connection": 3, "question": 2, "unknown": 2}
VERDICTS = ("copes", "ignores", "side_effect", "unclear")
QUOTED_WORDS = 3                      # a quotation of this many words has to be one

Slot = Literal["before", "now", "connection", "question", "unknown"]


# ------------------------------------------------------------------ the answer
def _ids(v: Any) -> list[str]:
    return [i.strip() for i in (v if isinstance(v, list) else [v]) if isinstance(i, str) and i.strip()]


def _list(v: Any) -> list:
    return [i for i in v if isinstance(i, dict)] if isinstance(v, list) else [v] if isinstance(v, dict) else []


Text = Annotated[str, BeforeValidator(lambda v: " ".join(v.split()) if isinstance(v, str) else "")]
Ids = Annotated[list[str], BeforeValidator(_ids), WithJsonSchema({"type": "array", "items": {"type": "string"}})]


class _Said(BaseModel):               # a wrong type in any of these costs that value, not the answer
    text: Text = ""
    cites: Ids = Field(default_factory=list)


class _Connection(_Said):
    cause: Text = ""
    place: Text = ""
    verdict: Annotated[Text, WithJsonSchema({"type": "string", "enum": list(VERDICTS)})] = ""
    checks: Ids = Field(default_factory=list)


class _Question(_Said):
    checks: Ids = Field(default_factory=list)


def _one(v: Any) -> Any:
    return v if isinstance(v, dict | _Said) else {"text": v} if isinstance(v, str) else None


class Answer(BaseModel):
    before: Annotated[_Said | None, BeforeValidator(_one)] = None
    now: Annotated[_Said | None, BeforeValidator(_one)] = None
    connections: Annotated[list[_Connection], BeforeValidator(_list)] = Field(default_factory=list)
    questions: Annotated[list[_Question], BeforeValidator(_list)] = Field(default_factory=list)
    unknown: Annotated[list[_Said], BeforeValidator(_list)] = Field(default_factory=list)


@dataclass
class Problem:
    """Something wrong with one part of an answer. One of style, or an uncovered absolute word (which code can mend),
    never costs the part."""
    part: str                         # "now", "connection 2"
    reason: str
    style: bool = False
    absolute: bool = False


@dataclass
class Piece:
    """One part of an answer with what is wrong with it."""
    slot: Slot
    name: str                         # as `Problem.part`
    said: _Said | None                # None: it is missing
    problems: list[Problem] = field(default_factory=list)
    uncovered: list[int] = field(default_factory=list)     # its sentences with an absolute word nothing covers

    @property
    def rank(self) -> int:
        """0: right; 1: a slip of style; 2: an uncovered absolute word; 3: it can't be kept."""
        return max((1 if p.style else 2 if p.absolute else 3 for p in self.problems), default=0)

    @property
    def same(self) -> tuple:
        """What makes a part of another answer this one again."""
        if isinstance(self.said, _Connection):
            return self.slot, self.said.cause, self.said.place
        if isinstance(self.said, _Question) and self.said.checks:
            return self.slot, *sorted(set(self.said.checks))
        return self.slot, self.said.text if self.said is not None else ""


# ------------------------------------------------------------------ words
_CODE = re.compile(r"`([^`]*)`")
_QUOTE = re.compile(r'"([^"]*)"|“([^”]*)”')
_LEX = re.compile(r"\w+|[^\w\s]")
_CALLED = re.compile(r"\s*\((?:\s*(?:…|\.\.\.)\s*)?\)$")              # `f()` and `f(…)` name f
_JOINED = re.compile(r"\w*[^\W_]_\w+|\w+(?:(?:::|->)\w+)+")             # a word only code has: uart_send, Uart::errors
_END = re.compile(r"[.?!…]+[\"')\]”’]*(?=\s|$)")
_LAST = re.compile(r"([.?!…]+[\"')\]”’]*)$")
_LISTED_ID = re.compile(r"[ACEKL]\d+")
_ASIDE = re.compile(r"\s*[(\[]((?:[ACEKL]\d+)(?:(?:,| and|, and|;)\s*[ACEKL]\d+)*)[)\]]")
_CL = re.compile(r"\bCLs?\s*#?(\d+)", re.I)

_WHO = r"callers?|readers?|users?|functions?|code|places?|files?"
# claims about everyone who might use something, and claims about every time
_EVERYONE = re.compile(rf"\b(nobody|no[ -]one|nowhere|anywhere|anyone|anybody|none of (its|the|their) ({_WHO})"
                       rf"|(every|all|no|the only|only one)( of)?( (the|its|their|other|existing|current|known))* ({_WHO}))\b"
                       r"|(?:^|[,;:]\s*|\b(?:and|but|so|because|since|that|while|yet)\s+)nothing\b", re.I)
_EVER = re.compile(r"\b(always|never)\b", re.I)
_NEW = re.compile(r"\bnew (\w+ )?(value|result|error|return|outcome|status)s?\b(?! (statement|path|handling|check|counter))"
                  r"|\b(never|couldn't|could not) (?:\w+ )?return(ed)?\b|\bfor the first time\b", re.I)
_HANDLES = re.compile(r"\b(ignor|discard|drop|throw|check|compar|test|stor|sav|return|pass|propagat|forward|handl|us)(es|s|ed|ing"
                      r"|e)?\b[^.;]*\b(results?|return(ed)? values?|value it (gets|returns|receives))\b", re.I)
_UNSURE = re.compile(r"\b(unknown|unclear|whether|how|if|may|might|not known|isn't known|don't know|can't tell)\b", re.I)


def _mask(text: str) -> str:
    """The text with its code and quotations blanked out, each to its own length: no word in them is a claim."""
    for r in (_CODE, _QUOTE):
        text = r.sub(lambda m: "x" * len(m.group()), text)
    return text


def sentences(text: str) -> list[str]:
    """Its sentences, each with its end mark; one inside code or a quotation ends nothing."""
    out, start = [], 0
    for m in _END.finditer(_mask(text)):
        out.append(text[start:m.end()].strip())
        start = m.end()
    return [s for s in (*out, text[start:].strip()) if s]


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

    def unseen(self, text: str) -> list[str]:
        """The names, expressions and quotations that weren't shown. Whole words count: `send` isn't shown by `uart_send`."""
        out = []
        for code in _CODE.findall(text):
            seq = _LEX.findall(_CALLED.sub("", code.strip()))
            if seq and "\0" + "\0".join(seq) + "\0" not in self.code:
                out.append(f"`{code}`")
        rest = _CODE.sub(" ", text)
        for m in _QUOTE.finditer(rest):
            seq = [w.casefold() for w in re.findall(r"\w+", m.group())]
            if len(seq) >= QUOTED_WORDS and "\0" + "\0".join(seq) + "\0" not in self.words:
                out.append(m.group())
        for name in _JOINED.findall(rest):
            if "\0" + "\0".join(_LEX.findall(name)) + "\0" not in self.code:
                out.append(name)
        return list(dict.fromkeys([*out, *(f"CL {n}" for n in _CL.findall(rest) if n not in self.tokens)]))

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


def in_parsed_code(sentence: str) -> str:
    """The sentence, limited to what was read."""
    m = _LAST.search(sentence)
    if m is None:
        return f"{sentence.rstrip(' ,;:')}, in the parsed code."
    return f"{sentence[:m.start()].rstrip(' ,;:')}, in the parsed code{m.group(1)}"


# ------------------------------------------------------------------ one part
class _Checker:
    def __init__(self, facts: ChapterFacts, asked: Asked):
        self.facts, self.asked, self.shown = facts, asked, Shown(asked)
        self.keys = {i: k for i, k in check_ids(facts).items() if i in asked.ids}

    def pieces(self, out: Answer) -> list[Piece]:
        found: list[Piece] = []
        adds = all(s.side == "after" for s in self.facts.code)
        for slot in ("before", "now"):
            said = getattr(out, slot)
            if said is None and slot == "before" and adds:
                continue                                   # nothing old is changed: there may be nothing to tell
            found.append(Piece(slot, slot, said if said is not None and said.text else None))
        for slot, items in (("connection", out.connections), ("question", out.questions), ("unknown", out.unknown)):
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
        if p.slot in ("before", "now") and said.cites and all(i[0] == "K" for i in said.cites):
            self.wrong(p, "cites only open checks, which prove nothing")
        self.words(p, said)
        causes = [c for i in said.cites if (c := self.facts.cause(i)) is not None]
        if isinstance(said, _Connection):
            causes = self.connection(p, said) or []
        values = [c for c in causes if c.kind == "returns"]
        if values and not any(c.new_value for c in values) and _NEW.search(_mask(said.text)):
            self.wrong(p, f"calls the value of `{flat(values[0].at.text, 80)}` new, but it may have been returned before")
        self.absolutes(p, said)

    def words(self, p: Piece, said: _Said) -> None:
        text = said.text
        if text.count("`") % 2:
            self.wrong(p, "has a backtick without its pair")
        if unseen := self.shown.unseen(text):
            self.wrong(p, f"names {', '.join(unseen[:5])}, which the facts don't show in those words")
        if hidden := self.shown.internal(text):
            self.wrong(p, "uses " + ", ".join(f'"{w}"' for w in hidden) + ", which the reader doesn't know")
        for slip in check_style(text, "explanation"):
            self.wrong(p, slip, style=True)
        if len(sentences(text)) > SENTENCES[p.slot]:
            self.wrong(p, f"has more than {SENTENCES[p.slot]} sentences", style=True)
        if p.slot == "question" and "?" not in _mask(text):
            self.wrong(p, "asks nothing", style=True)

    def connection(self, p: Piece, said: _Connection) -> list[Cause] | None:
        """Its cause, when it joins two listed facts that belong together; its verdict is held against what is known."""
        cause, place = self.facts.cause(said.cause), self.facts.place(said.place)
        if cause is None or place is None or not {said.cause, said.place} <= self.asked.ids:
            self.wrong(p, f'joins {flat(said.cause, 40) or "nothing"} to {flat(said.place, 40) or "nothing"}, but '
                          '"cause" has to be a listed E id and "place" a listed L id')
            return None
        if said.verdict not in VERDICTS:
            self.wrong(p, f'has the verdict "{flat(said.verdict, 40)}"; it has to be one of {", ".join(VERDICTS)}')
        if not self.facts.joins(cause, place):
            self.wrong(p, f"{said.cause} is not an effect of what {said.place} uses, or can't reach it that way")
            return None
        ruled = cause.id in place.unreachable
        if ruled and said.verdict in ("side_effect", "unclear"):
            self.wrong(p, f"the arguments at {place.id} rule out {cause.id}, so it can't happen there")
        if said.verdict == "ignores" and place.handling != "ignored":
            self.wrong(p, f'the result at {place.id} is "{place.handling}", not "ignored"')
        if said.verdict == "copes" and cause.kind == "returns" and not ruled and place.handling in ("ignored", "unknown"):
            self.wrong(p, f'the result at {place.id} is "{place.handling}", so nothing shows that it copes')
        if place.handling == "unknown" and place.kind != "use" and any(
                _HANDLES.search(m) and not _UNSURE.search(m) for m in map(_mask, sentences(said.text))):
            self.wrong(p, f"says how the result is handled at {place.id}, which is unknown")
        return [cause]

    def absolutes(self, p: Piece, said: _Said) -> None:
        """An absolute word needs a cited fact that knows all of what the sentence is about, or the words "parsed code"."""
        named = {i for i in said.cites if i in self.asked.ids}
        facts = [a for a in self.asked.covered if a.id in named]
        cause, place = (self.facts.cause(said.cause), self.facts.place(said.place)) if isinstance(said, _Connection) \
            else (None, None)
        ruled = cause is not None and place is not None and cause.id in place.unreachable
        whole = self._names(said.text)
        whole |= {self.facts.names[cause.node].split("::")[-1]} if cause is not None else set()
        for i, s in enumerate(sentences(said.text)):
            bare = _mask(s)
            everyone, ever = _EVERYONE.search(bare), _EVER.search(bare)
            if not everyone and not ever or "parsed code" in bare.lower():
                continue
            about = self._names(s) or whole
            if ever and not everyone and ruled:
                continue                                   # its literal arguments prove it
            if any(set(a.names) & about and (a.kind != "returns" or not everyone) for a in facts):
                continue
            p.uncovered.append(i)
            self.wrong(p, f'says "{(everyone or ever).group().strip(" ,;:")}" without citing an A fact about it', absolute=True)

    @staticmethod
    def _names(text: str) -> set[str]:
        return {w for code in _CODE.findall(text) for w in re.findall(r"[^\W\d]\w*", code)}


def read(out: Answer, facts: ChapterFacts, asked: Asked) -> list[Piece]:
    """The parts of an answer, each checked on its own."""
    return _Checker(facts, asked).pieces(out)


# ------------------------------------------------------------------ the chapter
def _limited(p: Piece) -> str:
    """A part's text, its uncovered absolute sentences limited to the parsed code."""
    if not p.uncovered:
        return p.said.text
    return " ".join(in_parsed_code(s) if i in p.uncovered else s for i, s in enumerate(sentences(p.said.text)))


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
    ch = Chapter(batch=facts.batch.id, rewritten=facts.rewritten, left_out=asked.left_out, causes=facts.causes,
                 places=facts.places, snippets=[*facts.code, *facts.around])
    said = 0
    for p in pieces:
        if p.rank == 3:
            ch.dropped.append(f"{p.name}: " + "; ".join(q.reason for q in p.problems if not q.style and not q.absolute))
            continue
        s, text, cites = p.said, _limited(p), list(dict.fromkeys(p.said.cites))
        if p.slot in ("before", "now"):
            setattr(ch, p.slot, Said(text=text, cites=cites))
        elif p.slot == "connection":
            if len(ch.connections) == MAX_CONNECTIONS:
                ch.dropped.append(f"{p.name}: past the first {MAX_CONNECTIONS}")
                continue
            cause, place = facts.cause(s.cause), facts.place(s.place)
            named = [keys[i] for i in dict.fromkeys(s.checks)]
            ch.connections.append(Connection(
                cause=s.cause, place=s.place, verdict=s.verdict, text=text, cites=cites,
                checks=[k.key for k in named if _explains(k, cause, place, facts.place(place.via))]))
        elif p.slot == "question" and s.checks:
            if len(ch.questions) == MAX_QUESTIONS:
                ch.dropped.append(f"{p.name}: past the first {MAX_QUESTIONS}")
                continue
            ch.questions.append(Question(text=text, checks=[keys[i].key for i in dict.fromkeys(s.checks)], cites=cites))
        elif len(ch.unknown) == MAX_UNKNOWN:               # a question that rests on no check goes here too (§5.4)
            ch.dropped.append(f"{p.name}: past the first {MAX_UNKNOWN}")
            continue
        else:
            ch.unknown.append(Said(text=text, cites=cites))
        said += 1
    ch.source = "model" if said else "none"
    ch.unknown += [Said(text=k.text, checks=[k.key]) for k in facts.unknown]
    ch.more = list(_more(facts, ch.connections))
    named = {k for part in (*ch.connections, *ch.questions) for k in part.checks}
    ch.also = [Also(check=k.key, kind=k.kind, text=k.text, path=k.path, line=k.line, label=label_of(k))
               for k in facts.offered if k.key not in named]
    return ch


def check_answer(out: Answer, facts: ChapterFacts, asked: Asked) -> tuple[Chapter, list[Problem]]:
    """The chapter an answer gives as it stands, and what is wrong with the answer."""
    pieces = read(out, facts, asked)
    return assemble(pieces, facts, asked), [q for p in pieces for q in p.problems]
