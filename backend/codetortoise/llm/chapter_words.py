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
         r"|here|shown|listed|this review has read"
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
    "who ever": rf"\b(?P<who>{_WHO}) (?:always|never)\b",
    "ever used": r"\b(?:always|never) (called|read|used|written|set|reset|cleared|changed|checked|handled|ignored)\b(?! by\b)",
    # a sentence that limits itself to what was shown makes no claim about the rest
    "limited": r"\b(listed|shown|in this batch|parsed code|this review has read|(nothing|nobody|no one|none|no code) here)\b",
    "others": r"\b(else|other)\b",
    "except": r"\b(except|apart from|besides|other than|but for)\b",
    "tests": r"\b(tests?|testing)\b(?! (the|it|its|for|whether|if|this|that|x+)\b)",
    "not tests": r"\b(outside|apart from|except( in)?|not counting)( the)? tests?\b",
    # "No code outside tests calls it, so only tests can notice": what tests may do, not what they do
    "tests may": r"\bonly (the )?tests? (can|could|may|might|would)\b|\b(whether|if) (any |the |a )?tests?\b",
    "leaves out tests": r"^\W*(outside|apart from|not counting)( of)?( the)? tests?\b|, (in the code )?outside( the)? tests?\W*$"
                        r"|, in the code outside( the)? tests?\b",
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

# "Nobody says why", "The reason is given nowhere": about what people wrote, not about code (R45)
_TELLS = r"(?:(?:say|explain|tell|state|mention|document|describe|give)s?" \
         r"|said|explained|told|stated|mentioned|documented|described|gave|given)"
_TOLD = r"(?:said|explained|told|stated|mentioned|documented|described|given)"
_WHAT = r"(?:why|what|how|whether|when|where|which|(?:the|a|any) reasons?)\b"
_TELLING = re.compile(rf" (?:(?:has|have|had) )?(?:ever )?{_TELLS} (?:us |you |the reader )?{_WHAT}"
                      rf"|(?: (?:else|in \w+ \w+))? (?:do|does|did) (?:the |its |this |any )?\w+ (?:ever )?{_TELLS} {_WHAT}"
                      rf"| (?:is|are|was|were) (?:the|a|any) reasons? (?:[^,;:]* )?{_TOLD}\b"
                      rf"| (?:is|was) (?:it )?{_TOLD} {_WHAT}", re.I)
_TELLING_BEFORE = re.compile(rf"\breasons?(?: [^,;:]*)? (?:is|are|was|were)(?:n't| not)? {_TOLD} $", re.I)
_TELLS_WHERE = re.compile(rf"\b{_TELLS} $", re.I)
# "Nobody says why or calls `f`" claims the second all the same; "why it stops and returns" and "whether it stops or returns"
# go on with what isn't said
_AND_USES = re.compile(rf"\b(?:or|nor) (?:(?:\w+ly|ever|even|also|now|then|still) )*(?P<verb>{_ANY_USE})\b"
                       r"(?=(?P<rest>[^,;:]*))", re.I)
# where "outside tests" goes: behind who a claim is about, "every caller of `f`"; and behind "never called"
_WHOSE = re.compile(rf"(?: else)?(?: of (?:x+|them\b|{_KNOWN}(?:{_WHO})\b(?: of x+)?))?", re.I)
_CALLED_AT = re.compile(r"(?: (?:again|yet|now|anymore|directly))?(?=[.,;:!?)]|$| (?:and|but|so|because)\b)", re.I)

# the result, as a claim about callers names it, up to two words after the verb
_RESULT = re.compile(r"(?: \w+){0,2}? (?:results?|returned|errors?|failures?|refusals?|status|values?|it|x+|-\d)\b", re.I)

# "`f` ignores the result": the verbs that a known handling contradicts, and how such a sentence goes on
_DOES = r"(?:\(\))? (?:(?:\w+ly|now|still|already|also) )?"
_DENIES = {"compared": r"(?:ignores|discards|drops|throws away) (?:the result|the return value|VALUE)"
                       r"(?= ?(?:[,.;:!]|$|and\b|but\b|OF))"
                       r"|throws (?:the result|the return value|VALUE) away\b",
           "ignored": r"(?:checks|compares|tests) (?:the result|the return value|VALUE)\b(?! of\b(?<! OF))"}

_THOSE_OF = re.compile(r"\b(?:(?:callers?|readers?|users?|calls?) of|calls? to) $", re.I)

