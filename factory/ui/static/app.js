"use strict";

/* ------------------------------------------------------------------ pipeline */

const ICONS = {
  spec: '<path d="M4 2.5h5.5L12 5v8.5H4z"/><path d="M9.5 2.5V5H12M6 8h4M6 10.5h4"/>',
  implement: '<path d="M5.5 4.5L2 8l3.5 3.5M10.5 4.5L14 8l-3.5 3.5"/>',
  checks: '<path d="M8 1.8l5 2v4c0 3-2.2 5.2-5 6.4-2.8-1.2-5-3.4-5-6.4v-4z"/><path d="M5.6 8.2l1.7 1.7 3.2-3.4"/>',
  verify: '<rect x="1.8" y="2.8" width="12.4" height="10.4" rx="1.8"/><path d="M4.5 6.5l2 1.5-2 1.5M8 10h3.5"/>',
  review: '<path d="M1.5 8s2.4-4.5 6.5-4.5S14.5 8 14.5 8 12.1 12.5 8 12.5 1.5 8 1.5 8z"/><circle cx="8" cy="8" r="2"/>',
  pr: '<circle cx="4" cy="3.5" r="1.5"/><circle cx="4" cy="12.5" r="1.5"/><circle cx="12" cy="12.5" r="1.5"/><path d="M4 5v6M12 11V6.5c0-1.1-.9-2-2-2H7.5M9 3l-1.5 1.5L9 6"/>',
  ci: '<circle cx="8" cy="8" r="6"/><path d="M6.6 5.6l3.6 2.4-3.6 2.4z"/>',
  merge: '<circle cx="4" cy="3.5" r="1.5"/><circle cx="4" cy="12.5" r="1.5"/><circle cx="12" cy="8" r="1.5"/><path d="M4 5v6M4 5c0 2.5 2 3 6.5 3"/>',
};

const NODES = [
  { id: "spec", name: "Spec", kind: "Agent" },
  { id: "implement", name: "Implement", kind: "LLM agent" },
  { id: "checks", name: "Quality gate", kind: "ruff · pytest" },
  { id: "verify", name: "Verify", kind: "Scenarios" },
  { id: "review", name: "Review", kind: "LLM agent" },
  { id: "pr", name: "Pull request", kind: "GitHub" },
  { id: "ci", name: "CI", kind: "GitHub Actions" },
  { id: "merge", name: "Merge", kind: "GitHub" },
];

const NODE_W = 184, NODE_H = 98, GAP = 44, X0 = 28, Y0 = 112, ROW_GAP = 100;
// Two rows: build (spec .. review) and ship (pr .. merge), ship indented under build.
const GRID = { spec: [0, 0], implement: [1, 0], checks: [2, 0], verify: [3, 0], review: [4, 0],
  pr: [2, 1], ci: [3, 1], merge: [4, 1] };
const posOf = (id) => ({ x: X0 + GRID[id][0] * (NODE_W + GAP), y: Y0 + GRID[id][1] * (NODE_H + ROW_GAP) });
const PORTS = { spec: ["out"], implement: ["in", "out"], checks: ["in", "out"], verify: ["in", "out"], review: ["in", "down"],
  pr: ["up", "out"], ci: ["in", "out"], merge: ["in"] };
const WORLD_W = X0 * 2 + 5 * NODE_W + 4 * GAP;
const WORLD_H = Y0 + 2 * NODE_H + ROW_GAP + 36;

/* ------------------------------------------------------------------ state */

const S = {
  state: null,
  runId: null,          // selected run
  followLatest: true,   // keep selecting the newest run until the user picks one
  events: [],
  eventsFor: null,
  node: null,           // selected node
  nodePinned: false,    // user clicked a node
  view: { x: 0, y: 0, k: 1, user: false },
  logCount: 0,
};

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const icon = (id) => `<svg viewBox="0 0 16 16" aria-hidden="true">${ICONS[id]}</svg>`;

/* ------------------------------------------------------------------ formatting */

function fmtDur(sec) {
  if (sec == null || !isFinite(sec)) return "";
  sec = Math.max(0, Math.round(sec));
  if (sec < 60) return `${sec}s`;
  if (sec < 3600) return `${Math.floor(sec / 60)}m ${String(sec % 60).padStart(2, "0")}s`;
  return `${Math.floor(sec / 3600)}h ${Math.floor((sec % 3600) / 60)}m`;
}
function fmtNum(n) {
  if (n == null) return "0";
  if (n >= 1e6) return (n / 1e6).toFixed(1).replace(/\.0$/, "") + "M";
  if (n >= 1e3) return (n / 1e3).toFixed(1).replace(/\.0$/, "") + "k";
  return String(n);
}
function fmtWhen(ts) {
  if (!ts) return "";
  const d = new Date(ts * 1000), now = new Date();
  const time = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const day = new Date(now); day.setHours(0, 0, 0, 0);
  if (d >= day) return `Today ${time}`;
  if (d >= new Date(day - 864e5)) return `Yesterday ${time}`;
  return `${d.toLocaleDateString([], { month: "short", day: "numeric" })} ${time}`;
}
const clock = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour12: false });
const prNumber = (url) => (String(url || "").match(/\/pull\/(\d+)/) || [])[1];
const specLabel = (spec) => (spec ? `${String(spec.number).padStart(4, "0")} · ${spec.title}` : null);
const now = () => Date.now() / 1000;

/* ------------------------------------------------------------------ derive run model */

