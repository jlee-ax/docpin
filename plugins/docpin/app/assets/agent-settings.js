export function settingsPointerPose(x, y, rect) {
  const distance = Math.hypot(Math.max(rect.left - x, 0, x - rect.right), Math.max(rect.top - y, 0, y - rect.bottom));
  return {
    near: rect.width > 0 ? Math.max(0, 1 - distance / 48) : 0,
    light: rect.width > 0 ? Math.max(0, Math.min(100, (x - rect.left) / rect.width * 100)) : 50,
  };
}

export function mountAgentSettings({ api, mode, button }) {
  const label = document.createElement("span");
  label.textContent = button.textContent;
  button.replaceChildren(label);
  button.insertAdjacentHTML("beforeend", '<svg data-update-mark viewBox="0 0 24 24" aria-hidden="true" focusable="false" hidden><circle cx="12" cy="12" r="10"/><path d="m8 12 4 4 4-4M12 8v8"/></svg>');
  const updateMark = button.querySelector("[data-update-mark]");
  const dialog = document.createElement("dialog");
  dialog.id = "agent-settings-dialog";
  dialog.className = "agent-settings";
  dialog.setAttribute("aria-labelledby", "agent-settings-title");
  button.setAttribute("aria-controls", dialog.id);
  button.setAttribute("aria-expanded", "false");
  dialog.innerHTML = `
    <header><h2 id="agent-settings-title">Model &amp; reasoning</h2><button type="button" data-close aria-label="Close settings"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg></button></header>
    <div class="agent-settings-body">
      <section><div class="agent-settings-account"><div><h3>Pi account</h3><p data-account>Connecting to Pi...</p></div><button type="button" data-login>Sign in</button></div>
        <div data-device hidden><a target="_blank" rel="noopener noreferrer">Continue on OpenAI</a><code></code></div>
      </section>
      <section class="agent-settings-update"><div><h3>Pi runtime</h3><p data-update-copy></p><p data-update-status role="status" aria-live="polite"></p></div><div class="agent-settings-update-actions"><button type="button" data-check-update><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.35-4.35"/></svg><span>Check for updates</span></button><button type="button" data-install-update hidden>Update</button></div></section>
      <section><label for="agent-model">Model</label><div class="agent-settings-model"><select id="agent-model"></select><button type="button" data-refresh aria-label="Refresh model list" title="Refresh model list"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8M21 3v5h-5M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16M8 16H3v5"/></svg></button></div><button type="button" data-probe><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M16.247 7.761a6 6 0 0 1 0 8.478M19.075 4.933a10 10 0 0 1 0 14.134M4.925 19.067a10 10 0 0 1 0-14.134M7.753 16.239a6 6 0 0 1 0-8.478"/><circle cx="12" cy="12" r="2"/></svg><span>Check connection</span></button></section>
      <section><label for="agent-profile">Reasoning profile</label><select id="agent-profile"><option value="quick">Quick</option><option value="evidence">Evidence</option><option value="history">History</option><option value="background">Background indexing</option></select><div data-roles></div></section>
      <p data-message role="status" aria-live="polite"></p>
    </div>
    <footer><span>Applies to new tasks</span><button type="button" data-cancel hidden>Stop</button><button type="button" data-apply>Apply</button></footer>`;
  document.body.append(dialog);
  const catalogSource = document.createElement("p");
  catalogSource.title = "Compatible OpenAI Codex models from the installed Pi catalog, in Pi order. Refresh reloads this catalog; new bundled models require a Pi update.";
  dialog.querySelector("[data-probe]").before(catalogSource);
  const headerSurface = button.closest("header");
  const motion = matchMedia("(hover: hover) and (pointer: fine) and (prefers-reduced-motion: no-preference) and (forced-colors: none)");
  let pointerFrame = 0, pointer = null;
  const resetPointer = () => {
    cancelAnimationFrame(pointerFrame);
    pointerFrame = 0;
    pointer = null;
    button.style.removeProperty("--settings-near");
    button.style.removeProperty("--settings-light");
  };
  headerSurface.addEventListener("pointermove", (event) => {
    if (!motion.matches || dialog.open || event.pointerType === "touch") return;
    pointer = { x: event.clientX, y: event.clientY };
    if (!pointerFrame) pointerFrame = requestAnimationFrame(() => {
      pointerFrame = 0;
      const pose = settingsPointerPose(pointer.x, pointer.y, button.getBoundingClientRect());
      button.style.setProperty("--settings-near", pose.near.toFixed(3));
      button.style.setProperty("--settings-light", `${pose.light.toFixed(2)}%`);
    });
  }, { passive: true });
  headerSurface.addEventListener("pointerleave", resetPointer);
  window.addEventListener("blur", resetPointer);
  window.addEventListener("resize", resetPointer, { passive: true });
  document.addEventListener("visibilitychange", resetPointer);
  motion.addEventListener("change", resetPointer);
  const el = (selector) => dialog.querySelector(selector);
  const model = el("#agent-model"), profile = el("#agent-profile");
  const labels = { parent: "Main reasoning", scout: "Search & inspection", planner: "Research planning", closure: "Evidence sufficiency", composition: "Answer composition", review: "Independent review", visual: "Visual inspection", knowledge: "Graph construction" };
  const messages = { connection_verified: "Connection verified.", signed_in: "Signed in. Check the selected model's connection.", refreshed: "Model list refreshed.", update_checked: "Pi update check complete.", updated: "Pi updated. New tasks use the selected version.", update_failed: "Pi update check failed. The current version is unchanged.", authentication_required: "Pi sign-in has expired. Sign in again.", model_unavailable: "This model is unavailable through Pi. The current model has not changed.", provider_unavailable: "The provider could not complete the connection check. Try again.", login_failed: "Sign-in did not complete. Check that device-code login is enabled in your OpenAI account, then try again.", worker_failed: "Pi could not complete this operation. Try again.", operation_timed_out: "The connection operation timed out. Try again." };
  let state = null, draft = null, revision = 0, timer = 0, busy = false, verified = "", verifiedAt = 0, signature = "";
  const active = () => ["queued", "running", "waiting"].includes(state?.operation?.state);
  const post = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const message = (text, error = false) => { el("[data-message]").textContent = text; el("[data-message]").dataset.error = String(error); };
  function header() {
    let text = state?.settings ? `${state.settings.model.split("/")[1]} / ${state.settings.modes[mode()]?.parent || "medium"}` : "Model settings";
    if (state?.auth === "signed_out") text = "Sign in to Pi";
    if (mode() === "quick" && state?.quick_transport === "thread") text = "Quick / Codex task";
    if (label.textContent !== text) label.textContent = text;
    const candidate = state?.pi_update_available;
    updateMark.toggleAttribute("hidden", !candidate);
    button.title = candidate ? `Model and reasoning settings. Pi ${candidate} update available.` : "Model and reasoning settings";
    button.setAttribute("aria-label", button.title);
  }
  function catalog() {
    const options = state?.models || [];
    model.replaceChildren();
    if (!options.some((item) => item.id === draft.model)) model.add(new Option(`${draft.model.split("/")[1]} (current)`, draft.model));
    for (const item of options) model.add(new Option(item.name, item.id));
    model.value = draft.model;
  }
  function roles() {
    const box = el("[data-roles]");
    box.replaceChildren();
    const capabilities = state?.models.find((item) => item.id === draft.model)?.efforts || [];
    for (const [role, value] of Object.entries(draft.modes[profile.value])) {
      const row = document.createElement("label"), select = document.createElement("select"), label = document.createElement("span");
      label.textContent = labels[role];
      select.setAttribute("aria-label", labels[role]);
      for (const effort of profile.value === "quick" ? ["low", "medium", "high"] : ["medium", "high"]) {
        const option = new Option(effort[0].toUpperCase() + effort.slice(1), effort);
        option.disabled = !capabilities.includes(effort);
        select.add(option);
      }
      select.value = value;
      select.addEventListener("change", () => { draft.modes[profile.value][role] = select.value; controls(); });
      row.append(label, select);
      box.append(row);
    }
  }
  function controls() {
    const working = busy || active() && state.operation.action !== "check_update";
    const operation = state?.operation;
    catalogSource.textContent = `${state?.pi_version ? `Pi ${state.pi_version}` : "Pi"} · OpenAI Codex · Vision + reasoning`;
    const candidate = state?.pi_update_available;
    const updateStatus = state?.pi_update_status;
    el(".agent-settings-update").dataset.candidate = String(Boolean(candidate));
    el(".agent-settings-update").dataset.status = updateStatus || "unknown";
    el("[data-update-copy]").textContent = candidate ? `Pi ${candidate} is available for DocPin.` : `Using Pi ${state?.pi_version || "..."}.`;
    el("[data-update-copy]").title = candidate ? "Passed local SDK, selected-model and DocPin extension-load checks." : "";
    const checkedAt = state?.pi_update_checked_at;
    const lastCheck = checkedAt ? `Last checked ${new Intl.DateTimeFormat("en", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }).format(new Date(checkedAt * 1000))}.` : "Not checked yet.";
    el("[data-update-status]").textContent = updateStatus === "checking" ? "Checking for updates..." : updateStatus === "failed" ? `Could not complete the update check. ${lastCheck}` : updateStatus === "checked" && !candidate ? `No compatible update available. ${lastCheck}` : lastCheck;
    el("[data-check-update] span").textContent = updateStatus === "failed" ? "Retry check" : checkedAt ? "Check again" : "Check for updates";
    el("[data-check-update]").dataset.emphasis = String(updateStatus === "failed" || updateStatus === "unknown");
    el("[data-install-update]").hidden = !candidate;
    for (const selector of ["[data-check-update]", "[data-install-update]"]) el(selector).disabled = working || !state?.worker_online;
    el("[data-check-update]").disabled ||= state?.pi_update_status === "checking" && !state?.operation?.automatic;
    el("[data-check-update]").dataset.checking = String(state?.pi_update_status === "checking");
    el("[data-install-update]").disabled ||= state?.auth !== "connected";
    el("[data-account]").textContent = !state?.worker_online ? "Pi worker offline" : state.auth === "connected" ? "Signed in with OpenAI" : state.auth === "signed_out" ? "Sign-in required" : "Checking account...";
    el("[data-login]").textContent = state?.auth === "connected" ? "Sign in again" : "Sign in";
    for (const selector of ["[data-login]", "[data-refresh]"]) el(selector).disabled = working || !state?.worker_online;
    el("[data-probe]").disabled = working || !state?.worker_online || state.auth !== "connected" || !state.models.some((item) => item.id === draft?.model);
    el("[data-probe]").dataset.checking = String(active() && operation?.action === "probe");
    el("[data-probe]").dataset.verified = String(verified === draft?.model && Date.now() - verifiedAt <= 295000);
    model.disabled = working;
    profile.disabled = working;
    for (const select of el("[data-roles]").querySelectorAll("select")) select.disabled = working;
    el("[data-apply]").disabled = working || !state?.worker_online || state.auth !== "connected" || verified !== draft?.model || Date.now() - verifiedAt > 295000;
    el("[data-cancel]").hidden = !active() || operation?.automatic || operation?.action === "install_update";
    const device = el("[data-device]");
    device.hidden = operation?.state !== "waiting" || !operation.login_url;
    if (!device.hidden) {
      device.querySelector("a").href = operation.login_url;
      device.querySelector("code").textContent = operation.user_code;
    } else {
      device.querySelector("a").removeAttribute("href");
      device.querySelector("code").textContent = "";
    }
  }
  async function refresh(reset = false) {
    const previous = state;
    state = await api("/api/agent-settings");
    if (previous?.auth !== state.auth || !state.worker_online) { verified = ""; verifiedAt = 0; }
    if (reset || !draft) {
      draft = structuredClone(state.settings);
      revision = state.revision;
      profile.querySelector('[value="quick"]').disabled = state.quick_transport === "thread";
      profile.value = mode() === "quick" && state.quick_transport === "thread" ? "evidence" : mode();
      catalog(); roles();
    } else if (JSON.stringify(previous?.models) !== JSON.stringify(state.models)) { catalog(); roles(); }
    header();
    const operation = state.operation;
    const nextSignature = `${operation?.id}:${operation?.state}`;
    if (operation && !operation.automatic && nextSignature !== signature) {
      signature = nextSignature;
      if (operation.state === "complete" && operation.code === "connection_verified") { verified = operation.model; verifiedAt = Date.now(); }
      if (active()) message(operation.action === "login" ? "Complete sign-in on OpenAI. This window can stay open." : operation.action === "probe" ? "Checking the selected model..." : operation.action === "check_update" ? "Checking Pi compatibility..." : operation.action === "install_update" ? "Preparing the new Pi runtime..." : "Refreshing model list...");
      else message(operation.state === "cancelled" ? "Operation stopped." : operation.code === "update_failed" && operation.action === "install_update" ? "Pi update failed. The current version is unchanged." : messages[operation.code] || "", operation.state === "failed");
    }
    controls();
  }
  async function perform(action) {
    if (action === "probe" || action === "login") { verified = ""; verifiedAt = 0; }
    busy = true; controls();
    try {
      await post("/api/agent-control", { action, model: draft.model, id: state.operation?.id });
      await refresh();
    } catch (error) { message(error.message, true); }
    finally { busy = false; controls(); }
  }
  const poll = async () => {
    try { if (!document.hidden) await refresh(); } catch { if (dialog.open) message("Cannot reach the DocPin server.", true); }
    timer = window.setTimeout(poll, dialog.open ? 2500 : 15000);
  };
  async function checkIfDue() {
    if (!state?.worker_online) return;
    try { await post("/api/agent-control", { action: "check_update_if_due" }); await refresh(); }
    catch { if (dialog.open) message("Cannot check for Pi updates right now.", true); }
  }
  button.addEventListener("click", async () => {
    resetPointer();
    window.clearTimeout(timer);
    dialog.showModal();
    button.setAttribute("aria-expanded", "true");
    busy = true; controls();
    try { await refresh(true); message(verified === draft.model ? "Connection verified." : "Check the selected model before applying changes."); }
    catch (error) { message(error.message, true); }
    finally { busy = false; controls(); timer = window.setTimeout(poll, 2500); }
    void checkIfDue();
  });
  dialog.addEventListener("close", () => { window.clearTimeout(timer); timer = window.setTimeout(poll, 15000); button.setAttribute("aria-expanded", "false"); button.focus(); });
  dialog.addEventListener("keydown", (event) => event.stopPropagation());
  dialog.addEventListener("click", (event) => {
    const rect = dialog.getBoundingClientRect();
    if (event.target === dialog && (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom)) dialog.close();
  });
  el("[data-close]").addEventListener("click", () => dialog.close());
  profile.addEventListener("change", roles);
  model.addEventListener("change", () => { draft.model = model.value; roles(); controls(); message("Check the selected model before applying changes."); });
  el("[data-login]").addEventListener("click", () => perform("login"));
  el("[data-refresh]").addEventListener("click", () => perform("refresh"));
  el("[data-probe]").addEventListener("click", () => perform("probe"));
  el("[data-check-update]").addEventListener("click", () => perform("check_update"));
  el("[data-install-update]").addEventListener("click", () => perform("install_update"));
  el("[data-cancel]").addEventListener("click", () => perform("cancel"));
  el("[data-apply]").addEventListener("click", async () => {
    busy = true; controls();
    try {
      state = { ...state, ...await post("/api/agent-settings", { revision, settings: draft }) };
      revision = state.revision; header(); message("Saved. New tasks will use these settings.");
    } catch (error) { message(error.message, true); }
    finally { busy = false; controls(); }
  });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) void refresh().then(checkIfDue).catch(() => {});
  });
  void refresh().then(checkIfDue).catch(() => {}).finally(() => { if (!dialog.open) timer = window.setTimeout(poll, 15000); });
  return { updateMode: header };
}
