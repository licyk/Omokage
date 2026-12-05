"""Coalesce compatible single-image requests before they acquire an engine lease."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import closing
from contextvars import copy_context
from copy import copy
from dataclasses import dataclass, field
from queue import SimpleQueue
from threading import Condition, Event, Thread
from typing import TYPE_CHECKING

from PIL import Image

from omokage.core.i18n import current_locale

if TYPE_CHECKING:
    from omokage.core.inference.service import InspectService, Run


@dataclass
class Ticket:
    run: Run
    item: int
    image: Image.Image | None
    events: SimpleQueue[dict | Exception | None] = field(default_factory=SimpleQueue)


class GroupStop(Event):
    def __init__(self, tickets: list[Ticket]) -> None:
        super().__init__()
        self.tickets = tickets

    def is_set(self) -> bool:
        return all(ticket.run.stop.is_set() for ticket in self.tickets)


class Batcher:
    def __init__(self, service: InspectService) -> None:
        self.service = service
        self.pending: dict[tuple, list[Ticket]] = {}
        self.changed = Condition()

    def inspect(self, run: Run, item: int, image: Image.Image | None, limit: int) -> Iterator[dict]:
        key = (run.effective.model_dump_json(), run.effective._local_path, run.effective._remote, run.device, current_locale.get())
        ticket = Ticket(run, item, image)
        with self.changed:
            group = self.pending.setdefault(key, [])
            group.append(ticket)
            if len(group) == 1:
                Thread(target=copy_context().run, args=(self._execute, key, group), daemon=True).start()
            if len(group) >= limit:
                self.pending.pop(key, None)
                self.changed.notify_all()
        while True:
            message = ticket.events.get()
            if message is None:
                return
            if isinstance(message, Exception):
                raise message
            yield run.event(message["type"], **{k: v for k, v in message.items() if k not in ("type", "run_id", "seq")})

    def _execute(self, key: tuple, group: list[Ticket]) -> None:
        with self.changed:
            self.changed.wait_for(lambda: self.pending.get(key) is not group, timeout=self.service.config.value.batch_wait_ms / 1000)
            if self.pending.get(key) is group:
                del self.pending[key]
        try:
            merged = copy(group[0].run)
            merged.inputs = [ticket.run.inputs[ticket.item] for ticket in group]
            merged.effective = merged.effective.model_copy(update={"batch_size": len(group)})
            merged.recovery = list(merged.recovery)
            merged.stop = GroupStop(group)
            with closing(self.service.execute_batch(merged, list(range(len(group))), [t.image for t in group if t.image is not None])) as stream:
                for event in stream:
                    if "item_id" in event:
                        target = group[event["item_id"]]
                        if not target.run.stop.is_set():
                            target.events.put(
                                event | {"item_id": target.item, "micro_batch_size": len(group)} if event["type"] == "item.result" else event | {"item_id": target.item}
                            )
                    else:
                        for ticket in group:
                            ticket.events.put(event)
        except Exception as exc:
            for ticket in group:
                ticket.events.put(exc)
        finally:
            for ticket in group:
                ticket.events.put(None)
