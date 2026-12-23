"""FastAPI Application — 7-Module AI/ML Smart Energy Backend, Auth Gate & Admin API."""

from __future__ import annotations

import os

# Prevent OpenBLAS / OpenMP from spawning 20-38 busy-spinning worker threads for small IoT matrices
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("NUMEXPR_NUM_THREADS", "1")

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.auth import AdminSecurityManager, AuthPrincipal, build_auth_dependencies
from app.config import REPO_ROOT, settings
from app.firebase_client import FirebaseRTDBClient
from app.ml.anomaly_detector import AnomalyDetector
from app.ml.nilm_classifier import NILMClassifier
from app.ml.pipeline import EnergyAnalyticsPipeline
from app.worker import AnalyticsSyncWorker

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("smart_energy.api")

firebase_client = FirebaseRTDBClient(settings.firebase_root)
security_manager = AdminSecurityManager(
    state_path=settings.admin_state_path,
    admin_username=settings.admin_username,
    admin_password=settings.admin_password,
    secret_key=settings.auth_secret_key,
    token_ttl_hours=settings.auth_token_ttl_hours,
)
require_viewer_or_admin, require_admin = build_auth_dependencies(security_manager)

nilm_classifier = NILMClassifier(
    real_csv_path=settings.calibration_real_path,
    baseline_csv_path=settings.calibration_baseline_path,
    confidence_threshold=settings.nilm_confidence_threshold,
    ood_distance_threshold=settings.nilm_ood_distance_threshold,
)
anomaly_detector = AnomalyDetector(
    idle_power_threshold_w=settings.idle_power_threshold_w,
    max_power_w=settings.max_power_w,
    max_voltage_v=settings.max_voltage_v,
    min_voltage_v=settings.min_voltage_v,
)
analytics_pipeline = EnergyAnalyticsPipeline(
    nilm=nilm_classifier,
    anomaly=anomaly_detector,
    idle_power_threshold_w=settings.idle_power_threshold_w,
    neon_noise_power_max_w=settings.neon_noise_power_max_w,
    neon_noise_pf_max=settings.neon_noise_pf_max,
    max_power_w=settings.max_power_w,
    max_voltage_v=settings.max_voltage_v,
)
sync_worker = AnalyticsSyncWorker(firebase_client, analytics_pipeline, settings)


async def _mirror_admin_meta() -> None:
    try:
        await firebase_client.put_admin_meta(security_manager.export_cloud_meta())
    except Exception as exc:
        logger.warning("Could not mirror admin_meta to Firebase: %s", exc)


async def _mirror_calibration_backup() -> None:
    try:
        if nilm_classifier.dataset_source == "calibration_real.csv":
            rows = [
                {"Power": s["power"], "PF": s["pf"], "Appliance": s["appliance"]}
                for s in nilm_classifier.list_samples()
            ]
            await firebase_client.put_calibration_backup(rows)
        else:
            await firebase_client.put_calibration_backup(None)
    except Exception as exc:
        logger.warning("Could not mirror calibration_backup to Firebase: %s", exc)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Hydrate non-sensitive admin flags & cloud calibration backup on PaaS cold starts
    try:
        cloud_meta, cloud_cal = await asyncio.gather(
            firebase_client.get_admin_meta(),
            firebase_client.get_calibration_backup(),
        )
        security_manager.hydrate_cloud_meta(cloud_meta)
        if isinstance(cloud_cal, list) and len(cloud_cal) > len(nilm_classifier.df):
            await asyncio.to_thread(nilm_classifier.add_samples, cloud_cal, True)
        elif nilm_classifier.dataset_source == "calibration_real.csv" and not cloud_cal:
            await _mirror_calibration_backup()
    except Exception as exc:
        logger.warning("Startup cloud state check skipped: %s", exc)

    await asyncio.to_thread(
        analytics_pipeline.export_evaluation_report_artifacts,
        settings.reports_dir,
    )
    if settings.enable_worker:
        sync_worker.start()
    yield
    await sync_worker.stop()
    await firebase_client.close()


app = FastAPI(
    title="VoltSense — Edge-to-Cloud Smart Power Meter & NILM Analytics API",
    version="2.3.0",
    description="7-Module IEEE 1459 NILM & Anomaly Pipeline, PBKDF2/HMAC Auth Gate, Relay Safety Interlock & Calibration API",
    lifespan=lifespan,
)

