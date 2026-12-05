"""FastAPI REST, WebSocket, and controlled demo scenario integration tests."""

from __future__ import annotations

import queue
from types import SimpleNamespace
from typing import Any

import httpx
from fastapi.testclient import TestClient
from serial import SerialException

from app.main import create_app
from app.portal_analyzer import PortalAnalyzer
from app.serial_manager import SerialManager
from app.storage import GhostScanStorage


class _DummySerial:
    def __init__(self, port: str, baudrate: int, timeout: float = 0.25) -> None:
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self.is_open = True
        self._rx: queue.Queue[bytes] = queue.Queue()
        self.tx: list[bytes] = []

    def readline(self, size: int = -1) -> bytes:
        if not self.is_open:
            raise SerialException("Closed")
        try:
            return self._rx.get(timeout=0.02)
        except queue.Empty:
            return b""

    def write(self, data: bytes) -> int:
        self.tx.append(data)
        return len(data)

    def flush(self) -> None:
        return None

    def close(self) -> None:
        self.is_open = False


def _make_test_client(
    admin_token: str | None = None,
) -> tuple[TestClient, GhostScanStorage, SerialManager]:
    storage = GhostScanStorage(":memory:")
    ports = [
        SimpleNamespace(
            device="COM4",
            description="CP2102 USB to UART",
            hwid="USB VID:PID=10C4:EA60",
            vid=0x10C4,
            pid=0xEA60,
            manufacturer="Silicon Labs",
        ),
        SimpleNamespace(
            device="COM7",
            description="USB Serial Device",
            hwid="USB VID:PID=303A:1001",
            vid=0x303A,
            pid=0x1001,
            manufacturer="Espressif",
        ),
    ]
    serial_mgr = SerialManager(
        serial_factory=_DummySerial,
        port_lister=lambda: ports,
        read_timeout=0.02,
    )
    portal_ana = PortalAnalyzer(
        dns_resolver=lambda _h, _p: ["93.184.216.34"],
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, headers={"Content-Type": "text/html"}, text="<html><title>Mock</title></html>")
        ),
    )
    app = create_app(
        storage=storage,
        serial_manager=serial_mgr,
        portal_analyzer=portal_ana,
        admin_token=admin_token,
    )
    return TestClient(app), storage, serial_mgr


