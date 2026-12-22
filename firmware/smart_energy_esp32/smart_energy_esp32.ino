/*
 * VoltSense — Edge-to-Cloud Smart Power Meter & Protection Node
 * Production Dual-Core FreeRTOS ESP32 Firmware (v2.5)
 *
 * Production Architecture & Reliability Guarantees:
 *   1. Dual-Core FreeRTOS Decoupling:
 *        - Core 1 (loop): Real-time PZEM-004T polling (300 ms), Over-Voltage (265 V) &
 *          Overload (250 W) relay protection, LEDs, and OLED display (Wire 50 ms timeout).
 *          ZERO network calls on Core 1 -> OLED, LEDs & protection can NEVER freeze.
 *        - Core 0 (cloudSyncTask): Native ESP-IDF esp_http_client with persistent HTTPS
 *          keep-alive, pinned Google Trust Services Root R1 CA (GTS_ROOT_R1_PEM), IPv4-only
 *          DNS, ?print=silent (HTTP 204), and zero-heap-churn static buffers.
 *   2. Hardware Task Watchdog Timer (esp_task_wdt, 15 s):
 *        - Monitors both Core 1 and Core 0; guarantees automatic recovery if any lower-level
 *          Wi-Fi/LwIP/TLS driver call ever stalls.
 *   3. Owner-Controlled Firebase RTDB (asia-southeast1) + Server Timestamps ({".sv": "timestamp"})
 *   4. ESP32 Core 4.x UART2 Fix: initializes Serial2 + PZEM004Tv30 inside setup()
 *   5. PZEM Cold-Boot Hardening: Serial2 RX flush, physical-range sanity filter,
 *      1.2 s post-relay warm-up blanking, 2-sample trip debounce, fault-latch sync guard
 *
 * Hardware Pinout (Single-Phase Bench Prototype):
 *   PZEM-004T v3.0 : RX2=GPIO16, TX2=GPIO17 (5V VIN)
 *   0.96" OLED I2C : SDA=GPIO21, SCL=GPIO22 (Addr 0x3C)
 *   Relay (BC548)  : GPIO27 (1k base + 10k pull-down; HIGH = Relay ON)
 *   Wi-Fi LED Blue : GPIO2  (220 ohm)
 *   Load LED Yellow: GPIO25 (220 ohm)
 *   Fault LED Red  : GPIO32 (220 ohm)
 *   Buzzer         : GPIO33 (unpopulated on physical board)
 */

#include <WiFi.h>
#include <WiFiManager.h>
#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <PZEM004Tv30.h>
#include <ArduinoJson.h>
#include <esp_http_client.h>
#include <esp_task_wdt.h>

