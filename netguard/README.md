# NetGuard V2 — TRex network performance workspace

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
ssh -N -L 8001:127.0.0.1:8001 YOUR_USER@TREX_MANAGEMENT_IP
```

Keep SSH running and open http://127.0.0.1:8001 on the browser machine.
The old Python static HTTP server should not be used for authenticated access.
An alternative for controlled management LANs is explicit TLS configuration:
`--bind`, `--host`, `--tls-cert`, `--tls-key` (trusted certificate required).
Do not expose the backend or TRex RPC directly to the public Internet.
The backend is intended for a private management environment, not a hardened
multi-tenant Internet service. A fresh locally generated password is required.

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
rate and duration. These are **planning specifications**, not runnable streams.
Continuous, TCP, and ICMP generation are not enabled through the web backend.

For a real bounded UDP connectivity/forwarding test, the local operator must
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
Only private IPv4 or RFC 5737 documentation addresses are accepted for lab
links. Each test permits 1–1,000 PPS, 1–60 seconds, valid Ethernet frame sizes,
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
may need to be triggered in Cloudflare. Its V2 deployment has not been verified.

## Verification

```bash
node --test test_profile.mjs
python3 -m unittest -v test_collector test_dashboard
bash build-demo.sh
```

Validated locally: JS profile validation and rate arithmetic; Python telemetry
normalization; concurrent atomic publishing; protected HTTP endpoints, host/origin
checks, stale/missing telemetry response, profile selection and rejection of
unknown device IDs, bounded-parameter rejection, mutually exclusive mock runs,
SQLite persistence, failure handling, mocked TRex cleanup, and CSV download.
The static demo build excludes runtime files.

Still to verify on hardware: TRex v3.08 execution/cleanup with the actual NICs,
live V2 browser and management tunnel, TLS deployment, end-to-end port statistics,
and Cloudflare production deployment. Unit tests use a mocked TRex API, not a
physical device. No claims of universal hardware compatibility or zero defects.
The DPDK V4 implementation and aggregate policy accounting are separate and
unchanged; historical benchmarks do not prove full V4 enforcement.

Reference: https://trex-tgn.cisco.com/trex/doc/cp_stl_docs/api/client_code.html

Browser smoke test was attempted in the development environment, but its
Chromium launcher is missing the browser executable. Responsive styling and
frontend syntax were checked; interactive browser rendering remains unverified.