class TestFastApiIntegration:
    def test_clean_live_mode_has_no_fabricated_networks(self) -> None:
        client, storage, serial_mgr = _make_test_client()
        try:
            with client:
                health = client.get("/api/health").json()
                assert health["status"] == "ok"
                assert health["mode"] == "live"
                assert health["latest_scan_at"] is None

                latest = client.get("/api/wifi/latest").json()
                assert latest["mode"] == "live"
                assert latest["snapshot"] is None
                assert latest["analysis"] is None

                scan_resp = client.post("/api/wifi/scan/refresh").json()
                assert scan_resp["ok"] is False
                assert "not connected" in scan_resp["detail"].lower()
        finally:
            serial_mgr.disconnect_all()
            storage.close()

    def test_trusted_profiles_crud_and_error_handling(self) -> None:
        client, storage, serial_mgr = _make_test_client()
        try:
            with client:
                create_resp = client.post(
                    "/api/trusted-profiles",
                    json={
                        "name": "Campus Main",
                        "ssid": "Campus_WiFi",
                        "expected_bssids": ["aa:bb:cc:dd:ee:01"],
                        "expected_auth_modes": ["WPA2_ENTERPRISE"],
                        "official_portal_domain": "wifi.campus.edu",
                        "notes": "IT Verified",
                    },
                )
                assert create_resp.status_code == 201
                prof = create_resp.json()
                assert prof["expected_bssids"] == ["AA:BB:CC:DD:EE:01"]

                list_resp = client.get("/api/trusted-profiles").json()
                assert len(list_resp) == 1

                bad_resp = client.post(
                    "/api/trusted-profiles",
                    json={"name": "Bad", "ssid": "Bad", "expected_bssids": ["NOT-A-MAC"]},
                )
                assert bad_resp.status_code == 422

                upd_resp = client.put(
                    f"/api/trusted-profiles/{prof['id']}",
                    json={
                        "name": "Campus Updated",
                        "ssid": "Campus_WiFi",
                        "expected_bssids": ["AA:BB:CC:DD:EE:01"],
                        "expected_auth_modes": ["WPA3_PSK"],
                        "official_portal_domain": "wifi.campus.edu",
                        "notes": "Upgraded",
                    },
                )
                assert upd_resp.status_code == 200
                assert upd_resp.json()["expected_auth_modes"] == ["WPA3_PSK"]

                del_resp = client.delete(f"/api/trusted-profiles/{prof['id']}")
                assert del_resp.status_code == 200
                assert client.delete(f"/api/trusted-profiles/{prof['id']}").status_code == 404
        finally:
            serial_mgr.disconnect_all()
            storage.close()

    def test_demo_scenarios_a_b_c_and_disable(self) -> None:
        client, storage, serial_mgr = _make_test_client()
        try:
            with client:
                scenarios = client.get("/api/demo/scenarios").json()
                assert {s["id"] for s in scenarios} == {"trusted", "lookalike_wifi", "suspicious_portal"}

                # Scenario A
                res_a = client.post("/api/demo/enable", json={"scenario": "trusted"}).json()
                assert res_a["mode"] == "demo"
                campus = next(
                    a for a in res_a["analysis"]["assessments"]
                    if a["observation"]["ssid"] == "Campus_WiFi"
                )
                assert campus["risk_level"] == "LOW"
                assert campus["verification_label"] == "Verified against configured reference"
                assert res_a["portal_assessment"]["risk_level"] == "LOW"

                # Scenario B
                res_b = client.post("/api/demo/enable", json={"scenario": "lookalike_wifi"}).json()
                lookalike_only = next(
                    a for a in res_b["analysis"]["assessments"]
                    if a["observation"]["ssid"] == "Campus_W1Fi"
                )
                assert lookalike_only["risk_level"] == "MEDIUM"
                free_decoy = next(
                    a for a in res_b["analysis"]["assessments"]
                    if a["observation"]["ssid"] == "Campus_WiFi_Free"
                )
                assert free_decoy["risk_level"] == "HIGH"

                # Scenario C
                res_c = client.post("/api/demo/enable", json={"scenario": "suspicious_portal"}).json()
                assert res_c["portal_assessment"]["risk_level"] == "HIGH"

                # Disable Demo Mode restores clean live state
                off = client.post("/api/demo/disable").json()
                assert off["mode"] == "live"
                assert off["snapshot"] is None
                assert client.get("/api/wifi/latest").json()["snapshot"] is None
        finally:
            serial_mgr.disconnect_all()
            storage.close()

    def test_portal_analyze_fixtures_ssrf_and_combined_assessment_history(self) -> None:
        client, storage, serial_mgr = _make_test_client()
        try:
            with client:
                fixtures = client.get("/api/portal/fixtures").json()
                assert len(fixtures) == 3

                # Path traversal / unknown fixture rejected
                bad_fix = client.post(
                    "/api/portal/analyze",
                    json={"url": "https://wifi.campus.edu/portal", "fixture_name": "../main.py"},
                )
                assert bad_fix.status_code == 400

                # SSRF blocked cleanly
                ssrf = client.post(
                    "/api/portal/analyze",
                    json={"url": "http://169.254.169.254/latest/meta-data/"},
                ).json()
                assert ssrf["analysis_mode"] == "blocked"
                assert ssrf["risk_level"] == "UNKNOWN"

                # Run combined assessment on Scenario B + suspicious portal fixture
                client.post("/api/demo/enable", json={"scenario": "lookalike_wifi"})
                run_resp = client.post(
                    "/api/assessment/run",
                    json={
                        "bssid": "DE:AD:BE:EF:10:01",
                        "portal_url": "http://wifi-campus-edu-login.example/verify",
                        "official_domain": "wifi.campus.edu",
                        "fixture_name": "suspicious_otp_portal.html",
                        "save_to_history": True,
                    },
                )
                assert run_resp.status_code == 200
                data = run_resp.json()
                assert data["report"]["network_assessment"]["risk_level"] == "HIGH"
                assert data["report"]["portal_assessment"]["risk_level"] == "HIGH"
                assert data["report"]["overall_assessment"]["risk_level"] == "HIGH"

                history = client.get("/api/history/assessments").json()
                assert len(history) == 1
                detail = client.get(f"/api/history/assessments/{history[0]['id']}").json()
                assert detail["overall_risk"] == "HIGH"
        finally:
            serial_mgr.disconnect_all()
            storage.close()

    def test_serial_endpoints_and_websocket_state_sync(self) -> None:
        client, storage, serial_mgr = _make_test_client()
        try:
            with client:
                ports = client.get("/api/serial/ports").json()
                assert [p["device"] for p in ports] == ["COM4", "COM7"]

                conn_wifi = client.post(
                    "/api/serial/connect",
                    json={"role": "esp32_wifi", "port": "COM4", "baudrate": 115200},
                )
                assert conn_wifi.status_code == 200

                conflict = client.post(
                    "/api/serial/connect",
                    json={"role": "esp32_c6_ble", "port": "COM4", "baudrate": 115200},
                )
                assert conflict.status_code == 400

                with client.websocket_connect("/ws/live") as ws:
                    initial = ws.receive_json()
                    assert initial["event"] == "state_sync"
                    assert initial["data"]["mode"] == "live"
                    ws.send_text("PING")
                    pong = ws.receive_json()
                    assert pong["event"] == "pong"

                disc = client.post("/api/serial/disconnect", json={"role": "esp32_wifi"})
                assert disc.status_code == 200
                assert disc.json()["status"] == "disconnected"
        finally:
            serial_mgr.disconnect_all()
            storage.close()

    def test_admin_token_protects_hardware_and_profile_mutations(self) -> None:
        client, storage, serial_mgr = _make_test_client(admin_token="secret-demo-key")
        try:
            with client:
                # Public read endpoints remain available
                assert client.get("/api/health").status_code == 200

                # Unauthenticated hardware/admin endpoints are rejected with 401
                assert (
                    client.post(
                        "/api/serial/connect",
                        json={"role": "esp32_wifi", "port": "COM4"},
                    ).status_code
                    == 401
                )
                assert client.post("/api/wifi/scan/start").status_code == 401
                assert (
                    client.post(
                        "/api/trusted-profiles",
                        json={"name": "Campus", "ssid": "Campus_WiFi"},
                    ).status_code
                    == 401
                )

                # Valid X-GhostScan-Token or Bearer token succeeds
                assert (
                    client.post(
                        "/api/serial/connect",
                        headers={"X-GhostScan-Token": "secret-demo-key"},
                        json={"role": "esp32_wifi", "port": "COM4"},
                    ).status_code
                    == 200
                )
                assert (
                    client.post(
                        "/api/wifi/scan/start",
                        headers={"Authorization": "Bearer secret-demo-key"},
                    ).status_code
                    == 200
                )
                assert (
                    client.post(
                        "/api/trusted-profiles",
                        headers={"X-GhostScan-Token": "secret-demo-key"},
                        json={"name": "Campus", "ssid": "Campus_WiFi"},
                    ).status_code
                    == 201
                )
        finally:
            serial_mgr.disconnect_all()
            storage.close()
