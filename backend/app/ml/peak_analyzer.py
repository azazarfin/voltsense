"""Module 5: Time-Series Peak Demand Hours Analyzer (UTC+6 Bangladesh Time).

Aggregates sanitized historical readings by local Bangladesh hour-of-day (BDT,
UTC+6) using Firebase server timestamps or decoded Push-ID timestamps.

Also computes consumption share inside Bangladesh's official utility grid peak
window (5:00 PM - 11:00 PM BDT, hours 17-22) versus off-peak hours to guide
demand-side load shifting in Module 7.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pandas as pd

from app.ml.preprocessing import current_bdt_datetime

# Bangladesh national utility grid evening peak window: 5:00 PM - 11:00 PM BDT
GRID_PEAK_HOURS = set(range(17, 23))
GRID_PEAK_WINDOW_LABEL = "5:00 PM – 11:00 PM"


def _fmt_12h(dt: datetime) -> str:
    return dt.strftime("%I:%M %p").lstrip("0")


def format_hour_window(hour: int) -> str:
    """Format an integer hour (0-23) cleanly, e.g. 20 -> '8:00 PM – 9:00 PM'."""
    start = datetime(2026, 1, 1, hour % 24, 0)
    end = start + timedelta(hours=1)
    return f"{_fmt_12h(start)} – {_fmt_12h(end)}"


def analyze_peak_hours(valid_df: pd.DataFrame, live_power_w: float) -> dict[str, Any]:
    """Compute hourly load profile, peak hour window, and grid peak-vs-off-peak share."""
    now_hour = current_bdt_datetime().hour
    currently_peak = now_hour in GRID_PEAK_HOURS

    if valid_df.empty or "hour_bdt" not in valid_df.columns:
        return {
            "has_history": False,
            "peak_hour": now_hour,
            "peak_window": format_hour_window(now_hour),
            "peak_avg_power_w": round(live_power_w, 1),
            "max_recorded_power_w": round(live_power_w, 1),
            "hourly_profile": [],
            "grid_peak_window": GRID_PEAK_WINDOW_LABEL,
            "is_currently_grid_peak": currently_peak,
            "grid_peak_share_pct": 0.0,
            "grid_peak_avg_power_w": 0.0,
            "off_peak_avg_power_w": 0.0,
            "summary": f"Collecting hourly logs (current load {live_power_w:.1f} W)",
        }

    dated = valid_df.dropna(subset=["hour_bdt"]).copy()
    if dated.empty:
        max_p = float(valid_df["power"].astype(float).max())
        return {
            "has_history": False,
            "peak_hour": None,
            "peak_window": "Pending timestamped logs",
            "peak_avg_power_w": round(float(valid_df["power"].astype(float).mean()), 1),
            "max_recorded_power_w": round(max_p, 1),
            "hourly_profile": [],
            "grid_peak_window": GRID_PEAK_WINDOW_LABEL,
            "is_currently_grid_peak": currently_peak,
            "grid_peak_share_pct": 0.0,
            "grid_peak_avg_power_w": 0.0,
            "off_peak_avg_power_w": 0.0,
            "summary": f"Max recorded load {max_p:.1f} W (awaiting timestamps)",
        }

    dated["hour_bdt"] = dated["hour_bdt"].astype(int)
    grouped = (
        dated.groupby("hour_bdt")["power"]
        .agg(["mean", "max", "count"])
        .reset_index()
        .sort_values("hour_bdt")
    )

    hourly_profile = [
        {
            "hour": int(row["hour_bdt"]),
            "label": f"{int(row['hour_bdt']):02d}:00",
            "avg_power_w": round(float(row["mean"]), 1),
            "max_power_w": round(float(row["max"]), 1),
            "samples": int(row["count"]),
            "is_grid_peak": int(row["hour_bdt"]) in GRID_PEAK_HOURS,
        }
        for _, row in grouped.iterrows()
    ]

    peak_row = grouped.loc[grouped["mean"].idxmax()]
    peak_hour = int(peak_row["hour_bdt"])
    peak_avg = float(peak_row["mean"])
    max_recorded = float(dated["power"].max())
    window = format_hour_window(peak_hour)

    peak_mask = dated["hour_bdt"].isin(GRID_PEAK_HOURS)
    peak_rows = dated[peak_mask]
    off_peak_rows = dated[~peak_mask]

    total_power_sum = float(dated["power"].sum())
    peak_power_sum = float(peak_rows["power"].sum())
    grid_peak_share_pct = (peak_power_sum / total_power_sum * 100.0) if total_power_sum > 0.0 else 0.0
    grid_peak_avg = float(peak_rows["power"].mean()) if not peak_rows.empty else 0.0
    off_peak_avg = float(off_peak_rows["power"].mean()) if not off_peak_rows.empty else 0.0

    return {
        "has_history": True,
        "peak_hour": peak_hour,
        "peak_window": window,
        "peak_avg_power_w": round(peak_avg, 1),
        "max_recorded_power_w": round(max_recorded, 1),
        "hourly_profile": hourly_profile,
        "grid_peak_window": GRID_PEAK_WINDOW_LABEL,
        "is_currently_grid_peak": currently_peak,
        "grid_peak_share_pct": round(grid_peak_share_pct, 1),
        "grid_peak_avg_power_w": round(grid_peak_avg, 1),
        "off_peak_avg_power_w": round(off_peak_avg, 1),
        "summary": f"Peak demand {window} (avg {peak_avg:.1f} W, max {max_recorded:.1f} W)",
    }
