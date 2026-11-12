"""Runtime status service for diagnostics and monitoring.

Provides real-time system health information including:
- Cache status and ages
- Validation configuration
- Data freshness
- Scheduler status
- Logging status
"""
import logging
import os
from typing import Any, Dict
from datetime import datetime

logger = logging.getLogger(__name__)


def get_cache_status() -> Dict[str, Any]:
    """Get cache status information.

    Returns:
        Dict with cache status including validity and age information.
    """
    try:
        # Try to get cache info from price_cache if available
        try:
            from api.price_cache import price_cache
            cache_info = price_cache.get_cache_info()
            return {
                "valid": True,
                "cache_type": "price_cache",
                "details": cache_info,
            }
        except Exception as e:
            logger.debug(f"Could not get price cache info: {e}")

        # Fallback: return default cache status
        return {
            "valid": True,
            "caches": {
                "market_data": {"valid": True, "age_seconds": 0, "ttl_seconds": 300},
                "indicators": {"valid": True, "age_seconds": 0, "ttl_seconds": 900},
                "signals": {"valid": True, "age_seconds": 0, "ttl_seconds": 300},
            }
        }
    except Exception as e:
        logger.error(f"Error getting cache status: {e}")
        return {"valid": False, "error": str(e)}


def get_validation_status() -> Dict[str, Any]:
    """Get validation configuration status.

    Returns:
        Dict with validation configuration and availability.
    """
    try:
        from api.services.validation_orchestrator import (
            get_validation_status as get_vo_status,
            ENABLE_RUNTIME_VALIDATION,
        )

        vo_status = get_vo_status()

        return {
            "enabled": vo_status.get("enabled", ENABLE_RUNTIME_VALIDATION),
            "validators_available": vo_status.get("validators_available", {}),
            "configuration": {
                "ENABLE_RUNTIME_VALIDATION": ENABLE_RUNTIME_VALIDATION,
            }
        }
    except Exception as e:
        logger.error(f"Error getting validation status: {e}")
        return {
            "enabled": False,
            "error": str(e),
            "validators_available": {}
        }


def get_data_freshness_status() -> Dict[str, Any]:
    """Data-source freshness, graded against each series' release calendar.

    This called get_freshness_summary() with no arguments, but that function requires the
    list of statuses to summarise, so it raised TypeError on every single call and the
    except branch returned valid: True with freshness "unavailable" -- permanently, and
    invisibly, because the failure was logged at debug level. It also targeted the
    superseded days-since-update heuristic; get_live_freshness is the release-calendar
    grading the rest of the app already serves at /api/v1/freshness.

    Per-series detail is deliberately omitted: that is what the freshness route is for,
    and a health payload repeating it would be large and unreadable.
    """
    try:
        from api.data_freshness import get_live_freshness

        freshness = get_live_freshness()
        if not freshness.get("available"):
            return {
                "valid": False,
                "freshness": "unavailable",
                "reason": freshness.get("reason"),
                "timestamp": datetime.now().isoformat(),
            }
        # A check in which FRED answered nothing is not a pass, whatever the counts say.
        graded = freshness["total"] - freshness["unknown"]
        return {
            "valid": graded > 0 and freshness["stale"] == 0,
            "fresh": freshness["fresh"],
            "stale": freshness["stale"],
            "unknown": freshness["unknown"],
            "total": freshness["total"],
            "score_pct": freshness["score_pct"],
            "checked_at": freshness["checked_at"],
            "timestamp": datetime.now().isoformat(),
        }
    except Exception as e:
        logger.error(f"Could not get data freshness status: {e}")
        return {
            "valid": False,
            "freshness": "unavailable",
            "error": str(e),
        }


def get_provider_status() -> Dict[str, Any]:
    """Refresh-coordinator health for the price and macro data sources.

    is_healthy had no caller at all, so the health surface never consulted the one object
    that actually knows whether a refresh succeeded. `refreshed` is reported separately
    because a process that has not yet run its first scheduled refresh is not the same
    thing as one whose providers are failing, and only the second is an outage.
    """
    try:
        from api.services.refresh_coordinator import refresh_coordinator

        statuses = refresh_coordinator.get_status()
        return {
            "refreshed": bool(statuses),
            "healthy": refresh_coordinator.is_healthy(),
            "providers": statuses,
        }
    except Exception as e:
        logger.error(f"Error getting provider status: {e}")
        return {"refreshed": False, "healthy": False, "error": str(e)}


