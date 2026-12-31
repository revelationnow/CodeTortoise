"""FastAPI application: JSON API under /api, React SPA everywhere else."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    StrictStr,
    StringConstraints,
    ValidationError,
    model_validator,
)

from codetortoise import boardstore, filestore, points
from codetortoise.board import drift_lines
from codetortoise.config import program_settings
from codetortoise.design_context import BLOB as CONTEXT_BLOB
from codetortoise.design_context import CAP as CONTEXT_CAP
from codetortoise.design_context import DesignContext, LinkRefused, context_text, load_context, over_cap, read_link
from codetortoise.guided import making, marking, rewriting, served, settling
from codetortoise.guided.callers import callers
from codetortoise.guided.model import Kind
from codetortoise.guided.slides import Role
from codetortoise.health import HealthReport
from codetortoise.impact import ImpactModel, Node
from codetortoise.init_config import scan
from codetortoise.llm import ondemand, request_log, rewrite, tortoise
from codetortoise.llm.design import MAX_INSTRUCTION
from codetortoise.llm.ledger import REDRAWS
from codetortoise.names import cited, names, neighbours
from codetortoise.paths import canon, within
from codetortoise.pipeline import end_design_reruns, end_lost_runs, read_follows
from codetortoise.provenance import tag_board
from codetortoise.reading import Check, Reading, headline_from, marks_seen, with_marks
from codetortoise.services import Services
from codetortoise.sinks import marks, set_mark
from codetortoise.store import told_anchor
from codetortoise.swarm import SwarmError, SwarmNoAnswer
from codetortoise.tidy import tidy
from codetortoise.vcs.model import DriftItem
from codetortoise.vcs.p4runner import P4Error, P4Runner
from codetortoise.vcs.source import SourceBinary, SourceNotAllowed, SourceTooLarge
from codetortoise.web import sharing
from codetortoise.workspaces import Conflict, Gone, Invalid, Registry, Workspace, server_of

COOKIE = "ct_session"
STATIC = Path(__file__).parent / "static"
TERMINAL = {"done", "degraded", "failed"}
FOLLOWS = 600.0                       # seconds that a stream of events goes on for a page that is left open
log = logging.getLogger(__name__)


class LoginRejected(Exception):
    """Raised by an authenticator with a message that is safe to show (never reveals whether a user exists)."""


class LoginIn(BaseModel):
    server: str | None = None        # the Perforce server to sign in to (spec 2026-10-31 §7); may be left out with one
    user: str
    password: str = ""


class ReviewIn(BaseModel):
    workspace_id: int | None = None  # may be left out on a server of one workspace
    cls: list[int] = Field(min_length=1)
    title: str | None = None
    design_context: str | None = Field(default=None, max_length=CONTEXT_CAP)   # notes for the design (spec 2026-11-02 §8)


class FindingStateIn(BaseModel):
    state: Literal["open", "ack", "dismissed"]


class ExplainIn(BaseModel):
    kind: Literal["flow", "finding", "file", "story"]
    target: str = Field(min_length=1, max_length=2000)


class ScenesAndTexts(marking.Scenes):
    """What the creator can change of a review's explanation. The AI calls that are left are for both."""
    writes: bool                      # whether a text can be written again
    writing_needs: int = rewriting.CALLS                   # what that needs of the calls
    texts: list[rewriting.TextRow]


class RewriteIn(BaseModel):
    instruction: str = Field("", max_length=MAX_INSTRUCTION)


class PinIn(BaseModel):
    pinned: bool


class BudgetIn(BaseModel):
    budget: int = Field(ge=0, le=1_000_000)


class RoundsIn(BaseModel):
    rounds: int = Field(ge=1, le=50)


ChapterKey = Annotated[StrictStr, Field(pattern=r"\A(?:guided-read|slide)-[0-9a-f]{20}\z")]
About = Annotated[StrictStr, Field(max_length=4000)]       # what a comment was about, kept for when that is gone


DepotPath = Annotated[StrictStr, Field(max_length=4096)]


class BatchAnchor(BaseModel):
    """A comment on a batch of the guided read; `text`: the question or the reason it is about, "" for the batch itself."""
    model_config = ConfigDict(extra="forbid")
    key: ChapterKey
    title: StrictStr = Field(max_length=1000)
    text: About


class SceneAnchor(BaseModel):
    """A comment on a step of a batch's animated scene, with the step's sentence."""
    model_config = ConfigDict(extra="forbid")
    key: ChapterKey
    act: Literal["before", "now"]
    step: StrictInt = Field(ge=0, lt=1000)
    text: About


class PointAnchor(BaseModel):
    """A comment on a point, for its creator alone; `title`: its batch, `text`: what it says."""
    model_config = ConfigDict(extra="forbid")
    key: Annotated[StrictStr, Field(pattern=r"\Apoint-[0-9a-f]{20}(-\d{1,6})?\z")]
    title: StrictStr = Field(max_length=1000)
    text: About


class LineAnchor(BaseModel):
    """A comment on a line of a file (lib/anchors.ts). It may keep the line's text and, asked at a question's line, the question or
    the words about a place, with their batch's key. `depot` is `path` as the first comments had it."""
    model_config = ConfigDict(extra="forbid")
    path: DepotPath | None = None
    depot: DepotPath | None = None
    cl: StrictInt | None = Field(default=None, ge=0, lt=2**53)
    side: Literal["old", "new"] | None = None
    line: StrictInt | None = Field(default=None, ge=0, lt=2**53)
    text: About = ""
    question: About = ""
    batch: ChapterKey | None = None


ANCHORS: dict[str, type[BaseModel]] = {"batch": BatchAnchor, "scene": SceneAnchor, "line": LineAnchor, "point": PointAnchor}


Shown = Annotated[Literal["reviewer"] | None, Query(alias="as")]


class CommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=20000)
    anchor_kind: Literal["line", "function", "finding", "chapter", "review", "story", "flow", "file", "check", "batch", "scene",
                         "point"]
    anchor: dict = Field(default_factory=dict)
    parent_id: int | None = None

    @model_validator(mode="after")
    def _anchored(self) -> CommentIn:
        if self.parent_id is not None:                     # a reply stands where its thread does, whatever it says itself
            self.anchor = {}
        elif (shape := ANCHORS.get(self.anchor_kind)) is not None:
            try:
                shape.model_validate(self.anchor)
            except ValidationError as e:
                raise ValueError(f"what it is about can't be kept: {validation_text(list(e.errors()))}") from None
        return self


class CommentPatch(BaseModel):
    body: str | None = Field(default=None, min_length=1, max_length=20000)
    resolved: bool | None = None


class PointIn(BaseModel):
    state: points.To
    text: str = Field(default="", max_length=4000)         # why it is fine, or what the reviewers are asked
    was: str = Field(default="", max_length=64)            # what became of it, as the page shows that: its `sign`; "": nothing yet


class ReasonIn(BaseModel):
    point: str | None = None          # the key of the point that it answers; none: what is asked before there are any points,
    about: Kind = "trigger"           # which goes by this
    message: str = Field(default="", max_length=20000)     # or by these words of its message, which it is about
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    was: str = Field(default="", max_length=64)            # as in `PointIn`, of the answer that this one takes the place of


class SceneIn(BaseModel):
    do: marking.Do
    tag: str = Field(default="", max_length=64)            # of the drawing they looked at or were offered, as `get_scenes` tells it
    step: str | None = Field(default=None, max_length=64)  # what was done last, as that tells it


class WishIn(BaseModel):
    wish: Annotated[str, StringConstraints(strip_whitespace=True, max_length=marking.MOST_WISH)] = ""     # "": another idea


Tag = Annotated[str, StringConstraints(min_length=1, max_length=64)]


class TextIn(BaseModel):
    do: rewriting.Do
    tag: Tag                          # of the text that they were offered, or that Undo is to take away, as `get_scenes` tells it
    step: str | None = Field(default=None, max_length=64)  # which rewrite Undo is of, as that tells it
    over: str = Field(default="", max_length=64)           # of the text that they saw there, which this takes the place of


def _held_to(most: int) -> AfterValidator:
    """What the creator wrote by hand, without the spaces and line breaks that don't count."""
    def check(text: str) -> str:
        if not (n := sum(map(len, rewriting.in_two(text)))):
            raise ValueError("write a title and a text")
        if n > most:
            raise ValueError(f"at most {most} characters; this has {n}")
        return text
    return AfterValidator(check)


class TextEditIn(BaseModel):
    title: Annotated[str, AfterValidator(lambda t: " ".join(t.split())), _held_to(rewriting.MOST_TITLE)]
    text: Annotated[str, _held_to(rewriting.MOST_TEXT)]
    tag: Tag                          # of the text that they corrected


class TextWishIn(BaseModel):
    wish: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=rewrite.MOST_WISH)]
    tag: Tag                          # of the text that they looked at


class SwarmPostIn(BaseModel):
    text: str                         # this and the next as `swarm_summary` gave them to the owner: nothing they didn't see is
    swarm: int | str                  # sent, nor to a Swarm review they didn't see
    confirm_repeat: bool = False


class KeysIn(BaseModel):
    keys: list[str]


class WorkspaceIn(BaseModel):
    """A workspace as the Workspaces page sends it (spec 2026-10-31 §9)."""
    name: str
    vcs: Literal["p4", "git"] = "p4"
    p4port: str | None = None
    client: str | None = None
    p4user: str
    root: str
    compile_commands: str = "auto"       # "auto", a path, or several (one per line)
    build_root: str | None = None
    swarm_url: str | None = None
    settings: str = ""                   # YAML: tortoise.yaml's toolchain, targets and analysis keys

    def fields(self) -> dict:
        """The workspaces table's columns: blanks unset, the root normalised, the compile database as JSON."""
        def opt(v: str | None) -> str | None:
            return (v.strip() or None) if v is not None else None
        paths = [line.strip() for line in self.compile_commands.splitlines() if line.strip()]
        cc = "auto" if paths in ([], ["auto"]) else paths[0] if len(paths) == 1 else paths
        return {"name": self.name.strip(), "vcs": self.vcs, "p4port": opt(self.p4port), "client": opt(self.client),
                "p4user": self.p4user.strip(), "root": os.path.normpath(self.root.strip()) if self.root.strip() else "",
                "compile_commands": json.dumps(cc), "build_root": opt(self.build_root),
                "swarm_url": opt(self.swarm_url), "settings": self.settings}


class DetectIn(BaseModel):
    root: str


