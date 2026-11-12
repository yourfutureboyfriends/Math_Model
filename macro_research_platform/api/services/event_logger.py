"""Event logging for forecast, signal, risk, dashboard and validation outputs.

Every logger here emits a structured record to the Python logger and upserts a row into
event_log, and each swallows its own failures so a logging problem cannot break an
endpoint response. Writes collapse to one row per (event_type, source, day) carrying an
occurrence count, because these fire on every request and the dashboard refreshes on a
timer. Inside a running loop the write goes to an executor rather than blocking it.
"""
import asyncio
import json
import logging
import os
from typing import Any, Dict, Optional
from datetime import datetime, timezone
from uuid import uuid4

from database.db import get_db, register_schema

logger = logging.getLogger(__name__)

# Feature flag for event logging
ENABLE_EVENT_LOGGING = os.getenv("ENABLE_EVENT_LOGGING", "true").lower() == "true"

# Declared at import so reads work before the first write; see database.db.register_schema.
# One row per (event_type, source, day). Callers fire on every request and the dashboard
# refreshes on a timer, so appending per event would grow without bound -- the regime
# endpoint once produced ~1,850 identical forecast rows that way. Collapsing to a day
# keeps the trail queryable and counts the repetitions instead of storing them.
_EVENT_LOG_DDL = """
    CREATE TABLE IF NOT EXISTS event_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        event_type TEXT NOT NULL,
        source TEXT NOT NULL,
        event_day TEXT NOT NULL,
        first_seen TEXT NOT NULL,
        last_seen TEXT NOT NULL,
        occurrences INTEGER NOT NULL DEFAULT 1,
        payload TEXT,
        UNIQUE (event_type, source, event_day)
    );
"""
register_schema(_EVENT_LOG_DDL)


def _is_async_context() -> bool:
    """Whether a loop is running, so a database write must not block it."""
    try:
        asyncio.get_running_loop()
        return True
    except RuntimeError:
        return False


def _on_write_done(fut) -> None:
    """Surface a failure from a fire-and-forget write instead of losing it."""
    try:
        fut.result()
    except Exception as e:
        logger.error(f"[event_logger] Async event write failed: {e}")


def _write_event(event_type: str, source: str, entry: Dict[str, Any]) -> None:
    now = datetime.now(timezone.utc).isoformat()
    payload = json.dumps(
        {k: v for k, v in entry.items() if k not in ("event_id", "timestamp")},
        default=str,
    )
    with get_db() as conn:
        conn.execute("""
            INSERT INTO event_log
                (event_type, source, event_day, first_seen, last_seen, occurrences, payload)
            VALUES (?, ?, ?, ?, ?, 1, ?)
            ON CONFLICT (event_type, source, event_day) DO UPDATE SET
                last_seen = excluded.last_seen,
                occurrences = occurrences + 1,
                payload = excluded.payload
        """, (event_type, source, now[:10], now, now, payload))


def _emit(event_type: str, source: str, entry: Dict[str, Any]) -> None:
    """Persist one event, off the event loop when there is one running."""
    if _is_async_context():
        asyncio.get_running_loop().run_in_executor(
            None, _write_event, event_type, source, entry
        ).add_done_callback(_on_write_done)
    else:
        _write_event(event_type, source, entry)


def get_event_count() -> Optional[int]:
    """Rows stored in event_log, or None when the table cannot be read."""
    try:
        with get_db() as conn:
            return conn.execute("SELECT COUNT(*) FROM event_log").fetchone()[0]
    except Exception as e:
        logger.warning(f"[event_logger] Could not read event_log: {e}")
        return None


