"use strict";

const STAGES = [
  { id: "spec", label: "Spec", icon: '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/><path d="M9 13h6M9 17h4"/>' },
  { id: "implement", label: "Implement", icon: '<path d="m8 8-4 4 4 4"/><path d="m16 8 4 4-4 4"/><path d="m13.5 5-3 14"/>' },
  { id: "checks", label: "Checks", icon: '<path d="M12 3 5 6v5c0 4.5 3 8 7 10 4-2 7-5.5 7-10V6z"/><path d="m9 12 2 2 4-4"/>' },
  { id: "review", label: "Review", icon: '<path d="M5 5h14a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1h-8l-4 4v-4H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1z"/>' },
  { id: "pr", label: "Pull request", icon: '<circle cx="6" cy="6" r="2"/><circle cx="6" cy="18" r="2"/><circle cx="18" cy="18" r="2"/><path d="M6 8v8"/><path d="M18 16v-6a3 3 0 0 0-3-3h-2"/><path d="m15 4-2 3 2 3"/>' },
  { id: "ci", label: "CI", icon: '<path d="M3 12h4l3-8 4 16 3-8h4"/>' },
  { id: "merge", label: "Merge", icon: '<circle cx="6" cy="6" r="2"/><circle cx="6" cy="18" r="2"/><circle cx="18" cy="14" r="2"/><path d="M6 8v8"/><path d="M6 8c0 4 4 6 10 6"/>' },
];

const OUTCOMES = {
  merged: ["Merged", "ok"], pr_open: ["PR open", "run"], pushed: ["Pushed", "run"], local: ["Local only", "idle"],
  failed: ["Failed", "fail"], error: ["Error", "fail"], stopped: ["Stopped", "warn"], blocked: ["Blocked", "warn"],
  paused: ["Paused", "warn"], no_op: ["Nothing to do", "idle"], done: ["Done", "idle"],
  running: ["Running", "run"], interrupted: ["Interrupted", "warn"],
};
const STAGE_WORD = { pending: "Waiting", running: "Running", ok: "Done", fail: "Failed", skipped: "Skipped" };
const DOT = { pending: "", running: "run", ok: "ok", fail: "fail", skipped: "" };

