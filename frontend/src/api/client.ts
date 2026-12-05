import type {
  AssessmentRecord,
  BleLatestResponse,
  CombinedAssessmentReport,
  DemoScenarioInfo,
  DeviceConnectionState,
  DeviceRole,
  HealthResponse,
  LatestObservationsResponse,
  ModeStatusSnapshot,
  OperatingMode,
  PortalAssessment,
  SafeFixtureInfo,
  SerialPortInfo,
  TrustedProfile,
  TrustedProfileCreate,
  WifiLatestResponse,
  WifiScanSnapshot,
  WsEvent,
} from "../types/ghostscan";
import { standaloneDemo } from "./standaloneDemo";

const RAW_API_BASE = (import.meta.env.VITE_API_BASE_URL ?? "").trim().replace(/\/+$/, "");
const RAW_WS_BASE = (import.meta.env.VITE_WS_BASE_URL ?? "").trim().replace(/\/+$/, "");
const ADMIN_TOKEN_STORAGE_KEY = "ghostscan.session_admin_token";

export function isStandaloneStaticMode(): boolean {
  return !import.meta.env.DEV && RAW_API_BASE.length === 0;
}

export function getConfiguredApiBaseUrl(): string {
  return RAW_API_BASE;
}

export function getSessionAdminToken(): string {
  try {
    return window.sessionStorage.getItem(ADMIN_TOKEN_STORAGE_KEY) ?? "";
  } catch {
    return "";
  }
}

export function setSessionAdminToken(token: string): void {
  try {
    const trimmed = token.trim();
    if (trimmed) {
      window.sessionStorage.setItem(ADMIN_TOKEN_STORAGE_KEY, trimmed);
    } else {
      window.sessionStorage.removeItem(ADMIN_TOKEN_STORAGE_KEY);
    }
  } catch {
    // ignore sessionStorage restrictions
  }
}

function buildApiUrl(path: string): string {
  return RAW_API_BASE ? `${RAW_API_BASE}${path}` : path;
}