def validation_text(errors: list[dict]) -> str:
    """A request the models refused, as sentences naming each field and its limit (at most three): never the value sent,
    which may be pages of the sender's own text (final review I4)."""
    def field(loc: tuple) -> str:
        parts = loc[1:] if loc and loc[0] in ("body", "query", "path") else loc
        return " ".join(f"#{p + 1}" if isinstance(p, int) else str(p).replace("_", " ") for p in parts) or "the request"

    def sentence(e: dict) -> str:
        kind, ctx, name = e.get("type", ""), e.get("ctx") or {}, field(tuple(e.get("loc", ())))
        if kind == "json_invalid":
            return "the request is not valid JSON"
        if kind == "string_too_long":
            return f"{name} is longer than {ctx['max_length']:,} characters"
        if kind == "too_long":
            return f"{name} holds more than {ctx['max_length']:,} items"
        if kind == "string_too_short":
            return f"{name} is empty" if ctx.get("min_length") == 1 else f"{name} is shorter than {ctx['min_length']:,} characters"
        if kind == "too_short":
            n = ctx["min_length"]
            return f"{name} needs at least {n:,} item{'' if n == 1 else 's'}"
        if kind == "missing":
            return f"{name} is missing"
        return f"{name}: {e.get('msg', 'not accepted')}"
    text = "; ".join(sentence(e) for e in errors[:3]) or "the request was not accepted"
    return text[0].upper() + text[1:] + ("" if text.endswith(".") else ".")


RERUNNING = "the review is being re-run"
NOT_ASKED = "This isn't asked any more."
NO_POINT = "this review has no such point now"
UNSEEN = "An answer has come that you had not seen."


class SignInRequired(Exception):
    """A review on a Perforce server the session has no sign-in on (spec 2026-10-31 §7): 401 naming the server, so the
    UI can offer that server's sign-in."""

    def __init__(self, server: str):
        super().__init__(server)
        self.server = server


class NotShared(Exception):
    """A review that its creator hasn't shared yet, opened by somebody else (spec 2026-12-27-issue-then-solution §4)."""

    def __init__(self, creator: str):
        super().__init__(creator)
        self.creator = creator


@dataclass
class Access:
    """A review, its workspace and the session's sign-in on that workspace's server: who acts inside it (§7)."""
    review: dict
    ws: Workspace
    user: str

    @property
    def rid(self) -> int:
        return self.review["id"]

    @property
    def is_owner(self) -> bool:
        return self.user == self.ws.owner

    @property
    def role(self) -> Role:
        """The creator of a review is the owner of its workspace, who alone can start one; everybody else reviews."""
        return "creator" if self.is_owner else "reviewer"

    @property
    def sees_all(self) -> bool:
        """Whether what the AI and the rules found is for them: for the creator, and for everybody in a review that was last run
        before it was the creator's alone, as long as it is shared."""
        return self.is_owner or bool(self.review["findings_open"] and self.review["shared_at"] is not None)

    def told(self, kind: str, answer, parts: dict[str, str] | None = None):
        """The answer as they may have it (web/sharing.py). `parts`: their ids for the review's parts, if it names one."""
        return answer if self.sees_all else sharing.for_reviewer(kind, answer, parts)

    def creators(self) -> None:
        """403 to whoever doesn't see all."""
        if not self.sees_all:
            raise HTTPException(403, sharing.CREATOR_ONLY)


@dataclass
class Owned:
    """A workspace, acted on by its owner (§7)."""
    ws: Workspace
    user: str
    logins: dict[str, str]


