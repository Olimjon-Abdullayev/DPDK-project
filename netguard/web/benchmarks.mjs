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

export function setupBenchmarks({onLocal = () => {}} = {}) {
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
    linkStatus.textContent = `UDP · ${link.src_ip}:${link.src_port} → ${link.dst_ip}:${link.dst_port}`;
  }
  select.addEventListener("change", showLink);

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
      const values = [new Date(report.started * 1000).toLocaleString(), report.profile ?? "default", report.status,
        report.pps, report.seconds + " s", tx?.opackets ?? "—", rx?.ipackets ?? "—", ratio];
      for (const [index,value] of values.entries()) {
        const cell=row.insertCell();
        if(index===2){const badge=document.createElement("span");badge.className="run-pill";badge.dataset.state=report.status;badge.textContent=value;cell.append(badge)}else cell.textContent=value;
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
      if (!local) { local = true; onLocal(); }
      document.getElementById("csv").hidden = false;
      showReports(reports);
      if (JSON.stringify(profiles) !== JSON.stringify(data.profiles)) {
        profiles = data.profiles;
        const prev = select.value;
        select.replaceChildren(...Object.keys(profiles).map(name => new Option(name, name)));
        if (profiles[prev]) select.value = prev;
      }
      if (!link) {
        form.hidden = true;
        linkStatus.textContent = "Start the local dashboard with a link configuration to enable benchmarks.";
        return;
      }
      form.hidden = false;
      showLink();
      button.disabled = submitting || reports.some(report => report.status === "running");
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
      timer = setTimeout(refresh, 3000);
    }
  }

  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (submitting || button.disabled) return;
    submitting = true;
    button.disabled = true;
    clearTimeout(timer);
    try {
      const values = Object.fromEntries(Array.from(new FormData(form), ([key, value]) => [key, key === "profile" ? value : Number(value)]));
      const response = await fetch("./api/benchmarks", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(values),
        signal: AbortSignal.timeout(5000),
      });
      if (!response.ok) throw new Error((await response.json()).error);
      hasRun = true;
      document.getElementById("authorized").checked = false;
      status.textContent = "Benchmark running…";
    } catch (error) {
      status.textContent = error.message;
    } finally {
      submitting = false;
      timer = setTimeout(refresh, 1500);
    }
  });

  refresh();
}

