"""The local planner that plays the 'model' role — no paid LLM API.

`coqui-planner-1` is a deterministic rule-based planner running on-device.
It receives the same message list a real LLM would (system prompt, user ask,
tool results appended verbatim) and decides the next tool call. Token usage
is estimated from the actual serialized messages (chars/4, the standard
rough heuristic), so when naive mode stuffs raw GeoJSON into context, the
token counts in the trace are honestly huge — that is the bug the traces
expose. Swap `Planner.chat()` for any real model API and nothing else
changes: the Sentry instrumentation wraps the call either way.
"""
from __future__ import annotations

import json
import time
import uuid

MODEL = "coqui-planner-1"
PROVIDER = "local"

SYSTEM_PROMPT = (
    "You are El Coquí Avisador, a Puerto Rico hazard-watch agent. "
    "Check USGS earthquakes and NWS alerts, dedupe against state, and "
    "compose a short Spanish brief. Never claim early warning."
)

TOOL_DEFINITIONS = [
    {"name": "fetch_usgs_quakes", "description": "USGS M>=2.5 quakes, PR box, 7 days",
     "parameters": {"days": "int", "min_magnitude": "float"}},
    {"name": "fetch_nws_alerts", "description": "Active NWS alerts for Puerto Rico",
     "parameters": {}},
    {"name": "dedupe_against_state", "description": "Split items into new vs already seen",
     "parameters": {"items": "list"}},
    {"name": "compose_brief", "description": "Compose the Spanish morning brief",
     "parameters": {"quakes": "list", "alerts": "list", "new_count": "int"}},
]


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def parts(messages: list[dict]) -> str:
    """Sentry gen_ai message format: [{role, parts:[{type, content}]}]."""
    return json.dumps([
        {"role": m["role"], "parts": [{"type": "text", "content": m["content"][:2000]}]}
        for m in messages
    ])


class Planner:
    """Decides the next step from what is already in the conversation."""

    def __init__(self, mode: str):
        self.mode = mode  # "naive" (the buggy v1) or "fixed"

    def chat(self, messages: list[dict], state: dict) -> dict:
        """One 'model call'. Returns a tool_call decision or the final answer."""
        time.sleep(0.05)  # local inference is fast, but not free
        input_tokens = estimate_tokens(json.dumps(messages))
        decision = self._decide(state)
        output_text = json.dumps(decision)
        return {
            "decision": decision,
            "response_id": f"chatcmpl-{uuid.uuid4().hex[:12]}",
            "finish_reason": "tool_calls" if decision["type"] == "tool_call" else "stop",
            "input_tokens": input_tokens,
            "output_tokens": estimate_tokens(output_text),
            "output_text": output_text,
        }

    def _decide(self, s: dict) -> dict:
        # --- naive v1: the bugs the traces caught -------------------------
        # 1) "Freshness check": re-fetches USGS before every other step
        #    because it never records that it already has the data.
        # 2) Raw GeoJSON tool results go straight into context (token bloat).
        # 3) A failed NWS call is treated as "no alerts" (silent failure).
        # 4) No dedupe: yesterday's quakes are announced as news again.
        if self.mode == "naive":
            if s["usgs_fetches"] == 0:
                return self._call("fetch_usgs_quakes", {"days": 7, "min_magnitude": 2.5},
                                  "I need the latest earthquakes for Puerto Rico.")
            if not s["nws_attempted"]:
                return self._call("fetch_nws_alerts", {},
                                  "Quakes loaded. Now checking NWS alerts.")
            if s["usgs_fetches"] < 3:
                return self._call("fetch_usgs_quakes", {"days": 7, "min_magnitude": 2.5},
                                  "Let me re-check USGS to be sure nothing changed.")
            return {"type": "final",
                    "text": "Brief composed from the data in context."}

        # --- fixed: fetch once, summarize, dedupe, retry ------------------
        if s["usgs_fetches"] == 0:
            return self._call("fetch_usgs_quakes", {"days": 7, "min_magnitude": 2.5},
                              "I need the latest earthquakes for Puerto Rico.")
        if not s["nws_done"]:
            return self._call("fetch_nws_alerts", {},
                              "Quakes summarized. Now checking NWS alerts.")
        if not s["deduped"]:
            return self._call("dedupe_against_state", {"items": "quakes+alerts"},
                              "Both feeds in. Deduping against yesterday's state.")
        if not s["brief_done"]:
            return self._call("compose_brief", {"new_count": s["new_count"]},
                              "Only new items matter. Composing the brief.")
        return {"type": "final", "text": "Brief delivered. ¡Coquí!"}

    @staticmethod
    def _call(name: str, arguments: dict, reasoning: str) -> dict:
        return {"type": "tool_call", "tool": name,
                "arguments": arguments, "reasoning": reasoning}
