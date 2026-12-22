# VoltSense ESP32 Edge Firmware (`v2.5`)

Dual-core FreeRTOS firmware for single-phase AC power metering, sub-second edge fault protection, local SSD1306 OLED telemetry, and persistent TLS cloud synchronization over ESP-IDF `esp_http_client`.

## Firmware Architecture

### 1. Dual-Core FreeRTOS Task Partitioning
Networking stalls (DNS resolution, TCP retransmissions, TLS handshakes) must never delay electrical fault protection or freeze local instrumentation. The firmware pins real-time protection and cloud I/O to separate Xtensa LX6 cores, sharing state through a FreeRTOS mutex (`stateMutex`):

- **Core 1 (`loop`, Deterministic Metering & Relay Protection):**
  - Polls the optoisolated **PZEM-004T v3.0** over `Serial2` (`9600 8N1` Modbus RTU) every `300 ms`.
  - Enforces debounced latching over-voltage (`> 265.0 V`) and active power overload (`> 250.0 W` configurable bench limit) cut-off within two consecutive samples (`~600 ms`).
  - Drives the 128x64 I2C SSD1306 OLED (`Wire.setTimeOut(50)`) and status LEDs (`GPIO 2`, `GPIO 25`, `GPIO 32`).
  - Executes **zero network calls** on Core 1.
- **Core 0 (`cloudSyncTask`, Persistent HTTPS Synchronization):**
  - Uses native ESP-IDF `esp_http_client` with persistent TCP/TLS keep-alive (`keep_alive_enable = true`), IPv4 address-family pinning, `?print=silent` (`HTTP 204 No Content`) write suppression, and static char buffers (zero `String` heap fragmentation).
  - Pins the **Google Trust Services Root R1** certificate (`GTS_ROOT_R1_PEM`, valid through 2036), providing full TLS peer verification while saving ~65 KB flash compared to linking the full CA bundle.
  - Alternates `/live_data.json` telemetry pushes and `/control.json` command polls on an `850 ms` cadence (`~1.0–1.2 s` end-to-end RTT) and appends `/history_logs.json` snapshots every `20 s`.

### 2. Hardware Watchdog & Fault-Latch Guarantees
- **15-Second Task Watchdog (`esp_task_wdt`):** Both Core 1 and Core 0 subscribe to the hardware watchdog timer (`trigger_panic = true`), guaranteeing autonomous recovery if any lower-level Wi-Fi/LwIP/TLS driver call stalls.
- **ESP32 Arduino Core 4.x UART2 Initialization Order:** Allocates `Serial2` (`GPIO 16/17`) and `PZEM004Tv30` inside `setup()` rather than global static scope so `HardwareSerial::begin()` never races global FreeRTOS mutex initialization.
- **Cold-Boot & Inrush Hardening:**
  - Flushes `Serial2` RX buffer prior to every `300 ms` poll and rejects out-of-envelope Modbus frames (`V not in [60, 320] V`, `f not in [40, 70] Hz`, `PF not in [0, 1.05]`, `I > 110 A`, `P > 25 kW`).
  - Applies a `1.2 s` post-relay warm-up blanking window (`PZEM_WARMUP_MS`) after relay closure so capacitive SMPS inrush currents and PZEM power-up transients do not trigger false trips.
- **Cloud Fault-Latch Interlock (`faultRelaySynced`):** Upon an edge trip, the relay opens immediately on Core 1 and latches `isTripped = true`. Core 0 retries `PUT /control/relay.json = 0` until `HTTP 200/204` is confirmed before honoring any remote `relay = 1` re-close command, preventing unintended re-energization across transient Wi-Fi drops.

## Build & Flash (`arduino-cli` + `esptool`)

> **High-Voltage Safety:** Always disconnect the 220V AC mains plug from the wall outlet before connecting USB-C to the ESP32 for flashing or serial debugging.

### Required Arduino Libraries
- Board package: `esp32:esp32` (`4.x`)
- `PZEM004Tv30`
- `Adafruit SSD1306` + `Adafruit GFX Library`
- `ArduinoJson` (`7.x`)
- `WiFiManager` (`tzapu`)

### Compile & Flash (Linux)

```bash
# 1. Compile with DIO 40 MHz (required for 0xC4/6016 4 MB SPI flash chips)
arduino-cli compile \
  --fqbn esp32:esp32:esp32:FlashMode=dio,FlashFreq=40 \
  --output-dir /tmp/voltsense_esp32 \
  firmware/smart_energy_esp32

# 2. Identify CH340C USB-UART port
ls /dev/ttyUSB* /dev/ttyACM*

# 3. Flash uncompressed image at 115200 baud
~/.arduino15/packages/esp32/tools/esptool_py/5.3.1/esptool \
  --chip esp32 --port /dev/ttyUSB0 --baud 115200 \
  --before default-reset --after hard-reset write-flash -u \
  --flash-mode dio --flash-freq 40m --flash-size 4MB \
  0x1000 /tmp/voltsense_esp32/smart_energy_esp32.ino.bootloader.bin \
  0x8000 /tmp/voltsense_esp32/smart_energy_esp32.ino.partitions.bin \
  0xe000 ~/.arduino15/packages/esp32/hardware/esp32/4.0.0/tools/partitions/boot_app0.bin \
  0x10000 /tmp/voltsense_esp32/smart_energy_esp32.ino.bin

# 4. Monitor runtime diagnostics (115200 baud)
arduino-cli monitor -p /dev/ttyUSB0 -c baudrate=115200
```

On first boot without saved Wi-Fi credentials, `WiFiManager` exposes a temporary captive portal (`192.168.4.1`, 180 s timeout) to provision SSID/WPA2 credentials into ESP32 NVS flash without hardcoding network secrets in source code.
