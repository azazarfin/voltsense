# Cloud Telemetry Protocol & Real-Time State Schema

VoltSense uses **Firebase Realtime Database (`asia-southeast1`, Singapore)** as a low-latency state bus bridging the ESP32 edge node (HTTPS REST with persistent TLS keep-alive), the Python FastAPI + `scikit-learn` analytics worker (async `httpx` pool), and the React PWA client (WebSocket push subscriptions + authenticated control API).

---

## 1. Database Tree Topology

```text
/
├── live_data           # ESP32 -> Cloud (PUT every ~1.0 s, ?print=silent)
├── history_logs        # ESP32 -> Cloud (POST every 20 s, server Push-ID keys)
├── control             # Bidirectional hardware control & OLED NILM label node
│   ├── relay           # 1 = Closed (ON) / Clear latch, 0 = Open (OFF)
│   ├── ml_load         # <=15-char ASCII appliance label rendered on ESP32 OLED
│   ├── demo_mode       # 1 = 60x energy integration acceleration, 0 = 1x real-time
│   └── reset_energy    # 1 = Reset PZEM kWh accumulator (cleared to 0 by ESP32)
├── analytics           # Python ML Worker -> PWA (7-module output + device usage)
├── model_metrics       # Python ML Worker -> PWA (5-fold OOF CV metrics + profiles)
├── admin_meta          # Non-secret relay lock flag & audit log mirror
└── calibration_backup  # Cloud mirror of calibrated [Power, PF, Appliance] samples
```

---

## 2. Node Payloads

### A. `/live_data` (Edge Telemetry Frame)
Written by Core 0 on the ESP32 using `PUT /live_data.json?print=silent` (`HTTP 204` saves ~350 bytes of redundant response parsing per second):

```json
{
  "voltage": 254.4,
  "current": 0.10,
  "power": 10.3,
  "energy": 0.420,
  "frequency": 50.0,
  "pf": 0.42,
  "estimated_cost_bdt": 3.57,
  "relay_status": 1,
  "demo_mode": 0,
  "uptime_sec": 24190,
  "detected_load": "MSI PRO MP225",
  "fault": "NONE",
  "trip_details": "NONE",
  "ts": 1798148717412
}
```
- `ts`: Populated server-side by Firebase via `{"ts": {".sv": "timestamp"}}` (Unix epoch milliseconds). Both the backend worker and PWA compute liveness against `ts` (`device_offline_timeout_sec = 6.0 s`) without requiring NTP or a battery-backed RTC on the ESP32.
- `fault`: `"NONE"`, `"OVERLOAD"`, or `"OVERVOLT"`. During a latched fault, Core 0 continues publishing `/live_data` heartbeats so remote operators see the exact fault state (`trip_details`, e.g., `"265.4W (Lim:250W)"`) while the device remains online.

### B. `/history_logs/<push_id>` (Time-Series Archive)
Appended every `20 s` via `POST /history_logs.json?print=silent`:

```json
{
  "-P9X7sIILbvKS7-qSTYw": {
    "voltage": 253.8,
    "current": 0.29,
    "power": 58.6,
    "energy": 0.418,
    "pf": 0.80,
    "relay_status": 1,
    "uptime_sec": 23800,
    "ts": 1798148327105
  }
}
```

### C. `/control` (Actuation & Edge OLED Feedback)
- **Hardware Safety Boundary:** Browser clients never write directly to `/control/relay`, `/control/demo_mode`, or `/control/reset_energy`. All state-changing actions pass through the FastAPI backend (`POST /api/control`), which enforces **PBKDF2/HMAC administrator authentication**, checks the **Relay Safety Lock (`HTTP 423 Locked`)**, and records a chronological **Switch Audit Log** entry before updating Firebase.
- **Autonomous OLED NILM Feedback:** When `backend/app/worker.py` classifies an active appliance, it normalizes the label to `<= 15` uppercase ASCII characters and writes `/control/ml_load.json` *only on state transitions* (plus a 30 s keep-sync check), eliminating redundant REST writes.

---

## 3. Recovering Millisecond Timestamps from Legacy Push IDs

For historical entries recorded prior to `{".sv": "timestamp"}` injection, `backend/app/ml/preprocessing.py` deterministically recovers the exact server-side millisecond Unix timestamp from the first 8 base-64-ordered characters of the 20-character Firebase Push ID:

```python
from datetime import datetime, timedelta, timezone

PUSH_CHARS = "-0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ_abcdefghijklmnopqrstuvwxyz"
BDT_TZ = timezone(timedelta(hours=6))

def decode_push_id(push_id: str) -> datetime:
    ts_ms = 0
    for ch in push_id[:8]:
        ts_ms = ts_ms * 64 + PUSH_CHARS.index(ch)
    return datetime.fromtimestamp(ts_ms / 1000.0, tz=BDT_TZ)
```
