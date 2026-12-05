# GhostScan — Intelligent Public Wi-Fi Safety & Captive Portal Risk Assessment System

## 1. Project Introduction

GhostScan is a hardware-assisted cybersecurity assessment workstation built for evaluating public Wi-Fi access points and captive login portals before trusting them. It combines passive 802.11 observation from an ESP32 microcontroller with authorized, non-intrusive captive portal analysis and explainable, evidence-based risk reporting.

---

## 2. Problem Statement

Public Wi-Fi users frequently encounter ambiguous or hazardous wireless environments, including:
- Unauthorized or rogue access points broadcasting familiar network names.
- Lookalike SSIDs using homoglyphs, typos, or decoy affixes (`_Free`, `_Guest`).
- Unexpected wireless security downgrades (for example, `OPEN` instead of `WPA2_ENTERPRISE`).
- Fraudulent captive portals requesting account passwords, SMS OTPs, payment cards, or government IDs over unencrypted HTTP or unverified domains.

---

## 3. Proposed Solution

GhostScan avoids unsupported accusations that a network is "malicious" and instead surfaces concrete, explainable evidence:
- **Passive Wireless Discovery**: An ESP32 DevKit V1 scans nearby 2.4 GHz beacons without connecting or capturing private traffic.
- **Trusted Baseline Comparison**: Observations are compared against user-configured trusted network profiles (`expected_bssids`, `expected_auth_modes`, `official_portal_domain`).
- **Hardened Captive Portal Inspection**: Performs read-only `GET` inspection (or offline HTML fixture parsing) with strict SSRF protection, redirect validation, and sensitive form-field categorization—never submitting credentials or capturing cookies.
- **Controlled Demo Mode**: Provides deterministic offline scenarios (`Scenario A`, `Scenario B`, `Scenario C`) when physical hardware is disconnected or when viewing the Vercel-hosted frontend.

---

## 4. System Architecture

Because Vercel serverless functions cannot access USB serial COM ports on a user's laptop, GhostScan cleanly separates the static web UI from the local hardware service:

```text
┌─────────────────────────┐       USB Serial (115200 JSONL)       ┌──────────────────────────────┐
│ ESP32 DevKit V1 (Wi-Fi) ├──────────────────────────────────────►│ Local Python FastAPI Service │
└─────────────────────────┘                                       │  • serial_manager.py         │
┌─────────────────────────┐       USB Serial (Optional)           │  • wifi_analyzer.py          │
│ ESP32-C6 (BLE Optional) ├──────────────────────────────────────►│  • portal_analyzer.py        │
└─────────────────────────┘                                       │  • storage.py (SQLite)       │
                                                                  └──────────────┬───────────────┘
                                                                                 │ REST + WebSocket
                                                                                 │ (GHOSTSCAN_CORS_ORIGINS
                                                                                 │  + X-GhostScan-Token)
                                                                                 ▼
                                                                  ┌──────────────────────────────┐
                                                                  │ React + Vite Frontend        │
                                                                  │  • Local Dev or Vercel SPA   │
                                                                  │  • Built-in Demo Fallback    │
                                                                  └──────────────────────────────┘
```

### Repository Structure

```text
GhostScan/
├── firmware/
│   ├── esp32_wifi_scanner/       # ESP32 DevKit V1 passive Wi-Fi discovery firmware
│   └── esp32_c6_ble_scanner/     # Optional ESP32-C6 passive BLE observation firmware
├── backend/
│   ├── app/                      # FastAPI, serial_manager, analyzers, risk_engine, storage
│   ├── fixtures/                 # Safe offline HTML test fixtures (Scenarios A & C)
│   └── requirements.txt
├── frontend/                     # React + TypeScript + Vite + Tailwind CSS workstation UI
├── docs/
│   └── PROTOCOL.md               # ghostscan.v1 JSON Lines USB Serial protocol specification
├── tests/                        # Pytest suites (unit, serial, SSRF, risk_engine, BLE, API)
├── .env.example
├── .gitignore
├── LICENSE
└── README.md
```

---

## 5. Hardware Requirements

1. **Primary Module — ESP32 DevKit V1 (`ESP32-WROOM-32`)**
   - USB data cable connected to host laptop (`115200` baud UART).
   - Operates strictly in `WIFI_STA` passive scan mode (`never connects`, `no packet sniffing`).
2. **Optional Module — ESP32-C6**
   - Independent USB serial port for passive, non-tracking BLE advertisement metadata.
   - Non-blocking; core Wi-Fi and portal workflows operate without it.

---

## 6. Software Requirements

- **Python**: `3.11+` (tested on Python `3.14.6`) with `fastapi`, `uvicorn[standard]`, `pyserial`, `pydantic`, `beautifulsoup4`, `httpx`, `pytest`.
- **Node.js**: `18+` / `22+` with `npm` for the React + TypeScript + Vite frontend.
- **Firmware Toolchain**: PlatformIO (`espressif32` / `esp32dev`) or Arduino CLI / Arduino IDE (`esp32:esp32` v3.3.10+).

---

## 7. Installation Instructions

