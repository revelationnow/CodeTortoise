"""House style for LLM-written analysis: the Microsoft Writing Style Guide, and one Diátaxis mode per output.

The rules go into the prompts; `check_style` verifies the ones a program can check reliably, so text that breaks them
is dropped in favour of the deterministic text. Voice and tense stay prompt-only (no reliable check).
"""
from __future__ import annotations

import re

STYLE = ("Write for the reviewer following the Microsoft Writing Style Guide: address the reader as \"you\", use active "
         "voice and present tense, keep sentences to 25 words or fewer, use plain words and natural contractions, write "
         "numbers as numerals, and write code names exactly as they appear. Never use \"please\", \"simply\", \"just\", "
         "\"easy\", \"e.g.\", \"i.e.\", \"etc.\" or exclamation marks.")

MODES = {
    "explanation": ("Diátaxis mode: explanation. Say why this happens and what follows from it, with the context a "
                    "reviewer needs. Don't give instructions or steps."),
    "how-to": ("Diátaxis mode: how-to guide. Each verification step is one action that starts with an imperative verb "
               "(for example \"Check\", \"Run\", \"Confirm\"), in the order a reviewer does them."),
    "headline": "Headline: 8 words or fewer, sentence case, no final period.",
}

LONG_SENTENCE = "sentence over 30 words"
_CODE = re.compile(r"`[^`]*`")
_BANNED = re.compile(r"\b(please|simply|just|easy|easily)\b|\be\.g\.|\bi\.e\.|\betc\.|(?<=\w)!(?=\s|$)", re.I)
_SENTENCE = re.compile(r"(?<=[.?!])\s+")
_NOT_VERBS = {"the", "a", "an", "this", "that", "these", "those", "it", "its", "you", "we", "i", "there", "if", "when",
              "each", "every", "all", "some", "no"}

# our names for things, which a reader never sees (spec 2026-12-24-guided-read §1), and the ids of our lists
_OURS = {"thread": "thread", "threads": "thread", "story": "story", "stories": "story", "piece": "piece",
         "pieces": "piece", "flow": "flow", "flows": "flow", "part": "part", "parts": "part"}
_INTERNAL = re.compile(r"\b(?:[SPTXEL]\d+|(?i:" + "|".join(_OURS) + r"))\b(?!(?<=[Pp]art) of\b)")    # "part of" is plain English
# our names for what a model was given: "The facts don't say why" tells a reader of something they have never seen
_GIVEN = r"(?i:given|listed|provided|supplied|known|shown|above|below|available|whole|same)"
_THE = r"(?i:the|these|those|this|that|your|my|an?|each|every|no|any)"
_PROMPT = re.compile(rf"\b(?:(?:{_THE} )?(?:{_GIVEN} )*(?:[A-Z]\d* )?(?i:facts(?: lists?)?|fact lists?)"
                     rf"|{_THE} (?:{_GIVEN} )*[A-Z]\d* fact"
                     rf"|(?i:the|these|this|that|your|my) (?:{_GIVEN} )*(?i:prompt)"
                     r"|(?i:parsed (?:code|files?|sources?)))\b")
_SAME = {"fact": {"fact", "facts"}, "prompt": {"prompt", "prompts"}, "parsed": {"parsed"}}       # one of them in the change
_PROMPT_WORD = re.compile(r"fact|prompt|parsed", re.I)
_TOKEN = re.compile(r"\w+")
_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")          # the words of an identifier: DMAThread_start


def internal_words(text: str, shown: str) -> list[str]:
    """The words in `text` that only we would use: ids of our lists (S1, P4), thread, story, piece, flow or part, and "the
    facts", "the prompt" or "parsed code", each as written, once. One that `shown` uses is the change's own: a register P4 there, or
    thread_start. `shown` is the code and the people's words the model saw, never our instructions."""
    tokens = set(_TOKEN.findall(shown))
    words = {w.lower() for t in tokens for w in _WORD.findall(t)}
    own = {_OURS[w] for w in words if w in _OURS} | ({"thread"} if "pthread" in words else set())
    return list(dict.fromkeys([*(w for w in _INTERNAL.findall(text)
                                 if (_OURS[w.lower()] not in own if w.lower() in _OURS else w not in tokens)),
                               *(w for w in _PROMPT.findall(text) if not words & _SAME[_PROMPT_WORD.search(w).group().lower()])]))


def is_about_prompt(word: str) -> bool:
    """Whether an internal word is only our name for the prompt. The sentence is true all the same, so it is a slip of style."""
    return _PROMPT.fullmatch(word) is not None


def check_style(text: str, mode: str) -> list[str]:
    """The checkable style problems in `text` written in `mode` ("explanation", "how-to" or "headline")."""
    prose = _CODE.sub("code", text)
    problems = [f"avoid {m.group(0)!r}" for m in _BANNED.finditer(prose)]
    if any(len(s.split()) > 30 for s in _SENTENCE.split(prose.strip())):
        problems.append(LONG_SENTENCE)
    if mode == "headline":
        if prose.rstrip().endswith("."):
            problems.append("headline ends with a period")
        if len(prose.split()) > 8:
            problems.append("headline over 8 words")
    if mode == "how-to":
        first = prose.split()[0].strip(",:").lower() if prose.split() else ""
        if (not first.isalpha() or first in _NOT_VERBS or first.endswith(("ing", "ed"))
                or (first.endswith("s") and not first.endswith("ss") and first != "focus")):
            problems.append("step does not start with an imperative verb")
    return problems
