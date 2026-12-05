import React, { useEffect, useMemo, useState } from "react";
import {
  Bluetooth,
  Cpu,
  Laptop,
  Play,
  RefreshCw,
  Search,
  ShieldAlert,
  Square,
  Wifi,
} from "lucide-react";
import type {
  BleScanSummary,
  DeviceConnectionState,
  ModeStatusSnapshot,
  NormalizedObservation,
  OperatingMode,
  RiskLevel,
  WifiNetworkAssessment,
  WifiScanAnalysis,
  WifiScanSnapshot,
} from "../types/ghostscan";
import { FindingCard } from "../components/FindingCard";
import { RiskBadge } from "../components/RiskBadge";

interface WifiScannerPageProps {
  mode: "live" | "demo";
  operatingMode: OperatingMode;
  modeStatus: ModeStatusSnapshot | null;
  wifiDevice: DeviceConnectionState;
  snapshot: WifiScanSnapshot | null;
  analysis: WifiScanAnalysis | null;
  bleSummary: BleScanSummary | null;
  bleObservations: NormalizedObservation[];
  onStartScan: () => Promise<void>;
  onStopScan: () => Promise<void>;
  onRefreshScan: () => Promise<void>;
  onRefreshBle: () => Promise<void>;
  onAssessSelectedNetwork: (assessment: WifiNetworkAssessment) => void;
  actionFeedback: string | null;
}