// Google Trust Services Root R1 (valid through 2036) — verifies Firebase RTDB TLS
// while saving ~65 KB flash vs. linking the full 200-CA esp_crt_bundle.
static const char GTS_ROOT_R1_PEM[] =
"-----BEGIN CERTIFICATE-----\n"
"MIIFVzCCAz+gAwIBAgINAgPlk28xsBNJiGuiFzANBgkqhkiG9w0BAQwFADBHMQsw\n"
"CQYDVQQGEwJVUzEiMCAGA1UEChMZR29vZ2xlIFRydXN0IFNlcnZpY2VzIExMQzEU\n"
"MBIGA1UEAxMLR1RTIFJvb3QgUjEwHhcNMTYwNjIyMDAwMDAwWhcNMzYwNjIyMDAw\n"
"MDAwWjBHMQswCQYDVQQGEwJVUzEiMCAGA1UEChMZR29vZ2xlIFRydXN0IFNlcnZp\n"
"Y2VzIExMQzEUMBIGA1UEAxMLR1RTIFJvb3QgUjEwggIiMA0GCSqGSIb3DQEBAQUA\n"
"A4ICDwAwggIKAoICAQC2EQKLHuOhd5s73L+UPreVp0A8of2C+X0yBoJx9vaMf/vo\n"
"27xqLpeXo4xL+Sv2sfnOhB2x+cWX3u+58qPpvBKJXqeqUqv4IyfLpLGcY9vXmX7w\n"
"Cl7raKb0xlpHDU0QM+NOsROjyBhsS+z8CZDfnWQpJSMHobTSPS5g4M/SCYe7zUjw\n"
"TcLCeoiKu7rPWRnWr4+wB7CeMfGCwcDfLqZtbBkOtdh+JhpFAz2weaSUKK0Pfybl\n"
"qAj+lug8aJRT7oM6iCsVlgmy4HqMLnXWnOunVmSPlk9orj2XwoSPwLxAwAtcvfaH\n"
"szVsrBhQf4TgTM2S0yDpM7xSma8ytSmzJSq0SPly4cpk9+aCEI3oncKKiPo4Zor8\n"
"Y/kB+Xj9e1x3+naH+uzfsQ55lVe0vSbv1gHR6xYKu44LtcXFilWr06zqkUspzBmk\n"
"MiVOKvFlRNACzqrOSbTqn3yDsEB750Orp2yjj32JgfpMpf/VjsPOS+C12LOORc92\n"
"wO1AK/1TD7Cn1TsNsYqiA94xrcx36m97PtbfkSIS5r762DL8EGMUUXLeXdYWk70p\n"
"aDPvOmbsB4om3xPXV2V4J95eSRQAogB/mqghtqmxlbCluQ0WEdrHbEg8QOB+DVrN\n"
"VjzRlwW5y0vtOUucxD/SVRNuJLDWcfr0wbrM7Rv1/oFB2ACYPTrIrnqYNxgFlQID\n"
"AQABo0IwQDAOBgNVHQ8BAf8EBAMCAYYwDwYDVR0TAQH/BAUwAwEB/zAdBgNVHQ4E\n"
"FgQU5K8rJnEaK0gnhS9SZizv8IkTcT4wDQYJKoZIhvcNAQEMBQADggIBAJ+qQibb\n"
"C5u+/x6Wki4+omVKapi6Ist9wTrYggoGxval3sBOh2Z5ofmmWJyq+bXmYOfg6LEe\n"
"QkEzCzc9zolwFcq1JKjPa7XSQCGYzyI0zzvFIoTgxQ6KfF2I5DUkzps+GlQebtuy\n"
"h6f88/qBVRRiClmpIgUxPoLW7ttXNLwzldMXG+gnoot7TiYaelpkttGsN/H9oPM4\n"
"7HLwEXWdyzRSjeZ2axfG34arJ45JK3VmgRAhpuo+9K4l/3wV3s6MJT/KYnAK9y8J\n"
"ZgfIPxz88NtFMN9iiMG1D53Dn0reWVlHxYciNuaCp+0KueIHoI17eko8cdLiA6Ef\n"
"MgfdG+RCzgwARWGAtQsgWSl4vflVy2PFPEz0tv/bal8xa5meLMFrUKTX5hgUvYU/\n"
"Z6tGn6D/Qqc6f1zLXbBwHSs09dR2CQzreExZBfMzQsNhFRAbd03OIozUhfJFfbdT\n"
"6u9AWpQKXCBfTkBdYiJ23//OYb2MI3jSNwLgjt7RETeJ9r/tSQdirpLsQBqvFAnZ\n"
"0E6yove+7u7Y/9waLd64NnHi/Hm3lCXRSHNboTXns5lndcEZOitHTtNCjv0xyBZm\n"
"2tIMPNuzjsmhDYAPexZ3FL//2wmUspO8IFgV6dtxQ/PeEMMA3KgqlbbC1j+Qa3bb\n"
"bP6MvPJwNQzcmRk13NfIRmPVNnGuV/u3gm3c\n"
"-----END CERTIFICATE-----\n";

// ==========================================
// 1. CLOUD & THRESHOLD CONFIGURATION
// ==========================================
static const char* FIREBASE_HOST =
    "https://smart-power-monitor-de0fc-default-rtdb.asia-southeast1.firebasedatabase.app";
static const char* URL_LIVE_DATA =
    "https://smart-power-monitor-de0fc-default-rtdb.asia-southeast1.firebasedatabase.app/live_data.json?print=silent";
static const char* URL_HISTORY =
    "https://smart-power-monitor-de0fc-default-rtdb.asia-southeast1.firebasedatabase.app/history_logs.json?print=silent";
static const char* URL_CONTROL =
    "https://smart-power-monitor-de0fc-default-rtdb.asia-southeast1.firebasedatabase.app/control.json";
static const char* URL_CONTROL_RELAY =
    "https://smart-power-monitor-de0fc-default-rtdb.asia-southeast1.firebasedatabase.app/control/relay.json?print=silent";
static const char* URL_CONTROL_RESET_ENERGY =
    "https://smart-power-monitor-de0fc-default-rtdb.asia-southeast1.firebasedatabase.app/control/reset_energy.json?print=silent";

static const float MAX_VOLTAGE = 265.0f;           // Over-voltage trip (Volts; above BD 255-258V off-peak float)
static const float MAX_POWER = 250.0f;             // Overload trip threshold (Watts; configurable bench limit)
static const float UNIT_RATE_BDT = 8.50f;          // Linear OLED tariff estimate (BERC LT-A Step 2)
static const float IDLE_POWER_THRESHOLD = 1.5f;    // Zero-load noise filter (Watts)
static const unsigned long SENSOR_POLL_MS = 300;   // >200ms PZEM library cache window
static const unsigned long PZEM_WARMUP_MS = 1200;  // Post-relay cold-boot blanking window
static const uint8_t TRIP_DEBOUNCE_COUNT = 2;      // 2 consecutive fault samples (~600ms)
static const unsigned long CLOUD_TICK_MS = 850;    // ~1.0s live telemetry + control loop on Core 0
static const unsigned long HISTORY_LOG_MS = 20000; // Historical logging interval (20s)
static const uint32_t WDT_TIMEOUT_MS = 15000;      // 15s hardware watchdog across both cores