# words that may tie a sentence to the one before it, or limit that one: "This happens only when …", "The exception is …"
_TIES = re.compile(
    r"\b(?:it|its|itself|this|that|they|their|theirs|them|these|those|such|same|so|then|thus|therefore|hence|otherwise|else"
    r"|only|unless|except(?:ion|ions|ing)?|but|yet|however|though|although|nevertheless|nonetheless|despite|instead|rather|still"
    r"|even|when(?:ever)?|while|if|until|once|where|provided|as long as|in (?:that|this|which) case|apart from|besides|other than"
    r"|without|unlike|also|too|again|anymore|no longer|not|n't|never|here|there|which|both|neither|either|another|others?"
    r"|the (?:first|second|third|last|former|latter|rest|one))\b|n't\b", re.I)
# a closing ", so …" says what follows from the sentence itself, unless it has a condition of its own
_SO = re.compile(r", so (?!far\b)(?:(?!\b(?:unless|except\w*|if|when|while|until|but|however|though|although)\b)[^,;:])*$", re.I)
# what a gap may not speak of: the code shown, and what isn't there
_ABSENT = (r"\b(?:nothing|nobody|no \w+)\b[^.;]{0,40}?\b(?:here|shows?|shown|visible)\b"
           r"|(?:\bnot|n't|\bnever) (?:\w+ )?(?:shown|visible|included|listed|seen)\b")
_NOT_THERE = re.compile(_ABSENT, re.I)
_OF_CODE_SHOWN = re.compile(rf"{_ABSENT}|\bexcerpts?\b|\bvisible\b|\bcode (?:that is |that's )?(?:shown|here|above|below)\b"
                            r"|\bnothing in the code\b|\b(?:code|comments?|here) (?:doesn't|don't|does not|do not|never) "
                            r"(?:say|show|tell|explain)", re.I)
# "whether other code relies on it": code answers that. "Whether callers should retry" is a matter of intent
_CODE_ANSWERS = re.compile(rf"\b(?:whether|if|which|what|how many) (?:any |other |another |the |its |existing )*"
                           rf"(?:{_WHO}|callers?|tests?|anyone|anybody|anything|something)(?: (?:else|outside [\w ]+?))?"
                           rf"(?: (?:still|also|now|already|ever|\w+ly))? (?:{_ANY_USE}|rel(?:y|ies) on)\b", re.I)
_DESCRIPTION = re.compile(r"\bdescriptions?\b", re.I)
_POINTS = re.compile(r"(?:Check|Look|See|Find|Search|Compare|Confirm|Read|Trace|Follow|Test)\b")
READ = "in the code this review has read"
READ_NOT_TESTS = "in the code outside tests that this review has read"
_OUR_LIMIT = re.compile(r"\bthe code(?= this review has read\b)", re.I)

_CODE = re.compile(r"`([^`]*)`")
_QUOTE = re.compile(r'"([^"]*)"|“([^”]*)”')
_END = re.compile(r"[.?!…]+[\"')\]”’]*(?=\s|$)")
_SHORT = re.compile(r"(?<![\w.])(?:e\.g|i\.e|vs|approx|cf|incl|excl|max|min|resp|ca)$", re.I)
_AND_SO_ON = re.compile(r"(?<!\w)etc$", re.I)            # "etc. Then it stops" is two sentences
_NUMBERED = re.compile(r"(?<![\w.])(?:nos?|fig|sec)$", re.I)           # "no. 3", but "The answer is no."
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
    """Its sentences, each with its end mark. One inside code or a quotation ends nothing, nor does the period of an
    abbreviation or of a list number, or an ellipsis that the sentence goes on after."""
    out, start, bare = [], 0, mask(text)
    for m in _END.finditer(bare):
        rest = bare[m.end():].lstrip()
        if m.group()[0] == "." and (_SHORT.search(bare[:m.start()]) or text[start:m.start()].strip().isdecimal()
                                    or _AND_SO_ON.search(bare[:m.start()]) and not rest[:1].isupper()
                                    or rest[:1].isdecimal() and _NUMBERED.search(bare[:m.start()])) or \
                ("…" in m.group() or ".." in m.group()) and rest[:1].islower():      # code is blanked to x's
            continue
        out.append(text[start:m.end()].strip())
        start = m.end()
    return [s for s in (*out, text[start:].strip()) if s]


def in_code_read(sentence: str, limit: str = READ) -> str:
    """The sentence, limited to what was read."""
    m = _LAST.search(sentence)
    if m is None:
        return f"{sentence.rstrip(' ,;:')}, {limit}."
    return f"{sentence[:m.start()].rstrip(' ,;:')}, {limit}{m.group(1)}"


def ties(sentence: str) -> bool:
    """Whether a sentence may lean on what stands before it, or limit that. When in doubt it does."""
    return _TIES.search(_SO.sub("", mask(sentence))) is not None


