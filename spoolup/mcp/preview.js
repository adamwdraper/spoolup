// Preview remains inspectable after submission. Print gets a separate card.
function review(d, updateProfile) {
  el("content").insertAdjacentHTML(
    "beforeend",
    `
    <section id="review">
      <div class="row"><b id="phase"></b><small id="amount"></small></div>
      <progress id="upload" aria-label="Sent"></progress>
      <small id="details"></small>
      <button id="prepare" class="primary" hidden>Prepare for printing</button>
      <div id="confirm" hidden>
        <p>Check that the bed is clear and the correct filament is loaded.</p>
        <button class="primary" id="start" disabled>Start print</button>
      </div>
      <p id="receipt" role="status"></p>
    </section>`,
  );
  const button = el("start"),
    prepare = el("prepare");
  let selected,
    submitted = false,
    ready = false;
  const status = () => call("operation_status", { operation_id: d.operation_id });
  function finish(message, hint = "") {
    submitted = true;
    button.disabled = true;
    prepare.hidden = el("confirm").hidden = el("upload").hidden = true;
    text("phase", message);
    text("receipt", hint);
    text("amount", "");
    return true;
  }
  function follow(x) {
    finish("Print started · " + time(x.started_at || x.observed_at || x.sample_time));
    stop();
    document.body.insertAdjacentHTML("beforeend", '<main id="live" class="card"></main>');
    monitor(x);
    return true;
  }
  function draw(x) {
    if (submitted || !button.isConnected) return true;
    if (x.profile && !selected) updateProfile(x.profile);
    if (x.review_state === "started") {
      if (x.operation_id === d.operation_id && x.host === d.host && x.revision === d.revision &&
          x.tracked_job && x.access_id) return follow(x);
      return finish("Print started", "Run unavailable · check the printer in chat.");
    }
    if (x.review_state === "submitted") {
      prepare.hidden = el("confirm").hidden = el("upload").hidden = true;
      text("phase", "Waiting for start confirmation");
      return false;
    }
    if (x.review_state === "expired")
      return finish("Access expired", "Request a fresh review in chat.");
    if (x.review_state === "superseded") return finish("Superseded by a newer preview");
    if (x.review_state === "unconfirmed") return finish("Start unconfirmed", "Check the job in chat.");
    if (x.review_state) return finish("Start already requested", "Check the job in chat.");
    if (x.error?.code === "profile_unavailable")
      return finish("Printer profile unavailable", "Check the active profile and OctoPrint permissions.");
    if (x.error)
      return finish(x.phase === "uncertain" ? "Receipt unconfirmed" : "Transfer stopped", x.error.code);
    if (x.phase === "preview_only") {
      if (!d.prepare_ticket || !d.start_request_id || !d.layers?.length || d.revision !== x.revision)
        return finish("Review unavailable", "Request a fresh print preview in chat.");
      text("phase", "Preview only");
      text("details", "Upload and verify this slice before choosing Start print.");
      el("upload").hidden = true;
      prepare.hidden = prepare.disabled = false;
      return true;
    }
    prepare.hidden = true;
    if (x.verified) {
      if (
        !d.start_request_id ||
        !d.layers?.length ||
        d.revision !== x.revision ||
        x.host !== d.host ||
        !x.path ||
        !x.access_id
      )
        return finish("Review unavailable", "Request a fresh print preview in chat.");
      selected = x;
      text("phase", "File verified");
      text("amount", bytes(x.total));
      text("details", x.path);
      el("details").title = x.path;
      el("upload").hidden = true;
      el("confirm").hidden = false;
      button.disabled = false;
      ready = true;
      return true;
    }
    el("upload").hidden = false;
    text(
      "phase",
      {
        preparing: "Preparing slice",
        sending: "Sending slice",
        queued: "Preparing transfer",
        authorizing: "Waiting for Mac login",
        awaiting_receipt: "Awaiting receipt",
        verifying: "Verifying bytes",
      }[x.phase] || x.phase,
    );
    if (x.total) {
      text("amount", bytes(x.sent) + " / " + bytes(x.total));
      el("upload").value = x.sent / x.total;
    }
    text(
      "details",
      x.phase === "sending" && x.bytes_per_second
        ? bytes(x.bytes_per_second) + "/s · " + duration(x.eta_seconds) + " left"
        : "",
    );
    if (x.phase === "sending" && Date.now() - Date.parse(x.observed_at) > 1600)
      stale("Stale · waiting for bytes");
    return false;
  }
  function stale(msg) {
    prepare.disabled = button.disabled = true;
    text("receipt", msg);
  }
  prepare.onclick = async (event) => {
    if (!event.isTrusted || submitted || prepare.disabled || prepare.hidden || document.hidden) return;
    prepare.disabled = true;
    stop();
    text("receipt", "Requesting upload…");
    try {
      const x = await call("confirm_preparation", {
        host: d.host,
        operation_id: d.operation_id,
        ticket: d.prepare_ticket,
      });
      if (!button.isConnected || closed) return;
      text("receipt", "");
      draw(x);
      if (!document.hidden) resume();
    } catch (e) {
      if (!button.isConnected) return;
      if (e.message === "review_required") return finish("Preview is no longer current");
      finish("Upload unconfirmed", "Check the transfer in chat before taking any further action.");
    }
  };
  button.onclick = async (event) => {
    if (!event.isTrusted || submitted || !ready || !selected || document.hidden) return;
    submitted = true;
    button.disabled = true;
    stop();
    text("receipt", "Checking file and printer…");
    const { host, path, revision, access_id } = selected;
    try {
      const x = await call("start_print", {
        host,
        path,
        revision,
        request_id: d.start_request_id,
        access_id,
      });
      if (!button.isConnected || closed) return;
      if (!x.observed || !x.job?.job_id)
        return finish("Start unconfirmed", "Check the job in chat before taking any further action.");
      follow({ ...x, host, access_id });
    } catch (e) {
      if (!button.isConnected) return;
      const messages = {
        changed_file: "Revision changed",
        review_required: "Preview is no longer current",
        access_expired: "Access expired",
        review_mismatch: "File no longer matches this preview",
        profile_changed: "Printer profile changed",
        profile_unavailable: "Printer profile unavailable",
        not_idle: "Printer is busy",
      };
      finish(messages[e.message] || "Start unconfirmed", "Check the file and printer in chat.");
    }
  };
  resume = () => {
    if (submitted) return;
    prepare.disabled = button.disabled = true;
    const watch = () =>
      poll(
        5000,
        status,
        (row) => {
          text("receipt", "");
          draw(row);
          return submitted;
        },
        stale,
      );
    if (ready || !prepare.hidden) watch();
    else
      poll(
        800,
        status,
        (x) => {
          text("receipt", "");
          const done = draw(x);
          if ((ready || !prepare.hidden) && !submitted) watch();
          return done;
        },
        stale,
      );
  };
  draw(d);
  if (!submitted && !document.hidden) resume();
}

