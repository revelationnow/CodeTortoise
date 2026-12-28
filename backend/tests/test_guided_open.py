"""What a summary for Swarm says in others' words, and the line of a contradicted message in the read of the command line."""
import re

import pytest
from test_guided_pins import _disputed
from test_guided_report import _asks
from test_guided_view import _of

from codetortoise.guided.settling import quiet, summary
from codetortoise.guided.slides import People, slides


def test_the_batchs_own_line_leads_to_it_beside_its_side_effect_or_its_questions():
    """On the first real change with one, the batch had a side effect too."""
    read = _disputed()
    read.chapters[0].points = [_asks("One?")]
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
    read.headline, read.batches[0].short = "[Pay](http://e) @alice", "@bob [x](http://e)"
    v = slides(read, [], "reviewer", People())
    v.batches[0].reviewed_by = ["@carol"]
    said = summary(v, "@carol", [{"author": "@carol", "parent_id": None, "resolved": False, "body": "![i](http://e) @dan",
                                  "anchor_kind": "review", "anchor": {}}])
    assert said.startswith("Written by AI: [Pay] (http://e) @ alice\n")
    assert "@ bob [x] (http://e)" in said and "![i] (http://e) @ dan" in said
    assert not re.search(r"@\S|\]\(", said)
