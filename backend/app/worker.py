"""Autonomous Background ML Sync Worker.

Continuously polls Firebase RTDB for `/live_data` and incremental `/history_logs`,
runs all 7 AI/ML modules, pushes de-duplicated NILM appliance labels to
`/control/ml_load` (so the ESP32 OLED stays live without any open browser tab),
and writes `/analytics` & `/model_metrics` using `?print=silent` diff-gated updates.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from app.config import Settings
from app.firebase_client import FirebaseRTDBClient
from app.ml.pipeline import EnergyAnalyticsPipeline

logger = logging.getLogger("smart_energy.worker")


class AnalyticsSyncWorker:
    """Async background loop bridging Firebase RTDB and the 7-module ML pipeline."""

    def __init__(
        self,
        firebase: FirebaseRTDBClient,
        pipeline: EnergyAnalyticsPipeline,
        cfg: Settings,
    ) -> None:
        self.firebase = firebase
        self.pipeline = pipeline
        self.cfg = cfg

        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()

        self.latest_live: dict[str, Any] | None = None
        self.latest_control: dict[str, Any] = {}
        self.latest_history: list[dict[str, Any]] = []
        self.latest_analytics: dict[str, Any] | None = None
        self.last_sync_ok_monotonic: float = 0.0
        self.last_error: str | None = None

        self._last_history_fetch: float = 0.0
        self._last_oled_label: str | None = None
        self._last_oled_push: float = 0.0
        self._last_analytics_fingerprint: tuple[Any, ...] | None = None
        self._last_analytics_push: float = 0.0
        self._metrics_synced: bool = False

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop_event.clear()
            self._task = asyncio.create_task(self._run_loop(), name="ml-sync-worker")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def sync_model_metrics(self, generate_figures: bool = False) -> dict[str, Any]:
        """Export report artifacts in a worker thread and sync metrics to Firebase."""
        artifacts = await asyncio.to_thread(
            self.pipeline.export_evaluation_report_artifacts,
            self.cfg.reports_dir,
            list(self.latest_history),
            generate_figures,
        )
        try:
            await self.firebase.put_model_metrics(self.pipeline.nilm.metrics)
            self._metrics_synced = True
            # Force immediate analytics & OLED re-evaluation with updated calibration
            self._last_analytics_fingerprint = None
            await self.run_once()
        except Exception as exc:
            logger.warning("Failed to push model metrics to Firebase: %s", exc)
        return artifacts

    def _compute_fingerprint(self, live_data: dict[str, Any] | None) -> tuple[Any, ...]:
        latest_hist_id = self.latest_history[-1]["id"] if self.latest_history else None
        trained_at = self.pipeline.nilm.metrics.get("trained_at")
        if not live_data:
            return (None, latest_hist_id, trained_at)
        return (
            live_data.get("relay_status"),
            live_data.get("fault"),
            live_data.get("demo_mode"),
            round(float(live_data.get("voltage", 0.0) or 0.0), 1),
            round(float(live_data.get("power", 0.0) or 0.0), 1),
            round(float(live_data.get("pf", 0.0) or 0.0), 2),
            round(float(live_data.get("energy", 0.0) or 0.0), 3),
            latest_hist_id,
            trained_at,
        )

    async def run_once(self, force_history: bool = False) -> dict[str, Any]:
        """Execute one telemetry fetch -> 7-module ML -> OLED & diff-gated cloud sync."""
        now = time.monotonic()

        live_data, control_data = await asyncio.gather(
            self.firebase.get_live_data(),
            self.firebase.get_control(),
        )
        self.latest_live = live_data
        self.latest_control = control_data

        if force_history:
            self.latest_history = await self.firebase.get_history_logs(
                limit_last=self.cfg.history_window_limit
            )
            self._last_history_fetch = now
        elif now - self._last_history_fetch >= self.cfg.history_poll_interval_sec:
            self.latest_history = await self.firebase.get_history_logs_incremental(
                self.latest_history, limit_last=self.cfg.history_window_limit
            )
            self._last_history_fetch = now

        analytics = self.pipeline.run(self.latest_live, self.latest_history)
        self.latest_analytics = analytics

        # Push OLED appliance label ONLY when load is active & label changed (or heartbeat)
        if live_data is not None:
            power_w = float(live_data.get("power", 0.0) or 0.0)
            relay_status = int(live_data.get("relay_status", 1))
            fault = str(live_data.get("fault", "NONE") or "NONE")
            oled_label = analytics["module_1_nilm"]["oled_label"]

            if fault == "NONE" and relay_status == 1 and power_w >= self.cfg.idle_power_threshold_w:
                cloud_label = str(control_data.get("ml_load", "") or "")
                label_changed = oled_label != self._last_oled_label or oled_label != cloud_label
                heartbeat_due = (now - self._last_oled_push) >= self.cfg.oled_heartbeat_sec
                if label_changed or heartbeat_due:
                    await self.firebase.set_ml_load(oled_label)
                    self._last_oled_label = oled_label
                    self._last_oled_push = now
            else:
                self._last_oled_label = None

        # Diff-gated `/analytics` sync: instant on change, low-bandwidth heartbeat when static
        fingerprint = self._compute_fingerprint(live_data)
        analytics_changed = fingerprint != self._last_analytics_fingerprint
        analytics_heartbeat_due = (now - self._last_analytics_push) >= self.cfg.analytics_heartbeat_sec
        if analytics_changed or analytics_heartbeat_due:
            await self.firebase.put_analytics(analytics)
            self._last_analytics_fingerprint = fingerprint
            self._last_analytics_push = now

        if not self._metrics_synced:
            await self.sync_model_metrics()

        self.last_sync_ok_monotonic = now
        self.last_error = None
        return analytics

    async def _run_loop(self) -> None:
        logger.info("Starting autonomous ML sync worker against %s", self.cfg.firebase_root)
        while not self._stop_event.is_set():
            try:
                await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.last_error = str(exc)
                logger.warning("ML sync cycle error: %s", exc)
            try:
                await asyncio.wait_for(
                    self._stop_event.wait(), timeout=self.cfg.live_poll_interval_sec
                )
            except asyncio.TimeoutError:
                pass
