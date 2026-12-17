# Smart City Control System

Python (stdlib only) control system with a simulator and a hardware driver layer.

Subsystems: adaptive traffic signals with emergency preemption, street lighting (day/night, presence dimming, lamp-fault detection), waste bins with collection routing, air quality (EPA AQI), parking, and water network (pump hysteresis, leak detection).

    python main.py --ticks 120                 # headless simulation
    python main.py --serve --port 8080         # live simulation + JSON API
    python main.py --serve --mqtt broker.host  # real devices (pip install paho-mqtt)
    python -m unittest discover -s tests -t .  # tests

API: GET /status, /alerts, /waste/route; POST /emergency {"I1":"NS"}, POST /emergency/clear

Real hardware: implement `Driver.read(key)` / `Driver.write(key, value)` in `smart_city/drivers.py`.
Keys look like `traffic/I1/queue_ns`, `lighting/CBD/lux`, `water/north/flow_in`.
