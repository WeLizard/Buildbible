from datetime import datetime, timedelta, timezone

import pytest
from buildbible.storage import lock_manager
from buildbible.storage.db import DatabaseManager
from buildbible.storage.lock_manager import LockManager
from buildbible.core.exceptions import LockAcquisitionError


def test_lock_lease_and_expiration(tmp_path, monkeypatch):
    # The clock is the test's own: a lease of one real second ran out before the next call on a busy disk.
    clock = [datetime(2026, 1, 1, tzinfo=timezone.utc)]
    monkeypatch.setattr(lock_manager, "utc_now", lambda: clock[0])
    db_path = tmp_path / "locks.sqlite"
    db_mgr = DatabaseManager(db_path)
    lock_mgr = LockManager(db_mgr)

    # Actor 1 acquires 1-second lease
    acquired = lock_mgr.acquire_lock("resource:output_dir", "p1", "actor_1", lease_seconds=1)
    assert acquired is True

    # Actor 2 attempts to acquire same resource -> rejected
    with pytest.raises(LockAcquisitionError):
        lock_mgr.acquire_lock("resource:output_dir", "p2", "actor_2", lease_seconds=5)

    # Same actor renews lease
    renewed = lock_mgr.acquire_lock("resource:output_dir", "p1", "actor_1", lease_seconds=1)
    assert renewed is True

    # Explicit release
    released = lock_mgr.release_lock("resource:output_dir", "actor_1")
    assert released is True

    # Now Actor 2 can acquire
    acquired_2 = lock_mgr.acquire_lock("resource:output_dir", "p2", "actor_2", lease_seconds=5)
    assert acquired_2 is True

    # A lease holds to its last moment and is free to anybody after it
    clock[0] += timedelta(seconds=4)
    with pytest.raises(LockAcquisitionError):
        lock_mgr.acquire_lock("resource:output_dir", "p1", "actor_1", lease_seconds=5)
    clock[0] += timedelta(seconds=1)
    assert lock_mgr.acquire_lock("resource:output_dir", "p1", "actor_1", lease_seconds=5) is True
