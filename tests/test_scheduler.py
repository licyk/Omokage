from threading import Event

from omokage.core.jobs.scheduler import Scheduler
from omokage.core.settings.service import Configuration


def test_admission_priority_and_gpu_override(tmp_path):
    scheduler = Scheduler(Configuration(tmp_path / "state.db"))
    gate = Event()
    order = []

    def submit(key, work, priority=0):
        return scheduler.submit(key, "op", "model", {"cuda:0": 1}, priority, Event(), work)

    first = submit("busy", lambda: gate.wait(10))
    try:
        low = submit("low", lambda: order.append("low"))
        high = submit("high", lambda: order.append("high"), 5)
        forced = submit("override", lambda: order.append("override"))
        assert scheduler.active["override"].waiting == "cuda:0"
        scheduler.control("override", force=True)
        forced.result(timeout=5)
    finally:
        gate.set()
    for future in (first, low, high):
        future.result(timeout=5)
    assert order == ["override", "high", "low"]
