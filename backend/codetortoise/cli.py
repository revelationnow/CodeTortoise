"""Command line: serve, index, review (headless), stories-check, guided-read, fixture-demo."""
from __future__ import annotations

import argparse
import gc
import ipaddress
import logging
import os
import sys
from pathlib import Path

import yaml

from codetortoise.config import ConfigError, ServerConfig, load_config


def _loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def plain_http_warning(server: ServerConfig) -> str | None:
    """The startup warning for plain HTTP reachable beyond this machine (spec §14.2), or None."""
    if server.tls_cert is not None or _loopback(server.host):
        return None
    return (f"Serving plain HTTP on {server.host}:{server.port} — logins (Perforce passwords) and source code cross the "
            "network unencrypted. Set server.tls_cert/tls_key, or bind 127.0.0.1.")


def _workspace(args, review: int | None = None):
    """The workspace a tool works on (spec 2026-10-31 §10): --workspace, else the review's, else the seed, else the
    only one."""
    from codetortoise.workspaces import Registry
    return Registry.open(load_config(Path(args.config))).tool_workspace(args.workspace, review)


def cmd_serve(args) -> int:
    import uvicorn

    from codetortoise.web.app import create_app, make_authenticator
    from codetortoise.workspaces import Registry
    reg = Registry.open(load_config(Path(args.config)))
    reg.load()                                       # bundles build in the background; a broken one never stops us
    app = create_app(reg, make_authenticator(reg))
    if reg.base.auth.mode == "dev":
        logging.warning("auth.mode=dev: any username logs in without a password. Do not expose this server.")
    srv = reg.base.server
    warning = plain_http_warning(srv)
    if warning:
        print(f"WARNING: {warning}", file=sys.stderr)
        logging.warning(warning)
    uvicorn.run(app, host=srv.host, port=srv.port,
                ssl_certfile=str(srv.tls_cert) if srv.tls_cert else None,
                ssl_keyfile=str(srv.tls_key) if srv.tls_key else None,
                timeout_graceful_shutdown=3)             # an open page keeps its stream of events: no reason to wait for it
    return 0


def cmd_index(args) -> int:
    svc = _workspace(args).svc
    n = svc.build_index(full=args.full)
    print(f"indexed {n} files (generation {svc.index.generation()})")
    return 0


def cmd_review(args) -> int:
    from codetortoise.pipeline import RunsAlready, read_follows, run_review
    ws = _workspace(args)
    svc = ws.svc
    rid = svc.store.create_review(args.title or f"CLs {args.cls}", ws.owner, args.cls, workspace_id=ws.id,
                                  draft=read_follows(svc.cfg, svc))
    try:
        run_review(rid, svc)
    except RunsAlready as e:
        page = f"{svc.cfg.server.public_url.rstrip('/')}/r/{rid}"
        print(f"{e}, so nothing was run here. When that run ends, its results are on {page}; to have them printed, use this "
              "command again then, which makes a new review", file=sys.stderr)
        return 1
    for s in svc.store.list_stages(rid):
        print(f"{s['name']:<11} {s['status']:<9} {s['message']}")
    for f in svc.store.list_findings(rid):
        print(f"{f.id:>4} {f.severity:<7} {f.kind:<15} {f.title}")
        for e in f.evidence:
            loc = f" ({e.file}:{e.line})" if e.file else ""
            print(f"       - {e.text}{loc}")
    print(f"review {rid}: {svc.store.get_review(rid)['status']}")
    return 0


def cmd_stories_check(args) -> int:
    from codetortoise.stories_check import stories_check
    svc = _workspace(args, args.review).svc
    try:
        return stories_check(svc, args.review, args.runs)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 1


def _beside(out: Path) -> Path:
    """Where a file is written before it takes its place."""
    return out.with_name(f".{out.name}.{os.getpid()}")


