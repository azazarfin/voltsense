# Hardware Architecture, Schematic & Pinout Reference

VoltSense combines an optoisolated single-phase AC power metering front-end, an NPN-driven electromechanical cutoff relay, and a 30-pin ESP32 microcontroller node with local OLED telemetry.

![VoltSense Hardware Prototype](assets/hardware-prototype.jpg)

---

## 1. Bill of Materials (BOM)

| Subsystem | Component | Specification | Function |
|---|---|---|---|
| **MCU** | ESP32 DevKit V1 (30-pin, USB-C) | Dual-core Xtensa LX6 @ 240 MHz, CH340C USB-UART, 4 MB DIO SPI Flash | Edge protection (Core 1) + TLS telemetry (Core 0) |
| **AC Metering** | Peacefair PZEM-004T v3.0 + CT | `80–260 VAC`, `0–100 A` closed-core CT, `45–65 Hz`, optoisolated TTL Modbus RTU (`9600 8N1`) | RMS `V, I, P, E, f, PF` measurement |
| **Switching** | Songle `SRD-05VDC-SL-C` Module | 5V DC coil, `10 A / 250 VAC` SPDT contact, Active-LOW trigger input | Mains Live isolation & remote switching |
| **Relay Driver** | `BC548` NPN BJT + Bias Network | `1 kΩ` series base resistor + `10 kΩ` base-to-GND pull-down | Inverts Active-HIGH `GPIO 27` to Active-LOW relay `IN`; eliminates boot-time relay chatter |
| **Local Display** | 0.96" SSD1306 OLED | `128x64` monochrome I2C (`0x3C`), onboard 3.3V LDO | Real-time metering + cloud NILM load banner + inverted fault alert screen |
| **Indicators** | 3x 5mm Status LEDs | Blue (Wi-Fi), Yellow (Active Load), Red (Fault Strobe), each with `220 Ω` current limiter | Hardware state indication |
| **AC Outlet** | Multi-Standard Switched Socket | 250 VAC universal receptacle with rocker switch & neon indicator | Monitored load connection point |

---

## 2. Single-Phase AC & Low-Voltage DC Topology

```text
220-255 VAC Mains
  Live (L) ──────► [ 100A CT Toroid ] ──────► Relay COM
                                                   │
                                              Relay NO (Switched Live)
                                                   │
                                           [ Terminal Block ]
                                             ├──► Output Socket (L)
                                             └──► PZEM-004T AC Sense (L)
  Neutral (N) ─────────────────────────────► [ Terminal Block ]
                                             ├──► Output Socket (N)
                                             └──► PZEM-004T AC Sense (N)

  PZEM-004T Optocoupler TTL ◄── UART2 (GPIO 16/17) ──► ESP32 (5V USB-C Rail)
  Songle Relay IN (Active-LOW) ◄── BC548 Collector ◄── 1kΩ ── GPIO 27 (10kΩ to GND)
  SSD1306 128x64 OLED (0x3C) ◄──── I2C (GPIO 21/22) ─────────┘
```

---

## 3. Low-Voltage Control Pinout (DC Domain)

| Peripheral | Signal / Pin | ESP32 / Rail Connection | Electrical Notes |
|---|---|---|---|
| **PZEM-004T v3.0** | `5V` / `GND` | `VIN` (5V USB rail) / `GND` | Powers internal optocouplers on isolated MCU side |
| **PZEM-004T v3.0** | `TX` / `RX` | `GPIO 16` (`RX2`) / `GPIO 17` (`TX2`) | Hardware `Serial2` at `9600` baud |
| **SSD1306 OLED** | `VCC` / `GND` | `VIN` (5V rail) / `GND` | Regulated via breakout's onboard 3.3V LDO |
| **SSD1306 OLED** | `SDA` / `SCL` | `GPIO 21` / `GPIO 22` | Standard I2C (`0x3C`), 50 ms bus timeout configured |
| **BC548 Relay Stage** | Base | `GPIO 27` via `1 kΩ` (`10 kΩ` pull-down to `GND`) | Keeps BJT cut off during ESP32 reset / high-Z boot |
| **BC548 Relay Stage** | Collector / Emitter | Relay `IN` / `GND` | `GPIO 27 = HIGH` saturates BJT, pulling Relay `IN` LOW to energize coil |
| **Songle 5V Relay** | `VCC` / `GND` | `VIN` (5V rail) / `GND` | Draws ~70 mA from 5V rail when closed |
| **Wi-Fi LED (Blue)** | Anode | `GPIO 2` via `220 Ω` | Solid HIGH while `WL_CONNECTED` |
| **Load LED (Yellow)** | Anode | `GPIO 25` via `220 Ω` | Solid HIGH when `relay_status == 1` and `P >= 1.5 W` |
| **Fault LED (Red)** | Anode | `GPIO 32` via `220 Ω` | Strobes at `150 ms` interval during latched `OVERVOLT` / `OVERLOAD` |
| **Aux Alarm Header** | Signal | `GPIO 33` | Optional piezo buzzer output (unpopulated on bench board) |

---

## 4. Hardware-Software Co-Design Details

### A. Post-Relay AC Voltage Sensing (`0 V` Isolation Verification)
The PZEM-004T high-voltage measurement tap is connected to the **switched load side (`NO`)** of the relay at the distribution terminal block rather than unswitched mains Live:
- **Electrical Consequence:** Opening the relay physically removes 220V AC from both the load receptacle and the PZEM-004T high-voltage measurement IC, confirming true downstream galvanic isolation (`V = 0.0 V, I = 0.0 A, P = 0.0 W, PF = 0.0`).
- **Analytics Handling:** `backend/app/ml/preprocessing.py` explicitly separates post-relay isolated samples (`V == 0` while `relay_status == 0`) from energised grid telemetry so idle/off periods never skew `IsolationForest` voltage distributions, time-weighted BERC bill projections, or active duty-cycle metrics. In the dashboard, this state renders cleanly as **`Socket Off (AC Isolated)`** rather than an under-voltage fault.

### B. Receptacle Neon Indicator Suppression (`<= 2.2 W`, `PF <= 0.25`)
Switched universal receptacles with integrated neon rocker indicators introduce a small capacitive/glow discharge current (`~1.5–1.8 W` at `PF ~ 0.16`) when switched ON with no external appliance attached. `preprocessing.py` filters readings with `P <= 2.2 W` and `PF <= 0.25` to zero-load state (`NO LOAD`), preventing false NILM classifications or phantom standby alerts.

### C. Bangladesh Off-Peak Grid Float (`265 V` Over-Voltage Ceiling)
Residential single-phase distribution feeders in Bangladesh routinely float between `248 V` and `256 V` during low-load night hours. Setting `MAX_VOLTAGE = 265.0 V` (`+20.5%` above nominal `220 V`, within SMPS universal input specifications of `100–240 VAC +/- 10% = 264 VAC`) prevents nuisance night-time trips while still disconnecting destructive neutral-loss swells.
