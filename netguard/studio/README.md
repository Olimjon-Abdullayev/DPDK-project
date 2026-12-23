# NetGuard Studio

Studio is a standalone lab workspace. It runs single HTTP or HTTPS requests and DNS A-record checks, records the source of each result, and imports benchmark and security evidence. The existing TRex and DPDK services can operate independently.

## Run on a dedicated Linux VM

Use Node.js 24 or later. Studio has no npm dependencies. Start with 2 vCPUs, 2 GB RAM, and a 20 GB thin disk. Use a regular, unprivileged account with a private working directory. Give the VM a management adapter on `VM Network`. If a target is isolated, use a dedicated lab-facing adapter or an approved route. Keep Studio out of the inline forwarding path.

```sh
cd netguard/studio
node server.mjs
```

Open `http://127.0.0.1:8090` on the VM or forward the port from your workstation over SSH using `ssh -N -L 8090:127.0.0.1:8090 USER@STUDIO_VM_IP`. The application binds to loopback and relies on operating-system and SSH access control. Keep the directory `studio-data` private and back it up to retain run history.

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
| Packet Explorer | An offline summary with `packets`, optional `protocol`, and optional redacted `summary`. |

The import form accepts individual JSON records. Keep raw packet payloads and request bodies in your existing tools. Missing confirmed verdicts appear as **Needs review**. CSV includes all runs. Open a run and use **Print / Save PDF** to produce a single-run PDF through the browser.

## ESXi placement

- TRex can stay on the existing engine VM. Use its existing management and lab interfaces.
- Keep DPDK on its current dataplane. Import matching counters from your forwarding benchmark.
- Reuse a dedicated web VM as the WAF origin if it is approved for the lab. Reuse Snort as the sensor where suitable, then normalize its results to the import format above. Place any new security appliances on isolated test port groups and validate ownership and routing before wiring them inline.
