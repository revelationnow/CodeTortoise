# Design Overview Deferred Minors, Round 3, Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the three minors the second minors round deferred, each under a test that failed first:
- M1: a link read still connecting at the deadline is not stopped.
- M5: a condition inside a switch case lists the other cases on both sides.
- M6: a clang caller of a function tree-sitter parsed never stops.

**Architecture:** Each fix stays in the module that owns the behaviour.
- Links: `design_context.py`. Each read gets an httpx `trace` hook, which refuses any step begun past the deadline.
- Walk-throughs: `gates._shut` learns switches. Inside a case, the cases the switch jumps over are shut, and so are the
  lines the case's own leaving skips. `_skips` and the new `_skipped` share the leaving rules.
- Calls: `impact._name_resolver` learns USRs. It resolves a callee no parsed function has to the one tree-sitter
  function of its qualified name, for `build_impact` and `board._Ctx` alike.

**Tech Stack:** Python 3 (httpx 0.28.1 and httpcore 1.0.9, tree-sitter, Pydantic v2), pytest. No frontend change.

**Spec:** `docs/superpowers/specs/2026-11-02-design-overview-design.md` (§18 overrides). The minors and their
reviewer's fixes are in two places:
- `.superpowers/reports/2026-11-02-design-overview-minors-2-final-review.md` (Minors 1, 5 and 6).
- The "Deferred minors" section of `.superpowers/reports/2026-11-02-design-overview-minors-2-rulings.md`.

## Global Constraints

- **Public repository.** Use generic names only, and nothing from the owner's material: no proprietary identifiers,
  paths, user names or machine names. No absolute local paths in committed files.
- **Spec §14:** "Walk-throughs and gates are rules over data the pipeline already holds, so they cost no model calls."
- **Spec §7** keeps the fold's three classes as defined: "under the condition: it doesn't run when the condition is
  false; outside it: it still runs; elsewhere: in another function. It still runs unless that function is reached only
  through the guarded branch." This plan changes the walk-throughs' sides (`Branch.shut`), not the fold's classes.
- **Links.** A link is read "at most 1 MB (unpacked, when packed), within 10 s for the whole read" (`MAX_LINK_BYTES`,
  `LINK_TIMEOUT`, README). Every refusal is said in plain words to the owner.
- **Backend checks:**
  - `cd backend && TMPDIR=$PWD/../.superpowers/pytmp .venv/bin/python -m pytest -q -p no:cacheprovider …`
  - `.venv/bin/ruff check codetortoise tests` (lines at most 132 characters; the code here keeps to about 120).
  - Never `uv`.
- **Frontend checks**, for the last task only:
  - `npx tsc --noEmit -p .`, `npx tsc --noEmit -p e2e` and `npx vitest run`.
  - Playwright runs from `frontend/` after `npm run build`, with `TMPDIR` on disk:
    `mkdir -p ../.pwtmp && TMPDIR="$PWD/../.pwtmp" TORTOISE_CMD="$PWD/../backend/.venv/bin/codetortoise" npx playwright test … --retries=0; rm -rf ../.pwtmp`.

## Review Focus

1. **Every step of a read begun past the deadline is refused.** This covers the lookup and connect, a TLS handshake,
   sending the request, and waiting for its head or body. Closing a response is never refused, and a step under way is
   let finish. Tested in Task 1.
2. **A switch nested in another switch's case.** The condition sits in an inner case that leaves by `return`, and the
   outer switch has a `default:` before it. Each side lists only the path through its own case, and nothing after the
   return runs. Tested in Task 2.
3. **A case that leaves by `goto`, or one before it that leaves by `continue`, inside a loop.** The lines the jump skips
   run on neither side; the label's lines run. **A switch inside an if's then arm:** a condition in one of its cases
   shuts the other cases and the if's else. Tested in Task 2.
4. **A clang call whose callee no parsed file defines, sharing only part of a name with tree-sitter's functions.** A
   method `Cls::init` must not reach a free `init`. A `probe` defined in two files tree-sitter parsed matches two
   functions, and must reach neither. Each stays unresolved, with no edge to an unrelated function. Tested in Task 3.
5. **A clang caller of a function tree-sitter parsed, whose signature changed.** It gets the signature mark that a
   clang callee's caller gets. Tested in Task 3.

---

### Task 1: A read still connecting at the deadline takes no further step

**Files:**
- Modify: `backend/codetortoise/design_context.py` (add `_past` after `_slow`; `read_link`'s docstring; `_read`'s
  `http.stream` call)
- Test: `backend/tests/test_design_context.py` (`_site` gains `heard`; two new tests after
  `test_a_site_that_trickles_its_headers_is_refused_within_the_deadline`)

**Interfaces:**
- Consumes: `LinkRefused`, `_slow()`, `_read(url, deadline, http)` and `read_link(url, sites, client=None)`, all as
  they are on main.
- Produces: `_past(deadline: float) -> Callable[[str, dict], None]`, httpx's `trace` hook for one read. No other task
  uses it.

