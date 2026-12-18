"""Sentry Agent Tracing setup + a local span recorder.

Every span is sent to Sentry with the gen_ai.* conventions Sentry's Agents
view understands (gen_ai.invoke_agent / gen_ai.chat / gen_ai.execute_tool),
and mirrored into a local recorder so the demo page can draw the exact same
waterfall even before a real DSN is configured.

Set SENTRY_DSN to send traces to a real Sentry project (free Developer plan
includes Agent Tracing). Without it the SDK runs as a no-op and the local
recorder still captures everything.
"""
from __future__ import annotations

import os
import time
import uuid
from contextlib import contextmanager

import sentry_sdk
from sentry_sdk import ai as sentry_ai


def init_sentry() -> bool:
    """Init the SDK. Returns True when a real DSN is configured."""
    dsn = os.environ.get("SENTRY_DSN") or None
    sentry_sdk.init(
        dsn=dsn,
        traces_sample_rate=1.0,
        environment=os.environ.get("SENTRY_ENVIRONMENT", "challenge-demo"),
        release="coqui-avisador-agent@1.0.0",
        # We instrument gen_ai spans by hand; auto HTTP spans still show up
        # as http.client children and are genuinely useful.
    )
    return dsn is not None


def set_conversation(conversation_id: str) -> None:
    try:
        sentry_ai.set_conversation_id(conversation_id)
    except Exception:
        pass


class Recorder:
    """Local mirror of the span tree, for metrics + the demo waterfall."""

    def __init__(self) -> None:
        self.spans: list[dict] = []
        self._stack: list[str] = []
        self.trace_id: str | None = None

    @contextmanager
    def span(self, name: str, op: str, attributes: dict | None = None):
        record = {
            "id": uuid.uuid4().hex[:16],
            "parent_id": self._stack[-1] if self._stack else None,
            "name": name,
            "op": op,
            "attributes": dict(attributes or {}),
            "status": "ok",
            "start_offset_ms": None,
            "duration_ms": None,
        }
        attrs = {"sentry.op": op, **record["attributes"]}
        start = time.perf_counter()
        self._stack.append(record["id"])
        try:
            with sentry_sdk.start_span(name=name, attributes=attrs) as sentry_span:
                if self.trace_id is None:
                    # With a real DSN this is Sentry's trace id (for the URL);
                    # no-op mode reuses one id, so mint our own per run.
                    self.trace_id = (getattr(sentry_span, "trace_id", None)
                                     if os.environ.get("SENTRY_DSN")
                                     else uuid.uuid4().hex)
                handle = _SpanHandle(record, sentry_span)
                try:
                    yield handle
                except Exception:
                    record["status"] = "error"
                    try:
                        sentry_span.status = "error"
                    except Exception:
                        pass
                    raise
                if record["status"] == "error":
                    try:
                        sentry_span.status = "error"
                    except Exception:
                        pass
        finally:
            self._stack.pop()
            record["duration_ms"] = round((time.perf_counter() - start) * 1000, 2)
            self.spans.append(record)

    def finalize(self) -> list[dict]:
        """Order spans by start time and compute waterfall offsets."""
        ordered = sorted(self.spans, key=lambda s: s["_start"])
        t0 = ordered[0]["_start"] if ordered else 0.0
        for s in ordered:
            s["start_offset_ms"] = round((s["_start"] - t0) * 1000, 2)
            del s["_start"]
        return ordered


class _SpanHandle:
    def __init__(self, record: dict, sentry_span) -> None:
        self._record = record
        self._sentry_span = sentry_span
        record["_start"] = time.perf_counter()

    def set_attribute(self, key: str, value) -> None:
        self._record["attributes"][key] = value
        try:
            self._sentry_span.set_attribute(key, value)
        except Exception:
            pass

    def set_attributes(self, values: dict) -> None:
        for k, v in values.items():
            self.set_attribute(k, v)

    def set_error(self, error_type: str, message: str) -> None:
        self._record["status"] = "error"
        self.set_attribute("error.type", error_type)
        self.set_attribute("sentry.status.message", message)
