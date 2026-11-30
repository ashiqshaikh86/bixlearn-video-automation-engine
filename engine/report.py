"""Credit / cost tracker: CSV exports + a self-contained HTML dashboard (tracker/dashboard.html)."""
from __future__ import annotations

import csv
import html
import json
from datetime import datetime
from pathlib import Path


def _rows(con, sql, p=()):
    return [dict(r) for r in con.execute(sql, p).fetchall()]


def build_report(con, cfg: dict, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    usd = cfg["higgsfield"]["usd_per_credit"]
    gens = _rows(con, "SELECT * FROM generations ORDER BY id")
    eps = _rows(con, """
        SELECT e.*, COALESCE(SUM(CASE WHEN g.status='ok' THEN COALESCE(g.credits, g.est_credits) END),0) AS credits,
               SUM(CASE WHEN g.status='ok' THEN 1 ELSE 0 END) AS gens_ok,
               SUM(CASE WHEN g.status='failed' THEN 1 ELSE 0 END) AS gens_failed
        FROM episodes e LEFT JOIN generations g ON g.episode_id=e.id
        GROUP BY e.id ORDER BY e.created_at""")
    bals = _rows(con, "SELECT * FROM balances ORDER BY id")
    ok = [g for g in gens if g["status"] == "ok"]
    by_kind: dict[str, float] = {}
    by_model: dict[str, dict] = {}
    for g in ok:
        c = g["credits"] if g["credits"] is not None else (g["est_credits"] or 0)
        by_kind[g["kind"]] = round(by_kind.get(g["kind"], 0) + c, 2)
        m = by_model.setdefault(g["model"], {"model": g["model"], "count": 0, "credits": 0.0})
        m["count"] += 1
        m["credits"] = round(m["credits"] + c, 2)
    total = round(sum(by_kind.values()), 2)
    done = [e for e in eps if e["status"] == "done"]
    summary = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "episodes_total": len(eps),
        "episodes_done": len(done),
        "generations_ok": len(ok),
        "generations_failed": sum(1 for g in gens if g["status"] == "failed"),
        "generations_pending": sum(1 for g in gens if g["status"] == "pending"),
        "credits_total": total,
        "usd_total": round(total * usd, 2),
        "usd_per_credit": usd,
        "credits_by_kind": by_kind,
        "credits_by_model": sorted(by_model.values(), key=lambda m: -m["credits"]),
        "avg_credits_per_done_episode": round(sum(e["credits"] for e in done) / len(done), 1) if done else None,
        "latest_balance": bals[-1]["credits"] if bals else None,
        "estimated_credits_logged": sum(1 for g in ok if g["credits"] is None),
    }
    # CSVs
    gcsv = out_dir / "generations.csv"
    with open(gcsv, "w", newline="", encoding="utf-8") as f:
        cols = ["id", "episode_id", "kind", "model", "scene", "status", "est_credits", "credits", "job_id",
                "output_file", "output_url", "started_at", "finished_at", "error"]
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(gens)
    ecsv = out_dir / "episodes.csv"
    with open(ecsv, "w", newline="", encoding="utf-8") as f:
        cols = ["id", "title", "language", "format", "preset_key", "runtime_s", "final_duration_s", "status",
                "credits", "gens_ok", "gens_failed", "final_video", "thumbnail", "created_at"]
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for e in eps:
            w.writerow(e)
    dash = out_dir / "dashboard.html"
    dash.write_text(_html(summary, eps, gens, bals), encoding="utf-8")
    return {"summary": summary, "dashboard": str(dash), "csv": f"{ecsv} | {gcsv}"}


def _esc(x) -> str:
    return html.escape("" if x is None else str(x))


