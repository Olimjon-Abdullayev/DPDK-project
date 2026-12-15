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

export function setupBenchmarks() {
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

  function showReports(reports) {
    const serialized = JSON.stringify(reports);
    if (serialized === reportsShown) return;
    reportsShown = serialized;
    rows.replaceChildren(...reports.map(report => {
      const tx = report.counters?.find(port => port.id === report.link.tx_port);
      const rx = report.counters?.find(port => port.id === report.link.rx_port);
      const row = document.createElement("tr");
      const values = [new Date(report.started * 1000).toLocaleString(), report.status,
        report.pps, report.seconds + " s", tx?.opackets ?? "—", rx?.ipackets ?? "—"];
      for (const value of values) row.insertCell().textContent = value;
      const download = document.createElement("button");
      download.type = "button";
      download.textContent = "JSON";
      download.setAttribute("aria-label", "Download report for " + values[0]);
      download.addEventListener("click", () => downloadJson(report, "netguard-" + report.id + ".json"));
      row.insertCell().append(download);
      return row;
    }));
    table.hidden = reports.length === 0;
  }

  async function refresh() {
    clearTimeout(timer);
    try {
      const response = await fetch("./api/benchmarks", { cache: "no-store", signal: AbortSignal.timeout(4000) });
      if (response.status === 404 || (response.ok && !response.headers.get("Content-Type")?.includes("application/json"))) {
        linkStatus.textContent = "Use a local NetGuard installation to run benchmarks and save reports.";
        return;
      }
      if (!response.ok) throw new Error("The local benchmark service is unavailable.");
      const { link, reports } = await response.json();
      if (!link) {
        linkStatus.textContent = "Start the local dashboard with a link configuration to enable benchmarks.";
        return;
      }
      form.hidden = false;
      form.elements.frame_bytes.max = link.vlan ? 1522 : 1518;
      linkStatus.textContent = `UDP · ${link.src_ip}:${link.src_port} → ${link.dst_ip}:${link.dst_port} · TRex port ${link.tx_port} → ${link.rx_port}`;
      button.disabled = submitting || reports.some(report => report.status === "running");
      showReports(reports);
      if (!submitting) {
        const latest = reports[0];
        if (latest?.status === "running") status.textContent = "Benchmark running…";
        else if (latest?.error) status.textContent = latest.error;
        else if (latest) status.textContent = "Reports show changes in port counters during each run.";
        else status.textContent = "Run a benchmark to create the first report.";
      }
      timer = setTimeout(refresh, 1500);
    } catch (error) {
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
      const values = Object.fromEntries(Array.from(new FormData(form), ([key, value]) => [key, Number(value)]));
      const response = await fetch("./api/benchmarks", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(values),
        signal: AbortSignal.timeout(5000),
      });
      if (!response.ok) throw new Error((await response.json()).error);
      hasRun = true;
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
