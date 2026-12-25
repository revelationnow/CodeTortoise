"""Word rules for the sentences of a chapter (spec 2026-12-24-guided-read §7): which words make a claim that needs a fact.
They look at words, not grammar, one rule a row, so that a reader can check them. What they can't see, such as a sentence
that misreads the code, is for the trial to find."""
from __future__ import annotations

import re
from collections.abc import Iterable, Iterator

_WHO = r"callers?|readers?|users?|functions?|code|places?|files?"

# ------------------------------------------------------------------ the rules: name -> words
RULES: dict[str, re.Pattern] = {name: re.compile(words, re.I) for name, words in {
    # a claim about everyone, by what it says of them
    "no one": rf"\b(nobody|no[ -]one|nowhere|none|anyone|anybody|anywhere|no( (other|existing|current|known))* ({_WHO}))\b",
    "everyone": rf"\b(every|each|all|both)( of)?( (the|its|their|other|existing|current|known))* ({_WHO})\b",
    "only one": rf"\b(the only|only one)( (other|existing|current|known))* ({_WHO})\b",
    # a claim about every time; it is one about all code only beside `who`, or as "is never called"
    "ever": r"\b(always|never)\b",
    "who": rf"\b({_WHO}|calls)\b",
    "ever used": r"\b(always|never) (called|read|used|written|set|reset|cleared|changed|checked|handled|ignored)\b",
    # what the claim is about
    "calls": r"\b(calls?|called|calling)\b",
    "reads": r"\b(reads?|reading|looks? at)\b",
    "others": r"\b(else|other)\b",
    "except": r"\b(except|apart from|besides|other than|but for)\b",
    "tests": r"\b(tests?|testing)\b(?! (the|it|its|for|whether|if|this|that|x+)\b)",
    "not tests": r"\b(outside|apart from|except( in)?|not counting)( the)? tests?\b",
    "not": r"\bnot\b|n't\b|\bcannot\b",
    # what was, and what is new
    "past": r"\b(returned|gave back|gave|came back)\b",
    "before": r"\b(before|previously|earlier|used to|until now|so far|old)\b",
    "negative": r"\b(never|not|nothing|no|without)\b|n't\b",
    "new": r"\bnew (\w+ )?(value|result|error|return|outcome|status)s?\b(?! (statement|path|handling|check|counter))"
           r"|\b(never|couldn't|could not) (\w+ )?return(ed)?\b|\bfor the first time\b",
    # a sentence that leaves it open
    "unsure": r"\b(unknown|unclear|whether|how|if|may|might|not known|isn't known|don't know|can't tell)\b",
}.items()}

# what a caller does with a result: verb -> what each listed handling says of it. A handling that isn't here can't tell.
HANDLED: list[tuple[re.Pattern, dict[str, bool]]] = [
    (re.compile(r"\b(check|compar|test)(s|es|ed|e|ing)?\b", re.I), {"compared": True, "ignored": False}),
    (re.compile(r"\b(ignor|discard|drop|throw)(s|es|ed|e|ing|n)?\b", re.I),
     {"ignored": True, "compared": False, "returned": False, "stored": False, "used": False}),
    (re.compile(r"\b(return|pass|forward|propagat)(s|es|ed|e|ing)?\b", re.I),
     {"returned": True, "ignored": False, "compared": False}),
    (re.compile(r"\b(stor|sav|keep)(s|es|ed|e|ing)?\b", re.I),
     {"stored": True, "ignored": False, "compared": False, "returned": False}),
    (re.compile(r"\b(handl|us|cop)(es|ed|e|ing)\b", re.I),
     {"ignored": False, "compared": True, "returned": True, "stored": True, "used": True}),
]
# the result, as such a sentence names it; a value in backticks is blanked to x's
_RESULT = re.compile(r"\b(results?|returns?|returned|errors?|failures?|refusals?|status|values?|it|x+)\b|-?\d", re.I)

# "nothing" is no claim as the object of a plain verb: after one of these words, or any other in -s or -ed
_OBJECT_AFTER = set("do did send sent tell told get got give gave write wrote read return cost say said mean meant learn see saw "
                    "find found lose lost make made know change them you it us".split())
_NOT_A_VERB = set("is was has as this thus always unless whereas besides callers readers users functions places files there's "
                  "it's that's what's perhaps sometimes calls".split())

