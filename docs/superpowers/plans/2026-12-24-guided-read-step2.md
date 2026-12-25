# Guided Read Step 2: Batches and Chapters as Data, Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One command writes a finished review's batches, chapters and opening with a real strong model, as data and as one HTML report the owner can judge.

**Architecture:** A new package `codetortoise/guided/` works on what a finished run stored. Code decides which batch owns
each changed line, which places a change reaches, and which checks are still open; the model groups, picks from numbered
lists and writes the words. Every answer is checked, a failed part is asked for once more, then dropped alone.

**Tech Stack:** Python 3.12, Pydantic v2, tree-sitter, SQLite, pytest. No new dependency, no frontend change.

**Spec:** `docs/superpowers/specs/2026-12-24-guided-read-design.md`: §5.1–§5.4, §7, §10 item 2, §11. Mockup:
`docs/design/guided-read-prototype.html`.

## Decisions made here

- **Not in the pipeline yet.** `codetortoise guided-read <review>` runs it by hand. No page shows the result until step 3,
  so a normal run must not pay for it. Step 3 adds the stage and drops the calls it replaces (§7 "Cost").
- **The unit is a part:** a piece (`P3`, from `pieces.py`), or a changed file no piece holds (`X1`: docs, build files). The
  model places whole stories, or single parts to split a story.
- **Raising the strong-model limit per review** (§7) needs a page, so it moves to step 3. The trial sets it in its config.
- **Chapters get no "read more" rounds.** Code prepares everything, so a call's cost is known before it is sent.

## Global Constraints

- "The model never writes code. It picks from numbered snippets and links the server offers; the server cuts the code."
- "Every changed function, declaration and other changed file is in exactly one batch." What the model leaves out goes in "Other changes".
- "At most 12 batches; smaller ones join 'Other changes'." "Chapters are written widest reach first."
- "One call per batch plus two, and at most one retry each." The strong → fresh → weak tries (`tiers.py`) apply to the first call only.
- "Every part cites facts it was given. An invalid part is asked for once more with the reason, then dropped alone."
- "A style slip never discards a true part: it is retried once, then kept."
- "Nobody", "never", "always" (also "no one", "nothing", "none") need a fact that covers them, else the text says "in the code this review has read".
- "Checks a model judged Confirm stay hidden and never reach a prompt."
- "Far callers are cut first, then near ones. The batch's own old and new code is cut last, and the chapter says what was left out."
- "With no strong model, the weak one does all three steps."
- Reader-facing text never says thread, story, piece, flow or part.
- Public repository: generic names only; no owner identifiers, no keys, no absolute local paths in committed files.
- Automated tests never reach a network model. Backend checks, from `backend/`:
  `TMPDIR=$PWD/../.superpowers/pytmp .venv/bin/python -m pytest -q -p no:cacheprovider …` and
  `.venv/bin/ruff check codetortoise tests`. Never `uv` for these.
- Leave `frontend/e2e/strong-review.txt` alone. Commit messages end with the attribution lines the session gives.

## Review Focus

1. **A file with changes no parser places** (a macro-only `.c` edit, a README, an empty or binary file) still lands in exactly one batch. Task 1.
2. **A function hundreds of callers use** gives a prompt that fits, and the report counts the callers left out. Tasks 2, 4.
3. **A model that names an unknown place, quotes code it never saw, or says "nobody"** can't get that into the result. Task 4.
4. **The call budget running out, or one chapter failing,** leaves the other chapters whole and that batch as plain changes. Task 5.
5. **A re-run after the code changed** never shows a chapter written for the old code. Task 5.

## Files

