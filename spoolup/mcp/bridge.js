// MCP Apps 2026-01-26. The parent is the only transport. No external requests.
const systemTheme = matchMedia("(prefers-color-scheme: dark)");
let hostTheme, repaint = () => {};
function applyTheme(context) {
  if (context?.theme === "dark" || context?.theme === "light") hostTheme = context.theme;
  const dark = hostTheme ? hostTheme === "dark" : systemTheme.matches;
  document.documentElement.classList.toggle("dark", dark);
  repaint();
}
const systemChanged = () => applyTheme();
systemTheme.addEventListener("change", systemChanged);
applyTheme();
const pending = new Map();
let seq = 0,
  closed = false,
  dispose = () => {};
function post(msg) {
  if (!closed) parent.postMessage({ jsonrpc: "2.0", ...msg }, "*");
}
function rpc(method, params) {
  return new Promise((resolve, reject) => {
    const id = ++seq;
    const timeout = setTimeout(() => {
      pending.delete(id);
      reject(Error("timeout"));
    }, 12000);
    pending.set(id, (m) => {
      clearTimeout(timeout);
      m.error ? reject(Error("disconnected")) : resolve(m.result);
    });
    post({ id, method, params });
  });
}
async function call(name, args) {
  const r = await rpc("tools/call", { name, arguments: args });
  if ((r.isError && name !== "operation_status") || !r.structuredContent)
    throw Error(r.structuredContent?.error?.code || "unavailable");
  return { ...r.structuredContent, ...r._meta };
}
function destroy() {
  if (closed) return;
  closed = true;
  systemTheme.removeEventListener("change", systemChanged);
  dispose();
  stop();
  for (const cb of pending.values()) cb({ error: true });
  pending.clear();
}
let delivery = 0;
async function deliver(result) {
  const id = ++delivery;
  const data = { ...result?.structuredContent, ...result?._meta };
  if (view === "preview" && !data.error) {
    try {
      if (data.preview_gzip) {
        const bytes = Uint8Array.from(atob(data.preview_gzip), (ch) => ch.charCodeAt(0));
        const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"));
        const geometry = await new Response(stream).json();
        data.layers = geometry.layers;
        data.mesh = geometry.mesh;
      }
      if (!data.layers?.length && (!data.mesh || data.operation_id || data.kind === "slice"))
        throw Error("missing preview");
    } catch {
      data.error = { code: "Preview data unavailable. Check the upload status in chat before trying again." };
    }
  }
  if (!closed && id === delivery) render(data);
}
window.addEventListener("pagehide", (event) => {
  if (event.persisted) stop();
  else destroy();
});
window.addEventListener("pageshow", (event) => {
  if (event.persisted && !sources.length) visibilityChanged();
});
window.addEventListener("message", (e) => {
  const m = e.data;
  if (closed || e.source !== parent || m?.jsonrpc !== "2.0") return;
  if (m.method === "ui/notifications/host-context-changed") {
    applyTheme(m.params);
  } else if (m.method === "ping") {
    post({ id: m.id, result: {} });
  } else if (m.method === "ui/resource-teardown") {
    post({ id: m.id, result: {} });
    destroy();
  } else if (m.method === "ui/notifications/tool-result")
    deliver(m.params);
  else if (!m.method && pending.has(m.id)) {
    pending.get(m.id)(m);
    pending.delete(m.id);
  }
});
rpc("ui/initialize", {
  protocolVersion: "2026-01-26",
  appInfo: { name: "SpoolUp", version: "0.1.0" },
  appCapabilities: {},
})
  .then((result) => {
    applyTheme(result.hostContext);
    post({ method: "ui/notifications/initialized", params: {} });
    if (typeof ResizeObserver !== "undefined") {
      const observer = new ResizeObserver(() => {
        if (closed) observer.disconnect();
        else
          post({
            method: "ui/notifications/size-changed",
            params: { height: document.body.scrollHeight },
          });
      });
      observer.observe(document.body);
      dispose = () => observer.disconnect();
    }
  })
  .catch(() => statusMessage("Host bridge unavailable"));
