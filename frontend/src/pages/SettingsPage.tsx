import React, { useState } from "react";
import {
  Bluetooth,
  Cpu,
  FlaskConical,
  Laptop,
  Plug,
  RefreshCw,
  Terminal,
  Unplug,
  Wifi,
} from "lucide-react";
import type {
  DemoScenarioInfo,
  DeviceConnectionState,
  DeviceRole,
  ModeStatusSnapshot,
  OperatingMode,
  SerialPortInfo,
} from "../types/ghostscan";
import {
  api,
  getConfiguredApiBaseUrl,
  getSessionAdminToken,
  setSessionAdminToken,
} from "../api/client";

interface SettingsPageProps {
  ports: SerialPortInfo[];
  devices: Record<DeviceRole, DeviceConnectionState>;
  mode: "live" | "demo";
  operatingMode: OperatingMode;
  modeStatus: ModeStatusSnapshot | null;
  switchingMode: boolean;
  onSwitchOperatingMode: (mode: OperatingMode) => Promise<void>;
  activeScenario: string | null;
  scenarios: DemoScenarioInfo[];
  onRefreshPorts: () => Promise<void>;
  onRefreshState: () => Promise<void>;
  onEnableDemo: (scenario: DemoScenarioInfo["id"]) => Promise<void>;
  onDisableDemo: () => Promise<void>;
}

