"use strict";
/* New spec: describe a change, review the drafted spec, save it, and optionally run the factory.
   Loaded after app.js and uses its helpers (api, toast, poll, esc, $, S). */

const SPEC_DIALOG = { step: "ask", prompt: "", target: "", draft: null, error: "", timer: null, started: 0 };
const QUEUE_LABEL = { queued: "Queued", running: "Running", saved: "Saved", done: "Done", failed: "Failed" };

function queueHtml(queue) {
  const cutoff = now() - 600;
  return queue.filter((q) => q.state !== "canceled" && (["queued", "running"].includes(q.state) || (q.ended || 0) > cutoff))
    .map((q) => {
      const cancel = q.state === "queued"
        ? `<button class="queue-cancel" type="button" data-cancel="${esc(q.id)}" title="Remove from the queue">Cancel</button>` : "";
      const done = q.outcome === "merged" ? "Merged" : q.outcome === "pr_open" ? "PR open" : null;
      return `<li class="queue-item ${esc(q.state)}">
        <span class="dot"></span><span class="title" title="${esc(q.file)}">${esc(q.title)}</span>
        <span><span class="tag ${esc(q.state)}">${esc(done || QUEUE_LABEL[q.state] || q.state)}</span>${cancel}</span>
        ${q.note ? `<span class="note">${esc(q.note)}</span>` : ""}</li>`;
    }).join("");
}

function openSpecDialog() {
  Object.assign(SPEC_DIALOG, { step: "ask", draft: null, error: "" });
  renderSpecDialog();
  $("spec-dialog").showModal();
}

function closeSpecDialog() {
  clearInterval(SPEC_DIALOG.timer);
  $("spec-dialog").close();
}

function dialogShell(title, body, foot) {
  return `<div class="modal-head"><h2 id="spec-dialog-title">${esc(title)}</h2>
      <button class="modal-x" type="button" data-close aria-label="Close">×</button></div>
    <div class="modal-body">${body}</div><div class="modal-foot">${foot}</div>`;
}

function renderSpecDialog() {
  const d = SPEC_DIALOG, dlg = $("spec-dialog");
  const err = d.error ? `<p class="form-error" role="alert">${esc(d.error)}</p>` : "";
  if (d.step === "ask") {
    const specs = (S.state?.specs || []).map((s) =>
      `<option value="${esc(s.file)}"${s.file === d.target ? " selected" : ""}>${String(s.number).padStart(4, "0")} · ${esc(s.title)} (${esc((SPEC_STATUS[s.status] || s.status || "").toLowerCase())})</option>`).join("");
    dlg.innerHTML = dialogShell("New spec", `${err}
      <label class="field"><span>What should change?</span>
        <textarea id="spec-prompt" rows="6" maxlength="4000" placeholder="e.g. Add a search command that finds items by text, ignoring case.">${esc(d.prompt)}</textarea></label>
      <label class="field"><span>Apply to</span>
        <select id="spec-target"><option value="">Let the model decide: new spec or revise an existing one</option>${specs}</select></label>
      <p class="hint">The model drafts a spec for you to review and edit. Nothing runs until you save.</p>`,
      `<button class="btn" type="button" data-close>Cancel</button>
       <button class="btn btn-primary" type="button" id="spec-draft">Draft spec</button>`);
    $("spec-prompt").focus();
  } else if (d.step === "drafting") {
    dlg.innerHTML = dialogShell("Drafting spec", `<div class="drafting"><span class="spinner"></span>
      <span>Writing the spec with ${esc(S.state?.config?.model || "the model")}… <span id="draft-secs">0s</span></span></div>`,
      `<button class="btn" type="button" data-close>Cancel</button>`);
  } else {
    const dr = d.draft, isNew = dr.action === "new";
    dlg.innerHTML = dialogShell("Review spec", `${err}
      <div class="draft-kind"><span class="tag">${isNew ? "New spec" : "Revises"}</span>
        <span class="mono">${isNew ? "numbered when saved" : esc(dr.file)}</span></div>
      <label class="field"><span>Spec (markdown). Edit anything before saving.</span>
        <textarea id="spec-text" class="spec-text" spellcheck="false">${esc(dr.text)}</textarea></label>
      ${dr.previous ? `<details class="prev"><summary>Previous version</summary><pre>${esc(dr.previous)}</pre></details>` : ""}`,
      `<label class="check"><input type="checkbox" id="spec-run" ${d.run === false ? "" : "checked"}> Run the factory after saving</label>
       <button class="btn" type="button" id="spec-back">Back</button>
       <button class="btn btn-primary" type="button" id="spec-save">Save spec</button>`);
    syncSaveLabel();
  }
}

