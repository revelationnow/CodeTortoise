"""The guided read's stored shapes (spec 2026-12-24-guided-read §5). The parts of a change are in `parts.py`."""
from __future__ import annotations

from pydantic import BaseModel, Field


class BatchCl(BaseModel):
    """A changelist of a batch."""
    cl: int
    part: bool = False                # it also has changed lines in another batch: "CL 104, part"
    author_text: str = ""             # its description, the author's own words


class Batch(BaseModel):
    """Changes that serve one purpose, read together (§5.2)."""
    id: str                           # "B1", in reading order
    title: str
    parts: list[str]
    cls: list[BatchCl] = Field(default_factory=list)       # those that are known
    files: list[str] = Field(default_factory=list)         # workspace-relative
    reach: int = 0                    # how many functions the change leaves alone it reaches
    other: bool = False               # "Other changes": what no other batch holds
