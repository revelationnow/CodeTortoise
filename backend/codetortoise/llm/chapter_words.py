"""Word rules for the sentences of a chapter (spec 2026-12-24-guided-read §7): which words make a claim that needs a fact.
They look at words, not grammar, one rule a row, so that a reader can check them. What they can't see, such as a sentence
that misreads the code, is for the trial to find."""
from __future__ import annotations

import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field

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
    "limited": r"\b(listed|shown|in this batch|this review has read|(nothing|nobody|no one|none|no code) here)\b",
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
_BACK = r"(?:it|this|that|these|those|them|so|then|such|not)"
_LEANS = re.compile(r"\W*(?:it|its|this|that|they|their|theirs|these|those|such|so|then|thus|therefore|hence|otherwise|but|yet"
                    r"|however|instead|also|both|neither|either|here|there|again|still|the (?:same|latter|former|rest|others?)"
                    r"|(?:as|in) (?:a )?(?:result|consequence|addition|turn)"
                    rf"|(?:only|even|just) {_BACK}|(?:in|if|when|while|after|before|until|since|from|by|for|with|without"
                    rf"|because|because of|due to|of|at|on|each of|all of|none of|some of|one of|most of|any of"
                    rf"|apart from) {_BACK})\b", re.I)
# ", so only tests can notice" follows from the sentence itself, unless it has a condition of its own
_SO = re.compile(r", so only tests (?:(?!\b(?:unless|except|if|when|while|until|but)\b)[^,;:])*$", re.I)
_NOT_THERE = re.compile(r"\b(?:nothing|nobody|no \w+)\b[^.;]{0,40}?\b(?:here|shows?|shown|visible)\b"
                        r"|(?:\bnot|n't|\bnever) (?:\w+ )?(?:shown|visible|included|listed|seen)\b", re.I)
_MISSING = re.compile(r"\b(?:missing|absent)\b|(?:\bnot|n't) exist\b", re.I)
# a gap: "The description doesn't say …", then a reason, a meaning or an intent. Anything else is for code to answer
_DESCRIPTION = re.compile(r"\bdescriptions?\b", re.I)
_UNSAID = re.compile(r"(?:\bnot|n't|\bnever) (?:say|explain|tell|state|mention|give|show)\b"
                     r"|\b(?:gives?|has|have) (?=no\b)", re.I)
_NEXT_GAP = re.compile(r",? (?:and|or|nor) (?=(?:why|what|which|whether|who|how|if|when|where)\b)", re.I)
_OPEN_POINT = re.compile(r" ?(?:why\b|(?:(?:the|a|any|no) )?reasons?\b|what (?:prompted|led to|caused)\b"
                         r"|what (?:\S+ ){1,6}?(?:means?|stands? for|(?:is|are|was|were) (?:\w+ )?for)\b"
                         r"|which values? (?:\S+ ){1,4}?(?:can|may)\b"
                         r"|whether (?:\S+ ){1,8}?(?:should|(?:is|are|was|were) (?:\w+ )?(?:meant|intended))\b)", re.I)
