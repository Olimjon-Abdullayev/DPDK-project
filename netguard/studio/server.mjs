import { createServer } from 'node:http';
import { Resolver } from 'node:dns/promises';
import { randomUUID } from 'node:crypto';
import { mkdir, readFile, readdir, rename, writeFile } from 'node:fs/promises';
import { BlockList, createConnection } from 'node:net';
import { connect as connectTls } from 'node:tls';
import { join, resolve } from 'node:path';

const kinds = ['Web', 'DNS', 'TLS', 'TCP', 'TRex', 'DPDK', 'k6', 'WAF', 'IDS', 'IPS', 'Capture'];
const privateNetwork = new BlockList();
for (const [ip, bits] of [['10.0.0.0', 8], ['172.16.0.0', 12], ['192.168.0.0', 16], ['127.0.0.0', 8]]) {
  privateNetwork.addSubnet(ip, bits);
}
const short = (value) => typeof value === 'string' ? value.trim().slice(0, 180) : '';
const MAX_BODY = 256 * 1024;
class InputError extends Error {}

function number(value, label, min, max) {
  if (!Number.isFinite(value) || value < min || value > max) throw new InputError(`Invalid ${label}.`);
  return value;
}

function readProfile(id, profile) {
  const name = short(profile.name) || id;
  if (profile.kind === 'Web') {
    let url;
    try { url = new URL(profile.url); }
    catch { throw new InputError('Enter a full HTTP or HTTPS URL.'); }
    if (!['http:', 'https:'].includes(url.protocol) || !privateNetwork.check(url.hostname)
      || url.username || url.password || url.hash) throw new InputError('Web profiles require a private or loopback IPv4 URL.');
    return { id, name, kind: 'Web', url: url.href,
      status: number(profile.status ?? 200, 'expected status', 100, 599),
      maxMs: number(profile.maxMs ?? 1000, 'latency threshold', 1, 30000) };
  }
  if (profile.kind === 'DNS') {
    const { server, hostname, expected } = profile;
    if (typeof server !== 'string' || !privateNetwork.check(server) ||
      typeof hostname !== 'string' || !/^[a-z0-9][a-z0-9.-]{0,251}$/i.test(hostname) ||
      typeof expected !== 'string' || !/^\d{1,3}(\.\d{1,3}){3}$/.test(expected)
      || expected.split('.').some((octet) => Number(octet) > 255)) {
      throw new InputError('DNS profiles require a private resolver, hostname and expected IPv4 address.');
    }
    return { id, name, kind: 'DNS', server, hostname, expected };
  }
  if (['TLS','TCP'].includes(profile.kind)) {
    if (typeof profile.host !== 'string' || !privateNetwork.check(profile.host)) {
      throw new InputError('Enter a private or loopback IPv4 address.');
    }
    const port = number(profile.port ?? 443, 'port', 1, 65535);
    if (!Number.isInteger(port)) throw new InputError('Port must be an integer.');
    const servername = short(profile.servername);
    if (servername && !/^[a-z0-9][a-z0-9.-]{0,251}$/i.test(servername)) throw new InputError('Invalid certificate hostname.');
    return { id, name, kind: profile.kind, host: profile.host, port,
      ...(profile.kind === 'TLS' ? { servername, minDays: number(profile.minDays ?? 14, 'certificate lifetime threshold', 0, 3650) } : {}) };
  }
  throw new InputError('Unknown profile type.');
}