raw_origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
allow_origins = raw_origins if raw_origins else ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allow_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)
    remember_me: bool = True


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=6, max_length=128)
    new_username: str | None = Field(default=None, max_length=32)


class RelayLockRequest(BaseModel):
    locked: bool


class GuestAccessRequest(BaseModel):
    enabled: bool


class ControlCommand(BaseModel):
    relay: int | None = Field(default=None, ge=0, le=1)
    demo_mode: int | None = Field(default=None, ge=0, le=1)
    reset_energy: int | None = Field(default=None, ge=0, le=1)
    ml_load: str | None = Field(default=None, min_length=1, max_length=15)


class ManualSampleRequest(BaseModel):
    appliance: str = Field(..., min_length=1, max_length=15)
    power: float = Field(..., gt=0.0, le=5000.0)
    pf: float = Field(..., ge=0.0, le=1.0)
    replace_baseline: bool = False


class LiveCaptureRequest(BaseModel):
    appliance: str = Field(..., min_length=1, max_length=15)
    samples: int = Field(default=5, ge=1, le=20)
    interval_sec: float = Field(default=1.2, ge=0.5, le=5.0)
    replace_baseline: bool = False


class ExportReportRequest(BaseModel):
    generate_figures: bool = True


def _compute_device_online(live_data: dict[str, Any] | None) -> dict[str, Any]:
    if not live_data:
        return {"online": False, "age_sec": None, "reason": "No telemetry received yet"}
    ts = live_data.get("ts")
    if isinstance(ts, (int, float)) and ts > 1_577_836_800_000:
        age_sec = max(0.0, time.time() - (float(ts) / 1000.0))
        return {
            "online": age_sec <= settings.device_offline_timeout_sec,
            "age_sec": round(age_sec, 1),
            "reason": (
                "Live heartbeat"
                if age_sec <= settings.device_offline_timeout_sec
                else f"Last seen {age_sec:.0f}s ago"
            ),
        }
    return {"online": True, "age_sec": None, "reason": "Connected (no server ts field)"}


# ---------------------------------------------------------------------------
# Public Health & Authentication Endpoints
# ---------------------------------------------------------------------------
@app.get("/api/health")
async def health() -> dict[str, Any]:
    device_status = _compute_device_online(sync_worker.latest_live)
    return {
        "status": "ok",
        "version": app.version,
        "worker_running": settings.enable_worker,
        "last_worker_error": sync_worker.last_error,
        "device": device_status,
        "ml_modules": 7,
    }


@app.get("/api/auth/status")
async def auth_status() -> dict[str, Any]:
    return security_manager.public_auth_status()


@app.post("/api/auth/login")
async def login(req: LoginRequest) -> dict[str, Any]:
    try:
        token, exp = security_manager.authenticate_admin(
            req.username, req.password, remember_me=req.remember_me
        )
    except ValueError as exc:
        await asyncio.sleep(0.25)
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    security_manager.record_audit(
        "Admin signed in", "Authenticated dashboard session started", actor=security_manager.username
    )
    asyncio.create_task(_mirror_admin_meta())
    return {
        "ok": True,
        "token": token,
        "role": "admin",
        "username": security_manager.username,
        "expires_at": exp,
        "relay_locked": security_manager.relay_locked,
        "guest_access_enabled": security_manager.guest_access_enabled,
        "using_default_password": security_manager.using_default_password,
    }


@app.post("/api/auth/guest")
async def login_guest() -> dict[str, Any]:
    try:
        token, exp = security_manager.authenticate_guest()
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    return {
        "ok": True,
        "token": token,
        "role": "guest",
        "username": "guest",
        "expires_at": exp,
        "relay_locked": security_manager.relay_locked,
        "guest_access_enabled": True,
        "using_default_password": False,
    }


@app.get("/api/auth/session")
async def verify_session(
    principal: AuthPrincipal = Depends(require_viewer_or_admin),
) -> dict[str, Any]:
    return {
        "authenticated": True,
        "username": principal.username,
        "role": principal.role,
        "expires_at": principal.expires_at,
        "relay_locked": security_manager.relay_locked,
        "guest_access_enabled": security_manager.guest_access_enabled,
        "using_default_password": (
            security_manager.using_default_password if principal.role == "admin" else False
        ),
    }


