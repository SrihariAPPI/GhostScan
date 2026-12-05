export type DeviceRole = "esp32_wifi" | "esp32_c6_ble";

export type OperatingMode = "laptop_only" | "microcontroller";

export type AdapterStatusState =
  | "available"
  | "scanning"
  | "unavailable"
  | "permission_denied"
  | "unsupported"
  | "error";

export type ConnectionStatus =
  | "disconnected"
  | "connecting"
  | "connected"
  | "reconnecting"
  | "error";

export type RiskLevel = "LOW" | "MEDIUM" | "HIGH" | "UNKNOWN";

export type FindingSeverity = "INFO" | "LOW" | "MEDIUM" | "HIGH";

export type VerificationStatus =
  | "verified_against_reference"
  | "unverified"
  | "warning_indicators_detected"
  | "insufficient_evidence";

export type NavPage =
  | "overview"
  | "scanner"
  | "portal"
  | "assessment"
  | "trusted"
  | "history"
  | "settings";

export interface SerialPortInfo {
  device: string;
  description: string;
  hwid: string;
  vid?: number | null;
  pid?: number | null;
  manufacturer?: string | null;
}

export interface DeviceConnectionState {
  role: DeviceRole;
  port: string | null;
  baudrate: number;
  status: ConnectionStatus;
  last_error: string | null;
  connected_at: string | null;
  last_message_at: string | null;
  messages_received: number;
  parse_errors: number;
  reconnect_attempts: number;
  fw_version: string | null;
  scanning_enabled: boolean | null;
  scan_interval_ms: number | null;
}

export interface ParseErrorEntry {
  role: DeviceRole;
  at: string;
  reason: string;
  detail: string;
  raw_line: string;
}

export interface AdapterStatus {
  adapter: string;
  available: boolean;
  status: AdapterStatusState;
  detail: string | null;
  error: string | null;
  last_checked_at: string | null;
}

export interface ModeStatusSnapshot {
  operating_mode: OperatingMode;
  deployment_mode: "local" | "cloud";
  active_source: string;
  scanning_active: boolean;
  last_successful_scan_at: string | null;
  laptop_wifi: AdapterStatus;
  laptop_ble: AdapterStatus;
  esp32_wifi: DeviceConnectionState;
  esp32_c6_ble: DeviceConnectionState;
  remote_agent_connected?: boolean;
  remote_agent_last_seen_at?: string | null;
  errors: string[];
}

export interface NormalizedObservation {
  observation_id: string;
  timestamp: string;
  source_mode: "laptop_only" | "microcontroller" | "demo";
  source_device: string;
  observation_type: "wifi" | "ble";
  ssid_or_name: string | null;
  bssid_or_address: string | null;
  rssi: number | null;
  channel: number | null;
  security_type: string | null;
  service_uuids: string[] | null;
  manufacturer_data: Record<string, unknown> | null;
}

export interface LatestObservationsResponse {
  mode: "live" | "demo";
  operating_mode: OperatingMode;
  active_source: string;
  wifi: NormalizedObservation[];
  ble: NormalizedObservation[];
  wifi_count: number;
  ble_count: number;
}

export interface BleAdvertisementObservation {
  rssi: number;
  adv_type: string;
  service_uuids: string[];
  manufacturer_id: string | null;
  observed_at: string;
  scan_id: number;
}

export interface BleScanSummary {
  scan_id: number;
  started_at: string;
  completed_at: string;
  duration_ms: number;
  adv_count: number;
  manufacturer_counts: Record<string, number>;
  service_uuid_counts: Record<string, number>;
  rssi_min: number | null;
  rssi_max: number | null;
  observations: BleAdvertisementObservation[];
}

export interface BleLatestResponse {
  operating_mode: OperatingMode;
  device: DeviceConnectionState;
  laptop_ble: AdapterStatus;
  summary: BleScanSummary | null;
  observations: NormalizedObservation[];
}

export interface HealthResponse {
  status: string;
  deployment_mode?: "local" | "cloud";
  hardware_available?: boolean;
  mode: "live" | "demo";
  operating_mode?: OperatingMode;
  mode_status?: ModeStatusSnapshot;
  active_demo_scenario: string | null;
  devices: Record<DeviceRole, DeviceConnectionState>;
  latest_scan_at: string | null;
  trusted_profile_count: number;
  assessment_count: number;
  scan_history_count: number;
  recent_parse_errors: ParseErrorEntry[];
}

export interface WifiObservation {
  ssid: string;
  bssid: string;
  rssi: number;
  channel: number;
  auth: string;
  hidden: boolean;
  observed_at: string;
  scan_id: number;
}

