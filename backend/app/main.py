"""FastAPI REST & WebSocket server for the GhostScan workstation."""

from __future__ import annotations

import asyncio
import hmac
import os
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, Literal, Optional

import anyio
from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .demo_scenarios import (
    build_demo_scenario_data,
    list_demo_scenarios,
    list_safe_fixtures,
    load_safe_fixture_html,
)
from .models import (
    AssessmentRecord,
    DeviceConnectionState,
    DeviceRole,
    PortalAssessment,
    RiskLevel,
    SerialPortInfo,
    TrustedProfile,
    TrustedProfileCreate,
    WifiNetworkAssessment,
    WifiScanAnalysis,
    WifiScanSnapshot,
)
from .portal_analyzer import PortalAnalyzer
from .serial_manager import SerialManager
from .storage import GhostScanStorage
from .wifi_analyzer import VERIFICATION_LABELS, WifiAnalyzer


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _deduplicate_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    output: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            output.append(item)
    return output


class SerialConnectRequest(BaseModel):
    role: DeviceRole
    port: str = Field(min_length=1)
    baudrate: int = Field(default=115200, ge=9600, le=921600)


class SerialDisconnectRequest(BaseModel):
    role: DeviceRole


class ScanIntervalRequest(BaseModel):
    interval_ms: int = Field(ge=2000, le=60000)


class PortalAnalyzeRequest(BaseModel):
    url: str = Field(min_length=1)
    official_domain: Optional[str] = None
    html: Optional[str] = None
    fixture_name: Optional[str] = None


class AssessmentRunRequest(BaseModel):
    bssid: Optional[str] = None
    ssid: Optional[str] = None
    portal_url: Optional[str] = None
    official_domain: Optional[str] = None
    html: Optional[str] = None
    fixture_name: Optional[str] = None
    save_to_history: bool = True


class DemoEnableRequest(BaseModel):
    scenario: Literal["trusted", "lookalike_wifi", "suspicious_portal"]


class WebSocketHub:
    """Manages active /ws/live client connections."""

    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        self._connections.discard(websocket)

    async def broadcast(self, message: dict[str, Any]) -> None:
        stale: list[WebSocket] = []
        for ws in list(self._connections):
            try:
                await ws.send_json(message)
            except Exception:  # noqa: BLE001
                stale.append(ws)
        for ws in stale:
            self._connections.discard(ws)


class AppRuntimeState:
    """In-memory live/demo runtime coordinator for GhostScan."""

    def __init__(
        self,
        storage: GhostScanStorage,
        serial_manager: SerialManager,
        wifi_analyzer: WifiAnalyzer,
        portal_analyzer: PortalAnalyzer,
        owns_storage: bool,
        owns_serial: bool,
    ) -> None:
        self.storage = storage
        self.serial_manager = serial_manager
        self.wifi_analyzer = wifi_analyzer
        self.portal_analyzer = portal_analyzer
        self.owns_storage = owns_storage
        self.owns_serial = owns_serial

        self.mode: Literal["live", "demo"] = "live"
        self.active_demo_scenario: Optional[str] = None
        self.demo_profiles: list[TrustedProfile] = []

        self.latest_snapshot: Optional[WifiScanSnapshot] = None
        self.latest_analysis: Optional[WifiScanAnalysis] = None
        self.latest_portal_assessment: Optional[PortalAssessment] = None
        self.latest_combined_report: Optional[dict[str, Any]] = None
        self.recent_parse_errors: deque[dict[str, Any]] = deque(maxlen=20)

        self.ws_hub = WebSocketHub()
        self.event_loop: Optional[asyncio.AbstractEventLoop] = None

    def active_profiles(self) -> list[TrustedProfile]:
        if self.mode == "demo":
            return self.demo_profiles
        return self.storage.list_trusted_profiles()

    def build_state_sync_payload(self) -> dict[str, Any]:
        return {
            "event": "state_sync",
            "data": {
                "mode": self.mode,
                "active_demo_scenario": self.active_demo_scenario,
                "devices": {
                    role: state.model_dump()
                    for role, state in self.serial_manager.get_all_states().items()
                },
                "latest_snapshot": (
                    self.latest_snapshot.model_dump() if self.latest_snapshot else None
                ),
                "latest_analysis": (
                    self.latest_analysis.model_dump() if self.latest_analysis else None
                ),
                "latest_portal_assessment": (
                    self.latest_portal_assessment.model_dump()
                    if self.latest_portal_assessment
                    else None
                ),
                "latest_combined_report": self.latest_combined_report,
            },
        }

    def reanalyze_current_snapshot(self) -> None:
        if self.latest_snapshot is not None:
            self.latest_analysis = self.wifi_analyzer.analyze_snapshot(
                self.latest_snapshot,
                self.active_profiles(),
            )


