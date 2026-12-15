"""Serve the local dashboard and, with a configured link, run UDP benchmarks."""
import argparse
from contextlib import closing
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address
import json
from pathlib import Path
import re
import sqlite3
from threading import Lock, Thread
import time
from uuid import uuid4

from collector import OUTPUT, load_stl_api, normalize

WEB = OUTPUT.parent
COUNTERS = ("opackets", "ipackets", "oerrors", "ierrors")


def integer(values, key, low, high):
    value = values.get(key)
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{key} must be an integer from {low} to {high}.")
    return value


def read_link(path):
    link = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(link, dict):
        raise ValueError("The link configuration must be a JSON object.")
    for key in ("src_ip", "dst_ip"):
        ip = IPv4Address(str(link.get(key, "")))
        if ip.is_multicast or ip.is_loopback or ip.is_unspecified or ip == IPv4Address("255.255.255.255"):
            raise ValueError(f"{key} must be a unicast lab address.")
    for key in ("src_mac", "dst_mac"):
        mac = link.get(key)
        if not isinstance(mac, str) or not re.fullmatch(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", mac):
            raise ValueError(f"{key} must be an Ethernet MAC address.")
        if int(mac[:2], 16) & 1 or mac == "00:00:00:00:00:00":
            raise ValueError(f"{key} must be a unicast MAC address.")
    for key in ("src_port", "dst_port"):
        integer(link, key, 1, 65535)
    if integer(link, "tx_port", 0, 255) == integer(link, "rx_port", 0, 255):
        raise ValueError("TX and RX must use distinct TRex ports.")
    if link.get("vlan") is not None:
        integer(link, "vlan", 1, 4094)
    return link


def read_run(values, link):
    if not isinstance(values, dict) or set(values) != {"pps", "seconds", "frame_bytes"}:
        raise ValueError("Supply pps, seconds and frame_bytes.")
    return {
        "pps": integer(values, "pps", 1, 1000),
        "seconds": integer(values, "seconds", 1, 60),
        "frame_bytes": integer(values, "frame_bytes", 64, 1522 if link.get("vlan") else 1518),
    }


def counter_delta(before, after):
    result = {"id": after["id"]}
    for field in COUNTERS:
        old, new = before[field], after[field]
        result[field] = new - old if old is not None and new is not None and new >= old else None
    return result


def run_link(server, link, run):
    api = load_stl_api()
    packet = api.Ether(src=link["src_mac"], dst=link["dst_mac"])
    if link.get("vlan"):
        packet /= api.Dot1Q(vlan=link["vlan"])
    packet /= api.IP(src=link["src_ip"], dst=link["dst_ip"])
    packet /= api.UDP(sport=link["src_port"], dport=link["dst_port"])
    packet /= b"\x00" * (run["frame_bytes"] - 4 - len(packet))
    stream = api.STLStream(packet=api.STLPktBuilder(pkt=packet),
                           mode=api.STLTXCont(pps=run["pps"]))
    tx, rx = link["tx_port"], link["rx_port"]
    ports = [tx, rx]
    profile = f"{tx}.netguard_{run['id'][:12]}"
    client = api.STLClient(server=server, username="netguard-benchmark", sync_timeout=5)
    stream_ids = []
    start_attempted = False
    cleanup_errors = []

    def cleanup(action, *args, **kwargs):
        try:
            action(*args, **kwargs)
        except Exception as exc:
            cleanup_errors.append(str(exc))

    try:
        client.connect()
        client.acquire(ports=ports, force=False)
        if set(client.get_active_ports()).intersection(ports):
            raise RuntimeError("The configured ports must be idle.")
        before = normalize(client.get_stats(ports=ports), ports)
        stream_ids = client.add_streams(stream, ports=[profile])
        start_attempted = True
        client.start(ports=[profile], duration=run["seconds"], force=False)
        client.wait_on_traffic(ports=[tx], timeout=run["seconds"] + 10)
        start_attempted = False
        after = normalize(client.get_stats(ports=ports), ports)
    finally:
        if start_attempted:
            cleanup(client.stop, ports=[profile])
        if stream_ids:
            cleanup(client.remove_streams, stream_ids, ports=[profile])
        cleanup(client.disconnect)
        if cleanup_errors:
            raise RuntimeError("TRex cleanup needs inspection: " + "; ".join(cleanup_errors))
    return [counter_delta(old, new) for old, new in zip(before, after)]


class Benchmarks:
    def __init__(self, database, server, link):
        self.database = database
        self.server = server
        self.link = link
        self.lock = Lock()
        self.worker = None
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, started REAL, report TEXT)")
            for (payload,) in db.execute("SELECT report FROM runs WHERE started < ?", (time.time() - 300,)):
                run = json.loads(payload)
                if run["status"] == "running":
                    run.update(status="interrupted", finished=time.time(), error="Service restarted.")
                    db.execute("UPDATE runs SET report=? WHERE id=?", (json.dumps(run), run["id"]))

    def reports(self):
        with closing(sqlite3.connect(self.database)) as db:
            rows = db.execute("SELECT report FROM runs ORDER BY started DESC LIMIT 50").fetchall()
        return [json.loads(row[0]) for row in rows]

    def start(self, values):
        parameters = read_run(values, self.link)
        with self.lock:
            if self.worker and self.worker.is_alive():
                raise RuntimeError("A benchmark is already running.")
            run = dict(parameters, id=uuid4().hex, started=time.time(), status="running", link=self.link)
            with closing(sqlite3.connect(self.database)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                for (payload,) in db.execute("SELECT report FROM runs WHERE started >= ?", (time.time() - 300,)):
                    if json.loads(payload)["status"] == "running":
                        raise RuntimeError("A benchmark is already running.")
                db.execute("INSERT INTO runs VALUES (?, ?, ?)", (run["id"], run["started"], json.dumps(run)))
            self.worker = Thread(target=self.finish, args=(run.copy(),))
            self.worker.start()
        return run

    def finish(self, run):
        try:
            run.update(status="completed", counters=run_link(self.server, self.link, run))
        except Exception as exc:
            run.update(status="failed", error=str(exc))
        run["finished"] = time.time()
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE runs SET report=? WHERE id=?", (json.dumps(run), run["id"]))


class Dashboard(SimpleHTTPRequestHandler):
    timeout = 5
    allowed_assets = {"/", "/index.html", "/app.mjs", "/profile.mjs", "/benchmarks.mjs",
                      "/style.css", "/telemetry.json"}

    def allowed_host(self):
        port = self.server.server_port
        return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def json_response(self, status, data):
        payload = json.dumps(data, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        super().end_headers()

    def do_HEAD(self):
        if self.allowed_host() and self.path in self.allowed_assets:
            super().do_HEAD()
        else:
            self.send_error(404)

    def do_GET(self):
        if not self.allowed_host():
            return self.json_response(403, {"error": "Use the local dashboard address."})
        if self.path == "/api/benchmarks":
            manager = self.server.benchmarks
            return self.json_response(200, {
                "link": manager.link if manager else None,
                "reports": manager.reports() if manager else [],
            })
        if self.path not in self.allowed_assets:
            return self.send_error(404)
        super().do_GET()

    def do_POST(self):
        if not self.allowed_host() or self.headers.get("Origin") != f"http://{self.headers.get('Host')}":
            return self.json_response(403, {"error": "Start runs from the local dashboard."})
        if self.path != "/api/benchmarks" or self.server.benchmarks is None:
            return self.json_response(404, {"error": "Local benchmarking is disabled."})
        if self.headers.get_content_type() != "application/json":
            return self.json_response(415, {"error": "Expected application/json."})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 2048:
                raise ValueError("Invalid request size.")
            values = json.loads(self.rfile.read(length))
            run = self.server.benchmarks.start(values)
        except ValueError as exc:
            return self.json_response(400, {"error": str(exc)})
        except RuntimeError as exc:
            return self.json_response(409, {"error": str(exc)})
        self.json_response(202, run)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default=8000, type=int)
    parser.add_argument("--trex", default="localhost", help="TRex STL management host")
    parser.add_argument("--link", type=Path, help="Local JSON configuration for a dedicated lab link")
    parser.add_argument("--database", type=Path, default=Path(__file__).with_name("runs.sqlite3"))
    args = parser.parse_args()
    try:
        link = read_link(args.link) if args.link else None
        http = ThreadingHTTPServer(("127.0.0.1", args.port), partial(Dashboard, directory=str(WEB)))
        manager = Benchmarks(args.database, args.trex, link) if link else None
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.error(str(exc))
    with http:
        http.benchmarks = manager
        print(f"NetGuard available at http://127.0.0.1:{http.server_port}", flush=True)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            if manager and manager.worker:
                manager.worker.join()


if __name__ == "__main__":
    main()
