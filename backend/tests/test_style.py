"""Microsoft style and Diátaxis modes for LLM text: the checkable rules."""
from codetortoise.llm.style import MODES, STYLE, check_style, internal_words, is_about_prompt


def test_the_rule_set_names_the_guide_and_each_mode():
    assert "Microsoft Writing Style Guide" in STYLE and "active voice" in STYLE
    assert set(MODES) == {"explanation", "how-to", "headline"}
    assert "Diátaxis" in MODES["explanation"] and "imperative verb" in MODES["how-to"]


def test_banned_words_and_exclamations_are_flagged():
    assert check_style("Please simply check the result.", "explanation") == ["avoid 'Please'", "avoid 'simply'"]
    assert check_style("It's just easy, e.g. here etc.", "explanation") == [
        "avoid 'just'", "avoid 'easy'", "avoid 'e.g.'", "avoid 'etc.'"]
    assert check_style("This breaks the build!", "explanation") == ["avoid '!'"]


def test_code_is_not_prose():
    assert check_style("logger_flush checks `rc != 0` and `!ptr`; simply_read stays.", "explanation") == []
    assert check_style("uart_send returns -2 when len != 0.", "explanation") == []


def test_long_sentences_are_flagged():
    long = " ".join(["word"] * 31) + "."
    assert check_style(long, "explanation") == ["sentence over 30 words"]
    assert check_style(" ".join(["word"] * 30) + ". Short one.", "explanation") == []


def test_headlines_are_short_with_no_final_period():
    assert check_style("logger_flush ignores -2", "headline") == []
    assert check_style("logger_flush ignores -2.", "headline") == ["headline ends with a period"]
    assert check_style("one two three four five six seven eight nine", "headline") == ["headline over 8 words"]


def test_how_to_steps_start_with_an_imperative_verb():
    for ok in ("Check that logger_flush handles -2.", "Run the uart tests.", "Confirm `err` is reset.", "Pass -2 to the caller.",
               "Focus on the -2 path."):
        assert check_style(ok, "how-to") == [], ok
    for bad in ("The caller ignores -2.", "Checks the result.", "Checking the result.", "You should check it.",
                "Verified by tests."):
        assert check_style(bad, "how-to") == ["step does not start with an imperative verb"], bad


def test_internal_words_are_our_ids_and_our_names_for_things():
    assert internal_words("Story S1 and flows of P12, then S1", "") == ["Story", "S1", "flows", "P12"]
    assert internal_words("T1 X2 E3 L4 are set by K5 and P4_x", "") == ["T1", "X2", "E3", "L4"]
    assert internal_words("An overflow in `thread_start` starts partial writes", "") == []


def test_our_names_for_the_prompt_are_internal():
    assert internal_words("The facts don't say, and the prompt or these facts neither", "") == ["The facts", "the prompt",
                                                                                               "these facts"]
    for said, ours in (("Facts don't say why.", "Facts"), ("The provided facts", "The provided facts"),
                       ("The known facts", "The known facts"), ("The fact list ends", "The fact list"),
                       ("This prompt", "This prompt"), ("The A fact says so", "The A fact"), ("an A3 fact", "an A3 fact"),
                       ("No parsed code uses it", "parsed code"), ("in the parsed files", "parsed files")):
        assert internal_words(said, "") == [ours] and is_about_prompt(ours), said
        assert internal_words(said, "print_facts(); show_prompt(); parsed = 1; fact") == []
    assert internal_words("It rests on the fact that a prompt is shown, a fact of life", "") == []
    assert internal_words("The facts and the prompt are printed", "print_facts(); PROMPT") == []
    assert [is_about_prompt(w) for w in ("The facts", "the prompt", "story", "P1")] == [True, True, False, False]


def test_part_of_is_plain_english():
    assert internal_words("Part of the write goes out, the first part of it", "") == []
    assert internal_words("See part 2, this part and the parts", "") == ["part", "parts"]


def test_a_word_or_id_the_code_uses_is_not_internal():
    for shown in ("thread_start(&w)", "startThread", "DMAThread t;", "THREAD_MAX", "a thread", "pthread_join(t)"):
        assert internal_words("Worker threads are joined by the thread", shown) == []
    assert internal_words("The part flows on", "party overflow threads") == ["part", "flows"]
    assert internal_words("Both stories are read", "struct Story *s") == []
    assert internal_words("P4 and P5 and L1 are cleared", "P4 = 0; clear(L1_BASE);") == ["P5", "L1"]
