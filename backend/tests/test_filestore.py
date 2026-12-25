"""Where a review's changed files live: the list without text, each file's change on its own (owner report
2026-10-23: opening a review sent every changed file's text)."""
from helpers import make_services

from codetortoise import filestore
from codetortoise.pipeline import run_review
from codetortoise.store import Store
from codetortoise.vcs.model import ChangeSet, ClMeta, FileChange, PerClText


def _cs(*depots: str) -> ChangeSet:
    return ChangeSet(cls=[ClMeta(cl=1, status="pending")],
                     files=[FileChange(depot=d, local=d.replace("//d", "/w"), action="edit", before="a", after="b",
                                       base_rev="#3", per_cl=[PerClText(cl=1, before="a", after="b")]) for d in depots])


def test_the_list_names_each_changed_file_and_its_cls_and_the_file_holds_its_text(tmp_path):
    st = Store(tmp_path / "t.db")
    filestore.save(st, 1, _cs("//d/a.c", "//d/b.c"))
    assert filestore.listing(st, 1) == [
        {"depot": "//d/a.c", "local": "/w/a.c", "action": "edit", "base_rev": "#3", "cls": [1],
         "per_cl": [{"cl": 1, "add": 1, "rem": 1}]},
        {"depot": "//d/b.c", "local": "/w/b.c", "action": "edit", "base_rev": "#3", "cls": [1],
         "per_cl": [{"cl": 1, "add": 1, "rem": 1}]}]
    assert filestore.one(st, 1, "//d/a.c") == _cs("//d/a.c").files[0].model_dump()
    assert filestore.one(st, 1, "//d/c.c") is None
    assert st.get_blob(1, "changeset") == _cs("//d/a.c", "//d/b.c").model_dump()          # the whole change, as before


def test_a_rerun_with_fewer_files_leaves_no_stale_file(tmp_path):
    st = Store(tmp_path / "t.db")
    filestore.save(st, 1, _cs("//d/a.c", "//d/b.c"))
    filestore.save(st, 1, _cs("//d/a.c"))
    assert [f["depot"] for f in filestore.listing(st, 1)] == ["//d/a.c"]
    assert filestore.one(st, 1, "//d/b.c") is None


def test_a_review_stored_with_only_its_change_set_is_split_once_on_first_use(tmp_path):
    st = Store(tmp_path / "t.db")
    st.put_blob(1, "changeset", _cs("//d/a.c", "//d/b.c"))                   # as an older version stored the review
    assert filestore.one(st, 1, "//d/b.c")["after"] == "b"
    assert st.blob_keys(1, filestore.FILE) == [filestore.FILE + "//d/a.c", filestore.FILE + "//d/b.c"]
    assert [f["depot"] for f in filestore.listing(st, 1)] == ["//d/a.c", "//d/b.c"]
    assert filestore.listing(st, 2) == [] and filestore.one(st, 2, "//d/a.c") is None   # no change set: nothing to split


def test_a_split_keeps_a_list_stored_meanwhile(tmp_path):
    st = Store(tmp_path / "t.db")
    st.put_blob(1, "changeset", _cs("//d/old.c"))                            # read by a first use…
    filestore.save(st, 1, _cs("//d/new.c"))                                    # …while a re-run stores its files
    st.put_blob(1, "changeset", _cs("//d/old.c"))
    assert [f["depot"] for f in filestore.split(st, 1)] == ["//d/new.c"]
    assert filestore.one(st, 1, "//d/old.c") is None


def test_the_list_counts_each_cls_lines(fx, tmp_path):
    svc = make_services(fx, tmp_path)
    rid = svc.store.create_review("t", "owner", [101, 102])
    run_review(rid, svc, mode="changes")
    uart = next(f for f in filestore.listing(svc.store, rid) if f["depot"].endswith("driver/uart.c"))
    assert uart["per_cl"] == [{"cl": 101, "add": 9, "rem": 1}]


def _file(name: str, action: str, *steps: tuple[int, str, str]) -> FileChange:
    return FileChange(depot=f"//d/{name}", local=f"/w/{name}", action=action, before=steps[0][1], after=steps[-1][2],
                      per_cl=[PerClText(cl=cl, before=b, after=a) for cl, b, a in steps])


def test_an_added_file_counts_its_lines_as_added_a_deleted_one_as_removed_and_each_cl_its_own(tmp_path):
    st = Store(tmp_path / "t.db")
    filestore.save(st, 1, ChangeSet(cls=[ClMeta(cl=n, status="pending") for n in (1, 2)], files=[
        _file("new.c", "add", (1, "", "a\nb\nc\n")), _file("gone.c", "delete", (2, "a\nb\n", "")),
        _file("both.c", "edit", (1, "a\nb\n", "a\nx\ny\n"), (2, "a\nx\ny\n", "a\ny\n"))]))
    assert {f["depot"]: f["per_cl"] for f in filestore.listing(st, 1)} == {
        "//d/new.c": [{"cl": 1, "add": 3, "rem": 0}], "//d/gone.c": [{"cl": 2, "add": 0, "rem": 2}],
        "//d/both.c": [{"cl": 1, "add": 2, "rem": 1}, {"cl": 2, "add": 0, "rem": 1}]}


def test_a_list_stored_before_the_counts_is_served_as_it_is(tmp_path):
    st = Store(tmp_path / "t.db")
    filestore.save(st, 1, _cs("//d/a.c"))
    old = [{k: v for k, v in f.items() if k != "per_cl"} for f in filestore.listing(st, 1)]
    st.put_blob(1, filestore.LISTING, old)
    assert filestore.listing(st, 1) == old
