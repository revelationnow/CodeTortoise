"""True sentences a chapter may hold, which no check may refuse or spoil, and false ones that word rules can catch (spec
2026-12-24-guided-read §7). The checks look at words, so this list shows what they do to ordinary prose."""
import pytest
from test_guided_chapters import _demo, split, told  # noqa: F401

from codetortoise.llm.chapter_words import claims
from codetortoise.llm.chapters import Answer, check_answer, prompt

BATCHES = {1: ["P1"], 2: ["P2", "P3", "P4"], 3: ["P5", "P7", "P8"], 4: ["P6"]}

# (batch, where it stands, the sentence, a connection's cause, place and verdict)
TRUE = [
    (1, "issue",
     "`uart_send` pushed out every byte it was given and always returned 0. Callers could check the "
     "result, but it never told them anything."),
    (1, "solution",
     "A write longer than 64 bytes sends nothing at all. It adds 1 to `errors` and returns `-2`. Shorter "
     "writes go out as before, and each byte is tallied."),
    (1, "solution", "No code outside tests uses `tx`, in the code this review has read."),
    (1, "solution", "Nothing reads the tally yet."),
    (1, "solution", "Nothing reads `tx` yet."),
    (1, "solution", "Nothing outside tests reads `tx` yet, so the tally is for later."),
    (1, "connection",
     "This branch could never run before. Now a long line is dropped whole and counted.", ("E2", "logger_write", "copes")),
    (1, "connection", "It always sends 1 byte, so it can't get -2.", ("E2", "logger_flush", "ignores")),
    (1, "connection",
     "It always sends 1 byte, so the result it throws away is still always 0.", ("E2", "logger_flush", "ignores")),
    (1, "connection",
     "If a write is refused, the program exits with an error. It ignores what `logger_write` returns.",
     ("E1", "main", "side_effect")),
    (1, "connection",
     "`main` returns the error count, so any refused write makes the exit status nonzero. Its own 5-byte "
     "write can't trigger that.", ("E1", "main", "side_effect")),
    (1, "solution", "Of the listed callers, only `logger_write` checks the result."),
    (1, "solution", "Of the 2 listed callers, `logger_write` checks the result and `logger_flush` ignores it."),
    (1, "solution", "Only one caller checks the result; the other, `logger_flush`, ignores it."),
    (1, "solution", "Neither listed caller retries a refused write."),
    (1, "solution", "None of the listed callers retries a refused write."),
    (1, "solution", "None of the listed callers splits a long write into smaller ones."),
    (1, "solution", "Both callers reach the new check, but only `logger_write` can fail it."),
    (1, "solution", "Every caller of `uart_send` now goes through the length check first."),
    (1, "solution", "Both listed callers pass their length straight through."),
    (1, "solution", "The loop only runs when `len` is 64 or less, so none of a long write reaches the hardware."),
    (1, "solution", "The check comes before the loop, so no byte of a refused write goes out and nothing is added to `tx`."),
    (1, "solution", "A caller that ignores the result, as `logger_flush` does, never learns that a write was refused."),
    (1, "solution", "A refused write returns before `hal_write` is called, so the device never sees it."),
    (1, "solution", "`errors` was never written by `uart_send` before; now it counts refused writes."),
    (1, "connection",
     "`logger_write` already compares the result with 0. Until now that test never passed, because "
     "`uart_send` always returned 0.", ("E2", "logger_write", "copes")),
    (1, "connection",
     "The comparison with 0 catches `-2`: `dropped` goes up by 1 and the caller gets -1, not `-2`.",
     ("E2", "logger_write", "copes")),
    (1, "ask", "Should one over-long log line make the whole program exit with an error?"),
    (1, "unknown", "The changelist description doesn't say why the limit is 64."),
    (1, "unknown", "The description of CL 101 gives no reason for the limit, and doesn't say whether callers should retry."),
    (1, "to_check", "Check whether anything outside this change relies on longer writes."),
    (1, "to_check", "Look at who reads `errors`: a total that starts above 0 is reported as a failure."),
    (2, "issue", "`baud` came straight after the register pointer."),
    (2, "solution", "`flags` sits between `regs` and `baud`, so every later field moves."),
    (2, "solution", "`flags` is never set in the code shown, so it holds whatever `uart_init` leaves there."),
    (2, "solution", "Nothing in this batch reads or writes `flags`."),
    (2, "solution",
     "Any code that includes the old header has to be rebuilt, because every field after `flags` has a "
     "new offset."),
    (2, "solution",
     "Both listed callers pass a named register, `REG_CTRL` or `REG_STATUS`, so neither sends a negative "
     "one."),
    (2, "solution", "`hal_write` still returns 0 every time, so `uart_init` returns the same value as before."),
    (2, "solution", "`hal_read` still takes a signed `reg`, so the two functions no longer match."),
    (2, "solution", "The declaration and the definition change together, so no caller sees two versions."),
    (3, "solution",
     "A logger starts at level 2. CL 105 replaces the level 1 that CL 103 set, so level 1 never reaches "
     "the final code."),
    (3, "solution", "`logger_level` returns the stored level. Nobody outside tests calls it yet."),
    (3, "solution", "Nobody calls `logger_level` yet."),
    (3, "solution", "`logger_write` doesn't look at the level, so every message still goes out."),
    (3, "solution", "`level` is only read by `logger_level`, and nothing calls that function yet."),
    (4, "issue", "Each step added 2 to `n`."),
    (4, "solution", "Each step adds 3 to `n`, and `level` is still set to 3 every time."),
    (4, "solution", "`n` now grows by three on every call, and the return value still comes from `base`."),
    (4, "solution", "No code outside tests calls `svc::Engine::step`, in the code this review has read."),
    (4, "solution", "No code outside tests calls `svc::Engine::step`, so only tests can notice a direct call."),
    (4, "solution", "`svc::Engine::step` has no callers outside tests, and nothing here says whether any test calls it."),
    (4, "solution", "The author says the engine should step by three, but not why."),
    (4, "unknown", "The changelist description doesn't say why the step is 3."),
]