const ui = { data: null, sig: "", selectedRun: null, selectedStage: null, tab: "activity", skew: 0 };

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v == null) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false) el.append(kid.nodeType ? kid : document.createTextNode(kid));
  return el;
}
function svg(inner, cls) {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("aria-hidden", "true");
  if (cls) s.setAttribute("class", cls);
  s.innerHTML = inner;
  return s;
}
const now = () => Date.now() / 1000 + ui.skew;
function fmtDur(sec) {
  sec = Math.max(0, Math.round(sec));
  if (sec < 60) return sec + "s";
  const m = Math.floor(sec / 60), s = sec % 60;
  if (m < 60) return m + "m " + String(s).padStart(2, "0") + "s";
  return Math.floor(m / 60) + "h " + String(m % 60).padStart(2, "0") + "m";
}
function fmtAgo(t) {
  const d = now() - t;
  if (d < 45) return "just now";
  if (d < 3600) return Math.round(d / 60) + "m ago";
  if (d < 86400) return Math.round(d / 3600) + "h ago";
  return new Date(t * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}
const fmtTime = (t) => new Date(t * 1000).toLocaleTimeString([], { hour12: false });
const fmtNum = (n) => (n >= 10000 ? (n / 1000).toFixed(1).replace(/\.0$/, "") + "k" : n.toLocaleString("en-US"));
const runDuration = (r) => (r.ended || now()) - r.started;
const outcomeOf = (r) => OUTCOMES[r.status] || [r.status, "idle"];
const runTitle = (r) => (r.spec ? String(r.spec.number).padStart(4, "0") + " · " + r.spec.title : "Starting…");

function liveText(el, base, since) {
  el.dataset.base = base; el.dataset.since = since;
  el.textContent = fmtDur(base + (now() - since));
  return el;
}
function tick() {
  for (const el of document.querySelectorAll("[data-since]")) {
    el.textContent = fmtDur(Number(el.dataset.base) + (now() - Number(el.dataset.since)));
  }
}

/* ------------------------------------------------------------------ top bar */
function renderTop() {
  const f = ui.data.factory, runs = ui.data.runs;
  const live = runs.find((r) => r.status === "running");
  document.getElementById("repo").textContent = f.repo;
  const chip = document.getElementById("model-chip");
  const model = (live && live.model) || (runs[0] && runs[0].model) || f.model;
  chip.textContent = model; chip.hidden = !model;
  const pill = document.getElementById("factory-status");
  pill.replaceChildren();
  let text, cls;
  if (f.paused) [text, cls] = ["Paused", "warn"];
  else if (live) {
    const active = STAGES.find((s) => live.stages[s.id].status === "running");
    [text, cls] = [active ? "Running · " + active.label : "Running", "run"];
  } else [text, cls] = ["Idle", ""];
  pill.append(h("span", { class: "dot " + cls }), text);
  const btn = document.getElementById("pause-btn");
  btn.textContent = f.paused ? "Resume" : "Pause";
  btn.onclick = async () => {
    btn.disabled = true;
    try { await fetch("/api/pause", { method: "POST", body: JSON.stringify({ paused: !f.paused }) }); } finally { btn.disabled = false; }
    poll();
  };
  document.getElementById("banner").hidden = !f.paused;
}

/* ------------------------------------------------------------------ run list */
function renderRail() {
  const list = document.getElementById("run-list"), runs = ui.data.runs;
  document.getElementById("run-count").textContent = runs.length || "";
  list.replaceChildren(...runs.map((r) => {
    const [label, cls] = outcomeOf(r);
    const sub = h("div", { class: "run-sub" }, h("span", { class: "dot " + cls }),
      h("span", { class: "sub-text" }, label + " · " + fmtAgo(r.started) + " · "),
    );
    const dur = h("span", { class: "sub-text" });
    if (r.status === "running") liveText(dur, 0, r.started); else dur.textContent = fmtDur(runDuration(r));
    sub.lastChild.append(dur);
    const sel = (ui.selectedRun || runs[0].id) === r.id;
    return h("li", {}, h("button", {
      class: "run-item", type: "button", "aria-current": sel ? "true" : "false",
      onclick: () => { ui.selectedRun = r.id; ui.selectedStage = null; render(); },
    }, h("div", { class: "run-title" }, runTitle(r)), sub));
  }));
}

/* ------------------------------------------------------------------ run view */
function currentRun() {
  const runs = ui.data.runs;
  return runs.find((r) => r.id === ui.selectedRun) || runs[0];
}

function renderMain() {
  const main = document.getElementById("main");
  const keep = main.scrollTop;
  const run = currentRun();
  if (!run) {
    main.replaceChildren(h("div", { class: "welcome" }, h("h1", {}, "No runs yet"),
      h("p", {}, "Start the factory with ", h("code", {}, "python -m factory.run --once"),
        " and each run will appear here as it happens."),
      h("p", {}, "To preview this dashboard with sample data, start it with ", h("code", {}, "python -m factory.ui --demo"), ".")));
    return;
  }
  main.replaceChildren(runHeader(run), metrics(run), canvas(run), detail(run));
  main.scrollTop = keep;
  drawLoop(run);
}

function runHeader(run) {
  const [label, cls] = outcomeOf(run);
  const meta = h("div", { class: "run-meta" });
  const add = (k, v) => v && meta.append(h("span", {}, h("span", { class: "k" }, k), v));
  if (run.branch) add("Branch", h("span", { class: "mono" }, run.branch));
  if (run.pr) add("Pull request", /^https?:/.test(run.pr) ? h("a", { href: run.pr, target: "_blank", rel: "noopener" }, run.pr.replace(/^https?:\/\/github\.com\//, "")) : run.pr);
  add("Started", new Date(run.started * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }));
  return h("div", { class: "run-head" },
    h("div", {}, h("h1", {}, runTitle(run)), meta),
    h("span", { class: "badge " + cls }, h("span", { class: "dot " + cls }), label));
}

function metrics(run) {
  const b = run.budget || { calls: 0, max_calls: ui.data.factory.max_calls, tokens: 0, max_tokens: ui.data.factory.max_tokens };
  const dur = h("span");
  if (run.status === "running") liveText(dur, 0, run.started); else dur.textContent = fmtDur(runDuration(run));
  const cell = (label, value, extra) => h("div", { class: "metric" }, h("div", { class: "label" }, label), h("div", { class: "value" }, value), extra);
  const bar = (v, max) => h("div", { class: "bar" }, h("i", { style: "width:" + Math.min(100, (v / max) * 100) + "%" }));
  return h("section", { class: "metrics", "aria-label": "Run metrics" },
    cell("Duration", dur),
    cell("Model calls", [String(b.calls), h("small", {}, "/ " + b.max_calls)], bar(b.calls, b.max_calls)),
    cell("Tokens", [fmtNum(b.tokens), h("small", {}, "/ " + fmtNum(b.max_tokens))], bar(b.tokens, b.max_tokens)),
    cell("Gate runs", String(run.stages.checks.runs)),
    cell("Revisions", String(run.revisions)));
}

function nodeEl(run, def) {
  const st = run.stages[def.id];
  const el = h("button", {
    class: "node " + st.status + (ui.selectedStage === def.id ? " selected" : ""), type: "button", "data-stage": def.id,
    "aria-pressed": ui.selectedStage === def.id ? "true" : "false",
    onclick: () => { ui.selectedStage = ui.selectedStage === def.id ? null : def.id; render(); },
  }, h("span", { class: "port in" }), h("span", { class: "port out" }),
    h("div", { class: "node-head" }, svg(def.icon), def.label));
  const status = h("div", { class: "node-status" }, h("span", { class: "dot " + DOT[st.status] }), STAGE_WORD[st.status] || st.status);
  el.append(status);
  const time = h("span");
  if (st.status === "running" && st.live_since) liveText(time, st.elapsed, st.live_since);
  else if (st.elapsed >= 1 && st.status !== "pending") time.textContent = fmtDur(st.elapsed);
  if (time.textContent || st.runs > 1) {
    el.append(h("div", { class: "node-time" }, time,
      st.runs > 1 ? h("span", { class: "node-tag", title: st.runs + " passes" }, "×" + st.runs) : null));
  }
  const detail = st.detail && st.status !== "pending" ? st.detail : "";
  el.append(h("div", { class: "node-detail", title: detail }, detail));
  return el;
}

function canvas(run) {
  const flow = h("div", { class: "flow", id: "flow" });
  STAGES.forEach((def, i) => {
    if (i) {
      const prev = run.stages[STAGES[i - 1].id], cur = run.stages[def.id];
      const state = cur.status === "running" ? "active" : prev.status === "ok" && cur.status !== "pending" && cur.status !== "skipped" ? "done"
        : prev.status === "fail" ? "bad" : "";
      flow.append(h("span", { class: "edge " + state }));
    }
    flow.append(nodeEl(run, def));
  });
  const ns = "http://www.w3.org/2000/svg";
  const loop = document.createElementNS(ns, "svg");
  loop.setAttribute("class", "loop"); loop.id = "loop";
  flow.append(loop);
  return h("section", { class: "canvas", "aria-label": "Pipeline" }, flow);
}

function drawLoop(run) {
  const flow = document.getElementById("flow"), loop = document.getElementById("loop");
  if (!flow || !loop) return;
  const a = flow.querySelector('[data-stage="review"]'), b = flow.querySelector('[data-stage="implement"]');
  const fr = flow.getBoundingClientRect(), ar = a.getBoundingClientRect(), br = b.getBoundingClientRect();
  const x1 = ar.left + ar.width / 2 - fr.left, x2 = br.left + br.width / 2 - fr.left, y = ar.bottom - fr.top;
  const on = run.revisions > 0 || (run.stages.review.status === "fail" && run.stages.implement.runs > 1);
  const d = 30, mid = (x1 + x2) / 2;
  loop.setAttribute("width", fr.width); loop.setAttribute("height", fr.height);
  const cls = on ? "on" : "";
  loop.innerHTML = `<path class="${cls}" d="M ${x1} ${y} C ${x1} ${y + d}, ${x2} ${y + d}, ${x2} ${y + 3}"/>` +
    `<polygon class="${cls}" points="${x2 - 4},${y + 9} ${x2 + 4},${y + 9} ${x2},${y + 2}"/>` +
    `<text class="${cls}" x="${mid}" y="${y + d + 14}">${on ? (run.revisions || 1) + (run.revisions === 1 ? " revision" : " revisions") : "changes requested"}</text>`;
}

/* ------------------------------------------------------------------ detail */
function detail(run) {
  const tabs = h("div", { class: "tabs", role: "tablist" });
  for (const [id, label] of [["activity", "Activity"], ["reviews", "Reviews" + (run.reviews.length ? " (" + run.reviews.length + ")" : "")]]) {
    tabs.append(h("button", { class: "tab", role: "tab", type: "button", "aria-selected": ui.tab === id ? "true" : "false",
      onclick: () => { ui.tab = id; render(); } }, label));
  }
  if (ui.selectedStage && ui.tab === "activity") {
    const def = STAGES.find((s) => s.id === ui.selectedStage);
    tabs.append(h("span", { class: "filter" }, "Filtered to " + def.label,
      h("button", { type: "button", "aria-label": "Clear filter", onclick: () => { ui.selectedStage = null; render(); } }, "Clear")));
  }
  return h("section", { class: "detail" }, tabs, ui.tab === "reviews" ? reviews(run) : activity(run));
}

function activity(run) {
  const lines = run.log.filter((l) => !ui.selectedStage || l.stage === ui.selectedStage);
  const box = h("div", { class: "log", id: "log", role: "log" });
  if (!lines.length) box.append(h("div", { class: "empty" }, ui.selectedStage ? "Nothing logged for this stage." : "Waiting for the first log line…"));
  for (const l of lines) {
    box.append(h("div", { class: "log-line " + l.level },
      h("span", { class: "t" }, fmtTime(l.t)), h("span", { class: "s" }, l.stage ? (STAGES.find((s) => s.id === l.stage) || {}).label : ""),
      h("span", { class: "m" }, l.msg)));
  }
  const prev = document.getElementById("log");
  const stick = !prev || prev.scrollHeight - prev.scrollTop - prev.clientHeight < 24;
  const top = prev ? prev.scrollTop : 0;
  queueMicrotask(() => { box.scrollTop = stick ? box.scrollHeight : top; });
  return box;
}

function reviews(run) {
  if (!run.reviews.length) return h("div", { class: "empty" }, "No review yet.");
  return h("div", { class: "reviews" }, run.reviews.map((rv, i) => {
    const ok = rv.verdict === "approve";
    return h("article", { class: "review" },
      h("div", { class: "review-head" }, h("span", { class: "badge " + (ok ? "ok" : "warn") }, h("span", { class: "dot " + (ok ? "ok" : "warn") }),
        ok ? "Approved" : "Changes requested"), "Review " + (i + 1) + (rv.model ? " · " + rv.model : "") + " · " + fmtTime(rv.t)),
      h("p", {}, rv.summary || ""),
      rv.comments.length ? h("ul", {}, rv.comments.map((c) => h("li", {}, c))) : null);
  }));
}

/* ------------------------------------------------------------------ loop */
function render() {
  if (!ui.data) return;
  renderTop(); renderRail(); renderMain();
}

async function poll() {
  try {
    const res = await fetch("/api/state", { cache: "no-store" });
    const data = await res.json();
    ui.skew = data.now - Date.now() / 1000;
    const sig = JSON.stringify({ ...data, now: 0 });
    ui.data = data;
    if (sig !== ui.sig) { ui.sig = sig; render(); }
  } catch (e) { /* server restarting; keep the last view */ }
}

window.addEventListener("resize", () => { const r = ui.data && currentRun(); if (r) drawLoop(r); });
poll();
setInterval(poll, 1500);
setInterval(tick, 1000);
