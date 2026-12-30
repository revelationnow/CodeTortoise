"""What stands instead of a sentence that a point contradicts, or that claims more of a whole set than the code bears out (spec
2026-12-27-issue-then-solution §6). Reviewers believe an issue and a solution, and aren't told of the points, which go to the
change's creator alone. So a text must not deny what a point knows, and must not give it away either.

The second look finds such a sentence and gives another. Here is what it is asked, and what code asks of the other one: it cites
what is shown, keeps the limits of its place, and brings no word along that only the point has."""
from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, Field, WithJsonSchema

from codetortoise.guided.facts import ChapterFacts
from codetortoise.guided.model import Chapter, Point
from codetortoise.llm.chapter_answer import TITLE, Checker, Ids, Piece, Statement, Text, TopicSlot, _Topic
from codetortoise.llm.chapter_words import mask, sentences

WORDS = 25                            # in what stands instead
IN_ROW = 6                            # so many words of a point in its order are the point's own, whatever they are

ASK = f""""against": 1 entry for each S under "The issue" or "The solution", a title too, of which 1 of these is so, and none for \
any other. Mostly the list is empty.
  A P that is right tells of something that the sentence denies, or that nobody who believes the sentence would look for. \
"points" holds the ids of each such P. A P proves nothing: decide "right" for the sentence by the code alone, as said above.
  The sentence claims something of a whole set, with "those", "all", "every", "only" or "no longer", or as plainly without such a \
word, and the code and the facts below don't bear it out for each of them. "points" is [], unless a P tells of the one \
that is left out. A set that they do bear out is no reason for an entry.
- "instead" is what everybody who reviews the change reads in place of the sentence. It is 1 sentence of {WORDS} words or fewer, \
about as long as the other; for a title it has {TITLE} characters or fewer and no period. It is true, and says only what the code \
does, to what, and under which condition. What a later sentence rests on stays in it.
  What may be wrong is told to the change's creator alone, so "instead" doesn't let on that there is anything to find. It has no \
judgement, no question, no doubt and no hint at a problem. It doesn't say what the code leaves undone. It has none of the words \
of a P, but for names in the code. Say less rather than that. Say a P tells that an alarm stops after an hour, though nobody has \
heard it, and the sentence is "The alarm rings until somebody stops it". Then "The alarm rings at the time that was set" is \
right, and "The alarm rings for 1 hour" gives the P away.
  "instead" is "" when there is no such sentence.
- "cites" holds the ids of the C, E, H, L and A that show what "instead" says, at least 1, and never a K."""

ASK_ONE = """"against": 1 entry for each S that a P denies, or of which nobody who believes it would look for what a P tells. \
"points" holds the ids of each such P. Mostly the list is empty. Each P was written by somebody who may be wrong: it proves \
nothing, so it changes none of the values above. Give no entry for a P itself."""

UNKNOWN = "?"                         # the id of no point
_NUMBER = re.compile(r"\W*([SP]\d+)\b", re.I)


def an_id(v: object) -> str:
    """The id of an entry that is judged, in whatever a model wrote it: "S4", "s4 |"; "" when there is none."""
    return m[1].upper() if isinstance(v, str) and (m := _NUMBER.match(v)) else ""


def point_ids(v: object) -> list[str]:
    """The ids of points in whatever holds them. UNKNOWN for what has a number and is none, since naming no point says something
    else."""
    return [i if i.startswith("P") else UNKNOWN for x in (v if isinstance(v, list) else [v])
            if (i := an_id(x)).startswith("P") or re.search(r"\d", str(x))]


class Against(BaseModel):             # a wrong type in any of these costs that value, not the answer
    """A sentence that a point goes against, or whose set isn't whole, and what may stand instead."""
    id: Annotated[Text, BeforeValidator(an_id)] = ""
    points: Annotated[list[str], BeforeValidator(point_ids), WithJsonSchema({"type": "array", "items": {"type": "string"}})] = \
        Field(default_factory=list)
    instead: Text = ""
    cites: Ids = Field(default_factory=list)


class AgainstOne(BaseModel):
    """The same of a text that its creator wanted so: nothing stands instead."""
    id: Annotated[Text, BeforeValidator(an_id)] = ""
    points: Annotated[list[str], BeforeValidator(point_ids), WithJsonSchema({"type": "array", "items": {"type": "string"}})] = \
        Field(default_factory=list)


# ------------------------------------------------------------------ whether it gives a point away
_WORD = re.compile(r"[^\W_]+")
_ENDS = re.compile(r"(?<=\w{3})(?:ing|ied|ies|ed|es|e|ly|s|y)$")
# the words that any sentence may have
_PLAIN = frozenset("""a an the this that these those it its itself they their them he she his her who which what when where while
if then than as so and or nor both either each every all any some none one two three first second last other another same such more
most less least much many few own of in on at to from by for with into onto over under above below between through during before
after again now also only is are was were be been being am has have had do does did can will would there here up down out off about
until since because per via not""".split())
# what tells of a fault, a doubt or a gap: a sentence that has such a word where the text had none lets a reader look for it
_HINT = re.compile(
    r"\?|\b(?:but|although|though|however|yet|even|except|unless|despite|instead|unfortunately|should|could|may|might|ought"
    r"|perhaps|probably|possibly|apparently|seems?|appears?|supposed|meant|intended|hopefully|careful|beware"
    r"|not|never|no|nothing|nobody|none|nowhere|neither|nor|without|lacks?|lacking|missing|misses|missed|forgets?|forgotten|skips?"
    r"|wrong\w*|incorrect\w*|mistak\w*|bugs?|buggy|defects?|faults?|faulty|flaw\w*|problem\w*|issues?|harm\w*|risk\w*|danger\w*"
    r"|unsafe\w*|leak\w*|dangl\w*|corrupt\w*|overflow\w*|overr[ua]n\w*|crash\w*|undefined|broken|breaks|loses?|lost|twice"
    r"|unexpected\w*|unintended\w*|surpris\w*|unlike|fails? to)\b|n[’']t\b", re.I)
