"""El Coquí Avisador agent loop, fully traced with Sentry Agent Tracing.

Span tree per run (what Sentry's Explore -> Agents view shows):

    invoke_agent CoquiAvisadorAgent          gen_ai.invoke_agent
    ├─ chat coqui-planner-1                  gen_ai.chat   (tokens, messages)
    ├─ execute_tool fetch_usgs_quakes        gen_ai.execute_tool
    │  └─ http.client GET earthquake.usgs.gov   (auto, from the SDK)
    ├─ chat coqui-planner-1
    ├─ execute_tool fetch_nws_alerts         (error span on timeout)
    ├─ execute_tool fetch_nws_alerts         (retry, fixed mode)
    └─ ...

Two modes ship side by side so the before/after is reproducible:
  --mode naive   the buggy v1 (re-fetches, raw GeoJSON in context,
                 silent NWS failure, no dedupe)
  --mode fixed   fetch once, summarized tool results, dedupe, retry
"""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

from . import tools
from .planner import MODEL, PROVIDER, SYSTEM_PROMPT, TOOL_DEFINITIONS, Planner, parts
from .tracing import Recorder, set_conversation

AGENT_NAME = "CoquiAvisadorAgent"
USER_ASK = ("¿Tembló en Puerto Rico? Revisa sismos USGS y alertas NWS "
            "y dame el resumen de hoy.")