function preview(d) {
  el("content").innerHTML = `
    <div class="row">
      <h1 id="title"></h1>
      <nav id="modes" aria-label="View">
        <button id="design">Design</button><button id="printMode">Print</button>
      </nav>
    </div>
    <p class="warn" id="warning"></p>
    <div id="viewport">
      <canvas id="scene" width="900" height="540" tabindex="0"
        title="Drag to rotate · Shift-drag to pan · Scroll to zoom · Double-click to reset"
        aria-label="Preview. Arrow keys rotate, shift and arrows pan, plus and minus zoom, Home resets."></canvas>
      <nav id="views" aria-label="Camera angle">
        <button id="front">Front</button><button id="top">Top</button>
        <button id="side">Side</button><button id="iso">3D</button>
        <button id="expand" aria-label="Expand preview" title="Expand preview">⛶</button>
      </nav>
    </div>
    <p id="bed"></p>
    <div id="slicer">
      <label id="layerRow">Layer <input id="layer" type="range" min="0"><output id="index"></output></label>
      <nav id="filters" aria-label="Visible paths"></nav>
    </div>
    <p id="legend"></p>
    <div id="compare"></div>`;
  const layers = d.layers || [];
  let print = !!layers.length || !d.mesh;
  let v,
    w,
    h,
    modelScale = 1,
    dimensions;
  function profile(data) {
    v = data?.volume || {};
    w = Number(v.width) || 0;
    h = Number(v.depth) || 0;
  }
  profile(d.profile);
  text(
    "host",
    ["SpoolUp", print ? "Print preview" : "Model preview", d.host].filter(Boolean).join(" · "),
  );
  const name = d.estimates?.[0]?.label;
  text("title", (name !== "Slice" && name) || d.title || (print ? "Slice preview" : "Model preview"));
  text("warning", d.warning || "");
  const slider = el("layer");
  slider.max = Math.max(0, layers.length - 1);
  slider.value = slider.max;
  const kinds = new Map([
    ["perimeter", "Perimeters"],
    ["infill", "Infill"],
    ["support", "Supports"],
    ["travel", "Travel"],
    ["other", "Other"],
  ]);
  const palette = {
    perimeter: "chart-2",
    infill: "chart-1",
    support: "chart-3",
    travel: "muted-foreground",
    other: "chart-5",
  };
  const enabled = new Set(["perimeter", "infill", "support", "other"]);
  const available = new Set(layers.flatMap((row) => row.types || ["perimeter"]));
  for (const [key, label] of kinds) {
    if (!available.has(key)) continue;
    const button = document.createElement("button");
    button.textContent = label;
    button.style.setProperty("--swatch", "var(--" + palette[key] + ")");
    button.setAttribute("aria-pressed", enabled.has(key));
    button.onclick = () => {
      if (enabled.has(key)) enabled.delete(key);
      else enabled.add(key);
      button.setAttribute("aria-pressed", enabled.has(key));
      draw();
    };
    el("filters").append(button);
  }
  const facets = [];
  let center = [0, 0, 0],
    pivot = 0;
  if (d.mesh) {
    const f = new Float32Array(Uint8Array.from(atob(d.mesh), (x) => x.charCodeAt(0)).buffer);
    const lo = [Infinity, Infinity, Infinity],
      hi = lo.map((x) => -x);
    for (let i = 0; i < f.length; i++) {
      const j = i % 3;
      lo[j] = Math.min(lo[j], f[i]);
      hi[j] = Math.max(hi[j], f[i]);
    }
    const spans = hi.map((v, i) => v - lo[i]);
    dimensions = spans.map((n) => +n.toFixed(2)).join(" × ") + " mm";
    modelScale = 388 / (Math.max(...spans) || 1);
    pivot = (hi[2] - lo[2]) / 2;
    center = [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]];
    for (let i = 0; i < f.length; i += 9)
      facets.push([0, 3, 6].map((n) => center.map((m, j) => f[i + n + j] - m)));
  }
  el("modes").hidden = !d.mesh || !layers.length;
  el("design").onclick = () => {
    print = false;
    reset();
  };
  el("printMode").onclick = () => {
    print = true;
    reset();
  };
  el("expand").onclick = async () => {
    const viewport = el("viewport");
    if (document.fullscreenElement) return document.exitFullscreen();
    try {
      await viewport.requestFullscreen();
    } catch {
      viewport.classList.toggle("wide");
    }
  };
  for (const item of d.estimates || []) {
    const node = document.createElement("section");
    node.textContent = [
      item === d.estimates[0] ? null : item.label,
      item.material,
      ...[["infill_percent", "% infill"]].map(([k, u]) => (item[k] != null ? item[k] + u : null)),
      item.supports == null ? null : item.supports ? "Supports" : "No supports",
    ]
      .filter(Boolean)
      .join(" · ");
    const metrics = document.createElement("div");
    metrics.className = "estimates";
    for (const [label, value] of [
      ["Print time", item.seconds != null ? duration(item.seconds) : null],
      ["Filament", item.grams != null ? item.grams + " g" : null],
      ["Layer height", item.layer_mm != null ? item.layer_mm + " mm" : null],
    ]) {
      if (value == null) continue;
      const cell = document.createElement("div"),
        key = document.createElement("small"),
        amount = document.createElement("strong");
      key.textContent = label;
      amount.textContent = value;
      cell.append(amount, key);
      metrics.append(cell);
    }
    if (metrics.childElementCount) node.prepend(metrics);
    if (node.textContent) el("compare").append(node);
  }
  const scene = el("scene");
  const points = layers.flatMap((layer) => layer.paths.flat());
  const bounds = [0, 1, 2].map((i) =>
    points.reduce(([a, b], p) => [Math.min(a, p[i]), Math.max(b, p[i])], [Infinity, -Infinity]),
  );
  const spread = points.length ? Math.max(1, ...bounds.map(([lo, hi]) => hi - lo)) : 200;
  const midpoint = bounds.map(([lo, hi]) => (points.length ? (lo + hi) / 2 : 0));
  const initial = { yaw: (24 * Math.PI) / 180, pitch: Math.asin(0.52), zoom: 1, x: 0, y: 0 };
  for (const [name, yaw, pitch] of [
    ["front", 0, 0],
    ["top", 0, Math.PI / 2],
    ["side", Math.PI / 2, 0],
    ["iso", initial.yaw, initial.pitch],
  ]) {
    el(name).onclick = () => {
      camera = { ...initial, yaw, pitch };
      draw();
    };
  }
  let camera = { ...initial },
    drag,
    frame;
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
    if (!e.isPrimary || ![0, 1].includes(e.button)) return;
    scene.setPointerCapture(e.pointerId);
    drag = { pan: e.shiftKey || e.button === 1, id: e.pointerId, x: e.clientX, y: e.clientY };
  };
  scene.onpointermove = (e) => {
    if (drag?.id !== e.pointerId) return;
    if (drag.pan) {
      camera.x += ((e.clientX - drag.x) * 900) / scene.clientWidth;
      camera.y += ((e.clientY - drag.y) * 540) / scene.clientHeight;
      move(0, 0);
    } else move((e.clientX - drag.x) * 0.01, (e.clientY - drag.y) * 0.01);
    drag.x = e.clientX;
    drag.y = e.clientY;
  };
  scene.onlostpointercapture = () => {
    drag = null;
  };
  scene.ondblclick = reset;
  scene.addEventListener(
    "wheel",
    (e) => {
      e.preventDefault();
      const unit = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? scene.clientHeight : 1;
      move(0, 0, Math.exp(-e.deltaY * unit * 0.002));
    },
    { passive: false },
  );
  scene.onkeydown = (e) => {
    if (e.shiftKey && e.key.startsWith("Arrow")) {
      camera.x += e.key === "ArrowRight" ? 20 : e.key === "ArrowLeft" ? -20 : 0;
      camera.y += e.key === "ArrowDown" ? 20 : e.key === "ArrowUp" ? -20 : 0;
      move(0, 0);
      e.preventDefault();
      return;
    }
    switch (e.key) {
      case "ArrowLeft":
        move(-0.1, 0);
        break;
      case "ArrowRight":
        move(0.1, 0);
        break;
      case "ArrowUp":
        move(0, 0.1);
        break;
      case "ArrowDown":
        move(0, -0.1);
        break;
      case "+":
      case "=":
        move(0, 0, 1.15);
        break;
      case "-":
        move(0, 0, 1 / 1.15);
        break;
      case "Home":
        reset();
        break;
      default:
        return;
    }
    e.preventDefault();
  };
  function draw() {
    if (!scene.isConnected) return;
    frame = null;
    const c = scene.getContext("2d");
    c.clearRect(0, 0, 900, 540);
    el("design").setAttribute("aria-pressed", !print);
    el("printMode").setAttribute("aria-pressed", print);
    el("slicer").hidden = !print || !layers.length;
    text(
      "bed",
      print
        ? w && h
          ? [
              d.profile?.model,
              w + " × " + h + " × " + (v.height || "—") + " mm",
              d.profile?.nozzle_mm ? d.profile.nozzle_mm + " mm nozzle" : "",
            ]
              .filter(Boolean)
              .join(" · ")
          : "Bed dimensions unavailable"
        : dimensions,
    );
    text(
      "legend",
      print
        ? [
            !layers.length ? "No layer paths supplied" : "",
            d.sampled ? "Sampled layers" : "",
            d.partial_paths ? "Partial preview · some moves omitted" : "",
            d.highlight ? "Highlighted move" : "",
            layers.length ? "Showing paths through the selected layer" : "",
          ]
            .filter(Boolean)
            .join(" · ")
        : "Drag to rotate · Shift-drag to pan · Scroll to zoom",
    );
    const baseScale = !print ? modelScale : w && h ? 648 / Math.max(w, h, v.height || 0) : 400 / spread;
    const focus = print ? midpoint[2] : pivot;
    const a = Math.cos(camera.yaw),
      b = Math.sin(camera.yaw),
      sin = Math.sin(camera.pitch),
      cos = Math.cos(camera.pitch),
      scale = camera.zoom * baseScale;
    // Orbit around the model midpoint, keeping the bed and toolpaths registered.
    const project = ([x, y, z]) => [
      450 + camera.x + scale * (a * x - b * y),
      270 + camera.y - scale * (sin * (b * x + a * y) + cos * (z - focus)),
      cos * (b * x + a * y) - sin * (z - focus),
    ];
    const offset = ([x, y, z]) =>
      !w || !h
        ? [x - midpoint[0], y - midpoint[1], z]
        : v.origin === "lowerleft"
          ? [x - w / 2, y - h / 2, z]
          : [x, y, z];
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
    if (print && w && h) {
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
    if (!print) {
      c.save();
      c.translate(...project([0, 0, 0]).slice(0, 2));
      c.scale(1, Math.max(0.08, Math.abs(sin)));
      const radius = (scale * 214) / modelScale;
      const shadow = c.createRadialGradient(0, 0, 0, 0, 0, radius);
      shadow.addColorStop(0, "#0004");
      shadow.addColorStop(1, "#0000");
      c.fillStyle = shadow;
      c.fillRect(-radius, -radius, 2 * radius, 2 * radius);
      c.restore();
    }
    const faces = print ? [] : facets.map((face) => face.map(project));
    const depth = (t) => t[0][2] + t[1][2] + t[2][2];
    faces.sort((x, y) => depth(y) - depth(x));
    for (const [p, q, r] of faces) {
      const [x, y, z] = q.map((n, i) => n - p[i]),
        [u, t, s] = r.map((n, i) => n - p[i]);
      const nx = y * s - z * t,
        ny = z * u - x * s,
        nz = x * t - y * u;
      const light = Math.abs(0.4 * nx + 0.6 * ny + 0.65 * nz) / (Math.hypot(nx, ny, nz) || 1);
      c.fillStyle = d.color
        ? "color-mix(in srgb," +
          d.color +
          " 72%,rgb(" +
          [1, 1, 1].map(() => Math.round(light * 255)).join(",") +
          "))"
        : "oklch(" + (0.44 + light * 0.38) + " 0.06 241)";
      c.beginPath();
      c.moveTo(...p);
      c.lineTo(...q);
      c.lineTo(...r);
      c.fill();
    }
    if (!print) return;
    const layer = layers[slider.value];
    if (layer) {
      text("index", layer.number + " / " + (d.layer_count || layers.length));
      for (let i = 0; i <= Number(slider.value); i++) {
        const row = layers[i];
        c.globalAlpha = row === layer ? 1 : 0.55;
        row.paths.forEach((path, j) => {
          const type = row.types?.[j] || "perimeter";
          if (enabled.has(type))
            line(
              path.map(offset),
              color(palette[type]),
              type === "travel" ? 1.4 : row === layer ? 3.5 : 2,
            );
        });
      }
      c.globalAlpha = 1;
    }
    if (d.highlight) line(d.highlight.map(offset), color("destructive"), 6);
  }
  repaint = draw;
  slider.oninput = draw;
  draw();
  if (d.operation_id)
    review(d, (data) => {
      d.profile = data;
      profile(data);
      draw();
    });
}