// ==========================================
// 2. HARDWARE PIN DEFINITIONS
// ==========================================
#define PZEM_RX_PIN 16
#define PZEM_TX_PIN 17
#define RELAY_PIN 27        // BC548 Base (via 1k resistor + 10k pull-down to GND)
#define LED_WIFI_PIN 2      // Blue LED (Wi-Fi Status)
#define LED_LOAD_PIN 25     // Yellow LED (Load Active)
#define LED_OVERLOAD_PIN 32 // Red LED (Fault Strobe)
#define BUZZER_PIN 33       // Optional 5V Active Buzzer header (unpopulated on bench prototype)

#define SCREEN_WIDTH 128
#define SCREEN_HEIGHT 64

// Created in setup() after HardwareSerial Serial2 is constructed (ESP32 Core 4.x fix)
PZEM004Tv30* pzem = nullptr;
Adafruit_SSD1306 display(SCREEN_WIDTH, SCREEN_HEIGHT, &Wire, -1);

// ==========================================
// 3. CORE-SHARED STATE (SPINLOCK PROTECTED)
// ==========================================
portMUX_TYPE stateMux = portMUX_INITIALIZER_UNLOCKED;

struct TelemetrySnapshot {
  float v;
  float i;
  float p;
  float e;
  float f;
  float pf;
  float cost;
  bool relayState;
  bool demoMode;
  bool isFaultActive;
  bool faultRelaySynced;
  char faultTitle[16];
  char tripPointText[32];
  char mlDetectedLoad[16];
};

struct CloudCommands {
  bool hasRelayCmd;
  int relayCmd;
  bool hasDemoCmd;
  bool demoCmd;
  bool hasMlLoad;
  char mlLoad[16];
  bool resetEnergyRequested;
};

static TelemetrySnapshot sharedTelemetry = {
  0, 0, 0, 0, 0, 0, 0,
  true, false, false, true,
  "", "", "ML: WAITING"
};

static CloudCommands sharedCommands = {
  false, 1, false, false, false, "ML: WAITING", false
};

static volatile bool energyResetDoneAck = false;

// Core 1 local edge-control state (never touched by Core 0)
static bool relayState = true;
static bool demoMode = false;
static bool isFaultActive = false;
static bool blinkState = false;
static float simulatedEnergy = 0.0f;
static char faultTitle[16] = "";
static char tripPointText[32] = "";
static char mlDetectedLoad[16] = "ML: WAITING";

static float curV = 0, curI = 0, curP = 0, curE = 0, curF = 0, curPF = 0, curCost = 0;
static unsigned long lastSensorRead = 0;
static unsigned long lastBlink = 0;
static unsigned long relayEnabledAt = 0;
static uint8_t overVoltStreak = 0;
static uint8_t overLoadStreak = 0;

// Core 0 HTTP receive buffer (static, zero heap fragmentation)
static char httpRxBuf[512];
static size_t httpRxLen = 0;
static TaskHandle_t cloudTaskHandle = nullptr;

// Forward declarations
void showBootScreen();
void drawFaultAlertScreen(const char* title, const char* tripVal, bool blink);
void drawProfessionalUI(float v, float i, float p, float e, float pf, float cost, bool state, const char* headerText);
void cloudSyncTask(void* param);

// ==========================================
// 4. NATIVE ESP-IDF HTTPS CLIENT (CORE 0)
// ==========================================
static esp_err_t httpEventHandler(esp_http_client_event_t* evt) {
  if (evt->event_id == HTTP_EVENT_ON_DATA && evt->data && evt->data_len > 0) {
    size_t space = sizeof(httpRxBuf) - 1 - httpRxLen;
    if (space > 0) {
      size_t toCopy = (size_t)evt->data_len < space ? (size_t)evt->data_len : space;
      memcpy(httpRxBuf + httpRxLen, evt->data, toCopy);
      httpRxLen += toCopy;
      httpRxBuf[httpRxLen] = '\0';
    }
  }
  return ESP_OK;
}

static esp_http_client_handle_t createFirebaseClient() {
  esp_http_client_config_t cfg = {};
  cfg.url = URL_LIVE_DATA;
  cfg.cert_pem = GTS_ROOT_R1_PEM;
  cfg.timeout_ms = 3000;
  cfg.keep_alive_enable = true;
  cfg.keep_alive_idle = 5;
  cfg.keep_alive_interval = 5;
  cfg.keep_alive_count = 3;
  cfg.addr_type = HTTP_ADDR_TYPE_INET; // IPv4 only — eliminates IPv6 DNS hangs
  cfg.buffer_size = 1024;
  cfg.buffer_size_tx = 1024;
  cfg.disable_auto_redirect = true;
  cfg.event_handler = httpEventHandler;
  return esp_http_client_init(&cfg);
}