function derive(events, summary) {
  const nodes = {};
  NODES.forEach((n) => (nodes[n.id] = { status: "pending", events: [], llm: null, start: null, end: null }));
  const run = { start: null, end: null, status: summary?.status || "running", model: null, branch: null,
    budget: { calls: 0, tokens: 0, max_calls: 0, max_tokens: 0 }, changes: [], logs: [], endMsg: "",
    retries: 0, changeRounds: 0 };

  for (const e of events) {
    switch (e.type) {
      case "run_start":
        run.start = e.ts;
        run.budget.max_calls = e.budget?.max_calls ?? 0;
        run.budget.max_tokens = e.budget?.max_tokens ?? 0;
        run.autoMerge = e.auto_merge;
        break;
      case "model": run.model = e.model; break;
      case "branch": run.branch = e.branch; break;
      case "budget": Object.assign(run.budget, e); break;
      case "changes": run.changes = e.files || []; break;
      case "log": run.logs.push(e); break;
      case "llm": {
        const n = nodes[e.node];
        if (n) { n.llm = e; const last = n.events[n.events.length - 1]; if (last) last.llm = e; }
        break;
      }
      case "stage": {
        const n = nodes[e.node];
        if (!n) break;
        if ((e.node === "checks" || (e.node === "verify" && !e.final)) && e.status === "fail") run.retries++;
        if (e.node === "review" && e.status === "warn") run.changeRounds++;
        if (e.status === "running" || !n.events.length || n.events[n.events.length - 1].status !== "running") {
          n.events.push({ ...e, started: e.ts });
        } else {
          const last = n.events[n.events.length - 1];
          n.events[n.events.length - 1] = { ...last, ...e, started: last.started, llm: last.llm };
        }
        n.status = e.status;
        if (n.start == null) n.start = e.ts;
        n.end = e.status === "running" ? null : e.ts;
        break;
      }
      case "run_end":
        run.end = e.ts; run.status = e.status; run.endMsg = e.msg || "";
        break;
    }
  }
  // A run that ended (or died) can't have nodes still running.
  if (run.status !== "running") {
    for (const n of Object.values(nodes)) {
      if (n.status === "running") n.status = run.status === "ok" ? "ok" : "stopped";
    }
  }
  // A failed gate counts as a retry once the implementer has started its next attempt.
  const lastFailUnretried = (nodes.checks.status === "fail" || nodes.verify.status === "fail") && nodes.implement.status !== "running";
  run.retryUsed = Math.max(0, run.retries - (lastFailUnretried ? 1 : 0));
  return { nodes, run };
}

/* ------------------------------------------------------------------ node text */

function llmLine(n) {
  const l = n.llm;
  if (!l || l.done) return null;
  const think = l.thinking ? ` · ${fmtNum(l.thinking)} thinking` : "";
  return `${fmtNum(l.tokens)} tokens · ${l.rate} tok/s${think}`;
}

function nodeLines(id, n, run) {
  const last = n.events[n.events.length - 1] || {};
  const st = n.status;
  if (st === "pending") return [{ t: "Waiting" }];
  const took = n.end && last.started ? fmtDur(n.end - last.started) : "";
  const attempt = last.attempt ? `Attempt ${last.attempt} of ${last.max_attempts}` : "";
  const round = last.round ? ` · round ${last.round}` : "";
  switch (id) {
    case "spec":
      if (st === "running") return [{ t: "Choosing the next spec…" }, { t: llmLine(n) || "" }];
      return [{ t: specLabel(last) || "Spec", strong: true }, { t: last.drafted ? "Drafted by the agent" : "From the spec queue" }];
    case "implement":
      if (st === "running") return [{ t: attempt + round, strong: true }, { t: llmLine(n) || "Waiting for the model…" }];
      if (st === "fail") return [{ t: last.error || "Attempt failed", strong: true }, { t: attempt }];
      if (st === "stopped") return [{ t: "Stopped", strong: true }, { t: attempt }];
      return [{ t: plural((last.files || []).length, "file") + " written", strong: true }, { t: [attempt + round, took].filter(Boolean).join(" · ") }];
    case "checks":
      if (st === "running") return [{ t: "Running ruff and pytest…", strong: true }, { t: attempt }];
      if (st === "fail") return [{ t: "Checks failed", strong: true }, { t: gateSummary(last.output).headline }];
      if (st === "stopped") return [{ t: "Stopped", strong: true }, { t: attempt }];
      return [{ t: summaryLine(last.output) || "All checks passed", strong: true }, { t: attempt }];
    case "verify": {
      const sc = last.scenarios || [];
      const passed = sc.filter((s) => s.ok).length;
      if (st === "running") return [{ t: `Running ${plural(last.count || 0, "scenario")}…`, strong: true }, { t: last.final ? "Final code, with screenshots" : attempt }];
      if (st === "skipped") return [{ t: "No scenarios", strong: true }, { t: "The spec has none" }];
      if (st === "fail") return [{ t: `${sc.length - passed} of ${sc.length} failed`, strong: true }, { t: last.final ? "Final code" : attempt }];
      if (st === "stopped") return [{ t: "Stopped", strong: true }, { t: attempt }];
      return [{ t: `${passed}/${sc.length} scenarios passed`, strong: true }, { t: (last.screenshots || []).length ? plural(last.screenshots.length, "screenshot") : (last.final ? "Final code" : attempt) }];
    }
    case "review":
      if (st === "running") return [{ t: last.round ? `Round ${last.round}` : "Reading the diff", strong: true }, { t: llmLine(n) || "Waiting for the model…" }];
      if (st === "ok") return [{ t: "Approved", strong: true }, { t: [last.round ? `Round ${last.round}` : "", took].filter(Boolean).join(" · ") || " " }];
      if (st === "warn") return [{ t: "Changes requested", strong: true }, { t: `${(last.comments || []).length} comments${last.round ? ` · round ${last.round}` : ""}` }];
      return [{ t: "Stopped", strong: true }];
    case "pr":
      if (st === "running") return [{ t: "Pushing branch…", strong: true }, { t: last.branch || "" }];
      if (st === "ok") return [{ t: `#${prNumber(last.url)} opened`, strong: true }, { t: last.branch || "" }];
      if (st === "warn") return [{ t: "Open the PR by hand", strong: true }, { t: last.branch || "" }];
      return [{ t: "Skipped", strong: true }, { t: last.reason || "" }];
    case "ci":
      if (st === "running") return [{ t: "Waiting for checks…", strong: true }, { t: fmtDur(now() - last.started) }];
      if (st === "ok") return [{ t: "All checks passed", strong: true }, { t: took }];
      if (st === "fail") return [{ t: `CI ${last.result || "failed"}`, strong: true }, { t: took }];
      return [{ t: "Skipped", strong: true }, { t: last.reason || "" }];
    case "merge":
      if (st === "running") return [{ t: "Merging…", strong: true }];
      if (st === "ok") return [{ t: "Squash-merged", strong: true }, { t: "Branch deleted" }];
      if (st === "fail") return [{ t: "Merge failed", strong: true }, { t: last.error || "" }];
      return [{ t: "Not merged", strong: true }, { t: last.reason || "" }];
  }
  return [];
}

