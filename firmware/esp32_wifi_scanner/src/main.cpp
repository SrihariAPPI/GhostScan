/**
 * @file main.cpp
 * @brief GhostScan ESP32 DevKit V1 Passive Wi-Fi Discovery Firmware.
 *
 * Passively scans nearby 802.11 access points without associating,
 * authenticating, or capturing user traffic, and streams structured
 * JSON Lines (schema: ghostscan.v1) over USB Serial at 115200 baud.
 */

#include <Arduino.h>
#include <WiFi.h>
#include <esp_idf_version.h>
#include <cstdlib>
#include <cstring>

namespace {

constexpr const char* SCHEMA_VERSION = "ghostscan.v1";
constexpr const char* DEVICE_ROLE = "esp32_wifi";
constexpr const char* FW_VERSION = "1.0.0";

constexpr uint32_t SERIAL_BAUD = 115200;
constexpr uint32_t DEFAULT_SCAN_INTERVAL_MS = 5000;
constexpr uint32_t MIN_SCAN_INTERVAL_MS = 2000;
constexpr uint32_t MAX_SCAN_INTERVAL_MS = 60000;
constexpr uint32_t PASSIVE_MAX_MS_PER_CHAN = 300;
constexpr size_t CMD_BUFFER_SIZE = 64;

bool g_scanningEnabled = true;
bool g_manualScanRequested = false;
uint32_t g_scanIntervalMs = DEFAULT_SCAN_INTERVAL_MS;
uint32_t g_lastScanMs = 0;
uint32_t g_scanSeq = 0;
int32_t g_lastApCount = 0;

char g_cmdBuf[CMD_BUFFER_SIZE];
size_t g_cmdLen = 0;
bool g_cmdOverflow = false;

/**
 * @brief Write a string to Serial wrapped in JSON quotes with RFC 8259 escaping.
 */
void writeJsonEscaped(const char* str, size_t len) {
    Serial.write('"');
    if (str != nullptr) {
        for (size_t i = 0; i < len; ++i) {
            const uint8_t ch = static_cast<uint8_t>(str[i]);
            switch (ch) {
                case '"':
                    Serial.print("\\\"");
                    break;
                case '\\':
                    Serial.print("\\\\");
                    break;
                case '\b':
                    Serial.print("\\b");
                    break;
                case '\f':
                    Serial.print("\\f");
                    break;
                case '\n':
                    Serial.print("\\n");
                    break;
                case '\r':
                    Serial.print("\\r");
                    break;
                case '\t':
                    Serial.print("\\t");
                    break;
                default:
                    if (ch < 0x20) {
                        char hexBuf[7];
                        snprintf(hexBuf, sizeof(hexBuf), "\\u%04x", static_cast<unsigned int>(ch));
                        Serial.print(hexBuf);
                    } else {
                        Serial.write(ch);
                    }
                    break;
            }
        }
    }
    Serial.write('"');
}

/**
 * @brief Convert ESP32 wifi_auth_mode_t enum to protocol string.
 */
const char* authModeToString(wifi_auth_mode_t mode) {
    switch (mode) {
        case WIFI_AUTH_OPEN:
            return "OPEN";
        case WIFI_AUTH_WEP:
            return "WEP";
        case WIFI_AUTH_WPA_PSK:
            return "WPA_PSK";
        case WIFI_AUTH_WPA2_PSK:
            return "WPA2_PSK";
        case WIFI_AUTH_WPA_WPA2_PSK:
            return "WPA_WPA2_PSK";
        case WIFI_AUTH_WPA2_ENTERPRISE:
            return "WPA2_ENTERPRISE";
        case WIFI_AUTH_WPA3_PSK:
            return "WPA3_PSK";
        case WIFI_AUTH_WPA2_WPA3_PSK:
            return "WPA2_WPA3_PSK";
        case WIFI_AUTH_WAPI_PSK:
            return "WAPI_PSK";
#if defined(ESP_IDF_VERSION) && ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(5, 0, 0)
        case WIFI_AUTH_OWE:
            return "OWE";
        case WIFI_AUTH_WPA3_ENT_192:
            return "WPA3_ENT_192";
        case WIFI_AUTH_WPA3_EXT_PSK:
            return "WPA3_EXT_PSK";
        case WIFI_AUTH_WPA3_EXT_PSK_MIXED_MODE:
            return "WPA3_EXT_PSK_MIXED_MODE";
        case WIFI_AUTH_DPP:
            return "DPP";
#endif
        default:
            return "UNKNOWN";
    }
}

/**
 * @brief Print common JSON header fields for all outbound messages.
 */
void printJsonPrefix(const char* type) {
    Serial.print("{\"schema\":\"");
    Serial.print(SCHEMA_VERSION);
    Serial.print("\",\"device\":\"");
    Serial.print(DEVICE_ROLE);
    Serial.print("\",\"type\":\"");
    Serial.print(type);
    Serial.print('"');
}

void emitBoot() {
    printJsonPrefix("boot");
    Serial.print(",\"fw_version\":\"");
    Serial.print(FW_VERSION);
    Serial.print("\",\"scan_interval_ms\":");
    Serial.print(g_scanIntervalMs);
    Serial.print(",\"scanning_enabled\":");
    Serial.print(g_scanningEnabled ? "true" : "false");
    Serial.print(",\"passive\":true,\"uptime_ms\":");
    Serial.print(millis());
    Serial.println('}');
}

void emitStatus() {
    printJsonPrefix("status");
    Serial.print(",\"fw_version\":\"");
    Serial.print(FW_VERSION);
    Serial.print("\",\"scanning_enabled\":");
    Serial.print(g_scanningEnabled ? "true" : "false");
    Serial.print(",\"scan_interval_ms\":");
    Serial.print(g_scanIntervalMs);
    Serial.print(",\"scan_seq\":");
    Serial.print(g_scanSeq);
    Serial.print(",\"last_ap_count\":");
    Serial.print(g_lastApCount);
    Serial.print(",\"uptime_ms\":");
    Serial.print(millis());
    Serial.println('}');
}

void emitError(const char* code, int32_t detail, uint32_t scanId) {
    printJsonPrefix("error");
    Serial.print(",\"code\":\"");
    Serial.print(code);
    Serial.print("\",\"detail\":");
    Serial.print(detail);
    if (scanId > 0) {
        Serial.print(",\"scan_id\":");
        Serial.print(scanId);
    }
    Serial.print(",\"uptime_ms\":");
    Serial.print(millis());
    Serial.println('}');
}

void emitAck(const char* command, bool ok, const char* errCode = nullptr, bool includeInterval = false) {
    printJsonPrefix("ack");
    Serial.print(",\"command\":");
    writeJsonEscaped(command, strlen(command));
    Serial.print(",\"ok\":");
    Serial.print(ok ? "true" : "false");
    if (includeInterval) {
        Serial.print(",\"scan_interval_ms\":");
        Serial.print(g_scanIntervalMs);
    }
    if (errCode != nullptr) {
        Serial.print(",\"error\":\"");
        Serial.print(errCode);
        Serial.print('"');
    }
    Serial.print(",\"uptime_ms\":");
    Serial.print(millis());
    Serial.println('}');
}

void emitPong() {
    printJsonPrefix("pong");
    Serial.print(",\"uptime_ms\":");
    Serial.print(millis());
    Serial.println('}');
}

/**
 * @brief Configure Wi-Fi hardware in strict passive station mode (never connects).
 */
void initWifiPassive() {
    WiFi.persistent(false);
    WiFi.setAutoReconnect(false);
    WiFi.mode(WIFI_STA);
    WiFi.disconnect(true, true);
}

/**
 * @brief Execute one passive Wi-Fi scan cycle and emit framed JSON Lines.
 */
void performWifiScan() {
    ++g_scanSeq;
    const uint32_t scanId = g_scanSeq;
    const uint32_t startMs = millis();

    printJsonPrefix("wifi_scan_start");
    Serial.print(",\"scan_id\":");
    Serial.print(scanId);
    Serial.print(",\"passive\":true,\"uptime_ms\":");
    Serial.print(startMs);
    Serial.println('}');

    // Sync passive scan including hidden SSIDs; 300 ms max per channel.
    const int16_t count = WiFi.scanNetworks(false, true, true, PASSIVE_MAX_MS_PER_CHAN);
    if (count < 0) {
        WiFi.scanDelete();
        emitError("SCAN_FAILED", static_cast<int32_t>(count), scanId);
        return;
    }

    for (int16_t i = 0; i < count; ++i) {
        const String ssid = WiFi.SSID(i);
        const bool hidden = (ssid.length() == 0);
        const String bssid = WiFi.BSSIDstr(i);
        const int32_t rssi = WiFi.RSSI(i);
        const int32_t channel = WiFi.channel(i);
        const char* auth = authModeToString(WiFi.encryptionType(i));

        printJsonPrefix("wifi_ap");
        Serial.print(",\"scan_id\":");
        Serial.print(scanId);
        Serial.print(",\"ssid\":");
        writeJsonEscaped(ssid.c_str(), ssid.length());
        Serial.print(",\"bssid\":");
        writeJsonEscaped(bssid.c_str(), bssid.length());
        Serial.print(",\"rssi\":");
        Serial.print(rssi);
        Serial.print(",\"channel\":");
        Serial.print(channel);
        Serial.print(",\"auth\":\"");
        Serial.print(auth);
        Serial.print("\",\"hidden\":");
        Serial.print(hidden ? "true" : "false");
        Serial.print(",\"uptime_ms\":");
        Serial.print(millis());
        Serial.println('}');
    }

    WiFi.scanDelete();

    const uint32_t endMs = millis();
    g_lastApCount = static_cast<int32_t>(count);

    printJsonPrefix("wifi_scan_end");
    Serial.print(",\"scan_id\":");
    Serial.print(scanId);
    Serial.print(",\"ap_count\":");
    Serial.print(count);
    Serial.print(",\"duration_ms\":");
    Serial.print(endMs - startMs);
    Serial.print(",\"uptime_ms\":");
    Serial.print(endMs);
    Serial.println('}');
}

/**
 * @brief Parse and execute a single line-delimited host command.
 */
void handleCommand(const char* cmd) {
    if (cmd[0] == '\0') {
        return;
    }

    if (strcmp(cmd, "START") == 0) {
        g_scanningEnabled = true;
        g_manualScanRequested = true;
        emitAck("START", true);
    } else if (strcmp(cmd, "STOP") == 0) {
        g_scanningEnabled = false;
        emitAck("STOP", true);
    } else if (strcmp(cmd, "SCAN") == 0) {
        g_manualScanRequested = true;
        emitAck("SCAN", true);
    } else if (strncmp(cmd, "INTERVAL:", 9) == 0) {
        const char* valStr = cmd + 9;
        char* endPtr = nullptr;
        const unsigned long parsed = strtoul(valStr, &endPtr, 10);
        if (valStr[0] == '\0' || endPtr == nullptr || *endPtr != '\0') {
            emitAck("INTERVAL", false, "INVALID_INTERVAL", false);
            return;
        }
        uint32_t clamped = static_cast<uint32_t>(parsed);
        if (clamped < MIN_SCAN_INTERVAL_MS) {
            clamped = MIN_SCAN_INTERVAL_MS;
        } else if (clamped > MAX_SCAN_INTERVAL_MS) {
            clamped = MAX_SCAN_INTERVAL_MS;
        }
        g_scanIntervalMs = clamped;
        emitAck("INTERVAL", true, nullptr, true);
    } else if (strcmp(cmd, "STATUS") == 0) {
        emitStatus();
    } else if (strcmp(cmd, "PING") == 0) {
        emitPong();
    } else {
        emitAck(cmd, false, "UNKNOWN_COMMAND", false);
    }
}

/**
 * @brief Non-blocking serial line reader using fixed static buffer.
 */
void pollSerialCommands() {
    while (Serial.available() > 0) {
        const int raw = Serial.read();
        if (raw < 0) {
            break;
        }
        const char ch = static_cast<char>(raw);

        if (ch == '\r') {
            continue;
        }

        if (ch == '\n') {
            if (g_cmdOverflow) {
                g_cmdOverflow = false;
                g_cmdLen = 0;
                emitError("CMD_TOO_LONG", static_cast<int32_t>(CMD_BUFFER_SIZE - 1), 0);
            } else {
                g_cmdBuf[g_cmdLen] = '\0';
                handleCommand(g_cmdBuf);
                g_cmdLen = 0;
            }
            continue;
        }

        if (g_cmdOverflow) {
            continue;
        }

        if (g_cmdLen < (CMD_BUFFER_SIZE - 1)) {
            g_cmdBuf[g_cmdLen++] = ch;
        } else {
            g_cmdOverflow = true;
        }
    }
}

}  // namespace

void setup() {
    Serial.begin(SERIAL_BAUD);
    delay(200);

    initWifiPassive();
    emitBoot();

    if (g_scanningEnabled) {
        g_manualScanRequested = true;
    }
    g_lastScanMs = millis();
}

void loop() {
    pollSerialCommands();

    const uint32_t now = millis();
    const bool intervalElapsed =
        g_scanningEnabled && (static_cast<uint32_t>(now - g_lastScanMs) >= g_scanIntervalMs);

    if (g_manualScanRequested || intervalElapsed) {
        g_manualScanRequested = false;
        performWifiScan();
        g_lastScanMs = millis();
    }
}
