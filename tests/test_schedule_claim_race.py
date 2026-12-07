"""claim_due_events() must hand each due reminder to exactly one caller, even under concurrency."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

from lucca.sandbox import schedule_tool as st

DUE_ISO = "2026-01-01T00:00:00+00:00"
NOW = 1_900_000_000.0  # long after DUE_ISO


def _schedule(db: Path, n: int) -> set[str]:
    return {st.schedule_event(f"r{i}", DUE_ISO, f"m{i}", db_path=db) for i in range(n)}


def test_concurrent_callers_never_claim_the_same_reminder(tmp_path: Path) -> None:
    db = tmp_path / "sched.sqlite"
    expected = _schedule(db, 40)
    callers = 8
    barrier = threading.Barrier(callers)
    results: list[list[str]] = [[] for _ in range(callers)]
    errors: list[BaseException] = []

    def worker(slot: int) -> None:
        try:
            barrier.wait()
            got = st.claim_due_events(now=NOW, db_path=db)
            results[slot] = [e.event_id for e in got]
        except BaseException as exc:  # noqa: BLE001 - surfaced below
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(callers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not errors
    flat = [eid for r in results for eid in r]
    assert len(flat) == len(set(flat)), "a reminder was returned to more than one caller"
    assert set(flat) == expected, "every due reminder must be claimed by someone"
    assert st.list_scheduled_events(status="PENDING", db_path=db) == []


def test_a_caller_that_loses_the_update_does_not_return_the_event(tmp_path: Path) -> None:
    """Two connections read the same pending row; only the one whose update lands may return it."""
    db = tmp_path / "sched.sqlite"
    (event_id,) = _schedule(db, 1)
    first = sqlite3.connect(str(db), timeout=10.0)
    second = sqlite3.connect(str(db), timeout=10.0)
    first.row_factory = second.row_factory = sqlite3.Row
    try:
        got_first = st.claim_due_events(now=NOW, conn=first)
        first.commit()
        got_second = st.claim_due_events(now=NOW, conn=second)
        second.commit()
    finally:
        first.close()
        second.close()
    assert [e.event_id for e in got_first] == [event_id]
    assert got_second == []


def test_claim_leaves_nothing_before_due_time(tmp_path: Path) -> None:
    db = tmp_path / "sched.sqlite"
    _schedule(db, 3)
    assert st.claim_due_events(now=1.0, db_path=db) == []
    assert len(st.list_scheduled_events(status="PENDING", db_path=db)) == 3