const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

// Pull the useful lines out of a failing gate: which command failed, ruff's rule hits and
// pytest's FAILED/ERROR lines, and a one-line headline such as "5 failed, 6 passed".
function gateSummary(text) {
  const lines = String(text || "").split("\n");
  const cmd = (lines.find((l) => l.startsWith("$ ")) || "").slice(2).replace(/^python -m /, "");
  const hits = lines.filter((l) => /^(FAILED|ERROR) /.test(l) || /^[A-Z]{1,3}\d{3,4} /.test(l)).slice(0, 12);
  const tally = [...lines].reverse().find((l) => /\d+ (failed|passed|error)/.test(l) || /^Found \d+ error/.test(l));
  const headline = (tally || hits[0] || cmd || "").replace(/^=+\s*|\s*=+$/g, "");
  return { cmd, hits, headline };
}
function summaryLine(text) {
  const lines = String(text || "").split("\n").filter((l) => l.trim() && !l.startsWith("$ "));
  return lines[lines.length - 1] || "";
}

const STATUS_ICON = {
  running: '<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="6" fill="none" stroke="#2c313b" stroke-width="2"/><path class="spinner" d="M8 2a6 6 0 0 1 6 6" fill="none" stroke="#5b8def" stroke-width="2" stroke-linecap="round"/></svg>',
  ok: '<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="7" fill="rgba(60,196,124,.14)"/><path d="M5 8.2l2 2 4-4.2" fill="none" stroke="#3cc47c" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  fail: '<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="7" fill="rgba(240,88,92,.14)"/><path d="M5.6 5.6l4.8 4.8M10.4 5.6l-4.8 4.8" stroke="#f0585c" stroke-width="1.7" stroke-linecap="round"/></svg>',
  warn: '<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="7" fill="rgba(227,163,63,.14)"/><path d="M8 4.6v4.2" stroke="#e3a33f" stroke-width="1.7" stroke-linecap="round"/><circle cx="8" cy="11.2" r="1" fill="#e3a33f"/></svg>',
  stopped: '<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="7" fill="rgba(227,163,63,.14)"/><rect x="5.5" y="5.5" width="5" height="5" rx="1" fill="#e3a33f"/></svg>',
  skipped: '<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="6.3" fill="none" stroke="#3a404b" stroke-width="1.4"/><path d="M5.5 8h5" stroke="#5d6470" stroke-width="1.5" stroke-linecap="round"/></svg>',
  pending: "",
};
const STATUS_TEXT = { running: "Running", ok: "Done", fail: "Failed", warn: "Needs changes", stopped: "Stopped", skipped: "Skipped", pending: "Waiting" };

/* ------------------------------------------------------------------ canvas */

function renderCanvas(model) {
  const { nodes, run } = model;
  const html = NODES.map((def) => {
    const n = nodes[def.id];
    const p = posOf(def.id);
    const lines = nodeLines(def.id, n, run);
    const sel = S.node === def.id ? " selected" : "";
    return `<div class="node ${n.status}${sel}" data-node="${def.id}" style="left:${p.x}px;top:${p.y}px">
      ${PORTS[def.id].map((k) => `<span class="port ${k}"></span>`).join("")}
      <div class="node-head">
        <div class="node-icon">${icon(def.id)}</div>
        <div><div class="node-name">${def.name}</div><div class="node-kind">${def.kind}</div></div>
        <div class="node-status" title="${STATUS_TEXT[n.status] || ""}">${STATUS_ICON[n.status] || ""}</div>
      </div>
      <div class="node-body">${lines.map((l) => `<div class="node-line${l.strong ? " strong" : ""}">${esc(l.t) || "&nbsp;"}</div>`).join("")}</div>
      <div class="node-progress"></div>
    </div>`;
  }).join("");
  $("nodes").innerHTML = html;
  renderEdges(nodes, run);
}

function edgeClass(from, to) {
  if (to.status === "running") return "active";
  if (to.status === "pending" || to.status === "skipped") return "pending";
  if (from.status === "pending") return "pending";
  return "done";
}

function renderEdges(nodes, run) {
  const parts = [`<text class="lane" x="${X0}" y="${Y0 - 14}">BUILD</text>`,
    `<text class="lane" x="${posOf("pr").x}" y="${posOf("pr").y - 14}">SHIP</text>`];
  const cls = (a, b) => edgeClass(nodes[a], nodes[b]);
  for (const [a, b] of [["spec", "implement"], ["implement", "checks"], ["checks", "verify"], ["verify", "review"], ["pr", "ci"], ["ci", "merge"]]) {
    const p = posOf(a), q = posOf(b);
    const y = p.y + NODE_H / 2;
    parts.push(`<path class="edge ${cls(a, b)}" d="M${p.x + NODE_W + 5},${y} L${q.x - 5},${y}"/>`);
  }
  // review -> pr: down out of review, left along the channel between the rows, down into pr.
  const r = posOf("review"), p = posOf("pr"), rad = 12;
  const x1 = r.x + NODE_W / 2, x2 = p.x + NODE_W / 2, y1 = r.y + NODE_H + 5, y2 = p.y - 5;
  const yc = (y1 + y2) / 2 + 8;
  parts.push(`<path class="edge ${cls("review", "pr")}" d="M${x1},${y1} L${x1},${yc - rad} Q${x1},${yc} ${x1 - rad},${yc}
    L${x2 + rad},${yc} Q${x2},${yc} ${x2},${yc + rad} L${x2},${y2}"/>`);
  // Feedback loops above the build row: failing checks and requested changes go back to the implementer.
  parts.push(loop("checks", "implement", 44, "Retry on failure", run.retryUsed));
  parts.push(loop("review", "implement", 88, "Changes requested", run.changeRounds));
  $("edges").setAttribute("width", WORLD_W);
  $("edges").setAttribute("height", WORLD_H);
  $("edges").innerHTML = parts.join("");
}

