import React from "react";
import {
  AlertCircle,
  ArrowRight,
  Bluetooth,
  Cpu,
  FlaskConical,
  Laptop,
  Radio,
  ShieldAlert,
  Wifi,
} from "lucide-react";
import type {
  CombinedAssessmentReport,
  DeviceConnectionState,
  DeviceRole,
  ModeStatusSnapshot,
  NavPage,
  NormalizedObservation,
  OperatingMode,
  PortalAssessment,
  WifiNetworkAssessment,
  WifiScanAnalysis,
  WifiScanSnapshot,
} from "../types/ghostscan";
import { ChannelChart } from "../components/ChannelChart";
import { RiskBadge } from "../components/RiskBadge";

interface OverviewPageProps {
  mode: "live" | "demo";
  operatingMode: OperatingMode;
  modeStatus: ModeStatusSnapshot | null;
  devices: Record<DeviceRole, DeviceConnectionState>;
  snapshot: WifiScanSnapshot | null;
  analysis: WifiScanAnalysis | null;
  bleObservations: NormalizedObservation[];
  latestPortal: PortalAssessment | null;
  latestReport: CombinedAssessmentReport | null;
  onNavigate: (page: NavPage) => void;
  onAssessNetwork: (assessment: WifiNetworkAssessment) => void;
  onEnableDemo: (scenario: "trusted" | "lookalike_wifi" | "suspicious_portal") => void;
}

function formatTs(iso: string | null | undefined): string {
  if (!iso) return "Never";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleTimeString();
}