def gap_slip(text: str) -> str:
    """What is wrong with a text on what isn't known: it may only tell what a description leaves unsaid (R51)."""
    bare = mask(text)
    if _OF_CODE_SHOWN.search(bare) or _CODE_ANSWERS.search(bare):
        return 'speaks of what code shows or could answer; make it an entry of "to_check" that says where to look, or leave it out'
    if not _DESCRIPTION.search(bare):
        return 'doesn\'t say what the changelist description leaves unsaid: "The changelist description doesn\'t say why …"'
    return ""


def points(sentence: str) -> bool:
    """Whether a sentence tells where to look."""
    return _POINTS.match(sentence) is not None


def check_slip(text: str) -> str:
    """What is wrong with a text on what is worth checking: it says where to look, never that something isn't there."""
    if not points(text):
        return 'doesn\'t start with what to look at: "Check whether …"'
    if _NOT_THERE.search(mask(text)):
        return "says that something isn't shown; say only where to look"
    return ""


def our_limit(sentence: str) -> int | None:
    """Where "outside tests" goes in "in the code this review has read", when a sentence says that; None when it doesn't."""
    m = _OUR_LIMIT.search(mask(sentence))
    return m.end() if m else None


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
    at: int | None = None             # where in the sentence "outside tests" can be put; None: nowhere


def claims(sentence: str) -> list[Claim]:
    """The claims a sentence makes about all code. Who it is about has to be the subject of the verb: only linking words may
    stand between them, no comma and no "but"."""
    bare = mask(sentence)
    out = []
    found = [(rule, kind, verbs, m) for rule, kind, verbs in _KINDS for m in RULES[rule].finditer(bare)]
    found += [("ever used", "", "", m) for m in RULES["ever used"].finditer(bare)]
    starts = sorted(m.start() for *_, m in found)
    all_out = RULES["leaves out tests"].search(bare) is not None

    def leaves_out(m: re.Match) -> bool:
        """Whether a claim leaves tests out: said in it, up to the next claim or the end of its clause."""
        end = next((k for k in starts if k >= m.end()), len(bare))
        return all_out or re.search(r"\boutside( the)? tests?,? $", bare[:m.start()], re.I) is not None or \
            RULES["not tests"].search(re.split(r"[,;:]", bare[m.end():end])[0]) is not None
    for rule, kind, verbs, m in found:
        before, after = bare[:m.start()], bare[m.end():]
        if rule == "ever used":
            at = _CALLED_AT.match(after)
            out.append(Claim("none" if m.group().lower().startswith("never") else "ever", m.group(), m.group(1), after,
                             leaves_out(m), m.end() + at.end() if at else None))
            continue
        telling = kind == "none" and (_TELLING.match(after, _WHOSE.match(after).end()) or _TELLING_BEFORE.search(before)
                                      or _TELLS_WHERE.search(before) and re.match(f" {_WHAT}", after, re.I))
        if telling:
            if telling.group().lower().endswith("whether"):
                continue
            out += [Claim(kind, m.group(), u["verb"], u["rest"], leaves_out(m), m.end() + _WHOSE.match(after).end())
                    for u in _AND_USES.finditer(after)]
            continue
        v = re.match(rf"{_LINK} ({verbs})\b([^,;:]*)", after, re.I)
        if v and re.search(r"\boutside( the)? $", after[:v.start(1)]):         # the "tests" of "outside tests" is no verb
            v = None
        who = re.search(r"\b(call|read)ers?$", m.group(), re.I) if rule == "no one" else None
        told = {"not_tests": leaves_out(m), "at": m.end() + _WHOSE.match(after).end()}
        if v:
            out.append(Claim(kind, m.group(), v.group(1), v.groups()[-1], **told))
        elif who and RULES["has none"].search(before):
            out.append(Claim(kind, m.group(), who.group(1) + "s", "", **told))
        elif rule == "nobody":
            out.append(Claim(kind, m.group(), **told))
    if m := RULES["who ever"].search(bare):
        out.append(Claim("ever", m.group(), not_tests=leaves_out(m), at=m.end("who")))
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
    it ignores. "Every caller of `f` checks it" says nothing of f. `about`: the function whose result it is; `here`: a
    sentence starting with "It" is about this caller."""
    verb = _DENIES.get(handling.split()[0])
    if verb is None:
        return False
    s = re.sub(rf" of (?:the )?`{re.escape(about)}(?:\(\))?`", " OF", sentence)
    for v in values:
        s = re.sub(rf"`{re.escape(v)}`|(?<![\w.-]){re.escape(v)}(?![\w.])", "VALUE", s)
    who = rf"`{re.escape(label)}(?:\(\))?`" + ("|^It\\b" if here else "")
    return any(not _THOSE_OF.search(s[:m.start()]) for m in re.finditer(rf"(?:{who}){_DOES}(?:{verb})", s))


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
