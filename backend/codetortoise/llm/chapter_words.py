"""Word rules for the sentences of a chapter (spec 2026-12-24-guided-read §7): which words make a claim that needs a fact.
They look at words, not grammar, one rule a row, so that a reader can check them. What they can't see, such as a sentence
that misreads the code, is for the trial to find."""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

_WHO = r"callers?|readers?|users?|functions?|code|places?|files?"

# ------------------------------------------------------------------ what a claim is made of
# what callers do with a result: the verb -> what each listed handling says of it. A handling that isn't here can't tell.
HANDLED: dict[str, dict[str, bool]] = {
    r"check(s|ed|ing)?|compar(e|es|ed|ing)|test(s|ed|ing)?": {"compared": True, "ignored": False},
    r"ignor(e|es|ed|ing)|discard(s|ed|ing)?|drop(s|ped|ping)?|throw(s|ing|n)?( away)?":
        {"ignored": True, "compared": False, "returned": False, "stored": False, "used": False},
    r"return(s|ed|ing)?|pass(es|ed|ing)?|forward(s|ed|ing)?|propagat(e|es|ed|ing)":
        {"returned": True, "ignored": False, "compared": False},
    r"stor(e|es|ed|ing)|sav(e|es|ed|ing)|keep(s|ing)?":
        {"stored": True, "ignored": False, "compared": False, "returned": False},
    r"handl(e|es|ed|ing)|us(e|es|ed|ing)|cop(e|es|ed|ing)( with)?":
        {"ignored": False, "compared": True, "returned": True, "stored": True, "used": True},
}
_USE = r"read(s|ing)?|call(s|ed|ing)?|us(e|es|ed|ing)|check(s|ed|ing)?|handl(e|es|ed|ing)|set(s|ting)?" \
       r"|writ(e|es|ing|ten)|touch(es|ed|ing)?|reset(s|ting)?|clear(s|ed|ing)?|initiali[sz](e|es|ed|ing)" \
       r"|depend(s|ed|ing)? on|look(s|ed|ing)? at|notic(e|es|ed|ing)|see(s|n|ing)? the new"
# what callers do besides. "get", "reach", "go through" and a plain "see" are left out: "every caller gets it" is ordinary prose
_ANY_USE = "|".join([_USE, r"send(s|ing)?|sent|treat(s|ed|ing)?|retr(y|ies|ied|ying)", *HANDLED])
# the words that may stand between who does something and the verb; code in backticks is blanked to x's
_LINK = (r"(?: (?:of|in|from|outside|that|which|who|now|still|already|also|else|ever|yet|them|it|is|are|\w+ly|tests|x+|this batch"
         r"|here|shown|listed"
         r"|(?:the )?(?:other |parsed |listed |shown |\d+ |two |three |four )*(?:code|callers|readers|places|users|functions)))*")
_KNOWN = r"(?:(?:the|its|their|other|existing|current|known|listed|shown|parsed|\d+|two|three|four) )*"

# ------------------------------------------------------------------ the rules: name -> words
RULES: dict[str, re.Pattern] = {name: re.compile(words, re.I) for name, words in {
    # who a claim is about. "nobody" claims something by itself; the others only as the subject of a verb of use
    "nobody": rf"\b(?:nobody|no[ -]one|nowhere|anywhere|none(?! of (?!them\b|{_KNOWN}(?:{_WHO})\b)))\b",
    "nothing": r"\b(?:nothing|anyone|anybody)\b",
    "no one": rf"\bno {_KNOWN}(?:{_WHO})\b",
    "everyone": rf"\b(?<!not )(?:every|each|all|both)(?: of)? (?:{_KNOWN}(?:{_WHO})|them)\b",
    "only one": rf"\b(?:the only|only one) {_KNOWN}(?:{_WHO})\b",
    # a claim about every time: only right after who it is about, or as "is never called"
    "ever": r"\b(always|never)\b",
    "who ever": rf"\b(?:{_WHO}) (?:always|never)\b",
    "ever used": r"\b(?:always|never) (called|read|used|written|set|reset|cleared|changed|checked|handled|ignored)\b(?! by\b)",
    # a sentence that limits itself to what was shown makes no claim about the rest
    "limited": r"\b(listed|shown|in this batch|parsed code|this review has read|(nothing|nobody|no one|none|no code) here)\b",
    "others": r"\b(else|other)\b",
    "except": r"\b(except|apart from|besides|other than|but for)\b",
    "tests": r"\b(tests?|testing)\b(?! (the|it|its|for|whether|if|this|that|x+)\b)",
    "not tests": r"\b(outside|apart from|except( in)?|not counting)( the)? tests?\b",
    # "No code outside tests calls it, so only tests can notice": what tests may do, not what they do
    "tests may": r"\bonly (the )?tests? (can|could|may|might|would)\b|\b(whether|if) (any |the |a )?tests?\b",
    # "`f` has no callers" says that nothing calls it
    "has none": r"\b(has|have|had|there( is| are|'s)) ((still|now|yet|also|\w+ly) )?$",
    # what was, and what is new
    "past": r"\b(returned|gave back|gave|came back)\b",
    "before": r"\b(before|previously|earlier|used to|until now|so far|old)\b",
    "negative": r"\b(never|not|nothing|no|without)\b|n't\b",
    "new": r"\bnew (\w+ )?(value|result|error|return|outcome|status)s?\b(?! (statement|path|handling|check|counter))"
           r"|\b(never|couldn't|could not) (\w+ )?return(ed)?\b|\bfor the first time\b",
    # a sentence that leaves it open
    "unsure": r"\b(unknown|unclear|whether|how|if|may|might|not known|isn't known|don't know|can't tell)\b",
}.items()}
_KINDS = (("only one", "one", _ANY_USE), ("everyone", "every", _ANY_USE), ("nobody", "none", _ANY_USE),
          ("no one", "none", _ANY_USE), ("nothing", "none", _USE))

