# GhostScan USB Serial Protocol (`ghostscan.v1`)

## Transport Specification

- **Interface**: USB UART (Serial)
- **Baud Rate**: `115200`
- **Framing**: `8N1` (8 data bits, no parity, 1 stop bit)
- **Encoding**: UTF-8 JSON Lines (one valid RFC 8259 JSON object per `\n`-terminated line)
- **Flow**: Asynchronous device-to-host telemetry + line-delimited host-to-device control commands

All string fields originating from wireless beacons (e.g., `ssid`) are strictly JSON-escaped (`"`, `\`, control bytes `< 0x20` as `\u00XX`) so arbitrary or malformed SSIDs cannot corrupt line framing.

---

## Outbound Messages (`esp32_wifi` → Host)

Every outbound JSON object contains:
- `schema` (`string`): Always `"ghostscan.v1"`
- `device` (`string`): `"esp32_wifi"`
- `type` (`string`): Message discriminator
- `uptime_ms` (`integer`): Milliseconds since device boot (`millis()`)

### 1. `boot`
Emitted once after serial and passive Wi-Fi initialization.
```json
{"schema":"ghostscan.v1","device":"esp32_wifi","type":"boot","fw_version":"1.0.0","scan_interval_ms":5000,"scanning_enabled":true,"passive":true,"uptime_ms":205}
```

### 2. `wifi_scan_start`
Emitted immediately before starting a passive Wi-Fi scan cycle.
```json
{"schema":"ghostscan.v1","device":"esp32_wifi","type":"wifi_scan_start","scan_id":1,"passive":true,"uptime_ms":210}
```

### 3. `wifi_ap`
Emitted once per discovered access point inside a `[wifi_scan_start, wifi_scan_end]` bracket.
```json
{"schema":"ghostscan.v1","device":"esp32_wifi","type":"wifi_ap","scan_id":1,"ssid":"Airport_Free_WiFi","bssid":"AA:BB:CC:DD:EE:FF","rssi":-62,"channel":6,"auth":"WPA2_PSK","hidden":false,"uptime_ms":2915}
```
Field specifications:
- `scan_id` (`integer`): Monotonic scan sequence number matching `wifi_scan_start` / `wifi_scan_end`.
- `ssid` (`string`): Broadcast SSID, or `""` when hidden.
- `bssid` (`string`): Uppercase colon-separated MAC address (`XX:XX:XX:XX:XX:XX`).
- `rssi` (`integer`): Signal strength in `dBm` (negative integer, typically `-100` to `0`).
- `channel` (`integer`): IEEE 802.11 channel number (e.g., `1`–`14`).
- `auth` (`string`): One of:
  - `"OPEN"`
  - `"WEP"`
  - `"WPA_PSK"`
  - `"WPA2_PSK"`
  - `"WPA_WPA2_PSK"`
  - `"WPA2_ENTERPRISE"`
  - `"WPA3_PSK"`
  - `"WPA2_WPA3_PSK"`
  - `"WAPI_PSK"`
  - `"OWE"` *(ESP-IDF 5.x+)*
  - `"WPA3_ENT_192"` *(ESP-IDF 5.x+)*
  - `"WPA3_EXT_PSK"` *(ESP-IDF 5.x+)*
  - `"WPA3_EXT_PSK_MIXED_MODE"` *(ESP-IDF 5.x+)*
  - `"DPP"` *(ESP-IDF 5.x+)*
  - `"UNKNOWN"`
- `hidden` (`boolean`): `true` when SSID length is `0`, otherwise `false`.

### 4. `wifi_scan_end`
Emitted after all `wifi_ap` records for `scan_id` have been transmitted and scan memory freed.
```json
{"schema":"ghostscan.v1","device":"esp32_wifi","type":"wifi_scan_end","scan_id":1,"ap_count":12,"duration_ms":2708,"uptime_ms":2918}
```

### 5. `status`
Emitted in response to the `STATUS` command.
```json
{"schema":"ghostscan.v1","device":"esp32_wifi","type":"status","fw_version":"1.0.0","scanning_enabled":true,"scan_interval_ms":5000,"scan_seq":1,"last_ap_count":12,"uptime_ms":4200}
```

### 6. `ack`
Emitted in response to control commands (`START`, `STOP`, `SCAN`, `INTERVAL:<ms>`).
```json
{"schema":"ghostscan.v1","device":"esp32_wifi","type":"ack","command":"INTERVAL","ok":true,"scan_interval_ms":10000,"uptime_ms":4300}
```
On invalid/unknown command:
```json
{"schema":"ghostscan.v1","device":"esp32_wifi","type":"ack","command":"FOO","ok":false,"error":"UNKNOWN_COMMAND","uptime_ms":4310}
```

### 7. `pong`
Emitted in response to `PING`.
```json
{"schema":"ghostscan.v1","device":"esp32_wifi","type":"pong","uptime_ms":4400}
```

### 8. `error`
Emitted on scan failure or serial command framing error.
```json
{"schema":"ghostscan.v1","device":"esp32_wifi","type":"error","code":"SCAN_FAILED","detail":-2,"scan_id":2,"uptime_ms":5120}
```
Defined error codes:
- `"SCAN_FAILED"`: `WiFi.scanNetworks(...)` returned `< 0` (`detail` carries the numeric return code).
- `"CMD_TOO_LONG"`: Inbound command exceeded the 63-character line buffer.

---

## Inbound Commands (Host → `esp32_wifi`)

Send plain ASCII lines terminated by `\n` (trailing `\r` is stripped):

| Command | Effect | Response |
|---|---|---|
| `START` | Enables periodic passive scanning and triggers a scan promptly | `ack` (`command: "START"`, `ok: true`) |
| `STOP` | Pauses periodic scanning (manual `SCAN` still works) | `ack` (`command: "STOP"`, `ok: true`) |
| `SCAN` | Requests an immediate one-shot passive scan | `ack` (`command: "SCAN"`, `ok: true`) followed by scan cycle |
| `INTERVAL:<ms>` | Sets scan interval in ms, clamped to `[2000, 60000]` | `ack` (`command: "INTERVAL"`, `ok: true`, `scan_interval_ms`) or `ok: false` (`INVALID_INTERVAL`) |
| `STATUS` | Queries current scanner configuration and counters | `status` |
| `PING` | Link liveness check | `pong` |

---

## ESP32-C6 Passive BLE Extension (`esp32_c6_ble`, Phase 7)

The optional ESP32-C6 module connects over its own independent USB Serial port at `115200` baud with `schema: "ghostscan.v1"` and `device: "esp32_c6_ble"`.

### Privacy Guarantees
- Strictly passive BLE scanning (`setActiveScan(false)`).
- Never transmits BLE MAC addresses, personal device names (`local_name` is always `null`), or raw manufacturer payload bytes.
- Only emits RSSI, advertisement type (`"PASSIVE_ADV"`), advertised service UUIDs (up to 4), and the 2-byte Bluetooth SIG company identifier (`"0xXXXX"` or `null`).

### Outbound BLE Messages
- `boot`, `status`, `ack`, `pong`, `error` (`BLE_SCAN_FAILED`, `BLE_NOT_INITIALIZED`, `CMD_TOO_LONG`): same envelope as `esp32_wifi` with `"device":"esp32_c6_ble"`.
- `ble_scan_start`:
  ```json
  {"schema":"ghostscan.v1","device":"esp32_c6_ble","type":"ble_scan_start","scan_id":1,"passive":true,"uptime_ms":210}
  ```
- `ble_adv`:
  ```json
  {"schema":"ghostscan.v1","device":"esp32_c6_ble","type":"ble_adv","scan_id":1,"rssi":-68,"adv_type":"PASSIVE_ADV","service_uuids":["180A"],"manufacturer_id":"0x004C","local_name":null,"uptime_ms":1500}
  ```
- `ble_scan_end`:
  ```json
  {"schema":"ghostscan.v1","device":"esp32_c6_ble","type":"ble_scan_end","scan_id":1,"adv_count":6,"duration_ms":3005,"uptime_ms":3215}
  ```

### Inbound BLE Commands
Supports `START`, `STOP`, `SCAN`, `INTERVAL:<ms>` (clamped `[3000, 60000]`), `STATUS`, and `PING`.
