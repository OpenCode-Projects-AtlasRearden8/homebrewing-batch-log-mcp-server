"""Brewing calculations, date helpers, and fermentation analysis."""

from __future__ import annotations

import math
import uuid
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from .errors import ValidationError

ABV_FACTOR = 131.25
MIN_GRAVITY = 0.900
MAX_GRAVITY = 1.200
DEFAULT_STALL_DAYS = 7
DEFAULT_MIN_DROP = 0.002


def utc_now() -> str:
    """Return an ISO-8601 UTC timestamp with a trailing Z."""

    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def new_id(prefix: str) -> str:
    """Create a short, collision-resistant identifier such as ``b-1a2b3c4d5e``."""

    return f"{prefix}-{uuid.uuid4().hex[:10]}"


def parse_iso_date(value: Any, field: str = "date") -> date:
    """Parse a strict ISO calendar date from a string."""

    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{field} must be a non-empty ISO date such as 2026-11-01")
    text = value.strip()
    if len(text) > 10:
        text = text[:10]
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise ValidationError(f"{field} must be a valid ISO date such as 2026-11-01") from exc


def clean_text(value: Any, field: str, *, required: bool = False, max_length: int = 4000) -> str:
    """Trim a text field and enforce length/required rules."""

    if value is None:
        if required:
            raise ValidationError(f"{field} is required")
        return ""
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be text")
    text = value.strip()
    if required and not text:
        raise ValidationError(f"{field} cannot be empty")
    if len(text) > max_length:
        raise ValidationError(f"{field} cannot be longer than {max_length} characters")
    return text


def validate_gravity(value: Any, field: str = "specific_gravity") -> float:
    """Validate and return a specific gravity reading."""

    try:
        gravity = float(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"{field} must be a number between {MIN_GRAVITY} and {MAX_GRAVITY}") from exc
    if not math.isfinite(gravity):
        raise ValidationError(f"{field} must be a finite number")
    if gravity < MIN_GRAVITY or gravity > MAX_GRAVITY:
        raise ValidationError(f"{field} must be between {MIN_GRAVITY} and {MAX_GRAVITY}")
    return round(gravity, 4)


def validate_positive(value: Any, field: str, *, allow_zero: bool = False) -> float:
    """Validate and return a positive (or non-negative) number."""

    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        minimum = "zero or greater" if allow_zero else "greater than zero"
        raise ValidationError(f"{field} must be a number {minimum}") from exc
    if not math.isfinite(number):
        raise ValidationError(f"{field} must be a finite number")
    if allow_zero and number < 0:
        raise ValidationError(f"{field} must be zero or greater")
    if not allow_zero and number <= 0:
        raise ValidationError(f"{field} must be greater than zero")
    return round(number, 4)


def validate_optional_number(value: Any, field: str, *, allow_zero: bool = True) -> Optional[float]:
    """Validate an optional numeric value."""

    if value is None or value == "":
        return None
    return validate_positive(value, field, allow_zero=allow_zero)


def validate_stall_thresholds(stall_days: Any = None, min_drop: Any = None) -> Tuple[int, float]:
    """Validate the thresholds used to decide whether a fermentation is stalled."""

    days_value = DEFAULT_STALL_DAYS if stall_days is None else stall_days
    try:
        days = int(days_value)
    except (TypeError, ValueError) as exc:
        raise ValidationError("stall_days must be a whole number of days") from exc
    if isinstance(days_value, bool) or days != float(days_value):
        raise ValidationError("stall_days must be a whole number of days")
    if days < 1:
        raise ValidationError("stall_days must be at least 1")

    drop_value = DEFAULT_MIN_DROP if min_drop is None else min_drop
    drop = validate_positive(drop_value, "min_drop", allow_zero=True)
    if drop > 0.050:
        raise ValidationError("min_drop must be 0.050 or less")
    return days, drop


def compute_abv(original_gravity: Any, final_gravity: Any) -> float:
    """Compute alcohol by volume using the standard homebrew 131.25 factor."""

    og = validate_gravity(original_gravity, "original_gravity")
    fg = validate_gravity(final_gravity, "final_gravity")
    if fg > og:
        raise ValidationError("final_gravity cannot be higher than original_gravity")
    return round((og - fg) * ABV_FACTOR, 2)


