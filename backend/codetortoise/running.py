"""Whether a piece of work on a review is under way, in this process or another: its guided read, of which two would pay for the
same answers twice (spec 2026-12-24-guided-read §7), or its run, which a server that starts beside it must not take for lost."""
from __future__ import annotations

import fcntl
import os
from collections.abc import Iterator
from contextlib import contextmanager

from codetortoise.store import Store


@contextmanager
def alone(store: Store, rid: int, what: str = "read") -> Iterator[bool]:
    """Whether no other work of this kind on the review is under way, by this process or another; if so, none can start until
    this ends. It is a lock on a file beside the database, which the system lets go of when its process ends, however that
    ends."""
    path = store.path.with_name(f"{store.path.name}.{what}-{rid}.lock")
    while True:
        f = open(path, "a")
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            f.close()
            yield False
            return
        except BaseException:
            f.close()
            raise
        if _same(f.fileno(), path):
            break
        f.close()                                          # the one before removed it just now: this lock keeps nobody out
    try:
        yield True
    finally:
        os.unlink(path)
        f.close()


def _same(fd: int, path: os.PathLike) -> bool:
    try:
        return os.path.samestat(os.fstat(fd), os.stat(path))
    except FileNotFoundError:
        return False