static int performFirebaseHttp(
    esp_http_client_handle_t client,
    esp_http_client_method_t method,
    const char* url,
    const char* body,
    size_t bodyLen) {
  for (int attempt = 0; attempt < 2; attempt++) {
    httpRxLen = 0;
    httpRxBuf[0] = '\0';

    esp_http_client_set_url(client, url);
    esp_http_client_set_method(client, method);
    if (body != nullptr && bodyLen > 0) {
      esp_http_client_set_header(client, "Content-Type", "application/json");
      esp_http_client_set_post_field(client, body, (int)bodyLen);
    } else {
      esp_http_client_delete_header(client, "Content-Type");
      esp_http_client_set_post_field(client, nullptr, 0);
    }

    esp_err_t err = esp_http_client_perform(client);
    if (err == ESP_OK) {
      int status = esp_http_client_get_status_code(client);
      if (status > 0) {
        return status;
      }
    }

    // Stale keep-alive socket or transient drop -> close cleanly and retry once
    esp_http_client_close(client);
    esp_task_wdt_reset();
    if (WiFi.status() != WL_CONNECTED) {
      return -1;
    }
  }
  return -1;
}

static void publishSnapshotToCloudState(bool newFaultLatched = false) {
  float displayEnergy = curE + simulatedEnergy;
  taskENTER_CRITICAL(&stateMux);
  sharedTelemetry.v = isFaultActive ? 0.0f : curV;
  sharedTelemetry.i = isFaultActive ? 0.0f : curI;
  sharedTelemetry.p = isFaultActive ? 0.0f : curP;
  sharedTelemetry.e = displayEnergy;
  sharedTelemetry.f = isFaultActive ? 0.0f : curF;
  sharedTelemetry.pf = isFaultActive ? 0.0f : curPF;
  sharedTelemetry.cost = curCost;
  sharedTelemetry.relayState = relayState;
  sharedTelemetry.demoMode = demoMode;
  sharedTelemetry.isFaultActive = isFaultActive;
  if (newFaultLatched) {
    sharedTelemetry.faultRelaySynced = false;
  }
  strncpy(sharedTelemetry.faultTitle, faultTitle, sizeof(sharedTelemetry.faultTitle) - 1);
  sharedTelemetry.faultTitle[sizeof(sharedTelemetry.faultTitle) - 1] = '\0';
  strncpy(sharedTelemetry.tripPointText, tripPointText, sizeof(sharedTelemetry.tripPointText) - 1);
  sharedTelemetry.tripPointText[sizeof(sharedTelemetry.tripPointText) - 1] = '\0';
  strncpy(sharedTelemetry.mlDetectedLoad, mlDetectedLoad, sizeof(sharedTelemetry.mlDetectedLoad) - 1);
  sharedTelemetry.mlDetectedLoad[sizeof(sharedTelemetry.mlDetectedLoad) - 1] = '\0';
  taskEXIT_CRITICAL(&stateMux);
}

static void consumeCloudCommandsOnCore1() {
  CloudCommands cmd;
  taskENTER_CRITICAL(&stateMux);
  cmd = sharedCommands;
  sharedCommands.hasRelayCmd = false;
  sharedCommands.hasDemoCmd = false;
  sharedCommands.hasMlLoad = false;
  sharedCommands.resetEnergyRequested = false;
  taskEXIT_CRITICAL(&stateMux);

  if (cmd.hasRelayCmd) {
    if (cmd.relayCmd == 1) {
      bool wasOff = !relayState || isFaultActive;
      isFaultActive = false;
      overVoltStreak = 0;
      overLoadStreak = 0;
      digitalWrite(LED_OVERLOAD_PIN, LOW);
      digitalWrite(BUZZER_PIN, LOW);
      faultTitle[0] = '\0';
      tripPointText[0] = '\0';
      relayState = true;
      digitalWrite(RELAY_PIN, HIGH);
      if (wasOff) {
        relayEnabledAt = millis();
      }
      taskENTER_CRITICAL(&stateMux);
      sharedTelemetry.faultRelaySynced = true;
      taskEXIT_CRITICAL(&stateMux);
    } else if (cmd.relayCmd == 0) {
      relayState = false;
      overVoltStreak = 0;
      overLoadStreak = 0;
      digitalWrite(RELAY_PIN, LOW);
    }
  }

  if (cmd.hasMlLoad) {
    strncpy(mlDetectedLoad, cmd.mlLoad, sizeof(mlDetectedLoad) - 1);
    mlDetectedLoad[sizeof(mlDetectedLoad) - 1] = '\0';
  }

  if (cmd.hasDemoCmd) {
    demoMode = cmd.demoCmd;
  }

  if (cmd.resetEnergyRequested && pzem != nullptr) {
    pzem->resetEnergy();
    simulatedEnergy = 0.0f;
    curE = 0.0f;
    curCost = 0.0f;
    energyResetDoneAck = true;
  }
}

