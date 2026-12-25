"""Per-Device Energy Disaggregation & Power Quality Analytics.

Attributes sanitized historical telemetry logs (`/history_logs`) to individual
appliances using a two-tier resolution strategy:
  1. Logged edge/session label (`detected_load`) when it matches an active
     calibrated class — preserving Single-Socket Plug-Session Continuity during
     high-power dynamic bursts (e.g., laptop benchmarks).
  2. Memoized `NILMClassifier.predict(power, pf)` backfill for historical rows
     recorded before an appliance was calibrated or while label sync was warming up.

Integrates time-weighted energy (Wh / kWh), active runtime, BERC LT-A cost share,
hourly stacked per-device consumption, and mains power-quality diagnostics.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from app.ml.nilm_classifier import NILMClassifier
from app.ml.peak_analyzer import GRID_PEAK_HOURS
from app.ml.preprocessing import is_socket_neon_noise

DEFAULT_LOG_INTERVAL_SEC = 20.0
MAX_LOG_INTERVAL_SEC = 120.0

NON_APPLIANCE_LABELS = frozenset(
    {
        "",
        "NONE",
        "NO LOAD",
        "RELAY OFF",
        "ML: WAITING",
        "AWAITING ESP32",
        "UNKNOWN LOAD",
    }
)


def _compute_row_durations_sec(df: pd.DataFrame) -> np.ndarray:
    """Estimate duration (seconds) represented by each historical row, capping offline gaps."""
    n = len(df)
    if n == 0:
        return np.array([], dtype=float)
    durations = np.full(n, DEFAULT_LOG_INTERVAL_SEC, dtype=float)
    if "ts_ms" not in df.columns or n < 2:
        return durations

    ts = pd.to_numeric(df["ts_ms"], errors="coerce").to_numpy(dtype=float)
    for idx in range(n - 1):
        if np.isfinite(ts[idx]) and np.isfinite(ts[idx + 1]):
            gap_sec = (ts[idx + 1] - ts[idx]) / 1000.0
            if 0.5 <= gap_sec <= MAX_LOG_INTERVAL_SEC:
                durations[idx] = gap_sec
    if n >= 2 and durations[-2] > 0:
        durations[-1] = min(DEFAULT_LOG_INTERVAL_SEC, durations[-2])
    return durations


def analyze_device_usage(
    valid_df: pd.DataFrame,
    nilm: NILMClassifier,
    bill_res: dict[str, Any],
    live_appliance: str | None = None,
    live_power_w: float = 0.0,
    relay_status: int = 1,
    idle_power_threshold_w: float = 1.5,
    neon_noise_power_max_w: float = 2.2,
    neon_noise_pf_max: float = 0.25,
) -> dict[str, Any]:
    """Compute per-device energy, runtime, BERC cost attribution, and power quality."""
    effective_rate = float(bill_res.get("effective_rate_bdt", 5.26) or 5.26)
    est_monthly_bdt = float(bill_res.get("estimated_monthly_bdt", 0.0) or 0.0)
    est_monthly_kwh = float(bill_res.get("estimated_monthly_kwh", 0.0) or 0.0)

    active_live_device = (
        live_appliance
        if (
            relay_status == 1
            and live_power_w >= idle_power_threshold_w
            and live_appliance
            and live_appliance not in NON_APPLIANCE_LABELS
            and not str(live_appliance).startswith("FAULT")
        )
        else (
            "UNRECOGNIZED"
            if (
                relay_status == 1
                and live_power_w >= idle_power_threshold_w
                and live_appliance == "UNKNOWN LOAD"
            )
            else None
        )
    )

    if valid_df.empty:
        return {
            "has_usage": False,
            "window_hours": 0.0,
            "monitored_minutes": 0.0,
            "active_minutes": 0.0,
            "duty_cycle_pct": 0.0,
            "total_energy_wh": 0.0,
            "total_energy_kwh": 0.0,
            "total_cost_bdt": 0.0,
            "top_device": active_live_device,
            "top_device_share_pct": 100.0 if active_live_device else 0.0,
            "devices": [],
            "hourly_by_device": [],
            "power_quality": {
                "min_voltage_v": 0.0,
                "mean_voltage_v": 0.0,
                "max_voltage_v": 0.0,
                "std_voltage_v": 0.0,
                "mean_pf": 0.0,
                "apparent_utilization_pct": 0.0,
            },
        }

    # Sort chronologically when timestamps exist
    work = valid_df.copy()
    if "ts_ms" in work.columns and work["ts_ms"].notna().any():
        work["_sort_ts"] = pd.to_numeric(work["ts_ms"], errors="coerce")
        work["_orig_idx"] = np.arange(len(work))
        work = work.sort_values(["_sort_ts", "_orig_idx"], na_position="first").reset_index(
            drop=True
        )

    dt_sec = _compute_row_durations_sec(work)
    work["dt_sec"] = dt_sec

    voltages = work["voltage"].to_numpy(dtype=float)
    powers = work["power"].to_numpy(dtype=float)
    pfs = work["pf"].to_numpy(dtype=float)

    monitored_sec = float(dt_sec.sum())
    window_hours = monitored_sec / 3600.0
    if "ts_ms" in work.columns:
        valid_ts = pd.to_numeric(work["ts_ms"], errors="coerce").dropna()
        if len(valid_ts) >= 2:
            span_h = (float(valid_ts.max()) - float(valid_ts.min())) / 3_600_000.0
            window_hours = max(window_hours, span_h)

    # Identify active load rows (excluding socket neon indicator noise)
    active_mask = np.array(
        [
            p >= idle_power_threshold_w
            and not is_socket_neon_noise(p, f, neon_noise_power_max_w, neon_noise_pf_max)
            for p, f in zip(powers, pfs)
        ],
        dtype=bool,
    )

    # Resolve appliance label for each active row
    known_classes = set(nilm.classes_)
    pred_cache: dict[tuple[float, float], str] = {}
    resolved_labels = np.full(len(work), "IDLE", dtype=object)

    raw_loads = (
        work["detected_load"].astype(str).tolist()
        if "detected_load" in work.columns
        else [""] * len(work)
    )

    for idx in np.flatnonzero(active_mask):
        p_val = float(powers[idx])
        pf_val = float(pfs[idx])
        key = (round(p_val, 1), round(pf_val, 2))
        cached = pred_cache.get(key)
        if cached is None:
            pred = nilm.predict(p_val, pf_val)
            cached = "UNRECOGNIZED" if pred["is_unknown"] else str(pred["appliance"])
            pred_cache[key] = cached

        raw = raw_loads[idx].strip().upper()
        if raw in known_classes and not raw.startswith("FAULT"):
            if cached == raw or cached == "UNRECOGNIZED":
                # Keep logged label when classifier agrees OR during an uncalibrated
                # dynamic session burst (e.g., 140 W laptop benchmark on PREDATORLAPTOP).
                resolved_labels[idx] = raw
                continue
            # Classifier positively matched a different class: keep `raw` only if `(p, pf)`
            # still lies inside `raw`'s calibrated trajectory; otherwise heal stale label.
            if nilm.ood_distance_for(p_val, pf_val, raw) <= nilm.ood_distance_threshold:
                resolved_labels[idx] = raw
                continue

        resolved_labels[idx] = cached

    work["resolved_device"] = resolved_labels
    work["energy_wh"] = powers * (dt_sec / 3600.0)
    apparent_va = np.where(active_mask, powers / np.clip(pfs, 0.05, 1.0), 0.0)
    work["apparent_vah"] = apparent_va * (dt_sec / 3600.0)

    active_rows = work[active_mask]
    active_sec = float(active_rows["dt_sec"].sum()) if not active_rows.empty else 0.0
    total_wh = float(active_rows["energy_wh"].sum()) if not active_rows.empty else 0.0
    total_vah = float(active_rows["apparent_vah"].sum()) if not active_rows.empty else 0.0
    duty_cycle_pct = (active_sec / monitored_sec * 100.0) if monitored_sec > 0.0 else 0.0

    # Power quality metrics
    mean_pf = (
        float(np.average(active_rows["pf"].to_numpy(dtype=float), weights=active_rows["dt_sec"]))
        if active_sec > 0.0
        else 0.0
    )
    apparent_util_pct = (total_wh / total_vah * 100.0) if total_vah > 0.0 else 0.0

    power_quality = {
        "min_voltage_v": round(float(voltages.min()), 1),
        "mean_voltage_v": round(float(voltages.mean()), 1),
        "max_voltage_v": round(float(voltages.max()), 1),
        "std_voltage_v": round(float(voltages.std(ddof=0)), 2),
        "mean_pf": round(mean_pf, 2),
        "apparent_utilization_pct": round(min(100.0, apparent_util_pct), 1),
    }

    # Aggregate per-device statistics
    devices: list[dict[str, Any]] = []
    if not active_rows.empty and total_wh > 0.0:
        for dev_name, grp in active_rows.groupby("resolved_device"):
            dev_str = str(dev_name)
            dev_wh = float(grp["energy_wh"].sum())
            dev_sec = float(grp["dt_sec"].sum())
            share_pct = (dev_wh / total_wh * 100.0) if total_wh > 0.0 else 0.0
            runtime_share = (dev_sec / active_sec * 100.0) if active_sec > 0.0 else 0.0
            avg_p = (dev_wh * 3600.0 / dev_sec) if dev_sec > 0.0 else float(grp["power"].mean())
            avg_dev_pf = (
                float(np.average(grp["pf"].to_numpy(dtype=float), weights=grp["dt_sec"]))
                if dev_sec > 0.0
                else float(grp["pf"].mean())
            )

            last_seen: str | None = None
            if "timestamp_bdt" in grp.columns:
                ts_vals = grp["timestamp_bdt"].dropna()
                if not ts_vals.empty:
                    iso_str = str(ts_vals.iloc[-1])
                    # Extract HH:MM from ISO string YYYY-MM-DDTHH:MM:SS+06:00
                    if "T" in iso_str and len(iso_str.split("T")[1]) >= 5:
                        last_seen = iso_str.split("T")[1][:5]

            devices.append(
                {
                    "appliance": dev_str,
                    "is_unrecognized": dev_str == "UNRECOGNIZED",
                    "is_active_now": dev_str == active_live_device,
                    "energy_wh": round(dev_wh, 2),
                    "energy_kwh": round(dev_wh / 1000.0, 4),
                    "share_pct": round(share_pct, 1),
                    "active_minutes": round(dev_sec / 60.0, 1),
                    "runtime_share_pct": round(runtime_share, 1),
                    "avg_power_w": round(avg_p, 1),
                    "min_power_w": round(float(grp["power"].min()), 1),
                    "peak_power_w": round(float(grp["power"].max()), 1),
                    "avg_pf": round(avg_dev_pf, 2),
                    "estimated_cost_bdt": round((dev_wh / 1000.0) * effective_rate, 2),
                    "monthly_cost_share_bdt": round((share_pct / 100.0) * est_monthly_bdt, 1),
                    "monthly_kwh_share": round((share_pct / 100.0) * est_monthly_kwh, 2),
                    "samples": int(len(grp)),
                    "last_seen_bdt": last_seen or "--",
                }
            )

        devices.sort(key=lambda d: (float(d["energy_wh"]), int(d["samples"])), reverse=True)

    # Hourly stacked per-device energy (Wh) & voltage stability profile
    hourly_by_device: list[dict[str, Any]] = []
    if "hour_bdt" in work.columns:
        dated = work.dropna(subset=["hour_bdt"]).copy()
        if not dated.empty:
            dated["hour_bdt"] = dated["hour_bdt"].astype(int)
            for hr, h_grp in dated.groupby("hour_bdt", sort=True):
                hour_int = int(hr)
                h_active = h_grp[h_grp["resolved_device"] != "IDLE"]
                by_dev: dict[str, float] = {}
                if not h_active.empty:
                    for dev_name, d_grp in h_active.groupby("resolved_device"):
                        wh_val = round(float(d_grp["energy_wh"].sum()), 2)
                        if wh_val > 0.0:
                            by_dev[str(dev_name)] = wh_val

                hourly_by_device.append(
                    {
                        "hour": hour_int,
                        "label": f"{hour_int:02d}:00",
                        "total_wh": round(float(h_active["energy_wh"].sum()), 2)
                        if not h_active.empty
                        else 0.0,
                        "avg_power_w": round(float(h_grp["power"].mean()), 1),
                        "max_power_w": round(float(h_grp["power"].max()), 1),
                        "avg_voltage_v": round(float(h_grp["voltage"].mean()), 1),
                        "samples": int(len(h_grp)),
                        "is_grid_peak": hour_int in GRID_PEAK_HOURS,
                        "by_device_wh": by_dev,
                    }
                )

    top_dev = devices[0]["appliance"] if devices else active_live_device
    top_share = float(devices[0]["share_pct"]) if devices else (100.0 if active_live_device else 0.0)

    return {
        "has_usage": len(devices) > 0,
        "window_hours": round(window_hours, 1),
        "monitored_minutes": round(monitored_sec / 60.0, 1),
        "active_minutes": round(active_sec / 60.0, 1),
        "duty_cycle_pct": round(min(100.0, duty_cycle_pct), 1),
        "total_energy_wh": round(total_wh, 2),
        "total_energy_kwh": round(total_wh / 1000.0, 4),
        "total_cost_bdt": round((total_wh / 1000.0) * effective_rate, 2),
        "top_device": top_dev,
        "top_device_share_pct": round(top_share, 1),
        "devices": devices,
        "hourly_by_device": hourly_by_device,
        "power_quality": power_quality,
    }
