# NetGuard V2.1 — TRex network performance workspace

A local-first TRex STL dashboard for observing and benchmarking an independent
DPDK, firewall, router or switch. NetGuard does not require the original ESXi
topology or modify the existing DPDK engine.

## Install / upgrade

Requirements: Linux, Python 3.9+, a working TRex STL server and the matching
TRex Python client for live functionality. Node 18+ is optional for unit tests.
No root access, web framework, npm install, or NIC rebinding is needed by NetGuard.

```bash
git clone --branch netguard-web https://github.com/Olimjon-Abdullayev/DPDK-project.git NetGuard
cd NetGuard/netguard
bash install.sh
python3 dashboard.py --port 8001
```

For an existing checkout, stop the old web process (not TRex or DPDK), run
`git pull --ff-only`, then run the installer. The username is `admin`; obtain the
random password locally with `cat .password`. Keep the password private.
The server will also create the password file if missing. Never commit secrets
or machine-specific link profiles.

The dashboard listens only on loopback by default. Open http://127.0.0.1:8001
on the server or, from a machine with a browser and SSH access to the server:

```bash
ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -L 8001:127.0.0.1:8001 YOUR_USER@TREX_MANAGEMENT_IP
```

Keep SSH running and open http://127.0.0.1:8001 on the browser machine.
The old Python static HTTP server should not be used for authenticated access.
An alternative for controlled management LANs is explicit TLS configuration:
`--bind`, `--host`, `--tls-cert`, `--tls-key` (trusted certificate required).
Do not expose the backend or TRex RPC directly to the public Internet.
The backend is intended for a private management environment, not a hardened
multi-tenant Internet service. A fresh locally generated password is required.

## Automatic startup (Linux with systemd)

After installing TRex and confirming its dedicated interfaces work, run the following
as your normal user on the TRex management host. For a new installation, use a
locally edited approved profile or omit `--profile` for monitoring only.

```bash
cd ~/NetGuard/netguard
bash install.sh
python3 manage.py --trex-dir /opt/trex/v3.08 --profile profiles/dpdk.json
```

The first command with `manage.py` previews the generated units and checks the
matching Python API. Substitute your TRex directory/profile. Stop any old manual
collector and dashboard sessions (Ctrl+C in their own terminals) **only after
any active test has completed**. Keep the TRex engine and DPDK engine running.
Then install the services:

```bash
python3 manage.py --trex-dir /opt/trex/v3.08 --profile profiles/dpdk.json --enable
sudo loginctl enable-linger "$USER"
systemctl --user status netguard-collector netguard-dashboard --no-pager
```

Options: `--server` (default localhost), `--ports` (default 0 1), `--port`
(default 8001), repeat `--profile` for approved links. The services use absolute
paths, restart after crashes, and do not run as root. The dashboard remains
loopback-only. The installer preserves passwords, reports, and existing profiles.
For a headless SSH session without a user systemd bus, enable lingering and log
in again; alternatively, if the SSH environment is missing the bus address:

```bash
sudo loginctl enable-linger "$USER"
sudo systemctl start user@$(id -u).service
export XDG_RUNTIME_DIR=/run/user/$(id -u)
export DBUS_SESSION_BUS_ADDRESS=unix:path=$XDG_RUNTIME_DIR/bus
systemctl --user show-environment
```

Retry the installer only after that command succeeds. Alternatively use the
manual instructions below.

```bash
journalctl --user -u netguard-collector -u netguard-dashboard -n 50 --no-pager
systemctl --user restart netguard-collector netguard-dashboard
systemctl --user disable --now netguard-collector netguard-dashboard
```

The restart command is useful after upgrading; the last command is only for
uninstalling/disabling startup. Do not restart while a benchmark is in progress.

### Engine startup after reboot

NetGuard deliberately does not own root-level network configuration. TRex and
the device under test are separate services. On a fresh boot, start your existing
TRex STL server with its known-good dedicated lab configuration and start your
DUT using its established procedure; check link state and next-hop ARP before
running a benchmark. TRex itself can be installed as a **separate administrator
managed system service** after its configuration and binaries are root-owned
and tested, for example:

```ini
[Unit]
Description=TRex STL lab engine
After=network-online.target
Wants=network-online.target
[Service]
Type=simple
WorkingDirectory=/opt/trex/v3.08
ExecStart=/opt/trex/v3.08/t-rex-64 -i -c 2
Restart=on-failure
RestartSec=5
[Install]
WantedBy=multi-user.target
```

This is an opt-in example, not installed by NetGuard. Adapt it to your hardware,
validate the root-owned TRex configuration and dedicated interfaces, ensure no
other TRex process exists, then save as `/etc/systemd/system/trex-lab.service` and
enable it using administrator privileges. Never point a root service at a
user-writable script/binary. DPDK startup is hardware-specific; preserve the
existing manual startup script until its privileges, PCI addresses, hugepages,
and management-NIC separation are reviewed. Do not automatically bind unknown
NICs or enable unsafe VFIO modes on other systems. No benchmark is scheduled on
startup. After reboot, reconnect the browser's SSH tunnel if necessary.

## Live monitoring

Run the matching TRex Python client from another terminal on the management
host. Locate the API path in your own TRex distribution. Example:

```bash
export PYTHONPATH=/opt/trex/v3.08/automation/trex_control_plane/interactive:${PYTHONPATH:-}
python3 collector.py --server localhost --ports 0 1
```

