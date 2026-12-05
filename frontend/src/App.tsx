import React, { useCallback, useEffect, useState } from "react";
import { api, createLiveSocket } from "./api/client";
import { Layout } from "./components/Layout";
import { HistoryPage } from "./pages/HistoryPage";
import { OverviewPage } from "./pages/OverviewPage";
import { PortalAnalyzerPage } from "./pages/PortalAnalyzerPage";
import { SecurityAssessmentPage } from "./pages/SecurityAssessmentPage";
import { SettingsPage } from "./pages/SettingsPage";
import { TrustedProfilesPage } from "./pages/TrustedProfilesPage";
import { WifiScannerPage } from "./pages/WifiScannerPage";
import type {
  AssessmentRecord,
  BleScanSummary,
  CombinedAssessmentReport,
  DemoScenarioInfo,
  DeviceConnectionState,
  DeviceRole,
  ModeStatusSnapshot,
  NavPage,
  NormalizedObservation,
  OperatingMode,
  PortalAssessment,
  SafeFixtureInfo,
  SerialPortInfo,
  TrustedProfile,
  WifiNetworkAssessment,
  WifiScanAnalysis,
  WifiScanSnapshot,
  WsEvent,
} from "./types/ghostscan";

const DEFAULT_DEVICES: Record<DeviceRole, DeviceConnectionState> = {
  esp32_wifi: {
    role: "esp32_wifi",
    port: null,
    baudrate: 115200,
    status: "disconnected",
    last_error: null,
    connected_at: null,
    last_message_at: null,
    messages_received: 0,
    parse_errors: 0,
    reconnect_attempts: 0,
    fw_version: null,
    scanning_enabled: null,
    scan_interval_ms: null,
  },
  esp32_c6_ble: {
    role: "esp32_c6_ble",
    port: null,
    baudrate: 115200,
    status: "disconnected",
    last_error: null,
    connected_at: null,
    last_message_at: null,
    messages_received: 0,
    parse_errors: 0,
    reconnect_attempts: 0,
    fw_version: null,
    scanning_enabled: null,
    scan_interval_ms: null,
  },
};

