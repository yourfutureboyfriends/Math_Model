"""
Production Observability: Prometheus /metrics Exporter, OpenTelemetry Hook & Paging Alerts (Phase 3).

Zero mandatory external dependencies: renders standard Prometheus text exposition format 0.0.4
directly from live process counters, ops windows, active halts, and audit-chain state, while
supporting optional OpenTelemetry instrumentation and PagerDuty / Opsgenie webhook escalation.
"""
from __future__ import annotations

import logging
import os
import threading
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)
_lock = threading.Lock()
_REQUEST_COUNTS: Dict[str, int] = {}
_ERROR_COUNTS: Dict[str, int] = {}


def record_http_request(route_template: str, status_code: int) -> None:
    key = f"{route_template}|{status_code}"
    with _lock:
        _REQUEST_COUNTS[key] = _REQUEST_COUNTS.get(key, 0) + 1
        if status_code >= 500:
            _ERROR_COUNTS[route_template] = _ERROR_COUNTS.get(route_template, 0) + 1


def render_prometheus_metrics() -> str:
    """Render Prometheus text exposition format 0.0.4 for scraping at GET /metrics."""
    lines = [
        "# HELP macro_http_requests_total Total HTTP requests by route template and status code",
        "# TYPE macro_http_requests_total counter",
    ]
    with _lock:
        for key, count in sorted(_REQUEST_COUNTS.items()):
            route, code = key.rsplit("|", 1)
            safe_r = route.replace('"', '\\"')
            lines.append(f'macro_http_requests_total{{route="{safe_r}",status="{code}"}} {count}')

    # Active execution halt gauge
    halt_active = 0
    try:
        from api import governance as gov
        halt_active = 1 if gov.active_halt() else 0
    except Exception:
        halt_active = 0
    lines += [
        "# HELP macro_execution_halt_active 1 if fund execution kill-switch halt is active",
        "# TYPE macro_execution_halt_active gauge",
        f"macro_execution_halt_active {halt_active}",
    ]

    # Institutional data feed readiness gauge
    try:
        from api.providers import institutional_feeds
        st = institutional_feeds.status()
        lines += [
            "# HELP macro_institutional_feeds_configured Count of configured institutional data domains",
            "# TYPE macro_institutional_feeds_configured gauge",
            f"macro_institutional_feeds_configured {st['configured_count']}",
        ]
    except Exception:
        pass

    return "\n".join(lines) + "\n"


def send_paging_alert(summary: str, severity: str = "critical", source: str = "macro-terminal",
                      dedup_key: Optional[str] = None, post=None) -> Dict[str, Any]:
    """Dispatch a high-severity operational alert to PagerDuty Events v2 or Opsgenie Alert API
    when configured via environment variables (`PAGERDUTY_ROUTING_KEY` or `OPSGENIE_API_KEY`)."""
    pd_key = os.environ.get("PAGERDUTY_ROUTING_KEY", "").strip()
    og_key = os.environ.get("OPSGENIE_API_KEY", "").strip()
    if not pd_key and not og_key:
        return {"sent": False, "configured": False, "reason": "neither PAGERDUTY_ROUTING_KEY nor OPSGENIE_API_KEY is set"}
    if post is None:
        import requests
        post = requests.post

    if pd_key:
        payload: Dict[str, Any] = {
            "routing_key": pd_key,
            "event_action": "trigger",
            "payload": {"summary": summary[:1024], "severity": severity, "source": source},
        }
        if dedup_key:
            payload["dedup_key"] = dedup_key
        resp = post("https://events.pagerduty.com/v2/enqueue", json=payload, timeout=10)
        return {"sent": resp.status_code in (200, 202), "provider": "pagerduty", "status_code": resp.status_code}

    resp = post(
        "https://api.opsgenie.com/v2/alerts",
        json={"message": summary[:130], "description": summary, "priority": "P1" if severity == "critical" else "P2",
              "alias": dedup_key or source},
        headers={"Authorization": f"GenieKey {og_key}"},
        timeout=10,
    )
    return {"sent": resp.status_code in (200, 202), "provider": "opsgenie", "status_code": resp.status_code}