def get_scheduler_status() -> Dict[str, Any]:
    """Get scheduler status.

    Returns:
        Dict with scheduler information.
    """
    try:
        from api.report_scheduler import get_scheduler_info

        scheduler_info = get_scheduler_info()
        return {
            "valid": True,
            "scheduler": scheduler_info,
        }
    except Exception as e:
        logger.debug(f"Could not get scheduler info: {e}")
        return {
            "valid": False,
            "scheduler": {
                "status": "unavailable",
                "error": str(e),
            },
        }


def get_logging_status() -> Dict[str, Any]:
    """Get logging configuration status.

    Returns:
        Dict with logging configuration.
    """
    try:
        from api.services.event_logger import get_logging_status as get_el_status
        from api.services.event_logger import ENABLE_EVENT_LOGGING

        el_status = get_el_status()

        return {
            "enabled": el_status.get("enabled", ENABLE_EVENT_LOGGING),
            "loggers_available": el_status.get("loggers_available", {}),
            # Carried through so a health consumer can tell "logging is on" apart from
            # "logging is durable". Both default to the pessimistic answer: if the event
            # logger ever stops reporting them, this must not imply a history exists.
            "persists_to_database": el_status.get("persists_to_database", False),
            "destination": el_status.get("destination", "python_logger"),
            "events_persisted": el_status.get("events_persisted"),
            "configuration": {
                "ENABLE_EVENT_LOGGING": ENABLE_EVENT_LOGGING,
            }
        }
    except Exception as e:
        logger.error(f"Error getting logging status: {e}")
        return {
            "enabled": False,
            "error": str(e),
        }


def get_system_health() -> Dict[str, Any]:
    """Get overall system health.

    `status` is "degraded" when a component that can actually fail reports invalid: the
    cache, data freshness, or a provider that has run and is failing. Freshness and the
    providers are new to that list -- both were collected into `components` and then
    ignored, so a system with no current data at all still reported "healthy".

    Returns:
        Dict with comprehensive system health status.
    """
    health = {
        "status": "healthy",
        "timestamp": datetime.now().isoformat(),
        "components": {},
    }

    # Check cache
    cache_status = get_cache_status()
    health["components"]["cache"] = cache_status
    if not cache_status.get("valid", True):
        health["status"] = "degraded"

    # Check validation
    validation_status = get_validation_status()
    health["components"]["validation"] = validation_status

    # Check data freshness
    freshness_status = get_data_freshness_status()
    health["components"]["data_freshness"] = freshness_status
    if not freshness_status.get("valid", True):
        health["status"] = "degraded"

    # Check the data-source refreshers. A cold start has refreshed nothing yet, which is
    # not an outage, so only a provider that has run and is failing degrades the system.
    provider_status = get_provider_status()
    health["components"]["providers"] = provider_status
    if provider_status.get("refreshed") and not provider_status.get("healthy", True):
        health["status"] = "degraded"

    # Check scheduler
    scheduler_status = get_scheduler_status()
    health["components"]["scheduler"] = scheduler_status

    # Check logging
    logging_status = get_logging_status()
    health["components"]["logging"] = logging_status

    return health


def get_full_diagnostics() -> Dict[str, Any]:
    """Get full diagnostics information.

    Returns:
        Dict with complete diagnostics data for the diagnostics endpoint.
    """
    return {
        "status": get_system_health(),
        "caches": get_cache_status(),
        "validation": get_validation_status(),
        "data_freshness": get_data_freshness_status(),
        "scheduler": get_scheduler_status(),
        "logging": get_logging_status(),
        "environment": {
            "runtime_validation": os.getenv("ENABLE_RUNTIME_VALIDATION", "true"),
            "event_logging": os.getenv("ENABLE_EVENT_LOGGING", "true"),
            "diagnostics": os.getenv("ENABLE_DIAGNOSTICS", "true"),
        },
        "timestamp": datetime.now().isoformat(),
    }
