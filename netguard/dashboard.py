"""Serve the local dashboard and, with a configured link, run bounded lab benchmarks."""
import argparse
import base64
import binascii
import csv
import hmac
import io
import os
import secrets
import ssl
from contextlib import closing
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address, IPv4Network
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
        if not any(ip in IPv4Network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24")):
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


def read_profiles(paths):
    profiles = {}
    for path in paths:
        name = path.stem
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}", name) or name in profiles:
            raise ValueError("Profile filenames must be unique simple names.")
        profiles[name] = read_link(path)
    return profiles


def reports_csv(reports):
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(["run_id", "profile", "started_unix", "finished_unix", "status", "requested_pps",
                     "duration_s", "frame_bytes", "tx_packets_delta", "rx_packets_delta",
                     "tx_errors_delta", "rx_errors_delta", "protocol"])
    for r in reports:
        tx = next((p for p in r.get("counters", []) if p["id"] == r["link"]["tx_port"]), {})
        rx = next((p for p in r.get("counters", []) if p["id"] == r["link"]["rx_port"]), {})
        writer.writerow([r["id"], r.get("profile", "default"), r["started"], r.get("finished"),
                         r["status"], r["pps"], r["seconds"], r["frame_bytes"],
                         tx.get("opackets"), rx.get("ipackets"), tx.get("oerrors"), rx.get("ierrors"), r.get("protocol", "UDP")])
    return out.getvalue()