void cloudSyncTask(void* param) {
  (void)param;
  esp_task_wdt_add(nullptr);

  esp_http_client_handle_t client = createFirebaseClient();
  char jsonBuf[384];
  unsigned long lastHistorySent = 0;
  unsigned long lastReconnectAttempt = 0;
  int consecutiveFailures = 0;

  // Initial relay=1 announcement at boot
  if (WiFi.status() == WL_CONNECTED) {
    performFirebaseHttp(client, HTTP_METHOD_PUT, URL_CONTROL_RELAY, "1", 1);
  }

  for (;;) {
    esp_task_wdt_reset();
    unsigned long cycleStart = millis();

    if (WiFi.status() != WL_CONNECTED) {
      digitalWrite(LED_WIFI_PIN, LOW);
      esp_http_client_close(client);
      if (millis() - lastReconnectAttempt >= 10000) {
        lastReconnectAttempt = millis();
        Serial.println("[WIFI] Disconnected -> reconnecting...");
        WiFi.reconnect();
      }
      vTaskDelay(pdMS_TO_TICKS(500));
      continue;
    }

    digitalWrite(LED_WIFI_PIN, HIGH);

    // Copy snapshot from Core 1 atomically
    TelemetrySnapshot snap;
    taskENTER_CRITICAL(&stateMux);
    snap = sharedTelemetry;
    taskEXIT_CRITICAL(&stateMux);

    // 1. If a new fault just latched, sync relay=0 to cloud BEFORE listening for remote reset=1
    if (snap.isFaultActive && !snap.faultRelaySynced) {
      int rCode = performFirebaseHttp(client, HTTP_METHOD_PUT, URL_CONTROL_RELAY, "0", 1);
      if (rCode == 200 || rCode == 204) {
        taskENTER_CRITICAL(&stateMux);
        sharedTelemetry.faultRelaySynced = true;
        taskEXIT_CRITICAL(&stateMux);
        snap.faultRelaySynced = true;
        Serial.println("[SYNC] Fault relay=0 latched in cloud");
      }
    }

    // 2. Push /live_data.json?print=silent
    const char* loadLabel = (!snap.relayState)
                                ? "RELAY OFF"
                                : ((snap.p < IDLE_POWER_THRESHOLD) ? "NO LOAD" : snap.mlDetectedLoad);
    const char* faultStr = (snap.faultTitle[0] == '\0') ? "NONE" : snap.faultTitle;
    const char* tripStr = (snap.tripPointText[0] == '\0') ? "NONE" : snap.tripPointText;

    JsonDocument doc;
    doc["voltage"] = roundf(snap.v * 10.0f) / 10.0f;
    doc["current"] = roundf(snap.i * 100.0f) / 100.0f;
    doc["power"] = roundf(snap.p * 10.0f) / 10.0f;
    doc["energy"] = roundf(snap.e * 1000.0f) / 1000.0f;
    doc["frequency"] = roundf(snap.f * 10.0f) / 10.0f;
    doc["pf"] = roundf(snap.pf * 100.0f) / 100.0f;
    doc["estimated_cost_bdt"] = roundf(snap.cost * 100.0f) / 100.0f;
    doc["relay_status"] = snap.relayState ? 1 : 0;
    doc["demo_mode"] = snap.demoMode ? 1 : 0;
    doc["detected_load"] = loadLabel;
    doc["fault"] = faultStr;
    doc["trip_details"] = tripStr;
    doc["uptime_sec"] = millis() / 1000;
    doc["ts"][".sv"] = "timestamp";
    size_t len = serializeJson(doc, jsonBuf, sizeof(jsonBuf));

    unsigned long tPut = millis();
    int putCode = performFirebaseHttp(client, HTTP_METHOD_PUT, URL_LIVE_DATA, jsonBuf, len);
    unsigned long putMs = millis() - tPut;
    Serial.printf("[SYNC] PUT live -> %d (%lums, V=%.1f P=%.1f PF=%.2f heap=%u up=%lus)\n",
                  putCode, putMs, snap.v, snap.p, snap.pf, ESP.getFreeHeap(), millis() / 1000);

    if (putCode == 200 || putCode == 204) {
      consecutiveFailures = 0;
    } else {
      consecutiveFailures++;
    }

    esp_task_wdt_reset();

    // 3. Poll /control.json (skip while fault relay=0 isn't acknowledged yet)
    if (!snap.isFaultActive || snap.faultRelaySynced) {
      int getCode = performFirebaseHttp(client, HTTP_METHOD_GET, URL_CONTROL, nullptr, 0);
      if (getCode == 200 && httpRxLen > 0) {
        JsonDocument ctrlDoc;
        if (deserializeJson(ctrlDoc, httpRxBuf, httpRxLen) == DeserializationError::Ok) {
          taskENTER_CRITICAL(&stateMux);
          if (!ctrlDoc["relay"].isNull()) {
            sharedCommands.hasRelayCmd = true;
            sharedCommands.relayCmd = ctrlDoc["relay"].as<int>();
          }
          if (!ctrlDoc["demo_mode"].isNull()) {
            sharedCommands.hasDemoCmd = true;
            sharedCommands.demoCmd = (ctrlDoc["demo_mode"].as<int>() == 1);
          }
          if (!ctrlDoc["ml_load"].isNull()) {
            const char* pred = ctrlDoc["ml_load"].as<const char*>();
            if (pred != nullptr && pred[0] != '\0') {
              sharedCommands.hasMlLoad = true;
              strncpy(sharedCommands.mlLoad, pred, sizeof(sharedCommands.mlLoad) - 1);
              sharedCommands.mlLoad[sizeof(sharedCommands.mlLoad) - 1] = '\0';
            }
          }
          if (!ctrlDoc["reset_energy"].isNull() && ctrlDoc["reset_energy"].as<int>() == 1) {
            sharedCommands.resetEnergyRequested = true;
          }
          taskEXIT_CRITICAL(&stateMux);
        }
      } else if (getCode <= 0) {
        consecutiveFailures++;
      }
    }

    // 4. Acknowledge energy reset once Core 1 executes pzem->resetEnergy()
    if (energyResetDoneAck) {
      int ackCode = performFirebaseHttp(client, HTTP_METHOD_PUT, URL_CONTROL_RESET_ENERGY, "0", 1);
      if (ackCode == 200 || ackCode == 204) {
        energyResetDoneAck = false;
      }
    }

    // 5. Log historical telemetry every 20s (when not in active fault)
    if (!snap.isFaultActive && (millis() - lastHistorySent >= HISTORY_LOG_MS)) {
      lastHistorySent = millis();
      JsonDocument hdoc;
      hdoc["voltage"] = roundf(snap.v * 10.0f) / 10.0f;
      hdoc["current"] = roundf(snap.i * 100.0f) / 100.0f;
      hdoc["power"] = roundf(snap.p * 10.0f) / 10.0f;
      hdoc["energy"] = roundf(snap.e * 1000.0f) / 1000.0f;
      hdoc["pf"] = roundf(snap.pf * 100.0f) / 100.0f;
      hdoc["relay_status"] = snap.relayState ? 1 : 0;
      hdoc["detected_load"] = loadLabel;
      hdoc["uptime_sec"] = millis() / 1000;
      hdoc["ts"][".sv"] = "timestamp";
      size_t hlen = serializeJson(hdoc, jsonBuf, sizeof(jsonBuf));
      int hCode = performFirebaseHttp(client, HTTP_METHOD_POST, URL_HISTORY, jsonBuf, hlen);
      Serial.printf("[SYNC] POST history -> %d\n", hCode);
    }

    // If repeated HTTP errors persist despite WiFi claiming connected, refresh connection cleanly
    if (consecutiveFailures >= 8) {
      Serial.println("[SYNC] Repeated failures -> rebuilding HTTP client & Wi-Fi");
      esp_http_client_cleanup(client);
      client = createFirebaseClient();
      consecutiveFailures = 0;
      if (millis() - lastReconnectAttempt >= 15000) {
        lastReconnectAttempt = millis();
        WiFi.reconnect();
      }
    }

    esp_task_wdt_reset();

    // Maintain steady ~1.0s end-to-end cadence without busy spinning
    unsigned long elapsed = millis() - cycleStart;
    unsigned long waitMs = (elapsed < CLOUD_TICK_MS) ? (CLOUD_TICK_MS - elapsed) : 100;
    vTaskDelay(pdMS_TO_TICKS(waitMs));
  }
}