def _synthesize_combined_report(
    network_assessment: Optional[WifiNetworkAssessment],
    portal_assessment: Optional[PortalAssessment],
) -> dict[str, Any]:
    """Combine network and portal assessments into a 3-section explainable report."""
    triggering_evidence: list[dict[str, Any]] = []
    missing_evidence: list[str] = []
    recommended_actions: list[str] = []

    if network_assessment is not None:
        for finding in network_assessment.findings:
            if finding.severity in ("MEDIUM", "HIGH"):
                triggering_evidence.append(
                    {
                        "source": "network",
                        "code": finding.code,
                        "severity": finding.severity,
                        "title": finding.title,
                        "description": finding.description,
                    }
                )
        missing_evidence.extend(network_assessment.missing_evidence)
        recommended_actions.extend(network_assessment.recommended_actions)
    else:
        missing_evidence.append("No Wi-Fi network observation was selected for this assessment.")

    if portal_assessment is not None:
        for finding in portal_assessment.findings:
            if finding.severity in ("MEDIUM", "HIGH"):
                triggering_evidence.append(
                    {
                        "source": "portal",
                        "code": finding.code,
                        "severity": finding.severity,
                        "title": finding.title,
                        "description": finding.description,
                    }
                )
        missing_evidence.extend(portal_assessment.missing_evidence)
        recommended_actions.extend(portal_assessment.recommended_actions)
    else:
        missing_evidence.append("No captive portal URL or HTML sample was assessed.")

    levels = [
        item.risk_level
        for item in (network_assessment, portal_assessment)
        if item is not None
    ]

    if not levels or all(lvl == "UNKNOWN" for lvl in levels):
        overall_risk: RiskLevel = "UNKNOWN"
        verification_label = VERIFICATION_LABELS["insufficient_evidence"]
        confidence = "LOW"
        summary = "Insufficient evidence to classify overall risk; provide network or portal evidence."
    elif "HIGH" in levels:
        overall_risk = "HIGH"
        verification_label = VERIFICATION_LABELS["warning_indicators_detected"]
        confidence = "HIGH"
        summary = (
            f"Multiple or high-impact warning indicators ({len(triggering_evidence)} total) "
            "require attention before trusting this network or portal."
        )
    elif "MEDIUM" in levels:
        overall_risk = "MEDIUM"
        verification_label = VERIFICATION_LABELS["warning_indicators_detected"]
        confidence = "MEDIUM"
        summary = (
            f"Warning indicators detected ({len(triggering_evidence)} total) require user "
            "verification prior to login."
        )
    else:
        overall_risk = "LOW"
        if (
            (network_assessment and network_assessment.verification_status == "verified_against_reference")
            or (portal_assessment and portal_assessment.verification_status == "verified_against_reference")
        ):
            verification_label = VERIFICATION_LABELS["verified_against_reference"]
            confidence = "HIGH" if (network_assessment and portal_assessment) else "MEDIUM"
            summary = "No warning indicators were detected, and evaluated attributes match configured references."
        else:
            verification_label = VERIFICATION_LABELS["unverified"]
            confidence = "LOW"
            summary = (
                "No selected warning indicators were identified, though one or more attributes "
                "remain unverified against trusted references."
            )

    return {
        "generated_at": _utc_now_iso(),
        "network_assessment": (
            network_assessment.model_dump() if network_assessment is not None else None
        ),
        "portal_assessment": (
            portal_assessment.model_dump() if portal_assessment is not None else None
        ),
        "overall_assessment": {
            "risk_level": overall_risk,
            "verification_label": verification_label,
            "confidence": confidence,
            "summary": summary,
            "triggering_evidence": triggering_evidence,
            "missing_evidence": _deduplicate_preserve_order(missing_evidence),
            "recommended_actions": _deduplicate_preserve_order(recommended_actions),
            "disclaimer": (
                "Risk indicators highlight observable anomalies or missing verification and do not "
                "prove a malicious attack."
            ),
        },
    }


