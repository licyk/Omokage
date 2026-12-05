from collections import deque
from collections.abc import Callable
from threading import Condition

from omokage.core.events import Event


class Events:
    def __init__(self) -> None:
        self.changed = Condition()
        self.recent: deque[dict] = deque(maxlen=256)
        self.sequence = 0
        self.notify: Callable[[], None] | None = None

    def publish(self, event: Event) -> None:
        """Ring ``event`` with its sequence id, and wake whoever streams the ring."""
        with self.changed:
            self.sequence += 1
            self.recent.append({"id": self.sequence, **event.wire()})
            self.changed.notify_all()
            if self.notify:
                self.notify()

    def after(self, cursor: int) -> list[dict]:
        with self.changed:
            self.changed.wait_for(lambda: self.sequence > cursor, timeout=5)
            return [row for row in self.recent if row["id"] > cursor]