export const App: React.FC = () => {
  const [activePage, setActivePage] = useState<NavPage>("overview");
  const [backendOnline, setBackendOnline] = useState(false);
  const [wsConnected, setWsConnected] = useState(false);

  const [mode, setMode] = useState<"live" | "demo">("live");
  const [operatingMode, setOperatingMode] = useState<OperatingMode>("microcontroller");
  const [modeStatus, setModeStatus] = useState<ModeStatusSnapshot | null>(null);
  const [switchingMode, setSwitchingMode] = useState(false);
  const [activeScenario, setActiveScenario] = useState<string | null>(null);
  const [devices, setDevices] = useState<Record<DeviceRole, DeviceConnectionState>>(DEFAULT_DEVICES);

  const [snapshot, setSnapshot] = useState<WifiScanSnapshot | null>(null);
  const [analysis, setAnalysis] = useState<WifiScanAnalysis | null>(null);
  const [bleSummary, setBleSummary] = useState<BleScanSummary | null>(null);
  const [bleObservations, setBleObservations] = useState<NormalizedObservation[]>([]);
  const [latestPortal, setLatestPortal] = useState<PortalAssessment | null>(null);
  const [latestReport, setLatestReport] = useState<CombinedAssessmentReport | null>(null);
  const [preselectedNetwork, setPreselectedNetwork] = useState<WifiNetworkAssessment | null>(null);

  const [profiles, setProfiles] = useState<TrustedProfile[]>([]);
  const [ports, setPorts] = useState<SerialPortInfo[]>([]);
  const [scenarios, setScenarios] = useState<DemoScenarioInfo[]>([]);
  const [fixtures, setFixtures] = useState<SafeFixtureInfo[]>([]);
  const [scanHistory, setScanHistory] = useState<WifiScanSnapshot[]>([]);
  const [assessments, setAssessments] = useState<AssessmentRecord[]>([]);
  const [scannerFeedback, setScannerFeedback] = useState<string | null>(null);

  const refreshHistory = useCallback(async () => {
    const [scans, recs] = await Promise.all([
      api.listScanHistory(50),
      api.listAssessmentHistory(50),
    ]);
    setScanHistory(scans);
    setAssessments(recs);
  }, []);

  const refreshProfiles = useCallback(async () => {
    const list = await api.listTrustedProfiles();
    setProfiles(list);
  }, []);

  const refreshPorts = useCallback(async () => {
    const list = await api.listSerialPorts();
    setPorts(list);
  }, []);

  const refreshCoreState = useCallback(async () => {
    try {
      const [health, wifiLatest, bleLatest, modeSnap, profs, portList, demoList, fixtureList] =
        await Promise.all([
          api.getHealth(),
          api.getLatestWifi(),
          api.getLatestBle(),
          api.getModeStatus(),
          api.listTrustedProfiles(),
          api.listSerialPorts(),
          api.listDemoScenarios(),
          api.listPortalFixtures(),
        ]);
      setBackendOnline(true);
      setMode(health.mode);
      setOperatingMode(modeSnap.operating_mode);
      setModeStatus(modeSnap);
      setActiveScenario(health.active_demo_scenario);
      setDevices(health.devices);
      setSnapshot(wifiLatest.snapshot);
      setAnalysis(wifiLatest.analysis);
      setBleSummary(bleLatest.summary);
      setBleObservations(bleLatest.observations ?? []);
      setProfiles(profs);
      setPorts(portList);
      setScenarios(demoList);
      setFixtures(fixtureList);
      await refreshHistory();
    } catch {
      setBackendOnline(false);
    }
  }, [refreshHistory]);

  useEffect(() => {
    void refreshCoreState();
  }, [refreshCoreState]);

  useEffect(() => {
    const disconnect = createLiveSocket(
      (evt: WsEvent) => {
        setBackendOnline(true);
        if (evt.event === "state_sync" && evt.data && typeof evt.data === "object") {
          const payload = evt.data as {
            mode: "live" | "demo";
            operating_mode?: OperatingMode;
            mode_status?: ModeStatusSnapshot | null;
            active_demo_scenario: string | null;
            devices: Record<DeviceRole, DeviceConnectionState>;
            latest_snapshot: WifiScanSnapshot | null;
            latest_analysis: WifiScanAnalysis | null;
            latest_ble_summary?: BleScanSummary | null;
            latest_observations?: { ble?: NormalizedObservation[] };
            latest_portal_assessment: PortalAssessment | null;
            latest_combined_report: CombinedAssessmentReport | null;
          };
          setMode(payload.mode);
          if (payload.operating_mode) setOperatingMode(payload.operating_mode);
          if (payload.mode_status) setModeStatus(payload.mode_status);
          setActiveScenario(payload.active_demo_scenario);
          if (payload.devices) setDevices(payload.devices);
          setSnapshot(payload.latest_snapshot);
          setAnalysis(payload.latest_analysis);
          if (payload.latest_ble_summary !== undefined) {
            setBleSummary(payload.latest_ble_summary);
          }
          if (payload.latest_observations?.ble) {
            setBleObservations(payload.latest_observations.ble);
          }
          if (payload.latest_portal_assessment !== undefined) {
            setLatestPortal(payload.latest_portal_assessment);
          }
          if (payload.latest_combined_report !== undefined) {
            setLatestReport(payload.latest_combined_report);
          }
        } else if (evt.event === "mode_state" && evt.data && typeof evt.data === "object") {
          const snap = evt.data as ModeStatusSnapshot;
          setModeStatus(snap);
          setOperatingMode(snap.operating_mode);
          setDevices({
            esp32_wifi: snap.esp32_wifi,
            esp32_c6_ble: snap.esp32_c6_ble,
          });
        } else if (
          evt.event === "connection_state" &&
          evt.role &&
          evt.data &&
          typeof evt.data === "object"
        ) {
          const devState = evt.data as DeviceConnectionState;
          setDevices((prev) => ({ ...prev, [evt.role!]: devState }));
        } else if (evt.event === "wifi_scan_update" && evt.data && typeof evt.data === "object") {
          const d = evt.data as {
            mode: "live" | "demo";
            snapshot: WifiScanSnapshot | null;
            analysis: WifiScanAnalysis | null;
          };
          setMode(d.mode);
          setSnapshot(d.snapshot);
          setAnalysis(d.analysis);
          void refreshHistory();
        } else if (evt.event === "ble_scan_update" && evt.data && typeof evt.data === "object") {
          const d = evt.data as BleScanSummary & { observations?: NormalizedObservation[] };
          setBleSummary(d);
          if (Array.isArray(d.observations)) {
            setBleObservations(d.observations);
          }
        } else if (evt.event === "portal_assessed" && evt.data) {
          setLatestPortal(evt.data as PortalAssessment);
        } else if (evt.event === "assessment_created" && evt.data && typeof evt.data === "object") {
          const d = evt.data as { report: CombinedAssessmentReport };
          if (d.report) setLatestReport(d.report);
          void refreshHistory();
        }
      },
      (connected) => {
        setWsConnected(connected);
      },
    );

    return disconnect;
  }, [refreshHistory]);

  const handleSwitchOperatingMode = async (targetMode: OperatingMode) => {
    setSwitchingMode(true);
    try {
      const updatedStatus = await api.switchMode(targetMode, true);
      setModeStatus(updatedStatus);
      setOperatingMode(updatedStatus.operating_mode);
      setDevices({
        esp32_wifi: updatedStatus.esp32_wifi,
        esp32_c6_ble: updatedStatus.esp32_c6_ble,
      });
      if (mode === "live") {
        setSnapshot(null);
        setAnalysis(null);
        setLatestReport(null);
      }
      setBleSummary(null);
      setBleObservations([]);
      setPreselectedNetwork(null);
      setScannerFeedback(
        `Switched to ${
          targetMode === "laptop_only" ? "Laptop-Only" : "Microcontroller"
        } Mode. Previous scans stopped; press Start Scan when ready.`,
      );
      await refreshPorts();
    } catch (err) {
      setScannerFeedback(
        err instanceof Error
          ? `Mode switch failed: ${err.message}`
          : "Mode switch failed.",
      );
    } finally {
      setSwitchingMode(false);
    }
  };

  const handleEnableDemo = async (scenario: DemoScenarioInfo["id"]) => {
    const res = await api.enableDemoMode(scenario);
    setMode("demo");
    setActiveScenario(res.scenario.id);
    setSnapshot(res.snapshot);
    setAnalysis(res.analysis);
    setLatestPortal(res.portal_assessment);
    setBleSummary(null);
    setBleObservations([]);
    setScannerFeedback(`Demo Mode active: ${res.scenario.label}`);
    await refreshHistory();
  };

  const handleDisableDemo = async () => {
    const res = await api.disableDemoMode();
    setMode("live");
    setActiveScenario(null);
    setSnapshot(res.snapshot);
    setAnalysis(res.analysis);
    setLatestPortal(null);
    setLatestReport(null);
    setBleSummary(null);
    setBleObservations([]);
    setScannerFeedback("Returned to Live Mode.");
  };

  const handleAssessSelectedNetwork = async (item: WifiNetworkAssessment) => {
    setPreselectedNetwork(item);
    setActivePage("assessment");
    try {
      const res = await api.runAssessment({
        bssid: item.observation.bssid,
        portal_url: latestPortal?.submitted_url ?? null,
        official_domain: latestPortal?.official_domain ?? null,
        save_to_history: true,
      });
      setLatestReport(res.report);
      await refreshHistory();
    } catch {
      // SecurityAssessmentPage allows manual re-run if needed
    }
  };

  return (
    <Layout
      activePage={activePage}
      onNavigate={setActivePage}
      mode={mode}
      operatingMode={operatingMode}
      modeStatus={modeStatus}
      switchingMode={switchingMode}
      onSwitchOperatingMode={(m) => void handleSwitchOperatingMode(m)}
      activeScenario={activeScenario}
      scenarios={scenarios}
      onEnableDemo={handleEnableDemo}
      onDisableDemo={handleDisableDemo}
      backendOnline={backendOnline}
      wsConnected={wsConnected}
      devices={devices}
    >
      {activePage === "overview" && (
        <OverviewPage
          mode={mode}
          operatingMode={operatingMode}
          modeStatus={modeStatus}
          devices={devices}
          snapshot={snapshot}
          analysis={analysis}
          bleObservations={bleObservations}
          latestPortal={latestPortal}
          latestReport={latestReport}
          onNavigate={setActivePage}
          onAssessNetwork={handleAssessSelectedNetwork}
          onEnableDemo={handleEnableDemo}
        />
      )}

      {activePage === "scanner" && (
        <WifiScannerPage
          mode={mode}
          operatingMode={operatingMode}
          modeStatus={modeStatus}
          wifiDevice={devices.esp32_wifi}
          snapshot={snapshot}
          analysis={analysis}
          bleSummary={bleSummary}
          bleObservations={bleObservations}
          onStartScan={async () => {
            const res = await api.startWifiScan();
            setScannerFeedback(res.detail);
            const st = await api.getModeStatus();
            setModeStatus(st);
          }}
          onStopScan={async () => {
            const res = await api.stopWifiScan();
            setScannerFeedback(res.detail);
            const st = await api.getModeStatus();
            setModeStatus(st);
          }}
          onRefreshScan={async () => {
            const res = await api.refreshWifiScan();
            setScannerFeedback(res.detail);
            const [latest, bleLatest, st] = await Promise.all([
              api.getLatestWifi(),
              api.getLatestBle(),
              api.getModeStatus(),
            ]);
            setSnapshot(latest.snapshot);
            setAnalysis(latest.analysis);
            setBleSummary(bleLatest.summary);
            setBleObservations(bleLatest.observations ?? []);
            setModeStatus(st);
          }}
          onRefreshBle={async () => {
            const res = await api.refreshBleScan();
            setScannerFeedback(res.detail);
            const [bleLatest, st] = await Promise.all([
              api.getLatestBle(),
              api.getModeStatus(),
            ]);
            setBleSummary(bleLatest.summary);
            setBleObservations(bleLatest.observations ?? []);
            setModeStatus(st);
          }}
          onAssessSelectedNetwork={handleAssessSelectedNetwork}
          actionFeedback={scannerFeedback}
        />
      )}

      {activePage === "portal" && (
        <PortalAnalyzerPage
          profiles={profiles}
          fixtures={fixtures}
          latestPortal={latestPortal}
          onPortalAssessed={setLatestPortal}
        />
      )}

      {activePage === "assessment" && (
        <SecurityAssessmentPage
          snapshot={snapshot}
          preselectedNetwork={preselectedNetwork}
          fixtures={fixtures}
          latestReport={latestReport}
          onReportGenerated={async (report) => {
            setLatestReport(report);
            await refreshHistory();
          }}
        />
      )}

      {activePage === "trusted" && (
        <TrustedProfilesPage profiles={profiles} onRefreshProfiles={refreshProfiles} />
      )}

      {activePage === "history" && (
        <HistoryPage
          assessments={assessments}
          scanHistory={scanHistory}
          onRefreshHistory={refreshHistory}
        />
      )}

      {activePage === "settings" && (
        <SettingsPage
          ports={ports}
          devices={devices}
          mode={mode}
          operatingMode={operatingMode}
          modeStatus={modeStatus}
          switchingMode={switchingMode}
          onSwitchOperatingMode={handleSwitchOperatingMode}
          activeScenario={activeScenario}
          scenarios={scenarios}
          onRefreshPorts={refreshPorts}
          onRefreshState={refreshCoreState}
          onEnableDemo={handleEnableDemo}
          onDisableDemo={handleDisableDemo}
        />
      )}
    </Layout>
  );
};

export default App;
