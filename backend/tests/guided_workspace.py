"""Small workspaces and what the guided read's rules find in them, for the tests of its causes, places and coverage."""
from types import SimpleNamespace

from test_guided_parts import _change

from codetortoise.gates import Sources
from codetortoise.guided import places as pl
from codetortoise.index.symbols import iter_source_files
from codetortoise.reading import rel_path


def _utf16(row, a, b):
    return row.encode("utf-16-le")[a * 2:b * 2].decode("utf-16-le")


def _find(x, src, names, checks=(), headers=(), includers=None, read_text=None):
    """The causes and places of the functions `names` and of the declarations changed in `headers`."""
    nodes = [n for n in x.changed if x.label(n) in names]
    assert len(nodes) == len(names)
    decls = [t for t in x.c.dm.types if rel_path(x, t.file) in headers]
    causes = pl.find_causes(x, src, nodes, decls)
    found = pl.find_places(x, src, causes, list(checks), includers, read_text)
    _exact(x, src, causes, found)
    return causes, found


def _exact(x, src, causes, found):
    """Every expression is the text its place in the file holds, and the ids count up."""
    for e in [c.at for c in causes if c.kind != "removed"] + [p.at for p in found]:
        rows = src.rows(next(p for p in {*x.texts, *(c.file for c in x.calls_after), *(a.file for a in x.fields_after)}
                             if rel_path(x, p) == e.path))
        part = rows[e.line - 1:e.end_line]
        got = [_utf16(r, e.col if i == 0 else 0, e.end_col if i == len(part) - 1 else 1 << 20) for i, r in enumerate(part)]
        assert "\n".join(got) == e.text
    assert [c.id for c in causes] == [f"E{i}" for i in range(1, len(causes) + 1)]
    assert [p.id for p in found] == [f"L{i}" for i in range(1, len(found) + 1)]


def _on_disk(path):
    try:
        with open(path, newline="") as f:
            return f.read()
    except OSError:
        return None


def _ws(tmp_path, names, base, *cls, **kw):
    """The same for a small git workspace parsed by clang."""
    s = _change(tmp_path, base, *cls)
    src = Sources(s.x, _on_disk)
    causes, found = _find(s.x, src, names, read_text=_on_disk, **kw)
    return SimpleNamespace(x=s.x, src=src, causes=causes, places=found, files=iter_source_files(tmp_path / "ws"),
                           c={c.at.text: c for c in causes}, p={p.label: p for p in found})


SEND = {"a/send.h": "int send(int n);\n", "a/send.c": "#include \"send.h\"\nint send(int n)\n{\n    return 0;\n}\n"}
LONG = {"a/send.c": "#include \"send.h\"\nint send(int n)\n{\n    if (n > 64)\n        return -2;\n    return 0;\n}\n"}
USER = '#include "a/send.h"\n'
CLASS = "struct Dev {\n    int level;\n    virtual int send(int n);\n    int get() { return level; }\n    void set(int n);\n};\n"


def _complete(s, name="send", files=None):
    return pl.complete(s.x, next(n for n in s.x.changed if s.x.label(n) == name), s.src, s.files if files is None else files)


CALLER = {**SEND, "b.c": USER + "void b(void)\n{\n    send(1);\n}\n"}


def _twins(kind, body, more=""):
    return f"{kind}int send(int n)\n{{\n{body}    return 0;\n}}\n{more}"


LONG_BODY = "    if (n > 64)\n        return -2;\n"
