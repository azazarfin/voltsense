"""Module 2: Monthly Bill Projection & BERC Residential (LT-A) Tariff Engine.

Implements official Bangladesh Energy Regulatory Commission (BERC) Residential
(LT-A) progressive retail electricity slabs effective June 2026:
  - Lifeline (0-50 kWh)   : 4.63 BDT/kWh (only when total monthly usage <= 50 kWh)
  - Step 1   (0-75 kWh)   : 5.26 BDT/kWh (standard progressive slabs begin here)
  - Step 2   (76-200 kWh) : 8.50 BDT/kWh
  - Step 3   (201-300 kWh): 9.10 BDT/kWh
  - Step 4   (301-400 kWh): 9.62 BDT/kWh
  - Step 5   (401-600 kWh): 15.01 BDT/kWh
  - Step 6   (600+ kWh)   : 17.35 BDT/kWh

Frozen-hardware adaptation:
  Excludes post-relay `voltage == 0` rows before estimating average power, and
  uses time-weighted trapezoidal integration when valid timestamps span >= 2 min
  (capping long offline gaps at 5 min so an unplugged overnight socket does not
  skew the average load).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class TariffSlab:
    name: str
    lower_kwh: float
    upper_kwh: float | None  # None = unbounded top slab
    rate_bdt: float


LIFELINE_SLAB = TariffSlab("Lifeline (0–50 kWh)", 0.0, 50.0, 4.63)

# Official BERC Residential (LT-A) Progressive Slabs — Effective June 2026
BERC_RESIDENTIAL_SLABS: tuple[TariffSlab, ...] = (
    TariffSlab("Step 1 (0–75 kWh)", 0.0, 75.0, 5.26),
    TariffSlab("Step 2 (76–200 kWh)", 75.0, 200.0, 8.50),
    TariffSlab("Step 3 (201–300 kWh)", 200.0, 300.0, 9.10),
    TariffSlab("Step 4 (301–400 kWh)", 300.0, 400.0, 9.62),
    TariffSlab("Step 5 (401–600 kWh)", 400.0, 600.0, 15.01),
    TariffSlab("Step 6 (600+ kWh)", 600.0, None, 17.35),
)

# Cap individual timestamp gaps during trapezoidal averaging so multi-hour
# unplugged breaks do not dominate the mean power estimate.
MAX_INTEGRATION_GAP_SEC = 300.0


def calculate_berc_bill(units_kwh: float, allow_lifeline: bool = True) -> dict[str, Any]:
    """Compute BERC LT-A residential electricity bill with slab-by-slab breakdown."""
    units = max(0.0, float(units_kwh))
    is_lifeline = allow_lifeline and 0.0 < units <= 50.0

    breakdown: list[dict[str, Any]] = []
    if is_lifeline:
        total_bdt = units * LIFELINE_SLAB.rate_bdt
        active_slab_name = LIFELINE_SLAB.name
        marginal_rate = LIFELINE_SLAB.rate_bdt
        breakdown.append(
            {
                "slab": LIFELINE_SLAB.name,
                "rate_bdt": LIFELINE_SLAB.rate_bdt,
                "units_kwh": round(units, 2),
                "cost_bdt": round(total_bdt, 2),
            }
        )
        for slab in BERC_RESIDENTIAL_SLABS:
            breakdown.append(
                {
                    "slab": slab.name,
                    "rate_bdt": slab.rate_bdt,
                    "units_kwh": 0.0,
                    "cost_bdt": 0.0,
                }
            )
    else:
        breakdown.append(
            {
                "slab": LIFELINE_SLAB.name,
                "rate_bdt": LIFELINE_SLAB.rate_bdt,
                "units_kwh": 0.0,
                "cost_bdt": 0.0,
            }
        )
        remaining = units
        total_bdt = 0.0
        active_slab_name = BERC_RESIDENTIAL_SLABS[0].name
        marginal_rate = BERC_RESIDENTIAL_SLABS[0].rate_bdt

        for slab in BERC_RESIDENTIAL_SLABS:
            if remaining <= 0.0:
                slab_units = 0.0
            elif slab.upper_kwh is None:
                slab_units = remaining
            else:
                slab_cap = slab.upper_kwh - slab.lower_kwh
                slab_units = min(remaining, slab_cap)

            slab_cost = slab_units * slab.rate_bdt
            total_bdt += slab_cost
            remaining -= slab_units

            if slab_units > 0.0:
                active_slab_name = slab.name
                marginal_rate = slab.rate_bdt

            breakdown.append(
                {
                    "slab": slab.name,
                    "rate_bdt": slab.rate_bdt,
                    "units_kwh": round(slab_units, 2),
                    "cost_bdt": round(slab_cost, 2),
                }
            )

    effective_rate = (
        (total_bdt / units)
        if units > 0.0
        else (LIFELINE_SLAB.rate_bdt if allow_lifeline else BERC_RESIDENTIAL_SLABS[0].rate_bdt)
    )
    return {
        "tariff_authority": "BERC (LT-A, June 2026)",
        "units_kwh": round(units, 2),
        "total_bdt": round(total_bdt, 2),
        "effective_rate_bdt": round(effective_rate, 2),
        "marginal_rate_bdt": marginal_rate,
        "active_slab": active_slab_name,
        "breakdown": breakdown,
    }


def _estimate_average_power_w(
    valid_history_df: pd.DataFrame,
    live_power_w: float,
    relay_status: int,
) -> tuple[float, int, str]:
    """Estimate mean power (W) via gap-capped time-weighted integration or sample mean."""
    if valid_history_df.empty or "power" not in valid_history_df.columns:
        avg_p = float(live_power_w) if relay_status == 1 else 0.0
        return avg_p, 0, "live_instantaneous"

    sample_count = int(len(valid_history_df))
    powers = valid_history_df["power"].astype(float).to_numpy()

    # Use time-weighted trapezoidal integration when valid timestamps exist
    if "ts_ms" in valid_history_df.columns and sample_count >= 2:
        ts_series = pd.to_numeric(valid_history_df["ts_ms"], errors="coerce")
        valid_ts_mask = ts_series.notna().to_numpy()
        if valid_ts_mask.sum() >= 2:
            ts_sec = ts_series[valid_ts_mask].to_numpy(dtype=float) / 1000.0
            p_ts = powers[valid_ts_mask]
            order = np.argsort(ts_sec)
            ts_sec = ts_sec[order]
            p_ts = p_ts[order]

            dt = np.diff(ts_sec)
            valid_dt = (dt > 0.0) & (dt <= MAX_INTEGRATION_GAP_SEC)
            if valid_dt.any():
                dt_used = dt[valid_dt]
                p_mid = 0.5 * (p_ts[:-1][valid_dt] + p_ts[1:][valid_dt])
                total_sec = float(dt_used.sum())
                if total_sec >= 60.0:
                    weighted_avg = float(np.dot(p_mid, dt_used) / total_sec)
                    return (
                        weighted_avg,
                        sample_count,
                        f"time_weighted ({sample_count} valid logs, {total_sec / 60.0:.1f} min)",
                    )

    avg_p = float(powers.mean())
    basis = f"historical_mean ({sample_count} valid samples)"
    if sample_count < 10 and relay_status == 1 and live_power_w > 0.0:
        avg_p = (avg_p * sample_count + live_power_w) / (sample_count + 1)
        basis = f"blended_live_history ({sample_count} samples)"
    return avg_p, sample_count, basis


def project_monthly_bill(
    valid_history_df: pd.DataFrame,
    live_power_w: float,
    relay_status: int,
) -> dict[str, Any]:
    """Project 30-day consumption and BERC LT-A bill from valid (`voltage > 0`) logs."""
    avg_power_w, sample_count, basis = _estimate_average_power_w(
        valid_history_df, live_power_w=live_power_w, relay_status=relay_status
    )

    avg_kw = max(0.0, avg_power_w) / 1000.0
    daily_kwh = avg_kw * 24.0
    monthly_kwh = daily_kwh * 30.0
    bill = calculate_berc_bill(monthly_kwh)

    live_monthly_kwh = (
        (max(0.0, live_power_w) / 1000.0) * 24.0 * 30.0 if relay_status == 1 else 0.0
    )
    live_bill = calculate_berc_bill(live_monthly_kwh)

    return {
        "tariff_authority": bill["tariff_authority"],
        "avg_power_w": round(avg_power_w, 1),
        "estimated_daily_kwh": round(daily_kwh, 2),
        "estimated_monthly_kwh": bill["units_kwh"],
        "estimated_monthly_bdt": bill["total_bdt"],
        "effective_rate_bdt": bill["effective_rate_bdt"],
        "marginal_rate_bdt": bill["marginal_rate_bdt"],
        "active_slab": bill["active_slab"],
        "slab_breakdown": bill["breakdown"],
        "live_continuous_monthly_bdt": live_bill["total_bdt"],
        "basis": basis,
        "valid_sample_count": sample_count,
    }
