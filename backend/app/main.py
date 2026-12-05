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
from .laptop_ble_scanner import LaptopBleScanner
from .laptop_wifi_scanner import LaptopWifiScanner
from .mode_manager import ModeManager
from .models import (
    AgentStatusIngest,
    AssessmentRecord,
    BleIngestRequest,
    BleScanSummary,
    DeviceConnectionState,
    DeviceRole,
    ModeStatusSnapshot,
    NormalizedObservation,
    OperatingMode,
    PortalAssessment,
    SerialPortInfo,
    TrustedProfile,
    TrustedProfileCreate,
    WifiNetworkAssessment,
    WifiScanAnalysis,
    WifiScanSnapshot,
    wifi_snapshot_to_normalized,
)
from .portal_analyzer import PortalAnalyzer
from .risk_engine import RiskEngine
from .serial_manager import SerialManager
from .storage import GhostScanStorage, StorageBackend
from .wifi_analyzer import WifiAnalyzer


def _resolve_deployment_mode(explicit: Optional[Literal["local", "cloud"]]) -> Literal["local", "cloud"]:
    if explicit in ("local", "cloud"):
        return explicit
    env_mode = os.environ.get("GHOSTSCAN_DEPLOYMENT_MODE", "").strip().lower()
    if env_mode in ("local", "cloud"):
        return env_mode  # type: ignore[return-value]
    if os.environ.get("RENDER", "").strip().lower() == "true":
        return "cloud"
    return "local"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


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


def _resolve_operating_mode(explicit: Optional[OperatingMode]) -> OperatingMode:
    if explicit in ("laptop_only", "microcontroller"):
        return explicit
    env_mode = os.environ.get("GHOSTSCAN_OPERATING_MODE", "").strip().lower()
    if env_mode in ("laptop_only", "microcontroller"):
        return env_mode  # type: ignore[return-value]
    return "microcontroller"


class DemoEnableRequest(BaseModel):
    scenario: Literal["trusted", "lookalike_wifi", "suspicious_portal"]


