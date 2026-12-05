"""Pydantic v2 models for the GhostScan ghostscan.v1 protocol and domain data."""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator

DeviceRole = Literal["esp32_wifi", "esp32_c6_ble"]
ConnectionStatus = Literal[
    "disconnected",
    "connecting",
    "connected",
    "reconnecting",
    "error",
]
RiskLevel = Literal["LOW", "MEDIUM", "HIGH", "UNKNOWN"]
OperatingMode = Literal["laptop_only", "microcontroller"]
AdapterStatusState = Literal[
    "available",
    "scanning",
    "unavailable",
    "permission_denied",
    "unsupported",
    "error",
]

_MAC_RE = re.compile(r"^[0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5}$")


def normalize_bssid(value: str) -> str:
    """Validate colon-separated MAC address format and normalize to uppercase."""
    cleaned = value.strip()
    if not _MAC_RE.match(cleaned):
        raise ValueError(f"Invalid BSSID MAC format: {value!r}")
    return cleaned.upper()


class _ProtocolBase(BaseModel):
    """Common fields shared by all ghostscan.v1 serial JSONL messages."""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    schema_version: Literal["ghostscan.v1"] = Field(alias="schema")
    device: DeviceRole
    uptime_ms: int = Field(ge=0)


class BootMessage(_ProtocolBase):
    """Device boot announcement emitted after UART and radio initialization."""

    type: Literal["boot"]
    fw_version: str
    scan_interval_ms: int = Field(ge=0)
    scanning_enabled: bool
    passive: bool


class WifiScanStartMessage(_ProtocolBase):
    """Bracket start message for a passive Wi-Fi scan cycle."""

    device: Literal["esp32_wifi"]
    type: Literal["wifi_scan_start"]
    scan_id: int = Field(ge=1)
    passive: bool


class WifiApMessage(_ProtocolBase):
    """Single observed Wi-Fi access point emitted during a scan cycle."""

    device: Literal["esp32_wifi"]
    type: Literal["wifi_ap"]
    scan_id: int = Field(ge=1)
    ssid: str
    bssid: str
    rssi: int = Field(ge=-127, le=0)
    channel: int = Field(ge=0, le=200)
    auth: str
    hidden: bool

    @field_validator("bssid")
    @classmethod
    def _validate_bssid(cls, value: str) -> str:
        return normalize_bssid(value)


class WifiScanEndMessage(_ProtocolBase):
    """Bracket end message summarizing a completed Wi-Fi scan cycle."""

    device: Literal["esp32_wifi"]
    type: Literal["wifi_scan_end"]
    scan_id: int = Field(ge=1)
    ap_count: int = Field(ge=0)
    duration_ms: int = Field(ge=0)


class StatusMessage(_ProtocolBase):
    """Scanner configuration and counter report in response to STATUS."""

    type: Literal["status"]
    fw_version: str
    scanning_enabled: bool
    scan_interval_ms: int = Field(ge=0)
    scan_seq: int = Field(ge=0)
    last_ap_count: int = Field(ge=0)


class AckMessage(_ProtocolBase):
    """Command acknowledgment emitted in response to host control commands."""

    type: Literal["ack"]
    command: str
    ok: bool
    scan_interval_ms: Optional[int] = Field(default=None, ge=0)
    error: Optional[str] = None


class PongMessage(_ProtocolBase):
    """Liveness response to PING command."""

    type: Literal["pong"]


class ErrorMessage(_ProtocolBase):
    """Device-reported error (scan failure or serial framing error)."""

    type: Literal["error"]
    code: str
    detail: Union[int, str]
    scan_id: Optional[int] = Field(default=None, ge=0)


class BleScanStartMessage(_ProtocolBase):
    """Bracket start message for a passive BLE scan cycle (ESP32-C6)."""

    device: Literal["esp32_c6_ble"]
    type: Literal["ble_scan_start"]
    scan_id: int = Field(ge=1)
    passive: bool


class BleAdvMessage(_ProtocolBase):
    """Passive BLE advertisement metadata (non-tracking, no MAC or personal IDs)."""

    device: Literal["esp32_c6_ble"]
    type: Literal["ble_adv"]
    scan_id: Optional[int] = Field(default=None, ge=1)
    rssi: int = Field(ge=-127, le=0)
    adv_type: str = "UNKNOWN"
    service_uuids: list[str] = Field(default_factory=list)
    manufacturer_id: Optional[str] = None
    local_name: Optional[str] = None


class BleScanEndMessage(_ProtocolBase):
    """Bracket end message summarizing a completed passive BLE scan cycle."""

    device: Literal["esp32_c6_ble"]
    type: Literal["ble_scan_end"]
    scan_id: int = Field(ge=1)
    adv_count: int = Field(ge=0)
    duration_ms: int = Field(ge=0)


