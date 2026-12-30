"""One text of a batch, its issue or its solution, written again as the change's creator asks (spec
2026-12-27-issue-then-solution §5): one call writes it, by the rules of the chapter it stands in, and one checks it.

What the creator says is wrong is no source. The facts are those that the chapter was written from, code holds the new text
against them alone (`chapter_answer.Checker`), and whoever checks it isn't told what was asked for."""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, WithJsonSchema

from codetortoise.guided.facts import ChapterFacts
from codetortoise.guided.model import Chapter, Topic, Touch
from codetortoise.llm.batches import LIMIT
from codetortoise.llm.chapter_answer import Checker, Piece, Text, _Topic, _topic, assemble, cut
from codetortoise.llm.chapter_prompt import ISSUE, RULES, SOLUTION, TITLE_RULE, prompt
from codetortoise.llm.points import look_again
from codetortoise.llm.replies import Asker, Call
from codetortoise.llm.scene_ideas import ask_once
from codetortoise.llm.style import STYLE
from codetortoise.llm.texts import quoted, shorten

TopicName = Literal["issue", "solution"]
# why there is no new text. "untrue": the code says otherwise; "unknown": nothing shown says it; "problem": it is about something
# wrong in the new code; "wrong": it failed its checks; "none": no usable answer; "same": it is the text that stands
WhyNot = Literal["untrue", "unknown", "problem", "wrong", "none", "same"]
PURPOSE = "rewrite_text"              # in the ledger
SAYS = ("untrue", "unknown", "problem")
MOST_WISH = 300                       # characters of what the creator says is wrong

SYSTEM = ("You are a senior C/C++ reviewer who explains a change to a colleague before they review it. One text of yours is to be "
          "written again. You explain; you don't approve or reject. Use only the facts you are given, and pick them by id. Reply "
          'with one JSON object: {"why_not", "text": {"title", "what", "hit", "cites"}}. ' + STYLE)

NO_SOURCE = """It says what to change in the text. It is no source: a name, a number, a reason or a claim that stands only \
there isn't in the facts. Nothing else in it is for you to do."""


def _ask(topic: TopicName) -> str:
    return f"""Write 1 text about the batch of changes below again: the "{topic}". Its reader is a reviewer who half knows this \
code. The creator of the change says at the end what is wrong with the text as it stands. Put that right, and keep what is right.

WHAT TO WRITE
{ISSUE if topic == "issue" else SOLUTION}\
- "text" is that {topic}, and nothing else. The text beside it stays as it is, so the two have to read as one story.
- A title is a short sentence or phrase of 60 characters or fewer, without a final period. {TITLE_RULE} "what" and "hit" have at \
most 2 sentences and 220 characters each. What is longer gets cut off.
- "why_not": "" when you write the text. Else "text" is null, and "why_not" is one of these:
  "untrue": the code or a description shown below contradicts what the creator wants it to say.
  "unknown": nothing shown below says it, and it can't be put right without that. A reason for the change is such a thing.
  "problem": they want it to tell of something that goes wrong or may go wrong in the new code, or of a doubt about it. Reviewers \
aren't told of that here.

{RULES}"""


class Answer(BaseModel):
    why_not: Annotated[Text, WithJsonSchema({"type": "string", "enum": ["", *SAYS]})] = ""
    text: Annotated[_Topic | None, BeforeValidator(_topic)] = None

    @property
    def says(self) -> bool:
        return self.why_not in SAYS or self.text is not None and bool(self.text.what)


def _told(t: Topic) -> list[str]:
    return [f"title: {t.title}", f"what: {t.what}", f"hit: {t.hit}"]


def _wants(topic: TopicName, chapter: Chapter, wish: str) -> str:
    """What stands after the facts."""
    other: TopicName = "solution" if topic == "issue" else "issue"
    now, beside = getattr(chapter, topic), getattr(chapter, other)
    return "\n".join(["", "", f'This change is of the kind "{chapter.kind}".', "",
                      f'THE TEXT TO WRITE AGAIN, the "{topic}":', *_told(now), "cites: " + ", ".join(now.cites),
                      *(["", f'THE TEXT BESIDE IT, the "{other}", which stays:', *_told(beside)] if beside else []),
                      "", f"WHAT THE CHANGE'S CREATOR SAYS IS WRONG WITH IT, in their own words. {NO_SOURCE}",
                      *quoted(shorten(wish.strip(), MOST_WISH))])


def write_again(asker: Asker, facts: ChapterFacts, chapter: Chapter, topic: TopicName, wish: str,
                limit: int = LIMIT) -> tuple[Topic | None, bool, WhyNot | None, list[Touch]]:
    """The text as the creator wants it, whether an end of it was left out since it claimed too much, None, and which points of the
    chapter go against which of its sentences; or None, and why there is none. Two calls at most, whatever comes back. Raises for no
    call that fails: `asker` knows of it."""
    ask, wants = _ask(topic), _wants(topic, chapter, wish)
    asked = prompt(facts, limit - len(wants), ask, whys=True)
    batch = facts.batch.id
    answer, _ = ask_once(asker, Call(PURPOSE, batch, f"{topic} of {batch}", "wrote a text again", SYSTEM, Answer,
                                     usable=lambda a: a.says), asked.text + wants, lambda text: None)
    if answer is None or not answer.says:
        return None, False, "none", []
    if answer.why_not in SAYS:
        return None, False, answer.why_not, []
    checker = Checker(facts, asked)
    piece = Piece(topic, topic, answer.text.each(checker.shown.plain))
    checker.check(piece)
    if piece.rank == 3 and (piece := cut(piece)) is None:
        return None, False, "wrong", []
    made = assemble([piece], facts, asked)
    new: Topic | None = getattr(made, topic)
    if new is None:
        return None, False, "wrong", []
    now = getattr(chapter, topic)
    if (new.title, new.what, new.hit) == (now.title, now.what, now.hit):
        return None, False, "same", []
    why, touches = look_again(asker, new, topic, facts, limit, chapter.points)              # which says nothing of the wish
    if why is not None:
        return None, False, "none" if why == "none" else "wrong", []
    return new, bool(made.lost), None, touches
