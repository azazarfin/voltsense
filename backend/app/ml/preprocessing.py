"""Shared Telemetry Preprocessing & Frozen-Hardware Data Hygiene.

Handles physical constraints of the frozen ESP32 + PZEM-004T v3.0 board:
1. Post-relay PZEM AC sense: whenever the relay opens (`relay_status == 0`),
   the PZEM loses AC power and reports `voltage = 0.0, power = 0.0, pf = 0.0`.
   Those rows are cleanly separated so they never corrupt Isolation Forest
   training, monthly bill averages, or hourly peak profiles.
2. Cold-boot / Modbus glitch rejection: physically impossible frames outside
   the PZEM-004T hardware envelope (V > 320 V, I > 110 A, P > 25 kW, PF > 1.05)
   are discarded before any ML module sees them.
3. Socket neon indicator noise filtering: suppresses ~1.5-2.2 W low-PF (<0.25)
   parasitic readings from the TESLA multi-socket neon indicator lamp.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import pandas as pd

BDT_TZ = timezone(timedelta(hours=6))

# Physical envelope of PZEM-004T v3.0 (100A CT, 80-260V rated, margin for surges)
MAX_SANE_VOLTAGE_V = 320.0
MAX_SANE_CURRENT_A = 110.0
MAX_SANE_POWER_W = 25_000.0
MAX_SANE_PF = 1.05


@dataclass(frozen=True)
class CleanLiveTelemetry:
    """Validated, hardware-aware snapshot of the latest ESP32 reading."""

    has_live: bool
    voltage_v: float
    current_a: float
    power_w: float
    energy_kwh: float
    pf: float
    relay_status: int
    fault: str
    demo_mode: int
    is_glitched_frame: bool
    ts_ms: int | None


@dataclass(frozen=True)
class PreparedHistory:
    """Sanitized historical DataFrames and hygiene counts for downstream ML modules."""

    valid_df: pd.DataFrame
    active_df: pd.DataFrame
    total_rows: int
    valid_voltage_rows: int
    active_load_rows: int
    filtered_zero_v_rows: int
    filtered_corrupt_rows: int
    latest_row_id: str | None


def is_socket_neon_noise(
    power_w: float,
    pf: float,
    neon_noise_power_max_w: float = 2.2,
    neon_noise_pf_max: float = 0.25,
) -> bool:
    """Return True if reading matches the socket's red neon indicator parasitic draw."""
    return 0.0 < power_w <= neon_noise_power_max_w and pf <= neon_noise_pf_max


def sanitize_live_telemetry(live_data: dict[str, Any] | None) -> CleanLiveTelemetry:
    """Parse and physically validate the latest `/live_data` dictionary."""
    has_live = isinstance(live_data, dict) and len(live_data) > 0
    if not has_live:
        return CleanLiveTelemetry(
            has_live=False,
            voltage_v=0.0,
            current_a=0.0,
            power_w=0.0,
            energy_kwh=0.0,
            pf=0.0,
            relay_status=1,
            fault="NONE",
            demo_mode=0,
            is_glitched_frame=False,
            ts_ms=None,
        )

    assert live_data is not None
    v = float(live_data.get("voltage", 0.0) or 0.0)
    i = float(live_data.get("current", 0.0) or 0.0)
    p = float(live_data.get("power", 0.0) or 0.0)
    e = float(live_data.get("energy", 0.0) or 0.0)
    pf = float(live_data.get("pf", 0.0) or 0.0)
    relay_status = int(live_data.get("relay_status", 1 if v > 0 else 0))
    fault = str(live_data.get("fault", "NONE") or "NONE").strip().upper()
    demo_mode = int(live_data.get("demo_mode", 0) or 0)
    raw_ts = live_data.get("ts")
    ts_ms = int(raw_ts) if isinstance(raw_ts, (int, float)) and raw_ts > 0 else None

    glitched = (
        v < 0.0
        or v > MAX_SANE_VOLTAGE_V
        or i < 0.0
        or i > MAX_SANE_CURRENT_A
        or p < 0.0
        or p > MAX_SANE_POWER_W
        or pf < 0.0
        or pf > MAX_SANE_PF
    )

    if relay_status == 0 or glitched:
        v = 0.0
        i = 0.0
        p = 0.0
        pf = 0.0

    # Clamp minor ADC rounding like 1.01 PF to physical ceiling 1.0
    pf = min(1.0, max(0.0, pf))

    return CleanLiveTelemetry(
        has_live=True,
        voltage_v=v,
        current_a=i,
        power_w=p,
        energy_kwh=max(0.0, e),
        pf=pf,
        relay_status=relay_status,
        fault=fault,
        demo_mode=demo_mode,
        is_glitched_frame=glitched,
        ts_ms=ts_ms,
    )