ProtocolMessage = Annotated[
    Union[
        BootMessage,
        WifiScanStartMessage,
        WifiApMessage,
        WifiScanEndMessage,
        StatusMessage,
        AckMessage,
        PongMessage,
        ErrorMessage,
        BleScanStartMessage,
        BleAdvMessage,
        BleScanEndMessage,
    ],
    Field(discriminator="type"),
]

PROTOCOL_ADAPTER: TypeAdapter[ProtocolMessage] = TypeAdapter(ProtocolMessage)


class SerialPortInfo(BaseModel):
    """Enumerated host serial port metadata."""

    device: str
    description: str = ""
    hwid: str = ""
    vid: Optional[int] = None
    pid: Optional[int] = None
    manufacturer: Optional[str] = None


class DeviceConnectionState(BaseModel):
    """Live runtime connection and telemetry counters for one serial device role."""

    role: DeviceRole
    port: Optional[str] = None
    baudrate: int = 115200
    status: ConnectionStatus = "disconnected"
    last_error: Optional[str] = None
    connected_at: Optional[str] = None
    last_message_at: Optional[str] = None
    messages_received: int = 0
    parse_errors: int = 0
    reconnect_attempts: int = 0
    fw_version: Optional[str] = None
    scanning_enabled: Optional[bool] = None
    scan_interval_ms: Optional[int] = None


class WifiObservation(BaseModel):
    """Normalized Wi-Fi AP observation assembled from serial telemetry."""

    ssid: str
    bssid: str
    rssi: int
    channel: int
    auth: str
    hidden: bool
    observed_at: str
    scan_id: int

    @field_validator("bssid")
    @classmethod
    def _validate_bssid(cls, value: str) -> str:
        return normalize_bssid(value)


class WifiScanSnapshot(BaseModel):
    """Complete Wi-Fi scan cycle snapshot."""

    scan_id: int
    started_at: str
    completed_at: str
    duration_ms: int
    ap_count: int
    networks: list[WifiObservation] = Field(default_factory=list)
    source: Literal["hardware", "laptop", "demo"] = "hardware"
    source_mode: Optional[Literal["laptop_only", "microcontroller", "demo"]] = None
    source_device: Optional[str] = None


class BleAdvertisementObservation(BaseModel):
    """Non-tracking passive BLE advertisement metadata (omits MACs and personal names)."""

    rssi: int
    adv_type: str
    service_uuids: list[str] = Field(default_factory=list)
    manufacturer_id: Optional[str] = None
    observed_at: str
    scan_id: int


class BleScanSummary(BaseModel):
    """Aggregate summary of a passive BLE scan cycle from ESP32-C6."""

    scan_id: int
    started_at: str
    completed_at: str
    duration_ms: int
    adv_count: int
    manufacturer_counts: dict[str, int] = Field(default_factory=dict)
    service_uuid_counts: dict[str, int] = Field(default_factory=dict)
    rssi_min: Optional[int] = None
    rssi_max: Optional[int] = None
    observations: list[BleAdvertisementObservation] = Field(default_factory=list)


