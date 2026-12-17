"""Hardware abstraction. Subsystems only talk to a Driver, so the same logic
runs against the simulator or real devices (MQTT gateway included)."""
from __future__ import annotations

import math
import random
import threading
from abc import ABC, abstractmethod
from typing import Dict


class Driver(ABC):
    @abstractmethod
    def read(self, key: str) -> float: ...

    @abstractmethod
    def write(self, key: str, value: float) -> None: ...

    def advance(self, dt: float) -> None:  # simulator hook
        pass


class SimDriver(Driver):
    """Synthetic city: random-walk sensors, day/night light cycle, rush hour."""

    def __init__(self, seed: int | None = 1, start_hour: float = 18.0):
        self.rng = random.Random(seed)
        self.hour = start_hour
        self.state: Dict[str, float] = {}
        self.actuators: Dict[str, float] = {}

    def advance(self, dt: float) -> None:
        self.hour = (self.hour + dt / 3600.0) % 24

    def _walk(self, key, lo, hi, step, init=None):
        v = self.state.get(key, init if init is not None else (lo + hi) / 2)
        v = min(hi, max(lo, v + self.rng.uniform(-step, step)))
        self.state[key] = v
        return v

    def read(self, key: str) -> float:
        if key in self.actuators and key.endswith(("signal_ns", "signal_ew", "pump", "level")):
            return self.actuators[key]
        parts = key.split("/")
        kind, name = parts[0], parts[-1]
        if kind == "traffic":
            rush = 1.0 + 2.0 * max(0, math.cos((self.hour - 8.5) * math.pi / 5)) \
                + 2.0 * max(0, math.cos((self.hour - 17.5) * math.pi / 5))
            sig = self.actuators.get(key.replace("queue", "signal"), 0)
            v = self.state.get(key, 5.0)
            v += self.rng.uniform(0, 2.5) * rush / 2   # arrivals
            if sig == 2:
                v -= 4                                  # discharge on green
            v = min(60, max(0, v))
            self.state[key] = v
            return v
        if kind == "lighting":
            if name == "lux":
                daylight = max(0.0, math.sin((self.hour - 6) * math.pi / 12))
                return 20000 * daylight
            if name == "presence":
                return 1.0 if self.rng.random() < 0.3 else 0.0
            if name == "power":
                lvl = self.actuators.get(key.replace("power", "level"), 0)
                if "fault" in key or key in getattr(self, "broken", set()):
                    return 0.0
                return lvl * 0.7
        if kind == "waste":
            v = self.state.get(key, self.rng.uniform(10, 70))
            v = min(100, v + self.rng.uniform(0, 1.2))
            self.state[key] = v
            return v
        if kind == "air":
            return self._walk(key, 5, 220, 8, 25)
        if kind == "parking":
            return self._walk(key, 0, 1000, 6, 150)
        if kind == "water":
            if name == "level":
                v = self.state.get(key, 60.0)
                pump = self.actuators.get(key.replace("level", "pump"), 0)
                v = min(100, max(0, v + (1.5 if pump else 0) - self.rng.uniform(0.2, 0.9)))
                self.state[key] = v
                return v
            if name == "flow_in":
                return self._walk(key, 90, 110, 3, 100)
            if name == "flow_out":
                leak = 25 if getattr(self, "leaky", None) == parts[1] else 0
                return self.read(key.replace("flow_out", "flow_in")) * 0.98 - leak
        return self.actuators.get(key, 0.0)

    def write(self, key: str, value: float) -> None:
        self.actuators[key] = value


class MQTTDriver(Driver):
    """Real devices via an MQTT gateway. Needs `pip install paho-mqtt`.
    Sensors publish to  city/<key>  ; commands are published to city/<key>/set."""

    def __init__(self, host: str, port: int = 1883, prefix: str = "city"):
        import paho.mqtt.client as mqtt  # imported lazily: optional dependency
        self.prefix, self.values, self.lock = prefix, {}, threading.Lock()
        self.client = mqtt.Client()
        self.client.on_message = self._on_message
        self.client.connect(host, port)
        self.client.subscribe(f"{prefix}/#")
        self.client.loop_start()

    def _on_message(self, _c, _u, msg):
        if msg.topic.endswith("/set"):
            return
        try:
            with self.lock:
                self.values[msg.topic[len(self.prefix) + 1:]] = float(msg.payload)
        except ValueError:
            pass

    def read(self, key):
        with self.lock:
            if key not in self.values:
                raise KeyError(f"no data yet for {key}")
            return self.values[key]

    def write(self, key, value):
        self.client.publish(f"{self.prefix}/{key}/set", str(value), qos=1)