- [ ] **Step 1: Give the test site an ear, and write the two failing tests**

In `backend/tests/test_design_context.py`, replace `_site` with this version. It notes a request it is sent, and it
returns when the reader closes without asking:

```python
def _site(gap: float, stop, heard: list | None = None) -> int:
    """A site on this machine that answers "hi" as text, sending its status line and headers a byte every `gap`
    seconds until `stop` is set; its port. A request it is sent is noted in `heard`; a reader that closes before
    asking gets nothing."""
    import socket
    import threading
    import time
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(4)

    def run():
        with s:
            conn, _ = s.accept()
            with conn:
                try:
                    if not conn.recv(65536):
                        return
                    if heard is not None:
                        heard.append(time.monotonic())
                    for b in b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 2\r\n\r\n":
                        if stop.is_set():
                            return
                        conn.sendall(bytes([b]))
                        time.sleep(gap)
                    conn.sendall(b"hi")
                except OSError:     # the reader gave up and closed its end
                    pass
    threading.Thread(target=run, daemon=True).start()
    return s.getsockname()[1]
```

Add these two tests right after `test_a_site_that_trickles_its_headers_is_refused_within_the_deadline`:

```python
def test_a_read_still_connecting_at_the_deadline_never_sends_its_request(monkeypatch):
    """Round 2 final review M1: closing the client stops a read already reading, but a read still in its lookup,
    connect or handshake at the deadline has nothing to close yet: once connected it sent its request after the save
    was refused, and read the answer. A step begun past the deadline is not taken: the site never hears the request,
    and the read left behind ends as its connect does."""
    import threading
    import time

    from httpcore._backends import sync

    from codetortoise import design_context as dc
    monkeypatch.setattr(dc, "LINK_TIMEOUT", 0.5)
    connect = sync.SyncBackend.connect_tcp

    def slow(self, *args, **kwargs):                 # a lookup or connect that outlasts the deadline, within its own 10 s
        time.sleep(0.8)
        return connect(self, *args, **kwargs)
    monkeypatch.setattr(sync.SyncBackend, "connect_tcp", slow)
    stop, heard = threading.Event(), []
    try:
        port = _site(0.05, stop, heard)              # about 3 s of head, were it asked
        base = threading.active_count()
        t = time.monotonic()
        with pytest.raises(LinkRefused, match="took longer than 0.5 s"):
            read_link(f"http://127.0.0.1:{port}/a.md", [f"http://127.0.0.1:{port}/"])
        assert time.monotonic() - t < 0.8            # answered at the deadline, not when the connect ends
        end = time.monotonic() + 2
        while threading.active_count() > base and time.monotonic() < end:
            time.sleep(0.05)
        assert threading.active_count() <= base      # the read left behind ended once its connect did
        assert heard == []                           # and never sent its request
    finally:
        stop.set()


def test_a_step_begun_past_the_deadline_is_refused_but_a_response_is_always_closed():
    """Round 3 Review Focus 1: every step of a read begun past the deadline is refused — the lookup and connect, a TLS
    handshake, sending the request, waiting for its head or body — and closing a response never is."""
    import time

    from codetortoise.design_context import _past
    late, early = _past(time.monotonic() - 1), _past(time.monotonic() + 60)
    for step in ("connection.connect_tcp", "connection.start_tls", "http11.send_request_headers",
                 "http11.send_request_body", "http11.receive_response_headers", "http11.receive_response_body"):
        early(f"{step}.started", {})
        with pytest.raises(LinkRefused, match="took longer than"):
            late(f"{step}.started", {})
        late(f"{step}.complete", {"return_value": None})      # a step under way is let finish
    late("http11.response_closed.started", {})
```

- [ ] **Step 2: Run both tests to see them fail**

Run: `cd backend && TMPDIR=$PWD/../.superpowers/pytmp .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_design_context.py -k "still_connecting or begun_past"`

Expected: 2 failed.
- The first fails on `assert threading.active_count() <= base`: the read sent its request at about 0.8 s, and is still
  reading the trickled head.
- The second fails with `ImportError: cannot import name '_past'`.

- [ ] **Step 3: Write the hook and pass it to every read**

In `backend/codetortoise/design_context.py`:

1. Add `from collections.abc import Callable` to the imports, after `import zlib`, with a blank line before it if the
   import groups need one. Ruff sorts the imports.
2. Add `_past` right after `_slow`:

```python
def _past(deadline: float) -> Callable[[str, dict], None]:
    """httpx's `trace` hook for one read: a step begun after `deadline` — the request sent, or its answer awaited, once a
    slow lookup, connect or handshake ends — is refused, so a read left behind never reaches the site after the save
    was refused (round 2 final review M1). A step under way is let finish, and closing a response is let be."""
    def hook(name: str, info: dict) -> None:
        if name.endswith(".started") and not name.endswith(".response_closed.started") and time.monotonic() > deadline:
            raise LinkRefused(_slow())
    return hook
```

3. In `_read`, pass the hook:

```python
        with http.stream("GET", url, follow_redirects=False, headers={"Accept-Encoding": "gzip, deflate"},
                         extensions={"trace": _past(deadline)}) as resp:
```

4. In `read_link`'s docstring, replace its last three lines, from `headers a byte at a time` to the closing quotes,
   with these five:

```text
    headers a byte at a time would hold the save past the deadline. The read runs in a thread of its own instead: one
    still going at the deadline is refused, and the client it reads with, when it is this function's own, is closed
    under it, so the thread ends at the site's next byte or step timeout rather than waiting on the site. One still
    connecting then has nothing to close: it takes no step begun past the deadline (`_past`), so it never sends its
    request."""
```

The hook's `LinkRefused` is not an httpx error. It passes through httpx and httpcore unchanged and reaches `work()`'s
`box`; the save has already been refused at the deadline.

- [ ] **Step 4: Run the two tests, then the whole file**

Run: `cd backend && TMPDIR=$PWD/../.superpowers/pytmp .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_design_context.py`

Expected: all pass. That includes the trickle test, every link-reading test, and the two new ones.

- [ ] **Step 5: Lint and commit**

```bash
cd backend && .venv/bin/ruff check codetortoise tests && cd ..
git add backend/codetortoise/design_context.py backend/tests/test_design_context.py
git commit -m "fix: a link read still connecting at the deadline never sends its request"
```

---

### Task 2: A condition inside a case runs no case its switch jumps over or its leaving skips

**Files:**
- Modify: `backend/codetortoise/gates.py`:
  - `Branch.shut`'s comment;
  - new `_case_stmts`, `_cases`, `_labels`, `_skipped` and `_other_cases` before `_shut`;
  - `_shut` (gains `src`);
  - `_if_branch` and `_case_branch` (pass `src`);
  - `_skips` (uses `_skipped`).
- Test: `backend/tests/test_walks.py` (five new tests after
  `test_nested_conditions_run_only_the_arms_on_their_path`)

**Interfaces:**
- Consumes: `_exit(stmts, src, ln)`, `_span(ln, nodes)`, `_stmts(node)` and `_txt(src, node)`, as on main.
  `walks._runs` already returns False for a line in `g.shut`, after the test-line check.
- Produces: `_shut(node, src: bytes, ln) -> set[int]`, and
  `_skipped(leave: tuple[str, int, object], after: int, last: int, labels: dict[str, int]) -> tuple[int, int] | None`.
  Only gates.py uses them.

- [ ] **Step 1: Write the failing tests**

Add to `backend/tests/test_walks.py`, after `test_nested_conditions_run_only_the_arms_on_their_path`. The line numbers
in each comment follow `_world`'s layout: line 1 is the function's header, line 2 its `{`, and the body starts on line 3.

