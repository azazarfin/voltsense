"""Module 3: Hybrid Calibration-Anchored Isolation Forest + Envelope Anomaly Detection.

Trains a cached `scikit-learn` Isolation Forest on 3 orthogonal electrical
features from valid active telemetry anchored with calibrated appliance profiles:
    X = [Active Power (W), Line Voltage (V), Power Factor (PF)]

Why Calibration-Anchored & Class-Conditional?
  1. Eliminates Appliance-Switch False Positives: On a multi-appliance smart
     socket, running a 60 W laptop for 5 hours (1,000 logs) and then switching to
     a freshly calibrated 10 W external monitor (e.g., MSI Pro MP225) would cause
     a purely historical Isolation Forest to flag the 10 W monitor as a rare
     density outlier against the laptop's 56 W historical mean. Anchoring the
     forest with calibrated `[Power, PF]` clusters at nominal mains voltage — and
     evaluating recognized appliances against their own calibrated operating
     envelope — prevents false alerts when switching between healthy devices.
  2. Preserves True Fault Sensitivity: Uncalibrated/unknown loads, degraded
     appliances (`WARNING` / `DEGRADED`), overload proximity (>=90% of 250 W),
     and line-voltage sags (<185 V), surges (>=98% of 265 V), or >3.5-sigma grid
     excursions are always flagged immediately.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

ANOMALY_FEATURE_COLS = ["power", "voltage", "pf"]


class AnomalyDetector:
    """Cached Isolation Forest trained on active `[power, voltage, pf]` + calibrated anchors."""

    def __init__(
        self,
        contamination: float = 0.03,
        min_samples: int = 12,
        refit_delta: int = 10,
        idle_power_threshold_w: float = 1.5,
        max_power_w: float = 250.0,
        max_voltage_v: float = 265.0,
        min_voltage_v: float = 185.0,
    ) -> None:
        self.contamination = contamination
        self.min_samples = min_samples
        self.refit_delta = refit_delta
        self.idle_power_threshold_w = idle_power_threshold_w
        self.max_power_w = max_power_w
        self.max_voltage_v = max_voltage_v
        self.min_voltage_v = min_voltage_v

        self._model: IsolationForest | None = None
        self._trained_count: int = 0
        self._last_trained_row_id: str | None = None
        self._last_calibration_sig: str | None = None
        self._seen_row_updates: int = 0
        self._last_seen_row_id: str | None = None

        self._power_mean: float = 0.0
        self._power_std: float = 0.0
        self._voltage_mean: float = 0.0
        self._voltage_std: float = 0.0

    def _extract_features(self, active_df: pd.DataFrame) -> np.ndarray:
        return active_df[ANOMALY_FEATURE_COLS].astype(float).fillna(0.0).to_numpy()

    def _build_training_matrix(
        self,
        hist_features: np.ndarray,
        v_mean: float,
        v_std: float,
        calibration_df: pd.DataFrame | None,
    ) -> np.ndarray:
        """Combine historical active telemetry with calibrated appliance anchor clusters."""
        if (
            calibration_df is None
            or calibration_df.empty
            or not {"Power", "PF", "Appliance"}.issubset(calibration_df.columns)
        ):
            return hist_features

        n_hist = len(hist_features)
        classes = calibration_df["Appliance"].unique()
        # Ensure each calibrated appliance represents >= ~8% density so IsolationForest
        # never treats a freshly calibrated device as a <3% contamination outlier.
        target_per_class = max(16, int(np.ceil((0.10 * n_hist) / max(1, len(classes)))))
        rng = np.random.default_rng(42)
        v_jitter_scale = max(1.2, min(v_std, 4.0))

        anchor_blocks: list[np.ndarray] = [hist_features]
        for _, grp in calibration_df.groupby("Appliance"):
            p_vals = pd.to_numeric(grp["Power"], errors="coerce").dropna().to_numpy(dtype=float)
            pf_vals = (
                pd.to_numeric(grp["PF"], errors="coerce")
                .dropna()
                .clip(0.0, 1.0)
                .to_numpy(dtype=float)
            )
            m = min(len(p_vals), len(pf_vals))
            if m == 0:
                continue
            reps = max(1, int(np.ceil(target_per_class / m)))
            p_rep = np.tile(p_vals[:m], reps)[:target_per_class]
            pf_rep = np.tile(pf_vals[:m], reps)[:target_per_class]
            v_rep = np.clip(
                v_mean + rng.normal(0.0, v_jitter_scale, size=len(p_rep)),
                self.min_voltage_v + 5.0,
                self.max_voltage_v - 5.0,
            )
            anchor_blocks.append(np.column_stack([p_rep, v_rep, pf_rep]))

        return np.vstack(anchor_blocks)

    def _fit_if_needed(
        self,
        active_df: pd.DataFrame,
        calibration_df: pd.DataFrame | None = None,
        calibration_sig: str | None = None,
    ) -> None:
        n = len(active_df)
        if n < self.min_samples:
            return

        latest_id = (
            str(active_df["id"].iloc[-1])
            if "id" in active_df.columns and not active_df["id"].empty
            else f"len:{n}"
        )

        if latest_id != self._last_seen_row_id:
            self._last_seen_row_id = latest_id
            self._seen_row_updates += 1

        need_initial_fit = self._model is None
        calibration_changed = (
            calibration_sig is not None and calibration_sig != self._last_calibration_sig
        )
        count_changed_enough = abs(n - self._trained_count) >= self.refit_delta
        sliding_window_advanced = (
            latest_id != self._last_trained_row_id and self._seen_row_updates >= self.refit_delta
        )

        if not (
            need_initial_fit
            or calibration_changed
            or count_changed_enough
            or sliding_window_advanced
        ):
            return

        hist_features = self._extract_features(active_df)
        p_mean = float(active_df["power"].astype(float).mean())
        p_std = float(active_df["power"].astype(float).std(ddof=0))
        v_mean = float(active_df["voltage"].astype(float).mean())
        v_std = float(active_df["voltage"].astype(float).std(ddof=0))

        train_matrix = self._build_training_matrix(hist_features, v_mean, v_std, calibration_df)
        model = IsolationForest(
            n_estimators=100,
            contamination=self.contamination,
            random_state=42,
        )
        model.fit(train_matrix)

        self._model = model
        self._trained_count = n
        self._last_trained_row_id = latest_id
        self._last_calibration_sig = calibration_sig
        self._seen_row_updates = 0
        self._power_mean = p_mean
        self._power_std = p_std
        self._voltage_mean = v_mean
        self._voltage_std = v_std

    def _baseline_fields(self) -> dict[str, Any]:
        if self._model is None:
            return {"trained_samples": self._trained_count}
        return {
            "trained_samples": self._trained_count,
            "baseline_mean_power_w": round(self._power_mean, 1),
            "baseline_std_power_w": round(self._power_std, 1),
            "baseline_mean_voltage_v": round(self._voltage_mean, 1),
            "baseline_std_voltage_v": round(self._voltage_std, 1),
            "features": ["Power (W)", "Voltage (V)", "PF"],
        }

    def score_history(
        self,
        active_df: pd.DataFrame,
        calibration_df: pd.DataFrame | None = None,
        calibration_sig: str | None = None,
    ) -> dict[str, Any]:
        """Return decision scores and outlier flags across active history for reporting."""
        self._fit_if_needed(active_df, calibration_df=calibration_df, calibration_sig=calibration_sig)
        if self._model is None or active_df.empty:
            return {"ready": False, "trained_samples": len(active_df), "scores": [], "flags": []}

        features = self._extract_features(active_df)
        scores = self._model.decision_function(features)
        preds = self._model.predict(features)
        return {
            "ready": True,
            "trained_samples": self._trained_count,
            "anomaly_count": int((preds == -1).sum()),
            "normal_count": int((preds == 1).sum()),
            "scores": [round(float(s), 4) for s in scores],
            "flags": [int(p) for p in preds],
            "powers": [round(float(p), 2) for p in active_df["power"].astype(float)],
            "voltages": [round(float(v), 2) for v in active_df["voltage"].astype(float)],
        }

    def evaluate(
        self,
        active_df: pd.DataFrame,
        voltage_v: float,
        current_a: float,
        power_w: float,
        pf: float,
        relay_status: int,
        fault: str,
        appliance: str | None = None,
        is_unknown: bool = True,
        health_status: str | None = None,
        appliance_baseline: dict[str, float] | None = None,
        calibration_df: pd.DataFrame | None = None,
        calibration_sig: str | None = None,
    ) -> dict[str, Any]:
        """Evaluate whether live telemetry represents an anomalous electrical event."""
        del current_a  # Unused in 3D [power, voltage, pf] model; kept for clean call signature

        # Always keep the Isolation Forest warm even if socket is currently off/idle
        self._fit_if_needed(
            active_df, calibration_df=calibration_df, calibration_sig=calibration_sig
        )
        base = self._baseline_fields()

        if fault != "NONE":
            return {
                "status": "FAULT_TRIP",
                "is_anomaly": True,
                "label": f"Protection Tripped ({fault})",
                "anomaly_score": -1.0,
                "method": "hardware_edge_protection",
                **base,
            }

        if relay_status == 0:
            return {
                "status": "ISOLATED",
                "is_anomaly": False,
                "label": "Socket off",
                "anomaly_score": 0.0,
                "method": "relay_off_bypass",
                **base,
            }

        if voltage_v <= 0.0:
            return {
                "status": "IDLE",
                "is_anomaly": False,
                "label": "No AC mains detected",
                "anomaly_score": 0.0,
                "method": "no_mains_bypass",
                **base,
            }

        # Check line voltage anomalies even when unloaded
        under_voltage = 0.0 < voltage_v < self.min_voltage_v
        over_voltage_near = voltage_v >= self.max_voltage_v * 0.98
        if under_voltage:
            return {
                "status": "ANOMALY",
                "is_anomaly": True,
                "label": f"Under-Voltage Sag Detected ({voltage_v:.1f} V < {self.min_voltage_v:.0f} V)",
                "anomaly_score": -0.6,
                "method": "electrical_bound_guard",
                **base,
            }
        if over_voltage_near:
            return {
                "status": "ANOMALY",
                "is_anomaly": True,
                "label": f"High Grid Voltage Near Trip Limit ({voltage_v:.1f} V / {self.max_voltage_v:.0f} V)",
                "anomaly_score": -0.5,
                "method": "electrical_bound_guard",
                **base,
            }

        if power_w < self.idle_power_threshold_w:
            return {
                "status": "IDLE",
                "is_anomaly": False,
                "label": "Idle — Normal Zero-Load",
                "anomaly_score": 0.0,
                "method": "idle_bypass",
                **base,
            }

        near_power_limit = power_w >= self.max_power_w * 0.90

        if self._model is None:
            if near_power_limit:
                return {
                    "status": "ANOMALY",
                    "is_anomaly": True,
                    "label": f"High Load Near Trip Limit ({power_w:.1f} W / {self.max_power_w:.0f} W)",
                    "anomaly_score": -0.5,
                    "method": "electrical_bound_guard",
                    "trained_samples": len(active_df),
                }
            return {
                "status": "WARMING_UP",
                "is_anomaly": False,
                "label": f"Normal (Collecting Baseline: {len(active_df)}/{self.min_samples} active logs)",
                "anomaly_score": 0.0,
                "method": "cold_start_warming",
                "trained_samples": len(active_df),
            }

        x = np.array([[float(power_w), float(voltage_v), float(pf)]], dtype=float)
        pred = int(self._model.predict(x)[0])
        score = float(self._model.decision_function(x)[0])

        # Grid voltage statistical excursion check (>3.5 sigma from observed mains mean)
        sigma_v = max(self._voltage_std, 5.0)
        z_voltage = abs(voltage_v - self._voltage_mean) / sigma_v
        voltage_excursion = z_voltage > 3.5

        if near_power_limit:
            return {
                "status": "ANOMALY",
                "is_anomaly": True,
                "label": f"Surge Warning — Approaching {self.max_power_w:.0f} W Limit ({power_w:.1f} W)",
                "anomaly_score": round(min(score, -0.5), 4),
                "method": "electrical_bound_guard",
                **base,
            }

        if voltage_excursion:
            return {
                "status": "ANOMALY",
                "is_anomaly": True,
                "label": (
                    f"Grid Voltage Excursion ({voltage_v:.1f} V vs baseline "
                    f"{self._voltage_mean:.1f} ± {self._voltage_std:.1f} V)"
                ),
                "anomaly_score": round(min(score, -round(min(1.0, z_voltage / 10.0), 4)), 4),
                "method": "isolation_forest_envelope",
                **base,
            }

        # Class-conditional check: a recognized, calibrated appliance operating inside its
        # verified healthy envelope (with stable mains voltage) is normal — never compare a
        # newly plugged 10 W monitor against a previous 60 W laptop's historical average.
        if (
            not is_unknown
            and appliance
            and appliance_baseline is not None
            and health_status == "HEALTHY"
        ):
            app_min = float(appliance_baseline.get("min_power_w", appliance_baseline["mean_power_w"]))
            app_max = float(appliance_baseline.get("max_power_w", appliance_baseline["mean_power_w"]))
            profile_str = (
                f"{app_min:.0f}–{app_max:.0f} W"
                if (app_max - app_min) >= 2.0
                else f"{float(appliance_baseline['mean_power_w']):.1f} W"
            )
            return {
                "status": "NORMAL",
                "is_anomaly": False,
                "label": f"Normal pattern for {appliance} ({power_w:.1f} W within {profile_str} profile)",
                "anomaly_score": round(max(score, 0.01), 4),
                "method": "isolation_forest",
                **base,
            }

        # Single-socket continuous session dynamic load states (upward burst <85% socket limit
        # or downward SMPS charging taper while continuously plugged in)
        if (
            not is_unknown
            and appliance
            and appliance_baseline is not None
            and health_status in {"HIGH_LOAD", "LOW_LOAD"}
            and power_w < self.max_power_w * 0.85
        ):
            state_desc = (
                "Dynamic high-load state"
                if health_status == "HIGH_LOAD"
                else "Low-power taper state"
            )
            return {
                "status": "NORMAL",
                "is_anomaly": False,
                "label": f"{state_desc} on {appliance} ({power_w:.1f} W)",
                "anomaly_score": round(max(score, 0.0), 4),
                "method": "isolation_forest",
                **base,
            }

        # Robust statistical envelope guard for uncalibrated/degraded surges
        ref_mean = (
            float(appliance_baseline["mean_power_w"])
            if (not is_unknown and appliance_baseline is not None)
            else self._power_mean
        )
        ref_std = (
            float(appliance_baseline.get("std_power_w", 0.0))
            if (not is_unknown and appliance_baseline is not None)
            else self._power_std
        )
        sigma_p = max(ref_std, 0.20 * max(ref_mean, 1.0), 12.0)
        z_power = abs(power_w - ref_mean) / sigma_p
        envelope_spike = power_w > ref_mean and z_power > 3.5

        is_anomaly = pred == -1 or envelope_spike
        if envelope_spike and pred != -1:
            label = (
                f"Usage Surge Detected ({power_w:.1f} W vs baseline "
                f"{ref_mean:.1f} ± {ref_std:.1f} W, z={z_power:.1f})"
            )
            score = min(score, -round(min(1.0, z_power / 10.0), 4))
            method = "isolation_forest_envelope"
        elif pred == -1:
            label = (
                f"Unusual Electrical Pattern ({power_w:.1f} W @ {voltage_v:.1f} V "
                f"vs baseline {ref_mean:.1f} ± {ref_std:.1f} W)"
            )
            method = "isolation_forest"
        else:
            label = "Normal Usage Pattern"
            method = "isolation_forest"

        return {
            "status": "ANOMALY" if is_anomaly else "NORMAL",
            "is_anomaly": is_anomaly,
            "label": label,
            "anomaly_score": round(score, 4),
            "method": method,
            **base,
        }
