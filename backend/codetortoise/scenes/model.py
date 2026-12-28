"""An animated scene as data (spec 2026-12-25-animated-scenes §3). A model writes it and the player draws it.

A scene names lanes, places and cells, never pixels, so code can check it and nothing a model wrote runs in a browser.
What makes no sense by itself (an unknown look, a time below nothing, a field that doesn't exist) is no scene and fails
to parse. What is wrong only beside the rest of the scene or the code is named by `check.problems`, for the model to
mend.
"""
from __future__ import annotations

from typing import Annotated, Literal, Self, get_args

from pydantic import BaseModel as PydanticModel
from pydantic import ConfigDict, Field, model_validator

Look = Literal["plain", "main", "new", "good", "bad", "waiting", "faded"]
Source = Literal["code", "field", "creator", "illustration"]       # "creator" is set by code alone (§4)
Text = Annotated[str, Field(min_length=1)]
Seconds = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class BaseModel(PydanticModel):
    """A misspelt field would otherwise be dropped in silence, and the scene drawn without it."""
    model_config = ConfigDict(extra="forbid")


class Excerpt(BaseModel):
    """Lines of one file, shown as the diff of the two ranges. Both ends are in; None: nothing of that version."""
    path: Text
    old: tuple[int, int] | None
    new: tuple[int, int] | None


class Slot(BaseModel):
    """A lane, from top to bottom in the order given, or a place on a board of 8 columns and 5 rows."""
    id: Text
    name: str
    col: int = 0                      # places only
    row: int = 0


class Layout(BaseModel):
    kind: Literal["lanes", "graph", "places", "grid"]
    slots: list[Slot] = []            # lanes and places; a graph has the board's cells, a grid those numbered from 0
    cells: int = 0                    # grid: how many
    counts: dict[Look, str] = {}      # grid: what each look is counted as, "good": "Delivered"
    panel: str = ""                   # the title of a panel of text; "" for none


class Thing(BaseModel):
    """Something on the stage. In lanes its place from left to right is the moment it appears."""
    id: Text
    kind: Literal["box", "dot", "bar", "label", "link"]
    label: str = ""
    look: Look = "plain"
    at: str = ""                      # lane or place id; "col,row" in a graph; cell number in a grid; "panel"
    ends: tuple[str, str] | None = None                            # a link's two things
    shown: bool = True                # there from the start

    @model_validator(mode="after")
    def _only_a_link_has_ends(self) -> Self:
        if (self.kind == "link") != (self.ends is not None):
            raise ValueError("a link has two ends, and nothing else has any")
        return self


class Move(BaseModel):
    """One change of one thing. A hidden thing may move too: that is how it gets back to where it appears next.

    "grow" makes a bar longer for as long as it lasts. In lanes the bar then ends at the moment the move ends, so a bar
    that grows on into the next step has a move in each."""
    thing: str
    after: Seconds = 0                # into its step
    takes: Seconds = 0.6
    do: Literal["appear", "disappear", "go", "grow", "look", "label"]
    to: str = ""                      # go: where, as in Thing.at; look: which; label: the new words

    @model_validator(mode="after")
    def _a_look_is_one_of_the_looks(self) -> Self:
        if self.do == "look" and self.to not in get_args(Look):
            raise ValueError(f"there is no look {self.to!r}")
        return self


class Run(BaseModel):
    """From this moment on, `actor` runs this line, until its next Run."""
    after: Seconds = 0
    actor: str = ""
    excerpt: int = 0                  # which of Scene.code, from 0
    line: int | None                  # its number in the old file (Before) or the new (Now); None: nothing of it runs
    thing: str = ""                   # what the line acts on
    stack: str = ""                   # the id of the call path that led to this line, of those offered; "" when there is none


class Value(BaseModel):
    """From this moment on, `name` has this value in the list of values."""
    after: Seconds = 0
    actor: str = ""
    name: Text
    value: str
    code: str = ""                    # its name in the code
    source: Source


class Step(BaseModel):
    """One sentence, with what happens while it is told."""
    text: Text
    takes: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    source: Source
    moves: list[Move] = []
    runs: list[Run] = []
    values: list[Value] = []


class Act(BaseModel):
    things: list[Thing]
    steps: list[Step]


class Scene(BaseModel):
    name: Text
    pitch: Text
    layout: Layout
    code: list[Excerpt]
    before: Act | None                # None: the change only adds
    now: Act
    confirm: list[Text]               # what the scene relies on and the code doesn't say
