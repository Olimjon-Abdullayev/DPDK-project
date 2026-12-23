# NetGuard Studio

Studio is a standalone lab workspace. It runs single HTTP or HTTPS requests and DNS A-record checks, records the source of each result, and imports benchmark and security evidence. The existing TRex and DPDK services can operate independently.

## Run on the DPDK server guest

Use the existing server guest on the server-side lab segment. Run Studio as an unprivileged user in a separate working directory and terminal session. Use Node.js 24 or later. Studio has no npm dependencies. The included profile checks the existing local HTTP service on port 8000 and Studio listens on port 8090.

```sh
cd netguard/studio
NETGUARD_PROFILES=profiles.dpdk-server.json node server.mjs
```

Open `http://127.0.0.1:8090` on the guest. From a workstation with approved SSH reachability to that guest, use `ssh -N -L 8090:127.0.0.1:8090 USER@SERVER_IP`. The isolated server-side segment requires an existing management path for remote access. The application binds to loopback and relies on operating-system and SSH access control. Keep the directory `studio-data` private and back it up to retain run history.

For live checks, save this example as a private `profiles.json`, replacing addresses with confirmed lab endpoints. Run `NETGUARD_PROFILES=profiles.json node server.mjs`.

```json
{
  "web-lab": {"kind":"Web","name":"Lab web","url":"http://192.168.1.10/health","status":200,"maxMs":500},
  "dns-lab": {"kind":"DNS","name":"Lab DNS","server":"192.168.1.53","hostname":"service.example","expected":"192.168.1.10"}
}
```

HTTPS uses the VM's trusted CA configuration and requires a certificate valid for the configured IP. Redirects are recorded as received. Each DNS check sends one A-record lookup to the configured resolver.

## Evidence

| Module | Input |
|---|---|
| TRex and DPDK | A JSON object with `tx` and `rx` packet totals from the same measurement window. |
| k6 | A JSON summary with `http_reqs`, `http_req_duration`, and `http_req_failed` metrics. |
| IDS | A Suricata EVE alert with `expected` set to `alert`, or a normalized event with `expected`, `observed` and `eventId`. |
| IPS and WAF | A normalized event such as `{"expected":"block","observed":"block","eventId":"case-014"}`. IPS also accepts a Suricata EVE alert with an explicit verdict. Use a real audit or inline record for the observed decision. |
| Packet Explorer | Open a Wireshark `.pcap` or `.pcapng` file directly, or import an offline JSON summary with `packets`, optional `protocol`, and optional redacted `summary`. |

The import form accepts individual JSON records. Keep raw packet payloads and request bodies in your existing tools. Missing confirmed verdicts appear as **Needs review**. CSV includes all runs. Open a run and use **Print / Save PDF** to produce a single-run PDF through the browser.

Capture files are decoded locally in the browser and stay in the tab. Choose a file under **Packet Explorer**, filter the packet table, then select a packet number for addresses, layers, captured length and a hex preview. Each file is limited to 64 MiB or 100,000 packets. The preview displays up to 1,024 captured bytes per packet.

## Live capture on the lab server

On a Linux lab guest with `tcpdump` installed, install the capture service for the Studio user and the intended lab interface. Substitute addresses and usernames verified on that guest.

```sh
sudo sh install-live.sh STUDIO_USER LAB_INTERFACE LAB_IPV4
NETGUARD_PROFILES=profiles.dpdk-server.json NETGUARD_BIND=LAB_IPV4 \
  NETGUARD_CAPTURE_SOCKET=/run/netguard-capture/agent.sock node server.mjs
```

Use `auto` as the interface to detect the adapter carrying the specified IPv4 address. **Packet Explorer → Live packet capture** starts, pauses, resumes, and stops a single capture on a private Unix socket. Each session stops after 20 seconds of elapsed time or 500 stored packets. Capture is non-promiscuous and limited to IPv4 traffic for the selected guest address. SSH and Studio’s port 8090 are excluded. Studio displays and exports the most recent session as Ethernet, IPv4, and basic transport headers. The PCAP records retain original wire lengths and omit application payload.

For a browser running on a dedicated lab workstation, configure `NETGUARD_CAPTURE_CLIENTS` with its IPv4 address. When using the loopback listener, access is controlled by the management tunnel. Run `loginctl enable-linger STUDIO_USER` as an administrator if Studio is a user service that must start before login.

Set `NETGUARD_EDITABLE_HOSTS` to the comma-separated IPv4 addresses that browser operators may use in new Web, DNS, TLS and TCP profiles. **Web & DNS** supports one service check or a three-request sequential Web baseline and graphs passing results for the selected target. TLS uses normal certificate verification and reports certificate expiry. The CSV and JSON exports contain stored runs, and a run view lists related evidence with the same reference.

Set `NETGUARD_TELEMETRY` to a local JSON file or a private IPv4 HTTP URL serving the existing read-only TRex collector schema. Studio displays current per-port counters and a recent TX/RX chart. It indicates stale or missing data. k6, DPDK, IDS/IPS and WAF accept imported evidence.

For separate VMs, run `trex_observer.py --bind TREX_MANAGEMENT_IP --studio STUDIO_MANAGEMENT_IP` on the TRex engine VM with its matching STL client on `PYTHONPATH`. It exposes only current samples to the specified Studio address and never acquires ports or starts traffic. Point Studio at the observer's `/telemetry.json` endpoint. The **Measure both ports** button saves a five-second counter observation. It reports when there was no traffic or when counters reset.

## Lab roles

| Guest role | Placement |
|---|---|
| TRex engine | Existing client-side and server-side attachments plus its management interface. Studio imports the engine's saved counters. |
| DPDK engine | Existing client-side and server-side attachments plus its management interface. Studio imports counters from the forwarding measurements. |
| Client guest | Existing client-side attachment. |
| Server guest | Existing server-side attachment. Studio reads its local HTTP service. |

WAF and IDS/IPS views use supplied evidence records. Deploying a WAF or an IDS/IPS sensor is a separate change to the lab.