function networkProbe(profile) {
  return new Promise((done, reject) => {
    const tls = profile.kind === 'TLS';
    const options = { host: profile.host, port: profile.port };
    const socket = tls
      ? connectTls({ ...options, ...(profile.servername ? { servername: profile.servername } : {}) })
      : createConnection(options);
    const deadline = setTimeout(() => socket.destroy(Object.assign(new Error('Connection timed out.'), { code:'ETIMEDOUT' })), 2500);
    socket.once('error', reject);
    socket.once('close', () => clearTimeout(deadline));
    socket.once(tls ? 'secureConnect' : 'connect', () => {
      try {
        if (!tls) return done({ status: 'Pass', metrics: { connected: true } });
        const certificate = socket.getPeerCertificate();
        const expiry = Date.parse(certificate.valid_to);
        const daysLeft = Math.floor((expiry - Date.now()) / 86400000);
        return done({ status: Number.isFinite(daysLeft) && daysLeft >= profile.minDays ? 'Pass' : 'Fail',
          metrics: { verified: socket.authorized, protocol: socket.getProtocol(), subject: short(certificate.subject?.CN),
            issuer: short(certificate.issuer?.CN), expires: certificate.valid_to, daysLeft } });
      } catch (error) { reject(error); }
      finally { socket.destroy(); }
    });
  });
}

async function check(profile, baseline = false) {
  const started = performance.now();
  try {
    if (profile.kind === 'DNS') {
      const resolver = new Resolver({ timeout: 2500, tries: 1 });
      resolver.setServers([profile.server]);
      const answers = await resolver.resolve4(profile.hostname);
      return { status: answers.includes(profile.expected) ? 'Pass' : 'Fail',
        metrics: { answers: answers.join(', '), ms: Math.round(performance.now() - started) } };
    }
    if (['TLS','TCP'].includes(profile.kind)) {
      const result = await networkProbe(profile);
      result.metrics.ms = Math.round(performance.now() - started);
      return result;
    }
    const samples = [];
    for (let sample = 0; sample < (baseline ? 3 : 1); sample++) {
      if (sample) await new Promise((done) => setTimeout(done, 250));
      const one = performance.now();
      const response = await fetch(profile.url, { method: 'GET', redirect: 'manual', signal: AbortSignal.timeout(2500) });
      await response.body?.cancel();
      samples.push({ statusCode:response.status, ms:Math.round(performance.now() - one) });
    }
    return { status: samples.every(({ statusCode, ms }) => statusCode === profile.status && ms <= profile.maxMs) ? 'Pass' : 'Fail',
      metrics: baseline ? { ms:Math.max(...samples.map((sample) => sample.ms)), samples } : samples[0] };
  } catch (error) {
    return { status: 'Fail', metrics: { error: short(error.cause?.code ?? error.code ?? error.name),
      ms: Math.round(performance.now() - started) } };
  }
}

