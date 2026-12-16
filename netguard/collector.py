"""Read-only TRex STL telemetry collector. Never acquires or resets ports."""
import argparse
import fcntl
import tempfile
import json
import math
import os
from pathlib import Path
import time

FIELDS = ("tx_pps", "rx_pps", "opackets", "ipackets", "oerrors", "ierrors", "tx_bps", "rx_bps")
OUTPUT = Path(__file__).resolve().parent / "web" / "telemetry.json"


def load_stl_api():
    try:
        from trex.stl import api
    except ModuleNotFoundError as exc:
        if exc.name not in ("trex", "trex.stl", "trex.stl.api"):
            raise
        from trex_stl_lib import api
    return api

def normalize(stats, ports):
    result = []
    for port in ports:
        raw = stats.get(port, stats.get(str(port)))
        if not isinstance(raw, dict):
            raise ValueError("Missing port statistics")
        row = {"id": port}
        for field in FIELDS:
            value = raw.get(field)
            row[field] = value if type(value) in (int, float) and math.isfinite(value) else None
        result.append(row)
    return result

def publish(data, output=OUTPUT):
    output = Path(output)
    fd, filename = tempfile.mkstemp(prefix=".telemetry-", suffix=".tmp", dir=output.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, allow_nan=False)
        os.replace(filename, output)
    finally:
        Path(filename).unlink(missing_ok=True)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", default="localhost", help="TRex management address")
    parser.add_argument("--ports", nargs="+", type=int, default=[0, 1])
    args = parser.parse_args()
    if not args.ports or len(set(args.ports)) != len(args.ports) or min(args.ports) < 0:
        parser.error("Supply distinct nonnegative port IDs")
    try:
        STLClient = load_stl_api().STLClient
    except ImportError as exc:
        parser.error(f"Check the matching TRex Python client and its dependencies: {exc}")
    lock = OUTPUT.parent.parent / ".collector.lock"
    lock_file = lock.open("a")
    try:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        parser.error("Another collector already owns the telemetry file.")
    client = None
    try:
        while True:
            try:
                if client is None:
                    client = STLClient(server=args.server, username="netguard-observer", verbose_level="error")
                    client.connect()
                ports = normalize(client.get_stats(ports=args.ports), args.ports)
                publish({"ok": True, "timestamp": time.time(), "ports": ports})
                time.sleep(1)
            except Exception as exc:
                publish({"ok": False, "timestamp": time.time(), "ports": []})
                print("Telemetry unavailable:", exc, flush=True)
                if client is not None:
                    try:
                        client.disconnect()
                    except Exception:
                        pass
                    client = None
                time.sleep(3)
    except KeyboardInterrupt:
        pass
    finally:
        if client is not None:
            try:
                client.disconnect()
            except Exception:
                pass
        publish({"ok": False, "timestamp": time.time(), "ports": []})
        lock_file.close()

if __name__ == "__main__":
    main()

