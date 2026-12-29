"""A model that answers from a script: each call goes to `answer(system, user)`, whose dict is the reply."""
from collections.abc import Callable


class ScriptedLlm:
    def __init__(self, answer: Callable[[str, str], dict], model: str = "big"):
        self.answer, self.model, self.prompts, self.images = answer, model, [], []

    max_output_tokens = None
    cap = 32768

    @property
    def base(self):
        return 8192

    def with_start(self, limit):
        return self

    def start_log(self):
        pass

    def take_log(self):
        return []

    def complete_json(self, system, user, schema, images=(), once=False):
        self.prompts.append(user)
        self.images.append(tuple(images))
        out = self.answer(system, user)
        if isinstance(out, Exception):
            raise out
        return schema.model_validate(out)

    def start_usage(self):
        pass

    def take_usage(self):
        return None

    def ping(self):
        return True


def intro_answer(user: str) -> dict:
    """A passing introduction for any intro prompt (spec 2026-10-09-review-introduction §4.3): every thread introduced
    citing its first story, the route in the threads' order."""
    import re
    body = user.split("THREAD DETAILS (id", 1)[1].split("CONNECTIONS (a", 1)[0]
    rows = re.findall(r"^(T\d+) \| ", body, re.M)
    first = dict(re.findall(r"^(T\d+) \|.*\n(?:  (?:modules|files): .*\n)*  stories: (S\d+) ", body, re.M))
    return {"whole": "The change reworks the UART driver. It spans the driver and the code that calls it. Each thread "
                     "below says what it adds. The main risk is a caller that misses a new result.",
            "whole_cites": rows[:1],
            "threads": [{"id": t, "intro": f"This thread holds {first.get(t, t)} and what builds on it. Its code sits in "
                                           "the driver. Its open checks say what to confirm.",
                         "cites": [first.get(t, t)]} for t in rows],
            "route": [{"thread": t, "reason": "This thread comes next in the change.", "skim": False, "cites": [t]}
                      for t in rows]}


def design_answer(user: str) -> dict:
    """A passing design text for any design prompt (spec 2026-11-02 §10): the verdict names the first check, one concern
    and one ownership line cite the first story, and every walk-through and condition is named."""
    import re
    causes = re.findall(r"^(c[0-9a-f]{10}) \| ", user, re.M)
    first = re.search(r"^  stories: (S\d+) ", user, re.M)
    sid = first.group(1) if first else "S1"
    return {"verdict": "The change holds together. Settle whether its callers handle the new results.",
            "verdict_causes": causes[:1],
            "concerns": [{"text": "Callers handle the new results", "how": "Each caller now checks what it gets back.",
                          "stories": [sid], "assessment": "right"}],
            "ownership": [{"tag": "right", "text": "The driver owns the new checks.", "cites": [sid]}],
            "walks": [{"id": w, "title": f"Case {i} of the change", "lead": "It follows the call to where the change "
                       "lands."} for i, w in enumerate(re.findall(r"^(W\d+) \| ", user, re.M), 1)],
            "conditions": [{"id": g, "false_case": "Writes that fit"} for g in re.findall(r"^(G\d+) \| ", user, re.M)]}


READ_TITLES = ["Long writes are refused and counted", "The logger gets a level",
               "The UART struct grows, and registers become unsigned", "The engine steps by 3, not 2"]
READ_SHORTS = ["Long writes refused", "Logger level", "UART struct grows", "Engine steps by 3"]


def read_step(user: str) -> str:
    """Which call of the guided read a prompt is: "reasons", "check", "batches", "points", "opening", "rewrite" for a text that its
    creator wants written again, or the title of the batch to explain."""
    import re
    if user.startswith("Write 1 text"):
        return "rewrite"
    if user.startswith("Find out why"):
        return "reasons"
    if user.startswith("Check each claim"):
        return "check"
    if user.startswith("Group the changes"):
        return "batches"
    if user.startswith("Check what somebody wrote"):
        return "points"
    m = re.search(r"^THE BATCH: (.*)$", user, re.M)
    return m.group(1) if m else "opening"


