const el = (id) => document.getElementById(id);
const color = (key) =>
  getComputedStyle(document.documentElement)
    .getPropertyValue("--" + key)
    .trim();
const text = (id, value) => (el(id).textContent = value ?? "—");
const statusMessage = (value) => text("status", value);
const time = (t) => (t ? new Date(t).toLocaleTimeString() : "No update yet");
const duration = (s) =>
  s == null
    ? "—"
    : s >= 3600
      ? Math.floor(s / 3600) + "h " + Math.floor((s % 3600) / 60) + "m"
      : s >= 60
        ? Math.floor(s / 60) + "m " + Math.round(s % 60) + "s"
        : Math.round(s) + "s";
const bytes = (n) =>
  n == null ? "—" : n >= 1e6 ? (n / 1e6).toFixed(2) + " MB" : n.toLocaleString() + " B";
let generation = 0,
  resume = () => {},
  sources = [],
  expired = false;
function stop() {
  generation++;
  for (const s of sources) clearInterval(s.timer);
  sources = [];
}
function poll(ms, fetchData, draw, stale, { enabled = () => true, retryButton } = {}) {
  const gen = generation;
  const s = { last: Date.now(), miss: 0, busy: false, done: false, next: 0 };
  async function tick() {
    if (gen !== generation || s.done || document.hidden || expired || !enabled()) return;
    if (s.miss < 2 && Date.now() - s.last >= 2 * ms) stale("Stale");
    if (s.busy || Date.now() < s.next) return;
    s.busy = true;
    if (retryButton) retryButton.disabled = true;
    s.next = Date.now() + ms;
    try {
      const data = await fetchData();
      if (gen !== generation || document.hidden || !enabled() || expired) return;
      if (draw(data)) {
        s.done = true;
        clearInterval(s.timer);
      }
      s.last = Date.now();
      s.miss = 0;
    } catch (e) {
      if (gen !== generation || !enabled()) return;
      s.miss++;
      if (["access_expired", "permission_denied", "host_key_changed"].includes(e.message)) {
        expired = true;
        stop();
        stale(e.message);
        statusMessage("Access ended · sign in again from chat");
        document.querySelectorAll("button").forEach((b) => (b.disabled = true));
        return;
      }
      if (s.miss >= 5 && retryButton) {
        // Only retry read-only observations, with the original session and run.
        const delay = Math.min(30000, (s.miss - 4) * 10000);
        s.next = Date.now() + delay;
        stale("Stale · " + e.message + " · retrying automatically");
      } else if (s.miss >= 5) {
        clearInterval(s.timer);
        s.done = true;
        stale("Refresh stopped · reopen view");
      } else {
        stale(s.miss >= 2 ? "Stale · " + e.message : e.message);
      }
    } finally {
      s.busy = false;
      if (retryButton && gen === generation) retryButton.disabled = false;
    }
  }
  s.timer = setInterval(tick, ms < 1000 ? ms : 500);
  sources.push(s);
  const refresh = () => {
    if (s.busy) return;
    s.next = 0;
    tick();
  };
  if (retryButton) retryButton.onclick = refresh;
  tick();
  return refresh;
}
function visibilityChanged() {
  stop();
  if (!document.hidden && !closed && !expired) resume();
}
document.addEventListener("visibilitychange", visibilityChanged);
function render(data) {
  stop();
  el("live")?.remove();
  repaint = () => {};
  const host = data.host || (view === "setup" ? "Local Mac" : "");
  text("host", host ? "SpoolUp · " + host : "SpoolUp");
  text("stamp", "");
  el("content").replaceChildren();
  resume = () => {};
  if (view === "setup") {
    statusMessage("");
    return setupView(data);
  }
  if (data.error) {
    statusMessage(data.error.code);
    return;
  }
  statusMessage("");
  if (view === "preview") preview(data);

  if (view === "monitor") monitor(data);
}
function heaterName(key) {
  if (key === "bed") return "Bed";
  if (key === "chamber") return "Chamber";
  return key.replace(/^tool(\d+)$/, "Nozzle $1");
}

