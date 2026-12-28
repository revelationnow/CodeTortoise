"""An animated scene from a model (spec 2026-12-27-issue-then-solution §5 and §6, 2026-12-25-animated-scenes §4 and §5): a first
drawing, and another of one that is wrong.

A scene may cost four calls at most, so nothing here asks in secret: `propose` and `drawn_again` make one call each, and a reply
that is cut off or no JSON isn't asked for again; a scene that stands whole in it is kept. What goes wrong is told in notes and
never raised: a review is whole without a scene."""
from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ValidationError, model_validator

from codetortoise.llm.batches import LIMIT
from codetortoise.llm.chapter_answer import Text
from codetortoise.llm.chapter_prompt import flat
from codetortoise.llm.ledger import Refused
from codetortoise.llm.replies import Asker, Call
from codetortoise.llm.scene_prompt import SYSTEM, SYSTEM_AGAIN, Subject, prompt, prompt_again
from codetortoise.llm.tiers import failure_text
from codetortoise.scenes.check import Files, problems
from codetortoise.scenes.model import Scene

PURPOSE = "draw_scenes"               # in the ledger
TOLD = 12                             # things that make a scene no scene, told to the model


@dataclass
class Idea:
    """A scene as a model gave it."""
    raw: Any                          # its JSON, whatever it is
    scene: Scene | None               # None: it is no scene
    faults: list[str]                 # what has to change: code's problems, and a judge's objections; []: it can be shown
    changed: str = ""                 # in the model's words, when it was drawn again
    earlier: list[str] = field(default_factory=list)       # objections to the drawing before this one
    repeats: bool = False             # drawn again as the scene that was refused
    was: list[Scene] = field(default_factory=list)         # as it came, and after each correction of its sources but the last

    @property
    def name(self) -> str:
        name = self.scene.name if self.scene else self.raw.get("name") if isinstance(self.raw, dict) else None
        return flat(name, 80) if isinstance(name, str) and name.strip() else "the scene"

    @property
    def forms(self) -> list[Scene]:
        """The scene as it came, first, and as it was put right since: a drawing that equals any is this one."""
        return [s for s in (*self.was, self.scene) if s]


def drawing(scene: Scene, *but: str) -> dict:
    """What a scene shows and says, without who vouches for it: another source makes it no other drawing. `but`: fields that
    don't count either."""
    out = scene.model_dump(exclude={*but})
    for act in filter(None, (out["before"], out["now"])):
        for s in act["steps"]:
            del s["source"]
            for v in s["values"]:
                del v["source"]
    return out


# ------------------------------------------------------------------ the answers
class _Answer(BaseModel):             # a wrong type in any of these costs that value, not the answer
    none_because: Text = ""
    changed: Text = ""
    scene: Any = None

    @model_validator(mode="before")
    @classmethod
    def _wrapped_or_bare(cls, v: Any) -> Any:
        """The scene may stand alone, or in a list or an object of its own."""
        if not isinstance(v, dict):
            return v
        if "scene" not in v and _is_scene(v):
            return {"scene": {k: x for k, x in v.items() if k not in ("none_because", "changed")}, "changed": v.get("changed")}
        scene = v.get("scene")
        if isinstance(scene, list) and len(scene) == 1:
            scene = scene[0]
        if isinstance(scene, dict) and "scene" in scene:
            scene = scene["scene"]
        return v | {"scene": scene}

    @property
    def says(self) -> bool:
        return self.scene is not None or bool(self.none_because)


class _Redrawn(_Answer):
    @property
    def says(self) -> bool:
        return self.scene is not None or bool(self.changed)


def _is_scene(v: Any) -> bool:
    return isinstance(v, dict) and {"layout", "now"} <= v.keys()


