"""The whole sentence around a quote (spec 2026-12-24-guided-read §5.6, R57). A few exact words can say the opposite of the
sentence they come from: "customer has reported this", out of "No customer has reported this." So a reader, and whoever
judges a reason, always gets the whole of it. Where it isn't clear that a sentence ends, it goes on: too much does no harm."""
from __future__ import annotations

import posixpath
import re

from codetortoise.board import is_test_path
from codetortoise.cparse import norm_ws
from codetortoise.guided.parts import Run
from codetortoise.llm.chapter_words import sentences

_ITEM = re.compile(r"\s*(?:([-*•+])|\d+[.)])\s+")
_GOES_ON = re.compile(r"(?<![\w.])(?:[A-Z]|Mrs?|Ms|Dr|St|acc|esp|al|Inc|Ltd)\.$")      # "J. Doe"; more are in `sentences`
_PROSE = (".md", ".txt", ".rst", ".adoc")
_C = (".c", ".h", ".cc", ".cpp", ".cxx", ".hh", ".hpp", ".hxx", ".inl", ".inc", ".m", ".mm")
_STRING = r'"(?:\\.|[^"\\\n])*"' + r"|'(?:\\.|[^'\\\n])*'"
_COMMENT = r"//[^\n]*(?:\n[ \t]*//[^\n]*)*|/\*.*?(?:\*/|\Z)|^[ \t]*\*(?:[ \t][^\n]*)?$(?:\n[ \t]*\*(?:[ \t][^\n]*)?$)*"
_IN_C = re.compile(f"{_STRING}|({_COMMENT})", re.S | re.M)
_ELSEWHERE = re.compile(rf"{_STRING}|(#[^\n]*(?:\n[ \t]*#[^\n]*)*|{_COMMENT})", re.S | re.M)
_MARK = re.compile(r"^[ \t]*(?:/\*+!?|\*(?!/)|//+[!<]?|#+)|\*/", re.M)


def _at(quote: str, text: str) -> int:
    """Where a quote stands in a text on one line, by whole words; -1 when it doesn't."""
    if not quote:
        return -1
    ends = [r"(?<!\w)" if re.match(r"\w", quote) else "", r"(?!\w)" if re.search(r"\w$", quote) else ""]
    m = re.search(re.escape(quote).join(ends), text)
    return m.start() if m else -1


def _whole(block: str) -> list[str]:
    """The sentences and list items of a block of lines, hard-wrapped or not, each on one line. A wrapped line may start with
    a number: that begins an item only after an end mark or another item."""
    items: list[list[str]] = [[]]
    for line in block.split("\n"):
        m, last = _ITEM.match(line), items[-1]
        if last and m and (m[1] or last[-1].rstrip().endswith((".", ":", ";", "!", "?")) or _ITEM.match(last[0])):
            items.append([])
        items[-1].append(line)
    out: list[str] = []
    for item in items:
        new = True
        for s in sentences(norm_ws(" ".join(item))):
            open_ = not new and any(out[-1].count(a) > out[-1].count(b) for a, b in ("()", "[]"))
            if open_ or not new and (s[0].islower() or _GOES_ON.search(out[-1])):
                out[-1] += f" {s}"
            else:
                out.append(s)
            new = False
    return out


def passage(text: str, quote: str) -> str:
    """The sentences, list items or title line that a quote stands in, on one line; "" when it isn't there, word for word. A
    quote never goes over a blank line: what stands on both sides of one was not said together."""
    for block in re.split(r"\n[ \t]*(?=\n)", text.replace("\r\n", "\n")):
        rows = _whole(block.strip("\n"))
        start = _at(norm_ws(quote), " ".join(rows))
        if start < 0:
            continue
        end, at, mine = start + len(norm_ws(quote)), 0, []
        for row in rows:
            if at < end and start < at + len(row):
                mine.append(row)
            at += len(row) + 1
        return _ITEM.sub("", " ".join(mine), count=1) if _ITEM.match(mine[0]) else " ".join(mine)
    return ""


def written(run: Run, quote: str) -> str:
    """The comment, line or sentence of a run that holds the quote as something a person wrote there: in a comment, a message,
    a text file or a test, whose names say what it is for. "" when only other code holds it: what that does is no reason."""
    name, text = posixpath.basename(run.path).lower(), "\n".join(run.rows)
    if name.endswith(_PROSE) and name != "cmakelists.txt" or "." not in name and name != "makefile":
        return passage(text, quote)
    said, end = [], text.find("*/")
    if end >= 0 and "/*" not in text[:end]:                 # a comment that began above the changed lines
        said, text = [text[:end]], text[end + 2:]
    said += [m[1] for m in (_IN_C if name.endswith(_C) else _ELSEWHERE).finditer(text) if m[1]]
    for comment in said:
        flat = norm_ws(_MARK.sub(" ", comment))
        if _at(norm_ws(quote), flat) >= 0:
            return flat
    for row in map(norm_ws, run.rows):
        i = _at(norm_ws(quote), row)
        if i >= 0 and (is_test_path(run.path) or row[:i].count('"') % 2):
            return row
    return ""
