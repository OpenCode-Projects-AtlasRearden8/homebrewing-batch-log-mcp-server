from __future__ import annotations

import pytest

from homebrew_batch_log_mcp.brewing import (
    analyze_batch,
    compute_abv,
    compute_attenuation,
    detect_stall,
    parse_iso_date,
    validate_gravity,
    validate_stall_thresholds,
)
from homebrew_batch_log_mcp.errors import ValidationError


def make_batch(readings, bottling=None):
    return {
        "bottling": bottling,
        "gravity_readings": [
            {"date": day, "specific_gravity": gravity} for day, gravity in readings
        ],
    }


def test_compute_abv_standard_example():
    assert compute_abv(1.052, 1.010) == 5.51


def test_compute_attenuation_standard_example():
    assert compute_attenuation(1.052, 1.010) == 80.77


def test_compute_abv_rejects_final_gravity_above_original():
    with pytest.raises(ValidationError, match="cannot be higher"):
        compute_abv(1.010, 1.052)


def test_validate_gravity_bounds():
    assert validate_gravity("1.052") == 1.052
    for bad in (0.8, 1.3, "not a number", None):
        with pytest.raises(ValidationError):
            validate_gravity(bad)


def test_stall_flags_two_flat_readings_over_a_week():
    result = detect_stall(make_batch([("2026-11-01", 1.052), ("2026-11-09", 1.052)]))
    assert result["stalled"] is True
    assert result["status"] == "stalled"
    assert result["days_between_readings"] == 8
    assert result["gravity_drop"] == 0.0


def test_stall_does_not_flag_a_real_drop():
    result = detect_stall(make_batch([("2026-11-01", 1.052), ("2026-11-09", 1.020)]))
    assert result["stalled"] is False
    assert result["status"] == "active"
    assert result["gravity_drop"] == 0.032


def test_stall_needs_enough_days():
    result = detect_stall(make_batch([("2026-11-01", 1.052), ("2026-11-04", 1.052)]))
    assert result["stalled"] is False
    assert result["status"] == "active"
    assert "wait at least 7 days" in result["message"]


def test_stall_needs_two_readings():
    result = detect_stall(make_batch([("2026-11-01", 1.052)]))
    assert result["stalled"] is False
    assert result["status"] == "insufficient_readings"


def test_bottled_batch_is_not_checked_for_stall():
    result = detect_stall(make_batch([("2026-11-01", 1.052)], {"bottling_date": "2026-11-20"}))
    assert result["stalled"] is False
    assert result["status"] == "complete"


def test_manually_bottled_status_skips_stall_checks():
    batch = make_batch([("2026-11-01", 1.052), ("2026-11-09", 1.052)])
    batch["status"] = "bottled"
    result = detect_stall(batch)
    assert result["stalled"] is False
    assert result["status"] == "complete"


def test_analysis_uses_first_and_last_reading():
    analysis = analyze_batch(make_batch([("2026-11-01", 1.052), ("2026-11-09", 1.018)]))
    assert analysis["original_gravity"] == 1.052
    assert analysis["final_gravity"] == 1.018
    assert analysis["abv_percent"] == 4.46
    assert analysis["apparent_attenuation_percent"] == 65.38
    assert analysis["gravity_reading_count"] == 2


def test_analysis_prefers_bottling_final_gravity():
    analysis = analyze_batch(
        make_batch(
            [("2026-11-01", 1.052), ("2026-11-09", 1.018)],
            {"bottling_date": "2026-11-20", "final_gravity": 1.010},
        )
    )
    assert analysis["final_gravity"] == 1.010
    assert analysis["abv_percent"] == 5.51
    assert analysis["fermentation"]["status"] == "complete"


def test_analysis_without_readings_is_safe():
    analysis = analyze_batch({"gravity_readings": [], "bottling": None})
    assert analysis["abv_percent"] is None
    assert analysis["fermentation"]["status"] == "not_started"


def test_analysis_warns_when_final_reading_is_higher():
    analysis = analyze_batch(make_batch([("2026-11-01", 1.040), ("2026-11-09", 1.052)]))
    assert analysis["abv_percent"] is None
    assert "higher than original" in analysis["warning"]


def test_stall_thresholds_validation():
    assert validate_stall_thresholds() == (7, 0.002)
    assert validate_stall_thresholds("10", "0.005") == (10, 0.005)
    with pytest.raises(ValidationError):
        validate_stall_thresholds(0)
    with pytest.raises(ValidationError):
        validate_stall_thresholds(7.5)
    with pytest.raises(ValidationError):
        validate_stall_thresholds(7, 0.2)


def test_parse_iso_date_rejects_bad_values():
    assert parse_iso_date("2026-11-01").isoformat() == "2026-11-01"
    with pytest.raises(ValidationError):
        parse_iso_date("November 1")
