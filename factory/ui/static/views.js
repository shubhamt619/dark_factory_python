"use strict";
/* Insights and Settings views. Uses helpers from app.js: esc, fmtDur, fmtNum, fmtWhen,
   prNumber, api, toast. */

(() => {
  const V = { view: "pipeline", scope: "25", insights: null, settings: null, timer: null, draft: {} };
  const el = (id) => document.getElementById(id);

  // Outcome -> status color + label. Status colors always travel with a text label.
  const OUTCOME = {
    merged: { label: "Merged", color: "var(--ok)" },
    "pr open": { label: "PR open", color: "var(--accent)" },
    "no pr": { label: "No PR", color: "#8a919d" },
    failed: { label: "Failed", color: "var(--fail)" },
    stopped: { label: "Stopped", color: "var(--warn)" },
    interrupted: { label: "Interrupted", color: "var(--warn)" },
    "nothing to do": { label: "Nothing to do", color: "#4b515c" },
    running: { label: "Running", color: "var(--accent)" },
  };
  const outcomeOf = (o) => OUTCOME[o] || { label: o, color: "#8a919d" };
  const pct = (x) => (x == null ? "—" : `${Math.round(x * 100)}%`);

  /* ---------------------------------------------------------------- view switching */

  function setView(view, push = true) {
    V.view = view;
    document.querySelectorAll("#view-tabs button").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
    const pipeline = view === "pipeline";
    document.querySelector(".stage").hidden = !pipeline;
    el("inspector").hidden = !pipeline;
    el("view-input").hidden = view !== "input";
    el("view-insights").hidden = view !== "insights";
    el("view-settings").hidden = view !== "settings";
    if (push) history.replaceState(null, "", view === "pipeline" ? location.pathname + location.search : `#${view}`);
    clearInterval(V.timer);
    if (view === "insights") { loadInsights(); V.timer = setInterval(loadInsights, 5000); }
    if (view === "settings") loadSettings();
    if (pipeline && typeof fitView === "function" && !S.view.user) requestAnimationFrame(fitView);
  }

  /* ---------------------------------------------------------------- insights */

  async function loadInsights() {
    try {
      V.insights = await api(`/api/insights${V.scope === "all" ? "" : `?last=${V.scope}`}`);
      renderInsights();
    } catch (err) { el("view-insights").innerHTML = `<div class="v-empty">${esc(err.message)}</div>`; }
  }

  function tile(label, value, sub) {
    return `<div class="tile"><div class="tile-label">${esc(label)}</div><div class="tile-value">${value}</div>
      <div class="tile-sub">${sub || "&nbsp;"}</div></div>`;
  }

  function barChart(series, { value, color, fmt, title, unit, legend }) {
    const W = 640, H = 180, padL = 44, padB = 22, padT = 10;
    const vals = series.map(value).map((v) => v || 0);
    const max = Math.max(1, ...vals);
    const nice = niceMax(max);
    const n = series.length || 1;
    const slot = (W - padL) / n;
    const bw = Math.max(3, Math.min(28, slot - 4));
    const y = (v) => padT + (H - padT - padB) * (1 - v / nice);
    const ticks = [0, nice / 2, nice];
    const grid = ticks.map((t) => `<line x1="${padL}" x2="${W}" y1="${y(t)}" y2="${y(t)}" class="grid"/>
      <text x="${padL - 8}" y="${y(t) + 4}" class="axis" text-anchor="end">${esc(fmt(t))}</text>`).join("");
    const bars = series.map((r, i) => {
      const v = vals[i], x = padL + i * slot + (slot - bw) / 2, top = y(v), h = Math.max(v ? 2 : 0, y(0) - top);
      const r4 = Math.min(4, bw / 2, h);
      const d = h ? `M${x},${y(0)} V${top + r4} Q${x},${top} ${x + r4},${top} H${x + bw - r4} Q${x + bw},${top} ${x + bw},${top + r4} V${y(0)} Z` : "";
      return `<g class="bar" data-i="${i}"><rect class="hit" x="${padL + i * slot}" y="${padT}" width="${slot}" height="${H - padT - padB}"/>
        <path d="${d}" fill="${color(r)}"/></g>`;
    }).join("");
    const first = series[0], last = series[series.length - 1];
    const xlab = series.length ? `<text x="${padL}" y="${H - 4}" class="axis">${esc(fmtWhen(first.started))}</text>
      <text x="${W}" y="${H - 4}" class="axis" text-anchor="end">${esc(fmtWhen(last.started))}</text>` : "";
    return `<div class="card chart-card"><div class="card-head"><span>${esc(title)}</span>${unit ? `<span class="muted">${esc(unit)}</span>` : ""}</div>
      ${legend || ""}
      <div class="chart" data-chart="${esc(title)}"><svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">${grid}${bars}
      <line x1="${padL}" x2="${W}" y1="${y(0)}" y2="${y(0)}" class="baseline"/>${xlab}</svg><div class="tip" hidden></div></div></div>`;
  }

  function niceMax(v) {
    const p = Math.pow(10, Math.floor(Math.log10(v)));
    for (const m of [1, 2, 2.5, 5, 10]) if (m * p >= v) return m * p;
    return 10 * p;
  }

  function meters(title, rows, total) {
    return `<div class="card"><div class="card-head"><span>${esc(title)}</span></div>
      ${rows.map((r) => {
        const w = total ? (r.n / total) * 100 : 0;
        return `<div class="meter-row"><span class="m-label">${r.swatch ? `<i class="sw" style="background:${r.swatch}"></i>` : ""}${esc(r.label)}</span>
          <span class="m-bar"><i style="width:${w}%;${r.swatch ? `background:${r.swatch}` : ""}"></i></span>
          <span class="m-val">${r.n}</span></div>`;
      }).join("") || '<div class="v-empty small">No data yet.</div>'}</div>`;
  }

  function renderInsights() {
    const d = V.insights;
    const series = d.series;
    const scope = `<label class="scope">Runs
      <select id="insights-scope">${[["10", "Last 10"], ["25", "Last 25"], ["all", "All"]].map(([v, t]) =>
        `<option value="${v}"${V.scope === v ? " selected" : ""}>${t}</option>`).join("")}</select></label>`;
    if (!d.runs) {
      el("view-insights").innerHTML = `<div class="v-head"><h1>Insights</h1>${scope}</div><div class="v-empty">No runs yet. Insights appear after the first run.</div>`;
      bindScope();
      return;
    }
    const outcomesPresent = Object.keys(d.outcomes);
    const legend = `<div class="legend">${outcomesPresent.map((o) => `<span><i class="sw" style="background:${outcomeOf(o).color}"></i>${esc(outcomeOf(o).label)} ${d.outcomes[o]}</span>`).join("")}</div>`;
    const fr = d.first_review;
    el("view-insights").innerHTML = `
      <div class="v-head"><h1>Insights</h1><span class="muted">${d.runs} runs · ${d.finished} finished</span>${scope}</div>
      <div class="tiles">
        ${tile("Merge rate", pct(d.merge_rate), `${d.merged} of ${d.finished} finished runs`)}
        ${tile("First-try merges", d.first_try, "One attempt, no changes requested")}
        ${tile("Median run time", d.median_secs == null ? "—" : fmtDur(d.median_secs), "Finished runs")}
        ${tile("Tokens per run", d.avg_tokens == null ? "—" : fmtNum(Math.round(d.avg_tokens)), `${d.avg_calls == null ? "—" : d.avg_calls.toFixed(1)} model calls on average`)}
        ${tile("Total tokens", fmtNum(d.total_tokens), `${d.gate_fails} quality-gate failures`)}
      </div>
      <div class="charts">
        ${barChart(series, { value: (r) => r.secs, color: (r) => outcomeOf(r.outcome).color, fmt: (v) => fmtDur(v), title: "Run time and outcome", unit: "per run, oldest to newest", legend })}
        ${barChart(series, { value: (r) => r.tokens, color: () => "var(--accent)", fmt: (v) => fmtNum(v), title: "Tokens per run", unit: "prompt + completion" })}
      </div>
      <div class="cards3">
        ${meters("Outcomes", outcomesPresent.map((o) => ({ label: outcomeOf(o).label, n: d.outcomes[o], swatch: outcomeOf(o).color })), d.runs)}
        ${meters("Implementer attempts per run", Object.entries(d.attempts).map(([k, n]) => ({ label: `${k} attempt${k === "1" ? "" : "s"}`, n })), Object.values(d.attempts).reduce((a, b) => a + b, 0))}
        ${meters("First review verdict", [{ label: "Approved", n: fr.approve, swatch: "var(--ok)" }, { label: "Changes requested", n: fr.request_changes, swatch: "var(--warn)" }], fr.approve + fr.request_changes)}
      </div>
      <div class="cards2">
        <div class="card"><div class="card-head"><span>By model</span></div>
          <table class="tbl"><thead><tr><th>Model</th><th>Runs</th><th>Merged</th><th>Median time</th><th>Tokens / run</th></tr></thead><tbody>
          ${d.models.map((m) => `<tr><td class="mono">${esc(m.model)}</td><td>${m.runs}</td><td>${m.merged} <span class="muted">(${pct(m.merged / m.runs)})</span></td>
            <td>${m.median_secs == null ? "—" : fmtDur(m.median_secs)}</td><td>${fmtNum(Math.round(m.avg_tokens))}</td></tr>`).join("") || '<tr><td colspan="5" class="muted">No finished runs.</td></tr>'}
          </tbody></table></div>
        <div class="card"><div class="card-head"><span>Recent failures</span></div>
          ${d.failures.length ? `<ol class="failures">${d.failures.map((f) => `<li><a href="?run=${encodeURIComponent(f.id)}" data-run="${esc(f.id)}">${esc(f.spec === "-" ? f.id : f.spec)}</a>
            <span class="mono">${esc(f.msg.slice(0, 220))}${f.msg.length > 220 ? "…" : ""}</span></li>`).join("")}</ol>` : '<div class="v-empty small">No failed runs. </div>'}
        </div>
      </div>
      <details class="table-view"><summary>All runs as a table</summary>
        <table class="tbl"><thead><tr><th>Run</th><th>Spec</th><th>Outcome</th><th>Time</th><th>Tokens</th><th>Calls</th><th>Attempts</th><th>Reviews</th><th>PR</th></tr></thead><tbody>
        ${series.slice().reverse().map((r) => `<tr><td class="mono">${esc(r.id)}</td><td>${esc(r.spec)}</td><td><i class="sw" style="background:${outcomeOf(r.outcome).color}"></i>${esc(outcomeOf(r.outcome).label)}</td>
          <td>${r.secs == null ? "—" : fmtDur(r.secs)}</td><td>${fmtNum(r.tokens)}</td><td>${r.calls}</td><td>${r.attempts}</td>
          <td>${esc(r.verdicts.map((v) => (v === "approve" ? "approved" : "changes")).join(", ") || "—")}</td>
          <td>${r.pr ? `<a href="${esc(r.pr)}" target="_blank" rel="noopener">#${esc(prNumber(r.pr))}</a>` : "—"}</td></tr>`).join("")}
        </tbody></table></details>`;
    bindScope();
    bindTips(series);
    el("view-insights").querySelectorAll("[data-run]").forEach((a) => a.addEventListener("click", (e) => {
      e.preventDefault();
      selectRun(a.dataset.run, true);
      setView("pipeline");
      poll();
    }));
  }

  function bindScope() {
    const s = el("insights-scope");
    if (s) s.onchange = () => { V.scope = s.value; loadInsights(); };
  }

  function bindTips(series) {
    el("view-insights").querySelectorAll(".chart").forEach((chart) => {
      const tip = chart.querySelector(".tip");
      chart.querySelectorAll(".bar").forEach((g) => {
        g.addEventListener("mouseenter", () => {
          const r = series[+g.dataset.i];
          g.classList.add("hover");
          tip.innerHTML = `<div class="tip-title">${esc(r.spec === "-" ? r.id : r.spec)}</div>
            <div><i class="sw" style="background:${outcomeOf(r.outcome).color}"></i>${esc(outcomeOf(r.outcome).label)}${r.pr ? ` · PR #${esc(prNumber(r.pr))}` : ""}</div>
            <div class="muted">${r.secs == null ? "—" : fmtDur(r.secs)} · ${fmtNum(r.tokens)} tokens · ${r.calls} calls · ${r.attempts} attempt${r.attempts === 1 ? "" : "s"}</div>
            <div class="muted">${esc(fmtWhen(r.started))}${r.model ? ` · ${esc(r.model)}` : ""}</div>`;
          tip.hidden = false;
          const box = chart.getBoundingClientRect(), b = g.getBoundingClientRect();
          const left = Math.min(box.width - 240, Math.max(0, b.left - box.left + b.width / 2 - 120));
          tip.style.left = `${left}px`;
        });
        g.addEventListener("mouseleave", () => { g.classList.remove("hover"); tip.hidden = true; });
      });
    });
  }

  /* ---------------------------------------------------------------- settings */

  async function loadSettings() {
    try {
      V.settings = await api("/api/settings");
      V.draft = {};
      renderSettings();
    } catch (err) { el("view-settings").innerHTML = `<div class="v-empty">${esc(err.message)}</div>`; }
  }

  function control(f) {
    const v = f.name in V.draft ? V.draft[f.name] : f.value;
    const dis = f.env ? " disabled" : "";
    if (f.kind === "bool") {
      return `<label class="switch"><input type="checkbox" data-f="${f.name}"${v ? " checked" : ""}${dis}><span></span></label>`;
    }
    if (f.kind === "int") {
      return `<input class="num" type="number" data-f="${f.name}" value="${esc(v)}" min="${f.min ?? ""}" max="${f.max ?? ""}" step="1"${dis}>`;
    }
    const models = V.settings.models;
    const opts = (f.kind === "model" ? [["auto", "auto (first served model)"]] : [["", "Same as Model"]])
      .concat(models.map((m) => [m, m]));
    if (v && !opts.some(([k]) => k === v)) opts.push([v, `${v} (not served)`]);
    return `<select data-f="${f.name}"${dis}>${opts.map(([k, t]) => `<option value="${esc(k)}"${k === v ? " selected" : ""}>${esc(t)}</option>`).join("")}</select>`;
  }

  function sourceBadge(f) {
    if (f.env) return `<span class="src env" title="Environment variables win over the dashboard">${esc(f.env)}</span>`;
    return `<span class="src ${f.source === "dashboard" ? "dash" : ""}">${esc(f.source)}</span>`;
  }

  function renderSettings() {
    const s = V.settings;
    const changed = Object.keys(V.draft).length;
    const envFields = s.fields.filter((f) => f.env);
    const groups = [
      ["Models", ["model", "spec_model", "implementer_model", "reviewer_model", "thinking", "reviewer_thinking"]],
      ["Loop", ["max_attempts", "review_rounds", "auto_merge", "ci_timeout"]],
      ["Budget per run", ["max_calls", "max_tokens"]],
    ];
    const byName = Object.fromEntries(s.fields.map((f) => [f.name, f]));
    el("view-settings").innerHTML = `
      <div class="v-head"><h1>Settings</h1><span class="muted">Saved to <span class="mono">${esc(s.file)}</span> (gitignored). Changes apply from the next run.</span></div>
      ${envFields.length ? `<div class="notice">${envFields.map((f) => `<span class="mono">${esc(f.env)}</span>`).join(", ")} ${envFields.length === 1 ? "is" : "are"} set in the environment or <span class="mono">.env</span>, which overrides the dashboard. Remove ${envFields.length === 1 ? "it" : "them"} there to edit ${envFields.length === 1 ? "that setting" : "those settings"} here.</div>` : ""}
      ${!s.models.length ? '<div class="notice">The model server is not reachable, so model choices are limited to what is saved.</div>' : ""}
      ${groups.map(([title, names]) => `<div class="card settings-card"><div class="card-head"><span>${title}</span></div>
        ${names.map((n) => byName[n]).filter(Boolean).map((f) => `<div class="setting${f.name in V.draft ? " dirty" : ""}">
          <div class="s-text"><div class="s-label">${esc(f.label)} ${sourceBadge(f)}</div><div class="s-help">${esc(f.help)}</div></div>
          <div class="s-control">${control(f)}${f.saved != null && !f.env ? `<button class="link" type="button" data-reset="${f.name}" title="Remove the dashboard override">Reset</button>` : ""}</div>
        </div>`).join("")}</div>`).join("")}
      <div class="settings-actions">
        <button class="btn" type="button" id="settings-discard"${changed ? "" : " disabled"}>Discard</button>
        <button class="btn btn-primary" type="button" id="settings-save"${changed ? "" : " disabled"}>Save ${changed ? `${changed} change${changed === 1 ? "" : "s"}` : ""}</button>
      </div>`;
    const root = el("view-settings");
    root.querySelectorAll("[data-f]").forEach((input) => {
      input.addEventListener("change", () => {
        const f = byName[input.dataset.f];
        let v = f.kind === "bool" ? input.checked : f.kind === "int" ? parseInt(input.value, 10) : input.value;
        if (f.kind === "int" && Number.isNaN(v)) return;
        if (v === f.value) delete V.draft[f.name]; else V.draft[f.name] = v;
        renderSettings();
      });
    });
    root.querySelectorAll("[data-reset]").forEach((b) => b.addEventListener("click", () => save({ [b.dataset.reset]: null })));
    el("settings-discard").onclick = () => { V.draft = {}; renderSettings(); };
    el("settings-save").onclick = () => save(V.draft);
  }

  async function save(changes) {
    try {
      V.settings = await api("/api/settings", { changes });
      V.draft = {};
      renderSettings();
      toast("Settings saved. They apply from the next run.");
    } catch (err) { toast(err.message, true); }
  }

  /* ---------------------------------------------------------------- boot */

  window.setFactoryView = setView;
  document.querySelectorAll("#view-tabs button").forEach((b) => b.addEventListener("click", () => setView(b.dataset.view)));
  const initial = location.hash.slice(1);
  if (["input", "insights", "settings"].includes(initial)) setView(initial, false);
})();
