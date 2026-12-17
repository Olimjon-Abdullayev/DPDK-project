from functools import partial
from http.server import ThreadingHTTPServer
import json
import base64
from pathlib import Path
import tempfile
from threading import Event, Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import unittest
from unittest.mock import Mock, patch

from dashboard import Benchmarks, Dashboard, WEB, counter_delta, read_link, read_run, run_link


LINK = {
    "src_ip": "192.0.2.10", "dst_ip": "192.0.2.20",
    "src_mac": "02:00:00:00:00:01", "dst_mac": "02:00:00:00:00:02",
    "src_port": 12345, "dst_port": 8080, "tx_port": 0, "rx_port": 1, "vlan": None,
}
RUN = {"pps": 100, "seconds": 10, "frame_bytes": 128}


class DashboardTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.database = Path(temp.name) / "reports.sqlite3"
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Dashboard, directory=str(WEB)))
        self.addCleanup(self.server.server_close)
        self.server.benchmarks = Benchmarks(self.database, "localhost", LINK)
        self.server.credential = b"admin:test-password-for-unit-tests"
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.thread = Thread(target=self.server.serve_forever)
        self.thread.start()
        self.addCleanup(self.stop_server)

    def stop_server(self):
        self.server.shutdown()
        self.thread.join()

    def request(self, path, payload=None, origin=None, host=None, auth=True):
        headers = {"Authorization": "Basic " + base64.b64encode(self.server.credential).decode()} if auth else {}
        if host:
            headers["Host"] = host
        if payload is not None:
            headers.update({"Origin": origin or self.url, "Content-Type": "application/json"})
        data = json.dumps(payload).encode() if payload is not None else None
        request = Request(self.url + path, data=data, headers=headers)
        return urlopen(request, timeout=3)

    def test_serves_assets_and_demo_configuration(self):
        self.server.benchmarks = None
        with self.request("/") as page:
            self.assertIn(b"Benchmark reports", page.read())
            self.assertIn("frame-ancestors 'none'", page.headers["Content-Security-Policy"])
        with self.request("/benchmarks.mjs") as script:
            self.assertIn("javascript", script.headers["Content-Type"])
        with self.request("/api/benchmarks") as response:
            self.assertEqual(json.load(response), {"link": None, "profiles": {}, "local": True, "reports": []})
        with self.assertRaises(HTTPError) as error:
            self.request("/api/benchmarks", RUN)
        self.addCleanup(error.exception.close)
        self.assertEqual(error.exception.code, 404)

    def test_requires_authentication(self):
        for path, payload in [("/", None), ("/api/benchmarks", None), ("/api/telemetry", None),
                              ("/api/reports.csv", None), ("/api/benchmarks", RUN)]:
            with self.assertRaises(HTTPError) as error:
                self.request(path, payload, auth=False)
            self.assertEqual(error.exception.code, 401)
            error.exception.close()

    def test_csv_and_approved_profiles(self):
        self.server.benchmarks.profiles = {"router": LINK, "firewall": LINK}
        with self.request("/api/benchmarks") as response:
            self.assertEqual(set(json.load(response)["profiles"]), {"router", "firewall"})
        with self.assertRaises(HTTPError) as error:
            self.request("/api/benchmarks", {**RUN, "profile": "unknown"})
        self.assertEqual(error.exception.code, 400)
        error.exception.close()
        with patch("dashboard.run_link", return_value=[{"id": 0, "opackets": 100}, {"id": 1, "ipackets": 98}]):
            with self.request("/api/benchmarks", {**RUN, "profile": "router"}) as response:
                self.assertEqual(json.load(response)["profile"], "router")
            self.server.benchmarks.worker.join(3)
        with self.request("/api/reports.csv") as response:
            self.assertIn("text/csv", response.headers["Content-Type"])
            self.assertIn(",router,", response.read().decode())

    def test_no_live_telemetry_is_offline(self):
        with patch("dashboard.OUTPUT", self.database.with_name("missing.json")):
            with self.request("/api/telemetry") as response:
                self.assertFalse(json.load(response)["ok"])

    def test_rejects_cross_origin_unrecognized_hosts_and_invalid_parameters(self):
        for payload, origin, host, status in [
            (RUN, "https://other.invalid", None, 403),
            (None, None, "other.invalid", 403),
            ({**RUN, "seconds": 61}, None, None, 400),
            ({**RUN, "dst_ip": "192.0.2.99"}, None, None, 400),
            ({**RUN, "pps": True}, None, None, 400),
        ]:
            with self.subTest(payload=payload, origin=origin, host=host):
                with self.assertRaises(HTTPError) as error:
                    self.request("/api/benchmarks", payload, origin, host)
                self.addCleanup(error.exception.close)
                self.assertEqual(error.exception.code, status)

    def test_run_conflict_and_persisted_result(self):
        release = Event()
        manager = self.server.benchmarks
        stats = [{"id": 0, "opackets": 1000}, {"id": 1, "ipackets": 998}]

        def complete(*args):
            if not release.wait(5):
                raise TimeoutError("test did not release the run")
            return stats

        with patch("dashboard.run_link", side_effect=complete):
            try:
                with self.request("/api/benchmarks", RUN) as response:
                    self.assertEqual(response.status, 202)
                    run_id = json.load(response)["id"]
                with self.assertRaises(HTTPError) as error:
                    self.request("/api/benchmarks", RUN)
                self.addCleanup(error.exception.close)
                self.assertEqual(error.exception.code, 409)
            finally:
                release.set()
                if manager.worker:
                    manager.worker.join(6)
        reopened = Benchmarks(self.database, "localhost", LINK)
        report = reopened.reports()[0]
        self.assertEqual(report["id"], run_id)
        self.assertEqual(report["status"], "completed")
        self.assertEqual(report["counters"], stats)

    def test_records_failed_run(self):
        manager = self.server.benchmarks
        with patch("dashboard.run_link", side_effect=RuntimeError("Port owned elsewhere")):
            manager.start(RUN)
            manager.worker.join(3)
        self.assertEqual(manager.reports()[0]["error"], "Port owned elsewhere")
        self.assertEqual(manager.reports()[0]["status"], "failed")

    def test_link_validation(self):
        link_path = self.database.with_name("link.json")
        link_path.write_text(json.dumps(LINK), encoding="utf-8")
        self.assertEqual(read_link(link_path), LINK)
        link_path.write_text(json.dumps({**LINK, "tx_port": 1}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "distinct"):
            read_link(link_path)

    def test_counter_resets_and_missing_values(self):
        before = dict(opackets=2, ipackets=10, oerrors=None, ierrors=1)
        after = dict(id=0, opackets=8, ipackets=2, oerrors=0, ierrors=1)
        self.assertEqual(counter_delta(before, after),
                         dict(id=0, opackets=6, ipackets=None, oerrors=None, ierrors=0))

    def test_protocol_validation_and_bounds(self):
        for protocol in ("UDP", "TCP", "ICMP"):
            self.assertEqual(read_run({**RUN, "protocol": protocol}, LINK)["protocol"], protocol)
        self.assertEqual(read_run(RUN, LINK)["protocol"], "UDP")
        for payload in ({**RUN, "protocol": "INVALID"}, {**RUN, "protocol": "TCP", "pps": 101},
                        {**RUN, "protocol": "ICMP", "pps": 101}, {**RUN, "src_ip": "192.0.2.88"}):
            with self.assertRaises(ValueError):
                read_run(payload, LINK)

    def test_protocols_persist_and_report(self):
        for protocol in ("TCP", "ICMP"):
            with patch("dashboard.run_link", return_value=[{"id": 0, "opackets": 100}, {"id": 1, "ipackets": 100}]):
                with self.request("/api/benchmarks", {**RUN, "protocol": protocol}) as response:
                    self.assertEqual(json.load(response)["protocol"], protocol)
                self.server.benchmarks.worker.join(3)
                self.assertEqual(self.server.benchmarks.reports()[0]["protocol"], protocol)

    def test_driver_releases_its_stream_after_timeout(self):
        class Packet(bytes):
            def __truediv__(self, layer):
                return Packet(self + layer)

        api = Mock()
        api.Ether.return_value = Packet(b"E" * 14)
        api.IP.return_value = b"I" * 20
        api.UDP.return_value = b"U" * 8
        client = api.STLClient.return_value
        client.get_active_ports.return_value = []
        client.get_stats.return_value = {0: {}, 1: {}}
        client.add_streams.return_value = [8]
        client.wait_on_traffic.side_effect = TimeoutError("timed out")
        profile = ["0.netguard_123456789abc"]
        with patch("dashboard.load_stl_api", return_value=api):
            with self.assertRaises(TimeoutError):
                run_link("localhost", LINK, {**RUN, "id": "123456789abcdef"})
        self.assertEqual(len(api.STLPktBuilder.call_args.kwargs["pkt"]), 124)
        client.acquire.assert_called_once_with(ports=[0, 1], force=False)
        client.start.assert_called_once_with(ports=profile, duration=10, force=False)
        client.stop.assert_called_once_with(ports=profile)
        client.remove_streams.assert_called_once_with([8], ports=profile)
        client.disconnect.assert_called_once()


if __name__ == "__main__":
    unittest.main()

