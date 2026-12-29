"""One symbol index read by many threads, as the reviews and page requests of a server do at the same time."""
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from codetortoise.index.symbols import SymbolIndex

FILES = 24


@pytest.fixture
def often():
    """Threads take turns as often as they can, so that what may go wrong does."""
    was = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    yield
    sys.setswitchinterval(was)


@pytest.fixture
def index(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    for i in range(FILES):
        up = f'#include "h{i - 1}.h"\n' if i else ""
        (src / f"h{i}.h").write_text(f"{up}struct S{i} {{ int m{i}; }};\nint f{i}(struct S{i} *s);\n")
        calls = "".join(f"  f{j}(0);\n" for j in range(i))
        body = f"  s->m{i} = 1;\n{calls}  return s->m{i};\n"
        (src / f"f{i}.c").write_text(f'#include "h{i}.h"\nint f{i}(struct S{i} *s) {{\n{body}}}\n')
    idx = SymbolIndex(tmp_path / "symbols.db")
    assert idx.build(src) == 2 * FILES
    return idx, src


def questions(idx, src):
    """Every kind of question that the server asks of the index."""
    for i in range(FILES):
        header = str(src / f"h{i}.h")
        yield "defs", lambda i=i: idx.defs(f"f{i}")
        yield "callers_of", lambda i=i: idx.callers_of(f"f{i}")
        yield "member_refs", lambda i=i: idx.member_refs(f"m{i}")
        yield "includers_of", lambda h=header: idx.includers_of(h)
        yield "transitive_includers", lambda h=header: idx.transitive_includers(h)
    for name in ("files", "include_edges", "call_edges_by_path", "generation", "stamp", "root"):
        yield name, getattr(idx, name)


def test_many_threads_get_the_answers_that_one_gets(index, often):
    asked = list(questions(*index))
    alone = [ask() for _, ask in asked]
    assert all(alone[:5]) and len(alone[4]) == 2 * FILES - 1       # there is something to get wrong
    begin = threading.Barrier(12)

    def reads(n):
        begin.wait()
        wrong = []
        for _turn in range(6):
            for k in range(len(asked)):
                k = (k + n * 7) % len(asked)
                try:
                    if asked[k][1]() != alone[k]:
                        wrong.append(f"{asked[k][0]}: another answer")
                except Exception as e:  # noqa: BLE001  what a review would have failed with
                    wrong.append(f"{asked[k][0]}: {type(e).__name__}: {e}")
        return wrong

    with ThreadPoolExecutor(12) as pool:
        wrong = [w for got in pool.map(reads, range(12)) for w in got]
    assert wrong == []


def test_who_reads_during_a_build_gets_a_whole_answer(index, monkeypatch):
    """A build puts the resolved includes in anew. At each of its statements another thread reads: never what is half done."""
    idx, src = index
    header = str(src / "h0.h")
    before = idx.includers_of(header)
    (src / "late.c").write_text('#include "h0.h"\nint late(void) { return 0; }\n')
    after = sorted([*before, str((src / "late.c").resolve())])
    got, stop, begun = [], threading.Event(), threading.Event()

    def reads():
        while not stop.is_set():
            got.append(idx.includers_of(header))
            begun.set()

    real = SymbolIndex._resolve_includes

    def resolves(self, *args):                       # the longest part of it, which other threads get turns in
        with ThreadPoolExecutor(1) as pool:
            got.append(pool.submit(idx.includers_of, header).result(timeout=20))
        return real(self, *args)

    monkeypatch.setattr(SymbolIndex, "_resolve_includes", resolves)
    with ThreadPoolExecutor(1) as pool:
        reader = pool.submit(reads)
        assert begun.wait(20)
        try:
            idx.build(src)
        finally:
            stop.set()
        reader.result(timeout=20)
    assert idx.includers_of(header) == after
    assert [g for g in got if g not in (before, after)] == []


def test_a_build_keeps_nobody_waiting_while_it_parses(index):
    idx, src = index
    (src / "late.c").write_text("int late(void) { return 0; }\n")
    read = []

    def parser(path):
        with ThreadPoolExecutor(1) as pool:
            read.append(pool.submit(idx.defs, "f1").result(timeout=20))
        return path, None

    idx.build(src, parser=parser)
    assert read == [idx.defs("f1")]