function imported({ kind, name, reference, evidence }) {
  const target = short(name);
  if (!kinds.includes(kind) || !target || !evidence || Array.isArray(evidence) || typeof evidence !== 'object') {
    throw new InputError('Choose a module and provide a target and a JSON object.');
  }
  const result = { kind, target, source: 'Imported', reference: short(reference), status: 'Recorded', metrics: {} };
  if (['IDS', 'IPS', 'WAF'].includes(kind)) {
    const expected = short(evidence.expected).toLowerCase();
    const isAlert = evidence.event_type === 'alert' && evidence.alert && typeof evidence.alert === 'object';
    const observed = kind === 'IDS' && isAlert ? 'alert' :
      kind === 'IPS' && isAlert ? (evidence.verdict?.action ?? evidence.alert.action) : evidence.observed;
    const action = { allowed: 'allow', blocked: 'block', drop: 'block', pass: 'allow' };
    const raw = short(observed).toLowerCase();
    const decision = kind === 'IPS' && !evidence.verdict && raw === 'allowed' ? '' : (action[raw] ?? raw);
    const allowed = kind === 'IDS' ? ['alert'] : ['allow', 'block'];
    if (!allowed.includes(expected)) throw new InputError(`Expected action must be ${allowed.join(' or ')}.`);
    const eventId = short(String(evidence.eventId ?? evidence.flow_id ?? ''));
    const confirmed = allowed.includes(decision) && Boolean(eventId);
    result.status = confirmed ? (decision === expected ? 'Pass' : 'Fail') : 'Needs review';
    result.metrics = { expected, observed: confirmed ? decision : 'Unconfirmed', eventId,
      eventTimestamp: short(evidence.timestamp) };
  } else if (kind === 'k6') {
    const metrics = evidence.metrics ?? {};
    const requests = metrics.http_reqs?.values?.count ?? metrics.http_reqs?.count;
    const p95 = metrics.http_req_duration?.values?.['p(95)'] ?? metrics.http_req_duration?.['p(95)'];
    const failed = metrics.http_req_failed?.values?.rate ?? metrics.http_req_failed?.value;
    result.metrics = { requests: number(requests, 'request count', 0, Number.MAX_SAFE_INTEGER),
      p95Ms: number(p95, 'p95 latency', 0, 3600000), failureRate: number(failed, 'failure rate', 0, 1) };
  } else if (kind === 'TRex' || kind === 'DPDK') {
    const tx = number(evidence.tx, 'TX packet count', 0, Number.MAX_SAFE_INTEGER);
    const rx = number(evidence.rx, 'RX packet count', 0, Number.MAX_SAFE_INTEGER);
    if (![tx, rx].every(Number.isSafeInteger)) throw new InputError('Packet counts must be integers.');
    result.metrics = { tx, rx, lossPercent: tx && rx <= tx ? Math.round((1 - rx / tx) * 10000) / 100 : null };
    if (!tx || rx > tx) result.status = 'Needs review';
  } else if (kind === 'Capture') {
    result.metrics = { packets: number(evidence.packets, 'packet count', 0, Number.MAX_SAFE_INTEGER),
      protocol: short(evidence.protocol), summary: short(evidence.summary) };
  } else {
    throw new InputError('Run Web and DNS from a saved profile.');
  }
  return result;
}

const csvCell = (value) => {
  const cell = String(value ?? '');
  return '"' + (/^[\s]*[=+@-]|^[\t\r\n]/.test(cell) ? "'" : '') + cell.replaceAll('"', '""') + '"';
};

function captureRequest(path, action) {
  return new Promise((done, reject) => {
    const socket = createConnection(path);
    const chunks = [];
    let bytes = 0;
    socket.setTimeout(2500, () => socket.destroy(new Error('Capture service timed out.')));
    socket.on('connect', () => socket.write(action + '\n'));
    socket.on('data', (chunk) => {
      bytes += chunk.length;
      if (bytes > 512 * 1024) socket.destroy(new Error('Capture response exceeded its limit.'));
      else chunks.push(chunk);
    });
    socket.on('error', reject);
    socket.on('end', () => {
      try { done(JSON.parse(Buffer.concat(chunks).toString('utf8'))); }
      catch (error) { reject(error); }
    });
  });
}