def log_forecast_event(
    event_type: str,
    payload: Dict[str, Any],
    metadata: Optional[Dict[str, Any]] = None
) -> None:
    """Emit a forecast event to the Python logger and upsert it into event_log.

    Args:
        event_type: Type of forecast event (e.g., 'recession', 'gdp_nowcast', 'expected_returns')
        payload: The forecast data being logged
        metadata: Additional context (source handler, regime, etc.)
    """
    if not ENABLE_EVENT_LOGGING:
        return

    try:
        # Prepare log entry
        log_entry = {
            "event_id": str(uuid4()),
            "event_type": event_type,
            "timestamp": datetime.now().isoformat(),
            "payload_summary": _summarize_payload(payload),
            "metadata": metadata or {},
        }

        # Log to Python logger (structured logging)
        logger.info(
            f"[event_logger] Forecast event: {event_type}",
            extra={"event_data": log_entry}
        )

        _emit(event_type, (metadata or {}).get("handler") or "forecast", log_entry)

    except Exception as e:
        # Logging failures must not break endpoint responses
        logger.error(f"[event_logger] Failed to log forecast event: {e}", exc_info=True)


def log_signal_event(
    event_type: str,
    payload: Dict[str, Any],
    metadata: Optional[Dict[str, Any]] = None
) -> None:
    """Emit a signal event to the Python logger and upsert it into event_log.

    Args:
        event_type: Type of signal event (e.g., 'final_signal', 'signal_stack', 'conviction')
        payload: The signal data being logged
        metadata: Additional context (regime, handler source, etc.)
    """
    if not ENABLE_EVENT_LOGGING:
        return

    try:
        # Extract key signal fields for logging
        signal_summary = {
            "final_signal": payload.get("finalSignal") or payload.get("signal"),
            "conviction": payload.get("conviction"),
            "regime": payload.get("regime") or (metadata.get("regime") if metadata else None),
        }

        log_entry = {
            "event_id": str(uuid4()),
            "event_type": event_type,
            "timestamp": datetime.now().isoformat(),
            "signal_summary": signal_summary,
            "payload_summary": _summarize_payload(payload),
            "metadata": metadata or {},
        }

        logger.info(
            f"[event_logger] Signal event: {event_type}",
            extra={"event_data": log_entry}
        )

        _emit(event_type, (metadata or {}).get("handler") or "signal", log_entry)

    except Exception as e:
        logger.error(f"[event_logger] Failed to log signal event: {e}", exc_info=True)


def log_risk_event(
    event_type: str,
    payload: Dict[str, Any],
    metadata: Optional[Dict[str, Any]] = None
) -> None:
    """Emit a risk event to the Python logger and upsert it into event_log.

    Args:
        event_type: Type of risk event (e.g., 'recession_probability', 'risk_metrics', 'alert')
        payload: The risk data being logged
        metadata: Additional context (source handler, severity, etc.)
    """
    if not ENABLE_EVENT_LOGGING:
        return

    try:
        # Extract key risk fields
        risk_summary = {
            "probability": payload.get("probability"),
            "level": payload.get("level") or payload.get("regime"),
        }

        log_entry = {
            "event_id": str(uuid4()),
            "event_type": event_type,
            "timestamp": datetime.now().isoformat(),
            "risk_summary": risk_summary,
            "payload_summary": _summarize_payload(payload),
            "metadata": metadata or {},
        }

        logger.info(
            f"[event_logger] Risk event: {event_type}",
            extra={"event_data": log_entry}
        )

        _emit(event_type, (metadata or {}).get("handler") or "risk", log_entry)

    except Exception as e:
        logger.error(f"[event_logger] Failed to log risk event: {e}", exc_info=True)


