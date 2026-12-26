// The only outbound call from this view is operation_status.
const setupTitles = {
  provision: "Set up OctoPi",
  install_image: "Install OctoPi",
  verify_image: "Check OctoPi image",
  onboard_octoprint: "Set up OctoPrint",
  detect_printers: "Find USB printers",
  configure_printer: "Printer profile",
  connect_printer: "Connect printer",
  verify_printer: "Verify printer",
};
const setupLabels = new Map(Object.entries({
  insert_sd_card: "Insert a backed-up SD card into the Mac",
  image: "Preparing and checking the OctoPi image",
  download: "Downloading OctoPi",
  authorize_wifi: "Review Wi-Fi settings on the Mac",
  approve_erase: "Review the card and erase request on the Mac",
  authorize_disk: "Check the Mac for disk access prompts",
  writing: "Writing the SD card",
  verifying: "Verifying the SD card",
  move_card_and_power_on: "Card safely ejected",
  discovery: "Looking for OctoPrint",
  verifying_device: "Verifying the Pi’s identity",
  approve_account_setup: "Review OctoPrint account setup on the Mac",
  creating_administrator: "Creating the administrator account",
  configuring_octoprint: "Configuring OctoPrint",
  finishing_wizard: "Finishing OctoPrint setup",
  detecting_printer: "Checking USB devices and Pi health",
  unlock_octoprint: "Authenticate on the Mac",
  saving_printer_profile: "Saving the printer profile",
  approve_printer_connection: "Review the printer connection on the Mac",
  connecting_printer: "Connecting to the printer",
  checking_temperatures: "Checking temperature readings",
}));
function setupView(initial) {
  el("content").innerHTML = `
    <section>
      <div class="row"><b id="task"></b><small id="badge"></small></div>
      <h1 id="step"></h1>
      <progress id="meter" max="100" aria-label="Current step"></progress>
      <p id="measure" class="metric"></p>
      <p id="hint"></p><small id="stamp"></small>
    </section>
    <details id="history"><summary>Setup activity</summary><ol id="steps"></ol></details>`;
  text("task", setupTitles[initial.setup_tool] || "Printer setup");
  const id = initial.operation_id;
  let previous;
  function draw(x) {
    const event = x.event || {};
    const done = !id || !!x.error || ["failed", "complete", "uncertain"].includes(x.phase);
    const step = event.action || event.stage;
    const steps = x.setup_steps || [];
    const waiting = x.phase === "waiting";
    let title = setupLabels.get(step) || (x.phase === "queued" ? "Starting…" : "Working…");
    let hint = "";
    let amount = "";
    let percent;
    if (x.error) {
      title = event.status === "cancelled" || x.error.code === "cancelled" ? "Cancelled" :
        x.outcome === "uncertain" ? "Outcome unknown" : "Setup stopped";
      hint = event.guidance || String(x.error.code).replaceAll("_", " ");
      if (x.outcome === "uncertain" || x.error.code === "unknown_operation")
        hint += ". Check the current state before taking any further action.";
    } else if (done) {
      title = event.communication_verified ? "Printer communication verified" :
        event.profile_verified ? "Printer profile verified" :
        event.preview ? "Profile preview · no changes" :
        event.octoprint_configured ? "OctoPrint configured" :
        event.image_verified && !event.card_ejected ? "Image verified" :
        event.page ? "OctoPrint found" : "Check complete";
      if (event.communication_verified) hint = "Physical print readiness is still unconfirmed.";
      else if (event.candidates) hint = "USB candidates found · " + event.candidates.length;
      else hint = event.guidance || "";
    } else if (step === "download" && x.download_bytes != null) {
      amount = bytes(x.download_bytes);
      if (x.download_total > 0) {
        percent = Math.min(100, Math.floor(100 * x.download_bytes / x.download_total));
        amount += " of " + bytes(x.download_total) + " · " + percent + "%";
      }
    } else if (["writing", "verifying", "authorize_disk"].includes(step)) {
      hint = "Leave the card in the Mac until safe ejection is confirmed.";
      if (Number.isFinite(event.percent)) {
        percent = event.percent;
        amount = percent + "%";
      }
    } else if (step === "approve_erase") {
      hint = "Approval permanently erases the selected card. Check the device and size.";
    } else if (["discovery", "move_card_and_power_on"].includes(step) &&
               (event.card_ejected || steps.includes("move_card_and_power_on"))) {
      hint = "Card safely ejected. Insert it into the powered-off Pi, then power on the Pi. First boot can take several minutes.";
    } else if (step === "approve_printer_connection") {
      hint = "Connecting may reset the printer. Check that it’s idle and safe.";
    } else if (event.connection_state) hint = event.connection_state;
    statusMessage("");
    text("step", title);
    text("badge", x.error ? "Stopped" : done ? "Finished" : waiting ? "Your turn" : "In progress");
    text("hint", hint);
    text("measure", amount);
    text("stamp", "Last event · " + time(x.observed_at));
    const meter = el("meter");
    meter.hidden = done || waiting;
    if (percent == null) meter.removeAttribute("value");
    else meter.value = percent;
    const key = steps.join("|");
    if (key !== previous) {
      previous = key;
      el("history").hidden = !steps.length;
      el("steps").replaceChildren(...steps.map((s) => {
        const row = document.createElement("li");
        row.textContent = setupLabels.get(s) || s;
        return row;
      }));
    }
    return done;
  }
  if (draw(initial)) return;
  resume = () => poll(1000,
    () => call("operation_status", { operation_id: id }),
    (x) => {
      if (!x.error && (x.operation_id !== id || x.setup_tool !== initial.setup_tool))
        throw Error("Operation changed");
      return draw(x);
    },
    (reason) => {
      statusMessage(reason + " · Check setup in chat before continuing.");
      text("badge", "Last known state");
      text("hint", "");
      text("step", "Waiting for a fresh update");
      text("measure", "");
      el("meter").hidden = true;
    });
  resume();
}