function buildWsUrl(): string {
  if (RAW_WS_BASE) {
    return RAW_WS_BASE.endsWith("/ws/live") ? RAW_WS_BASE : `${RAW_WS_BASE}/ws/live`;
  }
  if (RAW_API_BASE) {
    const wsOrigin = RAW_API_BASE.replace(/^http:\/\//i, "ws://").replace(/^https:\/\//i, "wss://");
    return `${wsOrigin}/ws/live`;
  }
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}/ws/live`;
}

function isNetworkUnavailableError(err: unknown): boolean {
  if (err instanceof TypeError) {
    return true;
  }
  if (err instanceof Error) {
    return /^HTTP (502|503|504)$/.test(err.message);
  }
  return false;
}

async function withOfflineFallback<T>(remoteCall: () => Promise<T>, fallback: () => T): Promise<T> {
  if (isStandaloneStaticMode()) {
    return fallback();
  }
  try {
    return await remoteCall();
  } catch (err) {
    if (isNetworkUnavailableError(err)) {
      return fallback();
    }
    throw err;
  }
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getSessionAdminToken();
  const res = await fetch(buildApiUrl(path), {
    headers: {
      "Content-Type": "application/json",
      ...(token ? { "X-GhostScan-Token": token } : {}),
      ...(init?.headers ?? {}),
    },
    ...init,
  });

  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const payload = (await res.json()) as { detail?: unknown };
      if (typeof payload.detail === "string") {
        detail = payload.detail;
      } else if (payload.detail !== undefined) {
        detail = JSON.stringify(payload.detail);
      }
    } catch {
      // ignore non-json error bodies
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

export const api = {
  getHealth: async (): Promise<HealthResponse> =>
    isStandaloneStaticMode() ? standaloneDemo.getHealth() : requestJson<HealthResponse>("/api/health"),

  getModeStatus: async (): Promise<ModeStatusSnapshot> =>
    withOfflineFallback(
      () => requestJson<ModeStatusSnapshot>("/api/mode/status"),
      () => standaloneDemo.getModeStatus(),
    ),

  switchMode: async (
    mode: OperatingMode,
    clear_observations = true,
  ): Promise<ModeStatusSnapshot> =>
    withOfflineFallback(
      () =>
        requestJson<ModeStatusSnapshot>("/api/mode/switch", {
          method: "POST",
          body: JSON.stringify({ mode, clear_observations }),
        }),
      () => standaloneDemo.switchMode(mode, clear_observations),
    ),

  getLatestObservations: async (): Promise<LatestObservationsResponse> =>
    withOfflineFallback(
      () => requestJson<LatestObservationsResponse>("/api/observations/latest"),
      () => standaloneDemo.getLatestObservations(),
    ),

  getLatestBle: async (): Promise<BleLatestResponse> =>
    withOfflineFallback(
      () => requestJson<BleLatestResponse>("/api/ble/latest"),
      () => standaloneDemo.getLatestBle(),
    ),

  refreshBleScan: async () =>
    isStandaloneStaticMode()
      ? {
          ok: false,
          detail: "BLE scanning requires the local Python backend or local hardware agent.",
        }
      : requestJson<{ ok: boolean; detail: string; operating_mode?: OperatingMode }>(
          "/api/ble/scan/refresh",
          { method: "POST" },
        ),

  listSerialPorts: async (): Promise<SerialPortInfo[]> =>
    isStandaloneStaticMode() ? [] : requestJson<SerialPortInfo[]>("/api/serial/ports"),

  getSerialStatus: async (): Promise<Record<DeviceRole, DeviceConnectionState>> =>
    isStandaloneStaticMode()
      ? standaloneDemo.getHealth().devices
      : requestJson<Record<DeviceRole, DeviceConnectionState>>("/api/serial/status"),

  connectSerial: async (
    role: DeviceRole,
    port: string,
    baudrate = 115200,
  ): Promise<DeviceConnectionState> => {
    if (isStandaloneStaticMode()) {
      throw new Error(
        "USB serial hardware requires the local Python backend (set VITE_API_BASE_URL).",
      );
    }
    return requestJson<DeviceConnectionState>("/api/serial/connect", {
      method: "POST",
      body: JSON.stringify({ role, port, baudrate }),
    });
  },

  disconnectSerial: async (role: DeviceRole): Promise<DeviceConnectionState> => {
    if (isStandaloneStaticMode()) {
      throw new Error("USB serial hardware requires the local Python backend.");
    }
    return requestJson<DeviceConnectionState>("/api/serial/disconnect", {
      method: "POST",
      body: JSON.stringify({ role }),
    });
  },

  startWifiScan: async () =>
    isStandaloneStaticMode()
      ? {
          ok: false,
          mode: standaloneDemo.getHealth().mode,
          detail: "No local hardware backend configured; use Demo Mode or run Python backend locally.",
        }
      : requestJson<{ ok: boolean; mode: string; detail: string }>("/api/wifi/scan/start", {
          method: "POST",
        }),

  stopWifiScan: async () =>
    isStandaloneStaticMode()
      ? {
          ok: false,
          mode: standaloneDemo.getHealth().mode,
          detail: "No local hardware backend configured.",
        }
      : requestJson<{ ok: boolean; mode: string; detail: string }>("/api/wifi/scan/stop", {
          method: "POST",
        }),

  refreshWifiScan: async () =>
    isStandaloneStaticMode()
      ? {
          ok: standaloneDemo.getHealth().mode === "demo",
          mode: standaloneDemo.getHealth().mode,
          detail:
            standaloneDemo.getHealth().mode === "demo"
              ? "Demo mode snapshot active."
              : "Connect local Python backend or activate Demo Mode.",
        }
      : requestJson<{ ok: boolean; mode: string; detail: string }>("/api/wifi/scan/refresh", {
          method: "POST",
        }),

  setScanInterval: async (interval_ms: number) =>
    isStandaloneStaticMode()
      ? {
          ok: false,
          mode: standaloneDemo.getHealth().mode,
          detail: "Scan interval configuration requires a connected local Python backend.",
        }
      : requestJson<{ ok: boolean; mode: string; detail: string }>("/api/wifi/scan/interval", {
          method: "POST",
          body: JSON.stringify({ interval_ms }),
        }),

  getLatestWifi: async (): Promise<WifiLatestResponse> =>
    isStandaloneStaticMode()
      ? standaloneDemo.getLatestWifi()
      : requestJson<WifiLatestResponse>("/api/wifi/latest"),

  listPortalFixtures: async (): Promise<SafeFixtureInfo[]> =>
    withOfflineFallback(
      () => requestJson<SafeFixtureInfo[]>("/api/portal/fixtures"),
      () => standaloneDemo.listPortalFixtures(),
    ),

  analyzePortal: async (payload: {
    url: string;
    official_domain?: string | null;
    html?: string | null;
    fixture_name?: string | null;
  }): Promise<PortalAssessment> => {
    if (isStandaloneStaticMode()) {
      return standaloneDemo.analyzePortal(payload);
    }
    try {
      return await requestJson<PortalAssessment>("/api/portal/analyze", {
        method: "POST",
        body: JSON.stringify(payload),
      });
    } catch (err) {
      if ((payload.fixture_name || payload.html) && isNetworkUnavailableError(err)) {
        return standaloneDemo.analyzePortal(payload);
      }
      throw err;
    }
  },

  runAssessment: async (payload: {
    bssid?: string | null;
    ssid?: string | null;
    portal_url?: string | null;
    official_domain?: string | null;
    html?: string | null;
    fixture_name?: string | null;
    save_to_history?: boolean;
  }): Promise<{ record: AssessmentRecord | null; report: CombinedAssessmentReport }> =>
    isStandaloneStaticMode()
      ? standaloneDemo.runAssessment(payload)
      : requestJson<{ record: AssessmentRecord | null; report: CombinedAssessmentReport }>(
          "/api/assessment/run",
          {
            method: "POST",
            body: JSON.stringify(payload),
          },
        ),

  listTrustedProfiles: async (): Promise<TrustedProfile[]> =>
    isStandaloneStaticMode()
      ? standaloneDemo.listTrustedProfiles()
      : requestJson<TrustedProfile[]>("/api/trusted-profiles"),

  createTrustedProfile: async (payload: TrustedProfileCreate): Promise<TrustedProfile> =>
    isStandaloneStaticMode()
      ? standaloneDemo.createTrustedProfile(payload)
      : requestJson<TrustedProfile>("/api/trusted-profiles", {
          method: "POST",
          body: JSON.stringify(payload),
        }),

  updateTrustedProfile: async (
    id: number,
    payload: TrustedProfileCreate,
  ): Promise<TrustedProfile> =>
    isStandaloneStaticMode()
      ? standaloneDemo.updateTrustedProfile(id, payload)
      : requestJson<TrustedProfile>(`/api/trusted-profiles/${id}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        }),

  deleteTrustedProfile: async (id: number): Promise<{ deleted: boolean }> =>
    isStandaloneStaticMode()
      ? standaloneDemo.deleteTrustedProfile(id)
      : requestJson<{ deleted: boolean }>(`/api/trusted-profiles/${id}`, {
          method: "DELETE",
        }),

  listScanHistory: async (limit = 50): Promise<WifiScanSnapshot[]> =>
    isStandaloneStaticMode()
      ? standaloneDemo.listScanHistory()
      : requestJson<WifiScanSnapshot[]>(`/api/history/scans?limit=${limit}`),

  listAssessmentHistory: async (limit = 50): Promise<AssessmentRecord[]> =>
    isStandaloneStaticMode()
      ? standaloneDemo.listAssessmentHistory()
      : requestJson<AssessmentRecord[]>(`/api/history/assessments?limit=${limit}`),

  listDemoScenarios: async (): Promise<DemoScenarioInfo[]> =>
    withOfflineFallback(
      () => requestJson<DemoScenarioInfo[]>("/api/demo/scenarios"),
      () => standaloneDemo.listDemoScenarios(),
    ),

  enableDemoMode: async (scenario: DemoScenarioInfo["id"]) =>
    withOfflineFallback(
      () =>
        requestJson<{
          mode: "demo";
          scenario: DemoScenarioInfo;
          snapshot: WifiScanSnapshot;
          analysis: WifiLatestResponse["analysis"];
          portal_assessment: PortalAssessment;
        }>("/api/demo/enable", {
          method: "POST",
          body: JSON.stringify({ scenario }),
        }),
      () => standaloneDemo.enableDemoMode(scenario),
    ),

  disableDemoMode: async () =>
    withOfflineFallback(
      () =>
        requestJson<{
          mode: "live";
          active_demo_scenario: null;
          snapshot: WifiScanSnapshot | null;
          analysis: WifiLatestResponse["analysis"];
        }>("/api/demo/disable", { method: "POST" }),
      () => standaloneDemo.disableDemoMode(),
    ),
};

