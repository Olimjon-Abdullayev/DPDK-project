import test from "node:test";
import assert from "node:assert/strict";
import {validate, approvedRun} from "./web/profile.mjs";
const p={name:"Baseline",protocol:"UDP",src_ip:"192.0.2.10",dst_ip:"192.0.2.20",src_mac:"02:00:00:00:00:01",dst_mac:"02:00:00:00:00:02",src_port:"12345",dst_port:"80",frame_bytes:"128",vlan:"",rate_unit:"pps",rate:"100",tx_port:"0",rx_port:"1",duration_mode:"timed",duration:"30"};
test("baseline PPS and L1 math",()=>{const r=validate(p);assert.equal(r.pps,100);assert.equal(r.l1_mbps,.1184);assert.equal(r.profile.duration,30)});
test("Mbps conversion",()=>assert.equal(validate({...p,rate_unit:"mbps",rate:"1.024"}).pps,1000));
test("timed ICMP and reject continuous",()=>{const r=validate({...p,protocol:"ICMP"});assert.equal(r.profile.src_port,null);assert.throws(()=>validate({...p,duration_mode:"continuous"}));});
for(const bad of [{src_ip:"999.0.0.1"},{dst_mac:"bad"},{rate:"0"},{rate:"Infinity"},{vlan:"4095"},{frame_bytes:"63"},{rx_port:"0"},{src_port:"65536"},{duration:"0"}])test("reject "+JSON.stringify(bad),()=>assert.throws(()=>validate({...p,...bad})));

test("accept a 64-byte VLAN-tagged IPv4 TCP frame", () => {
  const { profile } = validate({ ...p, protocol: "TCP", frame_bytes: "64", vlan: "1" });
  assert.equal(profile.frame_bytes, 64);
  assert.equal(profile.vlan, 1);
});


const approved = {router: validate(p).profile};
test("builder resolves exact approved link",()=>assert.deepEqual(approvedRun(validate(p),approved,"router"),{profile:"router",protocol:"UDP",pps:100,seconds:30,frame_bytes:128}));
test("builder rejects unmatched destination",()=>assert.throws(()=>approvedRun(validate({...p,dst_ip:"192.0.2.99"}),approved)));
test("TCP and ICMP bounded, ICMP ignores transport fields",()=>{
  assert.equal(approvedRun(validate({...p,protocol:"ICMP"}),approved).protocol,"ICMP");
  assert.throws(()=>approvedRun(validate({...p,protocol:"TCP",rate:"101"}),approved));
});
test("builder floors Mbps conversion",()=>assert.equal(approvedRun(validate({...p,rate_unit:"mbps",rate:"0.1001"}),approved).pps,97));
