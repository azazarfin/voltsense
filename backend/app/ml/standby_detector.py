"""Module 6: Standby / Vampire Load Waste Detector.

Identifies continuous phantom power draw in the [1.5 W, 12.0 W] band while
intelligently excluding:
  1. Parasitic neon indicator lamp noise from the TESLA multi-socket (<=2.2 W, PF <=0.25).
  2. Intentionally running low-wattage appliances recognized by Module 1 NILM:
     - Any calibrated appliance operating within its learned active power range
       (e.g., an MSI Pro MP225 external LED monitor calibrated at 7–19 W).
     - Known continuous low-wattage categories (LED bulbs, lamps, routers/modems,
       monitors/displays) via keyword matching.

Quantifies annual wasted kWh and BDT cost using the active BERC marginal tariff
rate from Module 2, and reports historical standby prevalence across valid logs.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from app.ml.preprocessing import is_socket_neon_noise

# Substring keywords identifying intentional low-wattage appliances (not vampire waste)
INTENTIONAL_LOW_WATT_KEYWORDS = (
    "LED",
    "BULB",
    "LAMP",
    "LIGHT",
    "ROUTER",
    "MODEM",
    "ONT",
    "CLOCK",
    "MONITOR",
    "DISPLAY",
    "SCREEN",
)

STANDBY_MAX_POWER_W = 12.0


def _is_intentional_low_watt_appliance(
    appliance: str,
    power_w: float | None = None,
    baselines: dict[str, dict[str, float]] | None = None,
) -> bool:
    upper = appliance.strip().upper()
    if not upper or upper in {"UNKNOWN LOAD", "UNRECOGNIZED", "NO LOAD", "RELAY OFF", "ML: WAITING"}:
        return False
    if any(keyword in upper for keyword in INTENTIONAL_LOW_WATT_KEYWORDS):
        return True
    if baselines and upper in baselines:
        app_min = float(baselines[upper].get("min_power_w", baselines[upper].get("mean_power_w", 0.0)))
        if power_w is not None:
            # Appliance was explicitly calibrated to operate actively at this low wattage
            if power_w >= app_min * 0.75:
                return True
        elif app_min <= STANDBY_MAX_POWER_W:
            return True
    return False


def detect_standby_waste(
    power_w: float,
    pf: float,
    relay_status: int,
    appliance: str,
    is_unknown: bool,
    valid_df: pd.DataFrame,
    marginal_rate_bdt: float = 8.50,
    idle_power_threshold_w: float = 1.5,
    neon_noise_power_max_w: float = 2.2,
    neon_noise_pf_max: float = 0.25,
    baselines: dict[str, dict[str, float]] | None = None,
) -> dict[str, Any]:
    """Detect live standby/vampire power waste and summarize historical prevalence."""
    # Historical phantom-band statistics (excluding neon noise & intentional low-watt devices)
    hist_standby_samples = 0
    hist_standby_pct = 0.0
    if not valid_df.empty and "power" in valid_df.columns:
        p_col = valid_df["power"].astype(float)
        pf_col = (
            valid_df["pf"].astype(float)
            if "pf" in valid_df.columns
            else pd.Series(1.0, index=valid_df.index)
        )
        neon_mask = (p_col <= neon_noise_power_max_w) & (pf_col <= neon_noise_pf_max)
        in_band = (p_col >= idle_power_threshold_w) & (p_col <= STANDBY_MAX_POWER_W) & (~neon_mask)

        if "detected_load" in valid_df.columns and in_band.any():
            loads = valid_df["detected_load"].astype(str)
            intentional_mask = pd.Series(
                [
                    _is_intentional_low_watt_appliance(lbl, float(pw), baselines)
                    for lbl, pw in zip(loads, p_col)
                ],
                index=valid_df.index,
                dtype=bool,
            )
            standby_mask = in_band & (~intentional_mask)
        else:
            standby_mask = in_band

        hist_standby_samples = int(standby_mask.sum())
        hist_standby_pct = round((hist_standby_samples / len(valid_df)) * 100.0, 1)

    base_hist = {
        "historical_standby_samples": hist_standby_samples,
        "historical_standby_pct": hist_standby_pct,
        "tariff_rate_used_bdt": round(marginal_rate_bdt, 2),
    }

    if relay_status == 0 or power_w < idle_power_threshold_w:
        return {
            "detected": False,
            "status": "NONE",
            "power_w": 0.0,
            "yearly_kwh": 0.0,
            "yearly_waste_bdt": 0.0,
            "label": "No Standby Waste Detected",
            **base_hist,
        }

    if is_socket_neon_noise(power_w, pf, neon_noise_power_max_w, neon_noise_pf_max):
        return {
            "detected": False,
            "status": "NEON_NOISE",
            "power_w": round(power_w, 1),
            "yearly_kwh": 0.0,
            "yearly_waste_bdt": 0.0,
            "label": f"Socket Neon Indicator Noise ({power_w:.1f} W) — Ignored",
            **base_hist,
        }

    if not is_unknown and _is_intentional_low_watt_appliance(appliance, power_w, baselines):
        return {
            "detected": False,
            "status": "INTENTIONAL_LOAD",
            "power_w": round(power_w, 1),
            "yearly_kwh": 0.0,
            "yearly_waste_bdt": 0.0,
            "label": f"Active Low-Wattage Load ({appliance}) — Not Vampire Waste",
            **base_hist,
        }

    if idle_power_threshold_w <= power_w <= STANDBY_MAX_POWER_W:
        yearly_kwh = (power_w / 1000.0) * 24.0 * 365.0
        yearly_bdt = yearly_kwh * marginal_rate_bdt
        return {
            "detected": True,
            "status": "WASTE_ACTIVE",
            "power_w": round(power_w, 1),
            "yearly_kwh": round(yearly_kwh, 1),
            "yearly_waste_bdt": round(yearly_bdt, 0),
            "label": f"Phantom Standby Draw ({power_w:.1f} W ≈ ৳{yearly_bdt:.0f}/yr @ ৳{marginal_rate_bdt:.2f}/kWh)",
            **base_hist,
        }

    return {
        "detected": False,
        "status": "ACTIVE_LOAD",
        "power_w": round(power_w, 1),
        "yearly_kwh": 0.0,
        "yearly_waste_bdt": 0.0,
        "label": "No Standby Waste Detected",
        **base_hist,
    }
