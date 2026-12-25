"""Unified 7-Module AI/ML Energy Analytics Pipeline Orchestrator.

Wires all 7 independent ML/analytics modules into a single deterministic pass:
  0. Preprocessing    (`preprocessing.py`)    — Frozen-hardware 0V & glitch filter
  1. NILM Classifier  (`nilm_classifier.py`)  — Random Forest + KNN + OOD gate
  2. Monthly Bill     (`tariff_forecaster.py`)— BERC LT-A June 2026 progressive slabs
  3. Anomaly Detector (`anomaly_detector.py`) — Cached Isolation Forest [P, V, PF]
  4. Appliance Health (`appliance_health.py`) — Baseline power/PF drift & z-score
  5. Peak Hours       (`peak_analyzer.py`)    — UTC+6 hourly & grid-peak analysis
  6. Standby Waste    (`standby_detector.py`) — Phantom draw + neon/LED filtering
  7. Recommendations  (`recommendations.py`)  — Context-aware rule synthesizer
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.ml.anomaly_detector import AnomalyDetector
from app.ml.appliance_health import evaluate_appliance_health
from app.ml.device_usage import analyze_device_usage
from app.ml.nilm_classifier import NILMClassifier
from app.ml.peak_analyzer import analyze_peak_hours
from app.ml.preprocessing import (
    PreparedHistory,
    current_bdt_datetime,
    is_socket_neon_noise,
    prepare_history_frames,
    sanitize_live_telemetry,
)
from app.ml.recommendations import generate_recommendations
from app.ml.standby_detector import detect_standby_waste
from app.ml.tariff_forecaster import project_monthly_bill


class EnergyAnalyticsPipeline:
    """Thin, deterministic orchestrator for all 7 AI/ML energy analytics modules."""

    def __init__(
        self,
        nilm: NILMClassifier,
        anomaly: AnomalyDetector,
        idle_power_threshold_w: float = 1.5,
        neon_noise_power_max_w: float = 2.2,
        neon_noise_pf_max: float = 0.25,
        max_power_w: float = 250.0,
        max_voltage_v: float = 265.0,
    ) -> None:
        self.nilm = nilm
        self.anomaly = anomaly
        self.idle_power_threshold_w = idle_power_threshold_w
        self.neon_noise_power_max_w = neon_noise_power_max_w
        self.neon_noise_pf_max = neon_noise_pf_max
        self.max_power_w = max_power_w
        self.max_voltage_v = max_voltage_v

        # Single-socket continuous plug-session state (locks identity across both
        # upward dynamic bursts and downward SMPS charging tapers until unplugged)
        self._session_appliance: str | None = None
        self._session_confidence: float = 0.0
        self._session_frames: int = 0
        self._session_last_power_w: float = 0.0
        self._session_cal_sig: str | None = None

        # Memoized history preparation & slow-changing 20s historical aggregations
        self._cached_hist_key: tuple[int, str | None, str | None] | None = None
        self._cached_prepared_history: PreparedHistory | None = None
        self._cached_cal_sig: str | None = None
        self._cached_device_usage_base: dict[str, Any] | None = None

    def reset_session(self) -> None:
        """Clear locked plug-session identity (called on unplug, relay-off, fault, or recalibration)."""
        self._session_appliance = None
        self._session_confidence = 0.0
        self._session_frames = 0
        self._session_last_power_w = 0.0

    def _run_nilm(
        self,
        has_live: bool,
        fault: str,
        relay_status: int,
        voltage_v: float,
        power_w: float,
        pf: float,
    ) -> dict[str, Any]:
        if not has_live:
            self.reset_session()
            return {
                "appliance": "AWAITING ESP32",
                "raw_prediction": "ML: WAITING",
                "confidence": 0.0,
                "is_unknown": False,
                "session_retained": False,
                "ood_distance": None,
                "knn_prediction": None,
                "models_agree": True,
                "oled_label": "ML: WAITING",
                "probabilities": {},
                "derived_features": {"apparent_va": 0.0, "non_active_var": 0.0},
            }
        if fault != "NONE":
            self.reset_session()
            return {
                "appliance": f"FAULT: {fault}",
                "raw_prediction": fault,
                "confidence": 1.0,
                "is_unknown": False,
                "session_retained": False,
                "ood_distance": 0.0,
                "knn_prediction": None,
                "models_agree": True,
                "oled_label": f"FAULT:{fault}"[:15],
                "probabilities": {},
                "derived_features": {"apparent_va": 0.0, "non_active_var": 0.0},
            }
        if relay_status == 0:
            self.reset_session()
            return {
                "appliance": "RELAY OFF",
                "raw_prediction": "RELAY OFF",
                "confidence": 1.0,
                "is_unknown": False,
                "session_retained": False,
                "ood_distance": 0.0,
                "knn_prediction": None,
                "models_agree": True,
                "oled_label": "RELAY OFF",
                "probabilities": {},
                "derived_features": {"apparent_va": 0.0, "non_active_var": 0.0},
            }
        if (
            voltage_v <= 0.0
            or power_w < self.idle_power_threshold_w
            or is_socket_neon_noise(
                power_w, pf, self.neon_noise_power_max_w, self.neon_noise_pf_max
            )
        ):
            self.reset_session()
            return {
                "appliance": "NO LOAD",
                "raw_prediction": "NO LOAD",
                "confidence": 1.0,
                "is_unknown": False,
                "session_retained": False,
                "ood_distance": 0.0,
                "knn_prediction": None,
                "models_agree": True,
                "oled_label": "NO LOAD",
                "probabilities": {},
                "derived_features": {"apparent_va": 0.0, "non_active_var": 0.0},
            }

        # Re-evaluate immediately whenever calibration dataset is updated
        cal_sig = str(self.nilm.metrics.get("trained_at", ""))
        if cal_sig != self._session_cal_sig:
            self.reset_session()
            self._session_cal_sig = cal_sig

        res = self.nilm.predict(power_w, pf)

        # Invalidate stale session lock if user deleted that appliance class
        if self._session_appliance and self._session_appliance not in self.nilm.baselines:
            self.reset_session()

        if self._session_appliance is None:
            if not res["is_unknown"]:
                self._session_appliance = res["appliance"]
                self._session_confidence = float(res["confidence"])
                self._session_frames = 1
                self._session_last_power_w = power_w
            res["session_retained"] = False
            return res

        # Same appliance directly matched — strengthen active session lock
        if not res["is_unknown"] and res["appliance"] == self._session_appliance:
            self._session_confidence = float(res["confidence"])
            self._session_frames += 1
            self._session_last_power_w = power_w
            res["session_retained"] = False
            return res

        # Guard against a single partial-window PZEM reading on initial plug insertion:
        # if only 1 frame was seen and power jumped upward (>10 W) into a different known load,
        # adopt the settled steady-state appliance before locking the session.
        if (
            self._session_frames < 2
            and not res["is_unknown"]
            and res["appliance"] != self._session_appliance
            and power_w > self._session_last_power_w + 10.0
        ):
            self._session_appliance = res["appliance"]
            self._session_confidence = float(res["confidence"])
            self._session_frames = 1
            self._session_last_power_w = power_w
            res["session_retained"] = False
            return res

        # Strict Single-Socket Session Continuity: socket remained continuously energized
        # (>= 1.5 W) without unplugging, so neither upward bursts (laptop CPU/GPU load)
        # nor downward CV charging tapers (Xiaomi 45W 32 W -> 13 W -> 7 W) can morph the
        # plugged physical device into a different appliance without passing through 0 W.
        self._session_frames += 1
        self._session_last_power_w = power_w
        retained = dict(res)
        retained["appliance"] = self._session_appliance
        retained["oled_label"] = self._session_appliance[:15]
        retained["is_unknown"] = False
        retained["session_retained"] = True
        retained["confidence"] = round(max(0.70, self._session_confidence * 0.88), 3)
        retained["session_note"] = (
            f"Continuous plug session ({power_w:.1f} W) — locked to {self._session_appliance} until unplugged"
        )
        return retained

    def _get_prepared_history(self, history_records: list[dict[str, Any]]) -> PreparedHistory:
        first_id = (
            str(history_records[0].get("id"))
            if history_records and isinstance(history_records[0], dict)
            else None
        )
        last_id = (
            str(history_records[-1].get("id"))
            if history_records and isinstance(history_records[-1], dict)
            else None
        )
        key = (len(history_records), first_id, last_id)
        if key != self._cached_hist_key or self._cached_prepared_history is None:
            self._cached_prepared_history = prepare_history_frames(
                history_records, idle_power_threshold_w=self.idle_power_threshold_w
            )
            self._cached_hist_key = key
            self._cached_device_usage_base = None
        return self._cached_prepared_history

    def run(
        self,
        live_data: dict[str, Any] | None,
        history_records: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Execute all 7 AI/ML modules on live telemetry and historical logs."""
        now_iso = current_bdt_datetime().isoformat()
        live = sanitize_live_telemetry(live_data)
        history = self._get_prepared_history(history_records)

        # Module 1: NILM Appliance Classification
        nilm_res = self._run_nilm(
            has_live=live.has_live,
            fault=live.fault,
            relay_status=live.relay_status,
            voltage_v=live.voltage_v,
            power_w=live.power_w,
            pf=live.pf,
        )

        # Module 2: Monthly Bill Projection (BERC LT-A June 2026)
        bill_res = project_monthly_bill(
            history.valid_df, live_power_w=live.power_w, relay_status=live.relay_status
        )

        # Module 4: Appliance Health Check (evaluated before Module 3 so Anomaly Detection
        # can condition on the recognized appliance's calibrated operating profile)
        if not live.has_live:
            health_res = {
                "status": "STANDBY",
                "label": "Awaiting live ESP32 telemetry stream",
                "power_drift_pct": 0.0,
                "pf_drift_pct": 0.0,
                "z_score_power": 0.0,
                "baseline_power_w": None,
                "baseline_std_power_w": None,
                "baseline_pf": None,
                "expected_range_w": None,
            }
        else:
            health_res = evaluate_appliance_health(
                appliance=nilm_res["appliance"],
                is_unknown=bool(nilm_res["is_unknown"]),
                voltage_v=live.voltage_v,
                power_w=live.power_w,
                pf=live.pf,
                relay_status=live.relay_status,
                baselines=self.nilm.baselines,
                idle_power_threshold_w=self.idle_power_threshold_w,
                session_retained=bool(nilm_res.get("session_retained", False)),
            )

        # Module 3: Calibration-Anchored Isolation Forest Anomaly Detection
        cal_sig = str(self.nilm.metrics.get("trained_at", ""))
        if not live.has_live:
            self.anomaly.score_history(
                history.active_df, calibration_df=self.nilm.df, calibration_sig=cal_sig
            )
            anomaly_res = {
                "status": "STANDBY",
                "is_anomaly": False,
                "label": "Awaiting live ESP32 telemetry stream",
                "anomaly_score": 0.0,
                "method": "standby",
                "trained_samples": history.active_load_rows,
            }
        else:
            anomaly_res = self.anomaly.evaluate(
                active_df=history.active_df,
                voltage_v=live.voltage_v,
                current_a=live.current_a,
                power_w=live.power_w,
                pf=live.pf,
                relay_status=live.relay_status,
                fault=live.fault,
                appliance=nilm_res["appliance"],
                is_unknown=bool(nilm_res["is_unknown"]),
                health_status=str(health_res.get("status", "")),
                appliance_baseline=self.nilm.baselines.get(nilm_res["appliance"]),
                calibration_df=self.nilm.df,
                calibration_sig=cal_sig,
            )

        # Module 5: Peak Hours Analysis (UTC+6)
        peak_res = analyze_peak_hours(history.valid_df, live_power_w=live.power_w)

        # Module 6: Standby / Vampire Waste Detector
        standby_res = detect_standby_waste(
            power_w=live.power_w,
            pf=live.pf,
            relay_status=live.relay_status,
            appliance=nilm_res["appliance"],
            is_unknown=bool(nilm_res["is_unknown"]),
            valid_df=history.valid_df,
            marginal_rate_bdt=float(bill_res["marginal_rate_bdt"]),
            idle_power_threshold_w=self.idle_power_threshold_w,
            neon_noise_power_max_w=self.neon_noise_power_max_w,
            neon_noise_pf_max=self.neon_noise_pf_max,
            baselines=self.nilm.baselines,
        )

        # Per-Device Energy Disaggregation & Power Quality Breakdown (memoized across 20s log intervals)
        if self._cached_device_usage_base is None or self._cached_cal_sig != cal_sig:
            self._cached_device_usage_base = analyze_device_usage(
                valid_df=history.valid_df,
                nilm=self.nilm,
                bill_res=bill_res,
                live_appliance=nilm_res["appliance"],
                live_power_w=live.power_w,
                relay_status=live.relay_status,
                idle_power_threshold_w=self.idle_power_threshold_w,
                neon_noise_power_max_w=self.neon_noise_power_max_w,
                neon_noise_pf_max=self.neon_noise_pf_max,
            )
            self._cached_cal_sig = cal_sig

        active_live_dev = (
            nilm_res["appliance"]
            if (
                live.relay_status == 1
                and live.power_w >= self.idle_power_threshold_w
                and not nilm_res["is_unknown"]
            )
            else (
                "UNRECOGNIZED"
                if (
                    live.relay_status == 1
                    and live.power_w >= self.idle_power_threshold_w
                    and nilm_res["is_unknown"]
                )
                else None
            )
        )
        device_usage_res = {
            **self._cached_device_usage_base,
            "devices": [
                {**d, "is_active_now": d["appliance"] == active_live_dev}
                for d in self._cached_device_usage_base["devices"]
            ],
        }
        if not device_usage_res["devices"] and active_live_dev:
            device_usage_res["top_device"] = active_live_dev
            device_usage_res["top_device_share_pct"] = 100.0

        # Module 7: Actionable Saving Recommendations
        recommendations = generate_recommendations(
            has_live=live.has_live,
            live_power_w=live.power_w,
            live_pf=live.pf,
            live_voltage_v=live.voltage_v,
            relay_status=live.relay_status,
            fault=live.fault,
            nilm_res=nilm_res,
            bill_res=bill_res,
            anomaly_res=anomaly_res,
            health_res=health_res,
            peak_res=peak_res,
            standby_res=standby_res,
            max_power_w=self.max_power_w,
            max_voltage_v=self.max_voltage_v,
        )

        return {
            "computed_at": now_iso,
            "data_hygiene": {
                "total_history_rows": history.total_rows,
                "valid_voltage_rows": history.valid_voltage_rows,
                "active_load_rows": history.active_load_rows,
                "filtered_zero_v_rows": history.filtered_zero_v_rows,
                "filtered_corrupt_rows": history.filtered_corrupt_rows,
            },
            "module_1_nilm": nilm_res,
            "module_2_bill": bill_res,
            "module_3_anomaly": anomaly_res,
            "module_4_health": health_res,
            "module_5_peak_hours": peak_res,
            "module_6_standby": standby_res,
            "module_7_recommendations": recommendations,
            "device_usage": device_usage_res,
            "live_energy_kwh": round(live.energy_kwh, 3),
        }

    def export_evaluation_report_artifacts(
        self,
        reports_dir: Path,
        history_records: list[dict[str, Any]] | None = None,
        generate_figures: bool = False,
    ) -> dict[str, Any]:
        """Delegate evaluation report & optional 300-DPI PNG generation to `reporting.py`."""
        from app.ml.reporting import export_report_artifacts

        return export_report_artifacts(
            nilm=self.nilm,
            anomaly=self.anomaly,
            reports_dir=reports_dir,
            history_records=history_records,
            idle_power_threshold_w=self.idle_power_threshold_w,
            generate_figures=generate_figures,
        )