# what is about all code, without a name or a fact for it: "in the code this review has read" may be added
MAY_BE_LIMITED = ("Nothing reads the tally yet.", "Nobody outside tests calls it yet.", "nothing calls that function yet.")

REFUSED = [
    (1, "solution", "None of the 2 listed callers checks the result."), (1, "solution", "All of the callers check the result."),
    (1, "solution", "Both callers of `uart_send` still compare the result."), (1, "solution", "No caller ever checks the result."),
    (1, "solution", "Both of them check the result."),
    (1, "solution", "Nobody else calls `uart_send`, and nobody checks the result."),
    (1, "solution", "`logger_flush` checks the result."), (1, "solution", "`logger_write` ignores the result."),
    (1, "solution", "`logger_write` throws the result away and `logger_flush` checks it."),
    (1, "solution", "`logger_write` now discards the return value."), (1, "solution", "`logger_flush()` compares `-2` with 0."),
    (1, "solution", "`logger_flush` tests the result of `uart_send`."),
    (1, "solution", "The body of `logger_flush` checks the result."),
    (1, "solution", "The code of `logger_flush` checks the result."),
    (1, "solution", "The first line of `logger_flush` checks the result."),
    (1, "solution", "The body of `logger_write` ignores the result."),
    (1, "connection", "`logger_write` ignores the result.", ("E2", "logger_write", "copes")),
    (1, "connection", "It ignores `-2` and returns 0 as before.", ("E2", "logger_write", "side_effect")),
    (1, "solution", "Nobody calls `uart_send` with more than 64 bytes."),
    (1, "solution", "Nobody in the listed code checks the result."),
    (1, "solution", "Only one caller ignores the result, and none checks it."),
    (1, "solution", "Until now, `uart_send` returned `-2` only when the hardware failed."),
    (4, "solution", "No code calls `svc::Engine::step`, so only tests can notice a direct call."),
    (4, "solution", "No code calls `svc::Engine::step`, and nothing outside tests reads `n`, so only tests can notice."),
    (4, "solution", "No code outside tests calls `svc::Engine::step`, so only tests call it."),
    (4, "solution", "No code calls `svc::Engine::step`, not even tests."),
    (1, "solution", "`uart_send` has no callers outside tests."), (1, "solution", "There are no callers of `uart_send`."),
    (1, "solution", "None of the callers shown here checks the result."), (1, "solution", "No code shown here calls `uart_send`."),
    (1, "solution", "None of the 65 bytes is sent."), (1, "solution", "The check on line 999 comes first."),
]
LIMITED = [
    (1, "solution", "Nothing resets `errors`."),
    (1, "solution", "Nothing else writes `errors`."),
    (1, "solution", "Nothing looks at `errors`."),
    (1, "solution", "Nothing depends on the return value of `uart_send`."),
    (1, "solution", "Nothing sees the new result."),
    (2, "solution", "Nothing initializes `flags`."),
    (1, "solution", "Every caller sends fewer than 64 bytes."),
    (1, "solution", "All callers retry when they get `-2`."),
    (1, "solution", "Every caller of `uart_send` treats `-2` as a failure."),
    (1, "solution", "No caller notices a refused write."),
    (1, "solution", "No other function touches `errors`."),
    (1, "solution", "All other code ignores `errors`."), (1, "solution", "Nobody notices when a write is refused."),
    (1, "solution", "`errors` is never reset."), (1, "solution", "`errors` never reaches the program's exit status."),
    (1, "solution", "Callers never learn why."), (1, "solution", "None of the callers use `errors`."),
]
# true too, and close to what the rules refuse
CLOSE = [
    (1, "solution", "One caller of `logger_flush` checks the result."),
    (1, "solution", "Some calls to `logger_flush` test the result."),
    (1, "solution", "Not every caller checks the result."), (1, "solution", "Not all callers of `uart_send` check the result."),
    (1, "solution", "`main` ignores the result of `logger_write`."),
    (1, "solution", "`logger_write` ignores the result only when it is 0."),
    (1, "solution", "The check on line 16 comes first."), (1, "solution", "Lines 16 to 18 refuse the write."),
    (1, "solution", "The change adds eight lines."), (1, "solution", "Nothing is added to `tx`, and nobody reads `tx`."),
    (1, "ask", "Is it fine that `logger_flush` ignores the result?"),
    (2, "solution", "The three fields after `flags` move."),
    (2, "solution", "The two declarations in this header now differ: `hal_read` takes an `int`, `hal_write` an `unsigned`."),
    (3, "solution", "The header gains two lines: the field `level` and the function `logger_level`."),
]