def confirmed(user: str) -> dict:
    """A second look that finds nothing wrong, and no question answered."""
    import re
    return {"reasons": [{"id": i, "why": "It says so.", "text_ok": True, "kind_ok": True, "names_who": False}
                        for i in re.findall(r"^(R\d+) \| ", user, re.M)],
            "questions": [{"id": i, "why": "It doesn't say.", "answered": False, "about_code": False}
                          for i in re.findall(r"^(Q\d+) \| ", user, re.M)]}


def agreed(user: str) -> dict:
    """A second look at what was written that finds nothing wrong, and calls each point proven by the first line shown."""
    import re
    line = re.search(r"^C\d+ \| NEW .*\n(?: +…\n)? *(\d+) [ +~](?: CL \d+)? \|", user, re.M)
    return {"sentences": [{"id": i, "why": "The code shows it.", "right": True, "invented": False, "alone": True,
                           "problem": False}
                          for i in re.findall(r"^(S\d+) \| ", user, re.M)],
            "points": [{"id": i, "why": "The code shows it.", "right": True, "lines": [int(line[1])] if line else [],
                        "proven": True, "question": True, "question_why": ""} for i in re.findall(r"^(P\d+) \| ", user, re.M)]}


def rewritten(user: str) -> dict:
    """A text written again: as it was, with the first line of the wish as its title. A wish for something untrue is refused,
    and so is a guess."""
    import re
    wish = re.search(r"^WHAT THE CHANGE'S CREATOR SAYS IS WRONG[^>]*\n> (.*)", user, re.M)[1]
    if "untrue" in wish:
        return {"why_not": "untrue", "text": None}
    if "guess" in wish:
        return {"why_not": "unknown", "text": None}
    was = re.search(r"^THE TEXT TO WRITE AGAIN[^\n]*\ntitle: (.*)\nwhat: (.*)\nhit: ?(.*)\ncites: (.*)$", user, re.M)
    return {"why_not": "", "text": {"title": wish[:60].rstrip("."), "what": was[2], "hit": was[3], "cites": was[4].split(", ")}}


def _reasons(user: str) -> dict:
    """A changelist whose description has a line on what somebody reported gives that as its trigger. The others, like all of
    the demo's, only say what was done, so their creator is asked."""
    import re
    entries, told = [], user.split("CHANGELISTS:")[1].split("CHANGES (id")[0]
    for cl, text in re.findall(r"^CL (\d+), in its author's words:\n((?:>.*\n?)*)", told, re.M):
        said = re.search(r"^> (.* reported .*)$", text, re.M)
        about = re.search(r"\w+", text).group()
        entries.append({"cl": int(cl), "plain": False, "questions": [] if said else [
            {"text": f"What made you change the {about} now: a bug you hit, or routine work?", "about": "trigger"}],
            "reasons": [{"kind": "trigger", "text": said.group(1), "quote": said.group(1), "source": "description", "parts": []}]
            if said else []})
    return {"changelists": entries}


