const el = (id) => document.getElementById(id);
const color = (key) => getComputedStyle(document.documentElement).getPropertyValue("--" + key).trim();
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
  if (view === "transfer") transfer(data);
  if (view === "monitor") monitor(data);
}
function transfer(d) {
  el("content").innerHTML = `
    <div class="row"><h1 id="phase"></h1><span id="amount" class="metric"></span></div>
    <progress id="bar" aria-label="Sent"></progress>
    <small id="rate"></small>
    <p id="path"></p>
    <div class="row"><span id="facts"></span><button class="primary" id="start" disabled>Start print</button></div>
    <p id="action" role="status"></p>`;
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
    text("amount", bytes(x.sent) + " / " + bytes(x.total));
    if (x.total) el("bar").value = x.sent / x.total;
    el("start").hidden = !x.verified || !!x.error;
    text(
      "rate",
      x.phase === "sending" && x.bytes_per_second
        ? bytes(x.bytes_per_second) + "/s · " + duration(x.eta_seconds) + " left"
        : "",
    );
    text(
      "facts",
      x.verified ? "Received and verified" :
        x.received ? "Received · Verification pending" :
        x.error ? "Receipt unconfirmed" : "",
    );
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
      if (x.observed) {
        text("phase", "Printing");
        el("start").hidden = true;
      }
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
  el("content").innerHTML = `
    <section>
      <div class="row"><h1 id="state"></h1><span class="metric" id="pct"></span></div>
      <progress id="bar" aria-label="Print completion"></progress>
      <div class="row"><p id="file"></p><small id="eta"></small></div>
      <p class="warn" id="fault" role="status"></p>
      <nav id="controls"><button class="primary" id="pause" disabled>Pause</button><button id="cancel" disabled class="danger">Cancel print</button></nav>
      <p id="action" role="status"></p>
    </section>
    <section>
      <div class="row"><b>Temperature</b><small id="tempdate"></small></div>
      <div id="temps"></div>
      <canvas id="plot" width="700" height="160" aria-label="Actual and dashed target temperatures in Celsius"></canvas>
    </section>
    <section id="cameraRow">
      <div class="row"><button id="camera">Show snapshots</button><span id="camstatus"></span></div>
      <img id="photo" hidden alt="Printer snapshot"><small id="camdate"></small>
    </section>`;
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
  function chart(x) {
    const values = x.temperatures_c || {};
    if (x.temperature_status !== "observed" && x.temperature_status !== "age_unknown") {
      text("tempdate", lastGood ? "Last reading " + time(lastGood) : "Unavailable");
      el("plot").hidden = !lastGood;
      return;
    }
    if (lastGood !== x.sample_time || !history.length) history.push(values);
    lastGood = x.sample_time;
    if (history.length > 90) history.shift();
    el("plot").hidden = false;
    repaint = () => paintChart(values);
    repaint();
    text("tempdate", (x.temperature_status === "age_unknown" ? "Age unknown · " : "") + "Dashed targets");
  }
  function paintChart(values) {
    const c = el("plot").getContext("2d");
    c.clearRect(0, 0, 700, 160);
    el("temps").replaceChildren();
    const max = Math.max(
      100,
      ...history.flatMap((row) => Object.values(row).flatMap((v) => [v.actual, v.target])),
    );
    for (const key of Object.keys(values)) {
      const line = document.createElement("p"),
        v = values[key];
      line.textContent =
        heaterName(key) + " " + (v.actual ?? "—") + " / " + (v.target ?? "—") + " °C";
      c.strokeStyle = heaterColor(key);
      line.style.setProperty("--series", c.strokeStyle);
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
            6 + (j * 685) / Math.max(1, history.length - 1),
            151 - (v / max) * 142,
          );
          move = false;
        });
        c.stroke();
        if (history.length === 1 && v[kind] != null) {
          c.fillStyle = c.strokeStyle;
          c.beginPath();
          c.arc(6, 151 - (v[kind] / max) * 142, 4, 0, Math.PI * 2);
          c.fill();
        }
      }
    }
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
      text("state", "Job unavailable");
      text("fault", "");
      el("controls").hidden = el("bar").hidden = true;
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
    text("state", monitorTitle(x));
    text("file", x.terminal?.path || j.selected_file || "No file selected");
    text("stamp", x.sample_time ? "Updated " + time(x.sample_time) : "");
    el("stamp").title = ref ? "Run " + ref : "Run identity unknown";
    el("controls").hidden = !!x.terminal || !["printing", "paused", "pausing", "resuming"].includes(j.state);
    el("bar").hidden = !!x.terminal || j.completion_percent == null;
    text(
      "pct",
      x.terminal ? "—" : j.completion_percent == null ? "—" : j.completion_percent.toFixed(1) + "%",
    );
    if (x.terminal || j.completion_percent == null) el("bar").removeAttribute("value");
    else el("bar").value = j.completion_percent / 100;
    text("eta", x.terminal || j.remaining_seconds == null ? "" : duration(j.remaining_seconds) + " left");
    text("fault", faultDetail(x.current_fault));
    chart(x);
    disable();
    if (x.terminal) {
      ended = true;
      stop();
      el("camera").disabled = true;
      el("cameraRow").hidden = !camera;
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
  el("content").innerHTML = `
    <div><h1 id="title"></h1><p id="bed"></p></div>
    <p class="warn" id="warning"></p>
    <canvas id="scene" width="900" height="540" tabindex="0"
      title="Drag to rotate · Scroll to zoom · Double-click to reset"
      aria-label="Print preview. Arrow keys rotate, plus and minus zoom, Home resets the view."></canvas>
    <p id="legend"></p>
    <label id="layerRow">Layer <input id="layer" type="range" min="0" value="0"><output id="index"></output></label>
    <div id="compare"></div>`;
  const v = d.profile?.volume || {},
    w = Number(v.width) || 0,
    h = Number(v.depth) || 0;
  text("title", d.kind === "slice" ? "Slice preview" : "Model preview");
  text("warning", d.warning || "");
  text(
    "bed",
    w && h
      ? [d.profile.model, w + " × " + h + " × " + v.height + " mm", v.origin === "lowerleft" ? "Lower-left origin" : "Center origin"].join(" · ")
      : "Configured bed unavailable",
  );
  const layers = d.layers || [];
  el("layerRow").hidden = !layers.length;
  el("layer").max = layers.length - 1;
  const facets = [];
  let center = [0, 0, 0], pivot = 0;
  if (d.mesh) {
    const f = new Float32Array(Uint8Array.from(atob(d.mesh), (x) => x.charCodeAt(0)).buffer);
    const lo = [Infinity, Infinity, Infinity],
      hi = lo.map((x) => -x);
    for (let i = 0; i < f.length; i++) {
      const j = i % 3;
      lo[j] = Math.min(lo[j], f[i]);
      hi[j] = Math.max(hi[j], f[i]);
    }
    pivot = (hi[2] - lo[2]) / 2;
    center = [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]];
    for (let i = 0; i < f.length; i += 9)
      facets.push([0, 3, 6].map((n) => center.map((m, j) => f[i + n + j] - m)));
  }
  text(
    "legend",
    [
      facets.length ? "Centered model" : "No model geometry",
      facets.length && !layers.length ? "Drag to rotate · Scroll to zoom" : "",
      layers.length ? "Layer paths" : d.kind === "slice" ? "No layer paths supplied" : "",
      d.highlight ? "Highlighted move" : "",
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
  const scene = el("scene");
  const baseScale = 540 / Math.max(w || 200, h || 200, v.height || 0);
  const initial = { yaw: 24 * Math.PI / 180, pitch: Math.asin(0.45), zoom: 1 };
  let camera = { ...initial }, drag, frame;
  function move(dx, dy, factor = 1) {
    camera.yaw += dx;
    camera.pitch = Math.max(-Math.PI / 2, Math.min(Math.PI / 2, camera.pitch + dy));
    camera.zoom = Math.max(0.25, Math.min(12, camera.zoom * factor));
    if (!frame) frame = requestAnimationFrame(draw);
  }
  function reset() {
    camera = { ...initial };
    move(0, 0);
  }
  scene.onpointerdown = (e) => {
    if (!e.isPrimary || e.button !== 0) return;
    scene.setPointerCapture(e.pointerId);
    drag = { id: e.pointerId, x: e.clientX, y: e.clientY };
  };
  scene.onpointermove = (e) => {
    if (drag?.id !== e.pointerId) return;
    move((e.clientX - drag.x) * 0.01, (e.clientY - drag.y) * 0.01);
    drag.x = e.clientX;
    drag.y = e.clientY;
  };
  scene.onlostpointercapture = () => { drag = null; };
  scene.ondblclick = reset;
  scene.addEventListener("wheel", (e) => {
    e.preventDefault();
    const unit = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? scene.clientHeight : 1;
    move(0, 0, Math.exp(-e.deltaY * unit * 0.002));
  }, { passive: false });
  scene.onkeydown = (e) => {
    switch (e.key) {
      case "ArrowLeft": move(-0.1, 0); break;
      case "ArrowRight": move(0.1, 0); break;
      case "ArrowUp": move(0, 0.1); break;
      case "ArrowDown": move(0, -0.1); break;
      case "+": case "=": move(0, 0, 1.15); break;
      case "-": move(0, 0, 1 / 1.15); break;
      case "Home": reset(); break;
      default: return;
    }
    e.preventDefault();
  };
  function draw() {
    frame = null;
    const c = scene.getContext("2d");
    c.clearRect(0, 0, 900, 540);
    const a = Math.cos(camera.yaw), b = Math.sin(camera.yaw),
      sin = Math.sin(camera.pitch), cos = Math.cos(camera.pitch),
      scale = camera.zoom * baseScale;
    // Orbit around the model midpoint, keeping the bed and toolpaths registered.
    const project = ([x, y, z]) => [
      450 + scale * (a * x - b * y),
      270 - scale * (sin * (b * x + a * y) + cos * (z - pivot)),
      cos * (b * x + a * y) - sin * (z - pivot),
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
          color("ring"),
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
            color("ring"),
          );
          line(
            [
              [-w / 2, y, 0],
              [w / 2, y, 0],
            ],
            color("ring"),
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
      c.fillStyle = "oklch(" + (0.44 + light * 0.38) + " 0.014 286)";
      c.beginPath();
      c.moveTo(...p);
      c.lineTo(...q);
      c.lineTo(...r);
      c.fill();
    }
    const layer = layers[el("layer").value];
    if (layer) {
      text("index", layer.number);
      for (const path of layer.paths) line(path.map(offset), color("foreground"), 3);
    }
    if (d.highlight) line(d.highlight.map(offset), color("destructive"), 6);
  }
  repaint = draw;
  el("layer").oninput = draw;
  draw();
}