# "when the file is missing" says it of no file
_SUPPOSED = re.compile(r"\b(?:when|if|whether|where|while)\b[^,:;]*", re.I)
# somebody complained, reported, needed something or met it in use: that takes a reason which says so. What the code did to
# people is no such thing ("Users who asked for 65 lines got 64"), nor is what it reported, or a field of a struct. A client is
# mostly the other end of a connection
_SOMEBODY = r"(?:users?|customers?|people|testers?|reporters?|developers?|maintainers?|admins?|somebody|someone|the team)"
_ACTED = r"(?:complained|complains?|reported|noticed|requested|demanded|wanted|asked|filed)"
_BROKE = r"(?:hit|broke|failed|crashed|hung|happened|occurred|reported|seen|noticed|observed)"
_COMPLAINT = re.compile(rf"\b{_SOMEBODY}(?: (?!who\b|that\b)\w+){{0,2}}? (?<!who )(?<!that )"
                        rf"(?!(?:requested|demanded|wanted|asked) (?:for )?(?:\d|xx)){_ACTED}\b"
                        rf"|\b{_SOMEBODY} (?:hit|ran into|met) (?:this|it|the (?:bug|problem|issue))\b"
                        r"|\b(?:the team|we|customers) (?:needed|wanted|required)\b(?! (?:\d|xx))"
                        r"|\b(?:support|management|an? (?:\w+ )?audit(?:or)?) (?:needed|wanted|required|asked)\b"
                        rf"|\b(?:reported|noticed|requested|asked for|found) by (?!who\b)(?:\w+ )?{_SOMEBODY}\b"
                        r"|\bcomplain(?:ts?|ed)\b|\bbug reports?\b|\bsupport\b[^.;,]{0,20} tickets?\b"
                        r"|\b(?:customer|user|bug) tickets?\b"
                        rf"|\b{_BROKE}\b[^.;,]{{0,25}}\b(?:in|from) the field(?=[.,;:!?)]|$| (?:and|when|after)\b)"
                        rf"|\b{_BROKE}\b[^.;,]{{0,25}}\bin production\b(?! (?:builds?|mode|code|files?)\b)"
                        rf"|\b{_BROKE}\b[^.;,]{{0,15}}\bproduction (?:devices?|systems?|servers?|machines?|units?)\b"
                        rf"|\b{_BROKE}\b[^.;,]{{0,25}}\b(?<!the )last (?:night|week|month|year)\b"
                        r"|\bhit (?:an? |our |some )?customers?\b"
                        rf"|\bbroke the (?:nightly|CI)\b|\bnightly (?:build|run|job|tests?) {_BROKE}\b", re.I)
# a verb in the past; words that look the same in the present count too, so a sentence is sooner let through than refused
_PAST = re.compile(r"\b(?:\w{2,}ed|was|were|had|did|could|would|might|came|went|ran|sent|gave|took|got|made|left|lost|kept|held|let"
                   r"|put|set|read|wrote|threw|fell|found|led|meant|met|built|broke|began|stood|told|said|saw|knew|grew|drew|chose|hid"
                   r"|cut|hit|shut|spent|sat|stuck|split|forgot|over(?:ran|wrote)|(?:was|were|did|had|could|would)n't)\b", re.I)
# where to look: what the question right behind the verb asks claims nothing; "why", "how" and "that" take something for true
_ASKED = re.compile(r"\w+(?: (?:at|for|in|into|through))? (?:whether|if|who|which|what)\b.*?"
                    r"(?=[,:;]|\b(?:because|since|as|and|when|where|while)\b|$)", re.I)
# "on every call", said of an effect that happens only under a condition; "every write over 64 bytes" names one
_EVERY_TIME = re.compile(r"\b(?:every|each|all|any) (?:single )?(?:calls?|times?|writes?|reads?|runs?|sends?|uses?|opens?|loads?"
                         r"|saves?|requests?|attempts?|operations?|lines?|messages?)\b"
                         r"(?! (?:over|above|below|under|past|beyond|longer|larger|shorter|smaller|of|with|whose)"
                         r"(?: \w+){0,2}? (?:-?\d|x{3,}))|\balways\b", re.I)
# "always" about the time before; and about what a caller passes in
_ALWAYS_WAS = re.compile(r"always (?:\w+ed|was|were|gave|sent)\b", re.I)
_IS = re.compile(r"\b(?:is|are|be|been|being|gets?)(?: \w+)? $", re.I)
_NOW = re.compile(r"(?<!\buntil )\bnow\b", re.I)
_ALWAYS_PASSES = re.compile(r"always (?:sends?|pass(?:es)?|gives?|writes?|asks? for)\b", re.I)
_POINTS = re.compile(r"(?:Check|Look|See|Find|Search|Compare|Confirm|Read|Trace|Follow|Test)\b")
READ = "in the code this review has read"
READ_NOT_TESTS = "in the code outside tests that this review has read"
_OUR_LIMIT = re.compile(r"\bthe code(?= this review has read\b)", re.I)