@pytest.fixture(scope="module")
def facts(split, demo):  # noqa: F811
    return {b: (f := _demo(split, demo, ids), prompt(f)) for b, ids in BATCHES.items()}


def _say(facts, batch, slot, text, join=None, cites=None):
    """What is wrong with one sentence, citing every fact but people's words, or only `cites`: whether it is refused, given its
    limit, or a slip of style."""
    f, asked = facts[batch]
    said = {"text": text, "cites": sorted(cites or (i for i in asked.ids if i[0] != "D"))}
    if slot == "connection":
        cause, place, verdict = join
        out = {"connections": [{**said, "cause": cause, "place": next(p.id for p in f.places if p.label == place),
                                "verdict": verdict}]}
    elif slot == "ask":
        out = {"points": [{**told("It returns `-2`.", said["cites"]), "kind": "check", "ask": text}]}
    else:
        out = {slot: [said]} if slot in ("unknown", "to_check") else {slot: told(text, said["cites"])}
    part = "point" if slot == "ask" else slot
    mine = [p for p in check_answer(Answer.model_validate(out), f, asked)[1] if p.part.split()[0] == part]
    return ("refused" if any(not p.style and not p.absolute for p in mine) else "limited" if any(p.absolute for p in mine)
            else "style" if mine else "", [p.reason for p in mine])


@pytest.mark.parametrize("row", [*TRUE, *CLOSE], ids=lambda r: r[2][:70])
def test_true_prose_is_left_alone(facts, row):
    got, why = _say(facts, *row)
    assert got == "" or got == "limited" and row[2].endswith(MAY_BE_LIMITED), why


