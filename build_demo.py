"""Build demo/index.html from runs/naive.json + runs/fixed.json.

The waterfall is drawn from the exact span tree the agent sent to Sentry
(mirrored by the local recorder), so the demo works with or without a DSN.
When SENTRY_ORG/SENTRY_PROJECT are set, each run links to its real trace.
"""
from __future__ import annotations

import html
import json
from pathlib import Path

ROOT = Path(__file__).parent
OP_COLORS = {"gen_ai.invoke_agent": "#2ee6a8", "gen_ai.chat": "#ffd166",
             "gen_ai.execute_tool": "#4cc9f0"}


def waterfall(run: dict) -> str:
    spans = run["spans"]
    total = max((s["start_offset_ms"] + (s["duration_ms"] or 0)) for s in spans) or 1
    depth = {}
    rows = []
    for s in spans:
        depth[s["id"]] = depth.get(s["parent_id"], -1) + 1
        left = s["start_offset_ms"] / total * 100
        width = max((s["duration_ms"] or 0) / total * 100, 0.6)
        color = "#ff5d73" if s["status"] == "error" else OP_COLORS.get(s["op"], "#9aa")
        attrs = s["attributes"]
        detail = ""
        if s["op"] == "gen_ai.chat":
            detail = (f"in {attrs.get('gen_ai.usage.input_tokens', '?'):,} tok · "
                      f"out {attrs.get('gen_ai.usage.output_tokens', '?')} tok")
        elif s["op"] == "gen_ai.execute_tool":
            detail = f"{attrs.get('coqui.result_chars', '?')} chars"
            if s["status"] == "error":
                detail += f" · ⚠️ {attrs.get('error.type', 'error')}"
        rows.append(
            f'<div class="span" style="padding-left:{depth[s["id"]] * 22}px">'
            f'<span class="sname">{html.escape(s["name"])}</span>'
            f'<span class="sdetail">{html.escape(str(detail))}</span>'
            f'<span class="sdur">{s["duration_ms"]} ms</span>'
            f'<div class="track"><div class="bar" style="left:{left:.2f}%;'
            f'width:{width:.2f}%;background:{color}"></div></div></div>')
    return "\n".join(rows)


def card(run: dict, title: str, css: str) -> str:
    t = run["totals"]
    trace_link = (f'<a href="{run["sentry_trace_url"]}">Ver trace en Sentry ↗</a>'
                  if run.get("sentry_trace_url")
                  else '<span class="muted">Trace ID: '
                       f'{html.escape(run["trace_id"] or "—")} '
                       '(configura SENTRY_DSN para verlo en Sentry)</span>')
    transcript = "\n".join(
        f'<div class="msg {m["role"]}"><b>{m["role"]}</b> '
        f'{html.escape(m["content"])}</div>' for m in run["transcript"])
    return f"""
<section class="card {css}">
  <h2>{title}</h2>
  <div class="metrics">
    <div><b>{t['input_tokens']:,}</b><span>input tokens</span></div>
    <div><b>{t['chat_calls']}</b><span>model calls</span></div>
    <div><b>{t['tool_calls']}</b><span>tool calls</span></div>
    <div><b>{run['usgs_fetches']}×</b><span>USGS fetches</span></div>
    <div><b>{t['tool_errors']}</b><span>tool errors</span></div>
    <div><b>{run['duration_ms']:,} ms</b><span>total</span></div>
  </div>
  <h3>Trace waterfall <small>(mismo árbol que recibe Sentry)</small></h3>
  {waterfall(run)}
  <p>{trace_link}</p>
  <details><summary>Conversación del agente</summary>{transcript}</details>
  <h3>Brief entregado</h3>
  <pre>{html.escape(run['brief'])}</pre>
</section>"""