def create_app(reg: Registry, authenticate) -> FastAPI:
    """authenticate(server, user, password) -> ticket str on success, None on failure."""
    app = FastAPI(title="CodeTortoise")
    app.state.registry = reg
    store = reg.store
    # work a stopped server left unfinished: answers can't resume, so end them (spec 2026-10-03 §5); once per server
    store.end_pending_ai_replies("I couldn't answer: CodeTortoise restarted before the answer was finished. Ask again.")
    lost = end_lost_runs(store)                # reviews left queued or running, so that they can be run again
    end_design_reruns(store)                   # a design re-run the stopped queue held (final review I3)
    making.after_restart(store, lost)          # and the guided reads that waited or were being made
    marking.after_restart(store)               # and the animations its creators asked for
    rewriting.after_restart(store)             # and the texts
    reg.ledger.fail_running()
    reg.ledger.prune()                         # logged requests past llm.request_log_days

    @app.exception_handler(RequestValidationError)
    async def not_valid(request: Request, e: RequestValidationError):
        return JSONResponse({"detail": validation_text(list(e.errors()))}, status_code=422)

    @app.exception_handler(SignInRequired)
    async def sign_in_required(request: Request, e: SignInRequired):
        return JSONResponse({"detail": "sign in required", "server": e.server}, status_code=401)

    @app.exception_handler(NotShared)
    async def not_shared(request: Request, e: NotShared):
        return JSONResponse({"detail": sharing.NOT_SHARED, "creator": e.creator}, status_code=403)

    @app.exception_handler(points.Changed)
    async def changed_meanwhile(request: Request, e: points.Changed):
        return JSONResponse({"detail": str(e), "now": e.now.model_dump()}, status_code=409)

    @app.exception_handler(rewriting.Meanwhile)
    async def text_changed_meanwhile(request: Request, e: rewriting.Meanwhile):
        return JSONResponse({"detail": str(e), "now": e.now.model_dump()}, status_code=409)

    def logins_of(request: Request) -> dict[str, str]:
        """The session's sign-ins, server -> user."""
        got = store.session_logins(request.cookies.get(COOKIE))
        if not got:
            raise HTTPException(401, "login required")
        return got

    def in_review(rid: int, request: Request) -> Access:
        """The review, read as the session's sign-in on its workspace's server (§7). Without that sign-in — or with no
        session at all, as for a link opened in a new browser — the 401 names the server, so its sign-in opens in place
        (§9)."""
        return review_access(rid, store.session_logins(request.cookies.get(COOKIE)) or {}, request)

    def review_access(rid: int, logins: dict[str, str], request: Request) -> Access:
        """The review as the sign-ins `logins` may read it: 404 when it doesn't exist, 401 naming its server without a
        sign-in there, 403 while it is somebody else's draft, or when what is asked for is its creator's alone."""
        r = store.get_review(rid)
        ws = reg.for_review(r) if r is not None else None
        if ws is None:
            raise HTTPException(404, "review not found")
        user = logins.get(ws.server)
        if user is None:
            raise SignInRequired(ws.server)
        a = Access(r, ws, user)
        if not a.is_owner and r["shared_at"] is None:
            raise NotShared(ws.owner)
        if (request.method, request.scope["route"].path) not in sharing.ROUTES:
            a.creators()
        return a

    def owner_in_review(a: Access = Depends(in_review)) -> Access:
        if not a.is_owner:
            raise HTTPException(403, "owner only")
        return a

    def owned(wid: int, logins: dict[str, str] = Depends(logins_of)) -> Owned:
        """A workspace its owner acts on: 404 off the session's servers, 403 for anyone else (§7)."""
        ws = reg.get(wid)
        if ws is None or ws.server not in logins:
            raise HTTPException(404, "workspace not found")
        if logins[ws.server] != ws.owner:
            raise HTTPException(403, "owner only")
        return Owned(ws, logins[ws.server], logins)

    def hosts(logins: dict[str, str]) -> bool:
        """Signed in as the owner of the seed, the workspace tortoise.yaml names: the owner of this server."""
        seed = reg.seed()
        return seed is not None and logins.get(seed.server) == seed.owner

    def managed(wid: int, logins: dict[str, str] = Depends(logins_of)) -> Owned:
        """Edit or remove a workspace: its owner (§7), or the owner of the seed, so that one saved with a server or user
        nobody can sign in as (§11) can still be fixed or removed."""
        ws = reg.get(wid)
        if ws is not None and hosts(logins):
            return Owned(ws, logins.get(ws.server, ""), logins)
        return owned(wid, logins)

    def bundle(ws: Workspace, wait: bool = True) -> Services:
        """A workspace's bundle (waited for while it is still being built, right after startup, unless `wait` is False:
        under its guard); 409 with the reason while it has none."""
        if wait:
            reg.settle(ws)
        if ws.svc is None:
            raise HTTPException(409, f"the workspace {ws.name} is not loaded: {ws.reason}")
        return ws.svc

    def ready(ws: Workspace, wait: bool = True) -> Services:
        """A workspace's bundle when its checks pass; 409 with the reason otherwise (§11). Waited for as bundle() is."""
        if wait:
            reg.settle(ws)
        if not ws.ready:
            raise HTTPException(409, f"the workspace {ws.name} is not ready: {ws.reason}; see its Health")
        return ws.svc

    def ws_ref(ws: Workspace) -> dict:
        return {"id": ws.id, "name": ws.name, "server": ws.server}

    # ---- sign-in: one per Perforce server (spec 2026-10-31 §7) ----------------------
    @app.get("/api/servers")
    def servers(request: Request):
        """The Perforce servers of all workspaces, each with the session's user there or null; open to the sign-in
        page."""
        logins = store.session_logins(request.cookies.get(COOKIE)) or {}
        return [{"server": s, "user": logins.get(s)} for s in reg.servers()]

    @app.post("/api/login")
    def login(body: LoginIn, request: Request, response: Response):
        known = reg.servers()
        server = body.server if body.server is not None else (known[0] if len(known) == 1 else None)
        if server is None:
            raise HTTPException(422, "choose a Perforce server")
        if server not in known:
            raise HTTPException(422, f"no workspace is on {server}")
        try:
            ticket = authenticate(server, body.user, body.password)
        except LoginRejected as e:
            raise HTTPException(401, str(e)) from e
        if ticket is None:
            raise HTTPException(401, "invalid credentials")
        if body.user in reg.owners(server):
            reg.keep_ticket(server, body.user, ticket)
        token = store.renew_session(request.cookies.get(COOKIE))     # a new token at each sign-in (no fixation)
        store.add_login(token, server, body.user)
        response.set_cookie(COOKIE, token, httponly=True, samesite="lax", max_age=7 * 86400,
                            secure=reg.base.server.tls_cert is not None)
        return {"server": server, "user": body.user}

    @app.post("/api/logout")
    def logout(request: Request, response: Response):
        tok = request.cookies.get(COOKIE)
        if tok:
            store.delete_session(tok)
        response.delete_cookie(COOKIE)
        return {"ok": True}

    @app.get("/api/me")
    def me(logins: dict[str, str] = Depends(logins_of)):
        """The session's sign-ins and the workspaces it owns (§8)."""
        return {"logins": [{"server": s, "user": u} for s, u in sorted(logins.items())],
                "owner_of": sorted(w.id for w in reg.all() if logins.get(w.server) == w.owner)}

    # ---- a workspace's health, index and shared sinks (owner; spec 2026-10-31 §8) -----
    @app.get("/api/workspaces/{wid}/health")
    def health(o: Owned = Depends(owned)):
        """Its checks run again, with a sample parse per toolchain group (its Health page)."""
        rep = reg.recheck(o.ws, deep=True)
        ws = reg.get(o.ws.id) or o.ws                # Recheck may have built it again (final review of branch
                                                     # deferred-minors-2, I2)
        if rep is None:                              # no bundle, or its checks broke: why is the one check shown
            rep = HealthReport(checks=[{"name": "workspace", "ok": False, "hard": True, "detail": ws.reason or ""}],
                               ready=False)
        return {**rep.model_dump(), "index_building": ws.runner.index_building if ws.runner else False}

    @app.post("/api/workspaces/{wid}/index/rebuild")
    def rebuild_index(wid: int, o: Owned = Depends(owned)):
        reg.settle(o.ws)                             # waited for without its guard (review of branch minors, M3)
        with reg.guard(wid):                         # into its queue as it is once no edit of it runs (final review M2)
            o = owned(wid, o.logins)
            bundle(o.ws, wait=False)
            o.ws.runner.submit_index()
        return {"queued": True}

    # ---- reviews ------------------------------------------------------------
    def reading_view(rid: int) -> dict | None:
        raw = store.get_blob(rid, "reading")
        if not raw:
            return None
        return with_marks(Reading.model_validate(raw), store.list_marks(rid), store.list_findings(rid),
                          boardstore.stories(store, rid))

    def review_headline(rid: int) -> dict | None:
        """The Reviews list's headline from the small `reading_head` blob (a reading stored before it: from the reading);
        a blob it cannot read leaves that review without one rather than failing the list."""
        try:
            head = store.get_blob(rid, "reading_head")
            if head:
                return headline_from(head, store.list_marks(rid)).model_dump()
            view = reading_view(rid)
            return view["headline"] if view else None
        except (ValueError, KeyError, TypeError) as e:          # pydantic's ValidationError is a ValueError
            log.warning("review %s: no headline: %s: %s", rid, type(e).__name__, e)
            return None

    @app.get("/api/reviews")
    def list_reviews(logins: dict[str, str] = Depends(logins_of)):
        """The reviews on the session's servers, each with its workspace (§8)."""
        out = []
        for r in store.list_reviews():
            ws = reg.for_review(r)
            if ws is None or ws.server not in logins:
                continue
            r["workspace"] = ws_ref(ws)
            # a changes review's page shows no analysis, so its row names none: an earlier run's is there until a run ends
            if store.review_mode(r["id"]) == "changes":
                r["risk"] = r["headline"] = None
            else:
                r["headline"] = review_headline(r["id"])
            out.append(Access(r, ws, logins[ws.server]).told("reviews", r))
        return out

    @app.post("/api/reviews")
    def create_review(body: ReviewIn, logins: dict[str, str] = Depends(logins_of)):
        """A review in a workspace, by its owner; refused while the workspace isn't ready (§8, §11). One that the AI explains is a
        draft until they share it."""
        wid = body.workspace_id
        if wid is None:
            every = reg.all()
            if len(every) != 1:
                raise HTTPException(422, "choose a workspace")
            wid = every[0].id
        # 404 or 403 first, then waited for without its guard (review of branch minors, M3); under it, no edit or remove
        # of it until the review is queued (final review M2)
        reg.settle(owned(wid, logins).ws)
        with reg.guard(wid):
            o = owned(wid, logins)                   # as it is now
            ready(o.ws, wait=False)
            title = body.title or "CLs " + ", ".join(str(c) for c in sorted(set(body.cls)))
            rid = store.create_review(title, o.user, body.cls, workspace_id=o.ws.id, draft=read_follows(o.ws.cfg, o.ws.svc))
            if body.design_context and body.design_context.strip():
                store.put_blob(rid, CONTEXT_BLOB, DesignContext(notes=body.design_context.strip()).model_dump())
            o.ws.runner.submit_review(rid)
        return store.get_review(rid)

    @app.get("/api/reviews/{rid}")
    def get_review(rid: int, a: Access = Depends(in_review)):
        """The review, what its run was asked for, its CLs and stages, its workspace, and who the session is inside it
        (§8). The workspace comes with whether a run would analyse the review now (`ai`), has a model (`model`), and
        whether a question to the AI is answered (`answers`), as `/ai` says it once it has been asked.
        `guided`: how far its guided read is (guided/making.py); why something of it failed, and which animations are `missing`,
        to the owner alone."""
        state = making.state_in(store, rid, a.ws.cfg, a.ws.svc)
        lacks = {"missing": making.missing(store, rid, a.ws.cfg, a.ws.svc, state)} if a.is_owner else {}
        return a.told("review", {
            "review": a.review, "mode": store.review_mode(rid), "cls": store.list_cls(rid), "stages": store.list_stages(rid),
            "guided": {**state.told(a.is_owner).model_dump(), **{k: m and m.model_dump() for k, m in lacks.items()}},
            "workspace": {**ws_ref(a.ws), "ai": a.ws.ai, "model": a.ws.model, "answers": a.ws.answers},
            "viewer": {"user": a.user, "is_owner": a.is_owner}})

    @app.post("/api/reviews/{rid}/share")
    def share(rid: int, a: Access = Depends(owner_in_review)):
        """Let the reviewers in, whatever state the review is in. A re-run doesn't end it."""
        return {"shared_at": store.share(rid)}

    @app.delete("/api/reviews/{rid}/share")
    def unshare(rid: int, a: Access = Depends(owner_in_review)):
        """Its creator's alone again. What reviewers said stays, and is there again when it is shared again."""
        store.unshare(rid)
        return {"shared_at": None}

    @app.get("/api/reviews/{rid}/drift")
    def drift(rid: int, a: Access = Depends(in_review)):
        """Where the workspace has other versions of the review's files than the change was made on. A page that loads no board
        asks for it."""
        found = (store.get_blob(rid, "changeset") or {}).get("drift", [])
        return a.told("drift", [d.model_dump() for d in drift_lines([DriftItem.model_validate(d) for d in found])])

    @app.post("/api/reviews/{rid}/rerun")
    def rerun(rid: int, request: Request, fresh: bool = False, a: Access = Depends(owner_in_review)):
        """Run the review again; `fresh` asks the strong model for new stories instead of reusing a brief. Refused while
        its workspace isn't ready (§11)."""
        reg.settle(a.ws)                             # waited for without its guard (review of branch minors, M3)
        with reg.guard(a.ws.id):                     # into its queue as it is once no edit of it runs (final review M2)
            a = owner_in_review(in_review(rid, request))     # as it is now: still its owner (review of branch minors, M10)
            ready(a.ws, wait=False)
            a.ws.runner.submit_review(rid, fresh=fresh)
        return {"queued": True}

    @app.get("/api/reviews/{rid}/slides")
    def get_slides(rid: int, request: Request, a: Access = Depends(in_review), as_: Shown = None) -> Response:
        """The review as slides, as whoever asks may see it (a `SlidesView`, guided/slides.py): its creator with their points and
        open checks, everybody else without. The role comes from the session alone. All that a request can choose is `as=reviewer`:
        what a reviewer gets, for a creator who wants to see that. 404 when no read of its last run is stored, or none that this
        code can show; one that is made anew meanwhile changes nothing until it is there. 304 to a reader who has it already;
        whether they may have it at all was asked before."""
        state = making.state_in(store, rid, a.ws.cfg, a.ws.svc)
        return sent(served.slides_answer(store, rid, canon(str(a.ws.cfg.workspace.root)), as_ or a.role, served.state_notes(state))
                    if state.read else None, request)

    @app.get("/api/reviews/{rid}/making")
    def get_making(rid: int, a: Access = Depends(owner_in_review)) -> making.Told | None:
        """How far the explanation being written is, and which questions of its creator are known; null when none is."""
        return making.progress(a.ws.runner, rid)

    @app.get("/api/reviews/{rid}/callers")
    def get_callers(rid: int, request: Request, a: Access = Depends(in_review)) -> Response:
        """Who calls the functions that the slides show (a `Callers`, guided/callers.py): facts of the code, so the same for
        everybody in the review. 404 and 304 as for `get_slides`. It takes seconds the first time after a read is made."""
        there = making.state_in(store, rid, a.ws.cfg, a.ws.svc).read
        return sent(served.packed(callers(bundle(a.ws), rid).model_dump_json().encode()) if there else None, request)

    def sent(got: served.Answer | None, request: Request) -> Response:
        if got is None:
            raise HTTPException(404, "this review has no explanation that can be shown")
        headers = {"ETag": f'W/"{got.tag}"', "Cache-Control": "private, no-cache", "Vary": "Cookie, Accept-Encoding"}
        if served.knows(request.headers.get("if-none-match"), got.tag):
            return Response(status_code=304, headers=headers)
        if served.unzips(request.headers.get("accept-encoding")):
            return Response(got.zipped, media_type="application/json", headers={**headers, "Content-Encoding": "gzip"})
        return Response(got.body(), media_type="application/json", headers=headers)

    @app.post("/api/reviews/{rid}/guided", status_code=202)
    def make_guided(rid: int, request: Request, a: Access = Depends(owner_in_review)):
        """Make the review's guided read again, and then its scenes (spec 2026-12-24-guided-read §3), in the background; what
        was answered before is used again. Refused while one is being made or the review runs."""
        reg.settle(a.ws)                             # waited for without its guard, as a re-run is
        with reg.guard(a.ws.id):                     # no run is queued between the checks and the start
            a = owner_in_review(in_review(rid, request))
            svc = bundle(a.ws, wait=False)
            if a.review["status"] not in TERMINAL or a.ws.runner.run_waits(rid):
                raise HTTPException(409, RERUNNING)
            if store.review_mode(rid) == "changes" or not read_follows(svc.cfg, svc):
                raise HTTPException(409, "this review gets no explanation: it needs its analysis, a model and analysis.guided_read")
            if a.review["status"] == "failed":       # what is stored may be of two runs
                raise HTTPException(409, "the review's run was cut off or failed; run the review again first")
            if not making.start(a.ws.runner, rid, a.user):
                raise HTTPException(409, "the explanation is being written; try again when it is done")
        return making.state_of(svc, rid).told(a.is_owner)

    @app.post("/api/reviews/{rid}/missing-scenes", status_code=202)
    def draw_missing(rid: int, request: Request, a: Access = Depends(owner_in_review)):
        """Draw the animations that are missing, and leave those that are there as they are."""
        reg.settle(a.ws)                             # waited for without its guard, as a re-run is
        with reg.guard(a.ws.id):
            a = owner_in_review(in_review(rid, request))
            bundle(a.ws, wait=False)
            if a.review["status"] not in TERMINAL or a.ws.runner.run_waits(rid):
                raise HTTPException(409, RERUNNING)
            if why := making.draw_missing(a.ws.runner, rid, a.user):
                raise HTTPException(409, why)
        return {"queued": True}

    # ---- the creator's points (spec 2026-12-27-issue-then-solution §5); their slides show what became of each ---------------
    def coming(a: Access) -> bool:
        """Whether a new read is on its way, or the run it follows."""
        return store.get_review(a.rid)["status"] not in TERMINAL or \
            making.state_in(store, a.rid, a.ws.cfg, a.ws.svc).state in ("waiting", "making")

    @app.put("/api/reviews/{rid}/points/{key}")
    def settle_point(rid: int, key: str, body: PointIn, a: Access = Depends(owner_in_review)) -> points.Became:
        """ "I'll fix it", "Fine as it is" with an optional sentence, which marks its checks too, or a question to the reviewers,
        which makes a comment of the creator's at the point's line. In place of what was done with it before; 409 with what
        that is `now`, when the page shows something else."""
        text = body.text.strip()
        if body.state == "asked" and not text:
            raise HTTPException(422, "write what you want to ask")
        state = making.state_in(store, rid, a.ws.cfg, a.ws.svc)
        try:
            became = points.settle(store, rid, canon(str(a.ws.cfg.workspace.root)), key, body.state, a.user, text,
                                   served.state_notes(state), coming(a), body.was)
        except points.NoPoint:
            raise HTTPException(404, NO_POINT) from None
        except points.CantAsk as e:
            raise HTTPException(409, str(e)) from None
        if became.comment is not None and tortoise.mentions(text):
            ask_tortoise(a, became.comment)
        return became

    @app.delete("/api/reviews/{rid}/points/{key}")
    def reopen_point(rid: int, key: str, was: str | None = None, a: Access = Depends(owner_in_review)) -> points.Became:
        """Undo: the point as it stands without what was done with it. The check marks that this made go; a comment stays."""
        try:
            return points.reopen(store, rid, key, was)
        except points.NoPoint:
            raise HTTPException(404, NO_POINT) from None

    # ---- the creator's animations and texts (guided/marking.py, rewriting.py); the slides show the version that stands -----
    def scenes_told(a: Access) -> ScenesAndTexts:
        scenes = marking.told(a.ws.svc, store, a.rid, reg.ledger.redraws_left(a.rid))
        return ScenesAndTexts(**dict(scenes), writes=a.ws.svc is not None and a.ws.svc.strong is not None,
                              texts=rewriting.told(store, a.rid))

    @contextmanager
    def refused(what: str = "animation") -> Iterator[None]:
        try:
            yield
        except marking.NoScene:
            raise HTTPException(404, f"this {what} isn't there any more") from None
        except marking.CantDo as e:
            raise HTTPException(409, str(e)) from None

    @app.get("/api/reviews/{rid}/scenes")
    def get_scenes(rid: int, a: Access = Depends(owner_in_review)) -> ScenesAndTexts:
        """What the creator did with each animation, what is being drawn for them, and the AI calls that are left for that."""
        return scenes_told(a)

    @app.put("/api/reviews/{rid}/scenes/{key}")
    def mark_scene(rid: int, key: str, body: SceneIn, a: Access = Depends(owner_in_review)) -> ScenesAndTexts:
        """ "Use this", Remove, "Show it" of what was drawn since, or Undo of whatever was done with it last."""
        with refused():
            marking.act(store, rid, key, body.do, a.user, body.tag, body.step)
        return scenes_told(a)

    def made_anew(rid: int, request: Request, a: Access, ask: Callable[..., None], what: str = "animation",
                  **of: str) -> ScenesAndTexts:
        reg.settle(a.ws)                             # waited for without its guard, as a re-run is
        with reg.guard(a.ws.id):
            a = owner_in_review(in_review(rid, request))
            bundle(a.ws, wait=False)
            if a.review["status"] not in TERMINAL or a.ws.runner.run_waits(rid):
                raise HTTPException(409, RERUNNING)
            with refused(what):
                ask(a.ws.runner, rid, a.user, **of)
        return scenes_told(a)

    @app.post("/api/reviews/{rid}/scenes/{key}/redraw", status_code=202)
    def redraw_scene(rid: int, key: str, body: WishIn, request: Request, a: Access = Depends(owner_in_review)) -> ScenesAndTexts:
        """Draw an animation again, as its creator wishes or in a different way. What stands stays until they show the new one."""
        return made_anew(rid, request, a, marking.ask, key=key, wish=body.wish)

    @app.post("/api/reviews/{rid}/points/{key}/scene", status_code=202)
    def draw_point(rid: int, key: str, request: Request, a: Access = Depends(owner_in_review)) -> ScenesAndTexts:
        """Draw an animation for a point that has none."""
        return made_anew(rid, request, a, marking.ask, point=key)

    @app.put("/api/reviews/{rid}/texts/{batch}/{topic}")
    def mark_text(rid: int, batch: str, topic: rewriting.TopicName, body: TextIn,
                  a: Access = Depends(owner_in_review)) -> ScenesAndTexts:
        """ "Show it" of a text that was written since, "Put mine back" of one that a change of the code replaced, or Undo of the
        one that was put in place last."""
        with refused("text"):
            rewriting.act(store, rid, batch, topic, body.do, body.tag, body.step, body.over)
        return scenes_told(a)

    @app.put("/api/reviews/{rid}/texts/{batch}/{topic}/words")
    def edit_text(rid: int, batch: str, topic: rewriting.TopicName, body: TextEditIn,
                  a: Access = Depends(owner_in_review)) -> ScenesAndTexts:
        """The issue or the solution of a batch as its creator corrected it by hand, in place at once. No model is asked; 409 with
        what stands there `now`, when that isn't the text they corrected."""
        with refused("text"):
            rewriting.edit(store, rid, a.user, batch, topic, body.title, body.text, body.tag)
        return scenes_told(a)

    @app.post("/api/reviews/{rid}/texts/{batch}/{topic}/rewrite", status_code=202)
    def rewrite_text(rid: int, batch: str, topic: rewriting.TopicName, body: TextWishIn, request: Request,
                     a: Access = Depends(owner_in_review)) -> ScenesAndTexts:
        """Write the issue or the solution of a batch again, as its creator says what is wrong with it. What stands stays until they
        show the new one."""
        return made_anew(rid, request, a, rewriting.ask, "text", batch=batch, topic=topic, wish=body.wish, tag=body.tag)

    @app.get("/api/reviews/{rid}/reasons")
    def reasons_given(rid: int, a: Access = Depends(owner_in_review)):
        """What its creator has answered, for the page to know which of their words are here already."""
        return [{k: g[k] for k in ("cl", "kind", "about", "text")} for g in store.reasons_given(rid)]

    @app.put("/api/reviews/{rid}/reasons/{cl}", status_code=202)
    def give_reason(rid: int, cl: int, body: ReasonIn, request: Request, a: Access = Depends(owner_in_review)):
        """What its creator answers on a changelist: what triggered it, or whatever else a `point` asks: of why it was made, or
        of words of its message that the code contradicts. It is kept, and its batches get new texts in the
        background. `queued`: whether they do; not where no model explains the review, and not after a run that failed."""
        cl_row(rid, cl)
        reg.settle(a.ws)                             # waited for without its guard, as a re-run is
        with reg.guard(a.ws.id):
            a = owner_in_review(in_review(rid, request))
            told = making.progress(a.ws.runner, rid) if a.ws.svc is not None else None
            asked = next((q.text for q in (told.asks if told else ()) if (q.cl, q.about) == (cl, body.about)), "")
            try:                                     # kept first, so that whatever read comes next has it
                said = points.answer(store, rid, cl, body.point, a.user, body.text, coming(a), body.about, body.message, asked,
                                     body.was)
            except points.NoPoint:
                raise HTTPException(404, NOT_ASKED) from None
            except points.NotOfIt:
                raise HTTPException(422, NOT_ASKED) from None
            return {**said, "queued": told_anew(a)}

    @app.delete("/api/reviews/{rid}/reasons/{cl}", status_code=202)
    def take_reason_back(rid: int, cl: int, request: Request, point: str | None = None, kind: Kind | Literal[""] = "trigger",
                         about: str = "", was: str | None = None, a: Access = Depends(owner_in_review)):
        """The creator takes an answer back: it stands nowhere from now on, and its question is open again. `point`: which
        that asked, or else `kind` and `about`, as the slides tell it. `queued`: as when it is given."""
        cl_row(rid, cl)
        reg.settle(a.ws)
        with reg.guard(a.ws.id):
            a = owner_in_review(in_review(rid, request))
            try:
                points.take_back(store, rid, cl, point, kind, about, was)
            except points.NotOfIt:
                raise HTTPException(404, "this answer isn't there any more") from None
            return {"queued": told_anew(a)}

    def told_anew(a: Access) -> bool:
        """Has the review explained anew after what its creator answered; whether it will be."""
        rid, svc = a.rid, a.ws.svc
        follows = svc is not None and read_follows(svc.cfg, svc) and store.review_mode(rid) != "changes"
        status = store.get_review(rid)["status"]     # as it is since that was kept: a run may just have ended
        if follows and status in TERMINAL and not a.ws.runner.run_waits(rid):
            follows = status != "failed" and making.start(a.ws.runner, rid, a.user, anew=True)
        return follows

    @app.get("/api/reviews/{rid}/design-context")
    def get_design_context(rid: int, a: Access = Depends(in_review)):
        """The review's design context (spec 2026-11-02 §8), the characters the prompts read of it, its cap, whether
        this server reads links (its host lists sites in server.design_links), and whether its workspace makes the
        design overview (analysis.design; off, the context reaches only the introduction)."""
        c = load_context(store, rid)
        return a.told("design-context", {
            "context": c.model_dump(), "chars": len(context_text(c)), "cap": CONTEXT_CAP,
            "links": bool(reg.base.server.design_links), "design": a.ws.cfg.analysis.design})

    @app.put("/api/reviews/{rid}/design-context", status_code=202)
    def put_design_context(rid: int, body: DesignContext, request: Request, a: Access = Depends(owner_in_review)):
        """Save the review's design context and re-run its design stage alone (§8, §11); `queued` is false when there is
        none to re-run, as for a changes review. A document given as a link with no text yet is read now, once, and only
        from a site the host lists; refused while its workspace isn't ready."""
        sites = list(reg.base.server.design_links)
        docs = []
        for d in body.documents:
            if d.url and not d.text.strip():
                try:
                    d = d.model_copy(update={"text": read_link(d.url, sites)})
                except LinkRefused as e:
                    raise HTTPException(422, f"{d.name}: {e}") from e
            docs.append(d)
        c = body.model_copy(update={"documents": docs})
        if (why := over_cap(c)) is not None:
            raise HTTPException(422, why)
        reg.settle(a.ws)                             # waited for without its guard, as a re-run is
        with reg.guard(a.ws.id):
            a = owner_in_review(in_review(rid, request))     # as it is now: still its owner
            ready(a.ws, wait=False)
            store.put_blob(rid, CONTEXT_BLOB, c.model_dump())
            queued = a.ws.runner.submit_design(rid)
        return {"queued": queued, "chars": len(context_text(c)), "context": c}     # as stored: a link's text read once

    def stands_now(a: Access) -> dict[str, str]:
        """A name for each thing that a page of the review shows and people change while it is open: another one as soon as this
        reader would get something else, and never for anything that they don't get."""
        rid, state = a.rid, making.state_in(store, a.rid, a.ws.cfg, a.ws.svc)
        slides = served.slides_answer(store, rid, canon(str(a.ws.cfg.workspace.root)), a.role, served.state_notes(state)) \
            if state.read else None

        def name(what: object) -> str:
            return hashlib.sha256(json.dumps(what, default=str).encode()).hexdigest()[:16]
        return {"slides": slides.tag if slides is not None else "", "comments": name(comments_of(a)), "ticks": name(ticks(rid, a)),
                "guided": name(state.told(a.is_owner).model_dump())}

    @app.get("/api/reviews/{rid}/events")
    async def events(rid: int, request: Request, follow: bool = False, a: Access = Depends(in_review)):
        """How far the review's run is, until it ends. `follow`: also after that, with the names of what stands there now
        (`stands_now`), for a page that is left open. That one ends after FOLLOWS seconds, and is asked for anew then, by whoever
        still may."""
        until = time.monotonic() + FOLLOWS

        async def gen():
            last = None
            while not await request.is_disconnected():
                review = store.get_review(rid)          # read once: the stream ends only on an end it has sent
                if review["shared_at"] is None and not a.is_owner:
                    return                              # its creator took it back
                now = Access(review, a.ws, a.user)      # a run that starts meanwhile makes what it finds the creator's
                what = {"review": review, "stages": store.list_stages(rid)}
                if follow and review["status"] in TERMINAL:
                    what["now"] = await run_in_threadpool(stands_now, now)
                payload = json.dumps(now.told("events", what))
                if payload != last:
                    last = payload
                    yield f"data: {payload}\n\n"
                if review["status"] in TERMINAL and not (follow and time.monotonic() < until):
                    return
                await asyncio.sleep(1.0)

        return StreamingResponse(gen(), media_type="text/event-stream")

    def parts_of(a: Access) -> dict[str, str]:
        """A reviewer's ids for the review's parts, by the creator's; none for whoever gets the creator's."""
        return {} if a.sees_all else sharing.part_ids(store, a.rid)

    @app.get("/api/reviews/{rid}/overview")
    def overview(rid: int, a: Access = Depends(in_review)):
        """A split review's overview (spec 2026-10-03-large-change-boards §4); 404 for a review shown as one board."""
        ov = boardstore.overview(store, rid)
        if ov is None:
            raise HTTPException(404, "this review is shown as one board")
        return a.told("overview", ov.model_dump(), parts_of(a))

    @app.get("/api/reviews/{rid}/board")
    def board(rid: int, cluster: str | None = None, a: Access = Depends(in_review)):
        parts, at = parts_of(a), cluster
        if cluster and not a.sees_all:
            at = next((cid for cid, theirs in parts.items() if theirs == cluster), None)
        b = boardstore.board(store, rid, at) if at or not cluster else None
        if b is None:
            if cluster:
                raise HTTPException(404, "That cluster no longer exists after the re-run.")
            if boardstore.overview(store, rid) is not None:
                raise HTTPException(404, "this review is split into clusters: see its overview")
            raise HTTPException(404, "board not built yet")
        # boards stored by an older version get current defaults and file tags (spec §14.3)
        tags = {f.id: f.files for f in store.list_findings(rid)}
        b = tag_board(b, tags)
        return a.told("board", b.model_dump(), parts)

    NO_STORIES = "this review has no stories: re-run it"

    @app.get("/api/reviews/{rid}/stories")
    def stories(rid: int, a: Access = Depends(in_review)):
        """The review told as stories (spec 2026-10-04-change-stories §2); 404 for a review run before them."""
        ss = boardstore.stories(store, rid)
        if ss is None:
            raise HTTPException(404, NO_STORIES)
        return a.told("stories", ss.model_dump())

    @app.get("/api/reviews/{rid}/stories/{sid}")
    def story(rid: int, sid: str, a: Access = Depends(in_review)):
        """One story: its board (every node it mentions) and its graph."""
        d = boardstore.story(store, rid, sid)
        if d is None:
            if boardstore.stories(store, rid) is None:
                raise HTTPException(404, NO_STORIES)
            raise HTTPException(404, "That story no longer exists after the re-run.")
        tags = {f.id: f.files for f in store.list_findings(rid)}
        d.board = tag_board(d.board, tags)
        if d.graph is not None:
            d.graph = tag_board(d.graph, tags)
        out = d.model_dump()
        out["reading"] = store.get_blob(rid, f"story_reading:{sid}")
        return a.told("story", out)

    NO_READING = "this review has no reading: re-run it"
    NO_CHECK = "That check no longer exists after the re-run."

    @app.get("/api/reviews/{rid}/reading")
    def reading(rid: int, a: Access = Depends(in_review)):
        """Threads, connections, To check and the marks on it (spec 2026-10-07-review-reading §10.4)."""
        view = reading_view(rid)
        if view is None:
            raise HTTPException(404, NO_READING)
        view["design"] = store.get_blob(rid, "reading_design")       # spec 2026-11-02 §11; null without one
        return a.told("reading", view)

    def checks_or_404(rid: int) -> dict[str, Check]:
        """The reading's checks, found-no-hazard rows too, by key."""
        raw = store.get_blob(rid, "reading")
        if not raw:
            raise HTTPException(404, NO_READING)
        r = Reading.model_validate(raw)
        return {k.key: k for k in r.checks + r.cleared}

    def check_or_404(rid: int, key: str) -> Check:
        k = checks_or_404(rid).get(key)
        if k is None:
            raise HTTPException(404, NO_CHECK)
        return k

    def known_lines_or_404(rid: int, keys: list[str]) -> dict[str, str]:
        """The line of code each key's check is at, once every key is of the reading's checks or of a place of the guided read
        that has none, which goes by no line (R34): else 404 NO_CHECK, before anything is changed."""
        by_key = checks_or_404(rid)
        own = settling.own_marks(store, rid) if any(key not in by_key for key in keys) else frozenset()
        if any(key not in by_key and key not in own for key in keys):
            raise HTTPException(404, NO_CHECK)
        return {key: by_key[key].source_line if key in by_key else "" for key in keys}

    @app.get("/api/reviews/{rid}/checks/marks")
    def check_marks(rid: int, a: Access = Depends(in_review)):
        """The marks alone, for a page that shows checks without the reading (spec 2026-12-24-guided-read §5.4)."""
        raw = store.get_blob(rid, "reading")
        if not raw:
            raise HTTPException(404, NO_READING)
        reading = Reading.model_validate(raw)              # those of the explanation's own places are the creator's
        return settling.marks_on(store, rid, reading) if a.is_owner else marks_seen(reading, store.list_marks(rid))

    @app.post("/api/reviews/{rid}/checks/marks")
    def mark_checks(rid: int, body: KeysIn, a: Access = Depends(in_review)):
        """All look fine (spec 2026-10-16 §4.3): every key or none."""
        keys = list(dict.fromkeys(body.keys))                # a key given twice is marked once
        return {"marked": store.set_marks(rid, a.user, list(known_lines_or_404(rid, keys).items()))}

    @app.post("/api/reviews/{rid}/checks/unmarks")
    def unmark_checks(rid: int, body: KeysIn, a: Access = Depends(in_review)):
        """Reopen several places at once, as a Flows row's Reopen does: every key or none."""
        known_lines_or_404(rid, body.keys)
        store.clear_marks(rid, body.keys)
        return {"ok": True}

    @app.post("/api/reviews/{rid}/checks/{key:path}/mark")
    def mark_check(rid: int, key: str, a: Access = Depends(in_review)):
        k = check_or_404(rid, key)
        store.set_tick(rid, a.user, "check", k.key)          # Looks fine is also read, for the one who says it
        return store.set_mark(rid, k.key, a.user, k.source_line)

    @app.delete("/api/reviews/{rid}/checks/{key:path}/mark")
    def unmark_check(rid: int, key: str, a: Access = Depends(in_review)):
        store.clear_mark(rid, key)
        return {"ok": True}

    # ---- the reading plan (spec 2026-10-07-review-reading-phase2 §6) --------
    @app.get("/api/reviews/{rid}/ticks")
    def ticks(rid: int, a: Access = Depends(in_review)):
        """The reader's own ticks; without a reading, as on a changes review, the files alone."""
        got = store.list_ticks(rid, a.user)
        return a.told("ticks", got if store.has_blob(rid, "reading") else {**got, "stories": [], "checks": []})

    def tick_or_404(a: Access, kind: str, key: str) -> None:
        rid = a.rid
        if kind not in sharing.TICKED:
            a.creators()
        if kind == "file":                                  # "<cl>|<depot>": a file is viewed in each CL that touches it
            if not any(key == f"{cl}|{f['depot']}" for f in filestore.listing(store, rid) for cl in f["cls"]):
                raise HTTPException(404, "That file is not in that changelist of this review.")
            return
        if kind == "batch":
            if key not in settling.kept_in(store, rid):
                raise HTTPException(404, "That batch is not in this review's explanation any more.")
            return
        raw = store.get_blob(rid, "reading") or {}          # the stored keys alone: no need to build the whole model
        known = raw.get("order", []) if kind == "story" else [k.get("key") for k in raw.get("checks", [])]
        if key not in known:
            raise HTTPException(404, "That story or check is not in this review's reading.")

    @app.put("/api/reviews/{rid}/ticks/{kind}/{key:path}")
    def tick(rid: int, kind: Literal["story", "check", "file", "batch"], key: str, a: Access = Depends(in_review)):
        tick_or_404(a, kind, key)
        store.set_tick(rid, a.user, kind, key)
        return {"ok": True}

    @app.delete("/api/reviews/{rid}/ticks/{kind}/{key:path}")
    def untick(rid: int, kind: Literal["story", "check", "file", "batch"], key: str, a: Access = Depends(in_review)):
        tick_or_404(a, kind, key)
        store.clear_tick(rid, a.user, kind, key)
        return {"ok": True}

    @app.get("/api/reviews/{rid}/locate")
    def locate(rid: int, node: str | None = None, flow: str | None = None, finding: str | None = None,
               a: Access = Depends(in_review)):
        """The cluster to open for a node, flow or finding (null for a review shown as one board), and its story."""
        if finding is not None:
            a.creators()
        where = located(rid, node, flow, finding) if a.sees_all else on_board(rid, node, flow)
        if where is None:
            raise HTTPException(404, "not on any board of this review")
        return a.told("locate", where, parts_of(a))

    def on_board(rid: int, node: str | None, flow: str | None) -> dict | None:
        """For a reviewer, who has no stories and whose flows have ids of their own: the board that has it, or none."""
        boards = boardstore.boards(store, rid)
        if flow:
            return next(({"cluster": cid} for cid, b in boards.items()
                         if any(sharing.flow_id(f.path) == flow for f in b.flows)), None)
        holding = [cid for cid, b in boards.items() if any(n.id == node for n in b.nodes)]
        home = (store.get_blob(rid, "node_cluster") or {}).get(node)
        return {"cluster": home if home in holding else holding[0]} if holding else None

    def located(rid: int, node: str | None, flow: str | None, finding: str | None) -> dict | None:
        ss = boardstore.stories(store, rid)
        sid = None
        if ss is not None:
            sid = (ss.flow_story.get(flow) if flow else ss.finding_story.get(finding) if finding
                   else ss.node_story.get(node) if node else None)
        ov = boardstore.overview(store, rid)
        if ov is None:
            return {"cluster": None, "story": sid}
        if flow:
            held = boardstore.with_flow(store, rid, flow)
            if held:
                return {"cluster": held[0], "story": sid}
        elif finding:
            c = next((c for c in ov.clusters if finding in c.finding_ids), None)
            if c:
                return {"cluster": c.id, "story": sid}
        elif node:
            home = (store.get_blob(rid, "node_cluster") or {}).get(node)
            if home:
                return {"cluster": home, "story": sid}
            for cid, b in boardstore.boards(store, rid).items():
                if any(n.id == node for n in b.nodes):
                    return {"cluster": cid, "story": sid}
        return {"cluster": None, "story": sid} if sid else None

    def shown(rid: int):
        """The review's graph, node files and stories (None before stories), for neighbours."""
        im = ImpactModel.model_validate(store.get_blob(rid, "impact") or {})
        return im, store.get_blob(rid, "node_files") or {}, boardstore.stories(store, rid)

    @app.get("/api/reviews/{rid}/names")
    def node_names(rid: int, a: Access = Depends(in_review)):
        """A name for every node the UI can show (spec 2026-10-04-review-workspace §4.2): changed code, nodes on any
        board or story, findings' nodes and the nodes cited in flow, story, finding and summary text."""
        im = store.get_blob(rid, "impact") or {}               # as stored: only the nodes named are built, not the graph
        ss = boardstore.stories(store, rid)
        ids, texts = boardstore.shown_nodes(store, rid, ss)
        ids |= set(im.get("changed", []))
        if not a.sees_all:                                     # what a text cites, or a finding is on, would tell of them
            texts = []
        for f in store.list_findings(rid) if a.sees_all else []:
            ids |= set(f.nodes) | {n for e in f.evidence for n in e.nodes or []}
            ids |= {n for h in f.hypotheses for n in h.cites}
            texts += [f.summary, f.explanation, *f.verify_steps, *(h.text for h in f.hypotheses),
                      *(e.text for e in f.evidence)]
        wanted, known = ids | cited(texts), im.get("nodes", {})
        nodes = {nid: Node.model_validate(known[nid]) for nid in wanted if nid in known}
        return a.told("names", names(nodes, wanted, store.get_blob(rid, "node_files") or {}, ss.node_story if ss else {}))

    @app.get("/api/reviews/{rid}/nodes/{nid}/neighbours")
    def node_neighbours(rid: int, nid: str, limit: int = 20, callers: int | None = None, callees: int | None = None,
                        a: Access = Depends(in_review)):
        """A node's callers and callees, the most affected first (spec 2026-10-04-review-workspace §4.3)."""
        im, depot_of, ss = shown(rid)
        out = neighbours(im, nid, depot_of, ss.node_story if ss else {}, root=canon(str(a.ws.cfg.workspace.root)),
                         limit=limit, callers=callers, callees=callees)
        if out is None:
            raise HTTPException(404, f"no node {nid} in this review")
        return a.told("neighbours", out)

    @app.get("/api/reviews/{rid}/source")
    def source(rid: int, path: str, side: Literal["before", "after"] = "after", a: Access = Depends(in_review)):
        """A file's text for the board: changed files from the change set, others from the base workspace. `path`: in the depot, or
        in the workspace, by which the explanation names it."""
        asked = canon(str(a.ws.cfg.workspace.root / path)) if not path.startswith("/") else ""
        depot = next((f["depot"] for f in filestore.listing(store, rid) if asked and f["local"] == asked), path)
        f = filestore.one(store, rid, depot)
        if f is not None:
            rev = (f.get("base_rev") or "base") if side == "before" else "changed"
            return a.told("source", {"path": path, "depot": depot, "rev": rev, "text": f[side], "changed": True})
        key = f"tracked:{path}"              # `source:` held what an older version read, files that aren't versioned too
        cached = store.get_blob(rid, key)
        if cached is None:
            try:
                source = bundle(a.ws).source
                if asked:
                    here = within(asked, canon(str(a.ws.cfg.workspace.root)))
                    depot = source.depots_for([asked]).get(asked, "") if here else ""
                    if not depot:
                        raise SourceNotAllowed(f"{path}: not in this workspace")
                sf = source.read(depot)
            except SourceNotAllowed as e:
                raise HTTPException(403, str(e)) from e
            except SourceBinary as e:
                raise HTTPException(415, str(e)) from e
            except SourceTooLarge as e:
                raise HTTPException(413, str(e)) from e
            except P4Error as e:
                raise HTTPException(502, f"Perforce: {e}") from e
            cached = {"path": path, "depot": sf.depot, "rev": sf.rev, "text": sf.text, "changed": False}
            store.put_blob(rid, key, cached)
        return a.told("source", cached)

    @app.get("/api/reviews/{rid}/findings")
    def findings(rid: int, a: Access = Depends(in_review)):
        root = canon(str(a.ws.cfg.workspace.root))               # text read by people; titles stay as stored (anchors)
        return [f.model_copy(update={"summary": tidy(f.summary, root),
                                     "evidence": [e.model_copy(update={"text": tidy(e.text, root)}) for e in f.evidence]})
                .model_dump() for f in store.list_findings(rid)]

    @app.patch("/api/reviews/{rid}/findings/{fid}")
    def finding_state(rid: int, fid: str, body: FindingStateIn, a: Access = Depends(owner_in_review)):
        if not store.set_finding_state(rid, fid, body.state):
            raise HTTPException(404, "finding not found")
        return {"ok": True}

    @app.get("/api/reviews/{rid}/files")
    def files(rid: int, a: Access = Depends(in_review)):
        """The changed files without their text (a file's text comes with /file, when it is shown)."""
        return a.told("files", filestore.listing(store, rid))

    @app.get("/api/reviews/{rid}/file")
    def changed_file(rid: int, path: str, functions: bool = False, a: Access = Depends(in_review)):
        """A changed file's text before and after, and each CL's, with who wrote each line of a file several CLs edit
        (phase 2 §4). `functions`: also where each function of it is, which takes reading the file."""
        f = filestore.one(store, rid, path)
        if f is None:
            raise HTTPException(404, f"{path} is not a changed file of this review")
        if functions:
            f = {**f, "functions": [fn.model_dump() for fn in settling.functions_in(path, f["before"] or "", f["after"] or "")]}
        lines = store.get_blob(rid, "lines") or {}
        return a.told("file", {**f, "lines": lines[path]} if path in lines else f)

    # ---- shared sinks (spec 2026-10-09-shared-sinks §6), per workspace (spec 2026-10-31 §5) ----
    def sinks_view(ws: Workspace) -> dict:
        an = ws.cfg.analysis
        return {"threshold": an.sink_threshold, "patterns": an.sink_fields, "marked": marks(store, ws.scope)}

    def sink_label(label: str) -> str:
        if not label.strip() or len(label) > 300:
            raise HTTPException(422, "a field's label, as record::field")
        return label

    @app.get("/api/workspaces/{wid}/sinks")
    def sinks(o: Owned = Depends(owned)):
        return sinks_view(o.ws)

    @app.put("/api/workspaces/{wid}/sinks/{label:path}")
    def mark_sink(label: str, o: Owned = Depends(owned)):
        set_mark(store, sink_label(label), True, o.ws.scope)
        return sinks_view(o.ws)

    @app.delete("/api/workspaces/{wid}/sinks/{label:path}")
    def unmark_sink(label: str, o: Owned = Depends(owned)):
        set_mark(store, sink_label(label), False, o.ws.scope)
        return sinks_view(o.ws)

    # ---- workspaces (spec 2026-10-31 §8) ----------------------------------------------
    def ws_row(ws: Workspace, logins: dict[str, str]) -> dict:
        """A workspace as the Workspaces page lists it, with whether its reviews are analysed (`ai`); whoever may
        edit it (its owner, or the seed's) also gets its fields."""
        mine = logins.get(ws.server) == ws.owner
        manage = mine or hosts(logins)
        out = {**ws_ref(ws), "client": ws.cfg.workspace.client, "vcs": ws.cfg.workspace.vcs, "ready": ws.ready,
               "reason": ws.reason, "seed": ws.seed, "is_owner": mine, "can_manage": manage, "ai": ws.ai}
        row = store.get_workspace(ws.id) if manage else None
        if row is not None:
            cc = json.loads(row["compile_commands"])
            out["fields"] = {**{k: row[k] for k in ("name", "vcs", "p4port", "client", "p4user", "root", "build_root",
                                                     "swarm_url", "settings")},
                             "compile_commands": "\n".join(cc) if isinstance(cc, list) else cc}
            out["checks"] = [c.model_dump() for c in ws.checks]   # what a save answers, once its bundle has loaded
        return out

    def adder(logins: dict[str, str] = Depends(logins_of)) -> dict[str, str]:
        """Adding a workspace takes owner rights on at least one (§7; everyone signed in, with project 3)."""
        if not any(logins.get(w.server) == w.owner for w in reg.all()):
            raise HTTPException(403, "only the owner of a workspace adds workspaces")
        return logins

    def checked(ws: Workspace, logins: dict[str, str]) -> dict:
        return {**ws_row(ws, logins), "checks": [c.model_dump() for c in ws.checks]}

    def host_programs(settings: str, before: str | None, logins: dict[str, str]) -> None:
        """Settings naming a program or library the server runs or loads are the host's (final review I3): only the
        owner of the seed sets or changes them; anyone who edits a workspace keeps what is there."""
        if not hosts(logins) and program_settings(settings) != program_settings(before):
            raise HTTPException(422, "settings: toolchain clang, libclang, search_paths and query_compilers, and an "
                                     "override's clang and libclang, name programs this server runs or loads: only the "
                                     "owner of the workspace in tortoise.yaml sets them")

    def stays(row: dict, p4port: str | None, logins: dict[str, str]) -> None:
        """A workspace with reviews keeps its Perforce server: they were made on that server's code, and moved they
        would show to those signed in to another (final review M4). The owner of the seed may move it, as they move
        the seed in tortoise.yaml."""
        was = server_of(row["p4port"])
        if server_of(p4port) != was and not hosts(logins) and (n := store.review_count(row["id"])):
            raise HTTPException(409, f"the workspace {row['name']} has {n} review(s) on {was}: it keeps its Perforce "
                                     "server, so they stay with those signed in there (the owner of the workspace in "
                                     "tortoise.yaml can move it)")

    def saved(change: Callable[[], Workspace], logins: dict[str, str]) -> dict:
        try:
            return checked(change(), logins)
        except Invalid as e:
            raise HTTPException(422, str(e)) from e
        except Conflict as e:
            raise HTTPException(409, str(e)) from e
        except Gone as e:                            # removed by another request meanwhile
            raise HTTPException(404, "workspace not found") from e

    @app.get("/api/workspaces")
    def list_workspaces(logins: dict[str, str] = Depends(logins_of)):
        """The workspaces on the session's servers; the owner of the seed gets every one, to fix or remove."""
        return [ws_row(w, logins) for w in reg.all() if w.server in logins or hosts(logins)]

    @app.post("/api/workspaces")
    def add_workspace(body: WorkspaceIn, logins: dict[str, str] = Depends(adder)):
        """Saved even when its checks fail; the answer carries them (§11)."""
        if len(body.settings) > 100_000:
            raise HTTPException(422, "settings: at most 100000 characters")
        host_programs(body.settings, None, logins)
        by = next(logins[w.server] for w in reg.all() if logins.get(w.server) == w.owner)
        return saved(lambda: reg.add(body.fields(), by), logins)

    @app.post("/api/workspaces/detect")
    def detect(body: DetectIn, _: dict[str, str] = Depends(adder)):
        """What `codetortoise init` finds at a root, to fill the add form: P4CONFIG's server, client and user, the
        client's Root, the compile databases."""
        if not os.path.isabs(body.root):
            raise HTTPException(422, "root: a full path on this host")
        p4_bin = reg.base.workspace.p4_bin if reg.base.workspace is not None else "p4"

        def client_root(port: str, client: str) -> str | None:
            recs = P4Runner(port, client, p4_bin, timeout=30, cwd=body.root).run("client", "-o", client)
            return recs[0].get("Root") if recs else None
        s = scan(Path(body.root), client_root=client_root)
        notes = ([] if Path(body.root).is_dir() else [f"{body.root} is not a folder on this host"]) + s.notes
        return {"root": str(s.root), "p4port": s.values["p4port"], "client": s.values["client"],
                "p4user": s.values["owner"], "compile_commands": [str(p) for p in s.compile_dbs],
                "client_root": s.client_root, "notes": notes}

    @app.put("/api/workspaces/{wid}")
    def edit_workspace(body: WorkspaceIn, o: Owned = Depends(managed)):
        """New fields, a new bundle swapped in; refused for the seed and while a review waits or runs in it (§6)."""
        if len(body.settings) > 100_000:
            raise HTTPException(422, "settings: at most 100000 characters")
        fields = body.fields()

        def vet(row: dict) -> None:                  # against the row as stored, once no other change of it runs
            host_programs(body.settings, row["settings"], o.logins)
            stays(row, fields["p4port"], o.logins)
        return saved(lambda: reg.edit(o.ws.id, fields, check=vet), o.logins)

    @app.delete("/api/workspaces/{wid}")
    def remove_workspace(o: Owned = Depends(managed)):
        try:
            reg.remove(o.ws.id)
        except Conflict as e:
            raise HTTPException(409, str(e)) from e
        except Gone as e:                            # removed by another request meanwhile
            raise HTTPException(404, "workspace not found") from e
        return {"ok": True}

    # ---- AI on demand (spec 2026-10-03) ---------------------------------------
    @app.post("/api/reviews/{rid}/explain", status_code=202)
    def explain(rid: int, body: ExplainIn, a: Access = Depends(in_review)):
        if body.kind not in sharing.EXPLAINED:
            a.creators()
        svc = bundle(a.ws)
        if svc.llm is None or svc.ledger is None:
            raise HTTPException(409, "no LLM is configured")
        if a.review["status"] not in TERMINAL:
            raise HTTPException(409, RERUNNING)
        try:
            ondemand.check_target(svc, rid, body.kind, body.target)
        except ondemand.NotFound as e:
            raise HTTPException(404, str(e)) from e
        same = next((j for j in reg.pool.jobs.get(rid, []) if j["status"] == "running" and j["kind"] == body.kind
                     and j["target"] == body.target), None)
        if same:                                       # someone is already asking: share that answer, pay once
            return a.told("explain", same)
        reason = svc.ledger.check(rid, a.user)
        if reason:
            raise HTTPException(429, reason)
        return a.told("explain", a.ws.runner.submit_ai(rid, a.user, body.kind, body.target,
                                                       lambda: ondemand.explain(svc, rid, a.user, body.kind, body.target)))

    DESIGNING = "the design stage is running; try again when it finishes"

    def design_at_rest(svc, a: Access, rid: int) -> None:
        """A part of the design changes only on a finished review whose design stage is not running again (409)."""
        if a.review["status"] not in TERMINAL:
            raise HTTPException(409, RERUNNING)
        if any(s["name"] == "design" and s["status"] in ("pending", "running") for s in svc.store.list_stages(rid)):
            raise HTTPException(409, DESIGNING)

    @app.post("/api/reviews/{rid}/design/{part}/rewrite", status_code=202)
    def rewrite_design(rid: int, part: str, body: RewriteIn, a: Access = Depends(in_review)):
        """Write one part of the design overview again (spec 2026-11-02 §10's AI menu), as an AI job: anyone in the
        review, one call on the review's budget charged to them; a pinned part waits for its owner to unpin it."""
        svc = bundle(a.ws)
        if svc.strong is None or svc.cfg.llm.strong is None:
            raise HTTPException(409, "no strong model is configured")
        design_at_rest(svc, a, rid)
        try:
            ondemand.check_part(svc, rid, part)
        except ondemand.NotFound as e:
            raise HTTPException(404, str(e)) from e
        except ondemand.Pinned as e:
            raise HTTPException(409, str(e)) from e
        reason = svc.ledger.check(rid, a.user)
        if reason:
            raise HTTPException(429, reason)
        words = body.instruction.strip()
        job = a.ws.runner.submit_ai(rid, a.user, "design", part,
                                    lambda: ondemand.rewrite_design(svc, rid, a.user, part, words), alone=True)
        if job is None:                                       # checked and queued as one step: two at once start one
            raise HTTPException(409, "this part is being rewritten; wait for it to finish")
        return job

    @app.post("/api/reviews/{rid}/design/{part}/pin")
    def pin_design(rid: int, part: str, body: PinIn, a: Access = Depends(owner_in_review)):
        """Pin one part's words, or unpin them (§10): the owner's, as a pin decides what every later run keeps."""
        svc = bundle(a.ws)
        design_at_rest(svc, a, rid)
        try:
            ondemand.pin_design(svc, rid, part, body.pinned)
        except ondemand.NotFound as e:
            raise HTTPException(404, str(e)) from e
        except ValueError as e:
            raise HTTPException(409, str(e)) from e
        return {"pinned": body.pinned}

    @app.get("/api/reviews/{rid}/ai")
    def ai_view(rid: int, a: Access = Depends(in_review)):
        reg.settle(a.ws)                               # right after a start: what its bundle has, once built
        svc, cfg, ledger = a.ws.svc, a.ws.cfg, reg.ledger
        b = cfg.llm.budget
        u = ledger.usage(rid, () if a.is_owner else REDRAWS)       # what the creator has made, nobody else is told
        u.pop("calls", None)                           # polled while work is pending; the list is /ai/calls
        if not a.is_owner:
            del u["redraws"]
        strong = cfg.llm.strong.model if svc is not None and svc.strong is not None and cfg.llm.strong else None
        return a.told("ai", {**u, "llm": a.ws.answers, "strong": strong,
                "me_today": ledger.person_today(a.user), "me_limit": b.per_person_daily,
                "per_mention": ledger.rounds(rid), "is_owner": a.is_owner, "jobs": ai_jobs(a),
                "file_summaries": store.get_blob(rid, "file_summaries") or {}})

    def ai_jobs(a: Access) -> list[dict]:
        """The review's, without those that answer in a thread that they can't see."""
        jobs = [j for j in reg.pool.jobs.get(a.rid, []) if a.is_owner or j["kind"] not in (marking.JOB, rewriting.JOB)]
        if a.is_owner or not any(j["kind"] == "mention" for j in jobs):
            return jobs
        seen = {str(c["id"]) for c in comments_of(a)}
        return [j for j in jobs if j["kind"] != "mention" or j["target"] in seen]

    @app.get("/api/reviews/{rid}/ai/calls")
    def ai_calls(rid: int, a: Access = Depends(owner_in_review)):
        """The creator's also in a review that shows everybody what was found: a request may hold their points (as below)."""
        return reg.ledger.usage(rid)["calls"]

    @app.get("/api/reviews/{rid}/ai/requests.zip")
    def ai_requests(rid: int, call: int | None = None, a: Access = Depends(owner_in_review)):
        """The review's logged AI requests, one JSON file per request (spec 2026-10-08-llm-robustness §8.2)."""
        got = request_log.rows(store, rid, call)
        if not got:
            raise HTTPException(404, "no requests logged")
        name = f"review-{rid}" + (f"-call-{call}" if call is not None else "") + "-requests.zip"
        return Response(request_log.zip_bytes(got), media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.put("/api/reviews/{rid}/ai/budget")
    def ai_budget(rid: int, body: BudgetIn, a: Access = Depends(owner_in_review)):
        reg.ledger.raise_budget(rid, body.budget, a.user)
        return {"budget": reg.ledger.budget(rid)}

    @app.put("/api/reviews/{rid}/ai/rounds")
    def ai_rounds(rid: int, body: RoundsIn, a: Access = Depends(owner_in_review)):
        reg.ledger.set_rounds(rid, body.rounds, a.user)
        return {"rounds": reg.ledger.rounds(rid)}

    # ---- comments ----------------------------------------------------------
    def comments_of(a: Access) -> list[dict]:
        """The review's comments, those that this session may read."""
        every = settling.with_gone(store, a.rid, store.list_comments(a.rid))
        if a.review["findings_open"]:
            return every if a.is_owner else sharing.shown_to_all(every)
        return sharing.comments_for_creator(every) if a.sees_all else sharing.comments_for_reviewer(every)

    def as_read(a: Access, c: dict | None) -> dict | None:
        """The comment as this session may read it; None: it can't, which is no other than that there is none."""
        if c is None or a.is_owner:
            return c
        root = store.root_of(c)
        if a.sees_all:
            return None if sharing.never_shown(root) else c
        return sharing.comment_for_reviewer(c, root)

    @app.get("/api/reviews/{rid}/comments")
    def comments(rid: int, a: Access = Depends(in_review), as_: Shown = None):
        """`as=reviewer`: those that a reviewer gets, for the creator who looks at the review as one."""
        if as_ is not None:
            every = settling.with_gone(store, rid, store.list_comments(rid))
            return sharing.shown_to_all(every) if a.review["findings_open"] else sharing.comments_for_reviewer(every)
        return comments_of(a)

    @app.post("/api/reviews/{rid}/comments")
    def add_comment(rid: int, body: CommentIn, a: Access = Depends(in_review)):
        asks = tortoise.mentions(body.body) and a.user != tortoise.AUTHOR
        if body.parent_id is not None:
            parent = store.get_comment(body.parent_id)
            if parent is None or parent["review_id"] != rid or (shown := as_read(a, parent)) is None:
                raise HTTPException(400, "bad parent_id")
            if shown["anchor_kind"] == sharing.HIDDEN:
                raise HTTPException(409, sharing.CLOSED)
            body.anchor_kind, body.anchor = parent["anchor_kind"], parent["anchor"]
            if not a.review["findings_open"]:              # what the thread is on, without words that are the creator's now
                body.anchor = told_anchor(store.root_of(parent) or parent)
        elif body.anchor_kind in sharing.OWN_KINDS and not a.is_owner:
            raise HTTPException(403, sharing.CREATOR_ONLY)
        elif not sharing.may_begin(body.anchor_kind):
            a.creators()
        c = store.add_comment(rid, a.user, body.body, body.anchor_kind, body.anchor, body.parent_id)
        if asks:
            ask_tortoise(a, c)
        return as_read(a, c)

    def ask_tortoise(a: Access, question: dict) -> None:
        """Post tortoise's reply in the question's thread and answer it as a job (spec 2026-10-03 §5)."""
        reg.settle(a.ws)                               # right after a start: answered once the bundle is built
        rid, user, svc = a.rid, a.user, a.ws.svc
        root = question["parent_id"] or question["id"]
        reply = store.add_comment(rid, tortoise.AUTHOR, "thinking…", question["anchor_kind"], question["anchor"], root)
        base = {"pending": False, "read": [], "files": [], "calls": 0}
        if svc is None:
            why = f"the workspace {a.ws.name} is not loaded: {a.ws.reason}"
            store.set_ai_reply(reply["id"], f"I can't answer: {why}.", {**base, "error": why})
            return
        if svc.llm is None or svc.ledger is None:
            store.set_ai_reply(reply["id"], "I can't answer: no AI is configured for CodeTortoise.",
                               {**base, "error": "no LLM"})
            return
        reason = svc.ledger.check(rid, user)
        if reason:
            store.set_ai_reply(reply["id"], f"I couldn't answer: {reason}.", {**base, "error": reason})
            return
        if store.get_review(rid)["status"] not in TERMINAL:
            store.set_ai_reply(reply["id"], f"I couldn't answer: {RERUNNING}. Ask again when it finishes.",
                               {**base, "error": RERUNNING})
            return
        store.set_ai_reply(reply["id"], "thinking…", {**base, "pending": True, "round": 0,
                                                      "of": svc.ledger.rounds(rid)})
        a.ws.runner.submit_ai(rid, user, "mention", str(reply["id"]),
                              lambda: tortoise.answer(svc, rid, user, question, reply["id"]))

    def comment_access(cid: int, request: Request, logins: dict[str, str] = Depends(logins_of)) -> tuple[dict, Access]:
        """A comment and its review, read as the session's sign-in on that review's server; 404 too for one they can't read."""
        c = store.get_comment(cid)
        if c is None:
            raise HTTPException(404, "comment not found")
        a = review_access(c["review_id"], logins, request)
        if as_read(a, c) is None:
            raise HTTPException(404, "comment not found")
        return c, a

    @app.patch("/api/comments/{cid}")
    def edit_comment(cid: int, body: CommentPatch, got: tuple[dict, Access] = Depends(comment_access)):
        c, a = got
        if body.body is not None and c["author"] != a.user:
            raise HTTPException(403, "only the author can edit")
        if body.resolved is not None and as_read(a, c)["anchor_kind"] == sharing.HIDDEN:
            raise HTTPException(409, sharing.CLOSED)
        if body.body is not None and not a.review["findings_open"] and sharing.is_kept(c, store.root_of(c)):
            raise HTTPException(409, sharing.KEPT_FOR_CREATOR if a.is_owner else sharing.KEPT)
        return as_read(a, store.update_comment(cid, body=body.body, resolved=body.resolved))

    @app.delete("/api/comments/{cid}")
    def delete_comment(cid: int, answers: str = Query("", pattern=r"^(\d{1,18}(,\d{1,18})*)?$"),
                       got: tuple[dict, Access] = Depends(comment_access)):
        """`answers`: the ones that whoever deletes it has seen go with it. One they haven't is nobody's to lose."""
        c, a = got
        if c["author"] != a.user and not a.is_owner:
            raise HTTPException(403, "only the author or owner can delete")
        seen = {int(n) for n in answers.split(",") if n}
        if not a.sees_all:                                     # one that is kept from them can't stand in their way, nor be told of
            thread = store.answers_of(c)
            read = {x["id"] for x in comments_of(a)}
            if any(x["id"] in read - seen for x in thread):    # first, for that is so whatever is kept from them
                raise HTTPException(409, UNSEEN)
            unread = [x for x in thread if x["id"] not in read]
            if any(x["author"] != tortoise.AUTHOR for x in unread):          # what a person wrote isn't theirs to lose
                store.update_comment(cid, body=sharing.WITHDRAWN)
                return {"ok": True}
            seen |= {x["id"] for x in unread}
        if not store.delete_comment(cid, seen):
            raise HTTPException(409, UNSEEN)
        return {"ok": True}

    # ---- swarm ---------------------------------------------------------------
    def swarm_client(a: Access):
        client = bundle(a.ws).swarm()
        if client is None:
            raise HTTPException(409, "Swarm not configured or owner not logged in")
        return client

    def cl_row(rid: int, cl: int) -> dict:
        row = next((c for c in store.list_cls(rid) if c["cl"] == cl), None)
        if row is None:
            raise HTTPException(404, "CL not in review")
        return row

    @app.post("/api/reviews/{rid}/cls/{cl}/swarm/refresh")
    def swarm_refresh(rid: int, cl: int, a: Access = Depends(owner_in_review)):
        cl_row(rid, cl)
        try:
            data = swarm_client(a).get_review_for_change(cl)
        except SwarmError as e:
            raise HTTPException(502, str(e)) from e
        store.set_cl_swarm(rid, cl, data)
        return data

    @app.post("/api/reviews/{rid}/cls/{cl}/swarm/create")
    def swarm_create(rid: int, cl: int, a: Access = Depends(owner_in_review)):
        row = cl_row(rid, cl)
        if row["status"] != "pending":
            raise HTTPException(409, "only pending (shelved) CLs can get a new Swarm review")
        if row.get("swarm"):
            raise HTTPException(409, "CL already has a Swarm review")
        try:
            data = swarm_client(a).create_review(cl, row.get("description") or f"CL {cl}")
        except SwarmNoAnswer as e:
            raise HTTPException(502, "No answer came from Swarm, so the review may have been created all the same. "
                                     f"Press Refresh before you create another. ({e})") from e
        except SwarmError as e:
            raise HTTPException(502, str(e)) from e
        store.set_cl_swarm(rid, cl, data)
        store.record_swarm_post(rid, cl, "create", str(data.get("id")), str(data.get("id")))
        return data

    posting: dict[str, threading.Lock] = {}               # one for each Swarm review a summary was posted to

    def swarm_of(rid: int, cl: int) -> dict:
        swarm = cl_row(rid, cl).get("swarm")
        if not swarm:
            raise HTTPException(409, "CL has no Swarm review")
        return swarm

    def summary_text(rid: int, a: Access) -> str:
        """What the owner posts to Swarm: their review and a link to it. Without an explanation it has the review's title in
        that one's place, never the analysis's risk or summary; while one is being made there is nothing to post."""
        link = f"{reg.base.server.public_url.rstrip('/')}/r/{rid}"
        state, root = making.state_in(store, rid, a.ws.cfg, a.ws.svc), canon(str(a.ws.cfg.workspace.root))
        if state.state in ("waiting", "making"):
            raise HTTPException(409, "The explanation of this review is being written. Post your review when it is there.")
        comments = store.list_comments(rid)
        if not a.review["findings_open"]:                      # everybody in Swarm reads it
            comments = [{**c, "anchor": told_anchor(c)} for c in comments]
        if state.read and (v := served.as_shown(store, rid, root, served.state_notes(state))) is not None:
            return f"{settling.summary(v, a.user, comments)}\n\n{link}"
        cls = ", ".join(str(c) for c in sorted(a.review["cls"]))
        about = f"Review in CodeTortoise: {settling.told(a.review['title'])}\nChangelists: {cls}"
        return "\n\n".join([about, *settling.own_comments(None, a.user, comments), link])

    @app.get("/api/reviews/{rid}/cls/{cl}/swarm/summary")
    def swarm_summary(rid: int, cl: int, a: Access = Depends(owner_in_review)):
        """What `swarm_post` would send now and where to, for the owner to read first, and whether a summary went there already,
        from whichever changelist, also one that has another Swarm review by now."""
        swarm = swarm_of(rid, cl)
        return {"text": summary_text(rid, a), "swarm": swarm["id"], "url": swarm["url"],
                "posted": store.summary_posted(rid, swarm["id"])}

    @app.post("/api/reviews/{rid}/cls/{cl}/swarm/post")
    def swarm_post(rid: int, cl: int, body: SwarmPostIn, a: Access = Depends(owner_in_review)):
        """Sends what was shown to where it was shown to go, or nothing: 409, with what `swarm_summary` says now."""
        with posting.setdefault(f"{a.ws.id}:{swarm_of(rid, cl)['id']}", threading.Lock()):     # else two at once are both the first
            now = swarm_summary(rid, cl, a)
            why = ("it goes to another Swarm review now" if body.swarm != now["swarm"]
                   else "the summary has changed since it was shown" if body.text != now["text"]
                   else "summary already posted; resend with confirm_repeat" if now["posted"] and not body.confirm_repeat else "")
            if why:
                return JSONResponse({"detail": why, **now}, 409)
            try:
                cid = swarm_client(a).post_comment(now["swarm"], now["text"])
            except SwarmNoAnswer as e:
                raise HTTPException(502, "No answer came from Swarm, so the summary may have been posted all the same. "
                                         f"Look at Swarm review #{now['swarm']} before you post again. ({e})") from e
            except SwarmError as e:
                raise HTTPException(502, str(e)) from e
            store.record_swarm_post(rid, cl, "summary", cid, now["swarm"])
        return {"comment_id": cid}

    # ---- SPA -------------------------------------------------------------------
    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404)
        target = STATIC / path
        if path and target.is_file() and STATIC in target.resolve().parents:
            return FileResponse(target)
        index = STATIC / "index.html"
        if index.exists():
            return FileResponse(index)
        return Response("frontend not built; run `npm run build` in frontend/", media_type="text/plain")

    return app