def test_our_word_for_the_code_that_was_read_is_a_slip(facts):
    for text in ("No parsed code reads `tx`.", "Nothing in the parsed code reads `tx`.", "The parsed files show `tx`."):
        got, why = _say(facts, 1, "solution", text)
        assert got == "style" and "parsed" in why[0], why


@pytest.mark.parametrize("row", REFUSED, ids=lambda r: r[2][:70])
def test_what_the_facts_contradict_is_refused(facts, row):
    got, why = _say(facts, *row)
    assert got == "refused", why


@pytest.mark.parametrize("row", LIMITED, ids=lambda r: r[2][:70])
def test_a_claim_about_all_code_is_limited(facts, row):
    effects = [c.id for c in facts[row[0]][0].causes][:2]
    for cites in (None, effects):                          # neither every fact nor the effects alone cover it
        got, why = _say(facts, *row, cites=cites)
        assert got == "limited", why


@pytest.mark.parametrize("text", [
    "Every caller of `errors` reads it, and no caller of `uart_send` checks the result.",
    "No caller of `uart_send` checks the result, and every caller of `errors` reads it."])
def test_each_claim_of_a_sentence_is_held_against_its_own_places(facts, text):
    f, asked = facts[1]
    alone = f.model_copy(update={"places": [p for p in f.places if p.label != "logger_flush"]})     # every one compares it
    for one, shown in ((alone, prompt(alone)), (f, asked)):
        got, [why] = _say({1: (one, shown)}, 1, "solution", text, cites=["E2"])
        assert got == "refused" and why.lower().startswith('says "no caller" about what is done with the result'), why


@pytest.mark.parametrize("text", [
    "Nobody else reads `tx`, and nobody calls `uart_send`.", "Nobody calls `uart_send`, and nobody else reads `tx`.",
    "Nobody else reads `tx`; nobody calls `uart_send`.", "Nobody else reads `tx` and nobody calls `uart_send`.",
    "Nobody else reads `tx`, nobody calls `uart_send`.", "Nobody calls `uart_send`, but the other function is gone.",
    "Nobody calls `uart_send`, and nobody reads `tx` except `main`.", "While no other caller stops, nobody calls `uart_send`.",
    "Nobody calls `uart_send` because the other function replaced it.",
    "Nobody calls `uart_send` and some other function is new.", "Nobody calls `uart_send`, which the other function replaced.",
    "Nobody calls `uart_send` when the other flag is set.", "Nobody calls `uart_send`, as other code does the work.",
    "Nobody calls `uart_send` (the other function replaced it).", "Nobody calls `uart_send` — the other function does the work.",
    "Nobody calls `uart_send` so the other function runs.",
    "Nobody calls `uart_send` now that code in other files does the work.",
    "Nobody calls `uart_send` from the other file.", "Nobody calls `uart_send`, and `tx` is set in other files.",
    "Among other things, nobody calls `uart_send`.",
    "Nobody calls `uart_send` (the loop copies everything except the tail).",
    "Nobody calls `uart_send`, and nobody reads `tx`, except `main`.",
    # these may be true, but who is left out at the end isn't everyone listed: refusing them is the cheaper fault
    "Nobody reads `errors` while a write runs, except `main`.",
    "Nobody calls `uart_send` directly, since `logger_write` wraps it, except `logger_flush`.",
    "Nobody calls `uart_send`, and the loop copies everything, except the tail."])
def test_else_other_and_except_limit_only_the_claim_of_their_own_clause(facts, text):
    got, why = _say(facts, 1, "solution", text)
    assert got == "refused" and why[0].lower().startswith('says "nobody", but L'.lower()), why


@pytest.mark.parametrize("text", [
    "Nobody else calls `uart_send`.", "Nobody calls `uart_send`, except `logger_write` and `logger_flush`.",
    "Except for `logger_write`, nobody calls `uart_send`.",
    "Apart from `logger_write` and `logger_flush`, nobody calls `uart_send`.",
    "Nobody calls `uart_send` besides `logger_write`, `logger_flush`, and `main`.",
    "Of the other functions, none calls `uart_send`.", "No caller other than `logger_write` calls `uart_send`.",
    "Besides `logger_write`, `logger_flush`, and `main`, nobody calls `uart_send`.",
    "Nobody else calls `uart_send`, and nobody calls `uart_errors` except `main`.",
    "Nobody calls `uart_send` (except `logger_write` and `logger_flush`).",
    "`main` reads `errors`; it is never read anywhere else.", "Nobody calls `uart_send` from any other file.",
    "Nobody reads `errors` in other files.", "Nobody calls it from other places, though `uart_send` is public.",
    "Nobody calls `uart_send`, and nobody reads `errors`, except `logger_write`, `logger_flush` and `main`."])
