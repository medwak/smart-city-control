"""Orchestrator: owns subsystems, runs the control loop, handles emergencies."""
from __future__ import annotations

import threading
import time
from typing import Dict, Optional

from .drivers import Driver, SimDriver
from .events import EventBus
from .subsystems import (AirQuality, Bin, Parking, StreetLighting, Subsystem,
                         TrafficControl, WasteManagement, WaterNetwork)


class CityController:
    def __init__(self, driver: Driver, bus: Optional[EventBus] = None):
        self.driver, self.bus = driver, bus or EventBus()
        self.subsystems: Dict[str, Subsystem] = {}
        self.lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.ticks = 0

    def add(self, s: Subsystem) -> None:
        self.subsystems[s.name] = s

    def tick(self, dt: float = 1.0) -> None:
        with self.lock:
            self.driver.advance(dt)
            for s in self.subsystems.values():
                try:
                    s.tick(dt)
                except Exception as e:  # one failing subsystem must not stop the city
                    self.bus.raise_alert(f"fault:{s.name}", "critical", s.name, f"subsystem error: {e}")
                else:
                    self.bus.clear_alert(f"fault:{s.name}")
            self.ticks += 1

    # emergency vehicle: clear a corridor of intersections
    def emergency(self, intersections: Dict[str, str]) -> None:
        with self.lock:
            for iid, direction in intersections.items():
                self.subsystems["traffic"].set_preempt(iid, direction)

    def clear_emergency(self) -> None:
        with self.lock:
            t = self.subsystems["traffic"]
            for iid in t.nodes:
                t.set_preempt(iid, None)

    def snapshot(self) -> dict:
        with self.lock:
            return {"ticks": self.ticks,
                    "subsystems": {n: s.status() for n, s in self.subsystems.items()},
                    "alerts": [vars(a) for a in self.bus.active_alerts()]}

    def start(self, interval: float = 1.0, sim_dt: float = 1.0) -> None:
        def loop():
            while not self._stop.is_set():
                self.tick(sim_dt)
                self._stop.wait(interval)
        self._thread = threading.Thread(target=loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread: self._thread.join(timeout=3)


def build_demo_city(driver: Optional[Driver] = None) -> CityController:
    c = CityController(driver or SimDriver())
    d, b = c.driver, c.bus
    c.add(TrafficControl(d, b, ["I1", "I2", "I3"]))
    c.add(StreetLighting(d, b, ["CBD", "Westlands", "Eastlands"]))
    c.add(WasteManagement(d, b, [Bin("B1", 2, 3), Bin("B2", 5, 1), Bin("B3", -4, 6), Bin("B4", 8, 8)]))
    c.add(AirQuality(d, b, ["A1", "A2"]))
    c.add(Parking(d, b, {"P1": 300, "P2": 500, "P3": 200}))
    c.add(WaterNetwork(d, b, ["north", "south"]))
    return c