function syncSaveLabel() {
  const run = $("spec-run"), save = $("spec-save");
  if (run && save) save.textContent = run.checked ? "Save & run factory" : "Save spec";
}

async function draftSpec() {
  const d = SPEC_DIALOG;
  d.prompt = $("spec-prompt").value.trim();
  d.target = $("spec-target").value;
  if (!d.prompt) { d.error = "Describe the feature or change you want."; renderSpecDialog(); return; }
  d.error = ""; d.step = "drafting"; d.started = Date.now();
  renderSpecDialog();
  try {
    const { id } = await api("/api/specs/draft", { prompt: d.prompt, target: d.target || null });
    clearInterval(d.timer);
    d.timer = setInterval(async () => {
      const secs = $("draft-secs");
      if (secs) secs.textContent = fmtDur((Date.now() - d.started) / 1000);
      try {
        const res = await api(`/api/specs/draft/${id}`);
        if (res.status === "running") return;
        clearInterval(d.timer);
        if (res.status === "done") { d.draft = res.draft; d.step = "review"; d.error = ""; } else { d.step = "ask"; d.error = res.error; }
        if ($("spec-dialog").open) renderSpecDialog();
      } catch (err) { clearInterval(d.timer); d.step = "ask"; d.error = err.message; renderSpecDialog(); }
    }, 1000);
  } catch (err) { d.step = "ask"; d.error = err.message; renderSpecDialog(); }
}

async function saveSpec() {
  const d = SPEC_DIALOG, run = $("spec-run").checked;
  const text = $("spec-text").value;
  d.run = run;
  try {
    const item = await api("/api/specs/save", { action: d.draft.action, file: d.draft.file, text, run });
    closeSpecDialog();
    toast(run ? `Queued: ${item.title}` : `Saved ${item.file}`);
    S.followLatest = true;
    poll();
  } catch (err) { d.draft.text = text; d.error = err.message; renderSpecDialog(); }
}

function setupSpecDialog() {
  const dlg = $("spec-dialog");
  $("new-spec-btn").onclick = openSpecDialog;
  dlg.addEventListener("click", (e) => {
    if (e.target === dlg || e.target.closest("[data-close]")) return closeSpecDialog();
    if (e.target.id === "spec-draft") return draftSpec();
    if (e.target.id === "spec-save") return saveSpec();
    if (e.target.id === "spec-back") { SPEC_DIALOG.draft.text = $("spec-text").value; SPEC_DIALOG.step = "ask"; SPEC_DIALOG.error = ""; renderSpecDialog(); }
  });
  dlg.addEventListener("change", (e) => { if (e.target.id === "spec-run") syncSaveLabel(); });
  dlg.addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
      if (SPEC_DIALOG.step === "ask") draftSpec(); else if (SPEC_DIALOG.step === "review") saveSpec();
    }
  });
  dlg.addEventListener("close", () => clearInterval(SPEC_DIALOG.timer));
  $("spec-list").addEventListener("click", async (e) => {
    const id = e.target.dataset?.cancel;
    if (!id) return;
    try { await api(`/api/queue/${encodeURIComponent(id)}/cancel`, {}); } catch (err) { toast(err.message, true); }
    poll();
  });
}

setupSpecDialog();