def test_a_limit_of_a_claim_s_own_clause_still_counts(facts, text):
    got, why = _say(facts, 1, "solution", text)
    assert got != "refused", why


def test_a_claim_is_held_against_what_it_names_itself(facts):
    """`errors` is read and `uart_errors` is called, but that isn't what the second claims are about."""
    for text, want in (
            ("Nobody else reads `errors`, and nobody reads `tx`.", "limited"),
            ("Nobody reads `errors`, and nobody else reads `tx`.", "refused"),
            ("Nobody else calls `uart_errors`, and nobody calls `hal_write`.", "limited"),
            ("Nobody else changes `uart_send`, and nobody calls it.", "refused"),
            ("Nobody else calls `uart_errors`, and nobody calls the wrapper of `hal_write`.", "refused"),       # in doubt
            ("Nobody else reads `errors`, and nobody reads it or `tx`.", "refused"),
            ("Nobody reads `tx`, `errors`, or `len`.", "refused"),
            ("Nobody reads `tx` or the `errors` counter.", "refused"), ("Nobody reads `tx` nor `errors`.", "refused"),
            ("Nobody reads `tx`, and nothing of `errors`.", "refused"),
            ("Nobody reads `tx` or even `errors`.", "refused"), ("Nobody reads `tx` as well as `errors`.", "refused"),
            ("Nobody reads `tx` or reads `errors`.", "refused"),
            ("Nobody calls `hal_write` or its wrapper `uart_send`.", "refused")):
        got, why = _say(facts, 1, "solution", text)
        assert got == want, (text, why)


def test_a_second_claim_needs_its_own_limit(facts):
    got, why = _say(facts, 1, "solution", "No other caller retries it, and nobody frees the buffer.")
    assert got == "limited", why
    apart = {c.word: c.others for c in claims("No other caller checks it, and nobody frees the buffer")}
    assert apart == {"No other caller": True, "nobody": False}


@pytest.mark.parametrize("text", [
    "No reader of `errors` checks it.", "Every reader of `errors` ignores it.",
    "Every caller of `errors` checks it, and nobody checks `len`."])
def test_what_is_done_with_a_field_is_not_what_is_done_with_the_result(facts, text):
    assert _say(facts, 1, "solution", text)[0] == "limited"


def test_a_function_whose_calls_are_handled_differently_is_not_judged(facts):
    f, _ = facts[1]
    twin = next(p for p in f.places if p.label == "logger_write").model_copy(update={"id": "L9", "handling": "ignored"})
    f = f.model_copy(update={"places": [*f.places, twin]})
    assert _say({1: (f, prompt(f))}, 1, "solution", "`logger_write` ignores the result.")[0] == ""


def test_a_signature_is_about_the_result_only_when_the_return_type_changed(facts):
    f, asked = facts[2]
    [sig] = [c.id for c in f.causes if c.kind == "signature"]
    text = "It passes `REG_STATUS`, so the unsigned parameter changes nothing here."

    def say(verdict, f=f):
        return _say({2: (f, prompt(f))}, 2, "connection", text, (sig, "uart_send", verdict))
    assert next(p.handling for p in f.places if p.label == "uart_send") == "ignored" and f.new_type == []
    assert say("ignores")[0] == "refused" and [say(v)[0] for v in ("copes", "side_effect", "unclear")] == [""] * 3
    typed = f.model_copy(update={"new_type": [sig]})
    assert say("ignores", typed)[0] == "" and say("copes", typed)[0] == "refused"
    assert "or a new return type, and nowhere else" in " ".join(asked.text.split())
    assert "its return type changed too" not in asked.text and "its return type changed too" in prompt(typed).text
