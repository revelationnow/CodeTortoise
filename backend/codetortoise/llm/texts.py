"""Texts made to fit a prompt, and marked in it."""
from __future__ import annotations


def common_cap(sizes: list[int], room: int) -> int | None:
    """The length that sizes past it are cut to, so that all fit in `room` together; None when they do as they are."""
    left = max(room, 0)
    for i, n in enumerate(sorted(sizes)):
        cap = left // (len(sizes) - i)
        if n > cap:
            return cap
        left -= n
    return None


def shorten(text: str, cap: int) -> str:
    """The text within `cap` characters, with "…" where it is cut."""
    return text if len(text) <= cap else text[:cap - 1] + "…" if cap > 0 else ""


def first_words(text: str, cap: int, end: str = "…") -> str:
    """The text within `cap` characters: its first whole words, then `end`. No code in backticks is left open."""
    if len(text) <= cap:
        return text
    out = text[:cap - len(end) + 1].rpartition(" ")[0]
    if out.count("`") % 2:
        out = out[:out.rindex("`")]
    out = out.rstrip(" ,;:")
    return out + end if out else shorten(text.replace("`", ""), cap)   # its first word alone is too long


def shorten_all(texts: list[str], room: int) -> list[str]:
    """The texts within `room` characters together: the longest are cut, all to the same length."""
    cap = common_cap([len(t) for t in texts], room)
    return texts if cap is None else [shorten(t, cap) for t in texts]


def quoted(text: str) -> list[str]:
    """What a person wrote, each line marked, so that none of it can pose as the prompt's own."""
    return [f"> {row}".rstrip() for row in text.splitlines()]


def fitting(rows: list[str], room: int) -> int:
    """How many rows, the first ones, fit in `room` characters with their line breaks."""
    for i, row in enumerate(rows):
        room -= len(row) + 1
        if room < 0:
            return i
    return len(rows)
