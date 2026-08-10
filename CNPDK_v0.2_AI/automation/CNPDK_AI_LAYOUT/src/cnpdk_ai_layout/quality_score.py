"""Cohort-normalized quality scoring for hard-gate-passing layouts."""

from __future__ import annotations


SCORE_WEIGHTS = {
    "final_drc": 22.0,
    "utilization": 18.0,
    "wirelength": 15.0,
    "detour": 14.0,
    "via": 11.0,
    "route_complexity": 10.0,
    "aspect_ratio": 10.0,
}

# Near-constant metrics do not provide meaningful ranking information. Their
# weight is redistributed proportionally over the active metrics per cohort.
MIN_RELATIVE_SPREAD = {
    "final_drc": 0.0,
    "utilization": 0.01,
    "wirelength": 0.01,
    "detour": 0.01,
    "via": 0.02,
    "route_complexity": 0.03,
    "aspect_ratio": 0.02,
}


def _metric_values(records: list[dict]) -> dict[str, list[float]]:
    return {
        "final_drc": [float(max(0, int(item.get("final_drc", 0)))) for item in records],
        "utilization": [float(max(0.0, item.get("utilization_ratio", 0.0))) for item in records],
        "wirelength": [float(max(0.0, item.get("routing_length_um", 0.0))) for item in records],
        "detour": [float(max(1.0, item.get("detour_ratio", 1.0))) for item in records],
        "via": [float(max(0, int(item.get("via2_count", 0)))) for item in records],
        "route_complexity": [
            float(max(0, int(item.get("bend_count", 0))) + max(0, int(item.get("branch_count", 0))))
            for item in records
        ],
        "aspect_ratio": [float(max(0.0, abs(float(item.get("aspect_ratio", 1.0)) - 1.0))) for item in records],
    }


def _is_meaningful(key: str, values: list[float]) -> bool:
    spread = max(values) - min(values)
    if spread <= 1e-12:
        return False
    scale = max(abs(sum(values) / len(values)), 1e-9)
    return spread / scale >= MIN_RELATIVE_SPREAD[key]


def _quality(value: float, values: list[float], higher_is_better: bool) -> float:
    low, high = min(values), max(values)
    if high - low <= 1e-12:
        return 1.0
    normalized = (value - low) / (high - low)
    return normalized if higher_is_better else 1.0 - normalized


def score_eligible_records(records: list[dict], target_utilization: float) -> None:
    """Assign 0..100 cohort scores; structural hard-gate failures stay unscored."""
    eligible = [record for record in records if record.get("status") == "ELIGIBLE"]
    for record in records:
        record["score"] = None
        record["score_breakdown"] = None
        record["score_metadata"] = None
    if not eligible:
        return

    values = _metric_values(eligible)
    active = [key for key, metric in values.items() if _is_meaningful(key, metric)]
    inactive = [key for key in SCORE_WEIGHTS if key not in active]
    if not active:
        for record in eligible:
            record["score"] = 100.0
            record["score_breakdown"] = {key: 0.0 for key in SCORE_WEIGHTS}
            record["score_metadata"] = {
                "policy": "COHORT_NORMALIZED_DYNAMIC_WEIGHTS",
                "active_metrics": [], "inactive_metrics": inactive,
                "effective_weights": {}, "all_candidates_equivalent": True,
                "target_utilization": target_utilization,
            }
        return

    active_weight = sum(SCORE_WEIGHTS[key] for key in active)
    effective_weights = {
        key: 100.0 * SCORE_WEIGHTS[key] / active_weight for key in active
    }
    higher_is_better = {"utilization"}
    for index, record in enumerate(eligible):
        breakdown = {key: 0.0 for key in SCORE_WEIGHTS}
        for key in active:
            breakdown[key] = effective_weights[key] * _quality(
                values[key][index], values[key], key in higher_is_better
            )
        record["score_breakdown"] = {
            key: round(value, 4) for key, value in breakdown.items()
        }
        record["score_metadata"] = {
            "policy": "COHORT_NORMALIZED_DYNAMIC_WEIGHTS",
            "active_metrics": active,
            "inactive_metrics": inactive,
            "effective_weights": {
                key: round(value, 4) for key, value in effective_weights.items()
            },
            "all_candidates_equivalent": False,
            "target_utilization": target_utilization,
        }
        record["score"] = round(min(100.0, max(0.0, sum(breakdown.values()))), 4)