def log_dashboard_event(
    payload: Dict[str, Any],
    metadata: Optional[Dict[str, Any]] = None
) -> None:
    """Log dashboard generation event.

    Args:
        payload: The dashboard data
        metadata: Additional context (mode, handler source, etc.)
    """
    if not ENABLE_EVENT_LOGGING:
        return

    try:
        # Extract key dashboard fields
        dashboard_summary = {
            "regime": payload.get("regime", {}).get("current") if isinstance(payload.get("regime"), dict) else None,
            "signal": payload.get("signals", {}).get("finalSignal") if isinstance(payload.get("signals"), dict) else None,
            "recession_prob": payload.get("recession", {}).get("probability") if isinstance(payload.get("recession"), dict) else None,
        }

        log_entry = {
            "event_id": str(uuid4()),
            "event_type": "dashboard_generated",
            "timestamp": datetime.now().isoformat(),
            "dashboard_summary": dashboard_summary,
            "metadata": metadata or {},
        }

        logger.info(
            "[event_logger] Dashboard event: dashboard_generated",
            extra={"event_data": log_entry}
        )

        _emit("dashboard_generated", (metadata or {}).get("handler") or "dashboard", log_entry)

    except Exception as e:
        logger.error(f"[event_logger] Failed to log dashboard event: {e}", exc_info=True)


def log_validation_event(
    handler_name: str,
    validation_result: Any,
    payload_summary: Optional[Dict[str, Any]] = None
) -> None:
    """Log validation results.

    Args:
        handler_name: Name of the handler that was validated
        validation_result: The ValidationResult object
        payload_summary: Optional summary of the payload that was validated
    """
    if not ENABLE_EVENT_LOGGING:
        return

    try:
        log_entry = {
            "event_id": str(uuid4()),
            "event_type": "validation",
            "timestamp": datetime.now().isoformat(),
            "handler": handler_name,
            "valid": getattr(validation_result, 'valid', False),
            "issues": getattr(validation_result, 'issues', []),
            "payload_summary": payload_summary or {},
        }

        if log_entry["valid"]:
            logger.debug(
                f"[event_logger] Validation passed for {handler_name}",
                extra={"event_data": log_entry}
            )
        else:
            logger.warning(
                f"[event_logger] Validation failed for {handler_name}",
                extra={"event_data": log_entry}
            )

        _emit("validation", handler_name, log_entry)

    except Exception as e:
        logger.error(f"[event_logger] Failed to log validation event: {e}", exc_info=True)


def _summarize_payload(payload: Dict[str, Any], max_depth: int = 2) -> Dict[str, Any]:
    """Create a summary of payload for logging (avoid storing huge blobs).

    Args:
        payload: The full payload
        max_depth: Maximum recursion depth for nested dicts

    Returns:
        A summary dict with top-level keys and their types/short values
    """
    if not isinstance(payload, dict):
        return {"value": str(payload)[:100]}

    summary = {}
    for key, value in payload.items():
        if isinstance(value, dict) and max_depth > 0:
            # Recursively summarize nested dicts
            summary[key] = _summarize_payload(value, max_depth - 1)
        elif isinstance(value, list):
            # Just note the list length
            summary[key] = f"<list[{len(value)}]>"
        elif isinstance(value, (int, float, bool, str)):
            # Keep primitive values
            summary[key] = value
        else:
            # Stringify other types with truncation
            summary[key] = str(value)[:50]

    return summary


_LOGGERS = {
    "forecast": log_forecast_event,
    "signal": log_signal_event,
    "risk": log_risk_event,
    "dashboard": log_dashboard_event,
    "validation": log_validation_event,
}


def get_logging_status() -> Dict[str, Any]:
    """What event logging does, measured rather than asserted.

    `loggers_available` follows the feature flag and the presence of each function: with
    logging disabled every one of them returns before doing anything. These were five
    hardcoded True values, so the surface could not report a problem and get_system_health
    repeated it as healthy. `events_persisted` is a count read back from event_log, so a
    write path that silently stopped working shows up as a number that stops moving rather
    than as a flag that keeps claiming success.
    """
    stored = get_event_count()
    return {
        "enabled": ENABLE_EVENT_LOGGING,
        "loggers_available": {
            name: bool(ENABLE_EVENT_LOGGING) and callable(fn)
            for name, fn in _LOGGERS.items()
        },
        "persists_to_database": stored is not None,
        "destination": "event_log",
        "events_persisted": stored,
    }
