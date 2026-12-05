import React, { useState } from "react";
import {
  Activity,
  AlertTriangle,
  Bluetooth,
  Cpu,
  FlaskConical,
  Globe,
  History,
  Laptop,
  LayoutDashboard,
  Menu,
  Radio,
  Settings,
  ShieldCheck,
  ShieldAlert,
  Wifi,
  X,
} from "lucide-react";
import type {
  AdapterStatus,
  DemoScenarioInfo,
  DeviceConnectionState,
  DeviceRole,
  ModeStatusSnapshot,
  NavPage,
  OperatingMode,
} from "../types/ghostscan";

interface LayoutProps {
  activePage: NavPage;
  onNavigate: (page: NavPage) => void;
  mode: "live" | "demo";
  operatingMode: OperatingMode;
  modeStatus: ModeStatusSnapshot | null;
  switchingMode: boolean;
  onSwitchOperatingMode: (mode: OperatingMode) => void;
  activeScenario: string | null;
  scenarios: DemoScenarioInfo[];
  onEnableDemo: (scenario: DemoScenarioInfo["id"]) => void;
  onDisableDemo: () => void;
  backendOnline: boolean;
  wsConnected: boolean;
  devices: Record<DeviceRole, DeviceConnectionState>;
  children: React.ReactNode;
}

const NAV_ITEMS: { id: NavPage; label: string; icon: React.ComponentType<{ className?: string }> }[] =
  [
    { id: "overview", label: "Overview", icon: LayoutDashboard },
    { id: "scanner", label: "Wi-Fi Scanner", icon: Wifi },
    { id: "portal", label: "Portal Analyzer", icon: Globe },
    { id: "assessment", label: "Security Assessment", icon: ShieldAlert },
    { id: "trusted", label: "Trusted Profiles", icon: ShieldCheck },
    { id: "history", label: "History", icon: History },
    { id: "settings", label: "Settings", icon: Settings },
  ];

function adapterDotClass(status: AdapterStatus | undefined): string {
  if (!status) return "bg-[#93A4B8]";
  if (status.status === "scanning" || status.status === "available") return "bg-[#22C55E]";
  if (status.status === "permission_denied" || status.status === "error") return "bg-[#EF4444]";
  if (status.status === "unavailable" || status.status === "unsupported") return "bg-[#F59E0B]";
  return "bg-[#93A4B8]";
}

