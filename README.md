# 🐸 El Coquí Avisador Agent × Sentry Agent Tracing

An AI agent that watches Puerto Rico's two free public hazard feeds —
**USGS earthquakes** and **NWS weather alerts** — and delivers a short
Spanish morning brief. Built for the DEV **Sentry Agent Tracing Challenge**
(deadline Dec 27, 2026, 11:59 p.m. PST).

The v1 agent worked. It also burned **15,368 input tokens** per run, fetched
USGS three times, and — worst — silently reported *"Sin alertas NWS
activas"* ("no active alerts") when the NWS call had actually timed out
while **5 real alerts were active**. Sentry traces exposed all three bugs.
The fixed agent uses **3,213 input tokens (−79.1%)**, fetches once, dedupes,
and retries the broken tool call.

## Run it

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python run.py            # naive + fixed, writes runs/*.json + demo
open demo/index.html               # waterfall + before/after metrics
```

Send real traces to Sentry (free Developer plan includes Agent Tracing):

```bash
SENTRY_DSN=https://...@o....ingest.sentry.io/... \
SENTRY_ORG=your-org SENTRY_PROJECT=your-project \
.venv/bin/python run.py
# then: Sentry → Explore → Agents / Conversations
```

No DSN? The SDK runs as a no-op and a local recorder mirrors the exact span
tree into `runs/*.json` and the demo waterfall, so everything still works.

## How it's traced

Manual instrumentation with `sentry-sdk` 3.1.0 and the `gen_ai.*` span
conventions Sentry's Agents view understands:

```
invoke_agent CoquiAvisadorAgent        gen_ai.invoke_agent
├─ chat coqui-planner-1                gen_ai.chat (messages, tokens)
├─ execute_tool fetch_usgs_quakes      gen_ai.execute_tool
│  └─ http.client GET earthquake.usgs.gov   (auto)
├─ chat coqui-planner-1
├─ execute_tool fetch_nws_alerts       ⚠️ error span (timeout)
├─ execute_tool fetch_nws_alerts (retry)
├─ execute_tool dedupe_against_state
└─ execute_tool compose_brief
```

- `gen_ai.input/output.messages` in Sentry `{role, parts}` format,
  `gen_ai.usage.input/output_tokens`, `gen_ai.tool.definitions`,
  `gen_ai.tool.call.arguments/result`, `error.type` + `sentry.status.message`
  on failed tools, `set_conversation_id()` per run for Conversations.
- Chat spans close **before** tools run, so model latency never absorbs
  external API time.

## Honest notes

- **No paid LLM API.** `coqui-planner-1` is a deterministic local planner
  that receives the same message list a real model would; token usage is
  estimated from the actual serialized messages (chars/4). Swap
  `Planner.chat()` for any model API — the instrumentation doesn't change.
- **Fault injection is disclosed:** the first NWS call raises a simulated
  timeout (`--no-fault-injection` disables it) so the broken-tool-call +
  retry path is reproducible. USGS/NWS data itself is live and real, with a
  captured snapshot as offline fallback.
- Informational only, links to USGS/NWS. **Not** early warning: USGS
  publishes minutes after a quake.
- Built with AI assistance (Muse), disclosed in the DEV submission.
  Prior work credited: El Coquí Avisador OpenClaw skill (same feeds/brief).

## Files

- `coqui_agent/agent.py` — agent loop, naive vs fixed modes, span tree
- `coqui_agent/planner.py` — local planner + token estimation
- `coqui_agent/tools.py` — USGS/NWS tools, summarizers, dedupe, brief
- `coqui_agent/tracing.py` — Sentry init + local span recorder
- `run.py` — CLI, metrics, before/after report
- `build_demo.py` + `demo/index.html` — visual waterfall demo
- `devto-draft.md`, `video-script.md` — submission drafts (not published)
