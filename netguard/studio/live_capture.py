"""Privileged, bounded header capture for an explicitly configured lab interface."""

import argparse
import json
import os
import re
import selectors
import socketserver
import subprocess
import threading
import time
from pathlib import Path


DURATION = 20
PACKET_LIMIT = 500


def packet_line(line, number):
    match = re.fullmatch(r"(\d+\.\d+) (IP6?) (.+?) > (.+?): (.*)", line)
    if not match:
        return None
    timestamp, family, source, destination, summary = match.groups()
    return {
        "number": number,
        "time": float(timestamp),
        "network": "IPv6" if family == "IP6" else "IPv4",
        "source": source[:100],
        "destination": destination[:100],
        "summary": summary[:160],
    }


class Capture:
    def __init__(self, interface, address):
        self.interface = interface
        self.address = address
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.state = "idle"
        self.error = ""
        self.packets = []
        self.generation = 0

    def request(self, action):
        with self.lock:
            if action == b"start" and self.state not in {"running", "stopping"}:
                self.stop.clear()
                self.state = "running"
                self.error = ""
                self.packets = []
                self.generation += 1
                threading.Thread(target=self.collect, daemon=True).start()
            elif action == b"stop" and self.state == "running":
                self.state = "stopping"
                self.stop.set()
            return {
                "state": self.state,
                "interface": self.interface,
                "address": self.address,
                "generation": self.generation,
                "duration": DURATION,
                "limit": PACKET_LIMIT,
                "error": self.error,
                "packets": list(self.packets),
            }

    def collect(self):
        command = [
            "/usr/bin/tcpdump", "-i", self.interface, "-n", "-p", "-q", "-l",
            "-tt", "-s", "96", "-c", str(PACKET_LIMIT), "ip", "and", "host",
            self.address, "and", "not", "(tcp port 22 or tcp port 8090)",
        ]
        error = ""
        child = None
        try:
            child = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            deadline = time.monotonic() + DURATION
            pending = b""
            with selectors.DefaultSelector() as selector:
                selector.register(child.stdout, selectors.EVENT_READ)
                while not self.stop.is_set() and time.monotonic() < deadline:
                    if not selector.select(timeout=0.2):
                        continue
                    data = os.read(child.stdout.fileno(), 4096)
                    if not data:
                        if child.wait(timeout=2):
                            error = "Capture could not open the lab interface. Check the capture service and permissions."
                        break
                    *lines, pending = (pending + data).split(b"\n")
                    with self.lock:
                        for line in lines:
                            packet = packet_line(line.decode("ascii", errors="replace"), len(self.packets) + 1)
                            if packet is not None and len(self.packets) < PACKET_LIMIT:
                                self.packets.append(packet)
        except (OSError, subprocess.TimeoutExpired):
            error = "Capture could not start or read packet headers."
        finally:
            if child is not None:
                if child.poll() is None:
                    child.terminate()
                    try:
                        child.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait()
                child.stdout.close()
            with self.lock:
                self.error = error
                self.state = "error" if error else "finished"


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(2)
        try:
            action = self.rfile.readline(16).strip()
            if action not in {b"status", b"start", b"stop"}:
                return
            result = self.server.capture.request(action)
            self.wfile.write(json.dumps(result).encode("utf-8"))
        except (OSError, TimeoutError):
            return


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("interface")
    parser.add_argument("address")
    parser.add_argument("socket", type=Path)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,15}", args.interface):
        parser.error("invalid Linux interface")
    import ipaddress

    address = str(ipaddress.IPv4Address(args.address))
    os.umask(0o077)
    args.socket.unlink(missing_ok=True)
    with socketserver.ThreadingUnixStreamServer(args.socket, Handler) as server:
        server.daemon_threads = True
        server.capture = Capture(args.interface, address)
        server.serve_forever()


if __name__ == "__main__":
    main()