export async function start({ port = 8090, bind = '127.0.0.1', captureSocket, directory = resolve('studio-data'), profiles = {},
  editableHosts = [], captureClients = [], telemetrySource } = {}) {
  if (!privateNetwork.check(bind)) throw new Error('Studio requires a private or loopback IPv4 bind address.');
  await mkdir(directory, { recursive: true, mode: 0o700 });
  const configured = Object.entries(profiles).map(([id, profile]) => ({ ...readProfile(id, profile), builtIn: true }));
  const targetsPath = join(directory, 'targets.json');
  let saved = JSON.parse(await readFile(targetsPath, 'utf8').catch((error) => {
    if (error.code !== 'ENOENT') throw error;
    return '[]';
  })).map((profile) => readProfile(profile.id, profile));
  let savingTarget = false;
  const html = await readFile(new URL('./index.html', import.meta.url));
  let running = false;
  let measuring = false;
  async function list() {
    const names = (await readdir(directory)).filter((name) => /^[0-9a-f-]{36}\.json$/.test(name));
    const runs = await Promise.all(names.map(async (name) => JSON.parse(await readFile(join(directory, name), 'utf8'))));
    return runs.sort((a, b) => b.at.localeCompare(a.at) || b.id.localeCompare(a.id));
  }
  async function save(data) {
    const run = { id: randomUUID(), at: new Date().toISOString(), ...data };
    const temp = join(directory, run.id + '.tmp');
    await writeFile(temp, JSON.stringify(run), { flag: 'wx', mode: 0o600 });
    await rename(temp, join(directory, run.id + '.json'));
    return run;
  }
  const server = createServer(async (req, res) => {
    const send = (code, payload, type = 'application/json; charset=utf-8', headers = {}) => {
      res.writeHead(code, { 'Content-Type': type, 'X-Content-Type-Options': 'nosniff',
        'Cache-Control': 'no-store', 'Content-Security-Policy': "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'",
        ...headers });
      res.end(type.startsWith('application/json') ? JSON.stringify(payload) : payload);
    };
    const host = req.headers.host;
    const address = server.address();
    const allowedHosts = address.address === '127.0.0.1' ? ['localhost', address.address] : [address.address];
    if (!allowedHosts.some((name) => host === `${name}:${address.port}`)) return send(403, { error: 'Open Studio at its configured address.' });
    try {
      if (req.method === 'GET') {
        if (req.url === '/') return send(200, html, 'text/html; charset=utf-8');
        if (req.url === '/api/profiles') return send(200, [...configured, ...saved]);
        if (req.url === '/api/target-policy') return send(200, { hosts:editableHosts });
        if (req.url === '/api/telemetry') return send(200, await readTelemetry(telemetrySource));
        if (req.url === '/api/runs') return send(200, (await list()).slice(0, 200));
        if (req.url === '/reports.json') return send(200, await list(), undefined,
          { 'Content-Disposition': 'attachment; filename="netguard-runs.json"' });
        if (req.url === '/reports.csv') {
          const rows = (await list()).map((r) => [r.id, r.at, r.kind, r.target, r.source, r.status, r.reference,
            JSON.stringify(r.metrics), JSON.stringify(r.profile ?? null)]);
          rows.unshift(['Run ID', 'UTC', 'Module', 'Target', 'Source', 'Result', 'Evidence reference', 'Metrics', 'Profile']);
          return send(200, rows.map((row) => row.map(csvCell).join(',')).join('\r\n') + '\r\n',
            'text/csv; charset=utf-8', { 'Content-Disposition': 'attachment; filename="netguard-runs.csv"' });
        }
        const match = /^\/api\/runs\/([0-9a-f-]{36})$/.exec(req.url);
        if (match) {
          const raw = await readFile(join(directory, match[1] + '.json'), 'utf8').catch((error) => {
            if (error.code !== 'ENOENT') throw error;
          });
          return raw ? send(200, JSON.parse(raw)) : send(404, { error: 'Run not found.' });
        }
      }
      if (req.method === 'POST' && ['/api/check', '/api/import', '/api/targets', '/api/telemetry/measure'].includes(req.url)) {
        if (req.headers.origin !== `http://${host}` || req.headers['x-netguard'] !== 'studio'
          || req.headers['content-type']?.split(';')[0] !== 'application/json') {
          return send(403, { error: 'Open the Studio page to submit a run.' });
        }
        let size = 0;
        const chunks = [];
        for await (const chunk of req.iterator({ destroyOnReturn: false })) {
          size += chunk.length;
          if (size > MAX_BODY) {
            req.resume();
            return send(413, { error: 'Input exceeds 256 KiB.' }, undefined, { Connection: 'close' });
          }
          chunks.push(chunk);
        }
        const body = JSON.parse(Buffer.concat(chunks).toString('utf8'));
        if (!body || typeof body !== 'object' || Array.isArray(body)) throw new InputError('Expected a JSON object.');
        if (req.url === '/api/telemetry/measure') {
          if (measuring) return send(409, { error:'A port measurement is already running.' });
          measuring = true;
          try {
            const before = await readTelemetry(telemetrySource);
            if (!before.ok || before.stale || ![0,1].every((id) => before.ports.some((row) => row.id === id))) {
              return send(503, { error:'Ports 0 and 1 need fresh TRex data before measuring.' });
            }
            await new Promise((done) => setTimeout(done, 5000));
            const after = await readTelemetry(telemetrySource);
            if (!after.ok || after.stale || after.timestamp <= before.timestamp) {
              return send(503, { error:'TRex stopped reporting fresh counters during the measurement.' });
            }
            const ports = [0,1].map((id) => {
              const start = before.ports.find((row) => row.id === id);
              const end = after.ports.find((row) => row.id === id);
              const delta = (field) => {
                const a = start?.[field], b = end?.[field];
                return Number.isSafeInteger(a) && Number.isSafeInteger(b) && b >= a ? b - a : null;
              };
              return { id, tx:delta('opackets'), rx:delta('ipackets'), txErrors:delta('oerrors'), rxErrors:delta('ierrors') };
            });
            const measured = ports.every(({ tx,rx }) => tx !== null && rx !== null) && ports.some(({ tx,rx }) => tx || rx);
            return send(201, await save({ kind:'TRex',target:'Port 0 and Port 1',source:'Live',
              status:measured ? 'Recorded' : 'Needs review',
              metrics:{ durationSeconds:Number((after.timestamp-before.timestamp).toFixed(2)), ports,
                note:measured ? 'Port counter changes include all traffic seen during this window.' :
                  'No traffic was seen or counters reset during the measurement.' } }));
          } finally { measuring = false; }
        }
        if (req.url === '/api/targets') {
          if (savingTarget) return send(409, { error:'Another target change is in progress.' });
          const existing = saved.find(({ id }) => id === body.id);
          if (body.id && !existing) return send(404, { error:'Editable target not found.' });
          const next = saved.filter(({ id }) => id !== body.id);
          if (body.remove === true && !existing) throw new InputError('Select a target to remove.');
          if (body.remove !== true) {
            if (next.length >= 30) throw new InputError('The 30-target limit has been reached.');
            const profile = readProfile(existing?.id ?? randomUUID(), body);
            const host = profile.url ? new URL(profile.url).hostname : profile.server ?? profile.host;
            if (!editableHosts.includes(host)) throw new InputError('Choose a lab address approved by the server operator.');
            next.push(profile);
          }
          savingTarget = true;
          try {
            const temp = join(directory, 'targets-' + randomUUID() + '.tmp');
            await writeFile(temp, JSON.stringify(next), { flag:'wx', mode:0o600 });
            await rename(temp, targetsPath);
            saved = next;
            return send(200, [...configured, ...saved]);
          } finally { savingTarget = false; }
        }
        if (req.url === '/api/import') return send(201, await save(imported(body)));
        const profile = [...configured, ...saved].find(({ id }) => id === body.id);
        if (!profile) throw new InputError('Select a saved profile.');
        if (running) return send(409, { error: 'A health check is already running.' });
        running = true;
        try {
          const outcome = await check(profile, body.baseline === true);
          const { builtIn, ...snapshot } = profile;
          return send(201, await save({ kind:profile.kind, target:profile.name, source:'Live', profile:snapshot, ...outcome }));
        } finally {
          running = false;
        }
      }
      const liveAction = new Map([['/api/live-capture','status'],['/api/live-capture/start','start'],
        ['/api/live-capture/pause','pause'],['/api/live-capture/resume','resume'],['/api/live-capture/stop','stop'],
        ['/live-capture.pcap','export']]).get(req.url);
      if (liveAction && req.method === (['status','export'].includes(liveAction) ? 'GET' : 'POST')) {
        if (captureClients.length && !captureClients.includes(req.socket.remoteAddress)) {
          return send(403, { error:'Live capture is limited to approved lab workstations.' });
        }
        if (!['status','export'].includes(liveAction) && (req.headers.origin !== `http://${host}` || req.headers['x-netguard'] !== 'studio')) {
          return send(403, { error: 'Open the Studio page to control live capture.' });
        }
        if (!captureSocket) return send(503, { error: 'Live capture is disabled on this Studio server.' });
        try {
          const response = await captureRequest(captureSocket, liveAction);
          if (liveAction === 'export') {
            if (!response.count) return send(404, { error:'Capture some packets before exporting.' });
            return send(200, Buffer.from(response.pcap, 'base64'), 'application/vnd.tcpdump.pcap',
              { 'Content-Disposition':'attachment; filename="netguard-live-headers.pcap"' });
          }
          return send(200, response);
        } catch {
          return send(503, { error: 'The live capture service is unavailable.' });
        }
      }
      return send(404, { error: 'Page not found.' });
    } catch (error) {
      if (error instanceof InputError || error instanceof SyntaxError) return send(400, { error: error.message });
      console.error(error);
      return send(500, { error: 'Studio could not complete this request.' });
    }
  });
  server.requestTimeout = 10000;
  await new Promise((done, reject) => {
    server.once('error', reject);
    server.listen(port, bind, done);
  });
  return server;
}

