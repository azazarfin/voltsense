# VoltSense — Edge-to-Cloud Smart Power Meter & NILM Load Analytics

[![License: MIT](https://img.shields.io/badge/License-MIT-slate.svg)](LICENSE)
![Firmware](https://img.shields.io/badge/ESP32-FreeRTOS%20v2.5-0f766e)
![Backend](https://img.shields.io/badge/Python%203.12-FastAPI%20%2B%20scikit--learn-1d4ed8)
![Frontend](https://img.shields.io/badge/React%2019-TypeScript%20PWA-334155)

An end-to-end single-phase AC smart metering, edge protection, and Non-Intrusive Load Monitoring (NILM) system integrating a dual-core FreeRTOS **ESP32 + PZEM-004T v3.0** hardware node, real-time cloud synchronization, a **7-module IEEE 1459 machine learning analytics pipeline**, and an authenticated web/Android **Progressive Web App (PWA)** with physical relay safety interlocks.

---

## Hardware Node & Live Instrumentation

| Physical Bench Prototype (ESP32 + PZEM-004T + Relay + OLED) | Real-Time Telemetry & Socket Control (`#home`) |
|---|---|
| ![VoltSense Hardware Prototype](docs/assets/hardware-prototype.jpg) | ![VoltSense Live Home Dashboard](docs/assets/dashboard-home-dark.png) |

| Per-Appliance Energy Disaggregation & BERC LT-A Tariff Engine (`#usage`) |
|---|
| ![VoltSense Per-Device Usage & Tariff Analytics](docs/assets/dashboard-usage-dark.png) |

---

## System Architecture

```text
┌──────────────────────────────────────────────────────────────────────────────────┐
│ 1. EDGE HARDWARE & DUAL-CORE FREERTOS NODE (ESP32 + PZEM-004T v3.0 + 100A CT)    │
│                                                                                  │
│  [Core 1: Deterministic 300ms Protection]     [Core 0: Persistent TLS Sync]      │
│   - Modbus RTU poll (9600 8N1, RX flush)       - ESP-IDF esp_http_client         │
│   - >265 V swell & >250 W overload latch       - Pinned GTS Root R1 CA           │
│   - 2-sample debounce + 1.2s inrush blank      - Keep-alive + ?print=silent      │
│   - BC548 relay cutoff + SSD1306 I2C OLED      - 1.0s live push / 20s history    │
│   - Zero network calls (never blocks)          - 15s hardware esp_task_wdt       │
└───────────────────────────────────────┬──────────────────────────────────────────┘
                                        │ HTTPS REST (204 No Content)
                                        ▼
┌──────────────────────────────────────────────────────────────────────────────────┐
│ 2. REAL-TIME STATE BUS (Firebase RTDB, asia-southeast1)                          │
│    /live_data   /history_logs   /control   /analytics   /model_metrics           │
└───────────────────┬──────────────────────────────────────────┬───────────────────┘
                    │ Async httpx Pool (0.8s)                  │ WebSocket Push
                    ▼                                          ▼
┌─────────────────────────────────────────┐  ┌─────────────────────────────────────┐
│ 3. FASTAPI + SCIKIT-LEARN ML WORKER     │  │ 4. VOLTSENSE WEB & ANDROID PWA      │
│  - IEEE 1459 4D NILM (RF + KNN + OOD)   │  │  - Sub-second RMS waveform & gauges │
│  - Single-socket plug-session tracker   │  │  - Per-appliance Wh/cost/hour stack │
│  - [P, V, PF] Isolation Forest + 3.5σ   │◄─┤  - Live multi-state calibration UI  │
│  - BERC LT-A progressive slab engine    │  │  - Relay safety lock & audit log    │
│  - Autonomous <=15-char OLED label push │  │  - Light & warm-charcoal dark theme │
│  - PBKDF2-HMAC-SHA256 + signed tokens   │  └─────────────────────────────────────┘
└─────────────────────────────────────────┘
```

---

## Key Engineering Highlights

### 1. Hardware & Embedded Systems (`firmware/smart_energy_esp32/`)
- **Galvanically Isolated AC Metering:** Optoisolated Peacefair **PZEM-004T v3.0** with a closed-core `100 A` current transformer measuring true-RMS voltage (`V`), current (`I`), active power (`P`), cumulative energy (`kWh`), line frequency (`Hz`), and total power factor (`PF`) over `Serial2` (`GPIO 16/17`).
- **Anti-Chatter Relay Drive Stage:** `GPIO 27` drives a **BC548 NPN low-side inverter** (`1 kΩ` base resistor + `10 kΩ` base-to-GND pull-down) into an Active-LOW **Songle `SRD-05VDC-SL-C`** (`10 A / 250 VAC`) relay, preventing contact bounce during ESP32 boot/reset high-Z states.
- **Post-Relay Switched Voltage Sense:** The PZEM AC voltage tap is wired downstream of the relay `NO` terminal, providing physical confirmation of load-side AC isolation (`0.0 V`) whenever the relay opens while downstream analytics automatically partition `V == 0` frames out of statistical baselines.
- **Zero-Freeze Dual-Core Isolation:** Separating Core 1 protection/UI from Core 0 TLS I/O eliminates OLED refresh stalls and ensures ~600 ms hardware fault disconnection even under degraded Wi-Fi or packet loss, supervised by a 15-second hardware `esp_task_wdt` across both cores.
- **Fault-Latch Cloud Synchronization (`faultRelaySynced`):** After an edge over-voltage (`> 265 V`) or overload (`> 250 W`) trip, Core 0 confirms `PUT /control/relay.json = 0` (`HTTP 200/204`) before accepting any remote re-energization command.

### 2. IEEE 1459 NILM & 7-Module Power Analytics (`backend/app/ml/`)
- **Module 1 — IEEE 1459 Power-Triangle NILM (`nilm_classifier.py`):** Projects `[P, PF]` into voltage-invariant `[P, PF, S, N]` features ($S = P/\text{PF}$ in VA; total non-active power $N = \sqrt{S^2 - P^2}$ in VAR combining fundamental reactive $Q_1$ and harmonic distortion power $D$). Pairs a 100-tree **Random Forest** with a distance-weighted **KNN** benchmark, evaluated strictly via **5-fold Stratified Out-of-Fold Cross-Validation**.
- **Variable-Load Trajectory OOD + Plug-Session Continuity:** Computes normalized distance against piecewise-linear $(P \mapsto \text{PF})$ trajectories across multi-state profiles to reject unknown cold loads (`d > 3.5`), while locking continuous energized plug sessions (`P >= 1.5 W`) so variable SMPS/Active-PFC ramps (e.g., gaming laptop turbo boost `60 W -> 145 W+`) never falsely detach to `UNKNOWN LOAD`.
- **Module 2 — BERC LT-A Tariff Forecaster (`tariff_forecaster.py`):** Gap-capped (`300 s`) trapezoidal time integration mapped onto official Bangladesh Energy Regulatory Commission (BERC LT-A, June 2026) progressive residential slabs (`৳4.63` Lifeline to `৳17.35/kWh` Step 6).
- **Module 3 — Profile-Anchored Anomaly Detector (`anomaly_detector.py`):** Unsupervised `IsolationForest` on orthogonal `[Power, Voltage, PF]` vectors anchored with calibrated appliance envelopes and paired with a $3.5\sigma$ voltage excursion guard.
- **Module 4 — Range-Aware Health Drift (`appliance_health.py`):** Evaluates live power and PF degradation against each appliance's calibrated $[P_{\min}, P_{\max}]$ and $\text{PF}_{\min}$ envelope.
- **Module 5 — UTC+6 Peak Hours & Per-Appliance Disaggregation (`peak_analyzer.py`, `device_usage.py`):** Decodes server timestamps and 64-radix Firebase Push IDs into 24-hour `UTC+6` demand stacks, quantifying national evening grid-peak share (`17:00–23:00 BDT`) and per-device Wh, runtime, and monthly cost share.
- **Module 6 — Standby / Vampire Waste (`standby_detector.py`):** Flags `1.5–12.0 W` phantom draw while exempting parasitic socket neon current (`<= 2.2 W, PF <= 0.25`) and calibrated low-wattage active devices.
- **Module 7 — Priority Rule Synthesizer (`recommendations.py`):** Generates severity-ranked electrical and tariff advisories.

### 3. Security & Physical Switching Safeguards (`backend/app/auth.py`)
- **Authentication Gate:** Full-screen administrator login backed by `200,000`-iteration `PBKDF2-HMAC-SHA256` password digests and signed `HMAC-SHA256` session tokens with `token_version` instant global revocation.
- **Server-Enforced Relay Safety Interlock:** Engaging the **Relay Safety Lock** blocks all remote 220V switching requests with `HTTP 423 Locked` at the API layer and records every actuation, calibration edit, and auth event in a persistent audit log.

---

## Hardware Pinout Summary

| Peripheral | Pin / Signal | ESP32 GPIO / Rail | Notes |
|---|---|---|---|
| **PZEM-004T v3.0** | `5V`, `GND`, `TX`, `RX` | `VIN`, `GND`, `GPIO 16` (`RX2`), `GPIO 17` (`TX2`) | Optoisolated `9600 8N1` Modbus RTU |
| **SSD1306 0.96" OLED** | `VCC`, `GND`, `SDA`, `SCL` | `VIN`, `GND`, `GPIO 21`, `GPIO 22` | I2C `0x3C`, `50 ms` bus timeout |
| **Relay Driver (BC548)** | Base (`1 kΩ` + `10 kΩ` pull-down) | `GPIO 27` (`HIGH` = Relay Closed) | Drives Active-LOW Songle `10A 250VAC` relay |
| **Status LEDs (`220 Ω`)** | Wi-Fi (Blue) / Load (Yellow) / Fault (Red) | `GPIO 2` / `GPIO 25` / `GPIO 32` | `GPIO 32` strobes at `150 ms` on fault latch |

Full circuit topology and AC wiring analysis: [`docs/hardware-architecture.md`](docs/hardware-architecture.md).

---

## Empirical NILM Benchmark Results

Evaluated on real measured AC signatures (`data/calibration_real.csv`, `n = 63` samples across 3 distinct SMPS / Active-PFC loads — including overlapping `10–19 W` monitor vs. USB-PD CV-taper states) using **5-fold Stratified Out-of-Fold Cross-Validation**:

| Calibrated Load | Samples | Active Power ($P$) | Range (W) | Power Factor ($\text{PF}$) | Apparent ($S$) | Non-Active ($N$) |
|---|---:|---:|---:|---:|---:|---:|
| `MSI PRO MP225` (21.5" IPS Monitor) | 29 | `11.5 +/- 4.7 W` | `7.0 – 18.9` | `0.42 +/- 0.06` | `26.5 VA` | `23.8 VAR` |
| `XIAOMI 45W` (USB-PD Bulk + CV Taper) | 26 | `23.1 +/- 8.8 W` | `10.3 – 32.7` | `0.57 +/- 0.05` | `39.5 VA` | `31.9 VAR` |
| `PREDATORLAPTOP` (Active-PFC Workstation) | 8 | `67.1 +/- 4.8 W` | `57.1 – 72.1` | `0.82 +/- 0.01` | `82.2 VA` | `47.4 VAR` |

- **Random Forest (`n=100, depth=8`) 5-Fold OOF Accuracy:** **`96.8%`** (Feature importances: `PF = 0.38`, `P = 0.25`, `N = 0.19`, `S = 0.17`)
- **Distance-Weighted KNN (`k=3`) 5-Fold OOF Accuracy:** **`100.0%`**
- **Runtime Overhead:** `< 0.1%` steady-state CPU (`6` threads with `OPENBLAS_NUM_THREADS=1` and 20-second DataFrame memoization).

![NILM Decision Regions in Power-PF Space](reports/figures/nilm_decision_boundary.png)

Full metrics and generated diagnostic plots: [`reports/ml_evaluation_summary.md`](reports/ml_evaluation_summary.md).

---

## Repository Structure

```text
voltsense/
├── firmware/smart_energy_esp32/   # Dual-core FreeRTOS ESP32 sketch (v2.5) + flash guide
├── backend/
│   ├── app/
│   │   ├── main.py                # FastAPI endpoints, auth middleware & SPA static host
│   │   ├── auth.py                # PBKDF2-HMAC-SHA256 auth, Relay Safety Lock & audit log
│   │   ├── worker.py              # Async 0.8s telemetry loop & OLED NILM label pusher
│   │   ├── firebase_client.py     # Persistent async httpx client for Firebase RTDB
│   │   └── ml/                    # 7-module analytics engine + 300-DPI figure exporter
│   └── tests/test_ml_engine.py    # Unit & integration suite (NILM, session lock, auth)
├── frontend/                      # React 19 + TypeScript + Vite + Tailwind v4 Web/Android PWA
├── data/                          # Real & baseline [Power, PF, Appliance] calibration CSVs
├── reports/                       # Reproducible JSON/Markdown evaluation tables & 300-DPI PNGs
├── docs/                          # Hardware, ML math, cloud protocol & deployment specs
├── Dockerfile                     # Unified Python 3.12 container image
├── render.yaml / railway.json     # Cloud PaaS deployment manifests
└── scripts/start_server.sh        # One-command local production launcher
```

---

## Quick Start

### 1. Unified Local Stack (FastAPI + Autonomous ML Worker + PWA)

Prerequisites: **Python 3.11/3.12** (with [`uv`](https://docs.astral.sh/uv/) or `pip`) and **Node.js 20+**.

```bash
# Build frontend bundle (if not built) and start FastAPI + ML worker on http://localhost:8085
./scripts/start_server.sh
```

Or run backend and Vite dev server separately during development:

```bash
# Terminal 1 — FastAPI + 7-Module ML Worker (port 8085)
cd backend
cp .env.example .env   # set ADMIN_PASSWORD & AUTH_SECRET_KEY
uv sync --python 3.12
uv run uvicorn app.main:app --host 0.0.0.0 --port 8085

# Terminal 2 — React + Vite HMR Frontend (port 5173)
cd frontend
npm install
VITE_API_BASE_URL=http://localhost:8085 npm run dev
```

### 2. Run Automated Test Suite & Regenerate ML Benchmarks

```bash
cd backend
uv run pytest -q
uv run python -m app.ml.reporting
```

### 3. Compile & Flash ESP32 Firmware

```bash
arduino-cli compile \
  --fqbn esp32:esp32:esp32:FlashMode=dio,FlashFreq=40 \
  --output-dir /tmp/voltsense_esp32 \
  firmware/smart_energy_esp32
```

See [`firmware/smart_energy_esp32/README.md`](firmware/smart_energy_esp32/README.md) for the full `esptool` flash command and safety checklist.

---

## Technical Documentation

- [Hardware Architecture, Schematic & Pinout](docs/hardware-architecture.md)
- [Machine Learning & Power Analytics Specification](docs/ml-architecture.md)
- [Cloud Telemetry Protocol & Real-Time Schema](docs/cloud-telemetry-protocol.md)
- [ESP32 Dual-Core FreeRTOS Firmware Guide](firmware/smart_energy_esp32/README.md)
- [Cloud Deployment Guide (Render / Railway + Vercel)](docs/deployment-guide.md)

---

## Author & License

Engineered by **Azaz Arfin** ([@azazarfin](https://github.com/azazarfin)).  
Released under the [MIT License](LICENSE).