export const WifiScannerPage: React.FC<WifiScannerPageProps> = ({
  mode,
  operatingMode,
  modeStatus,
  wifiDevice,
  snapshot,
  analysis,
  bleSummary,
  bleObservations,
  onStartScan,
  onStopScan,
  onRefreshScan,
  onRefreshBle,
  onAssessSelectedNetwork,
  actionFeedback,
}) => {
  const [searchQuery, setSearchQuery] = useState("");
  const [riskFilter, setRiskFilter] = useState<RiskLevel | "ALL">("ALL");
  const [selectedBssid, setSelectedBssid] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<"wifi" | "ble">("wifi");
  const [busyAction, setBusyAction] = useState(false);

  useEffect(() => {
    setSelectedBssid(null);
  }, [operatingMode]);

  const assessments = analysis?.assessments ?? [];

  const filtered = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return assessments.filter((item) => {
      if (riskFilter !== "ALL" && item.risk_level !== riskFilter) {
        return false;
      }
      if (!q) return true;
      return (
        item.observation.ssid.toLowerCase().includes(q) ||
        item.observation.bssid.toLowerCase().includes(q) ||
        item.observation.auth.toLowerCase().includes(q)
      );
    });
  }, [assessments, riskFilter, searchQuery]);

  const selectedItem = useMemo(
    () => assessments.find((a) => a.observation.bssid === selectedBssid) ?? null,
    [assessments, selectedBssid],
  );

  const handleControl = async (fn: () => Promise<void>) => {
    setBusyAction(true);
    try {
      await fn();
    } finally {
      setBusyAction(false);
    }
  };

  return (
    <div className="space-y-4">
      {/* Control Toolbar */}
      <div className="gs-panel p-3.5 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            className="gs-btn-primary"
            disabled={busyAction}
            onClick={() => handleControl(onStartScan)}
          >
            <Play className="w-3.5 h-3.5" />
            <span>Start Scan</span>
          </button>
          <button
            type="button"
            className="gs-btn-secondary"
            disabled={busyAction}
            onClick={() => handleControl(onStopScan)}
          >
            <Square className="w-3.5 h-3.5" />
            <span>Stop Scan</span>
          </button>
          <button
            type="button"
            className="gs-btn-secondary"
            disabled={busyAction}
            onClick={() => handleControl(onRefreshScan)}
          >
            <RefreshCw className={`w-3.5 h-3.5 ${busyAction ? "animate-spin" : ""}`} />
            <span>Refresh</span>
          </button>
          <span className="ml-2 text-xs font-mono text-[#93A4B8]">
            Networks found:{" "}
            <strong className="text-[#E8EEF5]">{snapshot ? snapshot.ap_count : 0}</strong>
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="w-3.5 h-3.5 text-[#93A4B8] absolute left-2.5 top-2" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Filter SSID, BSSID, auth..."
              className="gs-input pl-8 w-52 text-xs"
            />
          </div>
          <select
            value={riskFilter}
            onChange={(e) => setRiskFilter(e.target.value as RiskLevel | "ALL")}
            className="gs-input w-32 text-xs"
            aria-label="Filter by risk level"
          >
            <option value="ALL">All Risks</option>
            <option value="HIGH">HIGH</option>
            <option value="MEDIUM">MEDIUM</option>
            <option value="LOW">LOW</option>
            <option value="UNKNOWN">UNKNOWN</option>
          </select>
        </div>
      </div>

      {actionFeedback && (
        <div className="gs-surface px-3.5 py-2 text-xs font-mono text-[#93A4B8] border-l-2 border-l-[#3985FF]">
          {actionFeedback}
        </div>
      )}

      {/* Active Mode & Independent Hardware Diagnostic Strip */}
      <div className="gs-panel px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex items-center gap-2 font-mono">
          {operatingMode === "laptop_only" ? (
            <Laptop className="w-3.5 h-3.5 text-[#3985FF]" />
          ) : (
            <Cpu className="w-3.5 h-3.5 text-[#3985FF]" />
          )}
          <span className="text-[#E8EEF5] font-semibold">
            {operatingMode === "laptop_only" ? "Laptop-Only Mode" : "Microcontroller Mode"}
          </span>
          <span className="text-[#93A4B8]">
            — {modeStatus?.active_source ?? "Source initializing"}
          </span>
        </div>

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => setActiveTab("wifi")}
            className={`px-2.5 py-1 rounded text-xs font-mono border transition-colors ${
              activeTab === "wifi"
                ? "bg-[#3985FF]/20 border-[#3985FF] text-[#E8EEF5]"
                : "bg-[#090D14] border-[#263344] text-[#93A4B8] hover:text-[#E8EEF5]"
            }`}
          >
            Wi-Fi Networks ({snapshot ? snapshot.ap_count : 0})
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("ble")}
            className={`px-2.5 py-1 rounded text-xs font-mono border transition-colors flex items-center gap-1.5 ${
              activeTab === "ble"
                ? "bg-[#3985FF]/20 border-[#3985FF] text-[#E8EEF5]"
                : "bg-[#090D14] border-[#263344] text-[#93A4B8] hover:text-[#E8EEF5]"
            }`}
          >
            <Bluetooth className="w-3 h-3" />
            <span>BLE Observations ({bleObservations.length})</span>
          </button>
          {activeTab === "ble" && (
            <button
              type="button"
              className="gs-btn-secondary"
              disabled={busyAction}
              onClick={() => handleControl(onRefreshBle)}
            >
              <RefreshCw className={`w-3 h-3 ${busyAction ? "animate-spin" : ""}`} />
              <span>Scan BLE</span>
            </button>
          )}
        </div>
      </div>

      {modeStatus && modeStatus.errors.length > 0 && (
        <div className="gs-surface px-3.5 py-2 text-xs font-mono text-[#F59E0B] border-l-2 border-l-[#F59E0B] space-y-0.5">
          {modeStatus.errors.map((err, idx) => (
            <div key={idx}>{err}</div>
          ))}
        </div>
      )}

      {activeTab === "ble" ? (
        <div className="gs-panel p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#263344] pb-2.5">
            <div className="flex items-center gap-2">
              <Bluetooth className="w-4 h-4 text-[#3985FF]" />
              <h2 className="text-xs font-semibold uppercase tracking-wider text-[#93A4B8]">
                Passive Bluetooth LE Advertisements
              </h2>
            </div>
            <span className="text-[11px] font-mono text-[#93A4B8]">
              {operatingMode === "laptop_only"
                ? `Adapter: ${modeStatus?.laptop_ble.status ?? "unknown"} (${modeStatus?.laptop_ble.detail ?? "—"})`
                : `ESP32-C6 BLE: ${modeStatus?.esp32_c6_ble.status ?? "disconnected"}`}
              {bleSummary ? ` | Last scan #${bleSummary.scan_id} (${bleSummary.adv_count} pkts)` : ""}
            </span>
          </div>

          {bleObservations.length === 0 ? (
            <div className="py-10 text-center space-y-2">
              <Bluetooth className="w-7 h-7 text-[#93A4B8] mx-auto" />
              <div className="text-sm font-medium text-[#E8EEF5]">
                No BLE observations captured in the current session
              </div>
              <p className="text-xs text-[#93A4B8] max-w-md mx-auto">
                {operatingMode === "laptop_only"
                  ? modeStatus?.laptop_ble.available
                    ? "Press Start Scan or Scan BLE above to collect nearby Bluetooth Low Energy advertisements."
                    : modeStatus?.laptop_ble.error ||
                      modeStatus?.laptop_ble.detail ||
                      "Bluetooth adapter unavailable. Wi-Fi scanning operates independently."
                  : "Connect an ESP32-C6 BLE module in Settings and press Start Scan or Scan BLE."}
              </p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="border-b border-[#263344] text-[11px] font-mono uppercase text-[#93A4B8]">
                    <th className="py-2 pr-3">Advertised Name</th>
                    <th className="py-2 pr-3">Identifier / Address</th>
                    <th className="py-2 pr-3">RSSI</th>
                    <th className="py-2 pr-3">Service UUIDs</th>
                    <th className="py-2 pr-3">Manufacturer</th>
                    <th className="py-2 pr-3">Source</th>
                    <th className="py-2">Observed</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#263344]/60">
                  {bleObservations.map((obs) => (
                    <tr key={obs.observation_id} className="hover:bg-[#101722]">
                      <td className="py-2 pr-3 font-medium text-[#E8EEF5]">
                        {obs.ssid_or_name || <span className="italic text-[#93A4B8]">&lt;Unnamed&gt;</span>}
                      </td>
                      <td className="py-2 pr-3 font-mono text-[#93A4B8]">
                        {obs.bssid_or_address ?? "Non-tracking summary"}
                      </td>
                      <td className="py-2 pr-3 font-mono text-[#E8EEF5]">
                        {obs.rssi !== null ? `${obs.rssi} dBm` : "—"}
                      </td>
                      <td className="py-2 pr-3 font-mono text-[11px] text-[#93A4B8] max-w-xs truncate">
                        {obs.service_uuids && obs.service_uuids.length > 0
                          ? obs.service_uuids.join(", ")
                          : "—"}
                      </td>
                      <td className="py-2 pr-3 font-mono text-[11px] text-[#93A4B8]">
                        {obs.manufacturer_data
                          ? Object.keys(obs.manufacturer_data).join(", ")
                          : "—"}
                      </td>
                      <td className="py-2 pr-3 font-mono text-[11px] text-[#93A4B8]">
                        {obs.source_device}
                      </td>
                      <td className="py-2 font-mono text-[11px] text-[#93A4B8]">
                        {new Date(obs.timestamp).toLocaleTimeString()}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      ) : (
      <>
      {/* Main Table + Detail Drawer */}
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-4">
        <div className="xl:col-span-2 gs-panel p-4">
          {!snapshot ? (
            <div className="py-12 text-center space-y-2">
              <Wifi className="w-7 h-7 text-[#93A4B8] mx-auto" />
              <div className="text-sm font-medium text-[#E8EEF5]">
                No Wi-Fi observations available
              </div>
              <p className="text-xs text-[#93A4B8] max-w-md mx-auto">
                {operatingMode === "laptop_only"
                  ? "Press Start Scan or Refresh above to scan Wi-Fi networks using your laptop's built-in adapter."
                  : mode === "live" && wifiDevice.status !== "connected"
                    ? "Connect your ESP32 DevKit V1 in Settings or switch to Laptop-Only / Demo Mode."
                    : "Click Refresh or Start Scan to request a passive sweep from the ESP32."}
              </p>
            </div>
          ) : filtered.length === 0 ? (
            <div className="py-10 text-center text-xs text-[#93A4B8]">
              No access points match the current search/risk filter.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="border-b border-[#263344] text-[11px] font-mono uppercase text-[#93A4B8]">
                    <th className="py-2 pr-3">Network Name (SSID)</th>
                    <th className="py-2 pr-3">BSSID</th>
                    <th className="py-2 pr-3">RSSI</th>
                    <th className="py-2 pr-3">Ch</th>
                    <th className="py-2 pr-3">Security</th>
                    <th className="py-2 pr-3">Risk</th>
                    <th className="py-2">Observed</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#263344]/60">
                  {filtered.map((item) => {
                    const obs = item.observation;
                    const isSelected = obs.bssid === selectedBssid;
                    return (
                      <tr
                        key={obs.bssid}
                        onClick={() => setSelectedBssid(obs.bssid)}
                        className={`cursor-pointer transition-colors ${
                          isSelected
                            ? "bg-[#3985FF]/15"
                            : "hover:bg-[#101722]"
                        }`}
                      >
                        <td className="py-2 pr-3 font-medium text-[#E8EEF5]">
                          {obs.hidden ? (
                            <span className="italic text-[#93A4B8]">&lt;Hidden SSID&gt;</span>
                          ) : (
                            obs.ssid
                          )}
                        </td>
                        <td className="py-2 pr-3 font-mono text-[#93A4B8]">{obs.bssid}</td>
                        <td className="py-2 pr-3 font-mono text-[#E8EEF5]">{obs.rssi} dBm</td>
                        <td className="py-2 pr-3 font-mono text-[#93A4B8]">{obs.channel}</td>
                        <td className="py-2 pr-3 font-mono text-[#93A4B8]">{obs.auth}</td>
                        <td className="py-2 pr-3">
                          <RiskBadge level={item.risk_level} />
                        </td>
                        <td className="py-2 font-mono text-[11px] text-[#93A4B8]">
                          {new Date(obs.observed_at).toLocaleTimeString()}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {/* Network Detail Panel */}
        <div className="gs-panel p-4 space-y-3">
          <div className="flex items-center justify-between border-b border-[#263344] pb-2.5">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-[#93A4B8]">
              Network Detail Panel
            </h2>
            {selectedItem && <RiskBadge level={selectedItem.risk_level} />}
          </div>

          {!selectedItem ? (
            <div className="py-10 text-center text-xs text-[#93A4B8]">
              Click any access point row to inspect its wireless evidence, profile comparison, and
              missing verification details.
            </div>
          ) : (
            <div className="space-y-3">
              <div className="gs-surface p-3 space-y-1.5">
                <div className="text-sm font-semibold text-[#E8EEF5]">
                  {selectedItem.observation.hidden
                    ? "<Hidden SSID>"
                    : selectedItem.observation.ssid}
                </div>
                <div className="grid grid-cols-2 gap-1.5 text-[11px] font-mono text-[#93A4B8]">
                  <span>BSSID: {selectedItem.observation.bssid}</span>
                  <span>RSSI: {selectedItem.observation.rssi} dBm</span>
                  <span>Channel: {selectedItem.observation.channel}</span>
                  <span>Auth: {selectedItem.observation.auth}</span>
                </div>
                <div className="pt-1 text-xs text-[#E8EEF5]">{selectedItem.verification_label}</div>
                <p className="text-xs text-[#93A4B8]">{selectedItem.summary}</p>
              </div>

              <button
                type="button"
                className="gs-btn-primary w-full"
                onClick={() => onAssessSelectedNetwork(selectedItem)}
              >
                <ShieldAlert className="w-3.5 h-3.5" />
                <span>Assess Selected Network</span>
              </button>
              <div className="text-[11px] font-mono text-[#93A4B8]">
                Passive inspection only — GhostScan never connects to the selected Wi-Fi network.
              </div>

              {selectedItem.findings.length > 0 && (
                <div className="space-y-2">
                  <div className="text-[11px] font-semibold uppercase tracking-wider text-[#93A4B8]">
                    Findings ({selectedItem.findings.length})
                  </div>
                  {selectedItem.findings.map((f, idx) => (
                    <FindingCard key={`${f.code}-${idx}`} finding={f} />
                  ))}
                </div>
              )}

              {selectedItem.missing_evidence.length > 0 && (
                <div className="gs-surface p-2.5 space-y-1">
                  <div className="text-[11px] font-semibold uppercase tracking-wider text-[#93A4B8]">
                    Missing / Unverified Information
                  </div>
                  <ul className="list-disc list-inside text-xs text-[#93A4B8] space-y-0.5">
                    {selectedItem.missing_evidence.map((m, idx) => (
                      <li key={idx}>{m}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
      </>
      )}
    </div>
  );
};