def _html(s: dict, eps: list, gens: list, bals: list) -> str:
    data = json.dumps({"episodes": [{"id": e["id"], "title": e["title"], "credits": e["credits"],
                                     "status": e["status"]} for e in eps]}, ensure_ascii=False)
    usd = s["usd_per_credit"]
    ep_rows = "".join(
        f"<tr><td class='mono'>{_esc(e['id'])}</td><td>{_esc(e['title'])}</td><td>{_esc(e['language'])}</td>"
        f"<td>{_esc(e['preset_key'])}</td><td class='num'>{_esc(e['final_duration_s'] or e['runtime_s'])}s</td>"
        f"<td><span class='st st-{_esc(e['status'])}'>{_esc(e['status'])}</span></td>"
        f"<td class='num'>{e['credits']:.1f}</td><td class='num'>${e['credits'] * usd:.2f}</td></tr>" for e in reversed(eps))
    gen_rows = "".join(
        f"<tr><td class='num'>{g['id']}</td><td class='mono'>{_esc(g['episode_id'])}</td><td>{_esc(g['kind'])}</td>"
        f"<td>{_esc(g['model'])}</td><td class='num'>{_esc(g['scene'])}</td>"
        f"<td><span class='st st-{_esc(g['status'])}'>{_esc(g['status'])}</span></td>"
        f"<td class='num'>{'' if g['credits'] is None else g['credits']}"
        f"{'' if g['credits'] is not None or g['est_credits'] is None else '<span class=est> ~' + str(g['est_credits']) + '</span>'}</td>"
        f"<td class='muted'>{_esc((g['finished_at'] or g['started_at'] or '')[:16].replace('T', ' '))}</td></tr>"
        for g in reversed(gens[-300:]))
    model_rows = "".join(f"<tr><td>{_esc(m['model'])}</td><td class='num'>{m['count']}</td>"
                         f"<td class='num'>{m['credits']:.1f}</td><td class='num'>${m['credits'] * usd:.2f}</td></tr>"
                         for m in s["credits_by_model"])
    kind_rows = "".join(f"<tr><td>{_esc(k)}</td><td class='num'>{v:.1f}</td><td class='num'>${v * usd:.2f}</td></tr>"
                        for k, v in sorted(s["credits_by_kind"].items(), key=lambda kv: -kv[1]))
    bal = "—" if s["latest_balance"] is None else f"{s['latest_balance']:,.0f}"
    avg = "—" if s["avg_credits_per_done_episode"] is None else f"{s['avg_credits_per_done_episode']:,.1f}"
    est_note = (f"<p class='note'>{s['estimated_credits_logged']} generation(s) use estimated credits "
                f"(marked ~) because no exact charge was recorded.</p>") if s["estimated_credits_logged"] else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>BixLearn Production Tracker</title>