export interface WifiScanSnapshot {
  scan_id: number;
  started_at: string;
  completed_at: string;
  duration_ms: number;
  ap_count: number;
  networks: WifiObservation[];
  source: "hardware" | "laptop" | "demo";
  source_mode?: "laptop_only" | "microcontroller" | "demo" | null;
  source_device?: string | null;
}

export interface AssessmentFinding {
  code: string;
  severity: FindingSeverity;
  title: string;
  description: string;
  evidence: Record<string, unknown>;
  explanation: string;
  suggested_action: string;
}

export interface WifiNetworkAssessment {
  observation: WifiObservation;
  risk_level: RiskLevel;
  verification_status: VerificationStatus;
  verification_label: string;
  matched_profile_id: number | null;
  matched_profile_name: string | null;
  match_type: "exact_ssid" | "lookalike_ssid" | "none";
  similarity_score: number | null;
  confidence: "LOW" | "MEDIUM" | "HIGH";
  summary: string;
  disclaimer: string;
  findings: AssessmentFinding[];
  missing_evidence: string[];
  recommended_actions: string[];
}

export interface WifiScanAnalysis {
  scan_id: number;
  analyzed_at: string;
  total_networks: number;
  risk_counts: Record<RiskLevel, number>;
  assessments: WifiNetworkAssessment[];
}

export interface WifiLatestResponse {
  mode: "live" | "demo";
  active_demo_scenario: string | null;
  snapshot: WifiScanSnapshot | null;
  analysis: WifiScanAnalysis | null;
}

export interface RedirectHop {
  url: string;
  domain: string;
  status_code: number;
  uses_https: boolean;
}

export interface FormFieldSummary {
  category: string;
  input_type: string;
  name: string | null;
  label: string | null;
  sensitive: boolean;
}

export interface PortalFormSummary {
  action: string | null;
  resolved_action_url: string | null;
  method: string;
  submits_over_http: boolean;
  cross_domain_action: boolean;
  hidden_field_count: number;
  visible_fields: FormFieldSummary[];
}

export interface PortalAssessment {
  submitted_url: string;
  final_url: string;
  domain: string;
  official_domain: string | null;
  uses_https: boolean;
  initial_https: boolean;
  https_downgrade: boolean;
  status_code: number | null;
  page_title: string | null;
  redirect_chain: RedirectHop[];
  domain_verification_status: VerificationStatus;
  domain_verification_label: string;
  risk_level: RiskLevel;
  verification_status: VerificationStatus;
  verification_label: string;
  confidence: "LOW" | "MEDIUM" | "HIGH";
  summary: string;
  disclaimer: string;
  visible_field_categories: string[];
  sensitive_field_categories: string[];
  forms: PortalFormSummary[];
  findings: AssessmentFinding[];
  missing_evidence: string[];
  recommended_actions: string[];
  analysis_mode: "live_http" | "offline_html" | "blocked";
  blocked_reason: string | null;
  truncated: boolean;
}

export interface TrustedProfileCreate {
  name: string;
  ssid: string;
  expected_bssids: string[];
  expected_auth_modes: string[];
  official_portal_domain: string | null;
  notes: string;
}

export interface TrustedProfile extends TrustedProfileCreate {
  id: number;
  created_at: string;
  updated_at: string;
}

export interface TriggeringEvidenceItem {
  source: "network" | "portal";
  code: string;
  severity: FindingSeverity;
  title: string;
  description: string;
}

export interface OverallAssessmentSection {
  risk_level: RiskLevel;
  verification_label: string;
  confidence: "LOW" | "MEDIUM" | "HIGH";
  summary: string;
  triggering_evidence: TriggeringEvidenceItem[];
  missing_evidence: string[];
  recommended_actions: string[];
  disclaimer: string;
}

export interface CombinedAssessmentReport {
  generated_at: string;
  network_assessment: WifiNetworkAssessment | null;
  portal_assessment: PortalAssessment | null;
  overall_assessment: OverallAssessmentSection;
}

export interface AssessmentRecord {
  id: number;
  created_at: string;
  target_ssid: string | null;
  target_bssid: string | null;
  portal_url: string | null;
  overall_risk: RiskLevel;
  summary: string;
  report: CombinedAssessmentReport;
}

export interface DemoScenarioInfo {
  id: "trusted" | "lookalike_wifi" | "suspicious_portal";
  label: string;
  description: string;
  default_portal_url: string;
  default_official_domain: string;
  default_fixture_name: string;
}

export interface SafeFixtureInfo {
  name: string;
  title: string;
  suggested_url: string;
  official_domain: string;
  description: string;
}

export interface WsEvent {
  event: string;
  role?: DeviceRole;
  data?: unknown;
}
