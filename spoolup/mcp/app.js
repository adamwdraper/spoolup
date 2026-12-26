const el = (id) => document.getElementById(id);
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
function poll(ms, fetchData, draw, stale, enabled = () => true) {
  const gen = generation;
  const s = { last: Date.now(), miss: 0, busy: false, done: false, next: 0 };
  async function tick() {
    if (gen !== generation || s.done || document.hidden || expired || !enabled()) return;
    if (Date.now() - s.last >= 2 * ms) stale("Stale");
    if (s.busy || Date.now() < s.next || s.miss >= 5) return;
    s.busy = true;
    s.next = Date.now() + ms;
    try {
      const data = await fetchData();
      if (gen !== generation || document.hidden || !enabled() || expired) return;
      s.last = Date.now();
      s.miss = 0;
      if (draw(data)) {
        s.done = true;
        clearInterval(s.timer);
      }
    } catch (e) {
      if (gen !== generation || !enabled()) return;
      s.miss++;
      if (s.miss >= 5) {
        clearInterval(s.timer);
        s.done = true;
      }
      if (["access_expired", "permission_denied", "host_key_changed"].includes(e.message)) {
        expired = true;
        stop();
        stale(e.message);
        statusMessage("Access ended · sign in again from chat");
        document.querySelectorAll("button").forEach((b) => (b.disabled = true));
        return;
      }
      stale(
        s.miss >= 5
          ? "Refresh stopped · reopen view"
          : s.miss >= 2
            ? "Stale · " + e.message
            : e.message,
      );
    } finally {
      s.busy = false;
    }
  }
  s.timer = setInterval(tick, ms < 1000 ? ms : 500);
  sources.push(s);
  tick();
  return () => {
    s.next = 0;
    s.miss = 0;
    tick();
  };
}
document.addEventListener("visibilitychange", () => {
  stop();
  if (!document.hidden && !closed && !expired) resume();
});
function render(data) {
  stop();
  el("content").replaceChildren();
  resume = () => {};
  if (view === "setup") {
    text("host", data.host ?? "Local Mac");
    statusMessage("");
    return setupView(data);
  }
  if (data.error) {
    statusMessage(data.error.code);
    return;
  }
  text("host", data.host);
  statusMessage("");
  if (view === "preview") preview(data);
  if (view === "transfer") transfer(data);
  if (view === "monitor") monitor(data);
}
function transfer(d) {
  el("content").innerHTML =
    '<h1 id="phase"></h1><code id="path"></code><code id="rev"></code><section><div class="row"><span class="metric" id="amount"></span><span id="rate"></span></div><progress id="bar" aria-label="Sent"></progress><p id="facts"></p><small id="date"></small></section><nav><button id="start" disabled>Start print</button><span id="action" role="status"></span></nav>';
  let selected,
    submitted = false;
  function draw(x) {
    text(
      "phase",
      {
        sending: "Sending slice",
        queued: "Preparing transfer",
        authorizing: "Waiting for Mac login",
        awaiting_receipt: "Awaiting receipt",
        verifying: "Verifying bytes",
        verified: "Ready to print",
      }[x.phase] || x.phase,
    );
    text("path", x.path || "");
    text("rev", x.revision || "");
    text("amount", bytes(x.sent) + " / " + bytes(x.total));
    if (x.total) el("bar").value = x.sent / x.total;
    text(
      "rate",
      x.phase === "sending" && x.bytes_per_second
        ? bytes(x.bytes_per_second) + "/s · " + duration(x.eta_seconds) + " left"
        : "",
    );
    text(
      "facts",
      (x.received ? "Received" : "Receipt unconfirmed") +
        "  ·  " +
        (x.verified ? "SHA-256 verified" : "Verification pending"),
    );
    text("date", "Updated " + time(x.observed_at));
    if (x.error) {
      statusMessage(x.error.code);
      return true;
    }
    if (x.phase === "sending" && Date.now() - Date.parse(x.observed_at) > 1600)
      stale("Stale · waiting for bytes");
    if (x.verified) {
      selected = x;
      el("start").disabled = submitted;
      return true;
    }
  }
  function stale(msg) {
    statusMessage(msg);
    text("rate", "");
    el("start").disabled = true;
  }
  el("start").onclick = async () => {
    if (submitted || !selected) return;
    submitted = true;
    el("start").disabled = true;
    text("action", "Checking revision…");
    const { host, path, revision, start_request_id, access_id } = selected;
    try {
      const x = await call("start_print", {
        host,
        path,
        revision,
        request_id: start_request_id,
        access_id,
      });
      text("action", x.observed ? "Printing · " + x.job.job_id : "Start unconfirmed · check job");
    } catch (e) {
      if (e.message === "changed_file") {
        text("phase", "Revision changed");
        resume();
      }
      text("action", e.message + " · check the file and job in chat");
    }
  };
  draw(d);
  resume = () => {
    if (selected) {
      el("start").disabled = true;
      const { host, path, access_id } = selected;
      poll(
        1000,
        () => call("list_files", { host, path, access_id }),
        (r) => {
          if (r.files[0]?.revision !== selected.revision) {
            text("phase", "Revision changed");
            stale("Choose a fresh revision");
          } else el("start").disabled = submitted;
          return true;
        },
        stale,
      );
    } else
      poll(
        800,
        () => call("operation_status", { operation_id: d.operation_id }),
        (x) => {
          statusMessage("");
          return draw(x);
        },
        stale,
      );
  };
  if (!document.hidden) resume();
}
function monitor(d) {
  el("content").innerHTML =
    '<h1 id="state"></h1><code id="file"></code><section><div class="row metric"><span id="pct"></span><span id="eta"></span></div><progress id="bar" aria-label="Print completion"></progress><small id="when"></small><p class="warn" id="fault"></p><nav><button id="pause" disabled>Pause</button><button id="cancel" disabled class="danger">Cancel print</button></nav><p id="action" role="status"></p></section><section><b>Temperature · °C</b><canvas id="plot" width="700" height="160" aria-label="Actual and dashed target temperature traces"></canvas><div id="temps"></div><small id="tempdate"></small></section><section><button id="camera">Show snapshots</button><p id="camstatus"></p><img id="photo" hidden alt="Printer snapshot"><small id="camdate"></small></section>';
  const { host, access_id } = d,
    opts = { host, access_id };
  if (!access_id) {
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
  function chart(x) {
    const values = x.temperatures_c || {};
    if (x.temperature_status !== "observed" && x.temperature_status !== "age_unknown") {
      text("tempdate", x.temperature_status + " · last reading " + time(lastGood));
      return;
    }
    lastGood = x.sample_time;
    history.push(values);
    if (history.length > 90) history.shift();
    const c = el("plot").getContext("2d");
    c.clearRect(0, 0, 700, 160);
    el("temps").replaceChildren();
    const max = Math.max(
      100,
      ...history.flatMap((row) => Object.values(row).flatMap((v) => [v.actual, v.target])),
    );
    for (const [i, key] of Object.keys(values).entries()) {
      const line = document.createElement("p"),
        v = values[key];
      line.textContent =
        key + "   " + (v.actual ?? "—") + "°  /  " + (v.target ?? "—") + "° target";
      line.style.color = c.strokeStyle = ["#a84315", "#126456", "#6946ae", "#254c81"][i % 4];
      el("temps").append(line);
      for (const kind of ["actual", "target"]) {
        c.beginPath();
        c.setLineDash(kind === "target" ? [7, 5] : []);
        c.lineWidth = 3;
        let move = true;
        history.forEach((row, j) => {
          const v = row[key]?.[kind];
          if (v == null) {
            move = true;
            return;
          }
          c[move ? "moveTo" : "lineTo"](
            6 + (j * 685) / Math.max(15, history.length - 1),
            151 - (v / max) * 142,
          );
          move = false;
        });
        c.stroke();
      }
    }
    text(
      "tempdate",
      "Updated " + time(x.sample_time) + " · " + x.temperature_status + " · dashed targets",
    );
  }
  function stale(msg) {
    statusMessage(msg);
    disable();
    text("eta", "ETA —");
  }
  function draw(x) {
    if (Date.parse(x.sample_time) < latest) return;
    latest = Date.parse(x.sample_time) || latest;
    const j = x.job;
    last = x;
    if (!j) {
      stale("Observation unavailable");
      return;
    }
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
    text("state", x.terminal?.terminal || j.state);
    text("file", x.terminal?.path || j.selected_file || "No file selected");
    text("when", "Updated " + time(x.sample_time) + " · " + (ref || "Run identity unknown"));
    text(
      "pct",
      x.terminal ? "—" : j.completion_percent == null ? "—" : j.completion_percent.toFixed(1) + "%",
    );
    if (x.terminal || j.completion_percent == null) el("bar").removeAttribute("value");
    else el("bar").value = j.completion_percent / 100;
    text("eta", x.terminal ? "" : "ETA " + duration(j.remaining_seconds));
    text("fault", x.current_fault || "");
    chart(x);
    disable();
    if (x.terminal) {
      ended = true;
      stop();
      el("camera").disabled = true;
      return true;
    }
    if (
      !busy &&
      !uncertain &&
      same &&
      x.events_connected &&
      ["paused", "printing"].includes(j.state)
    ) {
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
  draw(d);
  resume = () => {
    if (ended) return;
    disable();
    refresh = poll(
      5000,
      () => (ref ? call("monitor_print", { ...opts, job_id: ref }) : call("get_job", opts)),
      draw,
      stale,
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
      () => camera && !ended,
    );
  };
  if (!document.hidden) resume();
}
function preview(d) {
  el("content").innerHTML =
    '<h1 id="title"></h1><code id="hash"></code><p id="bed"></p><canvas id="scene" width="900" height="540" aria-label="Isometric preview. Adjust rotation, zoom and layer below."></canvas><p id="legend"></p><nav><label>Rotate <input id="angle" type="range" min="-180" max="180" value="24"></label><label>Zoom <input id="zoom" type="range" min="50" max="400" value="100"></label></nav><label id="layerRow">Layer <input id="layer" type="range" min="0" value="0"><output id="index"></output></label><p class="warn" id="warning"></p><div id="compare"></div>';
  const v = d.profile?.volume || {},
    w = Number(v.width) || 0,
    h = Number(v.depth) || 0;
  text("title", d.kind === "slice" ? "Slice preview" : "Model preview");
  text("hash", d.revision + (d.geometry_revision ? " · STL " + d.geometry_revision : ""));
  text("warning", d.warning || "");
  text(
    "bed",
    w && h
      ? [d.profile.model, w + " × " + h + " × " + v.height + " mm", v.origin].join(" · ")
      : "Configured bed unavailable",
  );
  const layers = d.layers || [];
  el("layerRow").hidden = !layers.length;
  el("layer").max = layers.length - 1;
  const facets = [];
  let center = [0, 0, 0];
  if (d.mesh) {
    const f = new Float32Array(Uint8Array.from(atob(d.mesh), (x) => x.charCodeAt(0)).buffer);
    const lo = [Infinity, Infinity, Infinity],
      hi = lo.map((x) => -x);
    for (let i = 0; i < f.length; i++) {
      const j = i % 3;
      lo[j] = Math.min(lo[j], f[i]);
      hi[j] = Math.max(hi[j], f[i]);
    }
    center = [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]];
    for (let i = 0; i < f.length; i += 9)
      facets.push([0, 3, 6].map((n) => center.map((m, j) => f[i + n + j] - m)));
  }
  text(
    "legend",
    [
      facets.length ? "Gold · STL centered for display" : "No model geometry",
      layers.length ? "Teal · supplied motion" : "No layer paths",
      d.highlight ? "Red · highlighted move" : "",
    ]
      .filter(Boolean)
      .join("   /   "),
  );
  for (const item of d.estimates || []) {
    const node = document.createElement("section");
    node.textContent = [
      item.label,
      item.material,
      item.seconds != null ? duration(item.seconds) : null,
      ...[
        ["grams", " g"],
        ["layer_mm", " mm layers"],
        ["infill_percent", "% infill"],
      ].map(([k, u]) => (item[k] != null ? item[k] + u : null)),
      item.supports == null ? null : item.supports ? "Supports" : "No supports",
    ]
      .filter(Boolean)
      .join(" · ");
    el("compare").append(node);
  }
  function draw() {
    const c = el("scene").getContext("2d");
    c.clearRect(0, 0, 900, 540);
    const angle = (el("angle").value * Math.PI) / 180,
      a = Math.cos(angle),
      b = Math.sin(angle),
      scale = (el("zoom").value * 5.4) / Math.max(w || 200, h || 200, v.height || 0);
    const project = ([x, y, z]) => [
      450 + scale * (a * x - b * y),
      355 - scale * (0.45 * (b * x + a * y) + 0.89 * z),
      0.89 * (b * x + a * y) - 0.45 * z,
    ];
    const offset = ([x, y, z]) =>
      v.origin === "lowerleft" ? [x - w / 2, y - h / 2, z] : [x, y, z];
    function line(points, color, width = 1) {
      c.strokeStyle = color;
      c.lineWidth = width;
      c.beginPath();
      points.forEach((p, i) => {
        const [x, y] = project(p);
        c[i ? "lineTo" : "moveTo"](x, y);
      });
      c.stroke();
    }
    if (w && h) {
      if (v.formFactor === "circular") {
        line(
          Array.from({ length: 101 }, (_, i) => [
            (w / 2) * Math.cos((i * Math.PI) / 50),
            (h / 2) * Math.sin((i * Math.PI) / 50),
            0,
          ]),
          "#64928a",
          2,
        );
      } else
        for (let i = 0; i <= 10; i++) {
          const x = w * (i / 10 - 0.5),
            y = h * (i / 10 - 0.5);
          line(
            [
              [x, -h / 2, 0],
              [x, h / 2, 0],
            ],
            "#97afa8",
          );
          line(
            [
              [-w / 2, y, 0],
              [w / 2, y, 0],
            ],
            "#97afa8",
          );
        }
    }
    const faces = facets.map((face) => face.map(project));
    const depth = (t) => t[0][2] + t[1][2] + t[2][2];
    faces.sort((x, y) => depth(y) - depth(x));
    for (const [p, q, r] of faces) {
      const [x, y, z] = q.map((n, i) => n - p[i]),
        [u, t, s] = r.map((n, i) => n - p[i]);
      const nx = y * s - z * t,
        ny = z * u - x * s,
        nz = x * t - y * u;
      const light = Math.abs(0.4 * nx + 0.6 * ny + 0.65 * nz) / (Math.hypot(nx, ny, nz) || 1);
      c.fillStyle = "hsl(42 86% " + (35 + light * 30) + "%)";
      c.beginPath();
      c.moveTo(...p);
      c.lineTo(...q);
      c.lineTo(...r);
      c.fill();
    }
    const layer = layers[el("layer").value];
    if (layer) {
      text("index", layer.number);
      for (const path of layer.paths) line(path.map(offset), "#026b63", 3);
    }
    if (d.highlight) line(d.highlight.map(offset), "#d33219", 6);
  }
  for (const id of ["angle", "layer", "zoom"]) el(id).oninput = draw;
  draw();
}
