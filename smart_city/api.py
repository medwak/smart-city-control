"""Tiny JSON HTTP API (stdlib only)."""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .controller import CityController


def make_server(city: CityController, host="127.0.0.1", port=8080) -> ThreadingHTTPServer:
    class H(BaseHTTPRequestHandler):
        def _send(self, code, obj):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/status":
                self._send(200, city.snapshot())
            elif self.path == "/alerts":
                self._send(200, city.snapshot()["alerts"])
            elif self.path == "/waste/route":
                self._send(200, {"route": city.subsystems["waste"].route()})
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self):
            try:
                n = int(self.headers.get("Content-Length", 0))
                data = json.loads(self.rfile.read(n) or b"{}")
                if self.path == "/emergency":      # {"I1": "NS", "I2": "NS"}
                    city.emergency(data)
                    self._send(200, {"ok": True})
                elif self.path == "/emergency/clear":
                    city.clear_emergency()
                    self._send(200, {"ok": True})
                else:
                    self._send(404, {"error": "not found"})
            except (ValueError, KeyError) as e:
                self._send(400, {"error": str(e)})

        def log_message(self, *a): pass

    return ThreadingHTTPServer((host, port), H)