_CODE = re.compile(r"`([^`]*)`")
_QUOTE = re.compile(r'"([^"]*)"|“([^”]*)”')
_END = re.compile(r"[.?!…]+[\"')\]”’]*(?=\s|$)")
_LAST = re.compile(r"([.?!…]+[\"')\]”’]*)$")
_CALLED = re.compile(r"\s*\((?:\s*(?:…|\.\.\.)\s*)?\)$")              # `f()` and `f(…)` name f
_NAMED = re.compile(r"[&*]*(?:\w+(?:\[\w*\])?(?:->|\.))*((?:\w+::)*~?[^\W\d]\w*)")      # `st->tx` names tx, `Tx::reset` all of it

_NUMBER = re.compile(r"(?<![\w.])(?<!\+\+)((?<![\w)\]])[-−])?(0[xX][0-9a-fA-F]+|\d+(?:,\d{3})*(?:\.\d+)?)")
_SIZED = re.compile(r"\b\w*?int(8|16|32|64)")                        # uint32_t shows 32
_WORDS = {w: i for i, w in enumerate("two three four five six seven eight nine ten eleven twelve".split(), 2)}
_WORD = re.compile(rf"\b({'|'.join(_WORDS)})\b", re.I)


# ------------------------------------------------------------------ reading a text
def mask(text: str) -> str:
    """The text with its code and quotations blanked out, each to its own length: no word in them is a claim."""
    for r in (_CODE, _QUOTE):
        text = r.sub(lambda m: "x" * len(m.group()), text)
    return text


def sentences(text: str) -> list[str]:
    """Its sentences, each with its end mark; one inside code or a quotation ends nothing."""
    out, start = [], 0
    for m in _END.finditer(mask(text)):
        out.append(text[start:m.end()].strip())
        start = m.end()
    return [s for s in (*out, text[start:].strip()) if s]


def in_parsed_code(sentence: str) -> str:
    """The sentence, limited to what was read."""
    m = _LAST.search(sentence)
    if m is None:
        return f"{sentence.rstrip(' ,;:')}, in the parsed code."
    return f"{sentence[:m.start()].rstrip(' ,;:')}, in the parsed code{m.group(1)}"


def code_in(text: str) -> list[str]:
    """What stands in backticks, `f()` as `f`."""
    return [_CALLED.sub("", c.strip()) for c in _CODE.findall(text)]


def names_in(text: str) -> list[str]:
    """The functions, fields and variables named in backticks, as qualified as they are given; expressions name nothing."""
    return [m.group(1) for c in code_in(text) if (m := _NAMED.fullmatch(c))]


def is_named(given: str, full: str) -> bool:
    """Whether a name as given can mean the one with this full name: a scope that is given has to be its own."""
    return given == full or full.endswith("::" + given)


def quantity(sentence: str) -> tuple[str, str]:
    """What a sentence claims of all code, "none", "every" or "one", and the word that does; ("", "") when it doesn't."""
    bare = mask(sentence)
    for kind, rule in (("one", "only one"), ("every", "everyone"), ("none", "no one")):
        if m := RULES[rule].search(bare):
            return kind, m.group()
    words = re.findall(r"[\w'’]+|[^\w\s]", bare.lower().replace("’", "'"))
    for i, w in enumerate(words):
        last = words[i - 1] if i else ""
        if w == "nothing" and not (last in _OBJECT_AFTER or last.endswith(("s", "ed")) and last not in _NOT_A_VERB):
            return "none", w
    m = RULES["ever used"].search(bare) or RULES["who"].search(bare) and RULES["ever"].search(bare)
    return ("none" if "never" in m.group().lower() else "every", m.group()) if m else ("", "")


def handled(sentence: str, handlings: Iterable[str]) -> Iterator[bool | None] | None:
    """For a sentence on what callers do with a result: whether each listed handling is that, None where it can't tell.
    None at all when the sentence is about something else."""
    bare = mask(sentence)
    for verb, says in HANDLED:
        m = verb.search(bare)
        if m and _RESULT.search(bare, m.end()):
            return (says.get(h.split()[0]) for h in handlings)
    return None


def numbers(text: str) -> list[tuple[str, float]]:
    """The numbers of a text as written, and their values: 0x40 is 64, "two" is 2."""
    out = []
    for m in _NUMBER.finditer(text):
        n = m.group(2).replace(",", "")
        value = float(int(n, 16)) if n[:2].lower() == "0x" else float(n)
        out.append((m.group(), -value if m.group(1) else value))
    return out + [(m.group(), float(_WORDS[m.group().lower()])) for m in _WORD.finditer(text)]


def numbers_shown(text: str) -> set[float]:
    """The values that code and facts show; a spelled-out word in them counts too."""
    # `return -2` shows -2, not 2; what a sentence may say of it is -2
    return {n for _, n in numbers(text)} | {float(n) for n in _SIZED.findall(text)}