| File | Responsibility |
|---|---|
| `backend/codetortoise/guided/model.py` | the stored shapes: `GuidedRead`, `Batch`, `Chapter` and their parts |
| `backend/codetortoise/guided/parts.py` | parts, and which part owns each changed line |
| `backend/codetortoise/guided/places.py` | causes in changed code, places they reach, exact expressions |
| `backend/codetortoise/guided/build.py` | the three steps in order, reuse, failures, storing |
| `backend/codetortoise/guided/report.py` | the HTML report |
| `backend/codetortoise/llm/batches.py`, `chapters.py`, `opening.py` | one prompt and its checks each |
| `backend/codetortoise/llm/client.py`, `llm/ledger.py`, `cli.py`, `pipeline.py`, `README.md` | small edits |

---

### Task 1: Every changed line has one owner

**Files:** Create `guided/__init__.py`, `guided/model.py`, `guided/parts.py`. Test: `backend/tests/test_guided_parts.py`.

**Interfaces:**
- Consumes: `PieceSet`, `Piece.nodes/files/cl/kind`, `_Ctx` (`x.fa`, `x.fb`, `x.texts`, `x.im`), `linediff.opcodes`, `gates.line_cl`, `sequence.FileLines.removed`.
- Produces, in `parts.py`:

```python
class Part(BaseModel):
    id: str                       # "P3" (a piece) or "X1" (a changed file no piece holds)
    cls: list[int]
    files: list[str]              # workspace-relative
    names: list[str]              # changed functions or declarations; [] for X
    story: str | None = None
    kind: str                     # the piece's kind, or "file"

class Run(BaseModel):             # consecutive changed lines with one owner
    path: str                     # workspace-relative
    side: Literal["before", "after"]
    first: int
    last: int
    cl: int | None
    part: str

def split_change(x, ps: PieceSet, ss: StorySet, lines: dict[str, FileLines]) -> tuple[list[Part], list[Run]]
```

Ownership of a changed line, first match wins: (1) the changed function holding it, by that function's piece; (2) outside
functions, a declarations piece of the file with the line's changelist, then any declarations piece of the file; (3) the
piece in the same file with the same changelist whose function is nearest, then the nearest of any changelist; (4) the
file's X part. X parts are numbered by path and exist only for files with no piece, including files with no line diff.

- [ ] **Step 1: Write the failing tests** (fixtures `demo`, and `build_large_fixture` analysed the same way)

```python
def changed_lines(cs, x):         # {(path, side, line)} from linediff.opcodes, every non-equal row of every file
def covered(runs):                # the same triples from runs, as a list, so repeats show

def test_every_changed_line_of_the_demo_has_exactly_one_owner(demo): 
    assert sorted(covered(runs)) == sorted(changed_lines(demo.c.cs, demo.x))
def test_every_changed_line_of_the_large_fixture_has_exactly_one_owner(large): ...          # same assertion
def test_a_readme_and_an_empty_file_are_each_their_own_part(): 
    assert [(p.id, p.files, p.names) for p in parts if p.kind == "file"] == [("X1", ["README.md"], []), ("X2", ["empty.c"], [])]
def test_a_macro_edit_between_two_functions_goes_with_the_nearest_one_of_its_changelist(): ...
def test_each_run_names_the_changelist_that_wrote_or_removed_it(demo):   # logger_init's level line: CL 105 on the after side
```

- [ ] **Step 2: Run them; expect** `ModuleNotFoundError: codetortoise.guided`
- [ ] **Step 3: Implement.** `changed_lines` and `split_change` must number lines the same way (`linediff.lines`).
- [ ] **Step 4: Run them; expect PASS.** Then ruff.
- [ ] **Step 5: Commit** `feat: every changed line belongs to one part of the change`

### Task 2: Where a change comes from, and the places it reaches

**Files:** Create `guided/places.py`. Modify `walks.py` (move the literal-argument rule out of `_Walker` into module functions
`decided_params(src, F, gate) -> list[tuple[str, str]]` and `never_meets(src, x, F, gate, site) -> bool`; `_Walker` calls them, no
behaviour change). Test: `backend/tests/test_guided_places.py`; `test_walks.py` stays green unedited.

