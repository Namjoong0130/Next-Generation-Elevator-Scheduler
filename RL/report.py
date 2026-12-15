"""The report page of the parameter tuning: RL/report.html, drawn from RL/results/<algorithm>.json.

    python RL/report.py        # draw the page again and open it

One self-contained HTML file. While tune_weights.py is training, the page reloads itself every few seconds.
"""

from __future__ import annotations

import json
import os
import webbrowser
from pathlib import Path

from env import TUNED
from elevsim.config import default_time_model
from elevsim.generate import POSTECH

FOLDER = Path(__file__).resolve().parent


def load(folder: Path = FOLDER) -> dict:
    """{algorithm: {situation: result}} of every saved result."""
    out = {}
    for name in TUNED:
        path = Path(folder) / "results" / f"{name}.json"
        if path.exists():
            out[name] = json.loads(path.read_text(encoding="utf-8"))
    return out


def _replace(path: Path, text: str) -> Path:
    """Write in one step, so a page that reloads now never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return path.resolve()


def save(algorithm: str, results: dict, folder: Path = FOLDER) -> Path:
    """Save one algorithm's results (read by the viewer's "Run RL" too)."""
    return _replace(Path(folder) / "results" / f"{algorithm}.json",
                    json.dumps(results, separators=(",", ":"), ensure_ascii=False) + "\n")


def write(everything: dict, folder: Path = FOLDER) -> Path:
    """Draw the page from ``{algorithm: {situation: result}}``."""
    running = any("status" in r for results in everything.values() for r in results.values())
    data = {"algorithms": {k: {"name": k, "short": TUNED[k]["short"], "results": v} for k, v in everything.items()},
            "tickSeconds": default_time_model().tick_seconds,
            "situations": {k: {"label": v["label"], "about": v["about"]} for k, v in POSTECH.items()}}
    html = PAGE.replace("__REFRESH__", '<meta http-equiv="refresh" content="5">' if running else "")
    html = html.replace("__DATA__", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))
    return _replace(Path(folder) / "report.html", html)


PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
__REFRESH__
<title>Score J: tuned parameters</title>
<style>
:root { color-scheme: light; --page:#f9f9f9; --surface:#fff; --ink:#191919; --ink2:#666; --grid:#e7e7e7; --axis:#c2c2c2;
  --border:rgba(11,11,11,.1); --kept:#257de0; --other:#b4b4b4; --good:#006c10; --bad:#b32425; }
@media (prefers-color-scheme: dark) { :root { color-scheme: dark; --page:#0b0b0b; --surface:#191919; --ink:#efefef; --ink2:#9c9c9c;
  --grid:#303030; --axis:#474747; --border:rgba(255,255,255,.1); --kept:#338ced; --other:#6a6a6a; --good:#53c556; --bad:#f0807f; } }
* { box-sizing: border-box; }
body { margin:0; background:var(--page); color:var(--ink); font:14px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif; }
main { max-width:1120px; margin:0 auto; padding:28px 16px 48px; }
h1 { font-size:22px; margin:0 0 4px; } h2 { font-size:18px; margin:0; } h3 { font-size:13px; margin:0 0 2px; }
p { margin:0; } .sub { color:var(--ink2); } small, .small { font-size:12px; color:var(--ink2); }
section { margin-top:32px; } .head { display:flex; flex-wrap:wrap; gap:4px 12px; align-items:baseline; margin-bottom:12px; }
.status { border:1px solid var(--border); background:var(--surface); border-radius:999px; padding:2px 10px; font-size:12px; }
.tiles { display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:12px; margin-bottom:12px; }
.card { background:var(--surface); border:1px solid var(--border); border-radius:10px; padding:14px 16px; min-width:0; }
.tile b { display:block; font-size:26px; font-weight:600; line-height:1.25; }
.good { color:var(--good); } .bad { color:var(--bad); }
.cols { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr)); gap:12px; }
.three { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,290px),1fr)); gap:16px 24px; margin-top:10px; }
.legend { display:flex; flex-wrap:wrap; gap:4px 16px; font-size:12px; color:var(--ink2); margin:6px 0; }
.legend i { display:inline-block; width:14px; height:3px; border-radius:2px; margin-right:6px; vertical-align:middle; }
.legend i.dot { width:10px; height:10px; border-radius:50%; } .legend i.tick { width:2px; height:12px; background:var(--ink2); }
.legend i.dash { width:22px; border-radius:0; height:0; border-top:2px dashed var(--ink2); background:none; }
svg { display:block; width:100%; height:auto; overflow:visible; } svg text { fill:var(--ink2); font-size:11px; }
svg text.v { fill:var(--ink); } .row:hover rect.hit, .row:focus rect.hit { fill:var(--grid); opacity:.5; } .row { outline:none; }
table { border-collapse:collapse; width:100%; font-variant-numeric:tabular-nums; font-size:13px; }
th,td { text-align:right; padding:5px 8px; border-bottom:1px solid var(--grid); white-space:nowrap; }
th { color:var(--ink2); font-weight:500; } th:first-child,td:first-child { text-align:left; } .scroll { overflow-x:auto; }
details { margin-top:12px; } summary { cursor:pointer; color:var(--ink2); }
code { font:13px ui-monospace,Menlo,monospace; background:var(--page); border:1px solid var(--border); border-radius:6px; padding:6px 10px;
  display:block; overflow-x:auto; margin-top:10px; }
#tip { position:fixed; pointer-events:none; z-index:9; background:var(--surface); border:1px solid var(--border); border-radius:8px;
  box-shadow:0 4px 14px #0003; padding:7px 10px; font-size:12px; white-space:pre; display:none; }
</style>
</head>
<body>
<main>
  <h1>Score J: tuned parameters</h1>
  <p class="sub">Best parameters of the score J for each Postech situation and each algorithm that uses it, found with reinforcement
    learning. Cost is the situation's goal relative to FreeRouteInsertion with default parameters: 1.0 is as good as that, lower is better.</p>
  <div id="out"></div>
</main>
<div id="tip" role="status"></div>
<script>
const D = __DATA__;
const SYM = { alpha: "α", beta: "β", gamma: "γ", p: "p", kappa: "κ", reversal_penalty: "R" };
const NAME = { wait_mean: "Average wait", wait_p95: "95% wait", ride_mean: "Average ride", energy: "Energy" };
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const isTime = (k) => k !== "energy";
const val = (k, v) => isTime(k) ? v * D.tickSeconds : v;
const show = (k, v) => isTime(k) ? val(k, v).toFixed(1) + " s" : Math.round(v).toLocaleString("en");
const pct = (x) => (x > 0 ? "+" : x < 0 ? "−" : "") + Math.abs(x * 100).toFixed(1) + "%";
const cls = (x) => Math.abs(x) < 0.005 ? "" : x < 0 ? "good" : "bad";
const params = (p) => Object.entries(p).map(([k, v]) => `${SYM[k]} = ${v}`).join(", ");

function niceTicks(lo, hi, n) {
  const raw = (hi - lo) / n, mag = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw);
  const t = []; for (let v = Math.ceil(lo / step - 1e-9) * step; v <= hi + 1e-9; v += step) t.push(+v.toFixed(6)); return t;
}

function curves(r, id) {
  const runs = r.restarts.map((x, i) => ({ i, h: x.history, cost: x.validation_cost })).filter((x) => x.h && x.h.length);
  if (!runs.length) return `<p class="small">Trying parameters over the whole range. The curve starts after that.</p>`;
  const W = 520, H = 230, L = 38, R = 10, T = 12, B = 34, ref = r.default_cost ?? 1, all = runs.flatMap((x) => x.h.map((p) => p.mean_cost)).concat(ref);
  const pad = Math.max(0.02, (Math.max(...all) - Math.min(...all)) * 0.08), lo = Math.min(...all) - pad, hi = Math.max(...all) + pad;
  const its = runs.flatMap((x) => x.h.map((p) => p.iteration)), x0 = Math.min(...its), x1 = Math.max(x0 + 1, ...its);
  const X = (i) => L + (i - x0) / (x1 - x0) * (W - L - R), Y = (c) => T + (hi - c) / (hi - lo) * (H - T - B);
  const kept = r.status ? runs[runs.length - 1].i : r.kept_restart;
  const ticks = niceTicks(lo, hi, 4), dec = ticks.length > 1 && ticks[1] - ticks[0] < 0.0499 ? 2 : ticks.some((t) => (t * 10) % 1 > 1e-6) ? 2 : 1;
  const line = (x) => { const c = x.i === kept ? "var(--kept)" : "var(--other)", e = x.h[x.h.length - 1];
    return `<path d="${x.h.map((p, j) => (j ? "L" : "M") + X(p.iteration).toFixed(1) + " " + Y(p.mean_cost).toFixed(1)).join("")}" fill="none" stroke="${c}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>
      <circle cx="${X(e.iteration)}" cy="${Y(e.mean_cost)}" r="4" fill="${c}" stroke="var(--surface)" stroke-width="2"/>`; };
  CURVES[id] = { runs, X, Y, x0, x1, W, kept, live: !!r.status };
  return `<div class="legend"><span><i style="background:var(--kept)"></i>${r.status ? "Current run" : "Kept run"}</span>
      ${runs.length > 1 ? `<span><i style="background:var(--other)"></i>Other runs</span>` : ""}<span><i class="dash"></i>Default parameters (${ref.toFixed(2)})</span></div>
    <svg viewBox="0 0 ${W} ${H}" data-curve="${id}" role="img" aria-label="Cost per training iteration">
      ${ticks.map((t) => `<line x1="${L}" x2="${W - R}" y1="${Y(t)}" y2="${Y(t)}" stroke="var(--grid)"/><text x="${L - 6}" y="${Y(t) + 4}" text-anchor="end">${t.toFixed(dec)}</text>`).join("")}
      ${niceTicks(x0, x1, 6).filter((t) => t % 1 === 0).map((t) => `<text x="${X(t)}" y="${H - B + 16}" text-anchor="middle">${t}</text>`).join("")}
      <text x="${(L + W - R) / 2}" y="${H - 3}" text-anchor="middle">Iteration</text>
      <line x1="${L}" x2="${W - R}" y1="${Y(ref)}" y2="${Y(ref)}" stroke="var(--ink2)" stroke-width="1.5" stroke-dasharray="6 4"/>
      ${runs.filter((x) => x.i !== kept).map(line).join("")}${runs.filter((x) => x.i === kept).map(line).join("")}
      <line class="cross" y1="${T}" y2="${H - B}" stroke="var(--axis)" style="display:none"/></svg>`;
}
const CURVES = {};

function strips(r) {
  const W = 520, RH = 44, L = 26, R = 20, keys = Object.keys(r.space);
  const pos = (k, v) => { const [lo, hi, log] = r.space[k]; return L + (log ? Math.log(v / lo) / Math.log(hi / lo) : (v - lo) / (hi - lo)) * (W - L - R); };
  return `<div class="legend"><span><i class="dot" style="background:var(--kept)"></i>Tuned</span><span><i class="dot" style="background:var(--other)"></i>Other runs</span><span><i class="tick"></i>Default</span></div>
    <svg viewBox="0 0 ${W} ${keys.length * RH + 4}" role="img" aria-label="Tuned parameters in their search range">${keys.map((k, j) => {
      const y = j * RH + 18, [lo, hi, log] = r.space[k], t = [];
      if (log) for (let v = lo; v <= hi * 1.001; v *= 10) t.push(+v.toPrecision(1)); else t.push(lo, (lo + hi) / 2, hi);
      const tip = `${SYM[k]}\ntuned ${r.params[k]}\ndefault ${r.default[k]}\nruns ${r.restarts.map((x) => x.params[k]).join(", ")}`;
      return `<g class="row" tabindex="0" data-tip="${esc(tip)}"><rect class="hit" x="0" y="${y - 17}" width="${W}" height="${RH - 4}" rx="6" fill="transparent"/>
        <text class="v" x="4" y="${y + 5}" style="font-size:15px">${SYM[k]}</text><line x1="${L}" x2="${W - R}" y1="${y}" y2="${y}" stroke="var(--axis)"/>
        ${t.map((v) => `<text x="${pos(k, v)}" y="${y + 19}" text-anchor="middle">${v}</text>`).join("")}
        <line x1="${pos(k, r.default[k])}" x2="${pos(k, r.default[k])}" y1="${y - 9}" y2="${y + 7}" stroke="var(--ink2)" stroke-width="2"/>
        ${r.restarts.map((x, i) => i === r.kept_restart ? "" : `<circle cx="${pos(k, x.params[k])}" cy="${y}" r="5" fill="var(--other)" stroke="var(--surface)" stroke-width="2"/>`).join("")}
        <circle cx="${pos(k, r.params[k])}" cy="${y}" r="6" fill="var(--kept)" stroke="var(--surface)" stroke-width="2"/></g>`; }).join("")}</svg>`;
}

function bars(r, k) {
  const rows = r.test.rows, W = 340, RH = 26, L = 138, R = 52, max = Math.max(...rows.map((x) => x.metrics[k])), base = rows[1].metrics[k];
  return `<div><h3>${NAME[k]}</h3><svg viewBox="0 0 ${W} ${rows.length * RH}" role="img" aria-label="${NAME[k]} of every algorithm">${rows.map((x, j) => {
    const v = x.metrics[k], w = Math.max(2, v / max * (W - L - R)), y = j * RH, h = 16, q = Math.min(4, w / 2);
    return `<g class="row" tabindex="0" data-tip="${esc(`${x.name}\n${NAME[k]} ${show(k, v)}\n${pct(v / base - 1)} against the default parameters`)}"><rect class="hit" width="${W}" height="${RH}" y="${y}" rx="4" fill="transparent"/>
      <text class="${j ? "" : "v"}" x="${L - 8}" y="${y + RH / 2 + 4}" text-anchor="end">${esc(x.name)}</text>
      <path d="M${L} ${y + 5}h${w - q}a${q} ${q} 0 0 1 ${q} ${q}v${h - 2 * q}a${q} ${q} 0 0 1 ${-q} ${q}h${q - w}z" fill="var(${j ? "--other" : "--kept"})"/>
      <text class="v" x="${L + w + 6}" y="${y + RH / 2 + 4}">${show(k, v)}</text></g>`; }).join("")}</svg></div>`;
}

function section(A, key, r) {
  const S = D.situations[key], goal = Object.entries(r.objective).map(([k, w]) => `${NAME[k].toLowerCase()} ${Math.round(w * 100)}%`).join(", ");
  const head = `<div class="head"><h2>${esc(S.label)} · ${esc(A.name)}</h2>${r.status ? `<span class="status">${esc(r.status)}</span>` : ""}<span class="small">${esc(S.about)}. Goal: ${goal}.</span></div>`;
  const learn = `<div class="card"><h3>Learning curve</h3><p class="small">Average cost of the parameters tried in each iteration. Every iteration uses new people, so it is noisy.</p>${curves(r, A.name + key)}</div>`;
  if (!r.test) return `<section>${head}${learn}</section>`;
  const [tuned, def] = r.test.rows, d = (k) => tuned.metrics[k] / def.metrics[k] - 1, rs = r.random_search;
  const tile = (name, x, note) => `<div class="card tile"><span class="sub">${name}</span><b class="${cls(x)}">${pct(x)}</b><small>${note}</small></div>`;
  const ch = r.test.change || { cost: tuned.cost / def.cost, interval: tuned.interval };
  const ci = ch.interval.map((x) => pct(x - 1)).join(" to "), same = ch.interval[0] <= 1 && ch.interval[1] >= 1;
  return `<section>${head}
    <div class="tiles">${tile("Cost against default", ch.cost - 1, r.kept_restart == null ? "No run beat the defaults" : same ? `No clear difference (95%: ${ci})` : `95% interval ${ci}`)}
      ${["wait_mean", "ride_mean", "energy"].map((k) => tile(NAME[k], d(k), `${show(k, def.metrics[k])} → ${show(k, tuned.metrics[k])}`)).join("")}</div>
    <div class="cols"><div class="card"><h3>Tuned parameters</h3><p class="small">Logarithmic scales except p; α is fixed at 1. Where the runs disagree, that value is uncertain.</p>${strips(r)}
      <code>${esc(params(r.params))}</code></div>${learn}</div>
    <div class="card" style="margin-top:12px"><h3>Every algorithm on the same people</h3><p class="small">Averages over ${r.test.scenarios} scenarios that training never saw. Energy = floors travelled + 5 × door openings. Shorter is better. Cost: 1.0 = FreeRouteInsertion with default parameters.</p>
      <div class="three">${["wait_mean", "ride_mean", "energy"].map((k) => bars(r, k)).join("")}</div>
      <details><summary>All numbers</summary><div class="scroll"><table><tr><th>Algorithm</th><th>Cost</th><th>95% interval</th>${Object.values(NAME).map((n) => `<th>${n}</th>`).join("")}</tr>
        ${r.test.rows.map((x) => `<tr><td>${esc(x.name)}</td><td>${x.cost.toFixed(3)}</td><td>${x.interval.map((v) => v.toFixed(3)).join("–")}</td>${Object.keys(NAME).map((k) => `<td>${show(k, x.metrics[k])}</td>`).join("")}</tr>`).join("")}</table></div>
        <p class="small" style="margin-top:10px">Check that learning helps (cost on the validation scenarios): reinforcement learning ${r.validation_cost.toFixed(3)}, random search with as many runs as one training run ${rs.validation_cost.toFixed(3)} (${esc(params(rs.params))}).</p></details></div>
  </section>`;
}

function summary() {     // the best algorithm of each situation, from the test with the most rows
  const rowsOf = (k) => Object.values(D.algorithms).map((A) => A.results[k] && A.results[k].test).filter(Boolean)
    .sort((a, b) => b.rows.length - a.rows.length)[0];
  const ks = Object.keys(D.situations).filter(rowsOf);
  if (!ks.length) return "";
  const names = [...new Set(ks.flatMap((k) => rowsOf(k).rows.map((x) => x.name)))];
  return `<section><div class="head"><h2>Best algorithm per situation</h2><span class="small">Cost on the same unseen people; lower is better.</span></div>
    <div class="card scroll"><table><tr><th>Situation</th>${names.map((n) => `<th>${esc(n)}</th>`).join("")}</tr>${ks.map((k) => {
      const rows = rowsOf(k).rows, best = Math.min(...rows.map((x) => x.cost));
      return `<tr><td>${esc(D.situations[k].label)}</td>${names.map((n) => { const x = rows.find((y) => y.name === n);
        return `<td>${!x ? "–" : x.cost === best ? `<b class="good">${x.cost.toFixed(3)} ✓ best</b>` : x.cost.toFixed(3)}</td>`; }).join("")}</tr>`; }).join("")}</table></div></section>`;
}
const sections = Object.values(D.algorithms).flatMap((A) => Object.keys(D.situations).filter((k) => A.results[k]).map((k) => section(A, k, A.results[k])));
document.getElementById("out").innerHTML = summary() + sections.join("") || `<section class="sub">No results yet.</section>`;

const tip = document.getElementById("tip");
const place = (x, y, text) => { tip.textContent = text; tip.style.display = "block"; const b = tip.getBoundingClientRect();
  tip.style.left = Math.min(x + 14, innerWidth - b.width - 8) + "px"; tip.style.top = Math.max(8, Math.min(y + 14, innerHeight - b.height - 8)) + "px"; };
const hide = () => { tip.style.display = "none"; };
for (const g of document.querySelectorAll(".row")) {
  g.onpointermove = (e) => place(e.clientX, e.clientY, g.dataset.tip); g.onpointerleave = hide; g.onblur = hide;
  g.onfocus = () => { const b = g.getBoundingClientRect(); place(b.right - 60, b.top, g.dataset.tip); };
}
for (const svg of document.querySelectorAll("[data-curve]")) {
  const c = CURVES[svg.dataset.curve], cross = svg.querySelector(".cross");
  svg.onpointermove = (e) => {
    const b = svg.getBoundingClientRect(), x = (e.clientX - b.left) / b.width * c.W;
    const i = Math.max(c.x0, Math.min(c.x1, Math.round(c.x0 + (x - c.X(c.x0)) / (c.X(c.x1) - c.X(c.x0)) * (c.x1 - c.x0))));
    cross.style.display = ""; cross.setAttribute("x1", c.X(i)); cross.setAttribute("x2", c.X(i));
    place(e.clientX, e.clientY, `Iteration ${i}\n` + c.runs.map((r) => { const p = r.h.find((h) => h.iteration === i);
      return p ? `run ${r.i + 1}${!c.live && r.i === c.kept ? " (kept)" : ""}  ${p.mean_cost.toFixed(3)}` : null; }).filter(Boolean).join("\n"));
  };
  svg.onpointerleave = () => { hide(); cross.style.display = "none"; };
}
</script>
</body>
</html>
"""


if __name__ == "__main__":
    webbrowser.open(write(load()).as_uri())