def create_app(
    storage: Optional[GhostScanStorage] = None,
    serial_manager: Optional[SerialManager] = None,
    portal_analyzer: Optional[PortalAnalyzer] = None,
    admin_token: Optional[str] = None,
) -> FastAPI:
    """Create and wire the FastAPI GhostScan application."""
    env_db_path = os.environ.get("GHOSTSCAN_DB_PATH", "").strip()
    store = (
        storage
        if storage is not None
        else (GhostScanStorage(env_db_path) if env_db_path else GhostScanStorage())
    )
    serial_mgr = serial_manager if serial_manager is not None else SerialManager()
    portal_ana = portal_analyzer if portal_analyzer is not None else PortalAnalyzer()
    wifi_ana = WifiAnalyzer()
    configured_token = (
        admin_token
        if admin_token is not None
        else (os.environ.get("GHOSTSCAN_ADMIN_TOKEN", "").strip() or None)
    )

    runtime = AppRuntimeState(
        storage=store,
        serial_manager=serial_mgr,
        wifi_analyzer=wifi_ana,
        portal_analyzer=portal_ana,
        owns_storage=(storage is None),
        owns_serial=(serial_manager is None),
    )

    def _schedule_broadcast(payload: dict[str, Any]) -> None:
        loop = runtime.event_loop
        if loop is not None and loop.is_running():
            loop.call_soon_threadsafe(
                lambda: asyncio.create_task(runtime.ws_hub.broadcast(payload))
            )

    def _on_serial_event(event: dict[str, Any]) -> None:
        evt_name = event.get("event")
        role = event.get("role")
        data = event.get("data")

        if evt_name == "connection_state":
            _schedule_broadcast({"event": "connection_state", "role": role, "data": data})
            return

        if evt_name == "parse_error":
            runtime.recent_parse_errors.append({"role": role, "at": _utc_now_iso(), **(data or {})})
            _schedule_broadcast({"event": "parse_error", "role": role, "data": data})
            return

        if evt_name == "wifi_scan_snapshot" and isinstance(data, dict):
            if runtime.mode != "live":
                return
            snapshot = WifiScanSnapshot.model_validate(data)
            runtime.storage.save_scan_snapshot(snapshot)
            analysis = runtime.wifi_analyzer.analyze_snapshot(
                snapshot,
                runtime.storage.list_trusted_profiles(),
            )
            runtime.latest_snapshot = snapshot
            runtime.latest_analysis = analysis
            _schedule_broadcast(
                {
                    "event": "wifi_scan_update",
                    "data": {
                        "mode": runtime.mode,
                        "snapshot": snapshot.model_dump(),
                        "analysis": analysis.model_dump(),
                    },
                }
            )
            return

        if evt_name == "protocol_message" and isinstance(data, dict):
            msg_type = data.get("type")
            if msg_type in ("boot", "status", "ack", "error", "ble_adv"):
                _schedule_broadcast({"event": "protocol_message", "role": role, "data": data})

    serial_mgr.add_listener(_on_serial_event)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        runtime.event_loop = asyncio.get_running_loop()
        try:
            yield
        finally:
            runtime.event_loop = None
            serial_mgr.remove_listener(_on_serial_event)
            if runtime.owns_serial:
                serial_mgr.disconnect_all()
            if runtime.owns_storage:
                store.close()

    app = FastAPI(
        title="GhostScan API",
        version="1.0.0",
        description="Hardware-assisted Public Wi-Fi Safety & Captive Portal Risk Assessment System",
        lifespan=lifespan,
    )
    app.state.runtime = runtime

    default_origins = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
    ]
    raw_cors = os.environ.get("GHOSTSCAN_CORS_ORIGINS", "").strip()
    cors_origins = (
        [item.strip() for item in raw_cors.split(",") if item.strip()]
        if raw_cors
        else default_origins
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def _require_hardware_access(request: Request) -> None:
        """Protect hardware control and profile-mutation routes from unauthorized remote access."""
        if configured_token is not None:
            header_token = request.headers.get("x-ghostscan-token", "").strip()
            auth_header = request.headers.get("authorization", "").strip()
            bearer_token = (
                auth_header[7:].strip()
                if auth_header.lower().startswith("bearer ")
                else ""
            )
            supplied = header_token or bearer_token
            if not supplied or not hmac.compare_digest(supplied, configured_token):
                raise HTTPException(
                    status_code=401,
                    detail="Valid X-GhostScan-Token or Bearer token required",
                )
            return

        client_host = request.client.host if request.client else ""
        if client_host not in ("127.0.0.1", "::1", "localhost", "testclient"):
            raise HTTPException(
                status_code=403,
                detail="Remote hardware/admin access requires GHOSTSCAN_ADMIN_TOKEN",
            )

    @app.get("/api/health")
    def get_health() -> dict[str, Any]:
        devices = {
            role: state.model_dump()
            for role, state in runtime.serial_manager.get_all_states().items()
        }
        return {
            "status": "ok",
            "mode": runtime.mode,
            "active_demo_scenario": runtime.active_demo_scenario,
            "devices": devices,
            "latest_scan_at": (
                runtime.latest_snapshot.completed_at if runtime.latest_snapshot else None
            ),
            "trusted_profile_count": len(runtime.active_profiles()),
            "assessment_count": len(runtime.storage.list_assessments(limit=500)),
            "scan_history_count": len(runtime.storage.list_scan_history(limit=500)),
            "recent_parse_errors": list(runtime.recent_parse_errors),
        }

    # ------------------------------------------------------------------
    # Serial Management
    # ------------------------------------------------------------------

    @app.get("/api/serial/ports", response_model=list[SerialPortInfo])
    def list_serial_ports() -> list[SerialPortInfo]:
        return runtime.serial_manager.list_ports()

    @app.get("/api/serial/status")
    def get_serial_status() -> dict[DeviceRole, DeviceConnectionState]:
        return runtime.serial_manager.get_all_states()

    @app.post(
        "/api/serial/connect",
        response_model=DeviceConnectionState,
        dependencies=[Depends(_require_hardware_access)],
    )
    def connect_serial(req: SerialConnectRequest) -> DeviceConnectionState:
        try:
            return runtime.serial_manager.connect(req.role, req.port, baudrate=req.baudrate)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post(
        "/api/serial/disconnect",
        response_model=DeviceConnectionState,
        dependencies=[Depends(_require_hardware_access)],
    )
    def disconnect_serial(req: SerialDisconnectRequest) -> DeviceConnectionState:
        return runtime.serial_manager.disconnect(req.role)

    # ------------------------------------------------------------------
    # Wi-Fi Scanner Control & Telemetry
    # ------------------------------------------------------------------

    @app.post("/api/wifi/scan/start", dependencies=[Depends(_require_hardware_access)])
    async def start_wifi_scan() -> dict[str, Any]:
        if runtime.mode == "demo":
            runtime.reanalyze_current_snapshot()
            return {"ok": True, "mode": "demo", "detail": "Demo mode snapshot refreshed."}
        sent = runtime.serial_manager.start_wifi_scan()
        if not sent:
            return {
                "ok": False,
                "mode": "live",
                "detail": "ESP32 Wi-Fi scanner is not connected.",
            }
        return {"ok": True, "mode": "live", "detail": "START command transmitted to ESP32."}

    @app.post("/api/wifi/scan/stop", dependencies=[Depends(_require_hardware_access)])
    async def stop_wifi_scan() -> dict[str, Any]:
        if runtime.mode == "demo":
            return {"ok": True, "mode": "demo", "detail": "Demo mode active (no hardware scan running)."}
        sent = runtime.serial_manager.stop_wifi_scan()
        if not sent:
            return {
                "ok": False,
                "mode": "live",
                "detail": "ESP32 Wi-Fi scanner is not connected.",
            }
        return {"ok": True, "mode": "live", "detail": "STOP command transmitted to ESP32."}

    @app.post("/api/wifi/scan/refresh", dependencies=[Depends(_require_hardware_access)])
    async def refresh_wifi_scan() -> dict[str, Any]:
        if runtime.mode == "demo":
            runtime.reanalyze_current_snapshot()
            await runtime.ws_hub.broadcast(
                {
                    "event": "wifi_scan_update",
                    "data": {
                        "mode": runtime.mode,
                        "snapshot": (
                            runtime.latest_snapshot.model_dump()
                            if runtime.latest_snapshot
                            else None
                        ),
                        "analysis": (
                            runtime.latest_analysis.model_dump()
                            if runtime.latest_analysis
                            else None
                        ),
                    },
                }
            )
            return {"ok": True, "mode": "demo", "detail": "Demo mode analysis refreshed."}

        sent = runtime.serial_manager.trigger_wifi_scan()
        if not sent:
            return {
                "ok": False,
                "mode": "live",
                "detail": "ESP32 Wi-Fi scanner is not connected.",
            }
        return {"ok": True, "mode": "live", "detail": "SCAN command transmitted to ESP32."}

    @app.post("/api/wifi/scan/interval", dependencies=[Depends(_require_hardware_access)])
    def set_scan_interval(req: ScanIntervalRequest) -> dict[str, Any]:
        sent = runtime.serial_manager.set_wifi_scan_interval(req.interval_ms)
        if not sent:
            return {
                "ok": False,
                "mode": runtime.mode,
                "detail": "ESP32 Wi-Fi scanner is not connected.",
            }
        return {
            "ok": True,
            "mode": runtime.mode,
            "detail": f"INTERVAL:{req.interval_ms} transmitted to ESP32.",
        }

    @app.get("/api/wifi/latest")
    def get_latest_wifi() -> dict[str, Any]:
        return {
            "mode": runtime.mode,
            "active_demo_scenario": runtime.active_demo_scenario,
            "snapshot": runtime.latest_snapshot.model_dump() if runtime.latest_snapshot else None,
            "analysis": runtime.latest_analysis.model_dump() if runtime.latest_analysis else None,
        }

    # ------------------------------------------------------------------
    # Captive Portal Analyzer
    # ------------------------------------------------------------------

    @app.get("/api/portal/fixtures")
    def get_portal_fixtures() -> list[dict[str, str]]:
        return list_safe_fixtures()

    async def _run_portal_assessment(
        url: str,
        official_domain: Optional[str],
        html: Optional[str],
        fixture_name: Optional[str],
    ) -> PortalAssessment:
        if fixture_name:
            try:
                fixture_html = load_safe_fixture_html(fixture_name)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            return runtime.portal_analyzer.analyze_html(
                url=url,
                html=fixture_html,
                official_domain=official_domain,
            )

        if html is not None and html.strip():
            return runtime.portal_analyzer.analyze_html(
                url=url,
                html=html,
                official_domain=official_domain,
            )

        return await anyio.to_thread.run_sync(
            runtime.portal_analyzer.analyze_url,
            url,
            official_domain,
        )

    @app.post("/api/portal/analyze", response_model=PortalAssessment)
    async def analyze_portal(req: PortalAnalyzeRequest) -> PortalAssessment:
        assessment = await _run_portal_assessment(
            url=req.url,
            official_domain=req.official_domain,
            html=req.html,
            fixture_name=req.fixture_name,
        )
        runtime.latest_portal_assessment = assessment
        await runtime.ws_hub.broadcast(
            {"event": "portal_assessed", "data": assessment.model_dump()}
        )
        return assessment

    # ------------------------------------------------------------------
    # Combined Security Assessment
    # ------------------------------------------------------------------

    @app.post("/api/assessment/run")
    async def run_security_assessment(req: AssessmentRunRequest) -> dict[str, Any]:
        network_assessment: Optional[WifiNetworkAssessment] = None
        selected_obs = None

        if runtime.latest_snapshot is not None and (req.bssid or req.ssid):
            target_bssid = req.bssid.strip().upper() if req.bssid else None
            for obs in runtime.latest_snapshot.networks:
                if target_bssid and obs.bssid == target_bssid:
                    selected_obs = obs
                    break
                if not target_bssid and req.ssid is not None and obs.ssid == req.ssid:
                    selected_obs = obs
                    break

            if selected_obs is None:
                raise HTTPException(
                    status_code=404,
                    detail="Selected network was not found in the current Wi-Fi snapshot.",
                )

            network_assessment = runtime.wifi_analyzer.analyze_observation(
                observation=selected_obs,
                trusted_profiles=runtime.active_profiles(),
                peer_observations=runtime.latest_snapshot.networks,
            )

        official_domain = req.official_domain
        if (
            not official_domain
            and network_assessment is not None
            and network_assessment.matched_profile_id is not None
        ):
            for prof in runtime.active_profiles():
                if prof.id == network_assessment.matched_profile_id:
                    official_domain = prof.official_portal_domain
                    break

        portal_assessment: Optional[PortalAssessment] = None
        if req.portal_url and req.portal_url.strip():
            portal_assessment = await _run_portal_assessment(
                url=req.portal_url,
                official_domain=official_domain,
                html=req.html,
                fixture_name=req.fixture_name,
            )
            runtime.latest_portal_assessment = portal_assessment

        report = _synthesize_combined_report(network_assessment, portal_assessment)
        runtime.latest_combined_report = report

        record: Optional[AssessmentRecord] = None
        if req.save_to_history:
            record = runtime.storage.save_assessment(
                target_ssid=selected_obs.ssid if selected_obs else req.ssid,
                target_bssid=selected_obs.bssid if selected_obs else req.bssid,
                portal_url=portal_assessment.final_url if portal_assessment else req.portal_url,
                overall_risk=report["overall_assessment"]["risk_level"],
                summary=report["overall_assessment"]["summary"],
                report=report,
            )
            await runtime.ws_hub.broadcast(
                {
                    "event": "assessment_created",
                    "data": {"record": record.model_dump(), "report": report},
                }
            )

        return {
            "record": record.model_dump() if record is not None else None,
            "report": report,
        }

    # ------------------------------------------------------------------
    # Trusted Profiles CRUD
    # ------------------------------------------------------------------

    @app.get("/api/trusted-profiles", response_model=list[TrustedProfile])
    def get_trusted_profiles() -> list[TrustedProfile]:
        return runtime.storage.list_trusted_profiles()

    @app.post(
        "/api/trusted-profiles",
        response_model=TrustedProfile,
        status_code=201,
        dependencies=[Depends(_require_hardware_access)],
    )
    def create_trusted_profile(payload: TrustedProfileCreate) -> TrustedProfile:
        created = runtime.storage.create_trusted_profile(payload)
        if runtime.mode == "live":
            runtime.reanalyze_current_snapshot()
        return created

    @app.put(
        "/api/trusted-profiles/{profile_id}",
        response_model=TrustedProfile,
        dependencies=[Depends(_require_hardware_access)],
    )
    def update_trusted_profile(
        profile_id: int,
        payload: TrustedProfileCreate,
    ) -> TrustedProfile:
        updated = runtime.storage.update_trusted_profile(profile_id, payload)
        if updated is None:
            raise HTTPException(status_code=404, detail="Trusted profile not found")
        if runtime.mode == "live":
            runtime.reanalyze_current_snapshot()
        return updated

    @app.delete(
        "/api/trusted-profiles/{profile_id}",
        dependencies=[Depends(_require_hardware_access)],
    )
    def delete_trusted_profile(profile_id: int) -> dict[str, bool]:
        deleted = runtime.storage.delete_trusted_profile(profile_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Trusted profile not found")
        if runtime.mode == "live":
            runtime.reanalyze_current_snapshot()
        return {"deleted": True}

    # ------------------------------------------------------------------
    # History
    # ------------------------------------------------------------------

    @app.get("/api/history/scans", response_model=list[WifiScanSnapshot])
    def get_scan_history(limit: int = 50) -> list[WifiScanSnapshot]:
        return runtime.storage.list_scan_history(limit=max(1, min(limit, 200)))

    @app.get("/api/history/assessments", response_model=list[AssessmentRecord])
    def get_assessment_history(limit: int = 50) -> list[AssessmentRecord]:
        return runtime.storage.list_assessments(limit=max(1, min(limit, 200)))

    @app.get("/api/history/assessments/{assessment_id}", response_model=AssessmentRecord)
    def get_assessment_detail(assessment_id: int) -> AssessmentRecord:
        record = runtime.storage.get_assessment(assessment_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Assessment record not found")
        return record

    # ------------------------------------------------------------------
    # Controlled Demo Mode
    # ------------------------------------------------------------------

    @app.get("/api/demo/scenarios")
    def get_demo_scenarios() -> list[dict[str, Any]]:
        return list_demo_scenarios()

    @app.post("/api/demo/enable")
    async def enable_demo_mode(req: DemoEnableRequest) -> dict[str, Any]:
        meta, profiles, snapshot = build_demo_scenario_data(req.scenario)
        runtime.mode = "demo"
        runtime.active_demo_scenario = req.scenario
        runtime.demo_profiles = profiles
        runtime.latest_snapshot = snapshot
        runtime.latest_analysis = runtime.wifi_analyzer.analyze_snapshot(snapshot, profiles)
        runtime.storage.save_scan_snapshot(snapshot)

        # Also evaluate the scenario's controlled portal fixture so Overview/Portal has immediate context
        fixture_html = load_safe_fixture_html(meta["default_fixture_name"])
        portal_res = runtime.portal_analyzer.analyze_html(
            url=meta["default_portal_url"],
            html=fixture_html,
            official_domain=meta["default_official_domain"],
        )
        runtime.latest_portal_assessment = portal_res

        await runtime.ws_hub.broadcast(runtime.build_state_sync_payload())
        return {
            "mode": runtime.mode,
            "scenario": meta,
            "demo_profiles": [p.model_dump() for p in profiles],
            "snapshot": snapshot.model_dump(),
            "analysis": runtime.latest_analysis.model_dump(),
            "portal_assessment": portal_res.model_dump(),
        }

    @app.post("/api/demo/disable")
    async def disable_demo_mode() -> dict[str, Any]:
        runtime.mode = "live"
        runtime.active_demo_scenario = None
        runtime.demo_profiles = []
        hw_snapshot = runtime.serial_manager.get_latest_wifi_snapshot()
        runtime.latest_snapshot = hw_snapshot
        if hw_snapshot is not None:
            runtime.latest_analysis = runtime.wifi_analyzer.analyze_snapshot(
                hw_snapshot,
                runtime.storage.list_trusted_profiles(),
            )
        else:
            runtime.latest_analysis = None
        runtime.latest_portal_assessment = None
        runtime.latest_combined_report = None

        await runtime.ws_hub.broadcast(runtime.build_state_sync_payload())
        return {
            "mode": runtime.mode,
            "active_demo_scenario": None,
            "snapshot": hw_snapshot.model_dump() if hw_snapshot else None,
            "analysis": (
                runtime.latest_analysis.model_dump() if runtime.latest_analysis else None
            ),
        }

    # ------------------------------------------------------------------
    # Live WebSocket Stream
    # ------------------------------------------------------------------

    @app.websocket("/ws/live")
    async def websocket_live(websocket: WebSocket) -> None:
        await runtime.ws_hub.connect(websocket)
        try:
            await websocket.send_json(runtime.build_state_sync_payload())
            while True:
                msg = await websocket.receive_text()
                if msg.strip().upper() == "PING":
                    await websocket.send_json({"event": "pong", "at": _utc_now_iso()})
        except WebSocketDisconnect:
            runtime.ws_hub.disconnect(websocket)
        except Exception:  # noqa: BLE001
            runtime.ws_hub.disconnect(websocket)

    return app


app = create_app()