function heaterColor(key) {
  if (key === "bed") return color("chart-2");
  if (key === "chamber") return color("chart-3");
  const tool = Number(/^tool(\d+)$/.exec(key)?.[1] ?? 0);
  return color(["chart-1", "chart-4", "chart-5"][tool % 3]);
}

function monitorTitle(x) {
  if (x.terminal) return x.terminal.terminal;
  const j = x.job;
  if (x.current_fault || j.state === "error") return "Printer fault";
  if (j.state !== "printing" || j.completion_percent !== 0) return j.state;
  // A target alone doesn't establish heating, motion or first-layer success.
  if (x.temperature_status === "observed") {
    const below = Object.entries(x.temperatures_c || {}).filter(
      ([, v]) => v.target > 0 && Number.isFinite(v.actual) && v.target - v.actual > 2,
    );
    if (below.length > 1) return "Heaters below target";
    if (below.length) return heaterName(below[0][0]) + " below target";
  }
  return "Waiting for print progress";
}

function faultDetail(code) {
  if (!code || code === "printer_error") return "";
  const part = code.endsWith(" BED") ? "Bed temperature" : "Temperature";
  const message = {
    MINTEMP: part + " below minimum",
    MAXTEMP: part + " above maximum",
    "THERMAL RUNAWAY": part + " control fault",
    "HEATING FAILED": "Heating failed",
  }[code.replace(/ BED$/, "")];
  return message ? message + " · " + code : code;
}