export const Layout: React.FC<LayoutProps> = ({
  activePage,
  onNavigate,
  mode,
  operatingMode,
  modeStatus,
  switchingMode,
  onSwitchOperatingMode,
  activeScenario,
  scenarios,
  onEnableDemo,
  onDisableDemo,
  backendOnline,
  wsConnected,
  devices,
  children,
}) => {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const wifiDev = devices.esp32_wifi;
  const bleDev = devices.esp32_c6_ble;
  const laptopWifi = modeStatus?.laptop_wifi;
  const laptopBle = modeStatus?.laptop_ble;

  const activeTitle = NAV_ITEMS.find((i) => i.id === activePage)?.label ?? "Overview";

  const scanStatusLabel =
    mode === "demo"
      ? "Controlled Demo"
      : modeStatus?.scanning_active
        ? "Passive Scanning"
        : operatingMode === "laptop_only"
          ? laptopWifi?.available || laptopBle?.available
            ? "Ready (Press Start Scan)"
            : "Adapters Unavailable"
          : wifiDev.status === "connected" || bleDev.status === "connected"
            ? wifiDev.scanning_enabled === false
              ? "Scanner Paused"
              : "ESP32 Connected"
            : "Idle (No ESP32)";

  return (
    <div className="min-h-screen bg-[#090D14] text-[#E8EEF5] flex">
      {/* Mobile Sidebar Backdrop */}
      {mobileMenuOpen && (
        <div
          className="fixed inset-0 bg-black/60 z-30 lg:hidden"
          onClick={() => setMobileMenuOpen(false)}
        />
      )}

      {/* Left Sidebar */}
      <aside
        className={`fixed lg:static inset-y-0 left-0 z-40 w-56 bg-[#101722] border-r border-[#263344] flex flex-col transition-transform duration-150 ${
          mobileMenuOpen ? "translate-x-0" : "-translate-x-full lg:translate-x-0"
        }`}
      >
        <div className="h-[52px] px-4 border-b border-[#263344] flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="w-7 h-7 rounded bg-[#3985FF]/15 border border-[#3985FF]/40 flex items-center justify-center">
              <Radio className="w-4 h-4 text-[#3985FF]" />
            </div>
            <div>
              <div className="text-sm font-semibold tracking-wide text-[#E8EEF5]">GHOSTSCAN</div>
              <div className="text-[10px] font-mono text-[#93A4B8] uppercase tracking-wider">
                RF &amp; Portal Lab
              </div>
            </div>
          </div>
          <button
            type="button"
            className="lg:hidden text-[#93A4B8] hover:text-[#E8EEF5]"
            onClick={() => setMobileMenuOpen(false)}
            aria-label="Close navigation"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <nav className="flex-1 p-2.5 space-y-1">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const isActive = activePage === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => {
                  onNavigate(item.id);
                  setMobileMenuOpen(false);
                }}
                className={`w-full flex items-center gap-2.5 px-3 py-2 rounded text-xs font-medium transition-colors ${
                  isActive
                    ? "bg-[#3985FF]/15 text-[#E8EEF5] border border-[#3985FF]/40"
                    : "text-[#93A4B8] hover:text-[#E8EEF5] hover:bg-[#141E2B] border border-transparent"
                }`}
              >
                <Icon className={`w-4 h-4 ${isActive ? "text-[#3985FF]" : "text-[#93A4B8]"}`} />
                <span>{item.label}</span>
              </button>
            );
          })}
        </nav>

        <div className="p-3 border-t border-[#263344] space-y-2 text-[11px]">
          <div className="flex items-center justify-between text-[#93A4B8]">
            <span>Operating Mode</span>
            <span
              className={`font-mono font-semibold uppercase ${
                mode === "demo" ? "text-[#F59E0B]" : "text-[#22C55E]"
              }`}
            >
              {mode}
            </span>
          </div>
          <div className="text-[10px] font-mono text-[#93A4B8]/80 leading-relaxed">
            Passive assessment only. Never connects or captures user credentials.
          </div>
        </div>
      </aside>

      {/* Main Column */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Top Header */}
        <header className="min-h-[52px] bg-[#101722] border-b border-[#263344] px-4 py-1.5 flex items-center justify-between gap-3 flex-wrap">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              className="lg:hidden text-[#93A4B8] hover:text-[#E8EEF5]"
              onClick={() => setMobileMenuOpen(true)}
              aria-label="Open navigation"
            >
              <Menu className="w-5 h-5" />
            </button>
            <h1 className="text-sm font-semibold text-[#E8EEF5] truncate">{activeTitle}</h1>

            {/* Operating Mode Switcher */}
            <div
              className="inline-flex items-center rounded bg-[#090D14] border border-[#263344] p-0.5"
              role="group"
              aria-label="Operating Mode Switcher"
            >
              <button
                type="button"
                disabled={switchingMode}
                onClick={() => onSwitchOperatingMode("laptop_only")}
                className={`flex items-center gap-1.5 px-2.5 py-1 rounded text-[11px] font-mono font-semibold transition-colors ${
                  operatingMode === "laptop_only"
                    ? "bg-[#3985FF] text-white"
                    : "text-[#93A4B8] hover:text-[#E8EEF5]"
                }`}
                title="Use built-in Laptop Wi-Fi & Bluetooth adapters (no ESP32 required)"
              >
                <Laptop className="w-3 h-3" />
                <span>LAPTOP ONLY</span>
              </button>
              <button
                type="button"
                disabled={switchingMode}
                onClick={() => onSwitchOperatingMode("microcontroller")}
                className={`flex items-center gap-1.5 px-2.5 py-1 rounded text-[11px] font-mono font-semibold transition-colors ${
                  operatingMode === "microcontroller"
                    ? "bg-[#3985FF] text-white"
                    : "text-[#93A4B8] hover:text-[#E8EEF5]"
                }`}
                title="Use external ESP32 DevKit V1 (Wi-Fi) and ESP32-C6 (BLE) over USB serial"
              >
                <Cpu className="w-3 h-3" />
                <span>MICROCONTROLLER</span>
              </button>
            </div>
          </div>

          <div className="flex items-center gap-2 flex-wrap justify-end">
            {/* Active Mode Adapter / Device Status Pills */}
            {operatingMode === "laptop_only" ? (
              <>
                <div
                  className="hidden sm:flex items-center gap-1.5 px-2.5 py-1 rounded bg-[#090D14] border border-[#263344] text-[11px] font-mono"
                  title={laptopWifi?.detail ?? undefined}
                >
                  <span className={`w-1.5 h-1.5 rounded-full ${adapterDotClass(laptopWifi)}`} />
                  <Wifi className="w-3 h-3 text-[#93A4B8]" />
                  <span className="text-[#93A4B8]">Wi-Fi:</span>
                  <span className="text-[#E8EEF5]">{laptopWifi?.status ?? "checking"}</span>
                </div>
                <div
                  className="hidden md:flex items-center gap-1.5 px-2.5 py-1 rounded bg-[#090D14] border border-[#263344] text-[11px] font-mono"
                  title={laptopBle?.detail ?? undefined}
                >
                  <span className={`w-1.5 h-1.5 rounded-full ${adapterDotClass(laptopBle)}`} />
                  <Bluetooth className="w-3 h-3 text-[#93A4B8]" />
                  <span className="text-[#93A4B8]">BLE:</span>
                  <span className="text-[#E8EEF5]">{laptopBle?.status ?? "checking"}</span>
                </div>
              </>
            ) : (
              <>
                <div className="hidden sm:flex items-center gap-1.5 px-2.5 py-1 rounded bg-[#090D14] border border-[#263344] text-[11px] font-mono">
                  <span
                    className={`w-1.5 h-1.5 rounded-full ${
                      wifiDev.status === "connected"
                        ? "bg-[#22C55E]"
                        : wifiDev.status === "reconnecting"
                          ? "bg-[#F59E0B]"
                          : "bg-[#93A4B8]"
                    }`}
                  />
                  <span className="text-[#93A4B8]">ESP32:</span>
                  <span className="text-[#E8EEF5]">
                    {wifiDev.status === "connected" && wifiDev.port
                      ? wifiDev.port
                      : wifiDev.status}
                  </span>
                </div>

                <div className="hidden md:flex items-center gap-1.5 px-2.5 py-1 rounded bg-[#090D14] border border-[#263344] text-[11px] font-mono">
                  <span
                    className={`w-1.5 h-1.5 rounded-full ${
                      bleDev.status === "connected"
                        ? "bg-[#3985FF]"
                        : bleDev.status === "reconnecting"
                          ? "bg-[#F59E0B]"
                          : "bg-[#93A4B8]"
                    }`}
                  />
                  <span className="text-[#93A4B8]">C6-BLE:</span>
                  <span className="text-[#E8EEF5]">{bleDev.port ?? bleDev.status}</span>
                </div>
              </>
            )}

            {/* Backend & WebSocket status */}
            <div className="flex items-center gap-1.5 px-2.5 py-1 rounded bg-[#090D14] border border-[#263344] text-[11px] font-mono">
              <Activity
                className={`w-3 h-3 ${backendOnline ? "text-[#22C55E]" : "text-[#EF4444]"}`}
              />
              <span className="text-[#93A4B8]">API:</span>
              <span className="text-[#E8EEF5]">{backendOnline ? "Online" : "Offline"}</span>
              <span className="text-[#263344]">|</span>
              <span className={wsConnected ? "text-[#22C55E]" : "text-[#93A4B8]"}>
                {wsConnected ? "WS" : "Poll"}
              </span>
            </div>

            {/* Scan Status */}
            <div className="hidden md:flex items-center gap-1.5 px-2.5 py-1 rounded bg-[#090D14] border border-[#263344] text-[11px] font-mono text-[#93A4B8]">
              <span>{scanStatusLabel}</span>
            </div>

            {/* Demo toggle */}
            {mode === "live" ? (
              <button
                type="button"
                className="gs-btn-secondary"
                onClick={() => onEnableDemo("lookalike_wifi")}
                title="Load controlled demo scenarios when hardware is unavailable"
              >
                <FlaskConical className="w-3.5 h-3.5 text-[#F59E0B]" />
                <span>Demo Mode</span>
              </button>
            ) : (
              <button type="button" className="gs-btn-secondary" onClick={onDisableDemo}>
                <X className="w-3.5 h-3.5 text-[#F59E0B]" />
                <span>Exit Demo</span>
              </button>
            )}
          </div>
        </header>

        {/* Cloud Deployment Local Agent Notice */}
        {mode === "live" &&
          modeStatus?.deployment_mode === "cloud" &&
          !modeStatus.remote_agent_connected && (
            <div className="bg-[#141E2B] border-b border-[#263344] border-l-4 border-l-[#3985FF] px-4 py-2 flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="text-[#93A4B8]">
                <span className="font-semibold text-[#E8EEF5]">Cloud API Mode:</span>{" "}
                Browser/cloud servers cannot read local Wi-Fi, Bluetooth, or COM ports directly. Run{" "}
                <code className="text-[#E8EEF5] font-mono">
                  python backend/hardware_agent.py --mode {operatingMode}
                </code>{" "}
                on your laptop (or enable Demo Mode).
              </div>
              <button
                type="button"
                className="text-[#3985FF] hover:underline font-mono text-[11px]"
                onClick={() => onNavigate("settings")}
              >
                Agent Setup →
              </button>
            </div>
          )}

        {/* Explicit Demo Mode Banner */}
        {mode === "demo" && (
          <div className="bg-[#141E2B] border-b border-[#263344] border-l-4 border-l-[#F59E0B] px-4 py-2 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs">
              <AlertTriangle className="w-4 h-4 text-[#F59E0B] shrink-0" />
              <span className="font-semibold text-[#F59E0B]">CONTROLLED DEMO MODE ACTIVE</span>
              <span className="text-[#93A4B8]">
                — Displaying deterministic test data (not live ESP32 hardware telemetry).
              </span>
            </div>
            <div className="flex items-center gap-1.5 flex-wrap">
              {scenarios.map((s) => {
                const selected = activeScenario === s.id;
                return (
                  <button
                    key={s.id}
                    type="button"
                    onClick={() => onEnableDemo(s.id)}
                    className={`px-2 py-1 text-[11px] font-mono rounded border transition-colors ${
                      selected
                        ? "bg-[#F59E0B]/20 border-[#F59E0B] text-[#F59E0B]"
                        : "bg-[#101722] border-[#263344] text-[#93A4B8] hover:text-[#E8EEF5]"
                    }`}
                  >
                    {s.id === "trusted"
                      ? "Scenario A"
                      : s.id === "lookalike_wifi"
                        ? "Scenario B"
                        : "Scenario C"}
                  </button>
                );
              })}
            </div>
          </div>
        )}

        {/* Main Content */}
        <main className="flex-1 p-4 md:p-5 overflow-y-auto">{children}</main>
      </div>
    </div>
  );
};