def read_answer(system: str, user: str) -> dict:
    """The mockup's guided read of the demo's changelists 101 to 105 (spec 2026-12-24-guided-read), every id looked up in
    the prompt."""
    import re

    def one(pattern: str) -> str:
        return re.search(pattern, user, re.M).group(1)
    step = read_step(user)
    if step == "reasons":
        return _reasons(user)
    if step == "check":
        return confirmed(user)
    if step == "points":
        return agreed(user)
    if step == "rewrite":
        return rewritten(user)
    if step == "batches":
        items: dict[str, list[str]] = {t: [] for t in reversed(READ_TITLES)}      # not in reading order
        for pid, row in re.findall(r"^ *([PX]\d+) \| (.*)$", user, re.M):
            k = 0 if "uart_send" in row else 3 if "engine" in row else 1 if "logger" in row else 2
            items[READ_TITLES[k]].append(pid)
        return {"batches": [{"title": t, "short": READ_SHORTS[READ_TITLES.index(t)], "items": i} for t, i in items.items()]}
    if step == READ_TITLES[0]:
        tally, counted, refused = one(r"^(E\d+) .*`st->tx\+\+`"), one(r"^(E\d+) .*`\*err \+= 1`"), one(r"^(E\d+) .*`return -2`")
        at = {name: one(rf"^(L\d+) \| `{name}` calls") for name in ("logger_write", "logger_flush", "main")}
        return {"kind": "changed",
                "issue": {"title": "Every write looked like a success",
                          "what": "`uart_send` pushed out every byte it was given, and always returned 0.",
                          "hit": "Callers could check the result, but it told them nothing.",
                          "cites": ["C1", one(r"^(A\d+) \| before this change")]},
                "solution": {"title": "Long writes are refused and counted",
                             "what": "A write longer than 64 bytes sends nothing at all. It adds 1 to `errors` and returns `-2`.",
                             "hit": "Shorter writes go out as before, and each byte is tallied.",
                             "cites": [counted, refused, tally]},
                "points": [{"kind": "check", "title": "One long line fails the whole program",
                            "what": "`main` returns the error count.",
                            "hit": "Any refused write makes the exit status nonzero.",
                            "ask": "Should one long log line make the whole program exit with an error?",
                            "cites": [counted], "checks": re.findall(r"^(K\d+) \| Not judged", user, re.M)[:1],
                            "places": [at["main"]]}],
                "connections": [
                    {"cause": refused, "place": at["logger_write"], "verdict": "copes", "checks": [],
                     "text": "This branch could not run before. Now a long line is dropped whole and counted."},
                    {"cause": refused, "place": at["logger_flush"], "verdict": "ignores",
                     "checks": [one(r"^(K\d+) \| Result")], "text": "It always sends 1 byte, so it can't get `-2`."},
                    {"cause": counted, "place": at["main"], "verdict": "side_effect",
                     "checks": [one(r"^(K\d+) \| Unchanged reader")],
                     "text": "A refused write now makes the program exit with an error."}],
                "unknown": [{"text": "The changelist description doesn't say why the limit is 64.", "cites": [refused]}]}
    if step in READ_TITLES:
        k = READ_TITLES.index(step)
        issue = (("No log level", "The logger had no level."), ("Registers were signed", "Register numbers were signed."),
                 ("Steps were too short", "`step` added 2."))[k - 1]
        solution = ("`logger_init` sets `level` to 2, and `logger_level` reads it back.", "`Uart` gains `flags`, and "
               "`hal_write` takes an `unsigned reg`.", "Each step adds 3.")[k - 1]
        return {"kind": ("new", "changed", "fix")[k - 1],
                "issue": {"title": issue[0], "what": issue[1], "hit": "", "cites": ["C1"]},
                "solution": {"title": step, "what": solution, "hit": "", "cites": ["C1"]},
                "points": [], "connections": [], "to_check": [], "unknown": []}
    ids = re.findall(r"^(B\d+) \| ", user, re.M)
    part = {name: one(rf"^(M\d+) \| {name} \|") for name in ("app", "service", "driver", "hal")}
    return {"headline": {"text": "Sending over 64 bytes to the UART now fails, and the failure is counted",
                         "cites": ids[:1]},
            "systems": [{"component": part["app"], "text": "Logs a line, then exits with the UART's error count."},
                        {"component": part["service"], "text": "Passes text on, and counts the lines it couldn't send."},
                        {"component": part["driver"], "text": "Pushes bytes out one at a time."},
                        {"component": part["hal"], "text": "Writes the control and status registers."}],
            "passes": [{"src": part["app"], "dst": part["service"], "text": "sets it up"},
                       {"src": part["service"], "dst": part["driver"], "text": "sends bytes"},
                       {"src": part["driver"], "dst": part["hal"], "text": "sets a register"}]}


