"""Cloud/Render deployment mode, hardware isolation, CORS, and ingest tests."""

from __future__ import annotations

from types import SimpleNamespace

import httpx
from fastapi.testclient import TestClient

from app.main import create_app
from app.portal_analyzer import PortalAnalyzer
from app.serial_manager import SerialManager
from app.storage import GhostScanStorage, StorageBackend


def _make_cloud_client(
    admin_token: str | None = "cloud-secret-token",
    cors_origins: list[str] | None = None,
) -> tuple[TestClient, GhostScanStorage, SerialManager]:
    storage = GhostScanStorage(":memory:")
    assert isinstance(storage, StorageBackend)
    fake_ports = [
        SimpleNamespace(
            device="COM99",
            description="Container Port Should Not Leak",
            hwid="USB VID:PID=10C4:EA60",
            vid=0x10C4,
            pid=0xEA60,
            manufacturer="Silicon Labs",
        )
    ]
    serial_mgr = SerialManager(port_lister=lambda: fake_ports, read_timeout=0.02)
    portal_ana = PortalAnalyzer(
        dns_resolver=lambda _h, _p: ["93.184.216.34"],
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(
                200,
                headers={"Content-Type": "text/html"},
                text="<html><title>Mock</title></html>",
            )
        ),
    )
    app = create_app(
        storage=storage,
        serial_manager=serial_mgr,
        portal_analyzer=portal_ana,
        admin_token=admin_token,
        deployment_mode="cloud",
        cors_origins=cors_origins or ["https://ghostscan.vercel.app"],
    )
    return TestClient(app), storage, serial_mgr


class TestRenderCloudDeploymentMode:
    def test_root_health_and_disabled_usb_serial_ports_in_cloud_mode(self) -> None:
        client, storage, serial_mgr = _make_cloud_client()
        try:
            with client:
                root = client.get("/")
                assert root.status_code == 200
                assert root.json()["deployment_mode"] == "cloud"

                health = client.get("/api/health").json()
                assert health["status"] == "ok"
                assert health["deployment_mode"] == "cloud"
                assert health["hardware_available"] is False
                assert health["storage_backend"] == "sqlite"
                assert health["storage_ephemeral"] is True

                # Cloud mode must never enumerate host/container serial ports
                assert client.get("/api/serial/ports").json() == []

                # Direct USB serial & BLE endpoints are rejected even with valid admin token
                headers = {"X-GhostScan-Token": "cloud-secret-token"}
                assert (
                    client.post(
                        "/api/serial/connect",
                        headers=headers,
                        json={"role": "esp32_wifi", "port": "COM99"},
                    ).status_code
                    == 403
                )
                assert (
                    client.post(
                        "/api/serial/disconnect",
                        headers=headers,
                        json={"role": "esp32_wifi"},
                    ).status_code
                    == 403
                )
                assert (
                    client.post(
                        "/api/wifi/scan/interval",
                        headers=headers,
                        json={"interval_ms": 5000},
                    ).status_code
                    == 403
                )
                assert client.post("/api/ble/scan/start", headers=headers).status_code == 403

                # Live scan start/refresh does not fabricate networks
                live_scan = client.post("/api/wifi/scan/start", headers=headers).json()
                assert live_scan["ok"] is False
                assert "cloud" in live_scan["detail"].lower()
                assert client.get("/api/wifi/latest").json()["snapshot"] is None
        finally:
            serial_mgr.disconnect_all()
            storage.close()

    def test_cloud_mode_fails_closed_when_admin_token_missing(self) -> None:
        client, storage, serial_mgr = _make_cloud_client(admin_token=None)
        try:
            with client:
                resp = client.post(
                    "/api/trusted-profiles",
                    json={"name": "Office", "ssid": "Office_WiFi"},
                )
                assert resp.status_code == 403
                assert "GHOSTSCAN_ADMIN_TOKEN" in resp.json()["detail"]
        finally:
            serial_mgr.disconnect_all()
            storage.close()

    def test_cors_preflight_allows_configured_vercel_origin_and_blocks_others(self) -> None:
        client, storage, serial_mgr = _make_cloud_client(
            cors_origins=["https://ghostscan.vercel.app"]
        )
        try:
            with client:
                allowed = client.options(
                    "/api/health",
                    headers={
                        "Origin": "https://ghostscan.vercel.app",
                        "Access-Control-Request-Method": "GET",
                    },
                )
                assert allowed.status_code == 200
                assert (
                    allowed.headers.get("access-control-allow-origin")
                    == "https://ghostscan.vercel.app"
                )

                blocked = client.options(
                    "/api/health",
                    headers={
                        "Origin": "https://untrusted.example",
                        "Access-Control-Request-Method": "GET",
                    },
                )
                assert blocked.headers.get("access-control-allow-origin") is None
        finally:
            serial_mgr.disconnect_all()
            storage.close()

    def test_cloud_demo_portal_ssrf_and_hardware_agent_ingest(self) -> None:
        client, storage, serial_mgr = _make_cloud_client()
        try:
            with client:
                # Demo Mode works cleanly in cloud mode
                demo_res = client.post("/api/demo/enable", json={"scenario": "lookalike_wifi"})
                assert demo_res.status_code == 200
                assert demo_res.json()["mode"] == "demo"
                client.post("/api/demo/disable")

                # SSRF protections remain intact
                ssrf = client.post(
                    "/api/portal/analyze",
                    json={"url": "http://169.254.169.254/latest/meta-data/"},
                ).json()
                assert ssrf["analysis_mode"] == "blocked"
                assert ssrf["risk_level"] == "UNKNOWN"

                # WebSocket /ws/live works in cloud mode
                with client.websocket_connect("/ws/live") as ws:
                    sync = ws.receive_json()
                    assert sync["event"] == "state_sync"

                # Protected local hardware agent ingest rejects unauthenticated requests
                snapshot_payload = {
                    "scan_id": 12,
                    "started_at": "2026-12-05T10:00:00Z",
                    "completed_at": "2026-12-05T10:00:02Z",
                    "duration_ms": 2000,
                    "ap_count": 1,
                    "source": "hardware",
                    "networks": [
                        {
                            "ssid": "Campus_WiFi_Free",
                            "bssid": "DE:AD:BE:EF:10:01",
                            "rssi": -49,
                            "channel": 6,
                            "auth": "OPEN",
                            "hidden": False,
                            "observed_at": "2026-12-05T10:00:01Z",
                            "scan_id": 12,
                        }
                    ],
                }
                assert (
                    client.post("/api/hardware/ingest/wifi", json=snapshot_payload).status_code
                    == 401
                )

                ingest = client.post(
                    "/api/hardware/ingest/wifi",
                    headers={"X-GhostScan-Token": "cloud-secret-token"},
                    json=snapshot_payload,
                )
                assert ingest.status_code == 200
                assert ingest.json()["ok"] is True
                assert ingest.json()["risk_counts"]["MEDIUM"] == 1

                latest = client.get("/api/wifi/latest").json()
                assert latest["snapshot"]["scan_id"] == 12
                assert latest["snapshot"]["networks"][0]["ssid"] == "Campus_WiFi_Free"
        finally:
            serial_mgr.disconnect_all()
            storage.close()