// ==========================================
// 5. SETUP & CORE 1 REAL-TIME EDGE LOOP
// ==========================================
void setup() {
  Serial.begin(115200);
  pinMode(RELAY_PIN, OUTPUT);
  pinMode(LED_WIFI_PIN, OUTPUT);
  pinMode(LED_LOAD_PIN, OUTPUT);
  pinMode(LED_OVERLOAD_PIN, OUTPUT);
  pinMode(BUZZER_PIN, OUTPUT);

  digitalWrite(RELAY_PIN, HIGH); // Relay ON by default
  relayEnabledAt = millis();
  digitalWrite(LED_WIFI_PIN, LOW);
  digitalWrite(LED_LOAD_PIN, LOW);
  digitalWrite(LED_OVERLOAD_PIN, LOW);
  digitalWrite(BUZZER_PIN, LOW);

  // Initialize UART2 + PZEM-004T v3.0 inside setup() so Serial2 mutex/periman is ready
  Serial2.begin(9600, SERIAL_8N1, PZEM_RX_PIN, PZEM_TX_PIN);
  pzem = new PZEM004Tv30(Serial2, PZEM_RX_PIN, PZEM_TX_PIN);
  Serial.printf("[INIT] PZEM-004T initialized on UART2 (RX=%d, TX=%d)\n", PZEM_RX_PIN, PZEM_TX_PIN);

  // Explicit 50 ms I2C timeout prevents OLED bus EMI glitches from ever hanging Core 1
  Wire.begin(21, 22);
  Wire.setTimeOut(50);

  if (!display.begin(SSD1306_SWITCHCAPVCC, 0x3C)) {
    Serial.println("SSD1306 OLED init failed!");
    for (;;);
  }

  showBootScreen();

  WiFiManager wm;
  wm.setConfigPortalTimeout(180);
  bool res = wm.autoConnect("Smart_Energy_Socket");

  if (!res) {
    ESP.restart();
  }

  WiFi.setSleep(false);
  WiFi.setAutoReconnect(true);
  digitalWrite(LED_WIFI_PIN, HIGH);

  display.clearDisplay();
  display.drawRect(0, 0, 128, 64, WHITE);
  display.setTextSize(1);
  display.setCursor(18, 20);
  display.println("SYSTEM ONLINE!");
  display.setCursor(14, 36);
  display.println("Dual-Core v2.5");
  display.display();
  delay(800);

  // Configure Hardware Task Watchdog (15 s) and subscribe Core 1 + Core 0 tasks
  esp_task_wdt_config_t wdtCfg = {
    .timeout_ms = WDT_TIMEOUT_MS,
    .idle_core_mask = (1 << 0),
    .trigger_panic = true,
  };
  if (esp_task_wdt_reconfigure(&wdtCfg) != ESP_OK) {
    esp_task_wdt_init(&wdtCfg);
  }
  esp_task_wdt_add(nullptr); // Subscribe Core 1 loopTask

  // Launch dedicated native HTTPS sync task on Core 0 (completely decoupled from Core 1)
  xTaskCreatePinnedToCore(
      cloudSyncTask,
      "cloudSync",
      8192,
      nullptr,
      1,
      &cloudTaskHandle,
      0);
  Serial.println("[INIT] Dual-Core v2.5 online (Core 1: PZEM/OLED/Protection, Core 0: ESP-IDF HTTPS)");
}

