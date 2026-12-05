import React from "react";
import {
  AlertCircle,
  ArrowRight,
  Cpu,
  FlaskConical,
  Radio,
  ShieldAlert,
  Wifi,
} from "lucide-react";
import type {
  CombinedAssessmentReport,
  DeviceConnectionState,
  DeviceRole,
  NavPage,
  PortalAssessment,
  WifiNetworkAssessment,
  WifiScanAnalysis,
  WifiScanSnapshot,
} from "../types/ghostscan";
import { ChannelChart } from "../components/ChannelChart";
import { RiskBadge } from "../components/RiskBadge";

interface OverviewPageProps {
  mode: "live" | "demo";
  devices: Record<DeviceRole, DeviceConnectionState>;
  snapshot: WifiScanSnapshot | null;
  analysis: WifiScanAnalysis | null;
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
  devices,
  snapshot,
  analysis,
  latestPortal,
  latestReport,
  onNavigate,
  onAssessNetwork,
  onEnableDemo,
}) => {
  const wifiDev = devices.esp32_wifi;
  const bleDev = devices.esp32_c6_ble;

  const warningCount = analysis
    ? analysis.risk_counts.MEDIUM + analysis.risk_counts.HIGH
    : 0;

  const warningAssessments =
    analysis?.assessments.filter(
      (a) => a.risk_level === "HIGH" || a.risk_level === "MEDIUM",
    ) ?? [];

  return (
    <div className="space-y-4">
      {/* KPI Strip */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3">
        <div className="gs-panel p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-[#93A4B8]">
            Observed Networks
          </div>
          <div className="mt-1.5 flex items-baseline justify-between">
            <span className="text-2xl font-semibold font-mono text-[#E8EEF5]">
              {snapshot ? snapshot.ap_count : 0}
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
            Hardware Connection
          </div>
          <div className="mt-1.5 flex items-baseline justify-between">
            <span className="text-sm font-semibold font-mono text-[#E8EEF5] uppercase">
              {wifiDev.status}
            </span>
            <span className="text-[11px] font-mono text-[#93A4B8]">
              {wifiDev.port ? `${wifiDev.port} @ ${wifiDev.baudrate}` : "No serial port"}
            </span>
          </div>
        </div>

        <div className="gs-panel p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-[#93A4B8]">
            Latest Scan Timestamp
          </div>
          <div className="mt-1.5 flex items-baseline justify-between">
            <span className="text-sm font-semibold font-mono text-[#E8EEF5]">
              {formatTs(snapshot?.completed_at)}
            </span>
            <span className="text-[11px] font-mono text-[#93A4B8]">
              {snapshot ? `${snapshot.duration_ms} ms (${snapshot.source})` : "—"}
            </span>
          </div>
        </div>
      </div>

      {/* Empty / Disconnected Hardware State */}
      {!snapshot && mode === "live" && wifiDev.status === "disconnected" && (
        <div className="gs-panel p-5 flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div className="space-y-1">
            <div className="flex items-center gap-2 text-sm font-semibold text-[#E8EEF5]">
              <Radio className="w-4 h-4 text-[#3985FF]" />
              <span>No ESP32 Wi-Fi Scanner Connected</span>
            </div>
            <p className="text-xs text-[#93A4B8] max-w-2xl leading-relaxed">
              GhostScan never fabricates live wireless networks. Connect your ESP32 DevKit V1 via
              USB Serial in Settings to stream real 802.11 observations, or activate a controlled
              Demo Scenario to test lookalike and captive portal workflows.
            </p>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              className="gs-btn-primary"
              onClick={() => onNavigate("settings")}
            >
              <span>Configure Serial Port</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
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
            <div className="flex items-center gap-2">
              <Cpu className="w-4 h-4 text-[#3985FF]" />
              <h2 className="text-xs font-semibold uppercase tracking-wider text-[#93A4B8]">
                Device Telemetry
              </h2>
            </div>

            <div className="space-y-2 text-xs">
              <div className="gs-surface p-2.5 space-y-1">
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

              <div className="gs-surface p-2.5 space-y-1">
                <div className="flex items-center justify-between">
                  <span className="font-medium text-[#E8EEF5]">ESP32-C6 (BLE Optional)</span>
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
