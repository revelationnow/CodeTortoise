import shutil
import subprocess

import pytest

from codetortoise.vcs.gitfixture import GitFixtureSource
from codetortoise.vcs.source import SourceError


def test_loads_cls_sorted_with_before_after(fx_source, fx):
    cs = fx_source.load([102, 101])
    assert [c.cl for c in cs.cls] == [101, 102]
    assert cs.cls[0].description == "uart: count tx stats and report overflow"
    depots = [f.depot for f in cs.files]
    assert depots == ["//fixture/driver/uart.c", "//fixture/driver/uart.h", "//fixture/hal/regs.c",
                      "//fixture/include/hal/regs.h"]
    uart_c = cs.files[0]
    assert uart_c.action == "edit"
    assert "return -2;" in uart_c.after and "return -2;" not in uart_c.before
    assert uart_c.local == str((fx.root / "driver/uart.c").resolve())
    assert cs.drift == []


def test_unknown_cl_raises(fx_source):
    with pytest.raises(SourceError, match="CL 999 not found"):
        fx_source.load([999])


def test_drift_when_workspace_differs(tmp_path, fx):
    ws = tmp_path / "ws"
    shutil.copytree(fx.root, ws, symlinks=True)
    (ws / "driver/uart.c").write_text("/* locally modified */\n")
    cs = GitFixtureSource(ws).load([101])
    assert [d.depot for d in cs.drift] == ["//fixture/driver/uart.c"]


def test_read_workspace_file_and_refuse_escapes(fx, tmp_path):
    from codetortoise.vcs.source import SourceBinary, SourceNotAllowed, SourceTooLarge
    src = GitFixtureSource(fx.root)
    f = src.read("//fixture/service/logger.c")
    assert f.text.startswith('#include "service/logger.h"') and f.rev == "workspace"
    assert f.local == str((fx.root / "service/logger.c").resolve())
    for bad in ("//fixture/../../etc/passwd", "//elsewhere/x.c", "//fixture/does/not/exist.c"):
        with pytest.raises(SourceNotAllowed):
            src.read(bad)
    ws = tmp_path / "ws"
    shutil.copytree(fx.root, ws, symlinks=True)
    (ws / "blob.bin").write_bytes(b"\x00\x01binary")
    (ws / "big.c").write_text("x" * (2 * 1024 * 1024 + 1))
    subprocess.run(["git", "-C", str(ws), "add", "blob.bin", "big.c"], check=True)
    with pytest.raises(SourceBinary):
        GitFixtureSource(ws).read("//fixture/blob.bin")
    with pytest.raises(SourceTooLarge):
        GitFixtureSource(ws).read("//fixture/big.c")


def test_only_files_that_git_tracks_are_read(fx, tmp_path):
    """As with Perforce, where what isn't in the depot isn't had: whoever reads a review asks for files by their path."""
    from codetortoise.vcs.source import SourceNotAllowed
    ws = tmp_path / "ws"
    shutil.copytree(fx.root, ws, symlinks=True)
    (ws / "notes.txt").write_text("mine alone")
    (ws / "service/[l]ogger.c").write_text("a name that would be a pattern")
    (ws / "service/way.c").symlink_to("../.git/config")
    subprocess.run(["git", "-C", str(ws), "add", "service/way.c"], check=True)
    src = GitFixtureSource(ws)
    for hidden in (".git/config", ".git/HEAD", "driver/../.git/config", "notes.txt", "service/[l]ogger.c", "service/way.c"):
        with pytest.raises(SourceNotAllowed, match="not in this workspace"):
            src.read(f"//fixture/{hidden}")
    (ws / "service/logger.c").write_text("/* edited here */\n")
    assert src.read("//fixture/service/logger.c").text == "/* edited here */\n"


def test_depots_for_workspace_paths(fx):
    root = str(fx.root.resolve())
    assert GitFixtureSource(fx.root).depots_for([f"{root}/driver/uart.c", "/elsewhere/x.c"]) == {
        f"{root}/driver/uart.c": "//fixture/driver/uart.c"}