**Interfaces:**
- Consumes: Task 1's `Part`; `gates.Sources`, `walks._call_node/call_args`, `x.calls_after`, `x.fields_after`, `x.outside_callers`, `x.im.capped`, `x.im.sinks`, `Check`.
- Produces:

```python
class Expr(BaseModel):            # an exact expression; columns in UTF-16 units, as the browser slices a line
    path: str
    line: int
    col: int
    end_line: int
    end_col: int
    text: str

class Cause(BaseModel):
    id: str                       # "E1", numbered within a batch
    node: str
    kind: Literal["returns", "writes", "signature", "body", "declaration", "removed"]
    at: Expr
    when: str = ""                # the condition it sits under: "len > 64"
    field: str | None = None

class Place(BaseModel):
    id: str                       # "L1"
    node: str | None              # the function holding it
    label: str
    about: str                    # the changed function, field or declaration it uses
    kind: Literal["call", "reads", "use"]
    at: Expr
    changed: bool                 # the function is changed by this review
    handling: str                 # "ignored", "compared with !=0", "returned", "stored", "used", "unknown"
    args: list[str] = []
    unreachable: list[str] = []   # cause ids its literal arguments rule out
    via: str | None = None        # hop 2: the place whose value it receives
    shape: str                    # equal for places alike: about, kind, handling, unreachable
    checks: list[str] = []        # keys of open checks at this function about this change

def find_causes(x, src, nodes: list[str], decls) -> list[Cause]
def find_places(x, src, causes: list[Cause], checks: list[Check], includers, read_text) -> list[Place]
def complete(x, nid: str) -> bool     # every caller of nid was parsed: no outside callers, none capped
```

Rules: a cause is a new `return` value, a field write the change adds (shared sinks excluded), a changed signature, a changed
or removed declaration, a removed function, else `body` at the function's first changed line. Places are call sites, reads of
a field newly written, and word matches of a declaration's name in files including its header (5 per name). Test code is no
place. When a place's value is in a `return`, that function's own call sites are hop 2; there is no hop 3. Reuse
`facts_prep.returns_facts`' handling words by moving that expression into `call_handling(x, call, text) -> str`.
Place order: unlike shapes first (one of each), changed-behaviour kinds before `body`, then path and line.

- [ ] **Step 1: Write the failing tests**

```python
def test_the_uart_batch_reaches_all_three_functions(demo):
    got = {(p.label, p.kind, p.handling, p.via is not None) for p in places}
    assert got >= {("logger_write", "call", "compared with !=0", False), ("logger_flush", "call", "ignored", False),
                   ("uart_errors", "reads", "returned", False), ("main", "call", "returned", True)}
def test_a_literal_length_rules_out_the_long_write_causes(demo):
    flush = next(p for p in places if p.label == "logger_flush")
    assert flush.args == ["lg->uart", '"\\n"', "1"]
    assert {c.at.text for c in causes if c.id in flush.unreachable} == {"return -2", "*err += 1"}
def test_an_expression_is_exact(demo):          # rows[line-1][col:end_col] == 'uart_send(lg->uart, msg, len)'
def test_columns_count_as_the_browser_does():   # a line with 'é' and an emoji before the call
def test_a_call_over_two_lines_keeps_its_end(): ...
def test_a_shared_sink_and_test_code_give_no_place(): ...
def test_a_removed_function_still_called_is_a_place(): ...
def test_a_function_with_unparsed_callers_is_not_complete(): ...
```

- [ ] **Step 2: Run them; expect FAIL** (import error)
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run them with `test_walks.py`, `test_gates.py`, `test_tier1_review.py`; expect PASS**
- [ ] **Step 5: Commit** `feat: exact places a change reaches, with the arguments and handling at each`

### Task 3: Batches

