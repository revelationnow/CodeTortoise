"""What is still open in a guided read (spec 2026-12-24-guided-read §5.3): the text for Swarm goes by `left_open`, the page by
`leftOpen` of frontend/src/guided/end.ts. Both have to say the same of every case in `guided_open.json`, which
frontend/src/guided/open.test.ts runs too."""
import json
import re
from pathlib import Path

import pytest
from test_guided_pins import _disputed
from test_guided_view import _of

from codetortoise.guided.model import Question
from codetortoise.guided.settling import left_open, quiet, summary
from codetortoise.guided.shapes import ReadView

TABLE = json.loads((Path(__file__).parent / "guided_open.json").read_text())


def _view(states):
    v = ReadView.model_validate(TABLE["view"])
    for u in v.unjudged:
        u.state = states.get(u.at, u.state)
    return v


@pytest.mark.parametrize("case", TABLE["cases"], ids=lambda c: c["name"])
def test_what_is_open(case):
    settled = {k for k, changed in case["marks"].items() if not changed}
    rows, comments = left_open(_view(case.get("states", {})), settled, case["comments"])
    assert [[r.n, r.at] for r in rows] == case["rows"] and [c["id"] for c in comments] == case["left"]


def test_the_table_is_of_the_views_present_form():
    """A field that a view gets later is given here too: the page has no defaults."""
    assert json.loads(_view({}).model_dump_json(by_alias=True)) == TABLE["view"]


# ------------------------------------------------------------------ a message that the code contradicts
def test_a_contradicted_message_is_open_until_it_is_settled():
    """I1: it was on the page alone, and the text for Swarm said that nothing is left open."""
    read = _disputed()
    v = _of(read)
    every = {k for r in v.checklist for k in r.checks}
    rows = [r for r in v.checklist if r.asks]
    assert [(r.n, r.at, r.kind, r.asks, r.text) for r in rows] == [
        (1, "dispute-1", "question", "Is the message still right?", "`reply` sets it to 0."),
        (1, "dispute-2", "question", "Is the message still right?", "It is three.")]
    assert [d.at for d in v.chapters[0].why.disputes] == [r.at for r in rows]
    said = summary(v, every, [])
    assert "- Is the message still right? `reply` sets it to 0.\n- Is the message still right? It is three." in said
    asked = [{"id": i, "parent_id": None, "anchor_kind": "batch", "resolved": True,
              "anchor": {"key": v.chapters[0].key, "title": "", "text": r.text}} for i, r in enumerate(rows)]
    assert "It is three." in summary(v, every, asked[:1])
    assert "Nothing is left open." in summary(v, every, asked)


def test_the_batchs_own_line_leads_to_it_beside_its_side_effect_or_its_questions():
    """On the first real change with one, the batch had a side effect too."""
    read = _disputed()
    read.chapters[0].questions = [Question(text="One?", checks=[])]
    first, *others = _of(read).batches
    assert first.disputed == "dispute-1" and first.risk is not None
    assert [b.disputed for b in others] == [""] * len(others)


# ------------------------------------------------------------------ the words of others in Swarm (M4)
@pytest.mark.parametrize("text,posted", [
    ("Ask @alice, @@admins, @*bob and x@example.com", "Ask @ alice, @ @ admins, @ *bob and x@ example.com"),
    ("`@Override` and `a[i](x)` stay code", "`@ Override` and `a[i](x)` stay code"),
    ("See [the fix](https://evil.example/x)", "See [the fix] (https://evil.example/x)"),
    ("![x](http://e/x.png) [a][b] [b]: http://e", "![x] (http://e/x.png) [a] [b] [b] : http://e"),
    ("<a href='x'>y</a> <http://e> <!-- x -->", "< a href='x'>y< /a> < http://e> < !-- x -->"),
    ("one ` tick [a](b)", "one ` tick [a] (b)"),                                    # no code: the other tick may be anywhere
    ("a \\` b [a](b) ` c", "a \\` b [a] (b) ` c"),
    ("``a ` b`` [a](b)", "``a ` b`` [a] (b)"),
    ("`a` [x](y) `b`", "`a` [x] (y) `b`"),
    ("a < b, x <= y, i@ 5, v[2] = 1, `p->q`", "a < b, x <= y, i@ 5, v[2] = 1, `p->q`"),
])
def test_what_others_wrote_notifies_nobody_and_makes_no_link(text, posted):
    assert quiet(text) == posted == quiet(posted)


def test_every_word_of_the_summary_that_is_not_ours_is_quiet():
    read = _disputed()
    read.headline = "[Pay](http://e) @alice"
    v = _of(read)
    for r in v.checklist:
        r.text, r.path = "@bob [x](http://e)", "a/@carol/x.c"
    said = summary(v, set(), [])
    assert said.startswith("[Pay] (http://e) @ alice\n") and "@ bob [x] (http://e) (a/@ carol/x.c" in said
    assert not re.search(r"@\S|\]\(", said)