class TrustedProfileCreate(BaseModel):
    """Input payload for creating or updating a trusted Wi-Fi network profile."""

    name: str = Field(min_length=1, max_length=120)
    ssid: str = Field(min_length=1, max_length=64)
    expected_bssids: list[str] = Field(default_factory=list)
    expected_auth_modes: list[str] = Field(default_factory=list)
    official_portal_domain: Optional[str] = None
    notes: str = ""

    @field_validator("name", "ssid", mode="before")
    @classmethod
    def _strip_required_text(cls, value: str) -> str:
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("expected_bssids")
    @classmethod
    def _normalize_bssids(cls, values: list[str]) -> list[str]:
        normalized: list[str] = []
        seen: set[str] = set()
        for item in values:
            mac = normalize_bssid(item)
            if mac not in seen:
                seen.add(mac)
                normalized.append(mac)
        return normalized

    @field_validator("expected_auth_modes")
    @classmethod
    def _normalize_auth_modes(cls, values: list[str]) -> list[str]:
        normalized: list[str] = []
        seen: set[str] = set()
        for item in values:
            cleaned = item.strip().upper()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                normalized.append(cleaned)
        return normalized

    @field_validator("official_portal_domain")
    @classmethod
    def _normalize_domain(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip().lower().rstrip(".")
        return cleaned or None


class TrustedProfile(TrustedProfileCreate):
    """Stored trusted network profile with database identity and timestamps."""

    id: int
    created_at: str
    updated_at: str


class AssessmentRecord(BaseModel):
    """Stored assessment history entry."""

    id: int
    created_at: str
    target_ssid: Optional[str] = None
    target_bssid: Optional[str] = None
    portal_url: Optional[str] = None
    overall_risk: RiskLevel
    summary: str
    report: dict[str, Any] = Field(default_factory=dict)


FindingSeverity = Literal["INFO", "LOW", "MEDIUM", "HIGH"]
VerificationStatus = Literal[
    "verified_against_reference",
    "unverified",
    "warning_indicators_detected",
    "insufficient_evidence",
]


class AssessmentFinding(BaseModel):
    """Explainable finding item with supporting evidence and suggested user action."""

    code: str
    severity: FindingSeverity
    title: str
    description: str
    evidence: dict[str, Any] = Field(default_factory=dict)
    explanation: str
    suggested_action: str


class WifiNetworkAssessment(BaseModel):
    """Non-accusatory Wi-Fi risk assessment for a single observed access point."""

    observation: WifiObservation
    risk_level: RiskLevel
    verification_status: VerificationStatus
    verification_label: str
    matched_profile_id: Optional[int] = None
    matched_profile_name: Optional[str] = None
    match_type: Literal["exact_ssid", "lookalike_ssid", "none"] = "none"
    similarity_score: Optional[float] = None
    confidence: Literal["LOW", "MEDIUM", "HIGH"]
    summary: str
    disclaimer: str = (
        "Risk indicators highlight anomalies requiring verification and do not prove an attack."
    )
    findings: list[AssessmentFinding] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    recommended_actions: list[str] = Field(default_factory=list)


class WifiScanAnalysis(BaseModel):
    """Aggregated Wi-Fi risk analysis across all access points in a scan snapshot."""

    scan_id: int
    analyzed_at: str
    total_networks: int
    risk_counts: dict[RiskLevel, int]
    assessments: list[WifiNetworkAssessment] = Field(default_factory=list)


class RedirectHop(BaseModel):
    """Single HTTP redirect hop observed during captive portal inspection."""

    url: str
    domain: str
    status_code: int
    uses_https: bool


class FormFieldSummary(BaseModel):
    """Categorized visible HTML form input without storing any user values."""

    category: str
    input_type: str
    name: Optional[str] = None
    label: Optional[str] = None
    sensitive: bool = False


class PortalFormSummary(BaseModel):
    """Summary of an HTML form found in a captive portal response."""

    action: Optional[str] = None
    resolved_action_url: Optional[str] = None
    method: str = "GET"
    submits_over_http: bool = False
    cross_domain_action: bool = False
    hidden_field_count: int = 0
    visible_fields: list[FormFieldSummary] = Field(default_factory=list)


class PortalAssessment(BaseModel):
    """Evidence-based captive portal assessment report."""

    submitted_url: str
    final_url: str
    domain: str
    official_domain: Optional[str] = None
    uses_https: bool
    initial_https: bool
    https_downgrade: bool = False
    status_code: Optional[int] = None
    page_title: Optional[str] = None
    redirect_chain: list[RedirectHop] = Field(default_factory=list)
    domain_verification_status: VerificationStatus
    domain_verification_label: str
    risk_level: RiskLevel
    verification_status: VerificationStatus
    verification_label: str
    confidence: Literal["LOW", "MEDIUM", "HIGH"]
    summary: str
    disclaimer: str = (
        "Portal indicators highlight observable technical and form anomalies and do not prove malicious intent."
    )
    visible_field_categories: list[str] = Field(default_factory=list)
    sensitive_field_categories: list[str] = Field(default_factory=list)
    forms: list[PortalFormSummary] = Field(default_factory=list)
    findings: list[AssessmentFinding] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    recommended_actions: list[str] = Field(default_factory=list)
    analysis_mode: Literal["live_http", "offline_html", "blocked"]
    blocked_reason: Optional[str] = None
    truncated: bool = False


class NormalizedObservation(BaseModel):
    """Unified passive wireless observation shared across Laptop-Only and Microcontroller modes."""

    observation_id: str
    timestamp: str
    source_mode: Literal["laptop_only", "microcontroller", "demo"]
    source_device: str
    observation_type: Literal["wifi", "ble"]
    ssid_or_name: Optional[str] = None
    bssid_or_address: Optional[str] = None
    rssi: Optional[int] = None
    channel: Optional[int] = None
    security_type: Optional[str] = None
    service_uuids: Optional[list[str]] = None
    manufacturer_data: Optional[dict[str, Any]] = None


class AdapterStatus(BaseModel):
    """Availability and diagnostic status of a laptop wireless adapter."""

    adapter: str
    available: bool
    status: AdapterStatusState
    detail: Optional[str] = None
    error: Optional[str] = None
    last_checked_at: Optional[str] = None


class ModeStatusSnapshot(BaseModel):
    """Authoritative runtime status across Operating Modes and all hardware/adapter sources."""

    operating_mode: OperatingMode
    deployment_mode: Literal["local", "cloud"]
    active_source: str
    scanning_active: bool
    last_successful_scan_at: Optional[str] = None
    laptop_wifi: AdapterStatus
    laptop_ble: AdapterStatus
    esp32_wifi: DeviceConnectionState
    esp32_c6_ble: DeviceConnectionState
    remote_agent_connected: bool = False
    remote_agent_last_seen_at: Optional[str] = None
    errors: list[str] = Field(default_factory=list)


class BleIngestRequest(BaseModel):
    """Payload forwarded by the local hardware agent for cloud BLE ingest."""

    summary: BleScanSummary
    operating_mode: Optional[OperatingMode] = None
    source_device: Optional[str] = None


class AgentStatusIngest(BaseModel):
    """Heartbeat and adapter status forwarded by a remote/local hardware agent."""

    operating_mode: OperatingMode
    scanning_active: bool = False
    active_source: Optional[str] = None
    last_successful_scan_at: Optional[str] = None
    laptop_wifi: Optional[AdapterStatus] = None
    laptop_ble: Optional[AdapterStatus] = None
    esp32_wifi: Optional[DeviceConnectionState] = None
    esp32_c6_ble: Optional[DeviceConnectionState] = None
    errors: list[str] = Field(default_factory=list)
    reported_at: Optional[str] = None


def wifi_snapshot_to_normalized(
    snapshot: WifiScanSnapshot,
    source_mode: Optional[Literal["laptop_only", "microcontroller", "demo"]] = None,
    source_device: Optional[str] = None,
) -> list[NormalizedObservation]:
    """Convert a WifiScanSnapshot into deduplicated NormalizedObservation records."""
    resolved_mode: Literal["laptop_only", "microcontroller", "demo"] = (
        source_mode
        or snapshot.source_mode
        or (
            "demo"
            if snapshot.source == "demo"
            else ("laptop_only" if snapshot.source == "laptop" else "microcontroller")
        )
    )
    resolved_device = (
        source_device
        or snapshot.source_device
        or (
            "demo_simulator"
            if resolved_mode == "demo"
            else ("laptop_wifi_adapter" if resolved_mode == "laptop_only" else "esp32_wifi")
        )
    )

    dedup: dict[str, WifiObservation] = {}
    for obs in snapshot.networks:
        existing = dedup.get(obs.bssid)
        if existing is None or obs.rssi > existing.rssi:
            dedup[obs.bssid] = obs

    normalized: list[NormalizedObservation] = []
    for obs in sorted(dedup.values(), key=lambda item: (-item.rssi, item.ssid.lower(), item.bssid)):
        normalized.append(
            NormalizedObservation(
                observation_id=f"wifi:{resolved_mode}:{obs.scan_id}:{obs.bssid}",
                timestamp=obs.observed_at,
                source_mode=resolved_mode,
                source_device=resolved_device,
                observation_type="wifi",
                ssid_or_name=None if obs.hidden or not obs.ssid else obs.ssid,
                bssid_or_address=obs.bssid,
                rssi=obs.rssi,
                channel=obs.channel,
                security_type=obs.auth,
                service_uuids=None,
                manufacturer_data=None,
            )
        )
    return normalized


def ble_summary_to_normalized(
    summary: BleScanSummary,
    source_mode: Literal["laptop_only", "microcontroller", "demo"] = "microcontroller",
    source_device: str = "esp32_c6_ble",
) -> list[NormalizedObservation]:
    """Convert a BleScanSummary into NormalizedObservation records (respecting nullable fields)."""
    normalized: list[NormalizedObservation] = []
    for idx, obs in enumerate(summary.observations):
        mfg_dict = (
            {"company_id": obs.manufacturer_id}
            if obs.manufacturer_id is not None
            else None
        )
        normalized.append(
            NormalizedObservation(
                observation_id=f"ble:{source_mode}:{obs.scan_id}:{idx}",
                timestamp=obs.observed_at,
                source_mode=source_mode,
                source_device=source_device,
                observation_type="ble",
                ssid_or_name=None,
                bssid_or_address=None,
                rssi=obs.rssi,
                channel=None,
                security_type=obs.adv_type,
                service_uuids=list(obs.service_uuids) if obs.service_uuids else None,
                manufacturer_data=mfg_dict,
            )
        )
    return normalized
