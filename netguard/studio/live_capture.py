"""Privileged, bounded header capture for an explicitly configured lab interface."""

import argparse
import base64
import ipaddress
import json
import os
import re
import selectors
import socketserver
import struct
import subprocess
import threading
import time
from pathlib import Path


DURATION = 20
PACKET_LIMIT = 500


def packet_header(frame, address, number, timestamp, length):
    if len(frame) < 14:
        return None
    offset = 14
    ether_type = int.from_bytes(frame[12:14], "big")
    while ether_type in {0x8100, 0x88A8, 0x9100} and len(frame) >= offset + 4:
        ether_type = int.from_bytes(frame[offset + 2:offset + 4], "big")
        offset += 4
    if ether_type != 0x800 or len(frame) < offset + 20 or frame[offset] >> 4 != 4:
        return None
    source = str(ipaddress.IPv4Address(frame[offset + 12:offset + 16]))
    destination = str(ipaddress.IPv4Address(frame[offset + 16:offset + 20]))
    if address not in {source, destination}:
        return None
    extent = (frame[offset] & 15) * 4
    total = int.from_bytes(frame[offset + 2:offset + 4], "big")
    if extent < 20 or total < extent or len(frame) < offset + extent:
        return None
    protocol = frame[offset + 9]
    fragment = int.from_bytes(frame[offset + 6:offset + 8], "big") & 0x1FFF
    transport = offset + extent
    boundary = min(len(frame), offset + total)
    end = transport
    label = {1: "ICMP", 6: "TCP", 17: "UDP"}.get(protocol, f"IP {protocol}")
    if not fragment and protocol in {6, 17} and boundary >= transport + (20 if protocol == 6 else 8):
        source_port, destination_port = struct.unpack_from("!HH", frame, transport)
        if protocol == 6 and {source_port, destination_port} & {22, 8090}:
            return None
        label = "DNS" if 53 in {source_port, destination_port} else label
        source = f"{source}:{source_port}"
        destination = f"{destination}:{destination_port}"
        end += 20 if protocol == 6 else 8
    elif protocol == 6 and fragment:
        return None
    elif not fragment and protocol == 1:
        end += min(8, boundary - transport)
    return ({
        "number": number, "time": timestamp, "network": "IPv4", "source": source,
        "destination": destination, "summary": label, "length": length,
    }, frame[:end])


class Capture:
    def __init__(self, interface, address):
        self.interface = interface
        self.address = address
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.state = "idle"
        self.error = ""
        self.packets = []
        self.records = []
        self.generation = 0

    def request(self, action):
        with self.lock:
            if action == b"start" and self.state not in {"running", "paused", "stopping"}:
                self.stop.clear()
                self.state = "running"
                self.error = ""
                self.packets = []
                self.records = []
                self.generation += 1
                threading.Thread(target=self.collect, daemon=True).start()
            elif action == b"pause" and self.state == "running":
                self.state = "paused"
            elif action == b"resume" and self.state == "paused":
                self.state = "running"
            elif action == b"stop" and self.state in {"running", "paused"}:
                self.state = "stopping"
                self.stop.set()
            elif action == b"export":
                header = struct.pack("<IHHIIII", 0xA1B2C3D4, 2, 4, 0, 0, 128, 1)
                return {"pcap": base64.b64encode(header + b"".join(self.records)).decode("ascii"),
                        "count": len(self.records)}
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
            "/usr/bin/tcpdump", "-i", self.interface, "-p", "-U", "-y", "EN10MB",
            "-s", "128", "-w", "-", "ip", "and", "host",
            self.address, "and", "not", "(tcp port 22 or tcp port 8090)",
        ]
        error = ""
        child = None
        try:
            child = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            deadline = time.monotonic() + DURATION
            pending = bytearray()
            pcap_order = None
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
                    pending.extend(data)
                    if pcap_order is None:
                        if len(pending) < 24:
                            continue
                        pcap_order = {b"\xd4\xc3\xb2\xa1": "<", b"\xa1\xb2\xc3\xd4": ">"}.get(bytes(pending[:4]))
                        if not pcap_order or struct.unpack_from(pcap_order + "I", pending, 20)[0] != 1:
                            error = "The selected interface did not return Ethernet PCAP records."
                            break
                        del pending[:24]
                    with self.lock:
                        while len(pending) >= 16:
                            seconds, micros, size, length = struct.unpack_from(pcap_order + "IIII", pending)
                            if size > 128 or size > length:
                                raise OSError("invalid capture record")
                            if len(pending) < 16 + size:
                                break
                            frame = bytes(pending[16:16 + size])
                            del pending[:16 + size]
                            if self.state != "running":
                                continue
                            packet = packet_header(frame, self.address, len(self.packets) + 1,
                                                   seconds + micros / 1_000_000, length)
                            if packet is None:
                                continue
                            row, header = packet
                            self.packets.append(row)
                            self.records.append(struct.pack("<IIII", seconds, micros, len(header), length) + header)
                            if len(self.packets) == PACKET_LIMIT:
                                self.stop.set()
                                break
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
            if action not in {b"status", b"start", b"pause", b"resume", b"stop", b"export"}:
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
    address = str(ipaddress.IPv4Address(args.address))
    os.umask(0o077)
    args.socket.unlink(missing_ok=True)
    with socketserver.ThreadingUnixStreamServer(str(args.socket), Handler) as server:
        server.daemon_threads = True
        server.capture = Capture(args.interface, address)
        server.serve_forever()


if __name__ == "__main__":
    main()