export function createLiveSocket(
  onEvent: (event: WsEvent) => void,
  onStatusChange: (connected: boolean) => void,
): () => void {
  if (isStandaloneStaticMode()) {
    onStatusChange(false);
    return () => {};
  }

  let ws: WebSocket | null = null;
  let closedByUser = false;
  let retryTimer: number | null = null;
  let pingTimer: number | null = null;

  const connect = () => {
    if (closedByUser) return;
    ws = new WebSocket(buildWsUrl());
    ws.onopen = () => {
      onStatusChange(true);
      pingTimer = window.setInterval(() => {
        if (ws && ws.readyState === WebSocket.OPEN) {
          ws.send("PING");
        }
      }, 20000);
    };

    ws.onmessage = (evt) => {
      try {
        const parsed = JSON.parse(evt.data) as WsEvent;
        onEvent(parsed);
      } catch {
        // ignore malformed frames
      }
    };

    ws.onclose = () => {
      onStatusChange(false);
      if (pingTimer !== null) {
        window.clearInterval(pingTimer);
        pingTimer = null;
      }
      if (!closedByUser) {
        retryTimer = window.setTimeout(connect, 2000);
      }
    };

    ws.onerror = () => {
      ws?.close();
    };
  };

  connect();

  return () => {
    closedByUser = true;
    if (retryTimer !== null) window.clearTimeout(retryTimer);
    if (pingTimer !== null) window.clearInterval(pingTimer);
    ws?.close();
  };
}