# ---------------------------------------------------------------------------
# Authenticated Read Endpoints (Admin + Optional Read-Only Guest)
# ---------------------------------------------------------------------------
@app.get("/api/snapshot")
async def snapshot(
    _principal: AuthPrincipal = Depends(require_viewer_or_admin),
) -> dict[str, Any]:
    if sync_worker.latest_analytics is None:
        try:
            await sync_worker.run_once(force_history=True)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Firebase sync failed: {exc}") from exc

    return {
        "device": _compute_device_online(sync_worker.latest_live),
        "live_data": sync_worker.latest_live,
        "control": sync_worker.latest_control,
        "analytics": sync_worker.latest_analytics,
        "model_metrics": nilm_classifier.metrics,
        "recent_history": sync_worker.latest_history[-60:],
        "relay_locked": security_manager.relay_locked,
    }


@app.get("/api/calibration")
async def get_calibration(
    _principal: AuthPrincipal = Depends(require_viewer_or_admin),
) -> dict[str, Any]:
    return {
        "dataset_source": nilm_classifier.dataset_source,
        "is_real_calibrated": nilm_classifier.dataset_source == "calibration_real.csv",
        "samples": nilm_classifier.list_samples(),
        "metrics": nilm_classifier.metrics,
    }


# ---------------------------------------------------------------------------
# Admin-Only Control, Security & Calibration Endpoints
# ---------------------------------------------------------------------------
@app.get("/api/admin/overview")
async def admin_overview(
    _principal: AuthPrincipal = Depends(require_admin),
) -> dict[str, Any]:
    device_status = _compute_device_online(sync_worker.latest_live)
    return {
        **security_manager.admin_state_snapshot(),
        "diagnostics": {
            "api_version": app.version,
            "firebase_root": settings.firebase_root,
            "worker_running": settings.enable_worker,
            "last_worker_error": sync_worker.last_error,
            "device": device_status,
            "history_cached_rows": len(sync_worker.latest_history),
            "calibration_source": nilm_classifier.dataset_source,
            "calibration_samples": len(nilm_classifier.df),
            "classes": nilm_classifier.classes_,
            "evaluation_mode": nilm_classifier.metrics.get("evaluation_mode"),
            "rf_cv_accuracy": nilm_classifier.metrics.get("random_forest", {}).get("cv_accuracy"),
        },
    }


@app.post("/api/admin/relay-lock")
async def update_relay_lock(
    req: RelayLockRequest,
    principal: AuthPrincipal = Depends(require_admin),
) -> dict[str, Any]:
    locked = security_manager.set_relay_locked(req.locked, actor=principal.username)
    await _mirror_admin_meta()
    return {"ok": True, "relay_locked": locked, **security_manager.admin_state_snapshot()}


@app.post("/api/admin/guest-access")
async def update_guest_access(
    req: GuestAccessRequest,
    principal: AuthPrincipal = Depends(require_admin),
) -> dict[str, Any]:
    enabled = security_manager.set_guest_access(req.enabled, actor=principal.username)
    await _mirror_admin_meta()
    return {"ok": True, "guest_access_enabled": enabled, **security_manager.admin_state_snapshot()}