def compute_attenuation(original_gravity: Any, final_gravity: Any) -> Optional[float]:
    """Compute apparent attenuation as a percentage."""

    og = validate_gravity(original_gravity, "original_gravity")
    fg = validate_gravity(final_gravity, "final_gravity")
    if fg > og:
        raise ValidationError("final_gravity cannot be higher than original_gravity")
    if og <= 1.0:
        return None
    return round(((og - fg) / (og - 1.0)) * 100.0, 2)


def _sorted_readings(batch: Dict[str, Any]) -> List[Dict[str, Any]]:
    readings = batch.get("gravity_readings") or []
    return sorted(readings, key=lambda reading: reading.get("date", ""))


def detect_stall(
    batch: Dict[str, Any],
    stall_days: int = DEFAULT_STALL_DAYS,
    min_drop: float = DEFAULT_MIN_DROP,
) -> Dict[str, Any]:
    """Inspect the last two gravity readings and report whether fermentation stalled."""

    if batch.get("bottling") or batch.get("status") == "bottled":
        return {
            "status": "complete",
            "stalled": False,
            "days_between_readings": None,
            "gravity_drop": None,
            "message": "Batch is bottled; stall checks no longer apply.",
        }

    readings = _sorted_readings(batch)
    if not readings:
        return {
            "status": "not_started",
            "stalled": False,
            "days_between_readings": None,
            "gravity_drop": None,
            "message": "No gravity readings logged yet.",
        }
    if len(readings) < 2:
        return {
            "status": "insufficient_readings",
            "stalled": False,
            "days_between_readings": None,
            "gravity_drop": None,
            "message": "Add a second gravity reading on a later day to judge fermentation.",
        }

    previous = readings[-2]
    latest = readings[-1]
    previous_date = parse_iso_date(previous["date"], "previous reading date")
    latest_date = parse_iso_date(latest["date"], "latest reading date")
    days_between = (latest_date - previous_date).days
    drop = round(float(previous["specific_gravity"]) - float(latest["specific_gravity"]), 4)

    if days_between < stall_days:
        return {
            "status": "active",
            "stalled": False,
            "days_between_readings": days_between,
            "gravity_drop": drop,
            "message": (
                f"Only {days_between} day(s) between the last two readings; "
                f"wait at least {stall_days} days before judging a stall."
            ),
        }
    if drop < min_drop:
        return {
            "status": "stalled",
            "stalled": True,
            "days_between_readings": days_between,
            "gravity_drop": drop,
            "message": (
                f"Gravity changed by only {drop:.4f} over {days_between} days. "
                "Consider warming the fermenter, gently rousing the yeast, or checking the seal."
            ),
        }
    return {
        "status": "active",
        "stalled": False,
        "days_between_readings": days_between,
        "gravity_drop": drop,
        "message": f"Gravity dropped {drop:.4f} over {days_between} days; fermentation is moving.",
    }


def analyze_batch(
    batch: Dict[str, Any],
    stall_days: int = DEFAULT_STALL_DAYS,
    min_drop: float = DEFAULT_MIN_DROP,
) -> Dict[str, Any]:
    """Build a compact analysis object for a batch."""

    readings = _sorted_readings(batch)
    original_gravity = float(readings[0]["specific_gravity"]) if readings else None

    bottling = batch.get("bottling") or {}
    final_gravity: Optional[float] = None
    if bottling.get("final_gravity") is not None:
        final_gravity = float(bottling["final_gravity"])
    elif len(readings) >= 2:
        final_gravity = float(readings[-1]["specific_gravity"])

    abv: Optional[float] = None
    attenuation: Optional[float] = None
    warning: Optional[str] = None
    if original_gravity is not None and final_gravity is not None:
        if final_gravity > original_gravity:
            warning = "Final gravity is higher than original gravity; check the readings."
        else:
            abv = compute_abv(original_gravity, final_gravity)
            attenuation = compute_attenuation(original_gravity, final_gravity)

    return {
        "original_gravity": original_gravity,
        "final_gravity": final_gravity,
        "abv_percent": abv,
        "apparent_attenuation_percent": attenuation,
        "gravity_reading_count": len(readings),
        "warning": warning,
        "fermentation": detect_stall(batch, stall_days, min_drop),
    }