def _cannot_write(out: Path) -> str:
    """Why a file can't be written there, found by trying; "" when it can."""
    if out.is_dir():
        return f"{out} is a folder"
    if not out.parent.is_dir():
        return f"there is no folder {out.parent}"
    new = _beside(out)
    try:
        new.touch()
        new.unlink()
    except OSError as e:
        return f"nothing can be written in {out.parent}: {e.strerror}"
    return ""


def _write_whole(out: Path, text: str) -> None:
    """Replaces a file, or leaves it as it was when anything goes wrong."""
    new = _beside(out)
    try:
        new.write_text(text, encoding="utf-8", newline="\n")
        os.replace(new, out)
    finally:
        new.unlink(missing_ok=True)


def cmd_guided_read(args) -> int:
    from codetortoise.guided.build import ReadFailed, build_read, dry_run, summary
    from codetortoise.guided.report import render
    out = None
    if args.out is not None:                               # told before a model is paid
        out = Path(args.out).resolve()
        why = "a dry run writes no report" if args.dry_run else "--out needs a file name" if not args.out else _cannot_write(out)
        if why:
            print(f"guided-read: {why}", file=sys.stderr)
            return 1
    svc = _workspace(args, args.review).svc
    often = gc.get_threshold()                             # a review's facts are a million objects that all stay: looking
    gc.set_threshold(50_000, *often[1:])                   # through them for garbage as they load took a fifth of the time
    try:
        if args.dry_run:
            dry_run(svc, args.review)
        else:
            read = build_read(svc, args.review, fresh=args.fresh)
            print("\n".join(["", *summary(read)]))
            if out is not None:
                page = render(read, f"Review {args.review}: {svc.store.get_review(args.review)['title']}")
                try:
                    _write_whole(out, page)
                except OSError as e:
                    print(f"guided-read: the report was not written: {e}. The answers are kept: run it again, without --fresh, "
                          "and nothing is asked again", file=sys.stderr)
                    return 1
                print(f"wrote {out}")
    except ReadFailed as e:
        print(f"guided-read: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("guided-read: stopped" + ("" if args.dry_run else "; the answers so far are kept: run it again, without --fresh, "
                                        "to go on from there"), file=sys.stderr)
        return 130
    finally:
        gc.set_threshold(*often)
    return 0


def cmd_llm_log(args) -> int:
    """The request log of a review (spec 2026-10-08-llm-robustness §8.1): one line per request; files with --out."""
    from codetortoise.llm import request_log
    from codetortoise.store import Store
    cfg = load_config(Path(args.config))
    got = request_log.rows(Store(cfg.server.data_dir / "tortoise.db"), args.review, args.call)
    if not got:
        off = " (llm.request_log is off)" if cfg.llm.request_log == "off" else ""
        print(f"no requests logged for review {args.review}{off}")
        return 0
    for r in got:
        print(request_log.line(r))
    if args.out:
        for name, data in request_log.files(got).items():
            path = Path(args.out) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        print(f"wrote {len(got)} file(s) under {args.out}")
    return 0


def cmd_init(args) -> int:
    from codetortoise.init_config import render, scan, summary
    from codetortoise.vcs.p4runner import P4Runner
    out = Path(args.out).resolve()
    if out.exists() and not args.force:
        print(f"{out} exists; use --force to replace it", file=sys.stderr)
        return 1

    def client_root(port: str, client: str) -> str | None:
        recs = P4Runner(port, client, args.p4_bin, timeout=30, cwd=args.root).run("client", "-o", client)
        return recs[0].get("Root") if recs else None
    s = scan(Path(args.root), client_root=None if args.no_p4 else client_root)
    out.write_text(render(s))
    print(summary(s, out))
    return 0