def prepare_history_frames(
    history_records: list[dict[str, Any]],
    idle_power_threshold_w: float = 1.5,
) -> PreparedHistory:
    """Split raw Firebase history logs into valid-voltage and active-load DataFrames."""
    if not history_records:
        empty = pd.DataFrame()
        return PreparedHistory(
            valid_df=empty,
            active_df=empty,
            total_rows=0,
            valid_voltage_rows=0,
            active_load_rows=0,
            filtered_zero_v_rows=0,
            filtered_corrupt_rows=0,
            latest_row_id=None,
        )

    hist_df = pd.DataFrame(history_records)
    latest_id = (
        str(history_records[-1]["id"])
        if isinstance(history_records[-1], dict) and history_records[-1].get("id")
        else None
    )

    if "voltage" not in hist_df.columns:
        empty = pd.DataFrame()
        return PreparedHistory(
            valid_df=empty,
            active_df=empty,
            total_rows=len(history_records),
            valid_voltage_rows=0,
            active_load_rows=0,
            filtered_zero_v_rows=0,
            filtered_corrupt_rows=len(history_records),
            latest_row_id=latest_id,
        )

    v_col = pd.to_numeric(hist_df["voltage"], errors="coerce").fillna(0.0)
    p_col = (
        pd.to_numeric(hist_df["power"], errors="coerce").fillna(0.0)
        if "power" in hist_df.columns
        else pd.Series(0.0, index=hist_df.index)
    )
    i_col = (
        pd.to_numeric(hist_df["current"], errors="coerce").fillna(0.0)
        if "current" in hist_df.columns
        else pd.Series(0.0, index=hist_df.index)
    )
    pf_col = (
        pd.to_numeric(hist_df["pf"], errors="coerce").fillna(0.0)
        if "pf" in hist_df.columns
        else pd.Series(0.0, index=hist_df.index)
    )

    zero_v_mask = v_col <= 0.0
    sane_mask = (
        (v_col > 0.0)
        & (v_col <= MAX_SANE_VOLTAGE_V)
        & (p_col >= 0.0)
        & (p_col <= MAX_SANE_POWER_W)
        & (i_col >= 0.0)
        & (i_col <= MAX_SANE_CURRENT_A)
        & (pf_col >= 0.0)
        & (pf_col <= MAX_SANE_PF)
    )

    filtered_zero_v_rows = int(zero_v_mask.sum())
    filtered_corrupt_rows = int((~zero_v_mask & ~sane_mask).sum())

    valid_df = hist_df[sane_mask].copy()
    valid_df["voltage"] = v_col[sane_mask].to_numpy()
    valid_df["power"] = p_col[sane_mask].to_numpy()
    valid_df["current"] = i_col[sane_mask].to_numpy()
    valid_df["pf"] = pf_col[sane_mask].clip(0.0, 1.0).to_numpy()

    active_df = valid_df[valid_df["power"] >= idle_power_threshold_w].copy()

    return PreparedHistory(
        valid_df=valid_df,
        active_df=active_df,
        total_rows=len(history_records),
        valid_voltage_rows=int(len(valid_df)),
        active_load_rows=int(len(active_df)),
        filtered_zero_v_rows=filtered_zero_v_rows,
        filtered_corrupt_rows=filtered_corrupt_rows,
        latest_row_id=latest_id,
    )


def current_bdt_datetime() -> datetime:
    """Return current timezone-aware Bangladesh Standard Time (UTC+6)."""
    return datetime.now(BDT_TZ)
