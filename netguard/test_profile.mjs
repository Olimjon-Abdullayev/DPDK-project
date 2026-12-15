import test from "node:test";
import assert from "node:assert/strict";
import {validate} from "./web/profile.mjs";
const p={name:"Baseline",protocol:"UDP",src_ip:"192.0.2.10",dst_ip:"192.0.2.20",src_mac:"02:00:00:00:00:01",dst_mac:"02:00:00:00:00:02",src_port:"12345",dst_port:"80",frame_bytes:"128",vlan:"",rate_unit:"pps",rate:"100",tx_port:"0",rx_port:"1",duration_mode:"timed",duration:"30"};
test("baseline PPS and L1 math",()=>{const r=validate(p);assert.equal(r.pps,100);assert.equal(r.l1_mbps,.1184);assert.equal(r.profile.duration,30)});
test("Mbps conversion",()=>assert.equal(validate({...p,rate_unit:"mbps",rate:"1.024"}).pps,1000));
test("continuous ICMP",()=>{const r=validate({...p,protocol:"ICMP",duration_mode:"continuous"});assert.equal(r.profile.duration,null);assert.equal(r.profile.src_port,null)});
for(const bad of [{src_ip:"999.0.0.1"},{dst_mac:"bad"},{rate:"0"},{rate:"Infinity"},{vlan:"4095"},{frame_bytes:"63"},{rx_port:"0"},{src_port:"65536"},{duration:"0"}])test("reject "+JSON.stringify(bad),()=>assert.throws(()=>validate({...p,...bad})));

test("accept a 64-byte VLAN-tagged IPv4 TCP frame", () => {
  const { profile } = validate({ ...p, protocol: "TCP", frame_bytes: "64", vlan: "1" });
  assert.equal(profile.frame_bytes, 64);
  assert.equal(profile.vlan, 1);
});
