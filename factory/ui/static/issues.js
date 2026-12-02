"use strict";
/* GitHub issues: the confirm bar under the header and the Needs input tab.
   Uses api, toast, poll, esc, $, S and fmtWhen from app.js. Issue text is always escaped. */

const ISSUES = { shown: "", bar: "", busy: new Set(), drafts: {} };
const KIND_TEXT = { add: "Add", change: "Change", fix: "Fix", remove: "Remove" };

function issueLink(i) {
  const safe = /^https:\/\/github\.com\//.test(i.url) ? i.url : "#";
  return `<a href="${esc(safe)}" target="_blank" rel="noopener">#${Number(i.number)}</a>`;
}

function renderIssues() {
  const data = S.state?.issues;
  if (!data) return;
  renderIssueBar(data.items);
  const waiting = data.items.filter((i) => ["needs_input", "error"].includes(i.state)).length;
  $("input-count").hidden = !waiting;
  $("input-count").textContent = waiting || "";
  renderInput(data);
}

function renderIssueBar(items) {
  const ask = items.filter((i) => i.state === "confirm").sort((a, b) => a.number - b.number);
  const bar = $("issue-bar"), i = ask[0];
  const key = i ? JSON.stringify([i.number, i.title, i.summary, i.specs, i.note, ask.length, ISSUES.busy.has(i.number)]) : "";
  if (key === ISSUES.bar) return;
  ISSUES.bar = key;
  bar.hidden = !i;
  if (!i) { bar.innerHTML = ""; return; }
  const dis = ISSUES.busy.has(i.number) ? " disabled" : "";
  bar.innerHTML = `<div class="ib-text">
      <div class="ib-title">Should the factory work on issue ${issueLink(i)}? <span class="ib-name">${esc(i.title)}</span></div>
      <div class="ib-sub"><span class="tag">${esc(KIND_TEXT[i.kind] || "Change")}</span> ${esc(i.summary)} <span class="muted">· by ${esc(i.author)}${ask.length > 1 ? ` · ${ask.length - 1} more waiting` : ""}</span></div>
      ${(i.specs || []).length ? `<div class="ib-sub muted">Once merged, marked as rejected: ${esc(i.specs.join(", "))}</div>` : ""}
      ${i.note ? `<div class="ib-note">${esc(i.note)}</div>` : ""}
    </div>
    <button class="btn" type="button" data-issue="${Number(i.number)}" data-act="dismiss"${dis}>No</button>
    <button class="btn btn-primary" type="button" data-issue="${Number(i.number)}" data-act="approve"${dis}>Yes, work on it</button>`;
}

const ISSUE_STATE = {
  new: "Waiting to be read", reading: "Reading…", confirm: "Waiting for your yes or no", needs_input: "Needs input",
  error: "Could not be read", drafting: "Writing the spec…", queued: "Spec written", dismissed: "Dismissed", closed: "Closed on GitHub",
};

function issueStatus(i) {
  if (i.run) {
    if (i.run.outcome === "merged") return "Merged";
    if (i.run.outcome === "pr_open") return "PR open";
    return { queued: "Queued", running: "Factory is working on it", done: "Run finished", failed: "Run failed", canceled: "Canceled" }[i.run.state] || i.run.state;
  }
  return ISSUE_STATE[i.state] || i.state;
}

function renderInput(data) {
  const key = JSON.stringify([data, [...ISSUES.busy]]);
  if (key === ISSUES.shown) return;   // keeps the cursor while nothing changed
  ISSUES.shown = key;
  const root = $("view-input");
  const focus = document.activeElement?.dataset?.answer;
  const at = focus ? document.activeElement.selectionStart : 0;
  const ask = data.items.filter((i) => ["needs_input", "error"].includes(i.state));
  const rest = data.items.filter((i) => !ask.includes(i));
  root.innerHTML = `<div class="v-head"><h1>Needs input</h1>
      <span class="muted">${data.checked ? `GitHub checked ${esc(fmtWhen(data.checked))}` : "GitHub not checked yet"}</span>
      <button class="btn issue-check" type="button" data-issue-check>Check now</button></div>
    ${data.error ? `<div class="notice">${esc(data.error)}</div>` : ""}
    ${ask.map((i) => {
      const n = Number(i.number), dis = ISSUES.busy.has(n) ? " disabled" : "";
      const buttons = i.state === "error"
        ? `<button class="btn btn-primary" type="button" data-issue="${n}" data-act="retry"${dis}>Try again</button>`
        : `<button class="btn btn-primary" type="button" data-issue="${n}" data-act="answer"${dis}>Send answer</button>`;
      return `<div class="card issue-card"><div class="card-head"><span>${issueLink(i)} ${esc(i.title)}</span><span class="muted">by ${esc(i.author)}</span></div>
        ${i.state === "error" ? `<p class="desc">${esc(i.note)}</p>` : `${i.summary ? `<p class="desc">${esc(i.summary)}</p>` : ""}
          <ul class="issue-q">${i.questions.map((q) => `<li>${esc(q)}</li>`).join("")}</ul>
          <textarea rows="3" maxlength="2000" data-answer="${n}" aria-label="Answer for issue ${n}" placeholder="Your answer">${esc(ISSUES.drafts[n] || "")}</textarea>`}
        <div class="issue-actions"><button class="btn" type="button" data-issue="${n}" data-act="dismiss"${dis}>Dismiss</button>${buttons}</div></div>`;
    }).join("") || '<div class="v-empty">Nothing needs your input.</div>'}
    ${rest.length ? `<div class="card issue-card"><div class="card-head"><span>Other issues</span></div><table class="tbl"><tbody>${rest.map((i) =>
      `<tr><td>${issueLink(i)}</td><td>${esc(i.title)}</td><td>${esc(issueStatus(i))}${i.run?.note ? ` <span class="muted">${esc(i.run.note)}</span>` : ""}</td>
       <td>${i.state === "dismissed" ? `<button class="link" type="button" data-issue="${Number(i.number)}" data-act="retry">Bring back</button>` : ""}</td></tr>`).join("")}</tbody></table></div>` : ""}`;
  if (focus) {
    const box = root.querySelector(`[data-answer="${Number(focus)}"]`);
    if (box) { box.focus(); box.setSelectionRange(at, at); }
  }
}

async function issueAction(n, act) {
  if (ISSUES.busy.has(n)) return;
  ISSUES.busy.add(n);
  renderIssues();
  try {
    await api(`/api/issues/${n}/${act}`, act === "answer" ? { text: ISSUES.drafts[n] || "" } : {});
    if (act === "answer") delete ISSUES.drafts[n];
    toast({ approve: `Writing a spec for issue #${n}. The run starts after that.`, dismiss: `Issue #${n} dismissed.`,
      answer: "Answer sent. The issue will be read again.", retry: `Issue #${n} will be read again.` }[act]);
  } catch (err) { toast(err.message, true); }
  ISSUES.busy.delete(n);
  poll();
}

document.addEventListener("input", (e) => {
  if (e.target.dataset?.answer) ISSUES.drafts[Number(e.target.dataset.answer)] = e.target.value;
});
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-issue]");
  if (b) { issueAction(Number(b.dataset.issue), b.dataset.act); return; }
  if (e.target.closest("[data-issue-check]")) {
    try { await api("/api/issues/check", {}); toast("Checking GitHub."); } catch (err) { toast(err.message, true); }
  }
});