```python
def _on(before, after, names, lines):
    """`on`'s sides when its change adds `if (n > 3) { b(); }`: `names` are the functions it calls, each changed, on
    `lines` of its after text; main calls it on line 3."""
    return _sides([("on", "drv/s.c", before, after), *(_changed(n) for n in names),
                   ("main", "app/m.c", ["on();"], ["on();"])],
                  [*(("on", n) for n in names), ("main", "on")], [*lines, 3], "on")


def _calls(side):
    return [s for s in side if s[0] == "call"]


def test_a_condition_inside_a_case_runs_no_other_case_of_its_switch():
    """Round 2 final review M5: the switch jumps over the cases before the condition's case, and its break skips those
    after; neither side runs them. A block round the case's statements reads the same."""
    head, tail = ["switch (m) {", "case 1:", "\ta();", "\tbreak;"], ["case 3:", "\td();", "\tbreak;", "}"]
    plain = _on(head + ["case 2:", "\tc();", "\tbreak;"] + tail,
                head + ["case 2:", "\tif (n > 3) {", "\t\tb();", "\t}", "\tc();", "\tbreak;"] + tail,
                ("a", "b", "c", "d"), [5, 9, 11, 14])
    braced = _on(head + ["case 2: {", "\tc();", "\tbreak;", "}"] + tail,
                 head + ["case 2: {", "\tif (n > 3) {", "\t\tb();", "\t}", "\tc();", "\tbreak;", "}"] + tail,
                 ("a", "b", "c", "d"), [5, 9, 11, 15])
    for sides in (plain, braced):
        assert _calls(sides[True]) == [("call", "main", "on", 3), ("call", "on", "b", 9), ("call", "on", "c", 11)]
        assert _calls(sides[False]) == [("call", "main", "on", 3), ("call", "on", "c", 11)]


def test_a_case_that_falls_into_the_condition_s_case_or_out_of_it_still_runs():
    """Round 2 final review M5, its guard: a case with no break before the condition's case falls into it, and the
    condition's case with no break falls into the next; both run on both sides."""
    sides = _on(["switch (m) {", "case 1:", "\ta();", "case 2:", "\tc();", "case 3:", "\td();", "\tbreak;", "}"],
                ["switch (m) {", "case 1:", "\ta();", "case 2:", "\tif (n > 3) {", "\t\tb();", "\t}", "\tc();",
                 "case 3:", "\td();", "\tbreak;", "}"],
                ("a", "b", "c", "d"), [5, 8, 10, 12])
    assert _calls(sides[True]) == [("call", "main", "on", 3), ("call", "on", "a", 5), ("call", "on", "b", 8),
                                   ("call", "on", "c", 10), ("call", "on", "d", 12)]
    assert _calls(sides[False]) == [("call", "main", "on", 3), ("call", "on", "a", 5), ("call", "on", "c", 10),
                                    ("call", "on", "d", 12)]


def test_a_condition_in_a_nested_switch_s_case_runs_only_its_own_case_s_path():
    """Round 3 Review Focus 2: the inner case returns, so nothing after it runs: not the inner switch's other case, not
    the outer case's rest, not the outer switch's other cases (a default among them)."""
    after = ["switch (m) {",          # 3
             "default:",              # 4
             "\ta();",                # 5
             "\tbreak;",              # 6
             "case 2:",               # 7
             "\tswitch (k) {",        # 8
             "\tcase 7:",             # 9
             "\t\tif (n > 3) {",      # 10
             "\t\t\tb();",            # 11
             "\t\t}",                 # 12
             "\t\treturn 1;",         # 13
             "\tcase 8:",             # 14
             "\t\tc();",              # 15
             "\t}",                   # 16
             "\te();",                # 17
             "\tbreak;",              # 18
             "case 3:",               # 19
             "\td();",                # 20
             "\tbreak;",              # 21
             "}"]                     # 22
    before = [r for r in after if r not in ("\t\tif (n > 3) {", "\t\t\tb();", "\t\t}")]
    sides = _on(before, after, ("a", "b", "c", "d", "e"), [5, 11, 15, 20, 17])
    assert _calls(sides[True]) == [("call", "main", "on", 3), ("call", "on", "b", 11)]
    assert _calls(sides[False]) == [("call", "main", "on", 3)]


def test_a_case_that_leaves_by_a_jump_skips_what_the_jump_skips():
    """Round 3 Review Focus 3: in a loop, a case before the condition's that leaves by continue is shut, and the
    condition's case leaves by goto: the lines up to its label run on neither side; the label's lines run."""
    after = ["for (i = 0; i < n; i++) {",   # 3
             "\tswitch (m) {",               # 4
             "\tcase 1:",                    # 5
             "\t\ta();",                     # 6
             "\t\tcontinue;",                # 7
             "\tcase 2:",                    # 8
             "\t\tif (n > 3) {",             # 9
             "\t\t\tb();",                   # 10
             "\t\t}",                        # 11
             "\t\tgoto out;",                # 12
             "\t}",                          # 13
             "\tc();",                       # 14
             "}",                            # 15
             "d();",                         # 16
             "out:",                         # 17
             "e();"]                         # 18
    before = [r for r in after if r not in ("\t\tif (n > 3) {", "\t\t\tb();", "\t\t}")]
    sides = _on(before, after, ("a", "b", "c", "d", "e"), [6, 10, 14, 16, 18])
    assert _calls(sides[True]) == [("call", "main", "on", 3), ("call", "on", "b", 10), ("call", "on", "e", 18)]
    assert _calls(sides[False]) == [("call", "main", "on", 3), ("call", "on", "e", 18)]


def test_a_condition_in_a_case_in_an_if_s_arm_shuts_the_other_cases_and_the_else():
    """Round 3 Review Focus 3: a switch in an if's then arm: its other case and the if's else run on neither side; the
    if's test and what follows the if run on both."""
    after = ["if (ready(m)) {",       # 3
             "\tswitch (m) {",        # 4
             "\tcase 1:",             # 5
             "\t\ta();",              # 6
             "\t\tbreak;",            # 7
             "\tcase 2:",             # 8
             "\t\tif (n > 3) {",      # 9
             "\t\t\tb();",            # 10
             "\t\t}",                 # 11
             "\t\tbreak;",            # 12
             "\t}",                   # 13
             "} else {",              # 14
             "\tc();",                # 15
             "}",                     # 16
             "d();"]                  # 17
    before = [r for r in after if r not in ("\t\tif (n > 3) {", "\t\t\tb();", "\t\t}")]
    sides = _on(before, after, ("ready", "a", "b", "c", "d"), [3, 6, 10, 15, 17])
    path = [("call", "main", "on", 3), ("call", "on", "ready", 3)]
    assert _calls(sides[True]) == [*path, ("call", "on", "b", 10), ("call", "on", "d", 17)]
    assert _calls(sides[False]) == [*path, ("call", "on", "d", 17)]
```

- [ ] **Step 2: Run the new tests**

Run: `cd backend && TMPDIR=$PWD/../.superpowers/pytmp .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_walks.py -k "case or jump"`

