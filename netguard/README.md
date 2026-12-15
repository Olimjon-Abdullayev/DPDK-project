# NetGuard — network performance and security testing
A TRex STL dashboard for independent DPDK, firewall, router and switch systems under test.

## What works in this release
- Responsive static dashboard, historical measured lab results and live-mode UI.
- Validated IPv4/TCP/UDP/ICMP test-specification designer, MAC addresses, L4 ports, frame size, optional VLAN, PPS/Mbps, TX/RX ports, timed/continuous duration.
- JSON specification import and export.
- Read-only TRex STL telemetry collector, with offline/stale handling and per-port counters.
- Local timed UDP link benchmarks and downloadable reports.

## Run locally
Requires Python 3.9+. Clone the project and start the dashboard:
```sh
git clone --branch netguard-web https://github.com/Olimjon-Abdullayev/DPDK-project.git
cd DPDK-project/netguard
python3 dashboard.py
```
Open http://127.0.0.1:8000. For a remote VM, run `ssh -L 8000:127.0.0.1:8000 user@management-host` from your workstation and open the same address.

## Live telemetry (separate terminal on authorized TRex management host)
Install/start TRex STL using its official instructions. Use the matching release's Python API, normally found in its automation/trex_control_plane/interactive or legacy automation/trex_control_plane/stf directory. Locate the actual module in your installation; add its parent directory to PYTHONPATH. Example for v3.08, adjust if the path differs:
```sh
export PYTHONPATH=/opt/trex/v3.08/automation/trex_control_plane/interactive:${PYTHONPATH:-}
python3 collector.py --server localhost --ports 0 1
```
Choose Connect local telemetry in the dashboard. The collector only reads stats: it never acquires ports, clears counters, starts/stops traffic or changes NIC bindings. Keep the TRex RPC interfaces on a private management network. If a port is missing, a client is incompatible, or data is stale, the UI shows offline rather than inventing results. Actual TRex v3.08 integration still needs lab verification.

## Run a local benchmark

Create a local `link.json` for a dedicated, isolated link. Replace the example addresses and ports with your equipment settings. The RX port must be able to observe the output of the system under test.

```json
{
  "src_ip": "192.0.2.10",
  "dst_ip": "192.0.2.20",
  "src_mac": "02:00:00:00:00:01",
  "dst_mac": "02:00:00:00:00:02",
  "src_port": 12345,
  "dst_port": 8080,
  "tx_port": 0,
  "rx_port": 1,
  "vlan": null
}
```

Start the dashboard with the matching TRex Python client available in the shell:

```sh
python3 dashboard.py --trex localhost --link link.json
```

In **Benchmark reports**, enter the frame size, rate and duration. The UDP link check supports 1–1,000 PPS for 1–60 seconds and uses the configured endpoints. Release the dedicated, idle ports from any other TRex console before starting a run. The dashboard requests port ownership without forcing it and uses a separate stream profile.

Reports include run settings, status and changes in TRex port counters. They persist in `runs.sqlite3` and can be downloaded as JSON. The traffic builder's profile files describe planned tests. The local benchmark runs from the installation's link configuration.

## Test
```sh
node --test test_profile.mjs
python3 -m unittest test_collector test_dashboard
```
Node 18+ for the browser-side tests. The suite exercises profile validation, telemetry normalization and the dashboard API with a simulated TRex connection.

## Cloudflare public demo
Authorize GitHub in Cloudflare Pages and select this repository and netguard-web branch. No framework preset, no build command, output directory netguard/web. Deploy only the static site; do not include telemetry.json or expose local TRex RPC. A pages.dev hostname is allocated if available. Public UI has no packet execution capability. Recorded benchmark figures are labeled, and live mode stays offline unless a local collector supplies a valid snapshot.

## Measurement notes
Frame size includes 4-byte FCS. The L1 estimate adds 20 bytes per frame for the preamble, start-of-frame delimiter and interframe gap. Mbps uses decimal SI. Use per-flow instrumentation to measure packet loss and latency. The DPDK examples are historical lab observations.
