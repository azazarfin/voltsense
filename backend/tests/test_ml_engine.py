"""Comprehensive verification tests for all 7 AI/ML modules & frozen-hardware edge cases."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from app.firebase_client import decode_push_id_ms, ms_to_bdt_datetime
from app.ml.anomaly_detector import AnomalyDetector
from app.ml.appliance_health import evaluate_appliance_health
from app.ml.nilm_classifier import NILMClassifier, compute_power_triangle_features
from app.ml.peak_analyzer import analyze_peak_hours, format_hour_window
from app.ml.pipeline import EnergyAnalyticsPipeline
from app.ml.preprocessing import prepare_history_frames, sanitize_live_telemetry
from app.ml.recommendations import generate_recommendations
from app.ml.standby_detector import detect_standby_waste
from app.ml.tariff_forecaster import calculate_berc_bill, project_monthly_bill

BASELINE_CSV = Path(__file__).resolve().parents[2] / "data" / "calibration_baseline.csv"


def test_decode_push_id_timestamp() -> None:
    ts_ms = decode_push_id_ms("-P9X7sIILbvKS7-qSTYw")
    assert ts_ms is not None
    dt = ms_to_bdt_datetime(ts_ms)
    assert (dt.year, dt.month, dt.day, dt.hour) == (2026, 12, 23, 15)


def test_preprocessing_filters_zero_v_and_corrupt_frames() -> None:
    # Cold-boot Modbus garbage frame should be zeroed & flagged
    glitched = sanitize_live_telemetry(
        {"voltage": 6433.7, "current": 1470.0, "power": 33_600_000.0, "pf": 108.6, "relay_status": 1}
    )
    assert glitched.is_glitched_frame is True
    assert (glitched.voltage_v, glitched.power_w, glitched.pf) == (0.0, 0.0, 0.0)

    # History preparation separates 0V post-relay rows and corrupt frames
    hist = prepare_history_frames(
        [
            {"id": "a", "voltage": 0.0, "current": 0.0, "power": 0.0, "pf": 0.0},
            {"id": "b", "voltage": 6400.0, "current": 500.0, "power": 99999.0, "pf": 9.9},
            {"id": "c", "voltage": 238.0, "current": 0.20, "power": 45.0, "pf": 1.02},
            {"id": "d", "voltage": 239.0, "current": 0.01, "power": 0.5, "pf": 0.1},
        ]
    )
    assert hist.filtered_zero_v_rows == 1
    assert hist.filtered_corrupt_rows == 1
    assert hist.valid_voltage_rows == 2
    assert hist.active_load_rows == 1
    assert float(hist.active_df["pf"].iloc[0]) == pytest.approx(1.0)


def test_nilm_power_triangle_ood_and_oof_cv(tmp_path: Path) -> None:
    feats = compute_power_triangle_features(np.array([48.0, 48.0]), np.array([0.94, 0.65]))
    # Same 48 W active power, but SMPS charger (PF 0.65) has >3x non-active power N vs fan (PF 0.94)
    assert feats[1, 3] > feats[0, 3] * 3.0

    nilm = NILMClassifier(real_csv_path=tmp_path / "real.csv", baseline_csv_path=BASELINE_CSV)
    # Multi-class evaluation must use Stratified out-of-fold CV (not training-set leakage)
    assert "oof_cv" in nilm.metrics["evaluation_mode"]
    assert nilm.metrics["random_forest"]["cv_accuracy"] is not None
    assert nilm.metrics["knn_benchmark"]["cv_accuracy"] is not None

    # Known Table Fan vs Laptop Charger at similar wattage (~50 W) separated cleanly via PF/S/N
    fan = nilm.predict(52.0, 0.94)
    laptop = nilm.predict(50.0, 0.65)
    assert fan["appliance"] == "TABLE FAN"
    assert laptop["appliance"] == "LAPTOP CHARGER"
    assert fan["models_agree"] is True

    # Out-of-distribution unknown appliance (e.g., 130 W resistive heater) -> UNKNOWN LOAD
    unk = nilm.predict(130.0, 0.99)
    assert unk["is_unknown"] is True
    assert unk["appliance"] == "UNKNOWN LOAD"


def test_nilm_single_class_rejects_different_power_and_pf(tmp_path: Path) -> None:
    real_csv = tmp_path / "single.csv"
    real_csv.write_text(
        "Power,PF,Appliance\n31.8,0.60,XIAOMI 45W\n32.2,0.60,XIAOMI 45W\n32.7,0.60,XIAOMI 45W\n",
        encoding="utf-8",
    )
    nilm = NILMClassifier(real_csv_path=real_csv, baseline_csv_path=BASELINE_CSV)
    assert nilm.metrics["num_classes"] == 1

    # Same charger -> recognized
    same = nilm.predict(30.5, 0.59)
    assert same["appliance"] == "XIAOMI 45W"
    assert same["is_unknown"] is False

    # 10 W LED bulb (22 W away!) MUST be rejected even with 1 class
    bulb = nilm.predict(10.0, 0.58)
    assert bulb["is_unknown"] is True
    assert bulb["appliance"] == "UNKNOWN LOAD"

    # 32 W resistive load with PF 0.99 MUST be rejected on PF distance
    resistive = nilm.predict(32.0, 0.99)
    assert resistive["is_unknown"] is True
    assert resistive["appliance"] == "UNKNOWN LOAD"


def test_berc_june_2026_progressive_slabs_and_time_weighting() -> None:
    assert calculate_berc_bill(50.0)["total_bdt"] == pytest.approx(231.50, abs=0.01)
    assert calculate_berc_bill(50.0)["active_slab"] == "Lifeline (0–50 kWh)"
    assert calculate_berc_bill(75.0)["total_bdt"] == pytest.approx(394.50, abs=0.01)
    assert calculate_berc_bill(250.0)["total_bdt"] == pytest.approx(1912.00, abs=0.01)
    assert calculate_berc_bill(350.0)["total_bdt"] == pytest.approx(2848.00, abs=0.01)
    assert calculate_berc_bill(650.0)["total_bdt"] == pytest.approx(7198.50, abs=0.01)

    # Time-weighted trapezoidal integration across 5 minutes at 100 W
    t0 = 1_766_500_000_000
    df = pd.DataFrame(
        [{"voltage": 235.0, "power": 100.0, "ts_ms": t0 + k * 60_000} for k in range(6)]
    )
    proj = project_monthly_bill(df, live_power_w=100.0, relay_status=1)
    assert proj["basis"].startswith("time_weighted")
    assert proj["estimated_monthly_kwh"] == pytest.approx(72.0, abs=0.1)
    assert proj["estimated_monthly_bdt"] == pytest.approx(378.72, abs=0.5)


def test_anomaly_detector_trains_while_off_and_catches_spikes_and_sags() -> None:
    detector = AnomalyDetector(min_samples=10, refit_delta=5, max_power_w=250.0, max_voltage_v=265.0)
    active_df = pd.DataFrame(
        [
            {"id": f"id-{i:03d}", "power": 50.0 + (i % 3), "voltage": 238.0 + (i % 2) * 0.5, "pf": 0.94}
            for i in range(20)
        ]
    )

    # Even while relay is OFF, Isolation Forest warms up and reports trained_samples=20
    off_res = detector.evaluate(active_df, voltage_v=0.0, current_a=0.0, power_w=0.0, pf=0.0, relay_status=0, fault="NONE")
    assert off_res["status"] == "ISOLATED"
    assert off_res["trained_samples"] == 20
    assert off_res["baseline_mean_voltage_v"] == pytest.approx(238.2, abs=0.3)

    # Normal reading matches baseline
    ok_res = detector.evaluate(active_df, voltage_v=238.5, current_a=0.22, power_w=51.0, pf=0.94, relay_status=1, fault="NONE")
    assert ok_res["is_anomaly"] is False
    assert ok_res["method"] == "isolation_forest"

    # Sudden 180 W spike with dropped PF triggers Isolation Forest anomaly
    spike_res = detector.evaluate(active_df, voltage_v=238.0, current_a=1.1, power_w=180.0, pf=0.68, relay_status=1, fault="NONE")
    assert spike_res["is_anomaly"] is True

    # Under-voltage brownout (<185 V) triggers electrical bound guard even unloaded
    sag_res = detector.evaluate(active_df, voltage_v=172.0, current_a=0.0, power_w=0.0, pf=0.0, relay_status=1, fault="NONE")
    assert sag_res["is_anomaly"] is True
    assert "Under-Voltage" in sag_res["label"]

    # Sliding-window refit test: keep constant length=20 but advance latest row ID 5 times
    for step in range(1, 6):
        shifted = pd.DataFrame(
            [
                {"id": f"id-{step + i:03d}", "power": 80.0, "voltage": 240.0, "pf": 0.90}
                for i in range(20)
            ]
        )
        detector.evaluate(shifted, voltage_v=240.0, current_a=0.35, power_w=80.0, pf=0.90, relay_status=1, fault="NONE")
    assert detector._power_mean == pytest.approx(80.0, abs=0.1)


def test_health_peak_standby_and_recommendations_edge_cases() -> None:
    baselines = {
        "TABLE FAN": {
            "mean_power_w": 52.0,
            "std_power_w": 4.0,
            "min_power_w": 45.0,
            "max_power_w": 60.0,
            "mean_pf": 0.94,
            "std_pf": 0.01,
        }
    }
    # Health: over-draw (>18% above 60 W max) + PF drop -> DEGRADED
    deg = evaluate_appliance_health("TABLE FAN", False, 235.0, 74.0, 0.72, 1, baselines)
    assert deg["status"] == "DEGRADED"
    assert deg["z_score_power"] > 3.0

    # Health: severe under-draw (<25% below 45 W min) -> WARNING
    under = evaluate_appliance_health("TABLE FAN", False, 235.0, 32.0, 0.93, 1, baselines)
    assert under["status"] == "WARNING"
    assert "Under-Draw" in under["label"]

    # Peak hour window formatting strips leading zeros symmetrically on BOTH ends
    assert format_hour_window(8) == "8:00 AM – 9:00 AM"
    assert format_hour_window(20) == "8:00 PM – 9:00 PM"

    peak_df = pd.DataFrame(
        [
            {"power": 40.0, "hour_bdt": 14},
            {"power": 120.0, "hour_bdt": 20},
            {"power": 100.0, "hour_bdt": 21},
        ]
    )
    peak = analyze_peak_hours(peak_df, live_power_w=100.0)
    assert peak["peak_hour"] == 20
    assert peak["grid_peak_share_pct"] == pytest.approx(220.0 / 260.0 * 100.0, abs=0.2)

    # Standby: keyword match protects "PHILIPS LED 9W", flags 6W unknown phantom draw using BERC rate
    valid_df = pd.DataFrame([{"power": 6.0, "pf": 0.55}, {"power": 50.0, "pf": 0.94}])
    led_ok = detect_standby_waste(9.0, 0.58, 1, "PHILIPS LED 9W", False, valid_df, marginal_rate_bdt=9.10)
    assert led_ok["detected"] is False
    assert led_ok["status"] == "INTENTIONAL_LOAD"

    vamp = detect_standby_waste(6.0, 0.55, 1, "UNKNOWN LOAD", True, valid_df, marginal_rate_bdt=9.10)
    assert vamp["detected"] is True
    assert vamp["tariff_rate_used_bdt"] == 9.10
    assert vamp["historical_standby_samples"] == 1

    # Recommendations: USB-only 0 V mains MUST NOT claim "System Operating Efficiently"
    recs = generate_recommendations(
        has_live=True,
        live_power_w=0.0,
        live_pf=0.0,
        live_voltage_v=0.0,
        relay_status=1,
        fault="NONE",
        nilm_res={"appliance": "NO LOAD"},
        bill_res={"estimated_monthly_kwh": 0.0, "active_slab": "Lifeline", "marginal_rate_bdt": 4.63},
        anomaly_res={"is_anomaly": False, "label": "No AC mains detected"},
        health_res={"status": "NO_MAINS", "label": "No AC Mains Detected"},
        peak_res={"is_currently_grid_peak": False},
        standby_res={"detected": False},
    )
    assert recs[0]["category"] == "Mains Supply"


def test_full_pipeline_and_report_figure_export(tmp_path: Path) -> None:
    nilm = NILMClassifier(real_csv_path=tmp_path / "real.csv", baseline_csv_path=BASELINE_CSV)
    anomaly = AnomalyDetector(min_samples=10)
    pipeline = EnergyAnalyticsPipeline(nilm=nilm, anomaly=anomaly)

    history = [
        {"id": f"r{idx:02d}", "voltage": 0.0 if idx < 12 else 236.0, "current": 0.0 if idx < 12 else 0.24,
         "power": 0.0 if idx < 12 else 52.0, "energy": 0.02, "pf": 0.0 if idx < 12 else 0.94,
         "relay_status": 0 if idx < 12 else 1, "hour_bdt": 20 if idx >= 18 else 14}
        for idx in range(24)
    ]

    out = pipeline.run(
        live_data={
            "voltage": 236.5,
            "current": 0.24,
            "power": 53.0,
            "energy": 0.05,
            "pf": 0.94,
            "relay_status": 1,
            "fault": "NONE",
        },
        history_records=history,
    )
    assert out["data_hygiene"]["filtered_zero_v_rows"] == 12
    assert out["module_1_nilm"]["appliance"] == "TABLE FAN"
    assert out["module_3_anomaly"]["trained_samples"] == 12
    assert out["module_4_health"]["status"] == "HEALTHY"
    assert out["module_5_peak_hours"]["has_history"] is True
    assert out["module_6_standby"]["detected"] is False

    artifacts = pipeline.export_evaluation_report_artifacts(
        tmp_path / "reports", history_records=history, generate_figures=True
    )
    assert Path(artifacts["json_path"]).exists()
    assert Path(artifacts["markdown_path"]).exists()
    assert len(artifacts["figures"]) == 4
    for fp in artifacts["figures"]:
        assert Path(fp).exists() and Path(fp).stat().st_size > 5_000


def test_variable_load_trajectory_and_plug_session_continuity(tmp_path: Path) -> None:
    real_csv = tmp_path / "real_laptop.csv"
    real_csv.write_text(
        "Power,PF,Appliance\n"
        "31.8,0.60,XIAOMI 45W\n"
        "32.7,0.60,XIAOMI 45W\n"
        "58.0,0.79,PREDATORLAPTOP\n"
        "68.0,0.82,PREDATORLAPTOP\n"
        "72.0,0.83,PREDATORLAPTOP\n",
        encoding="utf-8",
    )
    nilm = NILMClassifier(real_csv_path=real_csv, baseline_csv_path=BASELINE_CSV)
    pipeline = EnergyAnalyticsPipeline(nilm=nilm, anomaly=AnomalyDetector(min_samples=10))

    # 1. Idle laptop recognized cleanly -> establishes plug session
    idle = pipeline.run(
        {"voltage": 245.5, "current": 0.33, "power": 66.0, "pf": 0.81, "relay_status": 1, "fault": "NONE"},
        [],
    )
    assert idle["module_1_nilm"]["appliance"] == "PREDATORLAPTOP"
    assert idle["module_1_nilm"]["session_retained"] is False
    assert idle["module_4_health"]["status"] == "HEALTHY"

    # 2. Benchmark ramps laptop to 145.4 W WITHOUT unplugging -> stays PREDATORLAPTOP (not UNKNOWN LOAD!)
    bench = pipeline.run(
        {"voltage": 244.6, "current": 0.67, "power": 145.4, "pf": 0.89, "relay_status": 1, "fault": "NONE"},
        [],
    )
    assert bench["module_1_nilm"]["appliance"] == "PREDATORLAPTOP"
    assert bench["module_1_nilm"]["session_retained"] is True
    assert bench["module_4_health"]["status"] == "HIGH_LOAD"

    # 3. Unplug laptop (0 W) -> clears session lock immediately!
    unplugged = pipeline.run(
        {"voltage": 245.5, "current": 0.0, "power": 0.0, "pf": 0.0, "relay_status": 1, "fault": "NONE"},
        [],
    )
    assert unplugged["module_1_nilm"]["appliance"] == "NO LOAD"

    # 4. Plug in an uncalibrated 145 W device fresh from 0 W -> properly rejected as UNKNOWN LOAD
    cold_unknown = pipeline.run(
        {"voltage": 244.6, "current": 0.67, "power": 145.4, "pf": 0.89, "relay_status": 1, "fault": "NONE"},
        [],
    )
    assert cold_unknown["module_1_nilm"]["appliance"] == "UNKNOWN LOAD"

    # 5. Once user also calibrates benchmark samples (145 W, PF 0.89), intermediate 105 W (PF 0.86)
    #    is directly recognized via piecewise trajectory interpolation AND health stays HEALTHY!
    nilm.add_samples(
        [
            {"Power": 145.0, "PF": 0.89, "Appliance": "PREDATORLAPTOP"},
            {"Power": 150.0, "PF": 0.90, "Appliance": "PREDATORLAPTOP"},
        ]
    )
    mid = pipeline.run(
        {"voltage": 245.0, "current": 0.49, "power": 105.0, "pf": 0.86, "relay_status": 1, "fault": "NONE"},
        [],
    )
    assert mid["module_1_nilm"]["appliance"] == "PREDATORLAPTOP"
    assert mid["module_1_nilm"]["session_retained"] is False
    assert mid["module_4_health"]["status"] == "HEALTHY"


def test_per_device_usage_disaggregation_and_hourly_stack(tmp_path: Path) -> None:
    real_csv = tmp_path / "real_devices.csv"
    real_csv.write_text(
        "Power,PF,Appliance\n"
        "32.0,0.60,XIAOMI 45W\n"
        "32.5,0.60,XIAOMI 45W\n"
        "62.0,0.80,PREDATORLAPTOP\n"
        "68.0,0.82,PREDATORLAPTOP\n",
        encoding="utf-8",
    )
    nilm = NILMClassifier(real_csv_path=real_csv, baseline_csv_path=BASELINE_CSV)
    pipeline = EnergyAnalyticsPipeline(nilm=nilm, anomaly=AnomalyDetector(min_samples=10))

    t0 = 1_766_500_000_000
    history = [
        # 3 minutes (9 x 20s) of PREDATORLAPTOP (~65 W, including 1 session-locked 140 W burst)
        *[
            {
                "id": f"p{k}",
                "voltage": 248.0,
                "current": 0.33,
                "power": 140.0 if k == 4 else 65.0,
                "pf": 0.88 if k == 4 else 0.80,
                "relay_status": 1,
                "detected_load": "PREDATORLAPTOP",
                "ts_ms": t0 + k * 20_000,
                "timestamp_bdt": "2026-12-24T20:15:00+06:00",
                "hour_bdt": 20,
            }
            for k in range(9)
        ],
        # 2 minutes (6 x 20s) of XIAOMI 45W (~32.2 W), including rows logged as UNKNOWN LOAD before calibration
        *[
            {
                "id": f"x{k}",
                "voltage": 250.0,
                "current": 0.21,
                "power": 32.2,
                "pf": 0.60,
                "relay_status": 1,
                "detected_load": "UNKNOWN LOAD" if k < 2 else "XIAOMI 45W",
                "ts_ms": t0 + (9 + k) * 20_000,
                "timestamp_bdt": "2026-12-24T21:10:00+06:00",
                "hour_bdt": 21,
            }
            for k in range(6)
        ],
        # 1 minute (3 x 20s) of truly unrecognized 195 W resistive load
        *[
            {
                "id": f"u{k}",
                "voltage": 249.0,
                "current": 0.78,
                "power": 195.0,
                "pf": 0.99,
                "relay_status": 1,
                "detected_load": "UNKNOWN LOAD",
                "ts_ms": t0 + (15 + k) * 20_000,
                "timestamp_bdt": "2026-12-24T21:20:00+06:00",
                "hour_bdt": 21,
            }
            for k in range(3)
        ],
    ]

    out = pipeline.run(
        {"voltage": 248.5, "current": 0.33, "power": 65.0, "pf": 0.80, "relay_status": 1, "fault": "NONE"},
        history,
    )
    du = out["device_usage"]
    assert du["has_usage"] is True
    assert len(du["devices"]) == 3
    by_name = {d["appliance"]: d for d in du["devices"]}

    # Session-locked 140W peak preserved on PREDATORLAPTOP, and 2 pre-calibration XIAOMI rows backfilled
    assert by_name["PREDATORLAPTOP"]["samples"] == 9
    assert by_name["PREDATORLAPTOP"]["peak_power_w"] == pytest.approx(140.0)
    assert by_name["PREDATORLAPTOP"]["is_active_now"] is True
    assert by_name["XIAOMI 45W"]["samples"] == 6
    assert by_name["UNRECOGNIZED"]["samples"] == 3
    assert pytest.approx(sum(d["share_pct"] for d in du["devices"]), abs=0.3) == 100.0
    assert len(du["hourly_by_device"]) == 2
    assert du["power_quality"]["mean_voltage_v"] == pytest.approx(248.8, abs=0.5)


def test_calibrated_low_watt_monitor_switch_triggers_no_false_anomaly_or_standby_alert(
    tmp_path: Path,
) -> None:
    """Regression test: switching from 5h of 60W laptop history to a calibrated 10.3W
    MSI Pro MP225 monitor must NOT fire false Isolation Forest or Vampire Standby alerts.
    """
    real_csv = tmp_path / "real_monitor.csv"
    real_csv.write_text(
        "Power,PF,Appliance\n"
        "31.8,0.60,XIAOMI 45W\n"
        "32.7,0.60,XIAOMI 45W\n"
        "57.1,0.79,PREDATORLAPTOP\n"
        "69.1,0.82,PREDATORLAPTOP\n"
        "72.1,0.83,PREDATORLAPTOP\n"
        "7.0,0.35,MSI PRO MP225\n"
        "9.2,0.40,MSI PRO MP225\n"
        "18.9,0.50,MSI PRO MP225\n",
        encoding="utf-8",
    )
    nilm = NILMClassifier(real_csv_path=real_csv, baseline_csv_path=BASELINE_CSV)
    pipeline = EnergyAnalyticsPipeline(nilm=nilm, anomaly=AnomalyDetector(min_samples=10))

    # 300 logs of 60W laptop history dominating the historical distribution
    history = [
        {
            "id": f"h{i:04d}",
            "voltage": 250.0 + (i % 3) * 0.5,
            "current": 0.31,
            "power": 62.0 + (i % 4),
            "pf": 0.81,
            "relay_status": 1,
            "detected_load": "PREDATORLAPTOP",
        }
        for i in range(300)
    ]

    out = pipeline.run(
        {
            "voltage": 252.7,
            "current": 0.09,
            "power": 10.3,
            "pf": 0.42,
            "relay_status": 1,
            "fault": "NONE",
        },
        history,
    )
    assert out["module_1_nilm"]["appliance"] == "MSI PRO MP225"
    assert out["module_1_nilm"]["is_unknown"] is False
    assert out["module_4_health"]["status"] == "HEALTHY"
    # Must NOT flag 10.3W calibrated monitor as an anomaly against the 63W laptop history
    assert out["module_3_anomaly"]["is_anomaly"] is False
    assert out["module_3_anomaly"]["status"] == "NORMAL"
    # Must NOT flag 10.3W calibrated active monitor as phantom standby waste
    assert out["module_6_standby"]["detected"] is False
    assert out["module_6_standby"]["status"] == "INTENTIONAL_LOAD"
    # Recommendations must report optimal operation with zero fake warnings
    assert out["module_7_recommendations"][0]["severity"] == "success"

    # Verify true faults on the same monitor (e.g. 175V grid brownout) STILL trigger Alert!
    sag_out = pipeline.run(
        {
            "voltage": 175.0,
            "current": 0.12,
            "power": 10.3,
            "pf": 0.42,
            "relay_status": 1,
            "fault": "NONE",
        },
        history,
    )
    assert sag_out["module_3_anomaly"]["is_anomaly"] is True
    assert "Under-Voltage" in sag_out["module_3_anomaly"]["label"]


def test_admin_security_manager_pbkdf2_hmac_revocation_and_locks(tmp_path: Path) -> None:
    from app.auth import AdminSecurityManager, hash_password, verify_password

    h = hash_password("StrongPass#2026")
    assert verify_password("StrongPass#2026", h) is True
    assert verify_password("WrongPass", h) is False

    mgr = AdminSecurityManager(
        state_path=tmp_path / ".admin_state.json",
        admin_username="admin",
        admin_password="voltsense2026",
        secret_key="unit-test-secret-key",
    )
    assert mgr.using_default_password is True
    assert mgr.public_auth_status()["guest_access_enabled"] is False

    # Guest login must be blocked while guest_access_enabled is False
    with pytest.raises(PermissionError):
        mgr.authenticate_guest()

    # Wrong admin password rejected
    with pytest.raises(ValueError):
        mgr.authenticate_admin("admin", "bad-pass")

    # Valid admin login succeeds and verifies
    tok1, _ = mgr.authenticate_admin("admin", "voltsense2026")
    p1 = mgr.verify_token(tok1)
    assert p1 is not None and p1.role == "admin" and p1.username == "admin"

    # Tampered signature rejected
    assert mgr.verify_token(tok1[:-3] + "xyz") is None

    # Password rotation invalidates old token immediately and clears default-password warning
    tok2, _ = mgr.change_password("voltsense2026", "NewCustomPass99!")
    assert mgr.using_default_password is False
    assert mgr.verify_token(tok1) is None
    assert mgr.verify_token(tok2) is not None

    # Relay safety lock & audit log persistence across reload
    mgr.set_relay_locked(True, actor="admin")
    reloaded = AdminSecurityManager(
        state_path=tmp_path / ".admin_state.json",
        admin_username="admin",
        admin_password="voltsense2026",
        secret_key="unit-test-secret-key",
    )
    assert reloaded.relay_locked is True
    assert reloaded.verify_token(tok2) is not None
    assert len(reloaded.admin_state_snapshot()["audit_log"]) >= 2


def test_xiaomi_45w_taper_vs_msi_monitor_separation_and_session_lock(tmp_path: Path) -> None:
    """Regression test for USB-PD CV taper vs low-wattage LED monitor disaggregation:
    1. Tighter local PF OOD envelope rejects (13.0 W, PF 0.51) against MSI PRO MP225
       even when XIAOMI 45W is only calibrated at 31.8-32.7 W bulk charge.
    2. Strict single-socket session lock keeps XIAOMI 45W locked across the entire
       32 W -> 18.8 W -> 13.0 W -> 7.0 W taper until physically unplugged (< 1.5 W).
    3. Full real calibration dataset separates cold plug-ins of XIAOMI 45W (10-14 W,
       PF 0.48-0.53) vs MSI PRO MP225 (10.3 W, PF 0.42).
    """
    # Part 1 & 2: Bulk-only XIAOMI 45W calibration (reproducing the exact pre-taper setup)
    bulk_only_csv = tmp_path / "bulk_only.csv"
    bulk_only_csv.write_text(
        "Power,PF,Appliance\n"
        "31.8,0.60,XIAOMI 45W\n"
        "32.7,0.60,XIAOMI 45W\n"
        "57.1,0.79,PREDATORLAPTOP\n"
        "69.1,0.82,PREDATORLAPTOP\n"
        "72.1,0.83,PREDATORLAPTOP\n"
        "7.0,0.35,MSI PRO MP225\n"
        "9.2,0.40,MSI PRO MP225\n"
        "18.9,0.50,MSI PRO MP225\n",
        encoding="utf-8",
    )
    nilm_bulk = NILMClassifier(real_csv_path=bulk_only_csv, baseline_csv_path=BASELINE_CSV)
    pipeline = EnergyAnalyticsPipeline(nilm=nilm_bulk, anomaly=AnomalyDetector(min_samples=10))

    # Cold plug-in at 13.0 W, PF 0.51 must NOT be labeled MSI PRO MP225 (expected PF ~0.44)
    cold_taper = nilm_bulk.predict(13.0, 0.51)
    assert cold_taper["is_unknown"] is True
    assert cold_taper["appliance"] == "UNKNOWN LOAD"

    # Active charging session starting at 32 W (2 confirmed frames) and tapering down
    for p_init in (32.2, 31.8):
        start = pipeline.run(
            {"voltage": 243.9, "current": 0.22, "power": p_init, "pf": 0.60, "relay_status": 1, "fault": "NONE"},
            [],
        )
        assert start["module_1_nilm"]["appliance"] == "XIAOMI 45W"

    # Taper right through MSI PRO MP225's wattage/PF range without unplugging -> stays XIAOMI 45W!
    for p_val, pf_val in [(23.2, 0.58), (18.8, 0.50), (13.0, 0.51), (7.0, 0.42)]:
        step = pipeline.run(
            {"voltage": 241.5, "current": 0.09, "power": p_val, "pf": pf_val, "relay_status": 1, "fault": "NONE"},
            [],
        )
        assert step["module_1_nilm"]["appliance"] == "XIAOMI 45W"
        assert step["module_1_nilm"]["session_retained"] is True
        assert step["module_4_health"]["status"] in {"HEALTHY", "LOW_LOAD"}
        assert step["module_3_anomaly"]["is_anomaly"] is False

    # Unplug charger (0 W) -> session lock clears immediately
    off = pipeline.run(
        {"voltage": 241.5, "current": 0.0, "power": 0.0, "pf": 0.0, "relay_status": 1, "fault": "NONE"},
        [],
    )
    assert off["module_1_nilm"]["appliance"] == "NO LOAD"

    # Plug in MSI Pro MP225 (10.3 W, PF 0.42) -> recognized immediately as MSI PRO MP225
    msi = pipeline.run(
        {"voltage": 241.5, "current": 0.10, "power": 10.3, "pf": 0.42, "relay_status": 1, "fault": "NONE"},
        [],
    )
    assert msi["module_1_nilm"]["appliance"] == "MSI PRO MP225"
    assert msi["module_1_nilm"]["is_unknown"] is False

    # Part 3: Full production calibration_real.csv separates cold plug-ins at 10-13 W
    real_csv = Path(__file__).resolve().parents[2] / "data" / "calibration_real.csv"
    nilm_prod = NILMClassifier(real_csv_path=real_csv, baseline_csv_path=BASELINE_CSV)
    assert nilm_prod.predict(13.0, 0.51)["appliance"] == "XIAOMI 45W"
    assert nilm_prod.predict(10.3, 0.48)["appliance"] == "XIAOMI 45W"
    assert nilm_prod.predict(10.3, 0.42)["appliance"] == "MSI PRO MP225"


def test_cloud_calibration_replace_samples_prevents_startup_duplication(tmp_path: Path) -> None:
    real_csv = tmp_path / "real_hydrate.csv"
    real_csv.write_text(
        "Power,PF,Appliance\n31.8,0.60,XIAOMI 45W\n10.3,0.42,MSI PRO MP225\n",
        encoding="utf-8",
    )
    nilm = NILMClassifier(real_csv_path=real_csv, baseline_csv_path=BASELINE_CSV)
    assert len(nilm.df) == 2

    cloud_backup = [
        {"Power": 31.8, "PF": 0.60, "Appliance": "XIAOMI 45W"},
        {"Power": 13.0, "PF": 0.51, "Appliance": "XIAOMI 45W"},
        {"Power": 10.3, "PF": 0.42, "Appliance": "MSI PRO MP225"},
    ]
    # Simulate multiple Render container cold-start hydrations: row count must never double
    nilm.replace_samples(cloud_backup)
    assert len(nilm.df) == 3
    nilm.replace_samples(cloud_backup)
    assert len(nilm.df) == 3





