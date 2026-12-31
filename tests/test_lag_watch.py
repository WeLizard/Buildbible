"""The Studio writes down what held it up, and says nothing when nothing did."""
from __future__ import annotations

import asyncio
import re
import time

from buildbible.server.lag_watch import LagWatch


def _hold_everything(seconds):
    time.sleep(seconds)


def test_what_held_the_studio_is_named(tmp_path):
    watch = LagWatch(tmp_path / "logs" / "slow.log", late=0.4, every=0.02)

    async def studio(hold):
        await watch.start()
        await asyncio.sleep(0.2)
        assert not watch.log.exists(), "it answers in time: nothing is written"
        if hold:
            _hold_everything(0.8)
            end = time.monotonic() + 20
            while not watch.log.exists() and time.monotonic() < end:    # the watch writes from its own thread
                await asyncio.sleep(0.05)
    asyncio.run(studio(True))
    watch.stop()
    said = watch.log.read_text(encoding="utf-8")
    assert "_hold_everything" in said and re.search(r" late \d+\.\d s", said) and "busy" in said


def test_a_long_log_makes_room(tmp_path, monkeypatch):
    from buildbible.server import lag_watch
    monkeypatch.setattr(lag_watch, "LOG_LIMIT", 10)
    watch = LagWatch(tmp_path / "slow.log")
    for word in ("first, long enough", "second, long enough", "third"):
        watch._write(word)
    assert watch.log.read_text(encoding="utf-8") == "third" and (tmp_path / "slow.old.log").read_text(encoding="utf-8") == "second, long enough"
