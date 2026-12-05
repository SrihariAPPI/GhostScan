import React, { useState } from "react";
import {
  Activity,
  AlertTriangle,
  FlaskConical,
  Globe,
  History,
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
  DemoScenarioInfo,
  DeviceConnectionState,
  DeviceRole,
  NavPage,
} from "../types/ghostscan";

interface LayoutProps {
  activePage: NavPage;
  onNavigate: (page: NavPage) => void;
  mode: "live" | "demo";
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

export const Layout: React.FC<LayoutProps> = ({
  activePage,
  onNavigate,
  mode,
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

  const activeTitle = NAV_ITEMS.find((i) => i.id === activePage)?.label ?? "Overview";

  const scanStatusLabel =
    mode === "demo"
      ? "Controlled Demo"
      : wifiDev.status === "connected"
        ? wifiDev.scanning_enabled === false
          ? "Scanner Paused"
          : "Passive Scanning"
        : "Idle (No Hardware)";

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
        <header className="h-[52px] bg-[#101722] border-b border-[#263344] px-4 flex items-center justify-between gap-3">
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
          </div>

          <div className="flex items-center gap-2 flex-wrap justify-end">
            {/* ESP32 Wi-Fi status */}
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
                {wifiDev.status === "connected" && wifiDev.port ? wifiDev.port : wifiDev.status}
              </span>
            </div>

            {/* Optional ESP32-C6 BLE status */}
            {bleDev.status !== "disconnected" && (
              <div className="hidden md:flex items-center gap-1.5 px-2.5 py-1 rounded bg-[#090D14] border border-[#263344] text-[11px] font-mono">
                <span className="w-1.5 h-1.5 rounded-full bg-[#3985FF]" />
                <span className="text-[#93A4B8]">C6-BLE:</span>
                <span className="text-[#E8EEF5]">{bleDev.port ?? bleDev.status}</span>
              </div>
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