function monitor(d) {
  const panel = el("live") || el("content");
  panel.innerHTML = `
    <section>
      <div class="row"><h1 id="state"></h1><span class="metric" id="pct"></span></div>
      <progress id="bar" aria-label="Print completion" hidden></progress>
      <div class="row"><p id="file"></p><small id="eta"></small></div>
      <p id="timing"></p>
      <button id="retry" type="button" hidden>Retry now</button>
      <p class="warn" id="fault" role="status"></p>
      <nav id="controls"><button class="primary" id="pause" disabled>Pause</button><button id="cancel" disabled class="danger">Cancel print</button></nav>
      <p id="action" role="status"></p>
    </section>
    <section>
      <div class="row"><b>Temperature</b><small id="tempdate"></small><button id="zoomPlot" aria-pressed="false">Expand</button></div>
      <div id="temps"></div>
      <canvas id="plot" tabindex="0" aria-label="Temperature history in Celsius. Dashed targets. Use left and right arrows to inspect readings."></canvas>
      <p id="reading"></p>
    </section>
    <section id="cameraRow">
      <div class="row"><button id="camera">Show snapshots</button><span id="camstatus"></span></div>
      <img id="photo" hidden alt="Printer snapshot"><small id="camdate"></small>
    </section>`;
  if (panel.id === "live") {
    panel.insertAdjacentHTML(
      "afterbegin",
      '<header><span>SpoolUp · Print</span><small id="liveStamp"></small></header><p id="liveStatus" role="status"></p>',
    );
  }
  const stamp = panel.id === "live" ? "liveStamp" : "stamp";
  const statusMessage = (value) => text(panel.id === "live" ? "liveStatus" : "status", value);
  const { host, access_id } = d,
    opts = { host, access_id };
  if (!access_id) {
    text("state", "Session unavailable");
    el("controls").hidden = el("bar").hidden = el("cameraRow").hidden = el("plot").hidden = true;
    statusMessage("Open a fresh job observation in chat");
    return;
  }
  let ref = d.tracked_job || d.job?.job_id,
    camera = false,
    busy = false,
    uncertain = false,
    ended = false,
    last,
    refresh,
    refreshCamera;
  const history = [];
  let lastGood,
    latest = 0,
    camEpoch = 0;
  const disable = () => {
    el("pause").disabled = el("cancel").disabled = true;
  };
  const plot = el("plot");
  let cursor = null,
    faultAt,
    lastSample,
    lastElapsed;
  const redrawPreview = repaint;
  repaint = () => {
    redrawPreview();
    paintChart();
  };
  const observer = new ResizeObserver(paintChart);
  observer.observe(plot);
  const unmount = dispose;
  dispose = () => {
    observer.disconnect();
    unmount();
  };
  el("photo").onclick = () => el("photo").classList.toggle("expanded");
  el("zoomPlot").onclick = () => {
    const expanded = plot.classList.toggle("expanded");
    el("zoomPlot").setAttribute("aria-pressed", expanded);
    text("zoomPlot", expanded ? "Collapse" : "Expand");
    paintChart();
  };
  function chart(x) {
    const values = x.temperatures_c || {};
    const good =
      ["observed", "age_unknown"].includes(x.temperature_status) && Object.keys(values).length;
    const at = Date.parse(x.sample_time);
    if (x.current_fault && !faultAt) faultAt = at;
    if (good && Number.isFinite(at)) {
      if (at !== lastSample) history.push({ at, values });
      else history[history.length - 1].values = values;
      lastSample = at;
      lastGood = x.sample_time;
      if (history.length > 90) {
        history.shift();
        if (cursor != null) cursor = Math.max(0, cursor - 1);
      }
    }
    plot.hidden = el("zoomPlot").hidden = !history.length;
    text(
      "tempdate",
      good
        ? (x.temperature_status === "age_unknown" ? "Age unknown · " : "") + "Dashed targets"
        : lastGood
          ? "Last reading " + time(lastGood)
          : "Unavailable",
    );
    if (history.length) paintChart();
  }
  function paintChart() {
    if (!history.length || !plot.isConnected || !plot.clientWidth) return;
    const values = history.at(-1).values;
    el("temps").replaceChildren();
    for (const [key, v] of Object.entries(values)) {
      const line = document.createElement("p");
      line.style.setProperty("--series", heaterColor(key));
      line.textContent = heaterName(key) + " " + (v.actual ?? "—") + " / " + (v.target ?? "—") + " °C";
      el("temps").append(line);
    }
    const w = plot.clientWidth,
      h = plot.clientHeight,
      dpi = Math.min(devicePixelRatio || 1, 3);
    plot.width = w * dpi;
    plot.height = h * dpi;
    const c = plot.getContext("2d");
    c.scale(dpi, dpi);
    const readings = history
      .flatMap((row) => Object.values(row.values).flatMap((v) => [v.actual, v.target]))
      .filter(Number.isFinite);
    const max = Math.ceil(Math.max(100, ...readings) / 20) * 20;
    const min = Math.floor(Math.min(0, ...readings) / 20) * 20;
    const first = history[0].at,
      end = Math.max(lastSample, faultAt || 0);
    const x = (at) => 42 + ((at - first) * (w - 54)) / Math.max(1, end - first);
    const y = (temp) => 16 + ((max - temp) * (h - 44)) / (max - min);
    c.font = "11px system-ui";
    c.fillStyle = color("muted-foreground");
    for (let i = 0; i <= 4; i++) {
      const temp = min + (i * (max - min)) / 4;
      c.fillText(temp + "°", 6, y(temp) + 4);
      c.strokeStyle = color("border");
      c.beginPath();
      c.moveTo(42, y(temp));
      c.lineTo(w - 12, y(temp));
      c.stroke();
    }
    c.fillText(new Date(first).toLocaleTimeString(), 42, h - 8);
    c.textAlign = "right";
    if (first !== end) c.fillText(new Date(end).toLocaleTimeString(), w - 12, h - 8);
    for (const key of Object.keys(values)) {
      c.strokeStyle = c.fillStyle = heaterColor(key);
      for (const kind of ["target", "actual"]) {
        c.beginPath();
        c.setLineDash(kind === "target" ? [5, 4] : []);
        c.lineWidth = kind === "target" ? 1.5 : 2.3;
        let previous;
        for (const row of history) {
          const t = row.values[key]?.[kind];
          if (!Number.isFinite(t)) {
            previous = null;
            continue;
          }
          const px = x(row.at),
            py = y(t);
          if (previous == null || row.at - previous > 12000) {
            c.moveTo(px, py);
            c.fillRect(px - 1.5, py - 1.5, 3, 3);
          } else c.lineTo(px, py);
          previous = row.at;
        }
        c.stroke();
      }
    }
    c.setLineDash([]);
    function marker(at, ink) {
      c.strokeStyle = c.fillStyle = ink;
      c.lineWidth = 1;
      c.beginPath();
      c.moveTo(x(at), 8);
      c.lineTo(x(at), h - 25);
      c.stroke();
    }
    if (faultAt >= first) {
      marker(faultAt, color("destructive"));
      c.textAlign = x(faultAt) > w / 2 ? "right" : "left";
      c.fillText("Fault", x(faultAt), 12);
    }
    const row = history[cursor];
    if (row) marker(row.at, color("foreground"));
    text(
      "reading",
      row
        ? [
            new Date(row.at).toLocaleTimeString(),
            ...Object.entries(row.values).map(
              ([k, v]) => heaterName(k) + " " + (v.actual ?? "—") + " °C",
            ),
          ].join(" · ")
        : "",
    );
  }
  plot.onpointermove = plot.onpointerdown = (e) => {
    if (!history.length) return;
    const at =
      history[0].at +
      ((Math.max(lastSample, faultAt || 0) - history[0].at) * (e.offsetX - 42)) /
        (plot.clientWidth - 54);
    cursor = history.reduce(
      (best, row, i) => (Math.abs(at - row.at) < Math.abs(at - history[best].at) ? i : best),
      0,
    );
    paintChart();
  };
  plot.onpointerleave = plot.onblur = () => {
    cursor = null;
    paintChart();
  };
  plot.onkeydown = (e) => {
    if (!["ArrowLeft", "ArrowRight"].includes(e.key)) return;
    e.preventDefault();
    cursor = Math.max(
      0,
      Math.min(history.length - 1, (cursor ?? history.length - 1) + (e.key === "ArrowLeft" ? -1 : 1)),
    );
    paintChart();
  };
  function stale(msg) {
    statusMessage(msg);
    disable();
    el("retry").hidden = expired;
    el("bar").hidden = true;
    el("bar").removeAttribute("value");
    text("pct", "—");
    text("state", "Waiting for printer data");
    text("file", "");
    text("fault", "");
    text("tempdate", lastGood ? "Last reading " + time(lastGood) : "Unavailable");
    text("eta", "ETA —");
    text("timing", "");
  }
  function draw(x) {
    if (Date.parse(x.sample_time) < latest) return;
    latest = Date.parse(x.sample_time) || latest;
    const j = x.job;
    last = x;
    if (!j) {
      el("controls").hidden = true;
      stale("Observation unavailable");
      return;
    }
    el("retry").hidden = true;
    if (!ref && j.job_id) ref = j.job_id;
    const same = ref && ref === j.job_id;
    statusMessage(
      x.terminal
        ? "Confirmed by " + x.terminal.evidence
        : ref && !same
          ? "Tracked job unconfirmed · showing current printer"
          : !x.events_connected
            ? "Event stream disconnected"
            : "",
    );
    text("state", monitorTitle(x));
    text("file", x.terminal?.path || j.selected_file || "No file selected");
    text(stamp, x.sample_time ? "Updated " + time(x.sample_time) : "");
    el(stamp).title = ref ? "Run " + ref : "Run identity unknown";
    el("controls").hidden =
      !!x.terminal || !["printing", "paused", "pausing", "resuming"].includes(j.state);
    el("bar").hidden = !!x.terminal || j.completion_percent == null;
    text(
      "pct",
      x.terminal ? "—" : j.completion_percent == null ? "—" : j.completion_percent.toFixed(1) + "%",
    );
    if (x.terminal || j.completion_percent == null) el("bar").removeAttribute("value");
    else el("bar").value = j.completion_percent / 100;
    text(
      "eta",
      x.terminal || j.remaining_seconds == null ? "" : duration(j.remaining_seconds) + " left",
    );
    const timing = [];
    if (same && j.elapsed_seconds != null && !x.terminal) lastElapsed = j.elapsed_seconds;
    if (x.terminal && lastElapsed != null) timing.push(duration(lastElapsed) + " at last reading");
    else if (!x.terminal && j.elapsed_seconds != null)
      timing.push(duration(j.elapsed_seconds) + " elapsed");
    if (!x.terminal && j.state === "printing" && j.remaining_seconds > 0 && x.sample_time)
      timing.push(
        "Estimated finish " +
          new Date(Date.parse(x.sample_time) + j.remaining_seconds * 1000).toLocaleTimeString([], {
            hour: "numeric",
            minute: "2-digit",
          }),
      );
    if (
      j.completion_percent === 0 &&
      j.state === "printing" &&
      !x.terminal &&
      x.temperature_status === "observed" &&
      history.length
    ) {
      const earlier = history.at(-1);
      const bed = x.temperatures_c?.bed;
      if (
        bed?.actual != null &&
        earlier.values.bed?.actual != null &&
        bed.target > bed.actual &&
        Date.parse(x.sample_time) - earlier.at <= 12000 &&
        bed.actual - earlier.values.bed.actual > 0.2
      )
        timing.push("Bed temperature rising");
    }
    text("timing", timing.join(" · "));
    text("fault", faultDetail(x.current_fault));
    chart(x);
    disable();
    if (x.terminal) {
      ended = true;
      stop();
      el("camera").disabled = true;
      el("zoomPlot").closest("section").hidden = x.terminal.terminal === "completed";
      el("cameraRow").hidden = !camera;
      return true;
    }
    if (!busy && !uncertain && same && x.events_connected && ["paused", "printing"].includes(j.state)) {
      el("pause").disabled = el("cancel").disabled = false;
      text("pause", j.state === "paused" ? "Resume" : "Pause");
    }
  }
  async function change(action) {
    if (busy || uncertain || ended || last?.job.job_id !== ref) return;
    const gen = generation;
    busy = true;
    disable();
    text("action", "Checking run…");
    try {
      const r = await call("control_print", {
        ...opts,
        job_id: ref,
        action,
        request_id: Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) =>
          b.toString(16).padStart(2, "0"),
        ).join(""),
      });
      if (gen !== generation) return;
      uncertain = !r.observed;
      text("action", r.observed ? "Transition observed" : "Result uncertain · check in chat");
      draw(r);
    } catch (e) {
      if (gen !== generation) return;
      uncertain = true;
      text("action", e.message + " · check in chat");
    } finally {
      busy = false;
      refresh?.();
    }
  }
  el("pause").onclick = () => change(last.job.state === "paused" ? "resume" : "pause");
  el("cancel").onclick = () => change("cancel");
  el("camera").onclick = () => {
    camEpoch++;
    camera = !camera;
    text("camera", camera ? "Hide snapshots" : "Show snapshots");
    el("photo").hidden = true;
    text("camstatus", "");
    text("camdate", "");
    if (camera) {
      text("camstatus", "Requesting snapshot…");
      refreshCamera?.();
    }
  };
  // A host can replay the original tool result hours later. Only a confirmed
  // outcome survives that gap. Fetch current readings for everything else.
  if (d.terminal) return draw(d);
  el("plot").hidden = el("zoomPlot").hidden = el("controls").hidden = true;
  resume = () => {
    if (ended) return;
    stale("Checking printer…");
    refresh = poll(
      5000,
      () => (ref ? call("monitor_print", { ...opts, job_id: ref }) : call("get_job", opts)),
      draw,
      stale,
      { retryButton: el("retry") },
    );
    refreshCamera = poll(
      5000,
      async () => ({
        epoch: camEpoch,
        ...(await call("get_camera", { ...opts, component_only: true })),
      }),
      (x) => {
        if (x.epoch !== camEpoch) return;
        el("photo").src = "data:image/jpeg;base64," + x.snapshot;
        el("photo").hidden = false;
        text("camstatus", "Snapshot");
        text("camdate", time(x.captured_at));
      },
      (m) => text("camstatus", "Snapshot · " + m),
      { enabled: () => camera && !ended },
    );
  };
  if (!document.hidden) resume();
}
