"""Firebase Realtime Database REST client & Push-ID timestamp utilities.

Bandwidth optimizations for Firebase Spark (free) tier:
  - Uses `?print=silent` (HTTP 204 empty response) on high-frequency PUT writes
    (`/analytics`, `/model_metrics`, `/control/ml_load`).
  - Supports incremental `/history_logs` polling via `orderBy="$key"&startAt=...`
    so steady-state polls transfer ~200 B instead of re-downloading 500 rows.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

PUSH_CHARS = "-0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ_abcdefghijklmnopqrstuvwxyz"
BDT_TZ = timezone(timedelta(hours=6))


def decode_push_id_ms(push_id: str) -> int | None:
    """Decode the exact server-side millisecond Unix timestamp from a Firebase Push ID."""
    if not push_id or len(push_id) < 8:
        return None
    ts_ms = 0
    try:
        for ch in push_id[:8]:
            ts_ms = ts_ms * 64 + PUSH_CHARS.index(ch)
    except ValueError:
        return None
    # Sanity range: between 2020-01-01 and 2040-01-01 in ms
    if 1_577_836_800_000 <= ts_ms <= 2_208_988_800_000:
        return ts_ms
    return None


def ms_to_bdt_datetime(ts_ms: int) -> datetime:
    """Convert Unix epoch milliseconds to Bangladesh Standard Time (UTC+6)."""
    return datetime.fromtimestamp(ts_ms / 1000.0, tz=BDT_TZ)


def _parse_history_map(raw: dict[str, Any]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for push_id in sorted(raw.keys()):
        entry = raw[push_id]
        if not isinstance(entry, dict):
            continue
        ts_ms = entry.get("ts")
        if not isinstance(ts_ms, (int, float)) or ts_ms < 1_577_836_800_000:
            ts_ms = decode_push_id_ms(push_id)
        dt_bdt = ms_to_bdt_datetime(int(ts_ms)) if ts_ms else None
        voltage = float(entry.get("voltage", 0.0) or 0.0)
        records.append(
            {
                "id": push_id,
                "voltage": voltage,
                "current": float(entry.get("current", 0.0) or 0.0),
                "power": float(entry.get("power", 0.0) or 0.0),
                "energy": float(entry.get("energy", 0.0) or 0.0),
                "pf": float(entry.get("pf", 0.0) or 0.0),
                "relay_status": int(entry.get("relay_status", 1 if voltage > 0 else 0)),
                "detected_load": str(entry.get("detected_load", "")),
                "uptime_sec": int(entry.get("uptime_sec", 0) or 0),
                "ts_ms": int(ts_ms) if ts_ms else None,
                "timestamp_bdt": dt_bdt.isoformat() if dt_bdt else None,
                "hour_bdt": dt_bdt.hour if dt_bdt else None,
            }
        )
    return records


class FirebaseRTDBClient:
    """Async REST client for Firebase Realtime Database."""

    def __init__(self, base_url: str, timeout: float = 6.0) -> None:
        self.base_url = base_url.rstrip("/")
        self._client = httpx.AsyncClient(timeout=timeout)

    async def close(self) -> None:
        await self._client.aclose()

    def _url(self, path: str) -> str:
        clean = path.lstrip("/")
        if not clean.endswith(".json"):
            clean = f"{clean}.json"
        return f"{self.base_url}/{clean}"

    async def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        resp = await self._client.get(self._url(path), params=params)
        resp.raise_for_status()
        return resp.json()

    async def put(self, path: str, payload: Any, silent: bool = False) -> Any:
        params = {"print": "silent"} if silent else None
        resp = await self._client.put(self._url(path), json=payload, params=params)
        resp.raise_for_status()
        if silent or resp.status_code == 204 or not resp.content:
            return None
        return resp.json()

    async def patch(self, path: str, payload: dict[str, Any], silent: bool = False) -> Any:
        params = {"print": "silent"} if silent else None
        resp = await self._client.patch(self._url(path), json=payload, params=params)
        resp.raise_for_status()
        if silent or resp.status_code == 204 or not resp.content:
            return None
        return resp.json()

    async def get_live_data(self) -> dict[str, Any] | None:
        data = await self.get("live_data")
        return data if isinstance(data, dict) else None

    async def get_control(self) -> dict[str, Any]:
        data = await self.get("control")
        return data if isinstance(data, dict) else {}

    async def get_history_logs(self, limit_last: int | None = None) -> list[dict[str, Any]]:
        """Fetch historical telemetry logs enriched with exact UTC+6 timestamps."""
        params: dict[str, Any] | None = None
        if limit_last is not None:
            params = {"orderBy": '"$key"', "limitToLast": limit_last}
        raw = await self.get("history_logs", params=params)
        if not isinstance(raw, dict):
            return []
        return _parse_history_map(raw)

    async def get_history_logs_incremental(
        self,
        existing: list[dict[str, Any]],
        limit_last: int = 500,
    ) -> list[dict[str, Any]]:
        """Fetch only newly appended `/history_logs` rows since the last known Push ID."""
        if not existing or not existing[-1].get("id"):
            return await self.get_history_logs(limit_last=limit_last)

        last_id = str(existing[-1]["id"])
        raw = await self.get(
            "history_logs",
            params={"orderBy": '"$key"', "startAt": json.dumps(last_id)},
        )

        # If history was externally cleared/pruned so last_id disappeared, resync cleanly
        if not isinstance(raw, dict) or last_id not in raw:
            return await self.get_history_logs(limit_last=limit_last)

        delta = _parse_history_map({k: v for k, v in raw.items() if k != last_id})
        if not delta:
            return existing

        merged = (existing + delta)[-limit_last:]
        return merged

    async def set_control_key(self, key: str, value: Any) -> Any:
        return await self.put(f"control/{key}", value, silent=True)

    async def set_ml_load(self, label: str) -> Any:
        clamped = label.strip()[:15] or "ML: WAITING"
        return await self.put("control/ml_load", clamped, silent=True)

    async def put_analytics(self, analytics_payload: dict[str, Any]) -> Any:
        return await self.put("analytics", analytics_payload, silent=True)

    async def put_model_metrics(self, metrics_payload: dict[str, Any]) -> Any:
        return await self.put("model_metrics", metrics_payload, silent=True)

    async def get_admin_meta(self) -> dict[str, Any] | None:
        """Read non-sensitive operational admin flags (relay lock & audit log; never credentials)."""
        data = await self.get("admin_meta")
        return data if isinstance(data, dict) else None

    async def put_admin_meta(self, meta_payload: dict[str, Any]) -> Any:
        """Persist non-sensitive operational admin flags so cloud PaaS restarts keep lock/audit state."""
        return await self.put("admin_meta", meta_payload, silent=True)

    async def get_calibration_backup(self) -> list[dict[str, Any]] | None:
        """Read cloud-mirrored real calibration rows (for ephemeral PaaS container resilience)."""
        data = await self.get("calibration_backup")
        return data if isinstance(data, list) else None

    async def put_calibration_backup(self, rows: list[dict[str, Any]] | None) -> Any:
        return await self.put("calibration_backup", rows, silent=True)
