"""Run the smart city. Examples:
    python main.py --ticks 120            # headless simulation, prints a summary
    python main.py --serve --port 8080    # live sim + HTTP API
    python main.py --serve --mqtt broker.local   # real devices via MQTT
"""
import argparse
import json
import time

from smart_city import build_demo_city
from smart_city.api import make_server
from smart_city.drivers import MQTTDriver, SimDriver


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--ticks", type=int, default=60)
    p.add_argument("--serve", action="store_true")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--mqtt", help="MQTT broker host (omit for simulator)")
    a = p.parse_args()

    city = build_demo_city(MQTTDriver(a.mqtt) if a.mqtt else SimDriver())
    if a.serve:
        city.start(interval=1.0, sim_dt=5.0 if not a.mqtt else 1.0)
        srv = make_server(city, port=a.port)
        print(f"API on http://127.0.0.1:{a.port}/status  (Ctrl-C to stop)")
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            city.stop()
    else:
        for _ in range(a.ticks):
            city.tick(1.0)
        print(json.dumps(city.snapshot(), indent=2, default=str))


if __name__ == "__main__":
    main()