```powershell
# 1. Clone repository
git clone https://github.com/SrihariAPPI/GhostScan.git
cd GhostScan

# 2. Install Python backend dependencies
python -m pip install -r backend/requirements.txt

# 3. Install frontend dependencies
cd frontend
npm install
cd ..
```

---

## 8. Local Development Instructions

Start the local Python backend (with optional hardware/admin access token for non-loopback clients):

```powershell
cd backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Start the Vite development server in a second terminal:

```powershell
cd frontend
npm run dev
```

Open `http://127.0.0.1:5173`. Run the full backend test suite anytime from the repo root:

```powershell
python -m pytest -v
```

---

## 9. Firmware Upload Instructions

> **Safety Note**: Never flash a board without confirming the target COM port first.

### Using PlatformIO
```powershell
cd firmware/esp32_wifi_scanner
pio run --target upload
pio device monitor --baud 115200
```

### Using Arduino CLI (`esp32:esp32:esp32` and `esp32:esp32:esp32c6`)
- **ESP32 DevKit V1**: Stage `firmware/esp32_wifi_scanner/src/main.cpp` as `esp32_wifi_scanner.ino`, compile with `--fqbn esp32:esp32:esp32`, and upload to the verified COM port at `115200` baud.
- **ESP32-C6 (Optional BLE)**: Stage `firmware/esp32_c6_ble_scanner/src/main.cpp` as `esp32_c6_ble_scanner.ino`, compile with `--fqbn esp32:esp32:esp32c6`, and upload to its verified COM port at `115200` baud.

---

## 10. API Documentation

- `GET /api/health` — Backend status, operating mode (`live` / `demo`), and device telemetry.
- `GET /api/serial/ports` & `GET /api/serial/status` — Enumerate host serial ports and worker status.
- `POST /api/serial/connect` & `POST /api/serial/disconnect` — Attach/detach `esp32_wifi` or `esp32_c6_ble` *(protected)*.
- `POST /api/wifi/scan/start | stop | refresh | interval` — Control ESP32 scanning *(protected)*.
- `GET /api/wifi/latest` — Latest scan snapshot and `WifiAnalyzer` findings.
- `GET /api/ble/latest` & `POST /api/ble/scan/start | stop | refresh` — Optional ESP32-C6 passive BLE summary & controls *(mutations protected)*.
- `GET /api/portal/fixtures` & `POST /api/portal/analyze` — Inspect authorized URLs or safe offline HTML fixtures.
- `POST /api/assessment/run` — Generate 3-section (`NETWORK`, `PORTAL`, `OVERALL`) report via `RiskEngine` and persist to SQLite.
- `GET/POST/PUT/DELETE /api/trusted-profiles` — Manage trusted network baselines *(mutations protected)*.
- `GET /api/history/scans` & `GET /api/history/assessments` — Query stored SQLite history.
- `GET /api/demo/scenarios`, `POST /api/demo/enable`, `POST /api/demo/disable` — Toggle controlled test scenarios.
- `WS /ws/live` — Live state synchronization and scan update stream.

**Remote Hardware Protection**: Hardware control and profile mutation endpoints allow loopback clients by default (`127.0.0.1`, `::1`). When `GHOSTSCAN_ADMIN_TOKEN` is set, clients must supply `X-GhostScan-Token: <token>` or `Authorization: Bearer <token>`.

---

## 11. Deployment Instructions

### Frontend (Vercel)
1. Import `https://github.com/SrihariAPPI/GhostScan` into Vercel (or deploy via `vercel --prod` from `frontend/`).
2. Configure:
   - **Root Directory**: `frontend`
   - **Framework Preset**: `Vite`
   - **Build Command**: `npm run build`
   - **Output Directory**: `dist`
3. Optional public environment variables:
   - `VITE_API_BASE_URL` — Leave empty for standalone Demo Mode on Vercel, or set to a reachable local/tunneled GhostScan backend URL.
   - `VITE_WS_BASE_URL` — Optional explicit WebSocket base URL (`wss://...`).
   - **Never** place secrets or `GHOSTSCAN_ADMIN_TOKEN` in `VITE_*` variables.

### Local Hardware Backend
Keep the Python FastAPI service running locally on the workstation with the ESP32 boards attached over USB. If connecting a Vercel frontend to your local backend, set `GHOSTSCAN_CORS_ORIGINS=https://<your-vercel-domain>` and `GHOSTSCAN_ADMIN_TOKEN=<strong-random-token>`, then enter the token in **Settings → Local Backend Access Token (Session Only)**.

---

## 12. Known Limitations

- **No Serverless USB Access**: Vercel cannot access local laptop USB serial ports; hardware discovery requires running `backend/app/main.py` locally.
- **Hardware Verification Pending**: Both ESP32 DevKit V1 (`esp32:esp32:esp32`) and ESP32-C6 (`esp32:esp32:esp32c6`) firmwares compile cleanly, but live serial capture has not yet been tested against physical hardware.
- **Static Portal Inspection**: `portal_analyzer.py` inspects static HTML responses via `GET` only and does not execute client-side JavaScript or validate full TLS certificate chains.
