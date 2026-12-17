import unittest

from smart_city import build_demo_city
from smart_city.drivers import SimDriver
from smart_city.subsystems import AirQuality, GREEN, RED, YELLOW


class T(unittest.TestCase):
    def test_aqi(self):
        self.assertEqual(AirQuality.aqi(0)[0], 0)
        self.assertEqual(AirQuality.aqi(35.4)[0], 100)
        self.assertEqual(AirQuality.aqi(500)[1], "Hazardous")
        self.assertEqual(AirQuality.aqi(9999)[0], 500)

    def test_never_conflicting_greens(self):
        c = build_demo_city(SimDriver(seed=3))
        for _ in range(600):
            c.tick(1.0)
            for i in ("I1", "I2", "I3"):
                a, b = c.driver.actuators[f"traffic/{i}/signal_ns"], c.driver.actuators[f"traffic/{i}/signal_ew"]
                self.assertFalse(a != RED and b != RED, f"conflict at {i}")

    def test_emergency_preemption(self):
        c = build_demo_city(SimDriver(seed=5))
        c.emergency({"I1": "EW"})
        for _ in range(40):
            c.tick(1.0)
        n = c.subsystems["traffic"].nodes["I1"]
        self.assertEqual((n.phase, n.state), ("EW", GREEN))
        self.assertTrue(any(a.key == "preempt:I1" for a in c.bus.active_alerts()))
        c.clear_emergency(); c.tick(1.0)
        self.assertFalse(any(a.key == "preempt:I1" for a in c.bus.active_alerts()))

    def test_lights_on_at_night_off_by_day(self):
        c = build_demo_city(SimDriver(seed=1, start_hour=23))
        c.tick(1.0)
        self.assertTrue(all(z["on"] for z in c.subsystems["lighting"].zones.values()))
        c = build_demo_city(SimDriver(seed=1, start_hour=12))
        c.tick(1.0)
        self.assertFalse(any(z["on"] for z in c.subsystems["lighting"].zones.values()))

    def test_lamp_fault_detected(self):
        d = SimDriver(seed=1, start_hour=23); d.broken = {"lighting/CBD/power"}
        c = build_demo_city(d)
        for _ in range(5): c.tick(1.0)
        self.assertTrue(any(a.key == "lamp_fault:CBD" for a in c.bus.active_alerts()))

    def test_leak_detected(self):
        d = SimDriver(seed=1); d.leaky = "north"
        c = build_demo_city(d)
        for _ in range(5): c.tick(1.0)
        self.assertTrue(any(a.key == "leak:north" for a in c.bus.active_alerts()))
        self.assertFalse(any(a.key == "leak:south" for a in c.bus.active_alerts()))

    def test_waste_route_covers_full_bins(self):
        c = build_demo_city(SimDriver(seed=2))
        for _ in range(60): c.tick(1.0)
        w = c.subsystems["waste"]
        self.assertEqual(set(w.route()), {i for i, b in w.bins.items() if b.fill >= 80})

    def test_subsystem_failure_isolated(self):
        c = build_demo_city(SimDriver())
        c.subsystems["air"].tick = lambda dt: 1 / 0
        c.tick(1.0)
        self.assertTrue(any(a.key == "fault:air" for a in c.bus.active_alerts()))
        self.assertEqual(c.ticks, 1)


if __name__ == "__main__":
    unittest.main()