def cmd_check_parse(args) -> int:
    from codetortoise.facts.clang_extractor import TuRequest
    from codetortoise.facts.runner import run_extraction
    svc = _workspace(args).svc
    tc = svc.toolchain
    tc.prepare()
    file = str(Path(args.file).resolve())
    info = tc.explain(file)
    e = info["entry"]
    if e is None:
        print(f"{file}: no compile entry in any database ({len(svc.cdb.databases)} loaded); "
              "it parses with default flags only")
    else:
        g = info["group"]
        how = "exact" if info["exact"] else "borrowed from the nearest file in the same database"
        print(f"compile entry: {e.file} ({how})\n  directory: {e.directory}\n  database: {e.db}")
        for o in info["others"]:
            print(f"  also in: {o.db} (ignored: the first entry wins)")
        if info["override"] is not None:
            print(f"  override: {info['override'].match}")
        print(f"compiler: {g.compiler}" + (f" (query failed: {g.error})" if g.error else ""))
        print(f"target: {g.target or 'from the command or the host'}")
        lib = g.libclang
        rd = f", resource dir {lib.resource_dir}" if lib.resource_dir else ""
        print(f"libclang: {lib.path or 'bundled'} ({lib.reason}){rd}")
        print("arguments: " + " ".join(info["args"]))
        if svc.cdb.problems:
            print("database problems: " + "; ".join(svc.cdb.problems[:5]))
    args_ = tc.args_for(file)
    lib_path = tc.libclang_for(file).path
    [facts] = run_extraction([TuRequest(file=file, args=args_, variant="after", libclang=lib_path)], lib_path, 1)
    t = facts.tu
    result = "tree-sitter fallback" if t.extractor == "treesitter" else t.confidence
    print(f"result: {result} ({t.error_count} error(s))")
    if t.stripped_flags:
        print("stripped flags: " + " ".join(t.stripped_flags))
    for d in t.diagnostics[:20]:
        print(f"  {d}")
    print("functions: " + (", ".join(f.qualname for f in facts.functions) or "none"))
    return 0 if t.extractor == "clang" else 1


def cmd_fetch_libclang(args) -> int:
    from codetortoise.toolchain.libclang import DEFAULT_VERSION, fetch_libclang
    cfg = load_config(Path(args.config))
    args.version = args.version or DEFAULT_VERSION
    try:
        dest = fetch_libclang(cfg.server.data_dir, version=args.version, source=args.source, sha256=args.sha256)
    except (RuntimeError, OSError) as e:
        print(f"fetch-libclang: {e}", file=sys.stderr)
        return 1
    print(f"installed libclang {args.version} in {dest}; CodeTortoise uses it unless tortoise.yaml names another")
    return 0