# ------------------------------------------------------------------ the animated scenes of the first batch (spec 2026-12-27 §6)
def _box(id_: str, at: str, label: str, **more) -> dict:
    return {"id": id_, "kind": "box", "at": at, "label": label, **more}


def uart_scene(name: str = "A long write", point: bool = False) -> dict:
    """A true scene of the first batch, on the lines of `uart_send` in both versions. One of a `point` has no Before."""
    before = {"things": [_box("msg", "caller", "100 bytes"), _box("ok", "driver", "0: fine", shown=False)], "steps": [
        {"text": "A caller hands 100 bytes to the driver.", "takes": 1.5, "source": "illustration",
         "values": [{"name": "len", "value": "100", "code": "len", "source": "illustration"}]},
        {"text": "The driver sends every byte, however many there are.", "takes": 1.5, "source": "code",
         "moves": [{"thing": "msg", "do": "go", "to": "driver"}], "runs": [{"line": 14}, {"line": 15, "after": 0.7}]},
        {"text": "The caller hears that all went well.", "takes": 1.5, "source": "code",
         "moves": [{"thing": "ok", "do": "appear"}, {"thing": "ok", "do": "go", "to": "caller", "after": 0.7}],
         "runs": [{"line": 16}]}]}
    now = {"things": [_box("msg", "caller", "100 bytes"), _box("no", "driver", "-2: refused", look="bad", shown=False)], "steps": [
        {"text": "The same caller hands over 100 bytes.", "takes": 1.5, "source": "illustration",
         "values": [{"name": "len", "value": "100", "code": "len", "source": "illustration"}]},
        {"text": "100 is more than 64, so the driver counts an error.", "takes": 1.5, "source": "code",
         "moves": [{"thing": "msg", "do": "go", "to": "driver"}], "runs": [{"line": 16}, {"line": 17, "after": 0.7}]},
        {"text": "It sends nothing and returns -2.", "takes": 1.5, "source": "code",
         "moves": [{"thing": "no", "do": "appear"}, {"thing": "no", "do": "go", "to": "caller", "after": 0.7}],
         "runs": [{"line": 18}]}]}
    return {"name": name, "pitch": "Follow 100 bytes to the driver.",
            "layout": {"kind": "places", "slots": [{"id": "caller", "name": "Caller", "col": 0, "row": 0},
                                                   {"id": "driver", "name": "Driver", "col": 2, "row": 0}]},
            "code": [{"path": "driver/uart.c", "old": [13, 16], "new": [13, 24]}],
            "before": None if point else before, "now": now, "confirm": ["Whether anybody writes 100 bytes."]}


def scene_answer(user: str) -> dict:
    """The scenes of a guided read: one for its first batch and for each point of it, none for the others. Drawn again it has the
    wish as its name; a wish for something untrue is drawn with a line that is none of the code. A second look finds all right."""
    import re
    if "THE SCENE TO CHECK:" in user:
        ids = re.findall(r"^ *(W|Q\d+|[BN]L|[BN]\d+(?:\.V\d+)?) \| ", user, re.M)
        return {"verdicts": [{"id": i, "why": "The lines say so.", "right": True} for i in ids],
                "shows": {"why": "", "before": True, "now": True}}
    if READ_TITLES[0] not in user:
        return {"none_because": "It changes a number.", "scene": None}
    point = "WHAT STILL GOES WRONG" in user
    if "THE SCENE TO DRAW AGAIN:" not in user:
        return {"none_because": "", "scene": uart_scene(point=point)}
    wish = re.search(r"WHAT THE CHANGE'S CREATOR WANTS[^>]*\n> (.*)", user)
    scene = uart_scene(wish[1][:60] if wish else "Another idea", point)
    scene["now"]["steps"][0]["text"] = "The same caller hands over 100 bytes at once."
    if wish and "untrue" in wish[1]:
        scene["now"]["steps"][1]["runs"][0]["line"] = 99
    return {"changed": "It is another picture.", "scene": scene}