def build() -> None:
    naive = json.loads((ROOT / "runs" / "naive.json").read_text())
    fixed = json.loads((ROOT / "runs" / "fixed.json").read_text())
    n, f = naive["totals"], fixed["totals"]
    pct = (n["input_tokens"] - f["input_tokens"]) / n["input_tokens"] * 100
    page = f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>🐸 El Coquí Avisador × Sentry Agent Tracing</title>
<style>
 body{{margin:0;font-family:system-ui,sans-serif;background:#04140f;color:#e8fff5;
  background-image:radial-gradient(900px 500px at 80% -10%,#0b3d2a,transparent),
  radial-gradient(700px 400px at 0% 110%,#07304a,transparent)}}
 header{{text-align:center;padding:2.5rem 1rem 1rem}}
 h1{{font-size:2.2rem;margin:.2rem}} .sub{{color:#9fe8c9;max-width:760px;margin:auto}}
 .hero{{display:flex;gap:1rem;justify-content:center;flex-wrap:wrap;margin:1.5rem}}
 .hero div{{background:#0a2a1e;border:1px solid #2ee6a855;border-radius:16px;
  padding:1rem 1.4rem;text-align:center}} .hero b{{font-size:1.8rem;color:#2ee6a8}}
 .grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));
  gap:1.2rem;padding:1rem;max-width:1400px;margin:auto}}
 .card{{background:#071f16;border:1px solid #ffffff22;border-radius:18px;padding:1.2rem}}
 .card.naive{{border-color:#ff5d7366}} .card.fixed{{border-color:#2ee6a866}}
 .metrics{{display:grid;grid-template-columns:repeat(3,1fr);gap:.6rem}}
 .metrics div{{background:#ffffff0d;border-radius:12px;padding:.6rem;text-align:center}}
 .metrics b{{display:block;font-size:1.25rem}} .metrics span{{color:#9fe8c9;font-size:.78rem}}
 .span{{margin:.45rem 0}} .sname{{font-weight:600;font-size:.9rem}}
 .sdetail{{color:#ffd166;font-size:.8rem;margin-left:.5rem}}
 .sdur{{float:right;color:#9fe8c9;font-size:.8rem}}
 .track{{position:relative;height:10px;background:#ffffff14;border-radius:5px;margin-top:3px}}
 .bar{{position:absolute;height:10px;border-radius:5px}}
 pre{{white-space:pre-wrap;background:#04140f;border-radius:12px;padding:1rem}}
 .msg{{margin:.4rem 0;padding:.5rem .7rem;border-radius:10px;background:#ffffff0d;font-size:.9rem}}
 .msg.tool{{background:#4cc9f01f}} a{{color:#4cc9f0}} .muted{{color:#9fe8c9;font-size:.85rem}}
 footer{{text-align:center;color:#9fe8c9;padding:2rem;font-size:.85rem}}
</style></head><body>
<header>
 <div style="font-size:3rem">🐸</div>
 <h1>El Coquí Avisador × Sentry Agent Tracing</h1>
 <p class="sub">Un agente que vigila sismos USGS y alertas NWS de Puerto Rico.
 La v1 funcionaba… y quemaba tokens en silencio. Los traces lo delataron.</p>
 <div class="hero">
  <div><b>{n['input_tokens']:,}</b><br>tokens v1 (naive)</div>
  <div><b>{f['input_tokens']:,}</b><br>tokens fixed</div>
  <div><b>−{pct:.1f}%</b><br>desperdicio eliminado</div>
 </div>
</header>
<main class="grid">
 {card(naive, "😬 v1 naive — lo que los traces encontraron", "naive")}
 {card(fixed, "✅ fixed — fetch una vez, resumen, dedupe, retry", "fixed")}
</main>
<footer>Datos reales USGS/NWS · planner local sin API paga · spans gen_ai.* vía sentry-sdk ·
Informativo, no alerta temprana. ¡Coquí!</footer>
</body></html>"""
    (ROOT / "demo").mkdir(exist_ok=True)
    (ROOT / "demo" / "index.html").write_text(page)


if __name__ == "__main__":
    build()
    print("demo/index.html built")
