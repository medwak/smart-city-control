"""City subsystems. Each exposes tick(dt) and status()."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .drivers import Driver
from .events import EventBus

RED, YELLOW, GREEN = 0, 1, 2


class Subsystem:
    name = "base"

    def __init__(self, driver: Driver, bus: EventBus):
        self.driver, self.bus = driver, bus

    def tick(self, dt: float) -> None: ...
    def status(self) -> dict: ...


# ---------------------------------------------------------------- traffic
@dataclass
class Intersection:
    id: str
    phase: str = "NS"          # direction currently served
    state: int = GREEN         # GREEN or YELLOW for `phase`
    elapsed: float = 0.0
    preempt: Optional[str] = None   # "NS"/"EW" while an emergency vehicle is approaching


class TrafficControl(Subsystem):
    name = "traffic"
    MIN_GREEN, MAX_GREEN, YELLOW_T, SWITCH_MARGIN = 10.0, 60.0, 3.0, 5

    def __init__(self, driver, bus, intersection_ids: List[str]):
        super().__init__(driver, bus)
        self.nodes: Dict[str, Intersection] = {i: Intersection(i) for i in intersection_ids}

    def set_preempt(self, iid: str, direction: Optional[str]) -> None:
        if direction not in (None, "NS", "EW"):
            raise ValueError("direction must be NS, EW or None")
        self.nodes[iid].preempt = direction

    @staticmethod
    def _other(d): return "EW" if d == "NS" else "NS"

    def tick(self, dt: float) -> None:
        for n in self.nodes.values():
            n.elapsed += dt
            q = {d: self.driver.read(f"traffic/{n.id}/queue_{d.lower()}") for d in ("NS", "EW")}
            if n.state == YELLOW:
                if n.elapsed >= self.YELLOW_T:
                    n.phase, n.state, n.elapsed = self._other(n.phase), GREEN, 0.0
            else:
                want_switch = False
                if n.preempt:
                    want_switch = n.phase != n.preempt          # hold green if already ours
                elif n.elapsed >= self.MAX_GREEN:
                    want_switch = q[self._other(n.phase)] > 0
                elif n.elapsed >= self.MIN_GREEN:
                    cur, opp = q[n.phase], q[self._other(n.phase)]
                    want_switch = cur == 0 and opp > 0 or opp > cur + self.SWITCH_MARGIN
                if want_switch:
                    n.state, n.elapsed = YELLOW, 0.0
            self._output(n)
            if n.preempt:
                self.bus.raise_alert(f"preempt:{n.id}", "critical", self.name,
                                     f"Emergency preemption active at {n.id} ({n.preempt})")
            else:
                self.bus.clear_alert(f"preempt:{n.id}")

    def _output(self, n: Intersection) -> None:
        mine = {"NS": f"traffic/{n.id}/signal_ns", "EW": f"traffic/{n.id}/signal_ew"}
        self.driver.write(mine[n.phase], n.state)
        self.driver.write(mine[self._other(n.phase)], RED)   # conflicting flow always red

    def status(self) -> dict:
        return {i: {"phase": n.phase, "state": ["RED", "YELLOW", "GREEN"][n.state],
                    "elapsed": round(n.elapsed, 1), "preempt": n.preempt}
                for i, n in self.nodes.items()}


# ---------------------------------------------------------------- lighting
class StreetLighting(Subsystem):
    name = "lighting"
    LUX_ON, LUX_OFF = 40.0, 60.0   # hysteresis so lamps don't flicker at dusk

    def __init__(self, driver, bus, zones: List[str]):
        super().__init__(driver, bus)
        self.zones = {z: {"on": False, "level": 0} for z in zones}
        self._fault_ticks: Dict[str, int] = {z: 0 for z in zones}

    def tick(self, dt: float) -> None:
        for z, s in self.zones.items():
            lux = self.driver.read(f"lighting/{z}/lux")
            if lux < self.LUX_ON: s["on"] = True
            elif lux > self.LUX_OFF: s["on"] = False
            presence = self.driver.read(f"lighting/{z}/presence") > 0.5
            s["level"] = 0 if not s["on"] else (100 if presence else 40)
            self.driver.write(f"lighting/{z}/level", s["level"])
            power = self.driver.read(f"lighting/{z}/power")
            self._fault_ticks[z] = self._fault_ticks[z] + 1 if s["level"] > 0 and power <= 0 else 0
            key = f"lamp_fault:{z}"
            if self._fault_ticks[z] >= 3:
                self.bus.raise_alert(key, "warning", self.name, f"Lamp fault in zone {z}: no power draw")
            elif self._fault_ticks[z] == 0:
                self.bus.clear_alert(key)

    def status(self): return self.zones


# ---------------------------------------------------------------- waste
@dataclass
class Bin:
    id: str
    x: float
    y: float
    fill: float = 0.0


class WasteManagement(Subsystem):
    name = "waste"
    THRESHOLD = 80.0

    def __init__(self, driver, bus, bins: List[Bin], depot: Tuple[float, float] = (0, 0)):
        super().__init__(driver, bus)
        self.bins, self.depot = {b.id: b for b in bins}, depot

    def tick(self, dt: float) -> None:
        for b in self.bins.values():
            b.fill = self.driver.read(f"waste/{b.id}/fill")
            key = f"bin_full:{b.id}"
            if b.fill >= self.THRESHOLD:
                self.bus.raise_alert(key, "info", self.name, f"Bin {b.id} at {b.fill:.0f}%")
            else:
                self.bus.clear_alert(key)

    def route(self) -> List[str]:
        """Nearest-neighbour collection route over bins needing pickup, fullest-first tie-break."""
        todo = [b for b in self.bins.values() if b.fill >= self.THRESHOLD]
        pos, order = self.depot, []
        while todo:
            nxt = min(todo, key=lambda b: (math.dist(pos, (b.x, b.y)), -b.fill))
            order.append(nxt.id); pos = (nxt.x, nxt.y); todo.remove(nxt)
        return order

    def status(self):
        return {"fill": {i: round(b.fill, 1) for i, b in self.bins.items()}, "route": self.route()}


# ---------------------------------------------------------------- air quality
class AirQuality(Subsystem):
    name = "air"
    # US EPA PM2.5 (24h) breakpoints: (c_lo, c_hi, aqi_lo, aqi_hi, category)
    BP = [(0, 12.0, 0, 50, "Good"), (12.1, 35.4, 51, 100, "Moderate"),
          (35.5, 55.4, 101, 150, "Unhealthy for sensitive groups"),
          (55.5, 150.4, 151, 200, "Unhealthy"), (150.5, 250.4, 201, 300, "Very unhealthy"),
          (250.5, 500.4, 301, 500, "Hazardous")]

    def __init__(self, driver, bus, stations: List[str]):
        super().__init__(driver, bus)
        self.stations = {s: {"pm25": 0.0, "aqi": 0, "category": "Good"} for s in stations}

    @classmethod
    def aqi(cls, pm25: float) -> Tuple[int, str]:
        pm25 = round(max(0.0, pm25), 1)
        for lo, hi, alo, ahi, cat in cls.BP:
            if pm25 <= hi:
                return round((ahi - alo) / (hi - lo) * (pm25 - lo) + alo) if pm25 >= lo else alo, cat
        return 500, "Hazardous"

    def tick(self, dt: float) -> None:
        for s, d in self.stations.items():
            d["pm25"] = self.driver.read(f"air/{s}/pm25")
            d["aqi"], d["category"] = self.aqi(d["pm25"])
            key = f"air:{s}"
            if d["aqi"] > 150:
                self.bus.raise_alert(key, "critical" if d["aqi"] > 200 else "warning", self.name,
                                     f"{s}: AQI {d['aqi']} ({d['category']}) - advise restrictions")
            else:
                self.bus.clear_alert(key)

    def status(self): return self.stations


# ---------------------------------------------------------------- parking
class Parking(Subsystem):
    name = "parking"

    def __init__(self, driver, bus, lots: Dict[str, int]):
        super().__init__(driver, bus)
        self.cap, self.occ = lots, {l: 0 for l in lots}

    def tick(self, dt: float) -> None:
        for l, cap in self.cap.items():
            self.occ[l] = int(min(cap, max(0, self.driver.read(f"parking/{l}/occupied"))))
            key = f"lot_full:{l}"
            if self.occ[l] >= cap * 0.95:
                self.bus.raise_alert(key, "info", self.name, f"Lot {l} nearly full")
            else:
                self.bus.clear_alert(key)

    def best_lot(self) -> Optional[str]:
        free = {l: c - self.occ[l] for l, c in self.cap.items() if c - self.occ[l] > 0}
        return max(free, key=free.get) if free else None

    def status(self):
        return {"free": {l: self.cap[l] - self.occ[l] for l in self.cap}, "suggest": self.best_lot()}


# ---------------------------------------------------------------- water
class WaterNetwork(Subsystem):
    name = "water"
    PUMP_ON, PUMP_OFF, LEAK_RATIO, LEAK_TICKS = 30.0, 90.0, 0.15, 3

    def __init__(self, driver, bus, districts: List[str]):
        super().__init__(driver, bus)
        self.d = {x: {"level": 0.0, "pump": False, "loss_pct": 0.0} for x in districts}
        self._leak: Dict[str, int] = {x: 0 for x in districts}

    def tick(self, dt: float) -> None:
        for x, s in self.d.items():
            s["level"] = self.driver.read(f"water/{x}/level")
            if s["level"] < self.PUMP_ON: s["pump"] = True       # hysteresis band
            elif s["level"] > self.PUMP_OFF: s["pump"] = False
            self.driver.write(f"water/{x}/pump", 1.0 if s["pump"] else 0.0)
            fin, fout = self.driver.read(f"water/{x}/flow_in"), self.driver.read(f"water/{x}/flow_out")
            s["loss_pct"] = round(100 * (fin - fout) / fin, 1) if fin > 0 else 0.0
            self._leak[x] = self._leak[x] + 1 if fin > 0 and (fin - fout) / fin > self.LEAK_RATIO else 0
            key = f"leak:{x}"
            if self._leak[x] >= self.LEAK_TICKS:
                self.bus.raise_alert(key, "critical", self.name, f"Possible leak in {x}: {s['loss_pct']}% loss")
            elif self._leak[x] == 0:
                self.bus.clear_alert(key)
            if s["level"] < 10:
                self.bus.raise_alert(f"low_water:{x}", "critical", self.name, f"{x} reservoir critically low")
            else:
                self.bus.clear_alert(f"low_water:{x}")

    def status(self): return self.d
