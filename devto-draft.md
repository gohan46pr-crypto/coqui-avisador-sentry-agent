<!-- DRAFT — do not publish until Eduardo tests/approves.
     Placeholders to fill: [REPO_URL], [VIDEO_URL], Sentry screenshots
     (Explore → Agents waterfall naive vs fixed, Conversations row),
     final token numbers from the DSN run. Tag: #sentrychallenge -->

---
title: "My agent said 'no alerts.' Sentry's trace showed 5 — debugging El Coquí Avisador with Agent Tracing"
published: false
tags: sentrychallenge, ai, python, puertorico
---

*This is a submission for the [Sentry Agent Tracing Challenge](https://dev.to/challenges/sentry-2026-12-02).*

## What is the agent?

**El Coquí Avisador** (the coquí is Puerto Rico's tiny singing frog) is an
agent that watches the island's two free public hazard feeds — USGS
earthquakes and NWS weather alerts — and delivers one short Spanish brief
each morning: what shook, what's active, what's new since yesterday.

It grew out of an OpenClaw skill I built earlier this month (credited below);
for this challenge I rebuilt it as a standalone Python agent with four tools
(`fetch_usgs_quakes`, `fetch_nws_alerts`, `dedupe_against_state`,
`compose_brief`) and traced every run with Sentry.

**No paid LLM API:** the "model" is `coqui-planner-1`, a deterministic local
planner that receives the same message list a real model would. Token usage
is estimated from the actual serialized messages (chars/4), so when the
agent stuffs raw GeoJSON into context, the token counts are honestly huge.
Swap in any model API and the instrumentation doesn't change.

## How I traced it

Manual instrumentation with `sentry-sdk` 3.1.0 and the `gen_ai.*` span
conventions, so Sentry's Agents view recognizes everything:

| Span | Op | Carries |
|---|---|---|
| `invoke_agent CoquiAvisadorAgent` | `gen_ai.invoke_agent` | input/output messages, tool definitions, total tokens, mode, tool/error/retry counters |
| `chat coqui-planner-1` | `gen_ai.chat` | messages (`{role, parts}`), model, finish reason, input/output tokens |
| `execute_tool <name>` | `gen_ai.execute_tool` | tool name, arguments, result, result size; failures set error status + `error.type` |
| `http.client` | auto | every USGS/NWS request, under the tool that made it |

`set_conversation_id()` per run puts each morning brief in **Conversations**.
Chat spans close before tools run, so model latency never absorbs API time.

[SCREENSHOT: Sentry Explore → Agents, naive trace waterfall]
[SCREENSHOT: Conversations row]

## How it performs — and what went wrong

The first version *worked*. The brief arrived, the quakes were right. The
traces told a different story. Same morning, same live data, two modes:

| | v1 `naive` | `fixed` |
|---|---|---|
| Input tokens | **15,368** | **3,213** |
| USGS fetches | 3× | 1× |
| Tool errors | 1 (swallowed) | 1 (retried ✅) |
| Alerts in brief | **"Sin alertas" ❌** | **5 real alerts ✅** |
| Duration | ~2.1 s | ~3.0 s |

Three bugs, all visible in one waterfall:

1. **Token bloat.** v1 appended the *entire raw USGS GeoJSON* (7,530 chars)
   to the conversation — three times. Each `chat` span's
   `gen_ai.usage.input_tokens` climbed: 87 → 2,215 → 2,227 → 4,355 → 6,484.
   The model was re-reading the same earthquake catalog on every step.
2. **Redundant tool calls.** A "freshness check" re-fetched USGS before
   every step because the agent never recorded that it already had the
   data. Three identical `execute_tool fetch_usgs_quakes` spans, ~600 ms
   each, for zero new information.
3. **A silent failure with real consequences.** The NWS call timed out
   (fault-injected so it's reproducible — disclosed in the README). v1
   caught the error, wrote "No alerts found" into context, and the brief
   confidently announced *"Sin alertas NWS activas"* while five alerts —
   Coastal Flood Advisory, High Surf Advisory, Rip Current Statement among
   them — were actually active over Puerto Rico. In stdout logs this run
   looked perfect. In the trace, the red error span was impossible to miss.

## How I fixed it

- **Summarize tool results before context:** one compact line per quake
  (1,026 chars instead of 7,530). The model never sees raw GeoJSON again.
- **Fetch once, remember it:** state flags replace the freshness re-check.
- **Dedupe against yesterday:** only new quakes/alerts are announced.
- **Surface errors and retry:** the failed tool span stays red in the
  trace, the error goes back into context, and a sibling
  `execute_tool fetch_nws_alerts (retry)` span shows the recovery. The
  brief now lists the 5 alerts it used to hide.

Result: **−79.1% input tokens**, one USGS fetch, and a brief that tells the
truth. The fixed run is ~0.9 s slower — that's the honest cost of the retry
backoff, and the trace shows exactly where it went.

[SCREENSHOT: fixed trace waterfall with red error span + retry]

## Bonus

- **Wasted tokens:** 12,155 of 15,368 input tokens (79.1%) were the agent
  re-reading its own tool output.
- **Broken tool call:** the NWS timeout above — found, retried, verified in
  the trace.
- **Conversations:** each run is one conversation, so a week of briefs is a
  week of comparable rows.

## Demo

[VIDEO_URL] · Code: [REPO_URL]

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python run.py   # naive + fixed; SENTRY_DSN=... to send traces
```

## Credits & disclosures

Built with AI assistance (Muse). Prior work: my El Coquí Avisador OpenClaw
skill (same USGS/NWS feeds and Spanish brief). Data: USGS + NWS public
feeds, informational only — this is not earthquake early warning.