class ModeSwitchRequest(BaseModel):
    mode: OperatingMode
    clear_observations: bool = True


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
        storage: StorageBackend,
        serial_manager: SerialManager,
        wifi_analyzer: WifiAnalyzer,
        portal_analyzer: PortalAnalyzer,
        risk_engine: RiskEngine,
        deployment_mode: Literal["local", "cloud"],
        owns_storage: bool,
        owns_serial: bool,
    ) -> None:
        self.storage = storage
        self.serial_manager = serial_manager
        self.wifi_analyzer = wifi_analyzer
        self.portal_analyzer = portal_analyzer
        self.risk_engine = risk_engine
        self.deployment_mode: Literal["local", "cloud"] = deployment_mode
        self.owns_storage = owns_storage
        self.owns_serial = owns_serial

        self.mode: Literal["live", "demo"] = "live"
        self.active_demo_scenario: Optional[str] = None
        self.demo_profiles: list[TrustedProfile] = []

        self.latest_snapshot: Optional[WifiScanSnapshot] = None
        self.latest_analysis: Optional[WifiScanAnalysis] = None
        self.latest_ble_summary: Optional[BleScanSummary] = None
        self.latest_wifi_observations: list[NormalizedObservation] = []
        self.latest_ble_observations: list[NormalizedObservation] = []
        self.latest_portal_assessment: Optional[PortalAssessment] = None
        self.latest_combined_report: Optional[dict[str, Any]] = None
        self.recent_parse_errors: deque[dict[str, Any]] = deque(maxlen=20)
        self.mode_manager: Optional[ModeManager] = None

        self.ws_hub = WebSocketHub()
        self.event_loop: Optional[asyncio.AbstractEventLoop] = None

    def active_profiles(self) -> list[TrustedProfile]:
        if self.mode == "demo":
            return self.demo_profiles
        return self.storage.list_trusted_profiles()

    def clear_live_observations(self) -> None:
        if self.mode == "live":
            self.latest_snapshot = None
            self.latest_analysis = None
            self.latest_ble_summary = None
            self.latest_combined_report = None
        self.latest_wifi_observations = []
        self.latest_ble_observations = []

    def build_state_sync_payload(self) -> dict[str, Any]:
        mode_status = self.mode_manager.get_status() if self.mode_manager else None
        return {
            "event": "state_sync",
            "data": {
                "mode": self.mode,
                "operating_mode": (
                    mode_status.operating_mode if mode_status else "microcontroller"
                ),
                "mode_status": mode_status.model_dump() if mode_status else None,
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
                "latest_ble_summary": (
                    self.latest_ble_summary.model_dump() if self.latest_ble_summary else None
                ),
                "latest_observations": {
                    "wifi": [o.model_dump() for o in self.latest_wifi_observations],
                    "ble": [o.model_dump() for o in self.latest_ble_observations],
                },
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


def create_app(
    storage: Optional[StorageBackend] = None,
    serial_manager: Optional[SerialManager] = None,
    portal_analyzer: Optional[PortalAnalyzer] = None,
    admin_token: Optional[str] = None,
    deployment_mode: Optional[Literal["local", "cloud"]] = None,
    cors_origins: Optional[list[str]] = None,
    laptop_wifi_scanner: Optional[LaptopWifiScanner] = None,
    laptop_ble_scanner: Optional[LaptopBleScanner] = None,
    default_operating_mode: Optional[OperatingMode] = None,
    wifi_scan_interval: float = 4.0,
    ble_scan_interval: float = 5.0,
    ble_scan_duration: float = 3.0,
) -> FastAPI:
    """Create and wire the FastAPI GhostScan application."""
    resolved_mode = _resolve_deployment_mode(deployment_mode)
    resolved_operating_mode = _resolve_operating_mode(default_operating_mode)
    env_db_path = os.environ.get("GHOSTSCAN_DB_PATH", "").strip()
    store: StorageBackend = (
        storage
        if storage is not None
        else (GhostScanStorage(env_db_path) if env_db_path else GhostScanStorage())
    )
    serial_mgr = serial_manager if serial_manager is not None else SerialManager()
    portal_ana = portal_analyzer if portal_analyzer is not None else PortalAnalyzer()
    wifi_ana = WifiAnalyzer()
    risk_eng = RiskEngine()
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
        risk_engine=risk_eng,
        deployment_mode=resolved_mode,
        owns_storage=(storage is None),
        owns_serial=(serial_manager is None),
    )

    async def _ingest_wifi_async(
        snapshot: WifiScanSnapshot,
        normalized: list[NormalizedObservation],
    ) -> None:
        if runtime.mode != "live":
            return
        runtime.storage.save_scan_snapshot(snapshot)
        analysis = runtime.wifi_analyzer.analyze_snapshot(
            snapshot,
            runtime.storage.list_trusted_profiles(),
        )
        runtime.latest_snapshot = snapshot
        runtime.latest_analysis = analysis
        runtime.latest_wifi_observations = normalized
        if runtime.mode_manager is not None:
            runtime.mode_manager.mark_scan_activity(snapshot.completed_at)
        await runtime.ws_hub.broadcast(
            {
                "event": "wifi_scan_update",
                "data": {
                    "mode": runtime.mode,
                    "operating_mode": (
                        runtime.mode_manager.operating_mode
                        if runtime.mode_manager
                        else resolved_operating_mode
                    ),
                    "snapshot": snapshot.model_dump(),
                    "analysis": analysis.model_dump(),
                    "observations": [o.model_dump() for o in normalized],
                },
            }
        )

    async def _ingest_ble_async(
        summary: BleScanSummary,
        normalized: list[NormalizedObservation],
    ) -> None:
        runtime.latest_ble_summary = summary
        runtime.latest_ble_observations = normalized
        if runtime.mode_manager is not None:
            runtime.mode_manager.mark_scan_activity(summary.completed_at)
        await runtime.ws_hub.broadcast(
            {
                "event": "ble_scan_update",
                "data": {
                    **summary.model_dump(),
                    "operating_mode": (
                        runtime.mode_manager.operating_mode
                        if runtime.mode_manager
                        else resolved_operating_mode
                    ),
                    "observations": [o.model_dump() for o in normalized],
                },
            }
        )

    async def _broadcast_mode_state(snapshot: ModeStatusSnapshot) -> None:
        await runtime.ws_hub.broadcast(
            {"event": "mode_state", "data": snapshot.model_dump()}
        )

    mode_mgr = ModeManager(
        initial_mode=resolved_operating_mode,
        deployment_mode=resolved_mode,
        serial_manager=serial_mgr,
        laptop_wifi_scanner=laptop_wifi_scanner,
        laptop_ble_scanner=laptop_ble_scanner,
        on_wifi_snapshot=_ingest_wifi_async,
        on_ble_summary=_ingest_ble_async,
        on_mode_state_changed=_broadcast_mode_state,
        on_clear_observations=runtime.clear_live_observations,
        wifi_scan_interval=wifi_scan_interval,
        ble_scan_interval=ble_scan_interval,
        ble_scan_duration=ble_scan_duration,
    )
    runtime.mode_manager = mode_mgr

    def _schedule_broadcast(payload: dict[str, Any]) -> None:
        loop = runtime.event_loop
        if loop is not None and loop.is_running():
            loop.call_soon_threadsafe(
                lambda: asyncio.create_task(runtime.ws_hub.broadcast(payload))
            )

    def _schedule_coro(coro_factory: Any) -> None:
        loop = runtime.event_loop
        if loop is not None and loop.is_running():
            loop.call_soon_threadsafe(lambda: asyncio.create_task(coro_factory()))

    def _on_serial_event(event: dict[str, Any]) -> None:
        evt_name = event.get("event")
        role = event.get("role")
        data = event.get("data")

        if evt_name == "connection_state":
            _schedule_broadcast({"event": "connection_state", "role": role, "data": data})
            _schedule_broadcast(
                {"event": "mode_state", "data": mode_mgr.get_status().model_dump()}
            )
            return

        if evt_name == "parse_error":
            runtime.recent_parse_errors.append({"role": role, "at": _utc_now_iso(), **(data or {})})
            _schedule_broadcast({"event": "parse_error", "role": role, "data": data})
            return

        if evt_name == "wifi_scan_snapshot" and isinstance(data, dict):
            if runtime.mode != "live" or mode_mgr.operating_mode != "microcontroller":
                return
            snapshot = WifiScanSnapshot.model_validate(data).model_copy(
                update={
                    "source": "hardware",
                    "source_mode": "microcontroller",
                    "source_device": "esp32_wifi",
                }
            )
            normalized = mode_mgr.normalize_wifi(
                snapshot, mode="microcontroller", source_device="esp32_wifi"
            )
            mode_mgr.mark_scan_activity(snapshot.completed_at)
            if runtime.event_loop is not None and runtime.event_loop.is_running():
                _schedule_coro(lambda: _ingest_wifi_async(snapshot, normalized))
            else:
                runtime.storage.save_scan_snapshot(snapshot)
                analysis = runtime.wifi_analyzer.analyze_snapshot(
                    snapshot,
                    runtime.storage.list_trusted_profiles(),
                )
                runtime.latest_snapshot = snapshot
                runtime.latest_analysis = analysis
                runtime.latest_wifi_observations = normalized
            return

        if evt_name == "ble_scan_summary" and isinstance(data, dict):
            if mode_mgr.operating_mode != "microcontroller":
                return
            summary = BleScanSummary.model_validate(data)
            normalized = mode_mgr.normalize_ble(
                summary, mode="microcontroller", source_device="esp32_c6_ble"
            )
            mode_mgr.mark_scan_activity(summary.completed_at)
            if runtime.event_loop is not None and runtime.event_loop.is_running():
                _schedule_coro(lambda: _ingest_ble_async(summary, normalized))
            else:
                runtime.latest_ble_summary = summary
                runtime.latest_ble_observations = normalized
            return

        if evt_name == "protocol_message" and isinstance(data, dict):
            msg_type = data.get("type")
            if msg_type in ("boot", "status", "ack", "error", "ble_adv"):
                _schedule_broadcast({"event": "protocol_message", "role": role, "data": data})

    serial_mgr.add_listener(_on_serial_event)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        runtime.event_loop = asyncio.get_running_loop()
        if runtime.deployment_mode == "local":
            await mode_mgr.probe_hardware()
        try:
            yield
        finally:
            await mode_mgr.shutdown()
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
    resolved_cors_origins = (
        cors_origins
        if cors_origins is not None
        else (
            [item.strip() for item in raw_cors.split(",") if item.strip()]
            if raw_cors
            else default_origins
        )
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_cors_origins,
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

        if runtime.deployment_mode == "cloud":
            raise HTTPException(
                status_code=403,
                detail="GHOSTSCAN_ADMIN_TOKEN must be configured for cloud administrative endpoints",
            )

        client_host = request.client.host if request.client else ""
        if client_host not in ("127.0.0.1", "::1", "localhost", "testclient"):
            raise HTTPException(
                status_code=403,
                detail="Remote hardware/admin access requires GHOSTSCAN_ADMIN_TOKEN",
            )

    def _require_local_hardware_mode() -> None:
        """Reject direct USB serial access when running in cloud deployment mode."""
        if runtime.deployment_mode == "cloud":
            raise HTTPException(
                status_code=403,
                detail=(
                    "USB serial hardware access is disabled in cloud mode. Run GhostScan locally "
                    "for direct ESP32 access or use the local hardware agent."
                ),
            )

    @app.get("/")
    def get_root() -> dict[str, Any]:
        return {
            "service": "GhostScan API",
            "status": "ok",
            "deployment_mode": runtime.deployment_mode,
            "health": "/api/health",
        }

    @app.get("/api/health")
    def get_health() -> dict[str, Any]:
        devices = {
            role: state.model_dump()
            for role, state in runtime.serial_manager.get_all_states().items()
        }
        mode_status = mode_mgr.get_status()
        return {
            "status": "ok",
            "deployment_mode": runtime.deployment_mode,
            "hardware_available": runtime.deployment_mode == "local",
            "storage_backend": "sqlite",
            "storage_ephemeral": runtime.deployment_mode == "cloud",
            "mode": runtime.mode,
            "operating_mode": mode_status.operating_mode,
            "mode_status": mode_status.model_dump(),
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
    # Dual Operating Mode Coordination & Unified Observations
    # ------------------------------------------------------------------

    @app.get("/api/mode/status", response_model=ModeStatusSnapshot)
    def get_mode_status() -> ModeStatusSnapshot:
        return mode_mgr.get_status()

    @app.post(
        "/api/mode/switch",
        response_model=ModeStatusSnapshot,
        dependencies=[Depends(_require_hardware_access)],
    )
    async def switch_operating_mode(req: ModeSwitchRequest) -> ModeStatusSnapshot:
        snapshot = await mode_mgr.switch_mode(
            req.mode,
            clear_observations=req.clear_observations,
        )
        if req.clear_observations and runtime.mode == "live":
            await runtime.ws_hub.broadcast(runtime.build_state_sync_payload())
        return snapshot

    @app.get("/api/observations/latest")
    def get_latest_observations() -> dict[str, Any]:
        status = mode_mgr.get_status()
        return {
            "mode": runtime.mode,
            "operating_mode": status.operating_mode,
            "active_source": status.active_source,
            "wifi": [o.model_dump() for o in runtime.latest_wifi_observations],
            "ble": [o.model_dump() for o in runtime.latest_ble_observations],
            "wifi_count": len(runtime.latest_wifi_observations),
            "ble_count": len(runtime.latest_ble_observations),
        }

    # ------------------------------------------------------------------
    # Serial Management (Local Workstation Mode Only)
    # ------------------------------------------------------------------

    @app.get("/api/serial/ports", response_model=list[SerialPortInfo])
    def list_serial_ports() -> list[SerialPortInfo]:
        if runtime.deployment_mode == "cloud":
            return []
        return runtime.serial_manager.list_ports()

    @app.get("/api/serial/status")
    def get_serial_status() -> dict[DeviceRole, DeviceConnectionState]:
        return runtime.serial_manager.get_all_states()

    @app.post(
        "/api/serial/connect",
        response_model=DeviceConnectionState,
        dependencies=[Depends(_require_hardware_access), Depends(_require_local_hardware_mode)],
    )
    def connect_serial(req: SerialConnectRequest) -> DeviceConnectionState:
        if mode_mgr.operating_mode != "microcontroller":
            raise HTTPException(
                status_code=409,
                detail="Switch to Microcontroller Mode before connecting ESP32 serial hardware.",
            )
        try:
            return runtime.serial_manager.connect(req.role, req.port, baudrate=req.baudrate)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post(
        "/api/serial/disconnect",
        response_model=DeviceConnectionState,
        dependencies=[Depends(_require_hardware_access), Depends(_require_local_hardware_mode)],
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
        if runtime.deployment_mode == "cloud":
            return {
                "ok": False,
                "mode": "live",
                "operating_mode": mode_mgr.operating_mode,
                "detail": "Cloud deployment cannot scan local wireless hardware. Run hardware_agent.py locally or enable Demo Mode.",
            }
        try:
            status = await mode_mgr.start_scanning()
        except RuntimeError as exc:
            return {
                "ok": False,
                "mode": "live",
                "operating_mode": mode_mgr.operating_mode,
                "detail": str(exc),
                "mode_status": mode_mgr.get_status().model_dump(),
            }
        return {
            "ok": True,
            "mode": "live",
            "operating_mode": status.operating_mode,
            "detail": (
                "Laptop Wi-Fi + Bluetooth passive scanning started."
                if status.operating_mode == "laptop_only"
                else "START command transmitted to connected ESP32 hardware."
            ),
            "mode_status": status.model_dump(),
        }

    @app.post("/api/wifi/scan/stop", dependencies=[Depends(_require_hardware_access)])
    async def stop_wifi_scan() -> dict[str, Any]:
        if runtime.mode == "demo":
            return {"ok": True, "mode": "demo", "detail": "Demo mode active (no hardware scan running)."}
        if runtime.deployment_mode == "cloud":
            return {
                "ok": False,
                "mode": "live",
                "operating_mode": mode_mgr.operating_mode,
                "detail": "Cloud deployment has no local wireless hardware attached.",
            }
        was_micro = mode_mgr.operating_mode == "microcontroller"
        wifi_connected = runtime.serial_manager.get_state("esp32_wifi").status == "connected"
        status = await mode_mgr.stop_scanning()
        if was_micro and not wifi_connected:
            return {
                "ok": False,
                "mode": "live",
                "operating_mode": status.operating_mode,
                "detail": "ESP32 Wi-Fi scanner is not connected.",
                "mode_status": status.model_dump(),
            }
        return {
            "ok": True,
            "mode": "live",
            "operating_mode": status.operating_mode,
            "detail": (
                "Laptop passive scanning stopped."
                if status.operating_mode == "laptop_only"
                else "STOP command transmitted to ESP32."
            ),
            "mode_status": status.model_dump(),
        }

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

        if runtime.deployment_mode == "cloud":
            return {
                "ok": False,
                "mode": "live",
                "operating_mode": mode_mgr.operating_mode,
                "detail": "Cloud deployment cannot scan local wireless hardware. Run hardware_agent.py locally or enable Demo Mode.",
            }

        try:
            res = await mode_mgr.refresh_wifi_once()
        except RuntimeError as exc:
            return {
                "ok": False,
                "mode": "live",
                "operating_mode": mode_mgr.operating_mode,
                "detail": str(exc),
            }

        if mode_mgr.operating_mode == "laptop_only":
            adapter_status = res.get("adapter_status") or {}
            return {
                "ok": bool(res.get("triggered")),
                "mode": "live",
                "operating_mode": "laptop_only",
                "detail": adapter_status.get("error")
                or adapter_status.get("detail")
                or "Laptop Wi-Fi scan completed.",
                "adapter_status": adapter_status,
            }

        return {"ok": True, "mode": "live", "operating_mode": "microcontroller", "detail": "SCAN command transmitted to ESP32."}

    @app.post(
        "/api/wifi/scan/interval",
        dependencies=[Depends(_require_hardware_access), Depends(_require_local_hardware_mode)],
    )
    def set_scan_interval(req: ScanIntervalRequest) -> dict[str, Any]:
        if mode_mgr.operating_mode != "microcontroller":
            raise HTTPException(
                status_code=409,
                detail="Scan interval command applies only in Microcontroller Mode.",
            )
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
            "operating_mode": mode_mgr.operating_mode,
            "active_demo_scenario": runtime.active_demo_scenario,
            "snapshot": runtime.latest_snapshot.model_dump() if runtime.latest_snapshot else None,
            "analysis": runtime.latest_analysis.model_dump() if runtime.latest_analysis else None,
            "observations": [o.model_dump() for o in runtime.latest_wifi_observations],
        }

    @app.post(
        "/api/hardware/ingest/wifi",
        dependencies=[Depends(_require_hardware_access)],
    )
    async def ingest_hardware_wifi_snapshot(snapshot: WifiScanSnapshot) -> dict[str, Any]:
        """Protected endpoint allowing an authenticated local hardware agent to push real Wi-Fi scans."""
        resolved_source: Literal["hardware", "laptop", "demo"] = (
            "laptop" if snapshot.source == "laptop" else "hardware"
        )
        inferred_mode: OperatingMode = (
            "laptop_only"
            if (snapshot.source_mode == "laptop_only" or resolved_source == "laptop")
            else "microcontroller"
        )
        resolved_device = snapshot.source_device or (
            "laptop_wifi_adapter" if inferred_mode == "laptop_only" else "esp32_wifi"
        )
        normalized_snapshot = snapshot.model_copy(
            update={
                "source": resolved_source,
                "source_mode": inferred_mode,
                "source_device": resolved_device,
            }
        )
        normalized_obs = mode_mgr.normalize_wifi(
            normalized_snapshot,
            mode=inferred_mode,
            source_device=resolved_device,
        )
        if runtime.mode == "live":
            await _ingest_wifi_async(normalized_snapshot, normalized_obs)
            analysis = runtime.latest_analysis
        else:
            runtime.storage.save_scan_snapshot(normalized_snapshot)
            analysis = runtime.wifi_analyzer.analyze_snapshot(
                normalized_snapshot,
                runtime.storage.list_trusted_profiles(),
            )
        return {
            "ok": True,
            "scan_id": normalized_snapshot.scan_id,
            "ap_count": normalized_snapshot.ap_count,
            "operating_mode": inferred_mode,
            "risk_counts": analysis.risk_counts if analysis else {},
        }

    @app.post(
        "/api/hardware/ingest/ble",
        dependencies=[Depends(_require_hardware_access)],
    )
    async def ingest_hardware_ble_summary(payload: BleIngestRequest) -> dict[str, Any]:
        """Protected endpoint allowing an authenticated local hardware agent to push BLE observations."""
        inferred_mode: OperatingMode = payload.operating_mode or mode_mgr.operating_mode
        resolved_device = payload.source_device or (
            "laptop_ble_adapter" if inferred_mode == "laptop_only" else "esp32_c6_ble"
        )
        normalized_obs = mode_mgr.normalize_ble(
            payload.summary,
            mode=inferred_mode,
            source_device=resolved_device,
        )
        await _ingest_ble_async(payload.summary, normalized_obs)
        return {
            "ok": True,
            "scan_id": payload.summary.scan_id,
            "adv_count": payload.summary.adv_count,
            "operating_mode": inferred_mode,
        }

    @app.post(
        "/api/hardware/ingest/status",
        response_model=ModeStatusSnapshot,
        dependencies=[Depends(_require_hardware_access)],
    )
    async def ingest_hardware_agent_status(payload: AgentStatusIngest) -> ModeStatusSnapshot:
        """Protected heartbeat endpoint reporting local hardware agent adapter & microcontroller status."""
        return await mode_mgr.apply_remote_agent_status(payload)

    # ------------------------------------------------------------------
    # BLE Observation Control & Telemetry (Laptop-Only or ESP32-C6)
    # ------------------------------------------------------------------

    @app.get("/api/ble/latest")
    def get_latest_ble() -> dict[str, Any]:
        status = mode_mgr.get_status()
        return {
            "operating_mode": status.operating_mode,
            "device": status.esp32_c6_ble.model_dump(),
            "laptop_ble": status.laptop_ble.model_dump(),
            "summary": (
                runtime.latest_ble_summary.model_dump()
                if runtime.latest_ble_summary
                else None
            ),
            "observations": [o.model_dump() for o in runtime.latest_ble_observations],
        }

    @app.post(
        "/api/ble/scan/start",
        dependencies=[Depends(_require_hardware_access), Depends(_require_local_hardware_mode)],
    )
    async def start_ble_scan() -> dict[str, Any]:
        if mode_mgr.operating_mode == "laptop_only":
            status = await mode_mgr.start_scanning()
            return {
                "ok": True,
                "operating_mode": "laptop_only",
                "detail": "Laptop Bluetooth + Wi-Fi passive scanning started.",
                "mode_status": status.model_dump(),
            }
        sent = runtime.serial_manager.start_ble_scan()
        if not sent:
            return {"ok": False, "detail": "ESP32-C6 BLE module is not connected."}
        return {"ok": True, "detail": "START command transmitted to ESP32-C6."}

    @app.post(
        "/api/ble/scan/stop",
        dependencies=[Depends(_require_hardware_access), Depends(_require_local_hardware_mode)],
    )
    async def stop_ble_scan() -> dict[str, Any]:
        if mode_mgr.operating_mode == "laptop_only":
            status = await mode_mgr.stop_scanning()
            return {
                "ok": True,
                "operating_mode": "laptop_only",
                "detail": "Laptop Bluetooth + Wi-Fi passive scanning stopped.",
                "mode_status": status.model_dump(),
            }
        sent = runtime.serial_manager.stop_ble_scan()
        if not sent:
            return {"ok": False, "detail": "ESP32-C6 BLE module is not connected."}
        return {"ok": True, "detail": "STOP command transmitted to ESP32-C6."}

    @app.post(
        "/api/ble/scan/refresh",
        dependencies=[Depends(_require_hardware_access), Depends(_require_local_hardware_mode)],
    )
    async def refresh_ble_scan() -> dict[str, Any]:
        if mode_mgr.operating_mode == "laptop_only":
            res = await mode_mgr.refresh_ble_once()
            adapter_status = res.get("adapter_status") or {}
            return {
                "ok": bool(res.get("triggered")),
                "operating_mode": "laptop_only",
                "detail": adapter_status.get("error")
                or adapter_status.get("detail")
                or "Laptop BLE scan completed.",
                "adapter_status": adapter_status,
            }
        sent = runtime.serial_manager.trigger_ble_scan()
        if not sent:
            return {"ok": False, "detail": "ESP32-C6 BLE module is not connected."}
        return {"ok": True, "detail": "SCAN command transmitted to ESP32-C6."}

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

        report = runtime.risk_engine.assess(network_assessment, portal_assessment)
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
        runtime.latest_wifi_observations = wifi_snapshot_to_normalized(
            snapshot, source_mode="demo", source_device="demo_simulator"
        )
        runtime.latest_ble_summary = None
        runtime.latest_ble_observations = []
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
        hw_snapshot = (
            runtime.serial_manager.get_latest_wifi_snapshot()
            if mode_mgr.operating_mode == "microcontroller"
            else None
        )
        runtime.latest_snapshot = hw_snapshot
        if hw_snapshot is not None:
            runtime.latest_analysis = runtime.wifi_analyzer.analyze_snapshot(
                hw_snapshot,
                runtime.storage.list_trusted_profiles(),
            )
            runtime.latest_wifi_observations = mode_mgr.normalize_wifi(
                hw_snapshot, mode="microcontroller", source_device="esp32_wifi"
            )
        else:
            runtime.latest_analysis = None
            runtime.latest_wifi_observations = []
        runtime.latest_ble_summary = None
        runtime.latest_ble_observations = []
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