_CODE = re.compile(r"`([^`]*)`")
_QUOTE = re.compile(r'"([^"]*)"|“([^”]*)”')
_END = re.compile(r"(?<![.?!…])[.?!…]+[\"')\]”’]*(?=\s|$)")
_SHORT = re.compile(r"(?<![\w.])(?:e\.g|i\.e|vs|approx|cf|incl|excl|max|min|resp|ca)$", re.I)
_AND_SO_ON = re.compile(r"(?<!\w)etc$", re.I)            # "etc. Then it stops" is two sentences
_NUMBERED = re.compile(r"(?<![\w.])(?:nos?|fig|sec)$", re.I)           # "no. 3", but "The answer is no."
_WORD = 12                            # longer than any of these
_ITEM_NO, _NEXT = re.compile(r"\s*\d+\s*"), re.compile(r"\S")
# where another clause starts, which "except" says nothing of. ", and `main`," goes on with a list
_CLAUSE = re.compile(r"[;:]|[(—–](?! ?(?:except|apart from|besides|other than|but for)\b)"
                     r"|, (?:and|or|nor|but|so|yet|while|whereas|because|since|although|though)\b"
                     r"(?!,| x+(?:[,.;:!?]|$))"
                     r"| (?:because|while|whereas|although|though|since)\b", re.I)
_JOINS = re.compile(r"(?:,| (?:and|or|nor|but|so|yet)) $", re.I)         # right before a claim that starts one
# "Except for `main`, nobody calls it": the claim behind the comma goes on with this
_FRONT = re.compile(r"\W*(?:(?:and|or|nor|but|so|yet) )?(?:except|apart from|besides|other than|but for)\b", re.I)
_OF_OTHERS = re.compile(rf"\b(?:of|among) (?:the |its |their )?other (?:{_WHO})(?: of x+)?, $", re.I)      # "…, none checks it"
_ELSEWHERE = re.compile(r"(?: (?:x+|it|them))? (?:anywhere else|(?:in|from) (?:any )?other (?:files?|places?))\b", re.I)
_NAMES = r"`[^`]*`(?:(?:,? (?:and|or|nor)|,) `[^`]*`)*"
_ONLY_NAMES = re.compile(rf" {_NAMES}[^\w`]*(?:(?:and|or|nor|but|so|yet|while)\W*)?", re.I)     # up to the next claim
_LEFT_OUT = re.compile(rf", (?:except(?: for)?|apart from|besides|other than|but for) ({_NAMES})\W*$", re.I)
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

    def ends(word: re.Pattern, at: int) -> bool:
        """Whether it stands before a mark. The text above that isn't read again for each."""
        return word.search(bare, max(0, at - _WORD), at) is not None
    for m in _END.finditer(bare):
        n = _NEXT.search(bare, m.end())
        rest = n.group() if n else ""
        if m.group()[0] == "." and (ends(_SHORT, m.start()) or _ITEM_NO.fullmatch(text, start, m.start())
                                    or ends(_AND_SO_ON, m.start()) and not rest.isupper()
                                    or rest.isdecimal() and ends(_NUMBERED, m.start())) or \
                ("…" in m.group() or ".." in m.group()) and rest.islower():          # code is blanked to x's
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


def leans(sentence: str) -> bool:
    """Whether a sentence opens with a word that points back, so that it says something else without the one before it."""
    return _LEANS.match(mask(sentence)) is not None


def complaint(text: str) -> str:
    """The words by which a text says that somebody complained, noticed or asked; "" when it doesn't."""
    m = _COMPLAINT.search(mask(text))
    return m.group() if m else ""


def tells_past(text: str) -> bool:
    return _PAST.search(mask(text)) is not None


def gap_slip(text: str) -> str:
    """What is wrong with a text on what isn't known: it may only tell of a reason, a meaning or an intent that a description
    leaves unsaid (R51)."""
    def open_point(s: str) -> bool:
        m = _DESCRIPTION.search(s)
        found = _UNSAID.split(s[m.end():])[1:] if m else []
        return bool(found) and all(_OPEN_POINT.match(q) for rest in found for q in _NEXT_GAP.split(rest))
    if all(map(open_point, map(mask, sentences(text)))) and not _NOT_THERE.search(mask(text)):
        return ""
    return 'isn\'t a reason, a meaning or an intent that the changelist description leaves unsaid ("The changelist description ' \
           'doesn\'t say why …"); what code can answer goes in "to_check", as where to look, or is left out'


def points(sentence: str) -> bool:
    """Whether a sentence tells where to look."""
    return _POINTS.match(sentence) is not None