function loop(from, to, height, label, count) {
  const a = posOf(from), b = posOf(to);
  const x1 = a.x + NODE_W / 2 + (from === "checks" ? -16 : 0);
  const x2 = b.x + NODE_W / 2 + (from === "checks" ? 26 : -26);
  const y = a.y - 2, yt = y - height;
  const used = count > 0;
  const c = used ? " used" : "";
  const d = `M${x1},${y} C${x1},${yt} ${x2},${yt} ${x2},${y - 7}`;
  const arrow = `M${x2 - 4},${y - 12} L${x2},${y - 5} L${x2 + 4},${y - 12}`;
  const text = used ? `${label} · ${count}` : label;
  const w = text.length * 6.2 + 20, cx = (x1 + x2) / 2, cy = y - height * 0.75;
  return `<path class="edge loop${c}" d="${d}"/><path class="edge loop arrow${c}" d="${arrow}"/>
    <g class="edge-label${used ? " used" : " idle"}" transform="translate(${cx - w / 2},${cy - 10})">
      <rect width="${w}" height="20" rx="10"/><text x="${w / 2}" y="14" text-anchor="middle">${esc(text)}</text></g>`;
}

/* pan & zoom ------------------------------------------------------------ */

function applyView() {
  const v = S.view;
  $("world").style.transform = `translate(${v.x}px, ${v.y}px) scale(${v.k})`;
  $("world").style.width = `${WORLD_W}px`;
  $("world").style.height = `${WORLD_H}px`;
  $("zoom-level").textContent = `${Math.round(v.k * 100)}%`;
}

function fitView() {
  const c = $("canvas").getBoundingClientRect();
  const k = Math.max(0.35, Math.min(1.1, (c.width - 48) / WORLD_W, (c.height - 40) / WORLD_H));
  S.view = { k, x: (c.width - WORLD_W * k) / 2, y: Math.max(16, (c.height - WORLD_H * k) / 2), user: false };
  applyView();
}

function zoomAt(factor, cx, cy) {
  const v = S.view;
  const k = Math.min(2, Math.max(0.3, v.k * factor));
  v.x = cx - ((cx - v.x) * k) / v.k;
  v.y = cy - ((cy - v.y) * k) / v.k;
  v.k = k; v.user = true;
  applyView();
}

function setupCanvas() {
  const canvas = $("canvas");
  let drag = null;
  canvas.addEventListener("mousedown", (e) => {
    if (e.button !== 0 || e.target.closest(".node, .canvas-tools, .empty-card")) return;
    drag = { x: e.clientX, y: e.clientY, vx: S.view.x, vy: S.view.y };
    canvas.classList.add("panning");
  });
  window.addEventListener("mousemove", (e) => {
    if (!drag) return;
    S.view.x = drag.vx + e.clientX - drag.x;
    S.view.y = drag.vy + e.clientY - drag.y;
    S.view.user = true;
    applyView();
  });
  window.addEventListener("mouseup", () => { drag = null; canvas.classList.remove("panning"); });
  canvas.addEventListener("wheel", (e) => {
    e.preventDefault();
    const r = canvas.getBoundingClientRect();
    if (e.ctrlKey || e.metaKey) {
      zoomAt(Math.exp(-e.deltaY * 0.01), e.clientX - r.left, e.clientY - r.top);
    } else {
      S.view.x -= e.deltaX; S.view.y -= e.deltaY; S.view.user = true; applyView();
    }
  }, { passive: false });
  const center = () => { const r = canvas.getBoundingClientRect(); return [r.width / 2, r.height / 2]; };
  $("zoom-in").onclick = () => zoomAt(1.2, ...center());
  $("zoom-out").onclick = () => zoomAt(1 / 1.2, ...center());
  $("zoom-fit").onclick = fitView;
  window.addEventListener("resize", () => { if (!S.view.user) fitView(); });
  $("nodes").addEventListener("click", (e) => {
    const el = e.target.closest(".node");
    if (!el) return;
    S.node = el.dataset.node; S.nodePinned = true;
    render();
  });
}

/* ------------------------------------------------------------------ header, sidebar, log */

function outcome(r) {
  if (r.status === "running") return { text: "Running", cls: "" };
  if (r.status === "fail") return { text: "Failed", cls: "outcome-fail" };
  if (r.status === "stopped") return { text: "Stopped", cls: "outcome-warn" };
  if (r.status === "interrupted") return { text: "Interrupted", cls: "outcome-warn" };
  if (r.status === "noop") return { text: "Nothing to do", cls: "" };
  if (r.merged) return { text: "Merged", cls: "outcome-ok" };
  if (r.pr) return { text: `PR #${prNumber(r.pr)}`, cls: r.verdict === "approve" ? "outcome-ok" : "outcome-warn" };
  return { text: r.verdict === "approve" ? "Approved" : "Done", cls: "outcome-ok" };
}

function dotClass(status) {
  return { running: "running", ok: "ok", fail: "fail", stopped: "stopped", interrupted: "interrupted", noop: "noop" }[status] || "";
}

const SPEC_STATUS = { todo: "To do", done: "Done", rejected: "Rejected" };

