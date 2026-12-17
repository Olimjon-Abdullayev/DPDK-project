import {approvedRun} from "./profile.mjs";
function downloadJson(data, filename) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2) + "\n"],
    { type: "application/json" }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export { downloadJson };

export function setupBenchmarks({onLocal = () => {}, getBuilder, updateBuilderPreview = () => {}} = {}) {
  if (document.documentElement.dataset.demo === "true") {
    document.getElementById("link-status").textContent="Public read-only demo · Install NetGuard locally to run authorized tests.";
    return;
  }
  const form = document.getElementById("run-form");
  const button = form.querySelector("button");
  const status = document.getElementById("run-status");
  const linkStatus = document.getElementById("link-status");
  const rows = document.getElementById("run-rows");
  const table = document.getElementById("report-table");
  let hasRun = false;
  let submitting = false;
  let reportsShown;
  let timer;
  let local = false;
  let profiles = {};
  const select = document.getElementById("device-profile");
  const builder = document.getElementById("profile");
  const builderSelect = document.getElementById("builder-device");
  const builderButton = document.getElementById("builder-run");
  const builderStatus = document.getElementById("builder-status");
  const builderConfirm = document.getElementById("builder-authorized");
  const builderLinkStatus = document.getElementById("builder-link-status");
  let connected = false, running = false, builderRunId = null;
  function updateBuilder() {
    try {
      const values = approvedRun(getBuilder(), profiles, builderSelect.value);
      builderLinkStatus.textContent = "Approved: " + values.profile + " · Actual rate: " + values.pps + " PPS · " + values.seconds + " s";
      builderButton.disabled = !connected || running || submitting || !builderConfirm.checked;
      return values;
    } catch (error) {
      builderLinkStatus.textContent = error.message;
      builderButton.disabled = true;
      return null;
    }
  }
  function loadBuilder() {
    const link = profiles[builderSelect.value];
    if (!link) return;
    for (const key of ["src_ip","dst_ip","src_mac","dst_mac","src_port","dst_port","tx_port","rx_port","vlan"])
      builder.elements[key].value = link[key] ?? "";
    builder.elements.name.value = builderSelect.value;
    builderConfirm.checked = false;
    updateBuilderPreview();
    updateBuilder();
  }
  builderSelect.addEventListener("change", loadBuilder);
  function builderChanged(event) {
    if (event.target !== builderConfirm) builderConfirm.checked = false;
    updateBuilder();
  }
  builder.addEventListener("input", builderChanged);
  builder.addEventListener("change", builderChanged);
  builder.addEventListener("reset", () => setTimeout(updateBuilder, 0));
  builderButton.addEventListener("click", () => {
    if (!builder.reportValidity() || builderButton.disabled || !builderConfirm.checked) return;
    const values = updateBuilder();
    if (values) submitValues(values, builderStatus, true);
  });
  function showLink() {
    const link = profiles[select.value];
    if (!link) return;
    form.elements.frame_bytes.max = link.vlan ? 1522 : 1518;
    const topology = document.getElementById("topology");
    topology.replaceChildren();
    for (const [title, detail] of [["TRex TX " + link.tx_port, link.src_ip], ["System under test", select.value], ["TRex RX " + link.rx_port, link.dst_ip]]) {
      const item = document.createElement("div");
      const label = document.createElement("strong");
      label.textContent = title;
      const caption = document.createElement("span");
      caption.textContent = detail;
      item.append(label, caption);
      topology.append(item);
    }
    const protocol = form.elements.protocol.value;
    form.elements.pps.max = protocol === "UDP" ? 1000 : 100;
    const ports = protocol !== "ICMP";
    linkStatus.textContent = protocol + " · " + link.src_ip + (ports ? ":" + link.src_port : "") + " → " + link.dst_ip + (ports ? ":" + link.dst_port : "");
  }
  select.addEventListener("change", showLink);
  form.elements.protocol.addEventListener("change", showLink);

  function showReports(reports) {
    const serialized = JSON.stringify(reports);
    if (serialized === reportsShown) return;
    reportsShown = serialized;
    rows.replaceChildren(...reports.map(report => {
      const tx = report.counters?.find(port => port.id === report.link.tx_port);
      const rx = report.counters?.find(port => port.id === report.link.rx_port);
      const row = document.createElement("tr");
      const ratio = Number.isFinite(tx?.opackets) && tx.opackets > 0 && Number.isFinite(rx?.ipackets)
        ? (100*rx.ipackets/tx.opackets).toFixed(1)+"%" : "—";
      const values = [new Date(report.started * 1000).toLocaleString(), report.profile ?? "default", report.protocol ?? "UDP", report.status,
        report.pps, report.seconds + " s", tx?.opackets ?? "—", rx?.ipackets ?? "—", ratio];
      for (const [index,value] of values.entries()) {
        const cell=row.insertCell();
        if(index===3){const badge=document.createElement("span");badge.className="run-pill";badge.dataset.state=report.status;badge.textContent=value;cell.append(badge)}else cell.textContent=value;
      }
      const download = document.createElement("button");
      download.type = "button";
      download.textContent = "JSON";
      download.setAttribute("aria-label", "Download report for " + values[0]);
      download.addEventListener("click", () => downloadJson(report, "netguard-" + report.id + ".json"));
      row.insertCell().append(download);
      return row;
    }));
    table.hidden = reports.length === 0;
    const latest=reports[0];
    const summary=document.getElementById("last-run");
    summary.hidden=!latest;
    if(latest){
      const tx=latest.counters?.find(p=>p.id===latest.link.tx_port)?.opackets;
      const rx=latest.counters?.find(p=>p.id===latest.link.rx_port)?.ipackets;
      const ratio=Number.isFinite(tx)&&tx>0&&Number.isFinite(rx)?(100*rx/tx).toFixed(1)+"%":"—";
      summary.replaceChildren();
      for(const [label,value] of [["Latest TX packets",tx??"—"],["Latest RX packets",rx??"—"],["RX/TX counter ratio",ratio]]){
        const item=document.createElement("div");const caption=document.createElement("small");caption.textContent=label;
        const metric=document.createElement("strong");metric.textContent=value;item.append(caption,metric);summary.append(item);
      }
    }
  }

  async function refresh() {
    clearTimeout(timer);
    try {
      const response = await fetch("./api/benchmarks", { cache: "no-store", signal: AbortSignal.timeout(4000) });
      if (response.status === 404 || (response.ok && !response.headers.get("Content-Type")?.includes("application/json"))) {
        if(local) throw new Error("Local service returned an unexpected page.");
        linkStatus.textContent = "Recorded demo · Use a local NetGuard installation to run benchmarks and save reports.";
        return;
      }
      if (!response.ok) throw new Error("The local benchmark service is unavailable.");
      const data = await response.json();
      if (!data.local) throw new Error("Invalid local service response.");
      const { link, reports } = data;
      connected = true;
      running = reports.some(report => report.status === "running");
      if (!local) { local = true; onLocal(); }
      document.getElementById("csv").hidden = false;
      showReports(reports);
      if (JSON.stringify(profiles) !== JSON.stringify(data.profiles)) {
        const first = Object.keys(profiles).length === 0;
        profiles = data.profiles;
        const previousBuilder = builderSelect.value;
        builderSelect.replaceChildren(...Object.keys(profiles).map(name => new Option(name, name)));
        if (profiles[previousBuilder]) builderSelect.value = previousBuilder;
        if (first && Object.keys(profiles).length) loadBuilder();
        const prev = select.value;
        select.replaceChildren(...Object.keys(profiles).map(name => new Option(name, name)));
        if (profiles[prev]) select.value = prev;
      }
      document.getElementById("builder-local").hidden = !link;
      document.getElementById("builder-execute").hidden = !link;
      updateBuilder();
      if (builderRunId) {
        const report = reports.find(r => r.id === builderRunId);
        if (report) builderStatus.textContent = report.status === "running" ? "Benchmark running…" : "Benchmark " + report.status + (report.error ? ": " + report.error : ". View reports for counters.");
      }
      if (!link) {
        form.hidden = true;
        linkStatus.textContent = "Start the local dashboard with a link configuration to enable benchmarks.";
        return;
      }
      form.hidden = false;
      showLink();
      button.disabled = submitting || running;
      showReports(reports);
      if (!submitting) {
        const latest = reports[0];
        if (latest?.status === "running") status.textContent = "Benchmark running…";
        else if (latest?.error) status.textContent = latest.error;
        else if (latest) status.textContent = "Reports show port counter deltas; RX/TX is not a per-flow loss measurement.";
        else status.textContent = "Run a benchmark to create the first report.";
      }
      timer = setTimeout(refresh, 1500);
    } catch (error) {
      if (!local) { linkStatus.textContent = "Recorded demo · Local installation required for live benchmarks."; return; }
      if (hasRun) status.textContent = "Benchmark service disconnected. Reconnecting…";
      else linkStatus.textContent = "The local benchmark service is unavailable.";
      button.disabled = true;
      connected = false; updateBuilder();
      timer = setTimeout(refresh, 3000);
    }
  }

  async function submitValues(values, target, fromBuilder = false) {
    if (!connected || running || submitting) return;
    submitting = true;
    button.disabled = true;
    builderButton.disabled = true;
    clearTimeout(timer);
    target.textContent = "Starting benchmark…";
    try {
      const response = await fetch("./api/benchmarks", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(values),
        signal: AbortSignal.timeout(5000),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "Benchmark rejected.");
      hasRun = true;
      running = true;
      if (fromBuilder) builderRunId = data.id;
      document.getElementById("authorized").checked = false;
      builderConfirm.checked = false;
      target.textContent = "Benchmark running…";
    } catch (error) {
      target.textContent = error.message;
      if (fromBuilder) builderRunId = null;
    } finally {
      submitting = false;
      updateBuilder();
      timer = setTimeout(refresh, 1500);
    }
  }
  form.addEventListener("submit", event => {
    event.preventDefault();
    if (button.disabled) return;
    const values = Object.fromEntries(Array.from(new FormData(form), ([key, value]) =>
      [key, ["profile","protocol"].includes(key) ? value : Number(value)]));
    submitValues(values, status);
  });

  refresh();
}

