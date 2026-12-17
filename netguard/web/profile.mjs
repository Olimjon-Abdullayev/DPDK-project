export function validate(raw) {
  const ip = s => typeof s === "string" && /^(0|[1-9][0-9]{0,2})(\.(0|[1-9][0-9]{0,2})){3}$/.test(s) && s.split(".").every(n => Number(n)<=255);
  const mac = s => typeof s === "string" && /^([0-9a-f]{2}:){5}[0-9a-f]{2}$/i.test(s);
  const integer = (v,min,max) => v!=="" && v!=null && Number.isInteger(Number(v)) && Number(v)>=min && Number(v)<=max;
  const fail = msg => {throw new Error(msg)};
  const p={...raw};
  if(!p.name?.trim() || p.name.length>64) fail("Enter a profile name (1–64 characters).");
  if(!["UDP","TCP","ICMP"].includes(p.protocol)) fail("Unsupported protocol.");
  if(!ip(p.src_ip)||!ip(p.dst_ip)) fail("Enter valid IPv4 addresses.");
  if(!mac(p.src_mac)||!mac(p.dst_mac)) fail("Enter valid colon-separated MAC addresses.");
  if(p.protocol!=="ICMP" && (!integer(p.src_port,1,65535)||!integer(p.dst_port,1,65535))) fail("Transport ports must be 1–65535.");
  if(!integer(p.frame_bytes,64,p.vlan?1522:1518)) fail("Frame size is outside supported Ethernet limits.");
  const header=14+20+(p.protocol==="TCP"?20:8)+4+(p.vlan?4:0);
  if(Number(p.frame_bytes)<header) fail("Frame is too small for selected protocol and VLAN headers.");
  if(p.vlan && !integer(p.vlan,1,4094)) fail("VLAN ID must be 1–4094.");
  if(!["pps","mbps"].includes(p.rate_unit)||!p.rate||!Number.isFinite(Number(p.rate))||Number(p.rate)<=0) fail("Enter a positive finite rate.");
  if(!integer(p.tx_port,0,255)||!integer(p.rx_port,0,255)||Number(p.tx_port)===Number(p.rx_port)) fail("Choose distinct TX and RX port IDs.");
  if(p.duration_mode!=="timed") fail("Only timed tests are supported.");
  if(p.duration_mode==="timed"&&!integer(p.duration,1,60)) fail("Duration must be 1–60 seconds.");
  for(const k of ["frame_bytes","rate","tx_port","rx_port"]) p[k]=Number(p[k]);
  p.vlan=p.vlan?Number(p.vlan):null;
  p.src_port=p.protocol==="ICMP"?null:Number(p.src_port);
  p.dst_port=p.protocol==="ICMP"?null:Number(p.dst_port);
  p.duration=p.duration_mode==="timed"?Number(p.duration):null;
  p.schema_version=1;
  const pps=p.rate_unit==="pps"?p.rate:p.rate*1e6/(p.frame_bytes*8);
  if(!Number.isFinite(pps)||!Number.isFinite(pps*(p.frame_bytes+20)*8/1e6)) fail("Rate is too large.");
  return {profile:p,pps,l1_mbps:pps*(p.frame_bytes+20)*8/1e6};
}

// The builder cannot create execution authorization: it must match a locally
// approved profile. The server receives only the profile ID, never raw addresses.
export function approvedRun(result, profiles, preferred) {
  const p = result.profile;
  const keys = ["src_ip","dst_ip","src_mac","dst_mac","tx_port","rx_port","vlan",
    ...(p.protocol === "ICMP" ? [] : ["src_port","dst_port"])];
  const normal = (key, value) => key.endsWith("_mac") ? String(value).toLowerCase() : value ?? null;
  const matches = Object.keys(profiles).filter(name =>
    keys.every(k => normal(k,p[k]) === normal(k,profiles[name][k])));
  const profile = matches.includes(preferred) ? preferred : matches[0];
  if (!profile) throw new Error("Addresses, MACs, VLAN and ports must match an approved lab link. Load one or ask the local administrator to configure another.");
  const pps = Math.floor(result.pps);
  const max = p.protocol === "UDP" ? 1000 : 100;
  if (pps < 1 || pps > max) throw new Error("Choose 1–" + max + " PPS for " + p.protocol + ".");
  return {profile, protocol:p.protocol, pps, seconds:p.duration, frame_bytes:p.frame_bytes};
}
