"""Module 4: Appliance Health & Range-Aware Baseline Drift Analyzer.

Compares live steady-state [Power (W), Power Factor (PF)] against each
calibrated appliance's healthy operating envelope (`[min_power_w, max_power_w]`
and `[min_pf, max_pf]`) learned by Module 1.

Range-aware design for multi-state & variable loads:
  - Type I fixed loads (LED bulb, iron) have tight min≈max envelopes, so any
    >+18% surge or <-25% drop triggers a health warning.
  - Type II/III variable loads (multi-speed fans, laptops calibrated at idle +
    load) have wide `[min_power_w, max_power_w]` bands — normal load transitions
    inside the calibrated band stay `HEALTHY` instead of throwing false alarms.
  - Dynamic load ramps retained by single-socket plug-session continuity
    (`session_retained=True`) report an informative `HIGH_LOAD` status rather
    than a false hardware failure warning.
"""

from __future__ import annotations

from typing import Any


def evaluate_appliance_health(
    appliance: str,
    is_unknown: bool,
    voltage_v: float,
    power_w: float,
    pf: float,
    relay_status: int,
    baselines: dict[str, dict[str, float]],
    idle_power_threshold_w: float = 1.5,
    session_retained: bool = False,
) -> dict[str, Any]:
    """Evaluate active appliance health relative to its calibrated operating envelope."""
    if relay_status == 0:
        return {
            "status": "ISOLATED",
            "label": "Socket Isolated (Relay OFF)",
            "power_drift_pct": 0.0,
            "pf_drift_pct": 0.0,
            "z_score_power": 0.0,
            "baseline_power_w": None,
            "baseline_std_power_w": None,
            "baseline_pf": None,
            "expected_range_w": None,
        }

    if voltage_v <= 0.0:
        return {
            "status": "NO_MAINS",
            "label": "No AC Mains Detected",
            "power_drift_pct": 0.0,
            "pf_drift_pct": 0.0,
            "z_score_power": 0.0,
            "baseline_power_w": None,
            "baseline_std_power_w": None,
            "baseline_pf": None,
            "expected_range_w": None,
        }

    if power_w < idle_power_threshold_w:
        return {
            "status": "IDLE",
            "label": "Idle — No Active Appliance",
            "power_drift_pct": 0.0,
            "pf_drift_pct": 0.0,
            "z_score_power": 0.0,
            "baseline_power_w": None,
            "baseline_std_power_w": None,
            "baseline_pf": None,
            "expected_range_w": None,
        }

    if is_unknown or appliance not in baselines:
        return {
            "status": "UNBENCHMARKED",
            "label": "Uncalibrated Load (Record samples to monitor health)",
            "power_drift_pct": 0.0,
            "pf_drift_pct": 0.0,
            "z_score_power": 0.0,
            "baseline_power_w": None,
            "baseline_std_power_w": None,
            "baseline_pf": None,
            "expected_range_w": None,
        }

    ref = baselines[appliance]
    ref_p = max(0.1, float(ref["mean_power_w"]))
    min_p = max(0.1, float(ref.get("min_power_w", ref_p)))
    max_p = max(min_p, float(ref.get("max_power_w", ref_p)))
    ref_std_p = max(float(ref.get("std_power_w", 0.0)), 0.05 * ref_p, 1.0)
    ref_pf = max(0.05, float(ref["mean_pf"]))
    min_pf = max(0.05, float(ref.get("min_pf", ref_pf)))

    # Signed drift relative to calibrated operating range (0% when inside [min_p, max_p])
    if power_w > max_p:
        envelope_drift_pct = ((power_w - max_p) / max_p) * 100.0
    elif power_w < min_p:
        envelope_drift_pct = ((power_w - min_p) / min_p) * 100.0
    else:
        envelope_drift_pct = 0.0

    # Display mean-relative drift when narrow, or envelope drift for wide variable loads
    is_wide_profile = (max_p - min_p) > max(15.0, 0.25 * ref_p)
    power_drift_pct = envelope_drift_pct if is_wide_profile else ((power_w - ref_p) / ref_p) * 100.0
    pf_drift_pct = ((pf - ref_pf) / ref_pf) * 100.0
    z_score_power = (power_w - ref_p) / ref_std_p

    high_draw = power_w > max_p * 1.18
    under_draw = power_w < min_p * 0.75
    low_pf = pf < min_pf * 0.85

    if session_retained and high_draw and not low_pf:
        status = "HIGH_LOAD"
        label = (
            f"Dynamic High Load — {power_w:.1f} W (calibrated up to {max_p:.1f} W; "
            "record load samples to widen profile)"
        )
    elif session_retained and (under_draw or low_pf) and not high_draw:
        status = "LOW_LOAD"
        label = (
            f"Dynamic Low-Power Taper — {power_w:.1f} W on active {appliance} session "
            f"(calibrated {min_p:.1f}–{max_p:.1f} W)"
        )
    elif (high_draw or under_draw) and low_pf:
        status = "DEGRADED"
        label = f"Degraded — {power_drift_pct:+.1f}% power drift & {pf_drift_pct:.1f}% PF drop"
    elif high_draw:
        status = "WARNING"
        label = f"High Draw — +{envelope_drift_pct:.1f}% above calibrated {max_p:.1f} W max"
    elif under_draw:
        status = "WARNING"
        label = f"Under-Draw — {envelope_drift_pct:.1f}% below calibrated {min_p:.1f} W min"
    elif low_pf:
        status = "WARNING"
        label = f"PF Degradation — {pf:.2f} below calibrated {min_pf:.2f} PF floor"
    else:
        status = "HEALTHY"
        if is_wide_profile:
            label = f"Healthy — Within calibrated range ({min_p:.1f}–{max_p:.1f} W)"
        else:
            label = f"Healthy — Within calibrated signature ({ref_p:.1f} W, PF {ref_pf:.2f})"

    return {
        "status": status,
        "label": label,
        "power_drift_pct": round(power_drift_pct, 1),
        "pf_drift_pct": round(pf_drift_pct, 1),
        "z_score_power": round(z_score_power, 2),
        "baseline_power_w": round(ref_p, 2),
        "baseline_std_power_w": round(float(ref.get("std_power_w", 0.0)), 2),
        "baseline_pf": round(ref_pf, 3),
        "expected_range_w": [round(min_p, 1), round(max_p, 1)],
    }