# the result, as a claim about callers names it, up to two words after the verb
_RESULT = re.compile(r"(?: \w+){0,2}? (?:results?|returned|errors?|failures?|refusals?|status|values?|it|x+|-\d)\b", re.I)

# "`f` ignores the result": the verbs that a known handling contradicts, and how such a sentence goes on
_DOES = r"(?:\(\))? (?:(?:\w+ly|now|still|already|also) )?"
_DENIES = {"compared": r"(?:ignores|discards|drops|throws away) (?:the result|the return value|VALUE)"
                       r"(?= ?(?:[,.;:!]|$|and\b|but\b|OF))"
                       r"|throws (?:the result|the return value|VALUE) away\b",
           "ignored": r"(?:checks|compares|tests) (?:the result|the return value|VALUE)\b(?! of\b(?<! OF))"}

# how a sentence starts that goes on from the one before it
_LEANS = re.compile(
    r"(?:(?:and|but|or|if|when|once|while|because|since|after|before|in|for|as|by|until|unless|with|without|even|only|at|from|on"
    r"|of|to|all|both|each|some|most|none|neither|either|one) )*(?:it|its|itself|this|that|they|their|them|these|those|such)\b"
    r"|(?:so|then|otherwise|else|thus|therefore|hence|instead|however|but|and|or|nor|yet|still|also|both|neither|either|similarly"
    r"|likewise|consequently|meanwhile|afterwards?|again|here|another|one|which|as a result|for example|for instance|in turn"
    r"|(?:only|even|just|and|but|or) (?:so|then)|if (?:so|not)"
    r"|the (?:others?|same|former|latter|rest|first|second|third|last))\b", re.I)
READ = "in the code this review has read"

_CODE = re.compile(r"`([^`]*)`")
_QUOTE = re.compile(r'"([^"]*)"|“([^”]*)”')
_END = re.compile(r"[.?!…]+[\"')\]”’]*(?=\s|$)")
_LAST = re.compile(r"([.?!…]+[\"')\]”’]*)$")
_CALLED = re.compile(r"\s*\((?:\s*(?:…|\.\.\.)\s*)?\)$")              # `f()` and `f(…)` name f
_NAMED = re.compile(r"[&*]*(?:\w+(?:\[\w*\])?(?:->|\.))*((?:\w+::)*~?[^\W\d]\w*)")      # `st->tx` names tx, `Tx::reset` all of it

_NUMBER = re.compile(r"(?<![\w.])(?<!\+\+)((?<![\w)\]])[-−])?(0[xX][0-9a-fA-F]+|\d+(?:,\d{3})*(?:\.\d+)?)")
_SIZED = re.compile(r"\b\w*?int(8|16|32|64)")                        # uint32_t shows 32
_LINES = re.compile(r"\blines? \d+(?:(?:,| to| and|, and|-|–) ?\d+)*", re.I)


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


def in_code_read(sentence: str) -> str:
    """The sentence, limited to what was read."""
    m = _LAST.search(sentence)
    if m is None:
        return f"{sentence.rstrip(' ,;:')}, {READ}."
    return f"{sentence[:m.start()].rstrip(' ,;:')}, {READ}{m.group(1)}"


def leans(sentence: str) -> bool:
    """Whether a sentence needs the one before it: "It returns -2", "If that happens, …", "The second …"."""
    return _LEANS.match(mask(sentence).lstrip("\"'([“‘* ")) is not None


def code_in(text: str) -> list[str]:
    """What stands in backticks, `f()` as `f`."""
    return [_CALLED.sub("", c.strip()) for c in _CODE.findall(text)]