void loop() {
  esp_task_wdt_reset();
  consumeCloudCommandsOnCore1();

  unsigned long currentMillis = millis();

  // Fault Handling & Strobe Alarm Loop (100% non-blocking, Core 0 handles cloud sync)
  if (isFaultActive) {
    digitalWrite(RELAY_PIN, LOW);
    digitalWrite(LED_LOAD_PIN, LOW);
    if (currentMillis - lastBlink >= 150) {
      lastBlink = currentMillis;
      blinkState = !blinkState;
      digitalWrite(LED_OVERLOAD_PIN, blinkState);
      digitalWrite(BUZZER_PIN, blinkState);
      drawFaultAlertScreen(faultTitle, tripPointText, blinkState);
    }
    publishSnapshotToCloudState(false);
    vTaskDelay(pdMS_TO_TICKS(20));
    return;
  } else {
    digitalWrite(LED_OVERLOAD_PIN, LOW);
    digitalWrite(BUZZER_PIN, LOW);
  }

  // Real-Time Sensor Polling, Protection & OLED Refresh (Every 300ms — never blocked by Wi-Fi)
  if (currentMillis - lastSensorRead >= SENSOR_POLL_MS) {
    while (Serial2.available() > 0) {
      Serial2.read();
    }

    float rawV = pzem->voltage();
    bool frameOk = true;
    if (isnan(rawV)) {
      curV = 0.0f; curI = 0.0f; curP = 0.0f; curE = 0.0f; curF = 0.0f; curPF = 0.0f;
      overVoltStreak = 0;
      overLoadStreak = 0;
    } else {
      float rawI = pzem->current();
      float rawP = pzem->power();
      float rawE = pzem->energy();
      float rawF = pzem->frequency();
      float rawPF = pzem->pf();
      if (isnan(rawI)) rawI = 0.0f;
      if (isnan(rawP)) rawP = 0.0f;
      if (isnan(rawE)) rawE = 0.0f;
      if (isnan(rawF)) rawF = 0.0f;
      if (isnan(rawPF)) rawPF = 0.0f;

      bool withinBounds = (rawV >= 60.0f && rawV <= 320.0f) &&
                          (rawF >= 40.0f && rawF <= 70.0f) &&
                          (rawPF >= 0.0f && rawPF <= 1.05f) &&
                          (rawI >= 0.0f && rawI <= 110.0f) &&
                          (rawP >= 0.0f && rawP <= 25000.0f);
      if (!withinBounds) {
        Serial.printf("[WARN] Discarded invalid PZEM frame (V=%.1f I=%.2f P=%.1f F=%.1f PF=%.2f)\n",
                      rawV, rawI, rawP, rawF, rawPF);
        while (Serial2.available() > 0) {
          Serial2.read();
        }
        frameOk = false;
      } else {
        curV = rawV; curI = rawI; curP = rawP; curE = rawE; curF = rawF; curPF = rawPF;
      }
    }
    lastSensorRead = millis();

    if (!frameOk) {
      vTaskDelay(pdMS_TO_TICKS(20));
      return;
    }

    // Zero-load noise filter
    if (!relayState || curP < IDLE_POWER_THRESHOLD) {
      curI = 0.0f;
      curP = 0.0f;
      curPF = 0.0f;
    }

    digitalWrite(LED_LOAD_PIN, (relayState && curP >= IDLE_POWER_THRESHOLD) ? HIGH : LOW);

    // 60x Energy Integration Acceleration Mode (fast tariff verification)
    if (demoMode && relayState && curP >= IDLE_POWER_THRESHOLD) {
      simulatedEnergy += (curP * (SENSOR_POLL_MS / 1000.0f) * 60.0f) / 3600000.0f;
    }

    float displayEnergy = curE + simulatedEnergy;
    curCost = displayEnergy * UNIT_RATE_BDT;

    // Debounced Over-Voltage or Overload Protection (after 1.2s post-relay warm-up)
    bool warmedUp = (millis() - relayEnabledAt) >= PZEM_WARMUP_MS;
    if (relayState && warmedUp && curV > 0.0f) {
      overVoltStreak = (curV > MAX_VOLTAGE) ? (overVoltStreak + 1) : 0;
      overLoadStreak = (curP > MAX_POWER) ? (overLoadStreak + 1) : 0;
    } else {
      overVoltStreak = 0;
      overLoadStreak = 0;
    }

    if (relayState && (overVoltStreak >= TRIP_DEBOUNCE_COUNT || overLoadStreak >= TRIP_DEBOUNCE_COUNT)) {
      relayState = false;
      isFaultActive = true;
      overVoltStreak = 0;
      overLoadStreak = 0;
      digitalWrite(RELAY_PIN, LOW);
      digitalWrite(LED_LOAD_PIN, LOW);
      digitalWrite(LED_OVERLOAD_PIN, HIGH);
      digitalWrite(BUZZER_PIN, HIGH);

      if (curV > MAX_VOLTAGE) {
        strncpy(faultTitle, "OVERVOLT", sizeof(faultTitle) - 1);
        snprintf(tripPointText, sizeof(tripPointText), "%.1fV (Lim:%.0fV)", curV, MAX_VOLTAGE);
      } else {
        strncpy(faultTitle, "OVERLOAD", sizeof(faultTitle) - 1);
        snprintf(tripPointText, sizeof(tripPointText), "%.1fW (Lim:%.0fW)", curP, MAX_POWER);
      }

      drawFaultAlertScreen(faultTitle, tripPointText, true);
      publishSnapshotToCloudState(true);
      return;
    }

    const char* headerText = (!relayState)
                                 ? "RELAY OFF"
                                 : ((curP < IDLE_POWER_THRESHOLD) ? "NO LOAD" : mlDetectedLoad);
    drawProfessionalUI(curV, curI, curP, displayEnergy, curPF, curCost, relayState, headerText);
    publishSnapshotToCloudState(false);
  }

  vTaskDelay(pdMS_TO_TICKS(15));
}