def run_agent(mode: str, state_path: Path, simulate_nws_timeout: bool = True) -> dict:
    recorder = Recorder()
    conversation_id = f"coqui-{mode}-{uuid.uuid4().hex[:8]}"
    set_conversation(conversation_id)
    planner = Planner(mode)
    messages = [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": USER_ASK}]
    state = {"usgs_fetches": 0, "nws_attempted": False, "nws_done": False,
             "deduped": False, "brief_done": False, "new_count": 0}
    quakes: list[dict] = []
    alerts: list[dict] = []
    brief = ""
    totals = {"input_tokens": 0, "output_tokens": 0, "chat_calls": 0,
              "tool_calls": 0, "tool_errors": 0, "retries": 0}
    transcript: list[dict] = []
    started = time.perf_counter()
    nws_failures_left = 1 if simulate_nws_timeout else 0

    with recorder.span(f"invoke_agent {AGENT_NAME}", "gen_ai.invoke_agent", {
        "gen_ai.operation.name": "invoke_agent",
        "gen_ai.agent.name": AGENT_NAME,
        "gen_ai.conversation.id": conversation_id,
        "gen_ai.input.messages": parts(messages),
        "gen_ai.tool.definitions": json.dumps(TOOL_DEFINITIONS),
        "coqui.mode": mode,
    }) as agent_span:
        for _step in range(12):  # hard cap: an agent loop needs a budget
            # ---- model call -------------------------------------------
            with recorder.span(f"chat {MODEL}", "gen_ai.chat", {
                "gen_ai.operation.name": "chat",
                "gen_ai.provider.name": PROVIDER,
                "gen_ai.request.model": MODEL,
                "gen_ai.conversation.id": conversation_id,
                "gen_ai.input.messages": parts(messages),
                "gen_ai.tool.definitions": json.dumps(TOOL_DEFINITIONS),
            }) as chat_span:
                turn = planner.chat(messages, state)
                chat_span.set_attributes({
                    "gen_ai.response.id": turn["response_id"],
                    "gen_ai.response.model": MODEL,
                    "gen_ai.response.finish_reasons": json.dumps([turn["finish_reason"]]),
                    "gen_ai.usage.input_tokens": turn["input_tokens"],
                    "gen_ai.usage.output_tokens": turn["output_tokens"],
                    "gen_ai.output.messages": parts(
                        [{"role": "assistant", "content": turn["output_text"]}]),
                })
            totals["input_tokens"] += turn["input_tokens"]
            totals["output_tokens"] += turn["output_tokens"]
            totals["chat_calls"] += 1
            decision = turn["decision"]
            transcript.append({"role": "assistant", "content": decision.get(
                "reasoning", decision.get("text", "")),
                "tool_call": decision.get("tool")})

            if decision["type"] == "final":
                if mode == "naive":
                    # v1 composes from whatever is in context: duplicates
                    # included, alerts possibly missing without a word.
                    brief = tools.compose_brief(quakes, alerts, len(quakes))
                break

            # ---- tool call --------------------------------------------
            name, args = decision["tool"], decision["arguments"]
            needs_retry = False
            totals["tool_calls"] += 1
            with recorder.span(f"execute_tool {name}", "gen_ai.execute_tool", {
                "gen_ai.operation.name": "execute_tool",
                "gen_ai.tool.name": name,
                "gen_ai.tool.description": next(
                    t["description"] for t in TOOL_DEFINITIONS if t["name"] == name),
                "gen_ai.tool.call.arguments": json.dumps(args),
                "gen_ai.conversation.id": conversation_id,
            }) as tool_span:
                try:
                    result_text, note = _execute(
                        name, mode, state, state_path,
                        quakes, alerts, nws_failures_left)
                    if name == "fetch_nws_alerts" and nws_failures_left:
                        nws_failures_left -= 1
                    if name == "compose_brief":
                        brief = result_text
                    tool_span.set_attribute("gen_ai.tool.call.result",
                                            result_text[:2000])
                    tool_span.set_attribute("coqui.result_chars", len(result_text))
                    tool_span.set_attribute("coqui.note", note)
                    transcript.append({"role": "tool", "tool": name,
                                       "content": note})
                    messages.append({"role": "tool", "content": result_text})
                    messages.append({"role": "assistant",
                                     "content": f"Tool {name} returned."})
                except tools.ToolError as exc:
                    totals["tool_errors"] += 1
                    tool_span.set_error(exc.error_type, str(exc))
                    tool_span.set_attribute("gen_ai.tool.call.result",
                                            f"ERROR {exc.error_type}: {exc}")
                    tool_span.set_attribute("coqui.result_chars", 0)
                    if name == "fetch_nws_alerts":
                        nws_failures_left = max(0, nws_failures_left - 1)
                        state["nws_attempted"] = True
                    if mode == "naive":
                        # THE SILENT FAILURE: v1 swallows the error and the
                        # brief will claim "sin alertas" without checking.
                        transcript.append({"role": "tool", "tool": name,
                                           "content": f"⚠️ {exc} — v1 lo ignora"})
                        messages.append({"role": "tool",
                                         "content": "No alerts found."})
                    else:
                        # Fixed: surface the error; retry as a SIBLING span
                        # below so the error span's duration stays honest.
                        needs_retry = True
                        transcript.append({"role": "tool", "tool": name,
                                           "content": f"⚠️ {exc} — reintentando…"})
                        messages.append({"role": "tool",
                                         "content": f"ERROR {exc.error_type}: {exc}. Retry."})

            if needs_retry:
                totals["retries"] += 1
                totals["tool_calls"] += 1
                time.sleep(0.3)  # backoff
                with recorder.span(f"execute_tool {name} (retry)",
                                   "gen_ai.execute_tool", {
                    "gen_ai.operation.name": "execute_tool",
                    "gen_ai.tool.name": name,
                    "gen_ai.tool.call.arguments": json.dumps(args),
                    "gen_ai.conversation.id": conversation_id,
                    "coqui.retry_of": name,
                }) as retry_span:
                    raw = tools.fetch_nws_alerts(simulate_timeout=False)
                    alerts[:] = tools.summarize_alerts(raw)
                    state["nws_done"] = True
                    result_text = json.dumps(alerts)
                    retry_span.set_attribute("gen_ai.tool.call.result",
                                             result_text[:2000])
                    retry_span.set_attribute("coqui.result_chars",
                                             len(result_text))
                transcript.append({"role": "tool", "tool": name,
                                   "content": f"✅ retry OK: {len(alerts)} alerta(s)"})
                messages.append({"role": "tool", "content": result_text})

        agent_span.set_attributes({
            "gen_ai.usage.input_tokens": totals["input_tokens"],
            "gen_ai.usage.output_tokens": totals["output_tokens"],
            "gen_ai.output.messages": parts(
                [{"role": "assistant", "content": brief}]),
            "coqui.chat_calls": totals["chat_calls"],
            "coqui.tool_calls": totals["tool_calls"],
            "coqui.tool_errors": totals["tool_errors"],
            "coqui.retries": totals["retries"],
            "coqui.usgs_fetches": state["usgs_fetches"],
        })

    return {
        "mode": mode,
        "conversation_id": conversation_id,
        "trace_id": recorder.trace_id,
        "duration_ms": round((time.perf_counter() - started) * 1000, 1),
        "totals": totals,
        "usgs_fetches": state["usgs_fetches"],
        "quakes_found": len(quakes),
        "alerts_found": len(alerts),
        "new_count": state["new_count"] if mode == "fixed" else len(quakes),
        "brief": brief,
        "transcript": transcript,
        "spans": recorder.finalize(),
    }


def _execute(name, mode, state, state_path, quakes, alerts, nws_failures_left):
    """Run one tool. Returns (text_for_context, human_note)."""
    if name == "fetch_usgs_quakes":
        state["usgs_fetches"] += 1
        raw = tools.fetch_usgs_quakes()
        summarized = tools.summarize_quakes(raw)
        if mode == "naive":
            quakes[:] = summarized
            # BUG: the entire raw GeoJSON goes into the model context.
            return json.dumps(raw), (f"{len(summarized)} sismos "
                                     f"(GeoJSON crudo: {len(json.dumps(raw)):,} chars)")
        quakes[:] = summarized
        return json.dumps(summarized), f"{len(summarized)} sismos resumidos"

    if name == "fetch_nws_alerts":
        state["nws_attempted"] = True
        raw = tools.fetch_nws_alerts(simulate_timeout=nws_failures_left > 0)
        summarized = tools.summarize_alerts(raw)
        alerts[:] = summarized
        state["nws_done"] = True
        if mode == "naive":
            return json.dumps(raw), f"{len(summarized)} alerta(s) (crudo)"
        return json.dumps(summarized), f"{len(summarized)} alerta(s) resumidas"

    if name == "dedupe_against_state":
        items = quakes + alerts
        new, old = tools.dedupe_against_state(items, state_path)
        state["deduped"] = True
        state["new_count"] = len(new)
        return (json.dumps({"new": len(new), "already_seen": len(old)}),
                f"{len(new)} nuevos, {len(old)} ya vistos")

    if name == "compose_brief":
        state["brief_done"] = True
        brief = tools.compose_brief(quakes, alerts, state["new_count"])
        return brief, "resumen compuesto"

    raise tools.ToolError("unknown_tool", f"No tool named {name}")