The dashboard starts live monitoring automatically when the authenticated
local API is available. All packet statistics are from TRex; a missing or
stale snapshot is displayed as offline, never as zero measured traffic.
The collector never acquires ports, clears counters, transmits, or changes NICs.
One collector per installation is enforced with a Linux advisory lock.
Temporary snapshots are unique and replaced atomically. Stop any old collector
before replacing it with V2.

## Device profiles and benchmarks

The traffic builder validates and imports/exports JSON specifications with
IPv4 addresses, MAC addresses, TCP/UDP/ICMP, port IDs, frame size, optional VLAN,
rate and duration. In V2.2 the authenticated local builder can execute timed
UDP, stateless TCP ACK forwarding checks, and ICMP echo requests. Load an
approved profile, choose protocol/rate/frame size/duration, confirm the
isolated link, and run. All results appear in Benchmark reports. TCP is not
a stateful handshake or application-level throughput test; ICMP is one-way
forwarding, not a ping RTT measurement. The public demo remains planning-only.
Continuous execution is not supported.

For a real bounded connectivity/forwarding test, the local operator must
create and explicitly approve a profile file for an isolated dedicated test
link. The installer copies a documentation-address example into
`profiles/example.json`. Edit it to match your own authorized topology.
Never use a link connected to a production or public network.

```bash
cp profiles/example.json profiles/router.json
# Edit profiles/router.json locally to match your authorized test link.
python3 dashboard.py --port 8001 --trex localhost --link profiles/router.json
```

Repeat `--link` to allow multiple device profiles; names derive from filenames.
Profile addresses and interfaces cannot be overridden by an HTTP request.
Edit or add the local JSON link files and restart the dashboard to approve
new endpoints. Builder fields can be edited and exported, but execution
requires an exact approved match (ICMP has no transport ports). Mbps is
converted to whole PPS, rounded down; the actual PPS is shown before running.
Only private IPv4 or RFC 5737 documentation addresses are accepted for lab
links. UDP permits 1–1,000 PPS; TCP and ICMP permit 1–100 PPS. All tests
permit 1–60 seconds, valid Ethernet frame sizes,
and an explicitly configured link. The UI requires an authorization
acknowledgment. Release dedicated idle ports from other consoles first.
A run uses non-forced port acquisition, a finite server-side duration and
cleanup of the selected profile. Only one run is accepted at a time.
There is no indefinite run, broad traffic generation, public execution API,
or browser-driven emergency-stop feature in V2. If a test fails, inspect the
TRex console; the configured duration is always finite.

Reports persist in a local SQLite database and include run settings, status,
and raw counter deltas; export individual JSON reports or the CSV report list.
Counter resets/missing values are reported as unavailable. Port counter deltas
are not a definitive per-flow packet-loss or latency measurement; use a dedicated
isolated benchmark and separate flow instrumentation to establish those.

## Public demo (Cloudflare Pages)

The existing hosted demo is [netguard-dpdk.pages.dev](https://netguard-dpdk.pages.dev/).
It displays historical recorded measurements and supports offline profile
planning, with no control API or live connection from the public site.

Configure the Git-connected project on branch `netguard-web`:
- Framework preset: None
- Build command: `bash netguard/build-demo.sh`
- Build output directory: `netguard/demo-dist`

Only the five explicitly listed static assets are copied. Never deploy the local
installation directory or a live collector snapshot. A Git-connected deployment
may need to be triggered in Cloudflare. Verify the deployed page shows V2.1 and
Recorded measurements, with no local execution controls.

## Verification

```bash
node --test test_profile.mjs
python3 -m unittest -v test_collector test_dashboard test_manage
bash build-demo.sh
```

Validated locally: JS profile validation and rate arithmetic; Python telemetry
normalization; concurrent atomic publishing; protected HTTP endpoints, host/origin
checks, stale/missing telemetry response, profile selection and rejection of
unknown device IDs, bounded-parameter rejection, mutually exclusive mock runs,
SQLite persistence, failure handling, mocked TRex cleanup, and CSV download.
The static demo build excludes runtime files. Service generation tests cover
absolute paths, multiple arguments, monitor-only mode, and input escaping.

Observed lab evidence, Dec 17, 2026: the user's live V2 dashboard showed about
998 TX PPS and 501 RX PPS, while DPDK V4 measured 1,000 RX, 500 admitted, and
500 dropped PPS, with both ARP peers resolved and zero reported TRex TX errors.
The source was NEW; aggregate policies were detect-only. This verifies the
observed per-source limiting path, not all policy classes or hardware platforms.

Still to verify for V2.1: managed startup/reboot on the actual VMs, the optional
root-managed engine service, responsive browser rendering, TLS deployment,
and Cloudflare production deployment. Unit tests use a mocked TRex API, not a
physical device. No claims of universal hardware compatibility or zero defects.
The DPDK V4 implementation and aggregate policy accounting are separate and
unchanged; historical benchmarks do not prove full V4 enforcement.

Reference: https://trex-tgn.cisco.com/trex/doc/cp_stl_docs/api/client_code.html

Browser smoke test was attempted in the development environment, but its
Chromium launcher is missing the browser executable. Responsive styling and
frontend syntax were checked; interactive browser rendering remains unverified.