def _saved[A: _Answer](schema: type[A]) -> Callable[[str], A | None]:
    """Reads the first scene that stands whole in a reply that was cut off or is no JSON; None when there is none."""
    def save(text: str) -> A | None:
        read, at = json.JSONDecoder(), 0
        while (at := text.find("{", at)) >= 0:
            try:
                value, _ = read.raw_decode(text, at)
            except (ValueError, RecursionError):
                at += 1
                continue
            found = schema.model_validate(json.loads(json.dumps(value, ensure_ascii=False).encode("utf-8", "replace")))
            return found if found.says else None           # half a character: "?"
        return None
    return save


def _read(raw: Any, files: Files, changed: str = "") -> Idea:
    try:
        scene = Scene.model_validate(raw)
    except ValidationError as e:
        return Idea(raw, None, [*_no_scene(e)], changed)
    except RecursionError:
        return Idea(None, None, ["it is nested too deep to be a scene."], changed)
    return Idea(raw, scene, problems(scene, files), changed)


def _no_scene(e: ValidationError) -> Iterator[str]:
    """What makes it no scene, in the words of the format: "now.steps.0.takes: Input should be greater than 0 (it is 0)"."""
    errors = e.errors(include_url=False)
    for one in errors[:TOLD]:
        where = ".".join(map(str, one["loc"])) or "the scene"
        what = one["input"]
        yield f"{where}: {one['msg']}" + (f" (it is {flat(str(what), 60)})" if isinstance(what, str | int | float) else "")
    if len(errors) > TOLD:
        yield f"and {len(errors) - TOLD} more like these."


# ------------------------------------------------------------------ the calls
def ask_once[A: BaseModel](asker: Asker, call: Call[A], text: str, save: Callable[[str], A | None],
                          used: str = "the scene is used where it stands whole") -> tuple[A | None, list[str]]:
    """The answer to one call, None when there is none, and notes. `save` as in `Asker.once`; `used` tells
    what that means. The asker remembers a call that brought nothing usable (`unanswered`)."""
    asker.unanswered.append(call.name)
    try:
        answer, cut = asker.once(call, text, save)
        if call.usable(answer):
            asker.unanswered.remove(call.name)
        return answer, [f"{call.name}: {cut}; {used}"] if cut else []
    except Refused as e:
        return None, [f"{call.name}: {asker.stopped or e.reason}"]
    except Exception as e:  # a chapter is whole without a scene
        return None, [f"{call.name}: {failure_text(e)}"]


def propose(asker: Asker, about: Subject, limit: int = LIMIT) -> tuple[Idea | None, str, list[str]]:
    """A model's scene, with what code finds wrong with it; why the model gave none; and notes. One call, whatever comes back.
    Never raises."""
    call = Call(PURPOSE, about.target, about.name, "drew a scene", SYSTEM, _Answer, usable=lambda a: a.says)
    answer, notes = ask_once(asker, call, prompt(about, limit), _saved(_Answer))
    if answer is None:
        return None, "", notes
    if answer.scene is not None:
        return _read(answer.scene, about.files), "", notes
    if not answer.none_because:
        notes.append(f"{call.name}: the answer has none, and doesn't say why")
    return None, answer.none_because, notes


def drawn_again(asker: Asker, about: Subject, old: Idea, wish: str = "", limit: int = LIMIT) -> tuple[Idea | None, list[str]]:
    """What one call makes of a scene with its `faults`, or of its creator's `wish`: with what code finds wrong with it, None when
    nothing came; and notes. Never raises."""
    call = Call(PURPOSE, f"{about.target} ({'wish' if wish else 'again'})", f"{about.name}, drawn again", "drew a scene again",
                SYSTEM_AGAIN, _Redrawn, usable=lambda a: a.says)
    answer, notes = ask_once(asker, call, prompt_again(about, old.raw, old.faults, old.earlier, wish, limit), _saved(_Redrawn))
    if answer is None:
        return None, notes
    if answer.scene is None:
        gone = f"was given up: {flat(answer.changed)}" if answer.changed else "didn't come back"
        return None, [*notes, f'{about.name}: "{old.name}" {gone}']
    return _read(answer.scene, about.files, flat(answer.changed)), notes