**Files:** Create `llm/batches.py`. Modify `llm/ledger.py` (`TIER1` gains `"read_batches"`, `"read_chapter"`, `"read_opening"`),
`llm/client.py`. Test: `backend/tests/test_guided_batches.py`, `test_llm_client.py`.

**Interfaces:**
- Consumes: `Part`, `Place`, `StorySet`, `PieceSet.links`, `try_tiers`.
- Produces, in `guided/model.py`: `Batch(id: str, title: str, parts: list[str], cls: list[BatchCl], files: list[str], reach: int, other: bool = False)`
  with `BatchCl(cl: int, part: bool, author_text: str)` (`part`: the changelist also has lines in another batch); ids `B1…` in reading order.
- Produces, in `llm/batches.py`:

```python
def prompt(parts, ss, ps, cls_text: dict[int, str], context: str) -> str
def settle(answer, parts, ss) -> tuple[list[tuple[str, list[str]]], list[str]]   # (title, part ids) per batch; problems
def order(groups, uses: set[tuple[str, str]], reach: dict[str, int]) -> list[...] # uses: (part, the part it depends on)
def make_batches(llm, ledger, rid, parts, ss, ps, runs, reach, uses, cls_text, context, weak=None) -> tuple[list[Batch], list[str]]
```

The answer is `{"batches": [{"title", "items": ["S1", "P4", "X2"]}]}`. An item that is a part beats the story holding it.
Problems that cause the one retry: an unknown item, a part in two batches, a part left out, an empty title. After it, unknown
items are dropped, a doubled part stays in its first batch, and left-out parts go to "Other changes". Order: dependencies
first (`uses`: calls into a changed function, reads of a newly written field); a cycle or a tie goes to the wider reach, then
first changelist; "Other changes" is last. Reach counts the distinct unchanged functions among a batch's places. Prompt rules
to state: one batch serves one purpose a reviewer would name; changes to unrelated code are separate batches even within one
changelist; changelists that build on each other are one batch.

Client: a Messages reply with `stop_reason: "refusal"` raises `LlmError("the model declined the request")` at once, with no
repair round.

- [ ] **Step 1: Write the failing tests**

```python
def test_the_demo_gives_the_four_batches_of_the_mockup(demo):    # ScriptedLlm answers with the mockup's grouping
    assert [b.title for b in batches] == ["Long writes are refused and counted", "The UART struct grows, and registers become unsigned",
                                          "The logger gets a level", "The engine steps by 3, not 2"]
    assert [[(c.cl, c.part) for c in b.cls] for b in batches] == [[(101, False)], [(102, False)],
                                                                   [(103, False), (104, True), (105, False)], [(104, True)]]
def test_every_part_is_in_one_batch_whatever_the_model_says():   # parametrised: empty answer, doubles, unknown ids, half left out
def test_a_bad_answer_is_asked_again_once_with_the_reasons():    # 2 prompts; the second holds "P4 is in two batches"
def test_the_thirteenth_batch_joins_other_changes():             # 14 titles in: 11 + "Other changes", smallest reach folded
def test_a_batch_comes_after_the_one_it_uses_and_a_cycle_ends(): ...
def test_reader_text_and_titles_have_no_internal_words(): ...    # a title "Story S1" is a problem, retried, then the rules' title
def test_a_refused_request_fails_at_once_without_a_repair(): ... # test_llm_client.py, one HTTP request made
```

- [ ] **Step 2: Run them; expect FAIL**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run them with `test_ledger.py`; expect PASS**
- [ ] **Step 5: Commit** `feat: a change grouped into batches, every part in exactly one`

### Task 4: Chapters

**Files:** Create `llm/chapters.py`. Test: `backend/tests/test_guided_chapters.py`.

**Interfaces:**
- Consumes: `Batch`, `Run`, `Cause`, `Place`, `complete`, `Check`, `Rewrite`, `FileLines.replaced`.
- Produces, in `guided/model.py`:

```python
Verdict = Literal["copes", "ignores", "side_effect", "unclear"]
class Said(BaseModel):            text: str; cites: list[str] = []
class Connection(BaseModel):      cause: str; place: str; verdict: Verdict; text: str; checks: list[str] = []
class Question(BaseModel):        text: str; checks: list[str]
class Also(BaseModel):            check: str; kind: str; text: str; path: str; line: int | None; label: str = ""   # "Not judged"
class More(BaseModel):            places: list[str]; differs: bool
class Snippet(BaseModel):         id: str; path: str; side: Literal["before", "after"]; first: int; rows: list[str]; cls: list[int | None]
class Chapter(BaseModel):
    batch: str
    before: Said | None = None
    now: Said | None = None
    connections: list[Connection] = []          # at most 4
    more: list[More] = []                       # every other place, by shape, shapes unlike the connections first
    also: list[Also] = []
    questions: list[Question] = []              # at most 3
    unknown: list[Said] = []
    rewritten: list[str] = []                   # "CL 105 replaces `lg->level = 1;` (CL 103) with `lg->level = 2;`"
    left_out: list[str] = []                    # "12 more callers of `uart_send`"
    causes: list[Cause] = []
    places: list[Place] = []
    snippets: list[Snippet] = []
    dropped: list[str] = []                     # for the report: what failed its check, and why
    source: Literal["model", "none"] = "model"  # "none": plain changes, "This batch has no explanation"
```

- Produces, in `llm/chapters.py`:

```python
def chapter_checks(batch, reading: Reading, findings, parts) -> tuple[list[Check], list[Check]]   # (offered, for "Not known")
def prompt(facts: ChapterFacts, limit: int) -> tuple[str, list[str]]                              # text, left_out
def check_answer(out, facts, shown: str) -> tuple[Chapter, list[Problem]]                         # Problem(part, reason, style: bool)
def write_chapter(llm, ledger, rid, facts, limit, weak=None) -> tuple[Chapter, list[str]]
```