def cmd_fixture_demo(args) -> int:
    from codetortoise.fixture import build_fixture
    from codetortoise.fixture_large import build_large_fixture
    dest = Path(args.dir).resolve()
    fx = build_large_fixture(dest) if args.large else build_fixture(dest)
    cfg = {
        "owner": "demo",
        "server": {"host": "127.0.0.1", "port": args.port, "public_url": f"http://127.0.0.1:{args.port}",
                   "data_dir": str(dest / "data")},
        "workspace": {"vcs": "git", "root": str(fx.root), "compile_commands": str(fx.compile_commands)},
        "auth": {"mode": "dev"},
        "analysis": {"module_min_files": 1, "workers": 1},
    }
    if args.llm_base_url:
        cfg["llm"] = {"base_url": args.llm_base_url, "model": args.llm_model}
    path = dest / "tortoise.yaml"
    path.write_text(yaml.safe_dump(cfg, sort_keys=False))
    print(f"fixture workspace: {fx.root}\nconfig: {path}\nCLs: {fx.cls}\n"
          f"run: codetortoise serve --config {path}   (log in as 'demo')")
    return 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    p = argparse.ArgumentParser(prog="codetortoise")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="run the web app")
    s.add_argument("--config", required=True)
    s.set_defaults(fn=cmd_serve)
    s = sub.add_parser("index", help="bring the symbol index up to date (only changed files are parsed again)")
    s.add_argument("--config", required=True)
    s.add_argument("--workspace", help="the workspace's name (default: the one in tortoise.yaml, else the only one)")
    s.add_argument("--full", action="store_true", help="parse every file again")
    s.set_defaults(fn=cmd_index)
    s = sub.add_parser("review", help="run a review headless and print findings")
    s.add_argument("--config", required=True)
    s.add_argument("--workspace", help="the workspace's name (default: the one in tortoise.yaml, else the only one)")
    s.add_argument("--title")
    s.add_argument("cls", nargs="+", type=int)
    s.set_defaults(fn=cmd_review)
    s = sub.add_parser("stories-check", help="run tier 1's stories N times on a review and print how often they agree")
    s.add_argument("--config", required=True)
    s.add_argument("--workspace", help="the workspace's name (default: the review's)")
    s.add_argument("review", type=int)
    s.add_argument("--runs", type=int, default=3)
    s.set_defaults(fn=cmd_stories_check)
    s = sub.add_parser("guided-read", help="explain a finished review: its changes in batches, a chapter for each, and an "
                                           "opening (--out writes it as a page to read and judge)",
                       description="Explain a finished review. Its AI calls count against llm.budget.read_per_review, which "
                                   "each run of the review starts anew; asking again, also with --fresh, goes on counting.")
    s.add_argument("--config", required=True)
    s.add_argument("--workspace", help="the workspace's name (default: the review's)")
    s.add_argument("review", type=int)
    s.add_argument("--fresh", action="store_true", help="ask again also for what an earlier read answered")
    s.add_argument("--dry-run", action="store_true", help="send nothing: print the change's parts and what a read would send")
    s.add_argument("--out", metavar="FILE", help="also write the read as one HTML file, with room to judge each chapter; what an "
                                                 "earlier read answered is not asked again")
    s.set_defaults(fn=cmd_guided_read)
    s = sub.add_parser("llm-log", help="print a review's logged AI requests, and write them out as JSON files")
    s.add_argument("--config", required=True)
    s.add_argument("review", type=int)
    s.add_argument("--call", type=int, help="only this call's requests")
    s.add_argument("--out", help="a folder to write call-<id>/<seq>.json files into")
    s.set_defaults(fn=cmd_llm_log)
    s = sub.add_parser("init", help="write a starter tortoise.yaml for the workspace you are in")
    s.add_argument("--root", default=".", help="a folder inside the workspace (default: the current folder)")
    s.add_argument("--out", default="tortoise.yaml")
    s.add_argument("--force", action="store_true", help="replace an existing file")
    s.add_argument("--p4-bin", default="p4")
    s.add_argument("--no-p4", action="store_true", help="do not ask Perforce for the client's Root")
    s.set_defaults(fn=cmd_init)
    s = sub.add_parser("check-parse", help="show how one file is parsed, and why it fails if it does")
    s.add_argument("--config", required=True)
    s.add_argument("--workspace", help="the workspace's name (default: the one in tortoise.yaml, else the only one)")
    s.add_argument("file")
    s.set_defaults(fn=cmd_check_parse)
    s = sub.add_parser("fetch-libclang", help="install a newer libclang from the official LLVM release")
    s.add_argument("--config", required=True)
    s.add_argument("--version", default=None)
    s.add_argument("--from", dest="source", help="an LLVM-<version>-Linux-<arch>.tar.xz already downloaded")
    s.add_argument("--sha256", help="the archive's SHA-256 (needed for versions without a pinned digest)")
    s.set_defaults(fn=cmd_fetch_libclang)
    s = sub.add_parser("fixture-demo", help="create a demo workspace + config from the bundled fixture")
    s.add_argument("--dir", required=True)
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--llm-base-url")
    s.add_argument("--llm-model", default="gpt-4o-mini")
    s.add_argument("--large", action="store_true", help="a generated project whose CLs 201+202 need several boards")
    s.set_defaults(fn=cmd_fixture_demo)
    args = p.parse_args(argv)
    try:
        return args.fn(args)
    except ConfigError as e:
        print(f"config error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
