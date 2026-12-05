/**
 * @file main.cpp
 * @brief GhostScan ESP32-C6 Passive BLE Observation Firmware (Optional Module).
 *
 * Passively scans nearby Bluetooth Low Energy advertisements and emits
 * non-identifying advertisement metadata (RSSI, advertisement type,
 * service UUIDs, and 2-byte Bluetooth SIG company ID) as ghostscan.v1
 * JSON Lines over USB Serial at 115200 baud.
 *
 * Privacy guarantee:
 * - Never transmits BLE MAC addresses (no getAddress()).
 * - Never transmits device local names (local_name is always null).
 * - Never transmits raw manufacturer payloads or personal identifiers.
 */

#include <Arduino.h>
#include <BLEAdvertisedDevice.h>
#include <BLEDevice.h>
#include <BLEScan.h>
#include <cstdlib>
#include <cstring>

namespace {

constexpr const char* SCHEMA_VERSION = "ghostscan.v1";
constexpr const char* DEVICE_ROLE = "esp32_c6_ble";
constexpr const char* FW_VERSION = "1.0.0";

constexpr uint32_t SERIAL_BAUD = 115200;
constexpr uint32_t DEFAULT_SCAN_INTERVAL_MS = 8000;
constexpr uint32_t MIN_SCAN_INTERVAL_MS = 3000;
constexpr uint32_t MAX_SCAN_INTERVAL_MS = 60000;
constexpr uint32_t BLE_SCAN_DURATION_SEC = 3;
constexpr size_t MAX_SERVICE_UUIDS = 4;
constexpr size_t CMD_BUFFER_SIZE = 64;

bool g_scanningEnabled = true;
bool g_manualScanRequested = false;
uint32_t g_scanIntervalMs = DEFAULT_SCAN_INTERVAL_MS;
uint32_t g_lastScanMs = 0;
uint32_t g_scanSeq = 0;
int32_t g_lastAdvCount = 0;

BLEScan* g_bleScan = nullptr;

char g_cmdBuf[CMD_BUFFER_SIZE];
size_t g_cmdLen = 0;
bool g_cmdOverflow = false;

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
    Serial.print(g_lastAdvCount);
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

void initBlePassive() {
    BLEDevice::init("");
    g_bleScan = BLEDevice::getScan();
    if (g_bleScan != nullptr) {
        g_bleScan->setActiveScan(false);  // Strictly passive: never send scan requests
        g_bleScan->setInterval(100);
        g_bleScan->setWindow(80);
    }
}

void performBleScan() {
    ++g_scanSeq;
    const uint32_t scanId = g_scanSeq;
    const uint32_t startMs = millis();

    printJsonPrefix("ble_scan_start");
    Serial.print(",\"scan_id\":");
    Serial.print(scanId);
    Serial.print(",\"passive\":true,\"uptime_ms\":");
    Serial.print(startMs);
    Serial.println('}');

    if (g_bleScan == nullptr) {
        emitError("BLE_NOT_INITIALIZED", -1, scanId);
        return;
    }

    BLEScanResults* results = g_bleScan->start(BLE_SCAN_DURATION_SEC, false);
    if (results == nullptr) {
        g_bleScan->clearResults();
        emitError("BLE_SCAN_FAILED", -2, scanId);
        return;
    }

    const int count = results->getCount();
    for (int i = 0; i < count; ++i) {
        BLEAdvertisedDevice dev = results->getDevice(static_cast<uint32_t>(i));
        const int rssi = dev.getRSSI();

        printJsonPrefix("ble_adv");
        Serial.print(",\"scan_id\":");
        Serial.print(scanId);
        Serial.print(",\"rssi\":");
        Serial.print(rssi);
        Serial.print(",\"adv_type\":\"PASSIVE_ADV\"");

        Serial.print(",\"service_uuids\":[");
        if (dev.haveServiceUUID()) {
            const int uuidCount = dev.getServiceUUIDCount();
            const int emitCount =
                uuidCount > static_cast<int>(MAX_SERVICE_UUIDS)
                    ? static_cast<int>(MAX_SERVICE_UUIDS)
                    : uuidCount;
            for (int j = 0; j < emitCount; ++j) {
                if (j > 0) {
                    Serial.write(',');
                }
                const String uuidStr = dev.getServiceUUID(j).toString();
                writeJsonEscaped(uuidStr.c_str(), uuidStr.length());
            }
        }
        Serial.print(']');

        // Extract only the 2-byte Bluetooth SIG Company ID (never raw payload bytes).
        if (dev.haveManufacturerData()) {
            const String mfg = dev.getManufacturerData();
            if (mfg.length() >= 2) {
                const uint16_t companyId =
                    static_cast<uint16_t>(static_cast<uint8_t>(mfg[0])) |
                    (static_cast<uint16_t>(static_cast<uint8_t>(mfg[1])) << 8);
                char mfgHex[7];
                snprintf(mfgHex, sizeof(mfgHex), "0x%04X", static_cast<unsigned int>(companyId));
                Serial.print(",\"manufacturer_id\":\"");
                Serial.print(mfgHex);
                Serial.print('"');
            } else {
                Serial.print(",\"manufacturer_id\":null");
            }
        } else {
            Serial.print(",\"manufacturer_id\":null");
        }

        // Explicitly omit personal device names to prevent identity profiling.
        Serial.print(",\"local_name\":null");
        Serial.print(",\"uptime_ms\":");
        Serial.print(millis());
        Serial.println('}');
    }

    g_bleScan->clearResults();

    const uint32_t endMs = millis();
    g_lastAdvCount = static_cast<int32_t>(count);

    printJsonPrefix("ble_scan_end");
    Serial.print(",\"scan_id\":");
    Serial.print(scanId);
    Serial.print(",\"adv_count\":");
    Serial.print(count);
    Serial.print(",\"duration_ms\":");
    Serial.print(endMs - startMs);
    Serial.print(",\"uptime_ms\":");
    Serial.print(endMs);
    Serial.println('}');
}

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

    initBlePassive();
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
        performBleScan();
        g_lastScanMs = millis();
    }
}