def held(sentence: str) -> str:
    """What a sentence on where to look takes for true: what it asks is blanked out, to its own length, but for code."""
    m = _ASKED.match(mask(sentence)) if points(sentence) else None
    if m is None:
        return sentence
    return re.sub(r"`[^`]*`|[^`]", lambda c: c.group() if len(c.group()) > 1 else " ", sentence[:m.end()]) + sentence[m.end():]


def check_slip(text: str) -> str:
    """What is wrong with a text on what is worth checking: it says where to look, never that something isn't there."""
    if not points(text):
        return 'doesn\'t start with what to look at: "Check whether …"'
    if _NOT_THERE.search(mask(text)) or any(_MISSING.search(_SUPPOSED.sub("", mask(held(s)))) for s in sentences(text)):
        return "says that something isn't there or isn't shown; say only where to look"
    return ""


def every_time(sentence: str, cannot: bool) -> str:
    """The words by which a sentence says that something happens on every call; "" when it denies that. "Always" may tell of
    the time before or, at a place that the effect can't reach (`cannot`), of what is passed in or stays as it was."""
    bare = mask(sentence)

    def fine(m: re.Match) -> bool:
        before = bare[:m.start()]
        if re.search(r"(?:\bnot|n't)(?: \w+){0,2} $", before, re.I):
            return True
        if m.group().lower() != "always":
            return False
        was = _ALWAYS_WAS.match(bare, m.start()) and not _IS.search(before) and not _NOW.search(bare)
        return bool(was or cannot and (_ALWAYS_PASSES.match(bare, m.start()) or before.lower().endswith("still ")))
    return next((m.group() for m in _EVERY_TIME.finditer(bare) if not fine(m)), "")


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
    between: str = ""                 # what stands between the word and the verb, as written
    rest: str = ""                    # what follows the verb, to the end of its clause, as written
    not_tests: bool = False           # it leaves tests out: "no code outside tests"
    at: int | None = None             # where in the sentence "outside tests" can be put; None: nowhere
    excepts: bool = False             # it leaves something out in its own clause: "nobody except `main`"
    others: bool = False              # it is about others than those named: "nobody else", "nobody reads it in other files"
    # what it is about, when nothing but names stands between its verb and the next claim. Empty when in doubt: then it may be
    # about any name of the sentence, as in "nobody reads it", "nobody reads `tx` or the `errors` counter"
    about: list[str] = field(default_factory=list)
    # whom a sentence leaves out at its very end, "…, except `main`", which may be meant for each of its claims
    left_out: list[str] = field(default_factory=list)


def _clauses(bare: str, starts: list[int]) -> list[int]:
    """Where the clauses of a sentence start. `starts`: where its claims do, in order. A claim starts one of its own, but for
    a phrase in front of it that belongs to it."""
    cuts = {0, *(m.start() for m in _CLAUSE.finditer(bare))}
    for k in starts:
        begin = max(c for c in cuts if c <= k)
        before = bare[begin:k]
        if _JOINS.search(before) and (any(begin <= s < k for s in starts) or not _FRONT.match(before)):
            cuts.add(k)
    return sorted(cuts)