export const SettingsPage: React.FC<SettingsPageProps> = ({
  ports,
  devices,
  mode,
  operatingMode,
  modeStatus,
  switchingMode,
  onSwitchOperatingMode,
  activeScenario,
  scenarios,
  onRefreshPorts,
  onRefreshState,
  onEnableDemo,
  onDisableDemo,
}) => {
  const [wifiPort, setWifiPort] = useState(devices.esp32_wifi.port ?? "");
  const [blePort, setBlePort] = useState(devices.esp32_c6_ble.port ?? "");
  const [intervalMs, setIntervalMs] = useState(
    devices.esp32_wifi.scan_interval_ms ?? 5000,
  );
  const [adminToken, setAdminToken] = useState(() => getSessionAdminToken());
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const wifiDev = devices.esp32_wifi;
  const bleDev = devices.esp32_c6_ble;
  const apiUrlHint = getConfiguredApiBaseUrl() || "http://127.0.0.1:8000";

  const handleConnect = async (role: DeviceRole, port: string) => {
    setErrorMessage(null);
    setStatusMessage(null);
    if (!port) {
      setErrorMessage(`Select a COM/serial port for ${role} first.`);
      return;
    }
    try {
      await api.connectSerial(role, port, 115200);
      setStatusMessage(`Connecting ${role} to ${port} @ 115200 baud...`);
      await onRefreshState();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Serial connect failed");
    }
  };

  const handleDisconnect = async (role: DeviceRole) => {
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      await api.disconnectSerial(role);
      setStatusMessage(`Disconnected ${role}.`);
      await onRefreshState();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Serial disconnect failed");
    }
  };

  const handleIntervalUpdate = async () => {
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      const res = await api.setScanInterval(intervalMs);
      if (!res.ok) {
        setErrorMessage(res.detail);
      } else {
        setStatusMessage(res.detail);
      }
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Failed to set interval");
    }
  };

  return (
    <div className="space-y-4">
      {/* Operating Mode Selection & Hardware Diagnostics */}
      <div className="gs-panel p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#263344] pb-2.5">
          <div className="flex items-center gap-2">
            <Laptop className="w-4 h-4 text-[#3985FF]" />
            <h2 className="text-xs font-semibold uppercase tracking-wider text-[#93A4B8]">
              Operating Mode &amp; Adapter Diagnostics
            </h2>
          </div>
          <span className="text-[11px] font-mono text-[#93A4B8]">
            Active Source: <strong className="text-[#E8EEF5]">{modeStatus?.active_source ?? "—"}</strong>
          </span>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          <button
            type="button"
            disabled={switchingMode}
            onClick={() => void onSwitchOperatingMode("laptop_only")}
            className={`text-left gs-surface p-3.5 border transition-colors ${
              operatingMode === "laptop_only"
                ? "border-[#3985FF] bg-[#3985FF]/10"
                : "border-[#263344] hover:border-[#3985FF]/50"
            }`}
          >
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-[#E8EEF5] flex items-center gap-1.5">
                <Laptop className="w-3.5 h-3.5 text-[#3985FF]" />
                Mode A — Laptop-Only Mode
              </span>
              <span className="text-[11px] font-mono uppercase text-[#93A4B8]">
                {operatingMode === "laptop_only" ? "Selected" : "Select"}
              </span>
            </div>
            <p className="mt-1.5 text-xs text-[#93A4B8] leading-relaxed">
              Uses the laptop&apos;s built-in Wi-Fi adapter (Windows WLAN / netsh) and built-in
              Bluetooth adapter (Bleak). No ESP32 hardware required.
            </p>
            <div className="mt-2 grid grid-cols-2 gap-2 text-[11px] font-mono text-[#93A4B8]">
              <div className="flex items-center gap-1">
                <Wifi className="w-3 h-3 text-[#3985FF]" />
                <span>Wi-Fi: {modeStatus?.laptop_wifi.status ?? "unknown"}</span>
              </div>
              <div className="flex items-center gap-1">
                <Bluetooth className="w-3 h-3 text-[#3985FF]" />
                <span>BLE: {modeStatus?.laptop_ble.status ?? "unknown"}</span>
              </div>
            </div>
          </button>

          <button
            type="button"
            disabled={switchingMode}
            onClick={() => void onSwitchOperatingMode("microcontroller")}
            className={`text-left gs-surface p-3.5 border transition-colors ${
              operatingMode === "microcontroller"
                ? "border-[#3985FF] bg-[#3985FF]/10"
                : "border-[#263344] hover:border-[#3985FF]/50"
            }`}
          >
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-[#E8EEF5] flex items-center gap-1.5">
                <Cpu className="w-3.5 h-3.5 text-[#3985FF]" />
                Mode B — Microcontroller Mode
              </span>
              <span className="text-[11px] font-mono uppercase text-[#93A4B8]">
                {operatingMode === "microcontroller" ? "Selected" : "Select"}
              </span>
            </div>
            <p className="mt-1.5 text-xs text-[#93A4B8] leading-relaxed">
              Uses external ESP32 DevKit V1 (Wi-Fi) and ESP32-C6 DevKitM-1 (BLE) connected via
              independent 115200-baud USB serial channels.
            </p>
            <div className="mt-2 grid grid-cols-2 gap-2 text-[11px] font-mono text-[#93A4B8]">
              <span>ESP32 Wi-Fi: {wifiDev.status}</span>
              <span>ESP32-C6 BLE: {bleDev.status}</span>
            </div>
          </button>
        </div>

        {modeStatus && (
          <div className="gs-surface p-3 space-y-1.5 text-[11px] font-mono text-[#93A4B8]">
            <div>
              Deployment: <span className="text-[#E8EEF5] uppercase">{modeStatus.deployment_mode}</span>{" "}
              | Scan Loop: <span className="text-[#E8EEF5]">{modeStatus.scanning_active ? "ACTIVE" : "PAUSED (Press Start Scan manually)"}</span>
              {modeStatus.remote_agent_connected ? " | Remote Hardware Agent: CONNECTED" : ""}
            </div>
            <div>Laptop Wi-Fi Detail: {modeStatus.laptop_wifi.error ?? modeStatus.laptop_wifi.detail ?? "—"}</div>
            <div>Laptop BLE Detail: {modeStatus.laptop_ble.error ?? modeStatus.laptop_ble.detail ?? "—"}</div>
          </div>
        )}
      </div>

      {/* Serial Port Discovery */}
      <div className="gs-panel p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#263344] pb-2.5">
          <div className="flex items-center gap-2">
            <Cpu className="w-4 h-4 text-[#3985FF]" />
            <h2 className="text-xs font-semibold uppercase tracking-wider text-[#93A4B8]">
              USB Serial Hardware Configuration (115200 Baud — Microcontroller Mode)
            </h2>
          </div>
          <button
            type="button"
            className="gs-btn-secondary"
            onClick={() => onRefreshPorts()}
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>Refresh Ports ({ports.length})</span>
          </button>
        </div>

        {ports.length === 0 ? (
          <div className="gs-surface p-3 text-xs text-[#93A4B8]">
            No host USB serial ports detected. Connect an ESP32 DevKit V1 via USB data cable and
            click Refresh Ports.
          </div>
        ) : (
          <div className="gs-surface p-2.5 text-[11px] font-mono text-[#93A4B8] space-y-1">
            {ports.map((p) => (
              <div key={p.device} className="flex flex-wrap justify-between gap-2">
                <span className="text-[#E8EEF5]">{p.device}</span>
                <span>{p.description || "USB Serial"}</span>
                <span>{p.hwid}</span>
              </div>
            ))}
          </div>
        )}

        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {/* ESP32 Wi-Fi */}
          <div className="gs-surface p-3.5 space-y-2.5">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-[#E8EEF5]">
                ESP32 DevKit V1 (Primary Wi-Fi Scanner)
              </span>
              <span className="text-[11px] font-mono uppercase text-[#93A4B8]">
                {wifiDev.status}
              </span>
            </div>

            <div className="flex gap-2">
              <select
                value={wifiPort}
                onChange={(e) => setWifiPort(e.target.value)}
                className="gs-input font-mono text-xs flex-1"
              >
                <option value="">Select COM port...</option>
                {ports.map((p) => (
                  <option key={p.device} value={p.device}>
                    {p.device} — {p.description || "Serial"}
                  </option>
                ))}
              </select>

              {wifiDev.status === "disconnected" ? (
                <button
                  type="button"
                  disabled={operatingMode !== "microcontroller"}
                  title={
                    operatingMode !== "microcontroller"
                      ? "Switch to Microcontroller Mode above to connect serial devices"
                      : undefined
                  }
                  className="gs-btn-primary shrink-0 disabled:opacity-50"
                  onClick={() => handleConnect("esp32_wifi", wifiPort)}
                >
                  <Plug className="w-3.5 h-3.5" />
                  <span>Connect</span>
                </button>
              ) : (
                <button
                  type="button"
                  className="gs-btn-danger shrink-0"
                  onClick={() => handleDisconnect("esp32_wifi")}
                >
                  <Unplug className="w-3.5 h-3.5" />
                  <span>Disconnect</span>
                </button>
              )}
            </div>

            <div className="flex items-center gap-2 pt-1">
              <label className="text-[11px] text-[#93A4B8] shrink-0">Scan Interval (ms):</label>
              <input
                type="number"
                min={2000}
                max={60000}
                step={500}
                value={intervalMs}
                onChange={(e) => setIntervalMs(Number(e.target.value))}
                className="gs-input font-mono text-xs w-28"
              />
              <button
                type="button"
                className="gs-btn-secondary"
                onClick={handleIntervalUpdate}
              >
                Apply
              </button>
            </div>
          </div>

          {/* ESP32-C6 BLE (Optional) */}
          <div className="gs-surface p-3.5 space-y-2.5">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-[#E8EEF5]">
                ESP32-C6 (Optional BLE Observation)
              </span>
              <span className="text-[11px] font-mono uppercase text-[#93A4B8]">
                {bleDev.status}
              </span>
            </div>

            <div className="flex gap-2">
              <select
                value={blePort}
                onChange={(e) => setBlePort(e.target.value)}
                className="gs-input font-mono text-xs flex-1"
              >
                <option value="">Select COM port...</option>
                {ports.map((p) => (
                  <option key={p.device} value={p.device}>
                    {p.device} — {p.description || "Serial"}
                  </option>
                ))}
              </select>

              {bleDev.status === "disconnected" ? (
                <button
                  type="button"
                  disabled={operatingMode !== "microcontroller"}
                  title={
                    operatingMode !== "microcontroller"
                      ? "Switch to Microcontroller Mode above to connect serial devices"
                      : undefined
                  }
                  className="gs-btn-secondary shrink-0 disabled:opacity-50"
                  onClick={() => handleConnect("esp32_c6_ble", blePort)}
                >
                  <Plug className="w-3.5 h-3.5" />
                  <span>Connect</span>
                </button>
              ) : (
                <button
                  type="button"
                  className="gs-btn-danger shrink-0"
                  onClick={() => handleDisconnect("esp32_c6_ble")}
                >
                  <Unplug className="w-3.5 h-3.5" />
                  <span>Disconnect</span>
                </button>
              )}
            </div>

            <div className="text-[11px] text-[#93A4B8]">
              Independent USB serial module; optional and non-blocking for core Wi-Fi &amp; portal
              assessments.
            </div>
          </div>
        </div>

        <div className="gs-surface p-3 flex flex-wrap items-center gap-2">
          <label className="text-[11px] text-[#93A4B8] shrink-0">
            Local Backend Access Token (Session Only):
          </label>
          <input
            type="password"
            value={adminToken}
            onChange={(e) => setAdminToken(e.target.value)}
            placeholder="Optional GHOSTSCAN_ADMIN_TOKEN for remote backend access"
            className="gs-input font-mono text-xs flex-1 min-w-[220px]"
          />
          <button
            type="button"
            className="gs-btn-secondary"
            onClick={() => {
              setSessionAdminToken(adminToken);
              setStatusMessage(
                adminToken.trim()
                  ? "Session backend access token updated."
                  : "Session backend access token cleared.",
              );
            }}
          >
            Apply Token
          </button>
        </div>

        {statusMessage && (
          <div className="text-xs font-mono text-[#22C55E] bg-[#22C55E]/10 border border-[#22C55E]/30 rounded px-3 py-2">
            {statusMessage}
          </div>
        )}
        {errorMessage && (
          <div className="text-xs font-mono text-[#EF4444] bg-[#EF4444]/10 border border-[#EF4444]/30 rounded px-3 py-2">
            {errorMessage}
          </div>
        )}
      </div>

      {/* Local Hardware Agent Bridge (for Cloud Deployment) */}
      <div className="gs-panel p-4 space-y-2.5">
        <div className="flex items-center gap-2 border-b border-[#263344] pb-2">
          <Terminal className="w-4 h-4 text-[#3985FF]" />
          <h2 className="text-xs font-semibold uppercase tracking-wider text-[#93A4B8]">
            Local Hardware Agent CLI (For Cloud Render Deployment)
          </h2>
        </div>
        <p className="text-xs text-[#93A4B8]">
          Set <code className="text-[#E8EEF5] font-mono">GHOSTSCAN_ADMIN_TOKEN</code> in your local
          terminal (never in browser <code className="text-[#E8EEF5] font-mono">VITE_*</code> vars)
          and launch the bridge in your chosen mode:
        </p>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-2 text-[11px] font-mono">
          <div className="gs-surface p-2.5 space-y-1">
            <div className="text-[#E8EEF5]">Laptop-Only Bridge:</div>
            <div className="text-[#93A4B8] break-all">
              python backend/hardware_agent.py --mode laptop_only --api-url {apiUrlHint}
            </div>
          </div>
          <div className="gs-surface p-2.5 space-y-1">
            <div className="text-[#E8EEF5]">Microcontroller Bridge:</div>
            <div className="text-[#93A4B8] break-all">
              python backend/hardware_agent.py --mode microcontroller --wifi-port COM4 --ble-port COM7 --api-url {apiUrlHint}
            </div>
          </div>
        </div>
      </div>

      {/* Controlled Demo Mode Panel */}
      <div className="gs-panel p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#263344] pb-2.5">
          <div className="flex items-center gap-2">
            <FlaskConical className="w-4 h-4 text-[#F59E0B]" />
            <h2 className="text-xs font-semibold uppercase tracking-wider text-[#93A4B8]">
              Controlled Demo Scenarios (Offline Test Data)
            </h2>
          </div>
          {mode === "demo" && (
            <button type="button" className="gs-btn-secondary" onClick={() => onDisableDemo()}>
              Exit Demo Mode (Return to Live)
            </button>
          )}
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          {scenarios.map((sc) => {
            const isActive = mode === "demo" && activeScenario === sc.id;
            return (
              <div
                key={sc.id}
                className={`gs-surface p-3.5 flex flex-col justify-between gap-3 ${
                  isActive ? "border-[#F59E0B]" : ""
                }`}
              >
                <div className="space-y-1.5">
                  <div className="text-xs font-semibold text-[#E8EEF5]">{sc.label}</div>
                  <p className="text-xs text-[#93A4B8] leading-relaxed">{sc.description}</p>
                </div>
                <button
                  type="button"
                  onClick={() => onEnableDemo(sc.id)}
                  className={isActive ? "gs-btn-primary w-full" : "gs-btn-secondary w-full"}
                >
                  {isActive ? "Active Scenario" : "Activate Scenario"}
                </button>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
};