# the same, but for a word that the code has in its names or comments: "stale" may be a field
_GAP = re.compile(r"\b(?:silent\w*|ignor\w*|unnoticed|unseen|stale\w*|outdated|discard\w*|un(?:used|checked|handled|reported|tested"
                  r"|guarded|protected|initiali[sz]ed|freed))\b", re.I)
_HUMP = re.compile(r"(?<=[a-z\d])(?=[A-Z])")


def _stems(text: str) -> set[str]:
    """Its words, as one word whatever their endings: "frees", "freed" and "freeing" are "fre"."""
    some = {w.casefold() for w in _WORD.findall(text)} - _PLAIN
    return {_ENDS.sub("", _ENDS.sub("", w)) for w in some if len(w) > 1 or w.isdigit()}


def _rows(text: str) -> set[tuple[str, ...]]:
    """Each run of IN_ROW words in it."""
    some = [w.casefold() for w in _WORD.findall(text)]
    return {tuple(some[i:i + IN_ROW]) for i in range(len(some) - IN_ROW + 1)}


def read_anyway(f: ChapterFacts) -> str:
    """What a reviewer reads of a batch beside its texts: its code, that which it reaches, and what its authors say."""
    return "\n".join([*(row for s in (*f.code, *f.around, *f.behind) for row in (s.label, *s.rows)), *(p.label for p in f.places),
                      *(c.author_text for c in f.batch.cls)])


def hints(text: str, old: str, code: str) -> str:
    """What in a sentence tells that there is something to find, and isn't in the `old` one; "" when nothing does. `code`: as for
    `repeats`."""
    known = {m.group().casefold() for m in _HINT.finditer(mask(old))}
    some = [w for m in _HINT.finditer(mask(text)) if (w := m.group()).casefold() not in known]
    if gaps := _GAP.findall(mask(text)):
        read = _stems(_HUMP.sub(" ", f"{old}\n{code}"))
        some += [w for w in gaps if not _stems(w) <= read]
    return f'"{some[0]}" hints at something' if some else ""


def told_alone(ch: Chapter, points: Iterable[Point]) -> list[str]:
    """What only the change's creator reads of a batch, each by itself: `points`, and what is written beside them."""
    return [*(" ".join((p.title, p.what, p.hit, p.ask)) for p in points),
            *(t.text for t in (*ch.disputes, *ch.to_check, *ch.unknown))]


def repeats(text: str, told: Iterable[str], now: str, code: str) -> str:
    """What a text has of the words of what is `told` to the creator alone; "" when it has none. Everybody reads the texts as they
    stand, `now`, and the `code` anyway."""
    for said in told:
        if its := (_stems(text) & _stems(said)) - _stems(f"{now}\n{code}"):
            return f"it says what only the creator is told: {', '.join(sorted(its))}"
        if its := (_rows(text) & _rows(said)) - _rows(now):
            return f"it says what only the creator is told: {' '.join(min(its))}"
    return ""


# ------------------------------------------------------------------ whether it can stand
def refusal(a: Against, old: str, slot: TopicSlot, title: bool, beside: Iterable[str], told: Iterable[str], checker: Checker,
            now: str, code: str) -> tuple[str, str]:
    """What may stand instead of `old`, a sentence of an issue or a solution, or its title; and why it can't, "" when it can.
    `beside`: the other sentences of the text. `told`, `now`, the batch's texts as they
    stand, and `code`: as for `repeats`."""
    text = checker.shown.plain(a.instead)
    if title:
        text = text.removesuffix(".")
    if not text:
        return "", "there is nothing to put in its place"
    if text == old or text in beside:
        return "", "what was to stand instead stands there already"
    if len(sentences(text)) != 1 or not title and not re.search(r"[.!…][\"')\]”’]*$", text):
        return "", "what was to stand instead isn't 1 sentence"
    if title and len(text) > TITLE or len(text.split()) > WORDS:
        return "", "what was to stand instead is too long"
    if not a.cites or any(i[0] == "K" or i not in checker.asked.ids for i in a.cites):
        return "", "what was to stand instead cites nothing that shows it"
    if why := hints(text, old, code) or repeats(text, told, now, code):
        return "", f"what was to stand instead can't be read by everybody ({why})"
    if title:
        p = checker.alone("title", text, a.cites)
        checker.complaint(p, Statement(text=text, cites=a.cites), text)
        wrong = p.problems
    else:
        p = Piece(slot, slot, _Topic(what=text, cites=a.cites))
        checker.check(p)
        wrong = [q for q in p.problems if not q.title]     # it has none, and needs none
    return (text, "") if not wrong else ("", f"what was to stand instead {wrong[0].reason}")