def read_run(values, link):
    required = {"pps", "seconds", "frame_bytes"}
    if not isinstance(values, dict) or not required <= values.keys() or values.keys() - required - {"protocol"}:
        raise ValueError("Supply pps, seconds, frame_bytes and optionally protocol.")
    protocol = values.get("protocol", "UDP")
    if protocol not in ("UDP", "TCP", "ICMP"):
        raise ValueError("Select UDP, TCP or ICMP.")
    minimum = max(64, 14 + 20 + (20 if protocol == "TCP" else 8) + 4 + (4 if link.get("vlan") else 0))
    return {
        "protocol": protocol,
        "pps": integer(values, "pps", 1, 1000 if protocol == "UDP" else 100),
        "seconds": integer(values, "seconds", 1, 60),
        "frame_bytes": integer(values, "frame_bytes", minimum, 1522 if link.get("vlan") else 1518),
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
    protocol = run.get("protocol", "UDP")
    if protocol == "UDP":
        packet /= api.UDP(sport=link["src_port"], dport=link["dst_port"])
    elif protocol == "TCP":
        # Stateless forwarding check, not a TCP connection or SYN workload.
        packet /= api.TCP(sport=link["src_port"], dport=link["dst_port"], flags="A", seq=1, ack=1)
    elif protocol == "ICMP":
        packet /= api.ICMP(type=8, code=0, id=1, seq=1)
    else:
        raise ValueError("Unsupported protocol.")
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
    def __init__(self, database, server, link, profiles=None):
        self.database = database
        self.server = server
        self.link = link
        self.profiles = profiles if profiles is not None else {"default": link}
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
        if not isinstance(values, dict):
            raise ValueError("Expected a JSON object.")
        values = dict(values)
        profile = values.pop("profile", next(iter(self.profiles)))
        if not isinstance(profile, str) or profile not in self.profiles:
            raise ValueError("Select an approved device profile.")
        link = self.profiles[profile]
        parameters = read_run(values, link)
        with self.lock:
            if self.worker and self.worker.is_alive():
                raise RuntimeError("A benchmark is already running.")
            run = dict(parameters, id=uuid4().hex, started=time.time(), status="running", link=link, profile=profile)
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
            run.update(status="completed", counters=run_link(self.server, run["link"], run))
        except Exception as exc:
            run.update(status="failed", error=str(exc))
        run["finished"] = time.time()
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE runs SET report=? WHERE id=?", (json.dumps(run), run["id"]))


class Dashboard(SimpleHTTPRequestHandler):
    timeout = 5
    allowed_assets = {"/", "/index.html", "/app.mjs", "/profile.mjs", "/benchmarks.mjs",
                      "/style.css"}

    def allowed_host(self):
        port = self.server.server_port
        return self.headers.get("Host") in getattr(self.server, "allowed_hosts", {f"127.0.0.1:{port}", f"localhost:{port}"})

    def authorized(self):
        expected = getattr(self.server, "credential", None)
        supplied = self.headers.get("Authorization", "")
        if expected and supplied.startswith("Basic "):
            try:
                value = base64.b64decode(supplied[6:], validate=True)
                if hmac.compare_digest(value, expected):
                    return True
            except (ValueError, binascii.Error):
                pass
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="NetGuard local"')
        self.send_header("Content-Length", "0")
        self.end_headers()
        return False

    def bytes_response(self, status, payload, content_type, attachment=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        if attachment:
            self.send_header("Content-Disposition", f'attachment; filename="{attachment}"')
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    def json_response(self, status, data):
        payload = json.dumps(data, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        super().end_headers()

    def do_HEAD(self):
        if not self.allowed_host():
            return self.send_error(403)
        if not self.authorized():
            return
        if self.path in self.allowed_assets:
            super().do_HEAD()
        else:
            self.send_error(404)

    def do_GET(self):
        if not self.allowed_host():
            return self.json_response(403, {"error": "Use the local dashboard address."})
        if not self.authorized():
            return
        if self.path in ("/telemetry.json", "/api/telemetry"):
            try:
                data = json.loads(OUTPUT.read_text(encoding="utf-8"))
                if not data.get("ok") or abs(time.time() - data["timestamp"]) > 10:
                    raise ValueError("stale")
            except (OSError, ValueError, KeyError, TypeError):
                data = {"ok": False, "timestamp": time.time(), "ports": []}
            return self.json_response(200, data)
        if self.path == "/api/reports.csv":
            manager = self.server.benchmarks
            return self.bytes_response(200, reports_csv(manager.reports() if manager else []).encode(), "text/csv; charset=utf-8", "netguard-reports.csv")
        if self.path == "/api/benchmarks":
            manager = self.server.benchmarks
            return self.json_response(200, {
                "link": manager.link if manager else None,
                "profiles": manager.profiles if manager else {},
                "local": True,
                "reports": manager.reports() if manager else [],
            })
        if self.path not in self.allowed_assets:
            return self.send_error(404)
        super().do_GET()

    def do_POST(self):
        scheme = getattr(self.server, "scheme", "http")
        if not self.allowed_host() or self.headers.get("Origin") != f"{scheme}://{self.headers.get('Host')}":
            return self.json_response(403, {"error": "Start runs from the local dashboard."})
        if not self.authorized():
            return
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
    parser.add_argument("--link", type=Path, action="append", default=[], help="Approved dedicated lab link JSON; repeat for multiple profiles")
    parser.add_argument("--password-file", type=Path, default=Path(__file__).with_name(".password"))
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--tls-cert", type=Path)
    parser.add_argument("--tls-key", type=Path)
    parser.add_argument("--host", help="Exact browser hostname for TLS deployment (without port)")
    parser.add_argument("--database", type=Path, default=Path(__file__).with_name("runs.sqlite3"))
    args = parser.parse_args()
    try:
        profiles = read_profiles(args.link)
        if args.bind != "127.0.0.1" and not (args.tls_cert and args.tls_key and args.host):
            raise ValueError("Remote binding requires TLS certificate, key and exact --host; otherwise use SSH forwarding.")
        if bool(args.tls_cert) != bool(args.tls_key):
            raise ValueError("Provide both TLS certificate and key.")
        if not args.password_file.exists():
            fd = os.open(args.password_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as handle:
                handle.write(secrets.token_urlsafe(24) + "\n")
        if args.password_file.stat().st_mode & 0o077:
            raise ValueError("Password file must not be group/world accessible (chmod 600).")
        password = args.password_file.read_text(encoding="utf-8").strip()
        if len(password) < 24:
            raise ValueError("Password must contain at least 24 characters.")
        http = ThreadingHTTPServer((args.bind, args.port), partial(Dashboard, directory=str(WEB)))
        http.credential = ("admin:" + password).encode()
        http.scheme = "https" if args.tls_cert else "http"
        http.allowed_hosts = {f"127.0.0.1:{http.server_port}", f"localhost:{http.server_port}"}
        if args.host:
            http.allowed_hosts.add(f"{args.host}:{http.server_port}")
        if args.tls_cert:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(args.tls_cert, args.tls_key)
            http.socket = context.wrap_socket(http.socket, server_side=True)
        manager = Benchmarks(args.database, args.trex, next(iter(profiles.values())), profiles) if profiles else None
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.error(str(exc))
    with http:
        http.benchmarks = manager
        print(f"NetGuard V2: {http.scheme}://{args.host or args.bind}:{http.server_port} | username admin | password file: {args.password_file}", flush=True)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            if manager and manager.worker:
                manager.worker.join()


if __name__ == "__main__":
    main()

