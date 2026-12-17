"""Event bus and de-duplicated alert manager."""
from __future__ import annotations

import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Callable, Deque, Dict, List


@dataclass
class Alert:
    key: str
    severity: str  # info | warning | critical
    subsystem: str
    message: str
    ts: float = field(default_factory=time.time)
    active: bool = True


class EventBus:
    def __init__(self, history: int = 500):
        self._subs: Dict[str, List[Callable]] = defaultdict(list)
        self._active: Dict[str, Alert] = {}
        self.history: Deque[Alert] = deque(maxlen=history)

    def subscribe(self, topic: str, fn: Callable) -> None:
        self._subs[topic].append(fn)

    def publish(self, topic: str, payload=None) -> None:
        for fn in self._subs[topic] + self._subs["*"]:
            fn(topic, payload)

    def raise_alert(self, key, severity, subsystem, message) -> None:
        """Raise once; repeated calls while active are ignored."""
        if key in self._active:
            return
        a = Alert(key, severity, subsystem, message)
        self._active[key] = a
        self.history.append(a)
        self.publish("alert", a)

    def clear_alert(self, key) -> None:
        a = self._active.pop(key, None)
        if a:
            a.active = False
            self.publish("alert_cleared", a)

    def active_alerts(self) -> List[Alert]:
        return list(self._active.values())
