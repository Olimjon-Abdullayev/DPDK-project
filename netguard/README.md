# NetGuard — network performance and security testing
Early development release (v0.1). A TRex-first dashboard for independent DPDK/firewall/router systems under test. Existing DPDK code in this repository is preserved.

## What works in this release
- Responsive static dashboard, historical measured lab results and live-mode UI.
- Validated IPv4/TCP/UDP/ICMP test-specification designer, MAC addresses, L4 ports, frame size, optional VLAN, PPS/Mbps, TX/RX ports, timed/continuous duration.
- JSON specification export (not a runnable TRex profile).
- Read-only TRex STL telemetry collector, with offline/stale handling and per-port counters.
- Unit tests for validation and telemetry normalization.

## Run locally
Requires Python 3.9+ for the local static HTTP server. From this directory:
```sh
python3 -m http.server 8000 --bind 127.0.0.1 --directory web
```
Open http://127.0.0.1:8000. For a remote VM, use an SSH local port forward rather than opening the management port to the Internet.

## Live telemetry (separate terminal on authorized TRex management host)
Install/start TRex STL using its official instructions. Use the matching release's Python API, normally found in its automation/trex_control_plane/interactive or legacy automation/trex_control_plane/stf directory. Locate the actual module in your installation; add its parent directory to PYTHONPATH. Example for v3.08, adjust if the path differs:
```sh
export PYTHONPATH=/opt/trex/v3.08/automation/trex_control_plane/interactive:${PYTHONPATH:-}
python3 collector.py --server localhost --ports 0 1
```
Choose Connect local telemetry in the dashboard. The collector only reads stats: it never acquires ports, clears counters, starts/stops traffic or changes NIC bindings. Keep the TRex RPC interfaces on a private management network. If a port is missing, a client is incompatible, or data is stale, the UI shows offline rather than inventing results. Actual TRex v3.08 integration still needs lab verification.

## Test
```sh
node --test test_profile.mjs
python3 -m unittest test_collector
```
Node 18+ for tests. No npm build dependencies. No claim of zero defects or production readiness.

## Cloudflare public demo
Authorize GitHub in Cloudflare Pages and select this repository and netguard-web branch. No framework preset, no build command, output directory netguard/web. Deploy only the static site; do not include telemetry.json or expose local TRex RPC. A pages.dev hostname is allocated if available. Public UI has no packet execution capability. Recorded benchmark figures are labeled, and live mode stays offline unless a local collector supplies a valid snapshot.

## Measurement notes
Frame size includes 4-byte FCS. L1 estimate adds 20 bytes per frame (preamble/SFD and inter-frame gap). Mbps uses decimal SI. Port rates and counters are raw aggregates: do not infer per-flow loss or latency without dedicated flow identifiers and controlled intervals. The DPDK example data are historical lab observations, not proof of full aggregate enforcement.

## Next milestones
1. Validate collector against TRex v3.08 and test browsers.
2. Local authenticated management service and authorized-test workflow with port ownership and safety checks.
3. Stream compilation, controlled timed tests, reports and latency/flow metrics.
4. Optional DPDK V4 JSON telemetry with corrected meter accounting and external configuration. Full V4 source is not present in this branch.
5. Packaging and release review, including license choice.

Only test networks and equipment you own or have explicit authorization to test. Keep the public demo separated from all control services.