def claims(sentence: str) -> list[Claim]:
    """The claims a sentence makes about all code. Who it is about has to be the subject of the verb: only linking words may
    stand between them, no comma and no "but"."""
    bare = mask(sentence)
    out = []
    found = [(rule, kind, verbs, m) for rule, kind, verbs in _KINDS for m in RULES[rule].finditer(bare)]
    found += [("ever used", "", "", m) for m in RULES["ever used"].finditer(bare)]
    starts = sorted(m.start() for *_, m in found)
    all_out = RULES["leaves out tests"].search(bare) is not None
    cuts = [*_clauses(bare, starts), len(sentence)]

    closing = _LEFT_OUT.search(sentence)
    verbs_end: dict[int, tuple[int, Claim]] = {}           # by where a claim starts

    def limits(m: re.Match, subject: int, verb: int) -> dict:
        """What a claim leaves out. `subject`, `verb`: where they end."""
        n = next(n for n, end in enumerate(cuts[1:]) if m.start() < end)
        others = RULES["others"].search(bare[m.start():subject]) or _OF_OTHERS.search(bare[:m.start()]) or \
            _ELSEWHERE.match(bare, verb)
        return {"excepts": RULES["except"].search(bare[cuts[n]:cuts[n + 1]]) is not None, "others": others is not None,
                "left_out": names_in(closing[1]) if closing else []}

    def leaves_out(m: re.Match) -> bool:
        """Whether a claim leaves tests out: said in it, up to the next claim or the end of its clause."""
        end = next((k for k in starts if k >= m.end()), len(bare))
        return all_out or re.search(r"\boutside( the)? tests?,? $", bare[:m.start()], re.I) is not None or \
            RULES["not tests"].search(re.split(r"[,;:]", bare[m.end():end])[0]) is not None
    for rule, kind, verbs, m in found:
        before, after, said = bare[:m.start()], bare[m.end():], sentence[m.end():]
        if rule == "ever used":
            at = _CALLED_AT.match(after)
            out.append(Claim("none" if m.group().lower().startswith("never") else "ever", m.group(), m.group(1), "", said,
                             leaves_out(m), m.end() + at.end() if at else None, **limits(m, m.start(), m.end())))
            continue
        telling = kind == "none" and (_TELLING.match(after, _WHOSE.match(after).end()) or _TELLING_BEFORE.search(before)
                                      or _TELLS_WHERE.search(before) and re.match(f" {_WHAT}", after, re.I))
        if telling:
            if telling.group().lower().endswith("whether"):
                continue
            who = _WHOSE.match(after)
            out += [Claim(kind, m.group(), u["verb"], said[:who.end()], said[u.start("rest"):u.end("rest")],
                          leaves_out(m), m.end() + who.end(),
                          **limits(m, m.end() + who.end(), m.end() + u.end("verb"))) for u in _AND_USES.finditer(after)]
            continue
        v = re.match(rf"{_LINK} ({verbs})\b([^,;:]*)", after, re.I)
        if v and re.search(r"\boutside( the)? $", after[:v.start(1)]):         # the "tests" of "outside tests" is no verb
            v = None
        who = re.search(r"\b(call|read)ers?$", m.group(), re.I) if rule == "no one" else None
        told = {"not_tests": leaves_out(m), "at": (whose := m.end() + _WHOSE.match(after).end()),
                **(limits(m, max(whose, m.end() + v.start(1)), m.end() + v.end(1)) if v else limits(m, whose, whose))}
        if v:
            out.append(Claim(kind, m.group(), v.group(1), said[:v.start(1)], said[v.end(1):v.end()], **told))
            verbs_end[m.start()] = m.end() + v.end(1), out[-1]
        elif who and RULES["has none"].search(before):
            out.append(Claim(kind, m.group(), who.group(1) + "s", **told))
        elif rule == "nobody":
            out.append(Claim(kind, m.group(), **told))
    if m := RULES["who ever"].search(bare):
        out.append(Claim("ever", m.group(), not_tests=leaves_out(m), at=m.end("who"), **limits(m, m.start(), m.end())))
    for end, c in verbs_end.values():
        after = next((k for k in starts if k >= end), len(sentence))
        behind = sentence[end:after]
        if (after == len(sentence) or after in verbs_end) and _ONLY_NAMES.fullmatch(behind):
            c.about = names_in(behind)
    return out


def handled(claim: Claim, handlings: Iterable[str], functions: Collection[str]) -> list[bool | None] | None:
    """For a claim on what callers do with a result: whether each listed handling is that, None where it can't tell. None
    at all when the claim is about something else, such as a name in backticks that isn't one of `functions`: "nobody checks
    `len`", "no reader of `errors` checks it"."""
    def other(m: re.Match) -> bool:
        return bool(n := names_in(m.group())) and n[0] not in functions
    says = next((says for verb, says in HANDLED.items() if re.fullmatch(verb, claim.verb, re.I)), None)
    if claim.kind == "ever" or says is None or any(map(other, _CODE.finditer(claim.between))) or \
            not _RESULT.match(mask(_CODE.sub(lambda m: "a name" if other(m) else m.group(), claim.rest))):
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
    who = rf"`{re.escape(label)}(?:\(\))?`(?:,? (?:which|who|that))?" + ("|^It\\b" if here else "")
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