def names_in(text: str) -> list[str]:
    """The functions, fields and variables named in backticks, as qualified as they are given; expressions name nothing."""
    return [m.group(1) for c in code_in(text) if (m := _NAMED.fullmatch(c))]


def is_named(given: str, full: str) -> bool:
    """Whether a name as given can mean the one with this full name: a scope that is given has to be its own."""
    return given == full or full.endswith("::" + given)


@dataclass
class Claim:
    """What a sentence says of all code."""
    kind: str                         # "none", "every", "one"; "ever": always or never, which is never held against places
    word: str                         # the word that makes it one
    verb: str = ""                    # what they do, right after who they are; "" when that is no verb of use
    rest: str = ""                    # what follows the verb, to the end of its clause
    not_tests: bool = False           # it leaves tests out: "no code outside tests"


def claims(sentence: str) -> list[Claim]:
    """The claims a sentence makes about all code. Who it is about has to be the subject of the verb: only linking words may
    stand between them, no comma and no "but"."""
    bare = mask(sentence)
    out = []
    for rule, kind, verbs in _KINDS:
        for m in RULES[rule].finditer(bare):
            after = bare[m.end():]
            v = re.match(rf"{_LINK} ({verbs})\b([^,;:]*)", after, re.I)
            if v and re.search(r"\boutside( the)? $", after[:v.start(1)]):     # the "tests" of "outside tests" is no verb
                v = None
            own = re.search(r"\boutside( the)? tests?,? $", bare[:m.start()], re.I) or \
                RULES["not tests"].search(after[:v.end()] if v else re.split(r"[,;:]", after)[0])
            who = re.search(r"\b(call|read)ers?$", m.group(), re.I) if rule == "no one" else None
            if v:
                out.append(Claim(kind, m.group(), v.group(1), v.groups()[-1], own is not None))
            elif who and RULES["has none"].search(bare[:m.start()]):
                out.append(Claim(kind, m.group(), who.group(1) + "s", "", own is not None))
            elif rule == "nobody":
                out.append(Claim(kind, m.group()))
    if m := RULES["ever used"].search(bare):
        out.append(Claim("none" if m.group().lower().startswith("never") else "ever", m.group(), m.group(1), bare[m.end():]))
    if m := RULES["who ever"].search(bare):
        out.append(Claim("ever", m.group()))
    return out


def handled(claim: Claim, handlings: Iterable[str]) -> list[bool | None] | None:
    """For a claim on what callers do with a result: whether each listed handling is that, None where it can't tell. None
    at all when the claim is about something else."""
    says = next((says for verb, says in HANDLED.items() if re.fullmatch(verb, claim.verb, re.I)), None)
    if says is None or not _RESULT.match(claim.rest):
        return None
    return [says.get(h.split()[0]) for h in handlings]


def speaks_of_handling(sentence: str) -> bool:
    """Whether a sentence tells what is done with a result."""
    return any(_RESULT.match(m.group("rest")) for m in re.finditer(rf"\b(?:{'|'.join(HANDLED)})\b(?=(?P<rest>.*))", mask(sentence),
                                                                  re.I))


def denies(sentence: str, label: str, handling: str, about: str, values: Iterable[str], here: bool) -> bool:
    """Whether a sentence says of a listed caller, right after its name, that it ignores a result it compares, or checks one
    it ignores. `about`: the function whose result it is; `here`: a sentence starting with "It" is about this caller."""
    verb = _DENIES.get(handling.split()[0])
    if verb is None:
        return False
    s = re.sub(rf" of (?:the )?`{re.escape(about)}(?:\(\))?`", " OF", sentence)
    for v in values:
        s = re.sub(rf"`{re.escape(v)}`|(?<![\w.-]){re.escape(v)}(?![\w.])", "VALUE", s)
    who = rf"`{re.escape(label)}(?:\(\))?`" + ("|^It\\b" if here else "")
    return re.search(rf"(?:{who}){_DOES}(?:{verb})", s) is not None


def numbers(text: str) -> list[tuple[str, float]]:
    """The numerals of a text as written, and their values: 0x40 is 64. Spelled-out counts are ordinary prose (R29)."""
    out = []
    for m in _NUMBER.finditer(text):
        n = m.group(2).replace(",", "")
        value = float(int(n, 16)) if n[:2].lower() == "0x" else float(n)
        out.append((m.group(), -value if m.group(1) else value))
    return out


def numbers_shown(text: str) -> set[float]:
    """The values that code and facts show: `return -2` shows -2, not 2."""
    return {n for _, n in numbers(text)} | {float(n) for n in _SIZED.findall(text)}


def lines_named(text: str) -> tuple[str, set[int]]:
    """A text without its line numbers, "lines 14 to 16", and those numbers."""
    found = [int(n) for m in _LINES.finditer(text) for n in re.findall(r"\d+", m.group())]
    return _LINES.sub(" ", text), set(found)
