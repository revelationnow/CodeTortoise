from pathlib import Path

from codetortoise.config import Config
from codetortoise.services import build_services


def make_config(fx, data_dir: Path, **overrides) -> Config:
    raw = {
        "owner": "owner",
        "server": {"data_dir": str(data_dir), "public_url": "http://tortoise.local:8765"},
        "workspace": {"vcs": "git", "root": str(fx.root), "compile_commands": str(fx.compile_commands)},
        "auth": {"mode": "dev"},
        "analysis": {"module_min_files": 1, "workers": 1, "without_ai": "full"},   # the suites test the analysis
    }
    raw.update(overrides)
    return Config.model_validate(raw)


def make_services(fx, data_dir: Path, **kw):
    return build_services(make_config(fx, data_dir), **kw)


def make_app(svc, runner, runner_for=None):
    """The web app on a registry of one workspace: the bundle `svc` with its queue `runner`, as the seed."""
    from codetortoise.web.app import create_app, make_authenticator
    from codetortoise.workspaces import Registry
    reg = Registry.single(svc, runner)
    return create_app(reg, make_authenticator(reg, runner_for))


def shown_to_all(svc, on: bool = True) -> None:
    """Every review as one last run before its findings were its creator's alone, which shows everybody everything."""
    svc.store._exec("UPDATE reviews SET shared_at=COALESCE(shared_at, created_at), findings_open=?", (int(on),))


def put_seen(client, url, json):
    """A PUT to a point or a reason by somebody who has seen what stands there, and wants this in its place."""
    r = client.put(url, json=json)
    now = r.json().get("now") if r.status_code == 409 else None
    return client.put(url, json={**json, "was": now["sign"]}) if now else r