What the prompt holds, in order: the ask; changelist texts (marked as the author's words) and design context; the batch's old
and new code as numbered snippets `C1…`; causes `E1…` with their condition; places `L1…` with code around them (3 lines each
side), handling, arguments and "its arguments rule out E2, E3"; rewritten lines; open checks `K1…`; coverage facts `A1…`
("every caller of `uart_send` in the workspace is listed").

Checks on the answer, each a `Problem` when it fails: cited ids were shown; a connection's cause belongs to what the place is
about (or to the place its `via` names) and isn't in `unreachable` unless the verdict is `copes` or `ignores`; each name in backticks appears in the prompt; an absolute word
has a cited `A` fact or the sentence says "in the code this review has read"; a question names at least one open check, otherwise it moves to
"Not known"; before and now are one to four sentences; house style (`_styled`, style problem only); no internal words. The retry
sends the problems and takes only the failed parts from the new answer. An absolute word still uncovered gets ", in the code this review has read" added
to its sentence by code; any other real failure drops that part and is named in `dropped`.

`also` is computed by code: every offered check no kept connection or question names. A `confirm` check whose finding has no
verdict is offered as "Not judged"; one a model judged is left out everywhere. `untested` and `ask` checks go to `unknown` in fixed
words ("No test calls `uart_send`."; "Nothing in the code ties these changes to the rest of the review.").

- [ ] **Step 1: Write the failing tests** (batch 1 of `demo`, `ScriptedLlm`)

```python
def test_a_good_answer_becomes_the_mockups_chapter(demo):   # verdicts: logger_write copes, logger_flush ignores, main side_effect
def test_every_open_check_is_shown_somewhere(demo):         # answer mentions no check: {k.check for k in ch.also} == all offered keys
def test_an_unjudged_finding_is_not_judged_and_a_judged_confirm_is_nowhere(): ...    # prompt and chapter
def test_a_connection_to_a_place_never_offered_is_dropped_alone():                    # the other connections stay
def test_a_name_the_model_was_never_shown_is_refused(): ...                           # `uart_reset` in "now"
def test_nobody_without_a_covering_fact_says_in_the_parsed_code(): ...
def test_a_side_effect_the_arguments_rule_out_is_refused(): ...                       # logger_flush + "return -2"
def test_a_style_slip_is_retried_then_kept(): ...
def test_a_retry_replaces_only_the_failed_parts(): ...
def test_three_hundred_callers_fit_and_are_counted():       # limit 24000 chars: len(prompt) <= limit, all code of the batch present, left_out == ["288 more callers of `f`"]-style count that adds up
def test_places_not_opened_are_folded_with_the_unlike_ones_first(): ...
```

- [ ] **Step 2: Run them; expect FAIL**
- [ ] **Step 3: Implement.** Cut hop 2 places first, then places of a shape already shown, then the rest, then context rows round the batch's code; the changed rows themselves last.
- [ ] **Step 4: Run them; expect PASS**
- [ ] **Step 5: Commit** `feat: a chapter per batch, picked from offered places and checked part by part`

### Task 5: The opening, the whole read, and the command

**Files:** Create `llm/opening.py`, `guided/build.py`. Modify `cli.py`, `pipeline.py` (`run_review` drops blob `guided_read` as it
starts, both modes), `README.md`. Test: `backend/tests/test_guided_build.py`, `test_cli.py`.

**Interfaces:**
- Consumes: Tasks 1–4; `components.build_components`; the stored-change loading of `pipeline._design_again` (move its context part into `stored_analysis(store, svc, rid) -> tuple[x, ss, details, r, per, lines, read_text]`, used by both).
- Produces: `System(name: str, does: str, batches: list[str])`, `Passes(src: str, dst: str, text: str)`,
  `GuidedRead(version: int, model: str, headline: str, whole: str, systems: list[System], passes: list[Passes], batches: list[Batch], chapters: list[Chapter], runs: list[Run], notes: list[str], calls: int, tokens: tuple[int, int])`;
  `build_read(svc, rid, fresh=False, say=print) -> GuidedRead`; CLI `codetortoise guided-read --config C REVIEW [--fresh] [--out FILE] [--dry-run]`.

Opening: given the finished chapters, components and the calls between them; returns a headline (14 words at most), a
paragraph of 2 to 4 sentences, 3 to 6 systems from the listed components (fewer when fewer exist) and `passes` only between
components a listed edge joins. A failed headline becomes the first batch's title; other failed parts are left empty.

Build: batches, then chapters widest reach first, then the opening. Each step's checked answer is kept in blob
`guided_answers` under `sha256(version | model | prompt)`, so an unchanged batch costs nothing again; `--fresh` ignores it. A failed
chapter has `source="none"`. A spent budget stops further calls, and each remaining batch is `none`. Failed batching raises
`ReadFailed`, stores nothing and exits 1 with the reason. `--dry-run` sends nothing: it prints each part, and the batching prompt's
size. A changes-only review, or one with no stored reading, exits 1 saying to run it with the analysis.

- [ ] **Step 1: Write the failing tests**

```python
def test_the_demo_read_is_whole_and_stored(...):       # 6 prompts: 1 + 4 + 1; blob guided_read validates; chapters in batch order
def test_a_second_run_asks_nothing(...):               # 0 new prompts, equal GuidedRead apart from calls and tokens
def test_a_changed_batch_is_the_only_one_asked_again(...): ...
def test_one_failing_chapter_leaves_the_others(...): ...
def test_a_spent_budget_leaves_the_smallest_batches_plain(...):   # tier1_per_review=3
def test_a_new_run_of_the_review_drops_the_old_read(...): ...
def test_the_weak_model_alone_writes_it_all(...): ...
def test_passes_between_unjoined_components_are_dropped(...): ...
def test_the_command_says_why_it_cannot(...):          # changes review; no model configured
```

- [ ] **Step 2: Run them; expect FAIL**
- [ ] **Step 3: Implement.** README: the command, that it is a trial, and the Anthropic block (`api: messages`, `temperature: null`, `max_output_tokens: 16000`).
- [ ] **Step 4: Run them, then the whole backend suite; expect PASS**
- [ ] **Step 5: Commit** `feat: codetortoise guided-read writes a review's batches, chapters and opening`

### Task 6: The report

**Files:** Create `guided/report.py`. Test: `backend/tests/test_guided_report.py`.

**Interfaces:** Consumes `GuidedRead`. Produces `render(read: GuidedRead, title: str) -> str`: one self-contained HTML file (no
network, usable at 390 px wide, light and dark). `--out` writes it.

Order as §5.1 and §5.3: headline, paragraph, batch list, systems, then each chapter with Before, Now, connected code (changed code
left, places right, stacked on a phone; cause and receiving expression highlighted and numbered alike), "N more like this" folded, Also
affected, To settle, Not known, and all its changes folded from `runs`. No drawn lines and no working buttons: those are step 3. Each
chapter ends with **Right / Thin / Wrong**, "Does it teach something the diff doesn't?", and a note; one button copies all answers as text.
A last folded section shows what was dropped and why, calls and tokens.

- [ ] **Step 1: Write the failing tests:** `<script>` in code and in model text is escaped; every batch, connection, `also` row and `left_out` line is present; a `none` chapter says "This batch has no explanation" and shows its changes; no `http` address is in the output; the UTF-16 columns highlight the exact expression.
- [ ] **Step 2: Run them; expect FAIL**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run them; expect PASS.** Open the scripted demo's report at 1280 and 390 px in Playwright; check no sideways page scroll, and look at the screenshots.
- [ ] **Step 5: Commit** `feat: a report of a guided read, with room to judge each chapter`

### Task 7: The trial, then stop

Nothing here is committed. Working files go in `.superpowers/reports/guided-read-step2/`. The key comes from the owner's
environment file, loaded in the command's subshell only: never printed, copied or written to a config.

**The change:** lab changelists 10–13 of public libgit2 (rebase string ownership; a reftable update; the ProgramData setting removed;
Windows static linking): four changelists with four purposes, removed functions, and files no parser reads. The model is `claude-opus-5-6`.

- [ ] **Step 1: Demo first.** Run CLs 101–105 from `fixture-demo` for real. Expect four batches as in the mockup and `logger_write`, `logger_flush` and `main` named in batch 1. Fix prompts until it holds, at most 5 runs.
- [ ] **Step 2: Prepare the lab.** Start the lab's `p4d` container; make a separate client at changelist 13 with its own folder, build and data folder, so the lab's own workspace, still at head, is untouched. Trial config: `llm.strong` only, `context_tokens: 120000`, `analysis.design: false`, no Swarm.
- [ ] **Step 3: Say the cost first.** Run the review, then `guided-read --dry-run`. Stop and ask the owner if the trial's total, demo runs included, would pass **$15** at $4 in / $20 out per million tokens.
- [ ] **Step 4: Run `guided-read --out`.** Read the request log for truncated, refused or repaired replies.
- [ ] **Step 5: Check it independently.** A fresh reviewer who hasn't seen the prompts gets the report and the source, and marks every sentence true, false or unsupported, with file and line. Any false sentence is traced to its cause: a wrong fact, or a wrong reading of a right one. Fix causes, not sentences, and re-run once.
- [ ] **Step 6: Stop the container.** Send the owner the report, the reviewer's list, the real cost, and what was dropped.
- [ ] **Step 7: STOP.** The owner judges. Going on to step 3 needs "no false statement in any chapter, and most of them teaching something the diff alone doesn't".

## After the tasks

Whole backend suite, ruff, and a final whole-branch review. Then offer the merge; don't merge or push unasked.