Expected:
- Failing: `test_a_condition_inside_a_case_runs_no_other_case_of_its_switch`,
  `test_a_condition_in_a_nested_switch_s_case_runs_only_its_own_case_s_path`,
  `test_a_case_that_leaves_by_a_jump_skips_what_the_jump_skips` and
  `test_a_condition_in_a_case_in_an_if_s_arm_shuts_the_other_cases_and_the_else`. Each side lists the other cases'
  calls; for example, the first test's true side also lists `("call", "on", "a", 5)` and `("call", "on", "d", 14)`.
- Passing: `test_a_case_that_falls_into_the_condition_s_case_or_out_of_it_still_runs`. It is the guard, and it must
  hold after the fix too; Step 5 proves it can fail.
- Passing too: the tests already there whose names match the filter. They are the case-gate and `#ifdef` tests.

- [ ] **Step 3: Teach `_shut` the cases of a switch**

In `backend/codetortoise/gates.py`, make these changes.

1. Change `Branch.shut`'s comment:

```python
    shut: set[int] = field(default_factory=set)           # the other arms of the ifs and the other cases of the
                                                          # switches round it: they run on neither side
```

2. Insert these helpers right before `def _shut`:

```python
def _case_stmts(case) -> list:
    """A case's statements, a block round them (`case 1: { … }`) opened."""
    value = case.child_by_field_name("value")
    stmts = [c for c in case.named_children if (value is None or c.id != value.id) and c.type != "comment"]
    return _stmts(stmts[0]) if len(stmts) == 1 and stmts[0].type == "compound_statement" else stmts


def _cases(sw) -> list:
    """A switch's own cases in order, an #ifdef round some of them or not; a switch inside a case keeps its own."""
    body = sw.child_by_field_name("body")
    out, stack = [], [body] if body is not None else []
    while stack:
        n = stack.pop()
        for c in n.named_children:
            if c.type == "case_statement":
                out.append(c)
            elif c.type.startswith("preproc_"):
                stack.append(c)
    return sorted(out, key=lambda c: c.start_byte)


def _labels(fn, src: bytes, ln) -> dict[str, int]:
    """A function's goto labels and their lines."""
    out: dict[str, int] = {}
    stack = [fn]
    while stack:
        n = stack.pop()
        if n.type == "labeled_statement" and (label := n.child_by_field_name("label")) is not None:
            out.setdefault(_txt(src, label), ln(n.start_point))
        stack.extend(n.children)
    return out


def _skipped(leave: tuple[str, int, object], after: int, last: int, labels: dict[str, int]) -> tuple[int, int] | None:
    """The lines after line `after` that leaving by `leave` (an `_exit`) skips: to the function's end (`last`) for a
    return, to the label for a goto (to the end when the label is not after), to the end of the loop or switch for a
    break or continue."""
    kind, _, to = leave
    if kind == "return":
        end = last
    elif kind == "goto":
        at = labels.get(to) if isinstance(to, str) else None
        end = at - 1 if at is not None and at > after else last
    else:
        end = to if isinstance(to, int) else None
    return (after + 1, end) if end is not None and end > after else None


def _other_cases(case, src: bytes, ln, fn) -> set[int]:
    """For a condition inside `case`, the lines of its switch it never reaches: the cases before it, which the switch
    jumps over — but for those that fall into it (no break, return, goto or continue) — and, when the case always
    leaves, what its leaving skips: the cases after it for a break, the rest of the function for a return."""
    sw = case.parent                                       # its switch: the nearest round it (an #ifdef may sit between)
    while sw is not None and sw.type not in ("switch_statement", "function_definition"):
        sw = sw.parent
    cases = _cases(sw) if sw is not None and sw.type == "switch_statement" else []
    i = next((k for k, c in enumerate(cases) if c.id == case.id), None)
    if i is None:
        return set()
    j = i - 1
    while j >= 0 and _exit(_case_stmts(cases[j]), src, ln) is None:   # it falls into the next: on a path to this one
        j -= 1
    path = _span(ln, cases[j + 1:i + 1])
    out = _span(ln, cases[:j + 1]) - path
    leave = _exit(_case_stmts(case), src, ln)
    if leave is not None:
        last = ln((fn if fn is not None else sw).end_point)
        gone = _skipped(leave, ln(case.end_point), last, _labels(fn, src, ln) if leave[0] == "goto" and fn else {})
        if gone is not None:
            out |= set(range(gone[0], gone[1] + 1)) - path
    return out
```

3. Replace `_shut` with this version. It gains `src`, finds its function once, and handles a case on the way up:

```python
def _shut(node, src: bytes, ln) -> set[int]:
    """The lines that run on neither side of the condition at `node`, up to its function: the other arm of each if
    round it, and the cases of each switch round it that it never reaches (`_other_cases`). Inside an if's block, its
    else (an else-if chain and all, from the `} else if (…) {` line its closing brace shares) doesn't run; inside its
    else, its block doesn't. A line the if's test or the path's statements share is left out: it reads as run."""
    out: set[int] = set()
    fn = node.parent
    while fn is not None and fn.type not in ("function_definition", "lambda_expression"):
        fn = fn.parent
    child, up = node, node.parent
    while up is not None and up.type not in ("function_definition", "lambda_expression"):
        cons, alt = up.child_by_field_name("consequence"), up.child_by_field_name("alternative")
        if up.type == "if_statement" and cons is not None and alt is not None:
            cond = up.child_by_field_name("condition")
            test = set(range(ln(up.start_point), ln((cond if cond is not None else up).end_point) + 1))
            other = set(range(ln(alt.start_point), ln(alt.end_point) + 1))
            if child.id == cons.id:
                out |= other - _span(ln, _stmts(cons)) - test
            elif child.id == alt.id:
                out |= _span(ln, _stmts(cons)) - other - test
        elif up.type == "case_statement":
            out |= _other_cases(up, src, ln, fn)
        child, up = up, up.parent
    return out
```

When `node` is a case itself (`_case_branch`), the walk starts at its switch's body. Its own switch is not handled
here: `chain` and `tried` already say how a case's condition reads. Only the switches round that one are handled.

4. In `_if_branch`, change `shut=_shut(node, ln)` to `shut=_shut(node, src, ln)`. In `_case_branch`, make the same
   change.

5. Replace `_skips`, so it shares the leaving rules with `_skipped`:

```python
def _skips(b: Branch, last: int, labels: dict[str, int]) -> tuple[list[int], tuple[int, int] | None]:
    """When its block always leaves: its own return, and the lines after the block that the leaving skips
    (`_skipped`)."""
    if b.exit is None:
        return [], None
    return ([b.exit[1]] if b.exit[0] == "return" else []), _skipped(b.exit, b.last, last, labels)
```

- [ ] **Step 4: Run the walks and gates tests**

Run: `cd backend && TMPDIR=$PWD/../.superpowers/pytmp .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_walks.py tests/test_gates.py tests/test_stories.py tests/test_reading.py`

Expected: all pass. That includes the five new tests and the demo's four walk-throughs.

- [ ] **Step 5: Prove the guard can fail**

Mutation: in `_other_cases`, temporarily change `while j >= 0 and _exit(...) is None:` to `while False:`, so that every
case before is shut.

Run: `cd backend && TMPDIR=$PWD/../.superpowers/pytmp .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_walks.py -k falls_into`

Expected: 1 failed. `("call", "on", "a", 5)` is missing from both sides.

Revert the mutation, and run the same command again. Expected: 1 passed. Then check that `git diff --stat` shows only
the intended files.

- [ ] **Step 6: Lint and commit**

```bash
cd backend && .venv/bin/ruff check codetortoise tests && cd ..
git add backend/codetortoise/gates.py backend/tests/test_walks.py
git commit -m "fix: a condition inside a case runs no case its switch jumps over or its leaving skips"
```

---

### Task 3: A clang call reaches the function tree-sitter parsed

**Files:**
- Modify: `backend/codetortoise/impact.py` (`_name_resolver`; `build_impact`'s call loop)
- Modify: `backend/codetortoise/board.py` (`_Ctx.__init__`: `calls_after`)
- Test:
  - `backend/tests/test_impact.py` (two tests after
    `test_calls_known_only_by_name_reach_the_function_of_that_name`)
  - `backend/tests/test_gates.py` (one test after
    `test_a_caller_in_a_file_not_parsed_named_like_a_parsed_function_still_runs_its_callee`)
  - `backend/tests/test_board.py` (one test at the end)

**Interfaces:**
- Consumes: `CallEdge.callee_name`, which clang fills with the callee's qualified name (`qualname_of`) and tree-sitter
  with its name; `_Ctx.sites`, as on main.
- Produces: `_name_resolver(fns) -> Callable[[str, str, str], str]`, where `resolve(callee, file, name="")` takes the
  call's `callee_name` as `name`. Both callers pass it.

- [ ] **Step 1: Write the failing tests**

Add to `backend/tests/test_impact.py`, after `test_calls_known_only_by_name_reach_the_function_of_that_name`:

```python
def _clang_call(callee, name, line):
    from codetortoise.facts.model import CallEdge
    return CallEdge(caller="c:@F@send", callee=callee, callee_name=name, file="/w/u.c", line=line)


def _mixed(calls, *ts_files):
    """The impact model of send (clang, /w/u.c) making `calls`, beside files tree-sitter parsed: (path, functions)."""
    from codetortoise.config import AnalysisConfig
    from codetortoise.facts.model import Facts, TuInfo
    from codetortoise.impact import build_impact
    from codetortoise.tu_select import TuSelection
    from codetortoise.vcs.model import ChangeSet
    u = Facts(tu=TuInfo(file="/w/u.c", variant="after"), functions=[_fn("c:@F@send", "send", "/w/u.c", 1)], calls=calls)
    ts = [Facts(tu=TuInfo(file=p, variant="after", extractor="treesitter", confidence="failed"), functions=fns)
          for p, fns in ts_files]
    return build_impact([], [u, *ts], ChangeSet(cls=[], files=[]), TuSelection(selected=["/w/u.c", *(p for p, _ in ts_files)]),
                        None, None, AnalysisConfig(module_min_files=1))


def test_a_clang_call_to_a_function_tree_sitter_parsed_reaches_its_definition():
    """Round 2 final review M6: clang names a callee by its USR; a function defined in a file clang could not parse is
    keyed ts:…, so the call drew a node of its own and never reached the definition. It reaches the one tree-sitter
    function of its qualified name now (by name, so heuristic); a USR no function has, such as a library's, keeps its
    node."""
    im = _mixed([_clang_call("c:@F@only", "only", 2), _clang_call("c:@F@memcpy", "memcpy", 3)],
                ("/w/v.c", [_fn("ts:/w/v.c#only", "only", "/w/v.c", 1)]))
    edges = {(im.nodes[e.src].key, im.nodes[e.dst].key): e.confidence for e in im.edges if e.kind == "call"}
    assert edges == {("c:@F@send", "ts:/w/v.c#only"): "heuristic", ("c:@F@send", "c:@F@memcpy"): "precise"}
    assert not any(n.key == "c:@F@only" for n in im.nodes.values())


def test_a_clang_call_reaches_no_tree_sitter_function_that_shares_only_part_of_its_name():
    """Round 3 Review Focus 4, a guard: a USR goes only to the one tree-sitter function of its whole qualified name — a
    method call `Cls::init` never reaches a free `init`, and `probe`, defined in two files, is reached by neither."""
    im = _mixed([_clang_call("c:@S@Cls@F@init#", "Cls::init", 2), _clang_call("c:@F@probe", "probe", 3)],
                ("/w/v.c", [_fn("ts:/w/v.c#init", "init", "/w/v.c", 1), _fn("ts:/w/v.c#probe", "probe", "/w/v.c", 10)]),
                ("/w/w.c", [_fn("ts:/w/w.c#probe", "probe", "/w/w.c", 1)]))
    edges = {(im.nodes[e.src].key, im.nodes[e.dst].key): e.confidence for e in im.edges if e.kind == "call"}
    assert edges == {("c:@F@send", "c:@S@Cls@F@init#"): "precise", ("c:@F@send", "c:@F@probe"): "precise"}
```

Add to `backend/tests/test_gates.py`, after
`test_a_caller_in_a_file_not_parsed_named_like_a_parsed_function_still_runs_its_callee`:

```python
def test_a_function_tree_sitter_parsed_called_only_from_a_clang_guarded_block_stops():
    """Round 2 final review M6: the guarded block is in a file clang parsed and names its callees by USR (c:@F@only);
    they are defined in a file tree-sitter parsed (keyed ts:…), so no call reached them and only() read as running.
    shared(), called from another file too, still runs."""
    c = _world([("send", "drv/u.c", ["x = 1;"],
                 ["if (len > 64) {", "\tonly();", "\tshared();", "\treturn -2;", "}", "x = 1;"]),
                ("only", "drv/v.c", ["a = 1;"], ["a = 2;"]),
                ("shared", "drv/v.c", ["b = 1;"], ["b = 2;"]),
                ("other", "drv/w.c", ["shared();"], ["shared();"])],
               calls=[("send", "only"), ("send", "shared"), ("other", "shared")])
    c.after[0].calls[0].line, c.after[0].calls[1].line = 4, 5
    assert _elsewhere(_by_name(c, {"only", "shared"})) == {"only": False, "shared": True}
```

Add at the end of `backend/tests/test_board.py`:

```python
def test_a_clang_caller_of_a_function_tree_sitter_parsed_is_marked_for_its_new_signature():
    """Round 3 Review Focus 5: a clang call now reaches a definition tree-sitter parsed, so its caller gets the
    signature mark a clang callee's caller gets."""
    from test_stories import _by_name, _edit, _same, _world

    from codetortoise.board import _Ctx, build_impacts
    c = _world([_edit("hal_write", "hal/regs.c"), _same("old_user", "drv/old.c")], calls=[("old_user", "hal_write")])
    next(f for f in c.after[0].functions if f.name == "hal_write").signature = "int hal_write(int n)"
    x = _Ctx(_by_name(c, {"hal_write"}))
    assert [(i.severity, i.channel, i.text) for i in build_impacts(x) if x.label(i.node) == "old_user"] == [
        ("warn", "signature", "calls hal_write, whose signature changed: `void hal_write(void)` → `int hal_write(int n)`")]
```

- [ ] **Step 2: Run the four tests**

Run: `cd backend && TMPDIR=$PWD/../.superpowers/pytmp .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_impact.py tests/test_gates.py tests/test_board.py -k "tree_sitter or shares_only_part"`

Expected:
- `test_a_clang_call_to_a_function_tree_sitter_parsed_reaches_its_definition` fails: the edges hold
  `("c:@F@send", "c:@F@only"): "precise"`.
- `test_a_function_tree_sitter_parsed_called_only_from_a_clang_guarded_block_stops` fails with
  `{'only': True, 'shared': True}`.
- `test_a_clang_caller_of_a_function_tree_sitter_parsed_is_marked_for_its_new_signature` fails: old_user has no marks.
- `test_a_clang_call_reaches_no_tree_sitter_function_that_shares_only_part_of_its_name` passes. It is the guard, and
  Step 5 proves it can fail.
- Tests already there whose names match the filter pass.

- [ ] **Step 3: Teach the resolver USRs**

In `backend/codetortoise/impact.py`, replace `_name_resolver`:

```python
def _name_resolver(fns: dict[str, Function]) -> Callable[[str, str, str], str]:
    """A call tree-sitter knows only by name ("name:foo") goes to the one function called foo: the one in the caller's
    own file, else the one non-static function of that name. A clang parse of a function wins over tree-sitter's. A
    call clang names by a USR no parsed function has goes, by the same rules, to the one tree-sitter function of its
    qualified name `name` (the call's callee_name): a file clang could not parse defines it (round 2 final review M6).
    Anything else keeps its name."""
    named: dict[str, list[Function]] = {}
    ts_by_qual: dict[str, list[Function]] = {}
    for f in fns.values():
        named.setdefault(f.name, []).append(f)
        if f.usr.startswith("ts:"):
            ts_by_qual.setdefault(f.qualname, []).append(f)

    def pick(cands: list[Function], file: str) -> str | None:
        hit = [f for f in cands if f.file == file] or [f for f in cands if not f.is_static]
        return hit[0].usr if len(hit) == 1 else None

    def resolve(callee: str, file: str, name: str = "") -> str:
        if callee.startswith("name:"):
            cands = named.get(callee[5:], [])
            real = {(f.file, f.qualname) for f in cands if not f.usr.startswith("ts:")}
            cands = [f for f in cands if not f.usr.startswith("ts:") or (f.file, f.qualname) not in real]
            return pick(cands, file) or callee
        if callee in fns or callee.startswith("ts:") or not name:
            return callee
        return pick(ts_by_qual.get(name, []), file) or callee
    return resolve
```

In `build_impact`'s call loop, pass the name, and mark a call resolved by name as heuristic:

```python
            for c in facts.calls:
                callee = resolve(c.callee, c.file, c.callee_name)
                b.node(callee, kind="function", label=c.callee_name)
                b.edge(c.caller, callee, c.kind if c.kind == "virtual" else "call", variant,
                       "heuristic" if heuristic or callee != c.callee else c.confidence, c.file, c.line)
```

In `backend/codetortoise/board.py`, in `_Ctx.__init__`, pass the name too:

```python
        resolve = _name_resolver({**self.fb, **self.fa})
        # a call tree-sitter knows only by name ("name:foo"), or clang by a USR no parsed function has, goes to the
        # function the impact model's edge goes to
        self.calls_after = [e if (k := resolve(e.callee, e.file, e.callee_name)) == e.callee
                            else e.model_copy(update={"callee": k}) for fx in c.after for e in fx.calls]
```

The resolved call keeps its own `confidence`. Clang parsed how the caller handles the result, so the contract marks
and checks read it. Only the identity of the callee was matched by name, and that is why the impact edge is heuristic.

- [ ] **Step 4: Run the four tests, then the backend files that read calls**

Run: `cd backend && TMPDIR=$PWD/../.superpowers/pytmp .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_impact.py tests/test_gates.py tests/test_board.py tests/test_walks.py tests/test_facts_prep.py tests/test_stories.py tests/test_reading.py`

Expected: all pass.

- [ ] **Step 5: Prove the guard can fail**

Mutation: in `resolve`, temporarily change `pick(ts_by_qual.get(name, []), file)` to
`pick([f for f in named.get(name.split("::")[-1], []) if f.usr.startswith("ts:")], file)`. This matches by the short
name.

Run: `cd backend && TMPDIR=$PWD/../.superpowers/pytmp .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_impact.py -k shares_only_part`

Expected: 1 failed. `Cls::init` now reaches `ts:/w/v.c#init`.

Revert the mutation, and run the same command again. Expected: 1 passed. Then check that `git diff --stat` shows only
the intended files.

- [ ] **Step 6: Lint and commit**

```bash
cd backend && .venv/bin/ruff check codetortoise tests && cd ..
git add backend/codetortoise/impact.py backend/codetortoise/board.py backend/tests/test_impact.py backend/tests/test_gates.py backend/tests/test_board.py
git commit -m "fix: a clang call reaches the function a file tree-sitter parsed defines"
```

---

### Task 4: Every suite

- [ ] Run ruff, `tsc`, `tsc -p e2e`, the build, vitest, pytest and the whole e2e suite with no retries. Fix any failure
  under a failing test, and ledger it.

Expected: every suite green. The frontend is unchanged, so the build, vitest and e2e should match main's 90a5590
results (vitest 395, e2e 377); pytest adds this plan's 11 tests to main's 1248.