export const OverviewPage: React.FC<OverviewPageProps> = ({
  mode,
  operatingMode,
  modeStatus,
  devices,
  snapshot,
  analysis,
  bleObservations,
  latestPortal,
  latestReport,
  onNavigate,
  onAssessNetwork,
  onEnableDemo,
}) => {
  const wifiDev = devices.esp32_wifi;
  const bleDev = devices.esp32_c6_ble;
  const laptopWifi = modeStatus?.laptop_wifi;
  const laptopBle = modeStatus?.laptop_ble;

  const warningCount = analysis
    ? analysis.risk_counts.MEDIUM + analysis.risk_counts.HIGH
    : 0;

  const warningAssessments =
    analysis?.assessments.filter(
      (a) => a.risk_level === "HIGH" || a.risk_level === "MEDIUM",
    ) ?? [];

  const showEmptyLiveBanner =
    !snapshot &&
    mode === "live" &&
    (operatingMode === "microcontroller"
      ? wifiDev.status === "disconnected"
      : !modeStatus?.scanning_active);

  return (
    <div className="space-y-4">
      {/* KPI Strip */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3">
        <div className="gs-panel p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-[#93A4B8]">
            Observed Networks / BLE
          </div>
          <div className="mt-1.5 flex items-baseline justify-between">
            <span className="text-2xl font-semibold font-mono text-[#E8EEF5]">
              {snapshot ? snapshot.ap_count : 0}
              <span className="text-xs font-normal text-[#93A4B8] ml-1.5">
                Wi-Fi / {bleObservations.length} BLE
              </span>
            </span>
            <span className="text-[11px] font-mono text-[#93A4B8]">
              {snapshot ? `Scan #${snapshot.scan_id}` : "No scan data"}
            </span>
          </div>
        </div>

        <div className="gs-panel p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-[#93A4B8]">
            Warning Indicators
          </div>
          <div className="mt-1.5 flex items-baseline justify-between">
            <span
              className={`text-2xl font-semibold font-mono ${
                warningCount > 0 ? "text-[#F59E0B]" : "text-[#E8EEF5]"
              }`}
            >
              {warningCount}
            </span>
            <span className="text-[11px] font-mono text-[#93A4B8]">
              {analysis
                ? `${analysis.risk_counts.HIGH} High / ${analysis.risk_counts.MEDIUM} Med`
                : "Awaiting observations"}
            </span>
          </div>
        </div>

        <div className="gs-panel p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-[#93A4B8]">
            Active Operating Mode
          </div>
          <div className="mt-1.5 flex items-baseline justify-between gap-2">
            <span className="text-sm font-semibold font-mono text-[#E8EEF5] uppercase flex items-center gap-1.5">
              {operatingMode === "laptop_only" ? (
                <Laptop className="w-3.5 h-3.5 text-[#3985FF]" />
              ) : (
                <Cpu className="w-3.5 h-3.5 text-[#3985FF]" />
              )}
              {operatingMode === "laptop_only" ? "Laptop-Only" : "Microcontroller"}
            </span>
            <span className="text-[11px] font-mono text-[#93A4B8] truncate">
              {modeStatus?.scanning_active ? "Scanning Active" : "Standby"}
            </span>
          </div>
          <div className="mt-1 text-[11px] font-mono text-[#93A4B8] truncate">
            {modeStatus?.active_source ?? "Local Hardware"}
          </div>
        </div>

        <div className="gs-panel p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-[#93A4B8]">
            Last Successful Scan
          </div>
          <div className="mt-1.5 flex items-baseline justify-between">
            <span className="text-sm font-semibold font-mono text-[#E8EEF5]">
              {formatTs(snapshot?.completed_at ?? modeStatus?.last_successful_scan_at)}
            </span>
            <span className="text-[11px] font-mono text-[#93A4B8]">
              {snapshot ? `${snapshot.duration_ms} ms (${snapshot.source})` : "—"}
            </span>
          </div>
        </div>
      </div>

      {/* Empty / Standby State */}
      {showEmptyLiveBanner && (
        <div className="gs-panel p-5 flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div className="space-y-1">
            <div className="flex items-center gap-2 text-sm font-semibold text-[#E8EEF5]">
              <Radio className="w-4 h-4 text-[#3985FF]" />
              <span>
                {operatingMode === "laptop_only"
                  ? "Laptop-Only Mode Initialized (Awaiting Start Scan)"
                  : "No ESP32 Wi-Fi Scanner Connected"}
              </span>
            </div>
            <p className="text-xs text-[#93A4B8] max-w-2xl leading-relaxed">
              {operatingMode === "laptop_only"
                ? "GhostScan never fabricates wireless networks and does not auto-start scanning on mode switches. Open Wi-Fi & BLE Scanner to start passive scanning with your laptop adapters, or load a controlled Demo Scenario."
                : "GhostScan never fabricates live wireless networks. Connect your ESP32 DevKit V1 / ESP32-C6 via USB Serial in Settings, switch to Laptop-Only Mode in the top bar, or activate a controlled Demo Scenario."}
            </p>
          </div>
          <div className="flex items-center gap-2 shrink-0 flex-wrap">
            {operatingMode === "laptop_only" ? (
              <button
                type="button"
                className="gs-btn-primary"
                onClick={() => onNavigate("scanner")}
              >
                <span>Open Wi-Fi &amp; BLE Scanner</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </button>
            ) : (
              <button
                type="button"
                className="gs-btn-primary"
                onClick={() => onNavigate("settings")}
              >
                <span>Configure Serial Port</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </button>
            )}
            <button
              type="button"
              className="gs-btn-secondary"
              onClick={() => onEnableDemo("lookalike_wifi")}
            >
              <FlaskConical className="w-3.5 h-3.5 text-[#F59E0B]" />
              <span>Load Demo Scenario B</span>
            </button>
          </div>
        </div>
      )}

      {/* Main Split Grid */}
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-4">
        {/* Left 2 Columns: Recent Alerts + Channel Distribution */}
        <div className="xl:col-span-2 space-y-4">
          <div className="gs-panel p-4">
            <div className="flex items-center justify-between mb-3">
              <div className="flex items-center gap-2">
                <AlertCircle className="w-4 h-4 text-[#F59E0B]" />
                <h2 className="text-xs font-semibold uppercase tracking-wider text-[#93A4B8]">
                  Recent Wireless Warning Indicators
                </h2>
              </div>
              <button
                type="button"
                className="text-xs text-[#3985FF] hover:underline"
                onClick={() => onNavigate("scanner")}
              >
                Open Wi-Fi Scanner
              </button>
            </div>

            {warningAssessments.length === 0 ? (
              <div className="gs-surface p-4 text-xs text-[#93A4B8]">
                {snapshot
                  ? "No warning indicators were triggered in the latest wireless scan."
                  : "Waiting for scan observations before wireless indicators can be computed."}
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse text-xs">
                  <thead>
                    <tr className="border-b border-[#263344] text-[11px] font-mono uppercase text-[#93A4B8]">
                      <th className="py-2 pr-3">SSID</th>
                      <th className="py-2 pr-3">BSSID</th>
                      <th className="py-2 pr-3">Auth</th>
                      <th className="py-2 pr-3">Risk</th>
                      <th className="py-2 pr-3">Primary Reason</th>
                      <th className="py-2 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#263344]/60">
                    {warningAssessments.map((item) => (
                      <tr key={item.observation.bssid} className="hover:bg-[#101722]">
                        <td className="py-2 pr-3 font-medium text-[#E8EEF5]">
                          {item.observation.hidden ? "<Hidden SSID>" : item.observation.ssid}
                        </td>
                        <td className="py-2 pr-3 font-mono text-[#93A4B8]">
                          {item.observation.bssid}
                        </td>
                        <td className="py-2 pr-3 font-mono text-[#93A4B8]">
                          {item.observation.auth}
                        </td>
                        <td className="py-2 pr-3">
                          <RiskBadge level={item.risk_level} />
                        </td>
                        <td className="py-2 pr-3 text-[#93A4B8] max-w-xs truncate">
                          {item.summary}
                        </td>
                        <td className="py-2 text-right">
                          <button
                            type="button"
                            className="text-xs text-[#3985FF] hover:underline"
                            onClick={() => onAssessNetwork(item)}
                          >
                            Assess
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {snapshot && snapshot.networks.length > 0 && (
            <ChannelChart networks={snapshot.networks} />
          )}
        </div>

        {/* Right Column: Active Assessment + Device Telemetry */}
        <div className="space-y-4">
          <div className="gs-panel p-4 space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <ShieldAlert className="w-4 h-4 text-[#3985FF]" />
                <h2 className="text-xs font-semibold uppercase tracking-wider text-[#93A4B8]">
                  Active Assessment
                </h2>
              </div>
              <button
                type="button"
                className="text-xs text-[#3985FF] hover:underline"
                onClick={() => onNavigate("assessment")}
              >
                Full Report
              </button>
            </div>

            {latestReport ? (
              <div className="gs-surface p-3 space-y-2">
                <div className="flex items-center justify-between">
                  <RiskBadge level={latestReport.overall_assessment.risk_level} />
                  <span className="text-[11px] font-mono text-[#93A4B8]">
                    Conf: {latestReport.overall_assessment.confidence}
                  </span>
                </div>
                <p className="text-xs text-[#E8EEF5]">{latestReport.overall_assessment.summary}</p>
                <div className="text-[11px] text-[#93A4B8]">
                  {latestReport.overall_assessment.verification_label}
                </div>
              </div>
            ) : latestPortal ? (
              <div className="gs-surface p-3 space-y-2">
                <div className="flex items-center justify-between">
                  <RiskBadge level={latestPortal.risk_level} />
                  <span className="text-[11px] font-mono text-[#93A4B8]">Portal Only</span>
                </div>
                <div className="text-xs font-mono text-[#E8EEF5] truncate">
                  {latestPortal.final_url}
                </div>
                <p className="text-xs text-[#93A4B8]">{latestPortal.summary}</p>
              </div>
            ) : (
              <div className="gs-surface p-3 text-xs text-[#93A4B8]">
                No combined or portal assessment has been run in this session. Select a network
                from the Wi-Fi Scanner or inspect a portal URL.
              </div>
            )}
          </div>

          <div className="gs-panel p-4 space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Cpu className="w-4 h-4 text-[#3985FF]" />
                <h2 className="text-xs font-semibold uppercase tracking-wider text-[#93A4B8]">
                  Hardware &amp; Adapter Telemetry
                </h2>
              </div>
              <span className="text-[11px] font-mono text-[#93A4B8]">
                {operatingMode === "laptop_only" ? "Laptop Mode Active" : "MCU Mode Active"}
              </span>
            </div>

            <div className="space-y-2 text-xs">
              {/* Laptop Built-in Wi-Fi */}
              <div
                className={`gs-surface p-2.5 space-y-1 ${
                  operatingMode === "laptop_only" ? "border border-[#3985FF]/40" : "opacity-75"
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="font-medium text-[#E8EEF5] flex items-center gap-1.5">
                    <Laptop className="w-3.5 h-3.5 text-[#3985FF]" />
                    Laptop Wi-Fi Adapter
                  </span>
                  <span className="font-mono text-[11px] uppercase text-[#93A4B8]">
                    {laptopWifi?.status ?? "unavailable"}
                  </span>
                </div>
                <div className="text-[11px] font-mono text-[#93A4B8] truncate">
                  {laptopWifi?.error ?? laptopWifi?.detail ?? "OS built-in WLAN"}
                </div>
              </div>

              {/* Laptop Built-in BLE */}
              <div
                className={`gs-surface p-2.5 space-y-1 ${
                  operatingMode === "laptop_only" ? "border border-[#3985FF]/40" : "opacity-75"
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="font-medium text-[#E8EEF5] flex items-center gap-1.5">
                    <Bluetooth className="w-3.5 h-3.5 text-[#3985FF]" />
                    Laptop Bluetooth Adapter
                  </span>
                  <span className="font-mono text-[11px] uppercase text-[#93A4B8]">
                    {laptopBle?.status ?? "unavailable"}
                  </span>
                </div>
                <div className="text-[11px] font-mono text-[#93A4B8] truncate">
                  {laptopBle?.error ?? laptopBle?.detail ?? "Bleak BLE discovery"}
                </div>
              </div>

              {/* ESP32 DevKit V1 */}
              <div
                className={`gs-surface p-2.5 space-y-1 ${
                  operatingMode === "microcontroller" ? "border border-[#3985FF]/40" : "opacity-75"
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="font-medium text-[#E8EEF5] flex items-center gap-1.5">
                    <Wifi className="w-3.5 h-3.5 text-[#3985FF]" />
                    ESP32 DevKit V1 (Wi-Fi)
                  </span>
                  <span className="font-mono text-[11px] text-[#93A4B8] uppercase">
                    {wifiDev.status}
                  </span>
                </div>
                <div className="grid grid-cols-2 gap-1 text-[11px] font-mono text-[#93A4B8]">
                  <span>Port: {wifiDev.port ?? "—"}</span>
                  <span>FW: {wifiDev.fw_version ?? "—"}</span>
                  <span>Msgs: {wifiDev.messages_received}</span>
                  <span>Errors: {wifiDev.parse_errors}</span>
                </div>
              </div>

              {/* ESP32-C6 BLE */}
              <div
                className={`gs-surface p-2.5 space-y-1 ${
                  operatingMode === "microcontroller" ? "border border-[#3985FF]/40" : "opacity-75"
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="font-medium text-[#E8EEF5]">ESP32-C6 DevKitM-1 (BLE)</span>
                  <span className="font-mono text-[11px] text-[#93A4B8] uppercase">
                    {bleDev.status}
                  </span>
                </div>
                <div className="grid grid-cols-2 gap-1 text-[11px] font-mono text-[#93A4B8]">
                  <span>Port: {bleDev.port ?? "—"}</span>
                  <span>Msgs: {bleDev.messages_received}</span>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
