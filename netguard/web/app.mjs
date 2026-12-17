import {validate} from "./profile.mjs";
import {downloadJson, setupBenchmarks} from "./benchmarks.mjs";
const $=id=>document.getElementById(id);
const fmt=v=>Number.isFinite(v)?v.toLocaleString("en-US",{maximumFractionDigits:2}):"—";
const form=$("profile");
let mode="recorded", history=[], epoch=0, busy=false;
const recorded={ports:[{id:0,tx_pps:99810,rx_pps:498.71,opackets:5735056,ipackets:237331,oerrors:0,ierrors:0,tx_bps:51100000},{id:1,tx_pps:499.2,rx_pps:499.1,opackets:237605,ipackets:237605,oerrors:0,ierrors:0,tx_bps:255590}]};
function render(data,append=false){
  const ports=data.ports;
  const sum=key=>ports.every(p=>Number.isFinite(p[key]))?ports.reduce((a,p)=>a+p[key],0):NaN;
  const tx=sum("tx_pps"),rx=sum("rx_pps");
  $("tx").textContent=fmt(tx);$("rx").textContent=fmt(rx);$("errors").textContent=fmt(sum("oerrors"));$("bps").textContent=fmt(sum("tx_bps")/1e6);
  $("portrows").replaceChildren(...ports.map(p=>{const tr=document.createElement("tr");for(const k of ["id","tx_pps","rx_pps","opackets","ipackets","oerrors","ierrors"]){const td=document.createElement("td");td.textContent=fmt(p[k]);tr.append(td)}return tr}));
  if(append&&Number.isFinite(tx)&&Number.isFinite(rx)){history.push([tx,rx]);history=history.slice(-60)} draw();
}
function draw(){
  const max=Math.max(1,...history.flat());$("scale").textContent=history.length?fmt(max)+" PPS":"";
  $("axis-mid").textContent=history.length?fmt(max/2):"";
  $("chart-empty").hidden=history.length>0;
  $("chart-empty").textContent=mode==="live"?"Waiting for a live sample…":"Recorded snapshot only — no historical time series.";
  for(const [id,i] of [["txline",0],["rxline",1]]){$(id).setAttribute("points",history.map((x,j)=>(40+j*660/Math.max(1,history.length-1))+","+(205-x[i]*180/max)).join(" "))}
}
function empty(){history=[];render({ports:[]});for(const id of ["tx","rx","errors","bps"])$(id).textContent="—";}
function setMode(next){mode=next;epoch++;history=[];$("status").dataset.state=next==="live"?"connecting":"recorded";draw();$("mode").textContent=next==="live"?"Local telemetry":"Recorded benchmark";$("live").textContent=next==="live"?"Show recorded data":"Connect local telemetry";if(next==="live"){empty();$("status").textContent="Connecting…";$("chartdesc").textContent="Last 60 successful samples.";poll()}else{render(recorded);$("status").textContent="Recorded TRex measurements · not live";$("chartdesc").textContent="No recorded time series. Live sampling requires a local installation."}}
async function poll(){
  if(mode!=="live"||busy)return;busy=true;const ticket=epoch;
  try{
    const response=await fetch("api/telemetry",{cache:"no-store",signal:AbortSignal.timeout(4000)});
    if(!response.ok||!response.headers.get("Content-Type")?.includes("application/json"))throw new Error("Collector unavailable");
    const d=await response.json();
    if(ticket!==epoch||mode!=="live")return;
    if(!d.ok||!Array.isArray(d.ports)||!d.ports.length||!Number.isFinite(d.timestamp)||Math.abs(Date.now()/1000-d.timestamp)>10)throw new Error("Collector unavailable or stale");
    $("status").dataset.state="live";
    $("status").textContent="Live · "+new Date(d.timestamp*1000).toLocaleTimeString();
    render(d,true);
  }catch(e){if(ticket===epoch&&mode==="live"){empty();$("status").dataset.state="offline";$("status").textContent="Offline · "+e.message}}
  finally{busy=false}
}
$("live").addEventListener("click",()=>setMode(mode==="live"?"recorded":"live"));
setInterval(poll,1000);
function readForm(){
  const protocol=form.elements.protocol.value, continuous=form.elements.duration_mode.value==="continuous";
  for(const name of ["src_port","dst_port"])form.elements[name].disabled=protocol==="ICMP";
  form.elements.duration.disabled=continuous;
  form.elements.frame_bytes.max=form.elements.vlan.value?1522:1518;
  return validate(Object.fromEntries(new FormData(form)));
}
function preview(){try{const v=readForm();$("estimate").textContent=fmt(v.pps)+" PPS";$("wire").textContent=fmt(v.l1_mbps)+" Mbps";$("formerror").textContent=""}catch(e){$("estimate").textContent="—";$("wire").textContent="—";$("formerror").textContent=e.message}}
form.addEventListener("input",preview);form.addEventListener("change",preview);form.addEventListener("reset",()=>setTimeout(preview,0));
form.addEventListener("submit", event => {
  event.preventDefault();
  try {
    downloadJson(readForm().profile, "netguard-profile.json");
  } catch (error) {
    $("formerror").textContent = error.message;
  }
});

const profileFile = $("profile-file");
$("import-profile").addEventListener("click", () => profileFile.click());
profileFile.addEventListener("change", async () => {
  const file = profileFile.files[0];
  profileFile.value = "";
  if (!file) return;
  try {
    if (file.size > 32768) throw new Error("Profile JSON exceeds 32 KB.");
    const raw = JSON.parse(await file.text());
    if (!raw || raw.schema_version !== 1 || typeof raw.name !== "string") {
      throw new Error("Select a NetGuard version 1 profile.");
    }
    const { profile } = validate(raw);
    for (const input of form.querySelectorAll("[name]")) {
      input.value = profile[input.name] ?? input.defaultValue ?? "";
    }
    form.elements.vlan.value = profile.vlan ?? "";
    preview();
    form.dispatchEvent(new Event("change"));
  } catch (error) {
    $("formerror").textContent = error.message;
  }
});

setMode("recorded");preview();
const links=[...document.querySelectorAll("nav a")];
function syncNav(){
  const current=location.hash || "#overview";
  for(const link of links){if(link.hash===current)link.setAttribute("aria-current","location");else link.removeAttribute("aria-current")}
}
window.addEventListener("hashchange",syncNav);syncNav();
setupBenchmarks({ getBuilder: readForm, updateBuilderPreview: preview, onLocal: () => {
  $("live").hidden = false;
  setMode("live");
}});