function renderSidebar() {
  const st = S.state;
  $("run-count").textContent = st.runs.length || "";
  $("run-list").innerHTML = st.runs.map((r) => {
    const o = outcome(r);
    const dur = r.started ? fmtDur((r.ended || now()) - r.started) : "";
    const title = specLabel(r.spec) || (r.status === "noop" ? "No spec to run" : `Run ${r.n}`);
    return `<li class="run-item${r.id === S.runId ? " selected" : ""}" data-run="${esc(r.id)}">
      <span class="dot ${dotClass(r.status)}"></span>
      <span class="run-title">${esc(title)}</span>
      <span class="run-outcome ${o.cls}">${esc(o.text)}</span>
      <span class="run-meta">Run ${r.n} · ${esc(fmtWhen(r.started))}${dur ? " · " + dur : ""}</span>
    </li>`;
  }).join("") || `<li class="insp-empty" style="padding:16px 8px;text-align:left">Runs appear here.</li>`;

  const nextTodo = st.specs.find((s) => s.status === "todo");
  $("spec-count").textContent = `${st.specs.filter((s) => s.status === "todo").length} to do`;
  const specHtml = (typeof queueHtml === "function" ? queueHtml(st.queue || []) : "") + st.specs.map((s) => {
    const next = s === nextTodo ? '<span class="tag next">Next</span>' : "";
    const opts = Object.entries(SPEC_STATUS).map(([v, t]) => `<option value="${v}"${v === s.status ? " selected" : ""}>${t}</option>`).join("");
    const unknown = SPEC_STATUS[s.status] ? "" : `<option value="" selected disabled>${esc(s.status || "No status")}</option>`;
    return `<li class="spec-item ${esc(s.status)}"><span class="num mono">${String(s.number).padStart(4, "0")}</span><span class="title" title="${esc(s.title)}">${esc(s.title)}</span><span class="spec-end">${next}<select class="spec-status ${esc(s.status)}" data-spec-status="${esc(s.file)}" aria-label="Status of spec ${Number(s.number)}">${unknown}${opts}</select></span></li>`;
  }).join("");
  // Redraw only on a change, and never under an open dropdown.
  const list = $("spec-list");
  if (specHtml !== S.specHtml && !document.activeElement?.matches?.("select[data-spec-status]")) {
    S.specHtml = specHtml;
    list.innerHTML = specHtml;
  }

  const srv = st.server;
  $("server").className = `server ${srv.ok ? "ok" : "down"}`;
  $("server-model").textContent = srv.ok ? st.config.model : "Model server unreachable";
  $("server-url").textContent = srv.ok ? srv.base_url.replace(/^https?:\/\//, "") : (srv.error || srv.base_url);
}

function renderTopbar() {
  const st = S.state;
  $("repo").textContent = st.repo;
  $("base-branch").textContent = st.config.base_branch;
  const fs = $("factory-state");
  fs.className = "factory-state" + (st.running ? " is-running" : st.paused ? " is-paused" : "");
  fs.querySelector(".label").textContent = st.running ? "Running" : st.paused ? "Paused" : "Idle";
  const pause = $("pause-btn");
  pause.classList.toggle("active", st.paused);
  pause.querySelector("span").textContent = st.paused ? "Resume" : "Pause";
  pause.title = st.paused ? "Remove the kill switch" : "Kill switch: a running run stops before its next model call";
  const run = $("run-btn");
  run.disabled = Boolean(st.running || st.paused);
  run.title = st.running ? "A run is in progress" : st.paused ? "Resume the factory first" : "Run one iteration";
}

function renderHeader(model, summary) {
  const el = $("run-header");
  if (!summary) {
    el.innerHTML = `<div class="rh-main"><div class="rh-title">Pipeline</div>
      <div class="rh-meta">Spec → implement → quality gate → review → pull request → CI → merge</div></div>`;
    return;
  }
  const { run } = model;
  const end = run.end || (summary.status === "running" ? now() : summary.ended);
  const statusPill = summary.status === "running"
    ? '<span class="pill running">Running</span>'
    : `<span class="pill ${summary.status === "ok" ? "ok" : summary.status === "fail" ? "fail" : summary.status === "noop" ? "" : "warn"}">${esc(outcome(summary).text)}</span>`;
  const meta = [
    esc(fmtWhen(run.start || summary.started)),
    run.start ? esc(fmtDur(end - run.start)) : "",
    run.model ? `<span class="chip">${esc(run.model)}</span>` : "",
    run.branch ? `<span class="chip mono">${esc(run.branch)}</span>` : "",
  ].filter(Boolean).join('<span class="sep">·</span>');
  const prBtn = summary.pr
    ? `<a class="btn btn-small" href="${esc(summary.pr)}" target="_blank" rel="noopener">${icon("pr")}PR #${esc(prNumber(summary.pr))}</a>` : "";
  const b = run.budget;
  const meter = (label, used, max, fmt) => {
    const pct = max ? Math.min(100, (used / max) * 100) : 0;
    return `<div class="meter"><div class="meter-top"><span>${label}</span><b>${fmt(used)} / ${fmt(max)}</b></div>
      <div class="meter-bar"><i class="${pct > 80 ? "high" : ""}" style="width:${pct}%"></i></div></div>`;
  };
  el.innerHTML = `<div class="rh-main">
      <div class="rh-title"><span class="muted">Run ${summary.n}</span>${esc(specLabel(summary.spec) || "")}${statusPill}</div>
      <div class="rh-meta">${meta}${run.endMsg && summary.status !== "ok" ? `<span class="sep">·</span>${esc(run.endMsg)}` : ""}</div>
    </div>
    ${prBtn}<div class="meters">${meter("Model calls", b.calls, b.max_calls, String)}${meter("Tokens", b.tokens, b.max_tokens, fmtNum)}</div>`;
}

function renderLog(model) {
  const logs = model.run.logs;
  $("log-count").textContent = logs.length || "";
  const box = $("log");
  if (logs.length === S.logCount && box.childElementCount) return;
  const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 30;
  box.innerHTML = logs.map((l) => {
    const err = /error|failed|refus|stopped/i.test(l.msg);
    return `<li class="${err ? "err" : ""}"><time>${clock(l.ts)}</time><span>${esc(l.msg)}</span></li>`;
  }).join("") || '<li class="none">No activity yet.</li>';
  if (atBottom || S.logCount === 0) box.scrollTop = box.scrollHeight;
  S.logCount = logs.length;
}

/* ------------------------------------------------------------------ inspector */

function mdLite(text) {
  const inline = (s) => esc(s).replace(/`([^`]+)`/g, "<code>$1</code>");
  const out = []; let list = false;
  for (const raw of String(text || "").split("\n")) {
    const line = raw.trimEnd();
    if (/^Status:/i.test(line)) continue;
    const li = line.match(/^\s*[-*]\s+(.*)/);
    if (li) { if (!list) { out.push("<ul>"); list = true; } out.push(`<li>${inline(li[1])}</li>`); continue; }
    if (list) { out.push("</ul>"); list = false; }
    if (line.startsWith("## ")) out.push(`<h2>${inline(line.slice(3))}</h2>`);
    else if (line.startsWith("# ")) out.push(`<h1>${inline(line.slice(2))}</h1>`);
    else if (line.trim()) out.push(`<p>${inline(line)}</p>`);
  }
  if (list) out.push("</ul>");
  return out.join("");
}

function pill(status) {
  const cls = { running: "running", ok: "ok", fail: "fail", warn: "warn", stopped: "stopped" }[status] || "";
  return `<span class="pill ${cls}">${STATUS_TEXT[status] || status}</span>`;
}

function attemptMeta(ev) {
  const parts = [];
  if (ev.llm) parts.push(`${fmtNum(ev.llm.tokens)} tok`);
  if (ev.ts && ev.started && ev.status !== "running") parts.push(fmtDur(ev.ts - ev.started));
  else if (ev.status === "running" && ev.started) parts.push(fmtDur(now() - ev.started));
  return parts.join(" · ");
}

function renderInspector(model, summary) {
  const el = $("inspector");
  const id = S.node;
  const def = NODES.find((n) => n.id === id);
  if (!def) { el.innerHTML = '<div class="insp-empty">Select a step to see its details.</div>'; return; }
  const nothingRan = NODES.every((d) => model.nodes[d.id].status === "pending");
  if (summary && nothingRan && ["fail", "stopped", "interrupted"].includes(summary.status) && !S.nodePinned) {
    const title = { fail: "Run failed", stopped: "Run stopped", interrupted: "Run interrupted" }[summary.status];
    el.innerHTML = `<div class="insp-head"><div class="node-icon">${STATUS_ICON[summary.status === "fail" ? "fail" : "stopped"]}</div>
        <div><div class="insp-title">${title}</div><div class="insp-sub">Before any step started</div></div></div>
      <div class="insp-body"><div class="section"><pre class="code fail">${esc(model.run.endMsg || "The run ended without a message.")}</pre></div>
      <div class="section"><p class="desc">The full log is in Activity below, and in <span class="mono">.factory/launcher.log</span> for runs started from this page.</p></div></div>`;
    return;
  }
  const n = model.nodes[id];
  const last = n.events[n.events.length - 1] || {};
  const took = n.start ? fmtDur((n.end || now()) - n.start) : "";
  let body = "";

  if (n.status === "pending") {
    body = `<div class="section"><p class="desc">${esc(pendingText(id, summary))}</p></div>`;
  } else if (id === "spec") {
    body = `<div class="section"><dl class="kv">
        <dt>File</dt><dd class="mono">${esc(last.file || "—")}</dd>
        <dt>Source</dt><dd>${last.drafted ? "Drafted by the spec agent" : "Spec queue (lowest-numbered to-do)"}</dd>
      </dl></div>
      ${last.text ? `<div class="section"><div class="spec-doc">${mdLite(last.text)}</div></div>` : ""}`;
  } else if (id === "implement" || id === "checks") {
    body = `<div class="section"><div class="section-title">${id === "implement" ? "Attempts" : "Runs of the gate"}</div>${
      n.events.slice().reverse().map((ev) => attemptCard(id, ev)).join("")}</div>`;
  } else if (id === "verify") {
    const finalEv = n.events.slice().reverse().find((ev) => ev.final && ev.scenarios) || n.events.slice().reverse().find((ev) => ev.scenarios);
    body = finalEv ? `<div class="section"><div class="section-title">${finalEv.final ? "Final run, on the code that was pushed" : "Latest run"}</div>
        ${finalEv.scenarios.map((sc) => scenarioCard(sc, summary)).join("")}</div>`
      : `<div class="section"><p class="desc">${esc(last.reason || "No scenario results yet.")}</p></div>`;
  } else if (id === "review") {
    body = `<div class="section"><div class="section-title">Rounds</div>${n.events.slice().reverse().map(reviewCard).join("")}</div>`;
  } else if (id === "pr") {
    body = `<div class="section"><dl class="kv">
        ${last.url ? `<dt>Pull request</dt><dd><a class="link-btn" href="${esc(last.url)}" target="_blank" rel="noopener">#${esc(prNumber(last.url))} on GitHub ↗</a></dd>` : ""}
        ${last.compare_url ? `<dt>Open PR</dt><dd><a href="${esc(last.compare_url)}" target="_blank" rel="noopener">Compare on GitHub ↗</a></dd>` : ""}
        ${last.branch ? `<dt>Branch</dt><dd class="mono">${esc(last.branch)}</dd>` : ""}
        ${last.title ? `<dt>Title</dt><dd>${esc(last.title)}</dd>` : ""}
        ${last.reason ? `<dt>Note</dt><dd>${esc(last.reason)}</dd>` : ""}
      </dl></div>${changesTable(model.run.changes)}`;
  } else if (id === "ci") {
    body = `<div class="section"><dl class="kv">
        ${summary?.pr ? `<dt>Pull request</dt><dd><a href="${esc(summary.pr)}/checks" target="_blank" rel="noopener">#${esc(prNumber(summary.pr))} checks ↗</a></dd>` : ""}
        <dt>Result</dt><dd>${esc(last.result || STATUS_TEXT[n.status])}</dd>
        ${last.timeout ? `<dt>Timeout</dt><dd>${fmtDur(last.timeout)}</dd>` : ""}
        ${last.reason ? `<dt>Note</dt><dd>${esc(last.reason)}</dd>` : ""}
      </dl></div>`;
  } else if (id === "merge") {
    body = `<div class="section"><dl class="kv">
        ${summary?.pr ? `<dt>Pull request</dt><dd><a href="${esc(summary.pr)}" target="_blank" rel="noopener">#${esc(prNumber(summary.pr))} on GitHub ↗</a></dd>` : ""}
        <dt>Result</dt><dd>${n.status === "ok" ? "Squash-merged, branch deleted" : esc(last.reason || last.error || STATUS_TEXT[n.status])}</dd>
      </dl></div>`;
  }

  el.innerHTML = `<div class="insp-head">
      <div class="node-icon">${icon(id)}</div>
      <div><div class="insp-title">${def.name}</div><div class="insp-sub">${def.kind}${took && n.status !== "pending" ? " · " + took : ""}</div></div>
      ${pill(n.status)}
    </div><div class="insp-body">${body}</div>`;
}

function scenarioCard(sc, summary) {
  const shot = sc.screenshot && summary ? `/api/runs/${encodeURIComponent(summary.id)}/files/${encodeURIComponent(sc.screenshot)}` : null;
  const transcript = sc.steps.map((s) => `$ ${s.command}   (exit ${s.exit})${s.output ? "\n" + s.output : ""}${s.problems.length ? "\n" + s.problems.map((p) => "✗ " + p).join("\n") : ""}`).join("\n\n");
  return `<div class="attempt"><div class="attempt-head"><span class="name">${esc(sc.name)}</span>${pill(sc.ok ? "ok" : "fail")}<span class="meta">${plural(sc.steps.length, "step")}</span></div>
    <div class="attempt-body">
      ${shot ? `<a href="${shot}" target="_blank" rel="noopener"><img class="shot" src="${shot}" alt="Screenshot of ${esc(sc.name)}"></a>` : ""}
      <details${shot ? "" : " open"}><summary>Transcript</summary><pre class="code${sc.ok ? "" : " fail"}">${esc(transcript)}</pre></details>
    </div></div>`;
}

function pendingText(id, summary) {
  if (summary && summary.status !== "running") return "This step did not run in this run.";
  return {
    spec: "Picks the lowest-numbered spec marked to-do, or drafts a new one when the queue is empty.",
    implement: "Writes the code and tests for the spec on a new branch.",
    checks: "Runs ruff and pytest, the same gate as CI. Failures go back to the implementer.",
    verify: "Runs the spec's end-to-end scenarios against the real todo CLI, and screenshots them for the PR.",
    review: "Reads the diff against the spec and approves or requests changes.",
    pr: "Pushes the branch and opens a pull request with the review attached.",
    ci: "Waits for GitHub Actions on the pull request.",
    merge: "Squash-merges when the reviewer approved and CI is green.",
  }[id];
}

function attemptCard(id, ev) {
  const title = `Attempt ${ev.attempt ?? "?"}${ev.round ? ` · review round ${ev.round}` : ""}`;
  const inner = [];
  if (id === "implement") {
    if (ev.files?.length) inner.push(`<div class="files">${ev.files.map((f) => `<span class="chip mono">${esc(f)}</span>`).join("")}</div>`);
    if (ev.error) inner.push(`<p class="desc">${esc(ev.error)}</p>`);
    if (ev.reply) inner.push(`<details><summary>What the model replied</summary><pre class="code">${esc(ev.reply)}</pre></details>`);
    if (ev.status === "running") inner.push(`<p class="desc">${esc(ev.llm && !ev.llm.done ? `Writing… ${fmtNum(ev.llm.tokens)} tokens at ${ev.llm.rate} tok/s` : "Waiting for the model…")}</p>`);
    if (ev.feedback) inner.push(`<details><summary>Feedback it was given</summary><pre class="code">${esc(ev.feedback)}</pre></details>`);
  } else {
    if (ev.commands) inner.push(`<div class="files">${ev.commands.map((c) => `<span class="chip mono">${esc(c.replace(/^python -m /, ""))}</span>`).join("")}</div>`);
    if (ev.output && ev.status === "fail") {
      const g = gateSummary(ev.output);
      inner.push(`<p class="desc"><b class="fail-text">${esc(g.cmd || "Check")} failed</b>${g.headline ? ` · ${esc(g.headline)}` : ""}</p>`);
      if (g.hits.length) inner.push(`<pre class="code fail">${esc(g.hits.join("\n"))}</pre>`);
      inner.push(`<details><summary>Full output</summary><pre class="code">${esc(ev.output)}</pre></details>`);
    } else if (ev.output) {
      inner.push(`<pre class="code">${esc(ev.output)}</pre>`);
    }
  }
  return `<div class="attempt"><div class="attempt-head"><span class="name">${esc(title)}</span>${pill(ev.status)}<span class="meta">${esc(attemptMeta(ev))}</span></div>
    ${inner.length ? `<div class="attempt-body">${inner.join("")}</div>` : ""}</div>`;
}

function reviewCard(ev) {
  const inner = [];
  if (ev.status === "running") inner.push(`<p class="desc">${esc(ev.llm && !ev.llm.done ? `Reviewing… ${fmtNum(ev.llm.tokens)} tokens` : "Waiting for the model…")}</p>`);
  if (ev.summary) inner.push(`<p class="verdict-summary">${esc(ev.summary)}</p>`);
  if (ev.comments?.length) inner.push(`<ul class="comments${ev.verdict === "approve" ? " neutral" : ""}">${ev.comments.map((c) => `<li>${esc(c)}</li>`).join("")}</ul>`);
  if (ev.notes?.length) inner.push(`<details><summary>${plural(ev.notes.length, "non-blocking note")}</summary><ul class="comments neutral">${ev.notes.map((c) => `<li>${esc(c)}</li>`).join("")}</ul></details>`);
  const label = ev.verdict === "approve" ? "Approved" : ev.verdict ? "Changes requested" : null;
  const status = ev.verdict === "approve" ? "ok" : ev.verdict ? "warn" : ev.status;
  return `<div class="attempt"><div class="attempt-head"><span class="name">${ev.round ? `Round ${ev.round}` : "First review"}</span>
      ${label ? `<span class="pill ${status}">${label}</span>` : pill(status)}<span class="meta">${esc(attemptMeta(ev))}</span></div>
    ${inner.length ? `<div class="attempt-body">${inner.join("")}</div>` : ""}</div>`;
}

function changesTable(files) {
  if (!files?.length) return "";
  const add = files.reduce((s, f) => s + f.added, 0), del = files.reduce((s, f) => s + f.deleted, 0);
  return `<div class="section"><div class="section-title">Changes <span class="count">${files.length} files · +${add} −${del}</span></div>
    <table class="changes mono">${files.map((f) => `<tr><td>${esc(f.path)}</td><td class="add">+${f.added}</td><td class="del">−${f.deleted}</td></tr>`).join("")}</table></div>`;
}

/* ------------------------------------------------------------------ main loop */

function pickDefaultNode(model) {
  const order = NODES.map((n) => n.id);
  const running = order.find((id) => model.nodes[id].status === "running");
  if (running) return running;
  const done = order.filter((id) => model.nodes[id].status !== "pending");
  const bad = done.find((id) => ["fail", "warn", "stopped"].includes(model.nodes[id].status) && id !== "review");
  return bad || done[done.length - 1] || "spec";
}

function render() {
  if (!S.state) return;
  const summary = S.state.runs.find((r) => r.id === S.runId) || null;
  const model = derive(S.runId && S.eventsFor === S.runId ? S.events : [], summary);
  if (!S.nodePinned) S.node = summary ? pickDefaultNode(model) : null;
  renderTopbar();
  renderSidebar();
  renderHeader(model, summary);
  renderCanvas(model);
  renderInspector(model, summary);
  renderLog(model);
  $("empty").hidden = S.state.runs.length > 0;
  if (typeof renderIssues === "function") renderIssues();
}

document.addEventListener("change", async (e) => {
  const sel = e.target.closest?.("select[data-spec-status]");
  if (!sel) return;
  const status = sel.value;
  sel.blur();
  try {
    await api("/api/specs/status", { file: sel.dataset.specStatus, status });
    toast(`Status set to ${SPEC_STATUS[status]}.`);
  } catch (err) { toast(err.message, true); }
  S.specHtml = null;   // show the real status again, also after an error
  poll();
});

async function api(path, body) {
  const opts = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json", "X-Factory-UI": "1" }, body: JSON.stringify(body),
  };
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), 8000);
  let res;
  try { res = await fetch(path, { ...opts, signal: ctl.signal }); } finally { clearTimeout(timer); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

let polling = false;
async function poll() {
  if (polling) return;
  polling = true;
  try {
    S.state = await api("/api/state");
    const latest = S.state.runs[0];
    if (S.followLatest && latest && latest.id !== S.runId) selectRun(latest.id, false);
    const summary = S.state.runs.find((r) => r.id === S.runId);
    const needEvents = S.runId && (S.eventsFor !== S.runId || summary?.status === "running" || S.reloadOnce);
    if (needEvents) {
      const data = await api(`/api/runs/${encodeURIComponent(S.runId)}`);
      S.events = data.events; S.eventsFor = S.runId; S.reloadOnce = summary?.status === "running";
    }
    render();
  } catch (err) {
    console.error(err);
  } finally {
    polling = false;
  }
}

function selectRun(id, byUser) {
  if (id === S.runId) return;
  S.runId = id; S.events = []; S.eventsFor = null; S.nodePinned = false; S.logCount = 0;
  if (byUser) S.followLatest = id === S.state.runs[0]?.id;
}

function toast(msg, error) {
  const t = document.createElement("div");
  t.className = `toast${error ? " error" : ""}`;
  t.textContent = msg;
  $("toasts").appendChild(t);
  setTimeout(() => t.remove(), 4200);
}

async function startRun() {
  try {
    await api("/api/run", {});
    S.followLatest = true;
    toast("Run started.");
  } catch (err) { toast(err.message, true); }
  poll();
}

function readDeepLink() {
  // ?run=<id>&node=<step> opens a specific run and step (handy for sharing a view).
  const q = new URLSearchParams(location.search);
  if (q.get("run")) { S.runId = q.get("run"); S.followLatest = false; }
  if (q.get("node") && NODES.some((n) => n.id === q.get("node"))) { S.node = q.get("node"); S.nodePinned = true; }
}

function setup() {
  readDeepLink();
  setupCanvas();
  applyView();
  $("run-btn").onclick = startRun;
  document.addEventListener("click", (e) => { if (e.target.closest('[data-action="run"]')) startRun(); });
  $("pause-btn").onclick = async () => {
    const paused = !S.state?.paused;
    try {
      await api("/api/pause", { paused });
      toast(paused ? "Paused. A running run stops before its next model call." : "Resumed.");
    } catch (err) { toast(err.message, true); }
    poll();
  };
  $("run-list").addEventListener("click", (e) => {
    const li = e.target.closest(".run-item");
    if (!li) return;
    selectRun(li.dataset.run, true);
    poll();
  });
  $("activity-toggle").onclick = () => {
    $("activity").classList.toggle("collapsed");
    if (!S.view.user) requestAnimationFrame(fitView);
  };
  requestAnimationFrame(fitView);
  poll();
  setInterval(poll, 1000);
}

setup();
