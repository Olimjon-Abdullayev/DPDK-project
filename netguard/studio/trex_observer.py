"""Publish read-only TRex statistics for the Studio server on a lab management link."""

import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
from ipaddress import IPv4Address
import json
import math
from pathlib import Path
import threading
import time


FIELDS = ("tx_pps", "rx_pps", "opackets", "ipackets", "oerrors", "ierrors", "tx_bps", "rx_bps")


def observer_class():
    try:
        from trex.stl.api import STLClient
    except ModuleNotFoundError as error:
        if error.name not in {"trex", "trex.stl", "trex.stl.api"}:
            raise
        from trex_stl_lib.api import STLClient
    return STLClient


class Observer:
    def __init__(self):
        self.payload = b'{"ok":false,"timestamp":0,"ports":[]}'

    def update(self, ok, ports):
        self.payload = json.dumps({"ok": ok, "timestamp": time.time(), "ports": ports},
                                  allow_nan=False).encode("ascii")

    def collect(self):
        client_class = observer_class()
        client = None
        while True:
            try:
                if client is None:
                    client = client_class(server="127.0.0.1", username="studio-readonly", verbose_level="error")
                    client.connect()
                stats = client.get_stats(ports=[0, 1])
                ports = []
                for index in (0, 1):
                    current = stats.get(index, stats.get(str(index)))
                    if not isinstance(current, dict):
                        raise ValueError("Missing port statistics")
                    fields = {}
                    for field in FIELDS:
                        value = current.get(field)
                        fields[field] = value if isinstance(value, (int, float)) and math.isfinite(value) else None
                    ports.append({"id": index, **fields})
                self.update(True, ports)
            except Exception:
                self.update(False, [])
                if client is not None:
                    try:
                        client.disconnect()
                    except Exception:
                        pass
                    client = None
            time.sleep(1.0 if client is not None else 3.0)


class FeedServer(HTTPServer):
    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(2)
        return connection, address


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.client_address[0] != self.server.studio_address:
            self.send_error(403)
            return
        if self.path != "/telemetry.json":
            self.send_error(404)
            return
        if self.server.snapshot:
            try:
                with self.server.snapshot.open("rb") as stream:
                    payload = stream.read(64 * 1024 + 1)
                if len(payload) > 64 * 1024:
                    raise ValueError("Oversized collector snapshot")
                value = json.loads(payload)
                if not isinstance(value, dict) or not isinstance(value.get("ports"), list):
                    raise ValueError("Invalid collector snapshot")
                ports = [{"id": row["id"], **{k: row.get(k) for k in FIELDS}}
                         for row in value["ports"][:16] if isinstance(row, dict) and type(row.get("id")) is int]
                payload = json.dumps({"ok": value.get("ok") is True, "timestamp": value.get("timestamp"),
                                      "ports": ports}, allow_nan=False).encode("ascii")
            except (OSError, ValueError, UnicodeError):
                self.send_error(503)
                return
        else:
            payload = self.server.observer.payload
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, fmt, *args):
        return


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", required=True, type=IPv4Address)
    parser.add_argument("--studio", required=True, type=IPv4Address)
    parser.add_argument("--port", default=8092, type=int)
    parser.add_argument("--snapshot", type=Path, help="Relay the existing collector's telemetry file instead of opening an STL session")
    args = parser.parse_args()
    if args.snapshot is None:
        observer_class()
    observer = Observer()
    with FeedServer((str(args.bind), args.port), Handler) as server:
        server.studio_address = str(args.studio)
        server.observer = observer
        server.snapshot = args.snapshot
        if args.snapshot is None:
            threading.Thread(target=observer.collect, daemon=True).start()
        server.serve_forever()


if __name__ == "__main__":
    main()