// ==========================================
// 6. OLED RENDERING HELPERS
// ==========================================
void showBootScreen() {
  display.clearDisplay();
  display.drawRect(0, 0, 128, 64, WHITE);
  display.drawRect(2, 2, 124, 60, WHITE);
  display.setTextSize(1);
  display.setTextColor(WHITE);
  display.setCursor(16, 12);
  display.println("AI SMART ENERGY");
  display.setCursor(22, 24);
  display.println("MONITOR v2.5");
  display.drawLine(10, 36, 118, 36, WHITE);
  display.setCursor(12, 42);
  display.println("WiFi: 192.168.4.1");
  display.display();
  delay(1200);
}

void drawFaultAlertScreen(const char* title, const char* tripVal, bool blink) {
  display.clearDisplay();
  display.drawRect(0, 0, 128, 64, WHITE);
  display.drawRect(2, 2, 124, 60, WHITE);
  if (blink) {
    display.fillRect(4, 4, 120, 12, WHITE);
    display.setTextColor(BLACK);
  } else {
    display.drawRect(4, 4, 120, 12, WHITE);
    display.setTextColor(WHITE);
  }
  display.setTextSize(1);
  display.setCursor(22, 6);
  display.print("! TRIP ALERT !");
  display.setTextColor(WHITE);
  display.setTextSize(2);
  display.setCursor(16, 20);
  display.print(title);
  display.drawLine(6, 38, 122, 38, WHITE);
  display.setTextSize(1);
  display.setCursor(8, 41);
  display.print(tripVal);
  display.setCursor(16, 52);
  display.print("Relay=1 to Reset");
  display.display();
}

void drawProfessionalUI(float v, float i, float p, float e, float pf, float cost, bool state, const char* headerText) {
  display.clearDisplay();
  display.drawRect(0, 0, 128, 64, WHITE);
  display.fillRect(0, 0, 128, 11, WHITE);
  display.setTextColor(BLACK);
  display.setTextSize(1);
  display.setCursor(4, 2);
  display.print(headerText);
  display.setCursor(104, 2);
  display.print(state ? "[ON]" : "OFF");

  display.setTextColor(WHITE);
  display.setTextSize(2);
  display.setCursor(6, 15);
  display.print(p, 1);
  display.setTextSize(1);
  display.print("W");

  display.drawRect(82, 14, 42, 18, WHITE);
  display.setCursor(86, 16);
  display.print("PF:");
  display.setCursor(86, 24);
  display.print(pf, 2);

  display.drawLine(0, 35, 128, 35, WHITE);
  display.drawLine(64, 35, 64, 64, WHITE);

  display.setTextSize(1);
  display.setCursor(5, 39);
  display.print("V: "); display.print(v, 1); display.print("V");
  display.setCursor(5, 51);
  display.print("I: "); display.print(i, 2); display.print("A");
  display.setCursor(68, 39);
  display.print("E: "); display.print(e, 2); display.print("kWh");
  display.setCursor(68, 51);
  display.print("Tk:"); display.print(cost, 1);
  display.display();
}