def make_authenticator(reg: Registry, runner_for: Callable[[str], P4Runner | None] | None = None):
    """authenticate(server, user, password) -> a ticket, or None. `runner_for(server)` is what runs `p4 login` there
    (default: the registry's, from one of that server's Perforce workspaces; none for a git workspace's server)."""
    if reg.base.auth.mode == "dev":
        return lambda server, user, password: "" if user else None
    runner_for = runner_for or reg.login_runner

    def p4_auth(server: str, user: str, password: str) -> str | None:
        p4 = runner_for(server)
        if p4 is None or not user:
            return None
        try:
            return p4.login_check(user, password, all_hosts=user in reg.owners(server))
        except P4Error as e:
            if "expired" in str(e).lower():
                raise LoginRejected("Your Perforce password has expired. Change it with `p4 passwd`, then sign in "
                                    "again.") from e
            if _unreachable(str(e)):
                raise LoginRejected(f"Could not sign in to {server}: {_p4_message(str(e))}") from e
            return None                              # a wrong password or user: never says which (no user lookup)
    return p4_auth


def _unreachable(msg: str) -> bool:
    """A failure of the Perforce server or of this host, not of the credentials (spec 2026-10-31 §11): p4 could not
    run or timed out, or could not connect to the server."""
    low = msg.lower()
    return msg.startswith("p4 login: ") or any(s in low for s in ("connect to server failed", "tcp connect to",
                                                                  "ssl connect to", "the authenticity of"))


def _p4_message(msg: str) -> str:
    """Perforce's message, on one line, without our own prefix."""
    for prefix in ("p4 login failed: ", "p4 login: "):
        msg = msg.removeprefix(prefix)
    return " ".join(msg.split())