@app.post("/api/admin/password")
async def change_admin_password(
    req: PasswordChangeRequest,
    _principal: AuthPrincipal = Depends(require_admin),
) -> dict[str, Any]:
    try:
        token, exp = security_manager.change_password(
            req.current_password, req.new_password, req.new_username
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await _mirror_admin_meta()
    return {
        "ok": True,
        "token": token,
        "expires_at": exp,
        "username": security_manager.username,
        "using_default_password": security_manager.using_default_password,
        **security_manager.admin_state_snapshot(),
    }


@app.post("/api/admin/revoke-sessions")
async def revoke_sessions(
    _principal: AuthPrincipal = Depends(require_admin),
) -> dict[str, Any]:
    token, exp = security_manager.revoke_all_sessions()
    await _mirror_admin_meta()
    return {
        "ok": True,
        "token": token,
        "expires_at": exp,
        **security_manager.admin_state_snapshot(),
    }


@app.delete("/api/admin/audit-log")
async def clear_audit(
    principal: AuthPrincipal = Depends(require_admin),
) -> dict[str, Any]:
    security_manager.clear_audit_log(actor=principal.username)
    await _mirror_admin_meta()
    return {"ok": True, **security_manager.admin_state_snapshot()}


@app.post("/api/control")
async def send_control(
    cmd: ControlCommand,
    principal: AuthPrincipal = Depends(require_admin),
) -> dict[str, Any]:
    """Send authenticated hardware commands to Firebase /control (enforces Relay Safety Lock)."""
    if cmd.relay is not None and security_manager.relay_locked:
        raise HTTPException(
            status_code=423,
            detail="Relay safety lock is active. Unlock remote switching in the Admin tab first.",
        )

    sent: dict[str, Any] = {}
    try:
        if cmd.relay is not None:
            await firebase_client.set_control_key("relay", cmd.relay)
            sent["relay"] = cmd.relay
            security_manager.record_audit(
                "Socket turned ON" if cmd.relay == 1 else "Socket turned OFF",
                f"Remote relay command relay={cmd.relay} dispatched to ESP32",
                actor=principal.username,
            )
        if cmd.demo_mode is not None:
            await firebase_client.set_control_key("demo_mode", cmd.demo_mode)
            sent["demo_mode"] = cmd.demo_mode
            security_manager.record_audit(
                "60× billing preview enabled" if cmd.demo_mode == 1 else "60× billing preview disabled",
                f"Demo billing multiplier set to {60 if cmd.demo_mode == 1 else 1}×",
                actor=principal.username,
            )
        if cmd.reset_energy is not None:
            await firebase_client.set_control_key("reset_energy", cmd.reset_energy)
            sent["reset_energy"] = cmd.reset_energy
            security_manager.record_audit(
                "Energy meter reset",
                "Cumulative PZEM-004T kWh counter reset requested",
                actor=principal.username,
            )
        if cmd.ml_load is not None:
            await firebase_client.set_ml_load(cmd.ml_load)
            sent["ml_load"] = cmd.ml_load[:15]
            security_manager.record_audit(
                "OLED label override",
                f"Manual OLED text pushed: {cmd.ml_load[:15]}",
                actor=principal.username,
            )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to send control command: {exc}") from exc

    if not sent:
        raise HTTPException(status_code=400, detail="Provide at least one control field.")

    asyncio.create_task(_mirror_admin_meta())
    return {"ok": True, "sent": sent}


@app.get("/api/calibration/export-csv")
async def export_calibration_csv(
    _principal: AuthPrincipal = Depends(require_admin),
) -> Response:
    csv_body = nilm_classifier.df[["Power", "PF", "Appliance"]].to_csv(index=False)
    filename = nilm_classifier.dataset_source or "calibration_real.csv"
    return Response(
        content=csv_body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/calibration/sample")
async def add_manual_sample(
    req: ManualSampleRequest,
    principal: AuthPrincipal = Depends(require_admin),
) -> dict[str, Any]:
    try:
        metrics = await asyncio.to_thread(
            nilm_classifier.add_samples,
            [{"Power": req.power, "PF": req.pf, "Appliance": req.appliance}],
            req.replace_baseline,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    security_manager.record_audit(
        "Manual sample added",
        f"{req.appliance.strip().upper()[:15]} ({req.power:.1f} W, PF {req.pf:.2f})",
        actor=principal.username,
    )
    await asyncio.gather(
        sync_worker.sync_model_metrics(),
        _mirror_calibration_backup(),
        _mirror_admin_meta(),
    )
    return {"ok": True, "samples": nilm_classifier.list_samples(), "metrics": metrics}


@app.post("/api/calibration/capture")
async def capture_live_samples(
    req: LiveCaptureRequest,
    principal: AuthPrincipal = Depends(require_admin),
) -> dict[str, Any]:
    """Burst-capture N fresh live [Power, PF] readings from the ESP32 socket."""
    captured: list[dict[str, Any]] = []
    last_ts: int | None = None
    max_attempts = req.samples * 3

    for attempt in range(max_attempts):
        if len(captured) >= req.samples:
            break

        live = await firebase_client.get_live_data()
        online_info = _compute_device_online(live)

        if live and online_info["online"]:
            ts_val = live.get("ts")
            ts_int = int(ts_val) if isinstance(ts_val, (int, float)) else None
            is_fresh = ts_int is None or ts_int != last_ts

            if is_fresh:
                p = float(live.get("power", 0.0) or 0.0)
                pf = float(live.get("pf", 0.0) or 0.0)
                v = float(live.get("voltage", 0.0) or 0.0)
                relay = int(live.get("relay_status", 1))
                if (
                    relay == 1
                    and 0.0 < v <= 320.0
                    and settings.idle_power_threshold_w <= p <= 5000.0
                    and 0.0 <= pf <= 1.05
                ):
                    captured.append(
                        {
                            "Power": round(p, 2),
                            "PF": round(min(1.0, pf), 3),
                            "Appliance": req.appliance,
                        }
                    )
                    last_ts = ts_int

        if len(captured) < req.samples and attempt < max_attempts - 1:
            await asyncio.sleep(req.interval_sec)

    if not captured:
        raise HTTPException(
            status_code=400,
            detail=(
                "No fresh active load readings captured. Verify ESP32 is Online, "
                "relay is ON, and the appliance draws ≥ 1.5 W."
            ),
        )

    metrics = await asyncio.to_thread(
        nilm_classifier.add_samples, captured, req.replace_baseline
    )
    security_manager.record_audit(
        "Live appliance calibrated",
        f"{req.appliance.strip().upper()[:15]} ({len(captured)} live samples)",
        actor=principal.username,
    )
    await asyncio.gather(
        sync_worker.sync_model_metrics(),
        _mirror_calibration_backup(),
        _mirror_admin_meta(),
    )
    return {
        "ok": True,
        "captured_count": len(captured),
        "captured": captured,
        "samples": nilm_classifier.list_samples(),
        "metrics": metrics,
    }


@app.delete("/api/calibration/sample/{sample_id}")
async def delete_calibration_sample(
    sample_id: int,
    principal: AuthPrincipal = Depends(require_admin),
) -> dict[str, Any]:
    try:
        metrics = await asyncio.to_thread(nilm_classifier.delete_sample, sample_id)
    except (IndexError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    security_manager.record_audit(
        "Calibration sample deleted", f"Removed sample row #{sample_id}", actor=principal.username
    )
    await asyncio.gather(
        sync_worker.sync_model_metrics(),
        _mirror_calibration_backup(),
        _mirror_admin_meta(),
    )
    return {"ok": True, "samples": nilm_classifier.list_samples(), "metrics": metrics}


@app.delete("/api/calibration/appliance/{appliance_name}")
async def delete_calibration_appliance(
    appliance_name: str,
    principal: AuthPrincipal = Depends(require_admin),
) -> dict[str, Any]:
    try:
        metrics = await asyncio.to_thread(nilm_classifier.delete_appliance, appliance_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    security_manager.record_audit(
        "Appliance profile removed",
        f"Deleted calibrated class {appliance_name.strip().upper()[:15]}",
        actor=principal.username,
    )
    await asyncio.gather(
        sync_worker.sync_model_metrics(),
        _mirror_calibration_backup(),
        _mirror_admin_meta(),
    )
    return {"ok": True, "samples": nilm_classifier.list_samples(), "metrics": metrics}


@app.post("/api/calibration/reset")
async def reset_calibration(
    principal: AuthPrincipal = Depends(require_admin),
) -> dict[str, Any]:
    metrics = await asyncio.to_thread(nilm_classifier.reset_to_baseline)
    security_manager.record_audit(
        "Calibration reset", "Restored default baseline signatures", actor=principal.username
    )
    await asyncio.gather(
        sync_worker.sync_model_metrics(),
        _mirror_calibration_backup(),
        _mirror_admin_meta(),
    )
    return {"ok": True, "samples": nilm_classifier.list_samples(), "metrics": metrics}


@app.post("/api/reports/export")
async def export_reports(
    req: ExportReportRequest | None = None,
    principal: AuthPrincipal = Depends(require_admin),
) -> dict[str, Any]:
    gen_figs = req.generate_figures if req is not None else True
    artifacts = await sync_worker.sync_model_metrics(generate_figures=gen_figs)
    security_manager.record_audit(
        "Analytics report exported",
        "Exported evaluation report and 300-DPI figures",
        actor=principal.username,
    )
    asyncio.create_task(_mirror_admin_meta())
    return {"ok": True, "artifacts": artifacts, "metrics": nilm_classifier.metrics}


# Serve built React + Vite PWA if present (unified single-service deployment)
FRONTEND_DIST = (REPO_ROOT / "frontend" / "dist").resolve()
if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API endpoint not found")
        if full_path:
            candidate = (FRONTEND_DIST / full_path).resolve()
            if candidate.is_relative_to(FRONTEND_DIST) and candidate.is_file():
                return FileResponse(str(candidate))
        return FileResponse(str(FRONTEND_DIST / "index.html"))
