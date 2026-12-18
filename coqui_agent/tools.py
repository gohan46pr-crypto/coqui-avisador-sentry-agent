"""Real tools the agent calls: USGS earthquakes + NWS alerts for Puerto Rico.

Both feeds are free and keyless. A bundled snapshot (real data captured
2026-12-18) is the offline fallback so the demo never dies on stage.
"""
from __future__ import annotations

import json
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

PR_BOX = {"minlatitude": 17.7, "maxlatitude": 18.7,
          "minlongitude": -67.6, "maxlongitude": -65.0}
SNAPSHOT = Path(__file__).with_name("snapshot.json")
USER_AGENT = "coqui-avisador-agent/1.0 (dev.to Sentry Agent Tracing Challenge)"


class ToolError(Exception):
    def __init__(self, error_type: str, message: str):
        super().__init__(message)
        self.error_type = error_type


def _get_json(url: str, timeout: float = 15.0) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                                "Accept": "application/geo+json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_usgs_quakes(days: int = 7, min_magnitude: float = 2.5) -> dict:
    """Raw USGS GeoJSON for the Puerto Rico bounding box."""
    start = (datetime.now(timezone.utc) - timedelta(days=days)).date().isoformat()
    url = (
        "https://earthquake.usgs.gov/fdsnws/event/1/query?format=geojson"
        f"&starttime={start}&minmagnitude={min_magnitude}&orderby=time"
        + "".join(f"&{k}={v}" for k, v in PR_BOX.items())
    )
    try:
        data = _get_json(url)
        data["_source"] = "live"
        return data
    except Exception as exc:  # offline fallback: real snapshot, disclosed
        snap = json.loads(SNAPSHOT.read_text())
        snap["_source"] = f"snapshot (live fetch failed: {type(exc).__name__})"
        return snap["usgs"]


def fetch_nws_alerts(simulate_timeout: bool = False) -> dict:
    """Active NWS alerts for Puerto Rico. Fault injection is opt-in and
    disclosed: the first call raises a timeout so the trace shows a real
    broken tool call and the retry that fixes it."""
    if simulate_timeout:
        raise ToolError("timeout", "api.weather.gov did not respond within 10s (simulated)")
    try:
        data = _get_json("https://api.weather.gov/alerts/active?area=PR")
        data["_source"] = "live"
        return data
    except Exception as exc:
        snap = json.loads(SNAPSHOT.read_text())
        snap["_source"] = f"snapshot (live fetch failed: {type(exc).__name__})"
        return snap["nws"]


def summarize_quakes(raw: dict, limit: int = 5) -> list[dict]:
    """The fix for token bloat: one compact line per quake, not raw GeoJSON."""
    out = []
    for f in raw.get("features", [])[:limit]:
        p = f["properties"]
        when = datetime.fromtimestamp(p["time"] / 1000, tz=timezone.utc)
        out.append({
            "id": f["id"], "mag": p["mag"], "place": p["place"],
            "time_utc": when.strftime("%Y-%m-%d %H:%M UTC"),
            "tsunami": bool(p.get("tsunami")), "url": p["url"],
        })
    return out


def summarize_alerts(raw: dict, limit: int = 5) -> list[dict]:
    out = []
    for f in raw.get("features", [])[:limit]:
        p = f["properties"]
        out.append({
            "id": p.get("id", f.get("id", "")), "event": p.get("event"),
            "severity": p.get("severity"), "headline": p.get("headline"),
            "expires": p.get("expires"),
        })
    return out


def dedupe_against_state(items: list[dict], state_path: Path) -> tuple[list[dict], list[dict]]:
    """Split items into (new, already_seen) using the agent's state file."""
    seen: set[str] = set()
    if state_path.exists():
        seen = set(json.loads(state_path.read_text()).get("seen_ids", []))
    new = [i for i in items if i["id"] not in seen]
    old = [i for i in items if i["id"] in seen]
    state_path.write_text(json.dumps(
        {"seen_ids": sorted(seen | {i["id"] for i in items})}, indent=2))
    return new, old


def compose_brief(quakes: list[dict], alerts: list[dict], new_count: int) -> str:
    """The Spanish morning brief Eduardo actually reads."""
    lines = ["🐸 El Coquí Avisador — resumen de Puerto Rico", ""]
    if quakes:
        top = max(quakes, key=lambda q: q["mag"] or 0)
        lines.append(f"🌎 {len(quakes)} sismos M≥2.5 en 7 días. El mayor: "
                     f"M{top['mag']} — {top['place']} ({top['time_utc']}).")
        for q in quakes[:3]:
            lines.append(f"   • M{q['mag']} {q['place']}")
    else:
        lines.append("🌎 Sin sismos M≥2.5 en los últimos 7 días.")
    if alerts:
        lines.append(f"⛈️ {len(alerts)} alerta(s) NWS activa(s):")
        for a in alerts[:3]:
            lines.append(f"   • {a['event']} ({a['severity']})")
    else:
        lines.append("⛈️ Sin alertas NWS activas.")
    lines.append(f"🆕 {new_count} novedad(es) desde la última corrida.")
    lines.append("Info oficial: USGS / NWS. Esto es informativo, no alerta temprana.")
    return "\n".join(lines)
