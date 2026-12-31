"""Direct queue edits and journal/snapshot ordering."""
import threading
import time
from contextlib import contextmanager

import pytest
from buildbible.onboarding import changes, route
from test_manual_work import _connected


def test_older_poll_cannot_reverse_newer_snapshot(tmp_path, monkeypatch):
    _, _, product, companion, _, _ = _connected(tmp_path, git=False)
    changes.detect_queue_changes(companion)
    original_lock = changes._journal_lock
    injected = []

    @contextmanager
    def interleaved_lock(root, *args, **kwargs):
        if not injected:
            injected.append(True)
            # A second poll wins the lock after a manual edit. The first call
            # must not subsequently publish pre-lock observations as new state.
            (product / "TASKS.md").write_text("- [ ] **T1 original.**\n- [ ] **T2 added.**\n", encoding="utf-8")
            changes.detect_queue_changes(companion)
        with original_lock(root, *args, **kwargs):
            yield

    monkeypatch.setattr(changes, "_journal_lock", interleaved_lock)
    changes.detect_queue_changes(companion)
    journal = changes.read_events(companion)
    assert [e["kind"] for e in journal if e.get("target") == "T2"] == ["queue_added"]
    snap = changes._read_json(companion / "events" / "queue_snapshot.json", {})
    assert "T2" in snap["items"]
    assert changes.detect_queue_changes(companion) == []


def test_who_holds_the_journal_reads_it_at_once_and_the_others_wait(tmp_path):
    """The bin holds the journal while it asks what its files are; the answer reads the route from the same journal. It waited for
    itself: fifteen seconds and no route on Windows, for ever on Linux."""
    _, _, _, companion, _, _ = _connected(tmp_path, git=False)
    changes._record(companion, "owner", "note", None, "something to read")
    refused = []

    def another():
        try:
            with changes._journal_lock(companion, timeout=.2):
                refused.append(False)
        except TimeoutError:
            refused.append(True)

    with changes._journal_lock(companion):
        began = time.monotonic()
        assert route.route_state(companion)["track_ids"] == route.route_state(companion / ".." / companion.name)["track_ids"]
        assert time.monotonic() - began < 5
        other = threading.Thread(target=another)   # what was entered twice is still held until the first one leaves
        if changes.sys.platform == "win32":
            other.start()
            other.join()
            assert refused == [True]
    with pytest.raises(RuntimeError):   # an error inside lets go of it as well
        with changes._journal_lock(companion):
            raise RuntimeError
    refused.clear()
    another()
    assert refused == [False]


def test_a_file_being_replaced_is_read_not_taken_for_a_missing_one(tmp_path):
    """Windows refuses a reader for the moment of a replacement. The answer «there is no such file» made a whole build look damaged."""
    path, stop, wrong = tmp_path / "t-1.json", threading.Event(), []
    changes._write_json(path, {"n": 0})

    def read():
        while not stop.is_set():
            if changes._read_json(path, None) is None:
                wrong.append(1)
            time.sleep(.001)

    readers = [threading.Thread(target=read) for _ in range(3)]
    for one in readers:
        one.start()
    try:
        for n in range(300):
            changes._write_json(path, {"n": n})
    finally:
        stop.set()
        for one in readers:
            one.join()
    assert not wrong and changes._read_json(path, None) == {"n": 299}
    assert changes._read_json(tmp_path / "nowhere.json", {}) == {} and changes._read_json(tmp_path, {}) == {}