<style>
:root{{color-scheme:light;--bg:#f6f6f8;--surface:#fff;--text:#191919;--muted:#666;--line:#e4e4ea;--bar:#257de0;
--ok:#0a7d24;--warn:#a86b00;--bad:#c62828;--chip:#eef0f6}}
@media (prefers-color-scheme:dark){{:root:not([data-theme=light]){{color-scheme:dark;--bg:#111214;--surface:#191919;
--text:#efefef;--muted:#9c9c9c;--line:#2c2d31;--bar:#338ced;--ok:#3fc25b;--warn:#e0a22e;--bad:#ef6a6a;--chip:#25262b}}}}
:root[data-theme=dark]{{color-scheme:dark;--bg:#111214;--surface:#191919;--text:#efefef;--muted:#9c9c9c;--line:#2c2d31;
--bar:#338ced;--ok:#3fc25b;--warn:#e0a22e;--bad:#ef6a6a;--chip:#25262b}}
*{{box-sizing:border-box}} body{{margin:0;background:var(--bg);color:var(--text);font:14px/1.45 system-ui,Segoe UI,sans-serif}}
main{{max-width:1200px;margin:0 auto;padding:24px 16px 48px}} h1{{font-size:22px;margin:0 0 4px}}
h2{{font-size:15px;margin:0 0 12px}} .muted,.note{{color:var(--muted)}} .note{{font-size:12px;margin:8px 0 0}}
.tiles{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:20px 0}}
.tile,.card{{background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:16px}}
.tile .k{{color:var(--muted);font-size:12px}} .tile .v{{font-size:26px;font-weight:650;margin-top:4px;font-variant-numeric:tabular-nums}}
.tile .s{{color:var(--muted);font-size:12px}} .grid2{{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-bottom:12px}}
@media (max-width:760px){{.grid2{{grid-template-columns:1fr}}}}
.card{{margin-bottom:12px;overflow:auto}} table{{border-collapse:collapse;width:100%;font-size:13px}}
th,td{{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line);white-space:nowrap}} th{{color:var(--muted);font-weight:600}}
.num{{text-align:right;font-variant-numeric:tabular-nums}} .mono{{font-family:ui-monospace,Consolas,monospace;font-size:12px}}
.st{{background:var(--chip);border-radius:99px;padding:2px 8px;font-size:12px}}
.st-done,.st-ok{{color:var(--ok)}} .st-failed{{color:var(--bad)}} .st-pending,.st-generating{{color:var(--warn)}}
.est{{color:var(--muted)}} #chart{{position:relative}} svg text{{fill:var(--muted);font-size:11px}}
.tip{{position:absolute;pointer-events:none;background:var(--surface);border:1px solid var(--line);border-radius:8px;
padding:6px 9px;font-size:12px;box-shadow:0 4px 14px rgba(0,0,0,.15);display:none;white-space:nowrap}}
</style></head><body><main>
<h1>BixLearn production tracker</h1>
<div class="muted">Higgsfield credits and estimated cost · updated {_esc(s['generated_at'].replace('T', ' '))} ·
${usd}/credit (edit in engine/config.json)</div>
<section class="tiles">
<div class="tile"><div class="k">Credits spent</div><div class="v">{s['credits_total']:,.1f}</div><div class="s">≈ ${s['usd_total']:,.2f}</div></div>
<div class="tile"><div class="k">Videos finished</div><div class="v">{s['episodes_done']}</div><div class="s">of {s['episodes_total']} episodes</div></div>
<div class="tile"><div class="k">Avg credits / finished video</div><div class="v">{avg}</div><div class="s">incl. thumbnail</div></div>
<div class="tile"><div class="k">Generations</div><div class="v">{s['generations_ok']}</div><div class="s">{s['generations_failed']} failed · {s['generations_pending']} pending</div></div>
<div class="tile"><div class="k">Latest balance</div><div class="v">{bal}</div><div class="s">credits</div></div>
</section>
<div class="card"><h2>Credits per episode</h2><div id="chart"></div>{est_note}</div>
<div class="grid2">
<div class="card"><h2>By type</h2><table><tr><th>Type</th><th class="num">Credits</th><th class="num">≈ USD</th></tr>{kind_rows}</table></div>
<div class="card"><h2>By model</h2><table><tr><th>Model</th><th class="num">Runs</th><th class="num">Credits</th><th class="num">≈ USD</th></tr>{model_rows}</table></div>
</div>
<div class="card"><h2>Episodes</h2><table><tr><th>ID</th><th>Title</th><th>Lang</th><th>Preset</th><th class="num">Length</th><th>Status</th><th class="num">Credits</th><th class="num">≈ USD</th></tr>{ep_rows}</table></div>
<div class="card"><h2>Generation log</h2><table><tr><th class="num">#</th><th>Episode</th><th>Type</th><th>Model</th><th class="num">Scene</th><th>Status</th><th class="num">Credits</th><th>When</th></tr>{gen_rows}</table></div>
</main>
<script>
const D={data};
(function(){{
  const el=document.getElementById('chart'); const eps=D.episodes;
  if(!eps.length){{el.innerHTML='<p class="muted">No episodes yet.</p>';return;}}
  const W=Math.max(el.clientWidth,320), H=240, L=44, B=28, T=10;
  const max=Math.max(1,...eps.map(e=>e.credits)); const nice=Math.pow(10,Math.floor(Math.log10(max)));
  const top=Math.ceil(max/nice)*nice; const bw=(W-L-8)/eps.length; const w=Math.max(3,Math.min(40,bw-2));
  let s=`<svg width="${{W}}" height="${{H}}" role="img" aria-label="Credits per episode">`;
  for(let i=0;i<=4;i++){{const y=T+(H-T-B)*(1-i/4);s+=`<line x1="${{L}}" x2="${{W}}" y1="${{y}}" y2="${{y}}" stroke="var(--line)"/><text x="${{L-6}}" y="${{y+4}}" text-anchor="end">${{(top*i/4).toFixed(top<10?1:0)}}</text>`;}}
  eps.forEach((e,i)=>{{const h=(H-T-B)*e.credits/top;const x=L+i*bw+(bw-w)/2;const y=H-B-h;
    s+=`<path d="M${{x}},${{H-B}}V${{y+Math.min(4,h)}}q0,-${{Math.min(4,h)}} ${{Math.min(4,w/2)}},-${{Math.min(4,h)}}H${{x+w-Math.min(4,w/2)}}q${{Math.min(4,w/2)}},0 ${{Math.min(4,w/2)}},${{Math.min(4,h)}}V${{H-B}}Z" fill="var(--bar)"/>`;
    s+=`<rect x="${{L+i*bw}}" y="${{T}}" width="${{bw}}" height="${{H-T-B}}" fill="transparent" data-i="${{i}}"/>`;}});
  s+=`<line x1="${{L}}" x2="${{W}}" y1="${{H-B}}" y2="${{H-B}}" stroke="var(--muted)"/></svg><div class="tip"></div>`;
  el.innerHTML=s; const tip=el.querySelector('.tip');
  el.querySelectorAll('rect[data-i]').forEach(r=>{{r.addEventListener('mousemove',ev=>{{const e=eps[+r.dataset.i];
    tip.innerHTML=`<b>${{e.id}}</b><br>${{e.title||''}}<br>${{e.credits.toFixed(1)}} credits · ${{e.status}}`;
    tip.style.display='block';const b=el.getBoundingClientRect();tip.style.left=(ev.clientX-b.left+12)+'px';tip.style.top=(ev.clientY-b.top-10)+'px';}});
    r.addEventListener('mouseleave',()=>tip.style.display='none');}});
}})();
</script></body></html>"""
