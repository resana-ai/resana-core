"""Private, fixed-target readiness metrics. No public listener or dynamic target input."""

import json
import os
import shutil
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

# Operators select deployed products only. Never use unchecked environment text as a host.
PORTS = {
    "kadr": 8000,
    "niroo": 8000,
    "fori": 8000,
    "ahanroba": 8000,
    "moaref": 8000,
    "pazira": 8000,
    "vaght": 8000,
    "tavan": 8000,
    "sohbat": 8000,
    "tik": 8000,
    "shafaf": 8000,
    "jaryan": 8000,
    "vitrin": 9320,
    "separ": 8000,
    "jooya": 9340,
    "masir": 8000,
    "tajrobe": 8000,
}
PRODUCTS = os.environ.get(
    "RESANA_PROBE_PRODUCTS",
    "kadr fori niroo ahanroba moaref pazira vaght tavan sohbat tik shafaf",
).split()
CHECKS = {
    "postgres": ("resana-products-db", 5432, None),
    "redis": ("resana-redis", 6379, None),
    "kafka": ("resana-kafka", 9092, None),
    "qdrant": ("resana-qdrant", 6333, "/readyz"),
    "storage": ("resana-s3", 9000, "/minio/health/ready"),
    "search-auth": ("resana-search", 9200, "/"),
    "grafana": ("resana-grafana", 3000, "/api/health"),
    "core-scrape": (
        "resana-prometheus",
        9090,
        "/api/v1/query?query=up%7Bjob%3D%22resana-core%22%7D",
    ),
    "core": ("resana-core", 8080, "/readyz"),
    **{product: (product + "-api", PORTS[product], "/readyz") for product in PRODUCTS},
}
snapshot = b""
last = 0.0


def probe(name):
    host, port, path = CHECKS[name]
    try:
        if not path:
            with socket.create_connection((host, port), 3):
                return "up"
        conn = HTTPConnection(host, port, timeout=3)
        try:
            conn.request("GET", path)
            r = conn.getresponse()
            if name == "search-auth":
                return "up" if r.status == 401 else f"http-{r.status}"
            if r.status != 200:
                return f"http-{r.status}"
            if name == "core-scrape":
                rows = json.loads(r.read(16384))["data"]["result"]
                if not rows or rows[0]["value"][1] != "1":
                    return "no-scrape"
            return "up"
        finally:
            conn.close()
    except socket.gaierror:
        return "no-dns"
    except TimeoutError:
        return "timeout"
    except Exception as e:
        return type(e).__name__


def capacity():
    with open("/proc/meminfo") as f:
        available = next(
            int(line.split()[1]) * 1024 for line in f if line.startswith("MemAvailable:")
        )
    return available, shutil.disk_usage("/").free


def observe():
    global snapshot, last
    prev = None
    intervals = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        while True:
            states = dict(zip(CHECKS, pool.map(probe, CHECKS), strict=True))
            mem, disk = capacity()
            metrics = ["# TYPE resana_dependency_up gauge"]
            for name, state in states.items():
                metrics.append(f'resana_dependency_up{{service="{name}"}} {int(state == "up")}')
            metrics.extend(
                [f"resana_available_memory_bytes {mem}", f"resana_available_disk_bytes {disk}"]
            )
            snapshot = ("\n".join(metrics) + "\n").encode("ascii")
            last = time.monotonic()
            if prev != states or intervals % 5 == 0:
                print(
                    json.dumps(states | {"availableMiB": mem >> 20, "diskGiB": disk >> 30}),
                    flush=True,
                )
            prev = states
            intervals += 1
            time.sleep(30)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path not in ("/metrics", "/readyz"):
            self.send_error(404)
            return
        if not snapshot or time.monotonic() - last > 75:
            self.send_error(503)
            return
        data = snapshot if self.path == "/metrics" else b"ok\n"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    Thread(target=observe, daemon=True).start()
    HTTPServer(("0.0.0.0", 9875), Handler).serve_forever()