async function readTelemetry(source) {
  if (!source) return { configured:false, ports:[] };
  try {
    let input;
    if (source.startsWith('http://')) {
      const url = new URL(source);
      if (!privateNetwork.check(url.hostname) || url.username || url.password) throw new Error('Invalid feed');
      const response = await fetch(url, { redirect:'error', signal:AbortSignal.timeout(1200) });
      if (!response.ok || !response.body) throw new Error('Unavailable feed');
      const chunks = [];
      let bytes = 0;
      for await (const chunk of response.body) {
        bytes += chunk.length;
        if (bytes > 64 * 1024) throw new Error('Oversized feed');
        chunks.push(chunk);
      }
      input = Buffer.concat(chunks).toString('utf8');
    } else {
      const contents = await readFile(source);
      if (contents.length > 64 * 1024) throw new Error('Oversized feed');
      input = contents.toString('utf8');
    }
    const value = JSON.parse(input);
    if (!Number.isFinite(value.timestamp) || !Array.isArray(value.ports)) throw new Error('Invalid feed');
    const fields = ['tx_pps','rx_pps','opackets','ipackets','oerrors','ierrors','tx_bps','rx_bps'];
    const ports = value.ports.slice(0, 16).filter((row) => Number.isSafeInteger(row?.id)).map((row) => ({
      id:row.id, ...Object.fromEntries(fields.map((field) => [field,
        Number.isFinite(row[field]) && row[field] >= 0 ? row[field] : null]))
    }));
    const age = Date.now() / 1000 - value.timestamp;
    return { configured:true, ok:value.ok === true, stale:age > 15 || age < -15, timestamp:value.timestamp, ports };
  } catch { return { configured:true, ok:false, ports:[] }; }
}

if (process.argv[1] && resolve(process.argv[1]) === resolve(import.meta.filename)) {
  const profiles = process.env.NETGUARD_PROFILES
    ? JSON.parse(await readFile(process.env.NETGUARD_PROFILES, 'utf8')) : {};
  const server = await start({ profiles, port: Number(process.env.NETGUARD_PORT ?? 8090),
    bind: process.env.NETGUARD_BIND, captureSocket: process.env.NETGUARD_CAPTURE_SOCKET,
    editableHosts: (process.env.NETGUARD_EDITABLE_HOSTS ?? '').split(',').map((host) => host.trim()).filter(Boolean),
    captureClients: (process.env.NETGUARD_CAPTURE_CLIENTS ?? '').split(',').map((host) => host.trim()).filter(Boolean),
    telemetrySource: process.env.NETGUARD_TELEMETRY });
  console.log(`NetGuard Studio at http://${server.address().address}:${server.address().port}`);
}
