"""Comprehensive tests for GhostScan Dual Operating Mode, FastAPI integration, and hardware agent."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import sys
import tempfile
from types import SimpleNamespace
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
import httpx

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.laptop_ble_scanner import LaptopBleScanError, LaptopBleScanner  # noqa: E402
from app.laptop_wifi_scanner import LaptopWifiScanError, LaptopWifiScanner  # noqa: E402
from app.main import create_app  # noqa: E402
from app.mode_manager import ModeManager  # noqa: E402
from app.models import AgentStatusIngest, BleScanSummary, WifiScanSnapshot  # noqa: E402
from app.serial_manager import SerialManager  # noqa: E402
from app.storage import GhostScanStorage  # noqa: E402
import hardware_agent  # noqa: E402


NETSH_INTERFACE_CONNECTED = """
There is 1 interface on the system:

    Name                   : Wi-Fi
    Description            : Intel(R) Wi-Fi 7 BE200 320MHz
    State                  : connected
    SSID                   : LabTestNet
"""

NETSH_NETWORKS_SAMPLE = """
Interface name : Wi-Fi
There are 2 networks currently visible.

SSID 1 : Campus_WiFi
    Network type            : Infrastructure
    Authentication          : WPA2-Enterprise
    Encryption              : CCMP
    BSSID 1                 : aa:bb:cc:dd:ee:01
         Signal             : 84%
         Radio type         : 802.11ax
         Channel            : 36

SSID 2 : Cafe_Guest
    Network type            : Infrastructure
    Authentication          : Open
    Encryption              : None
    BSSID 1                 : 11:22:33:44:55:66
         Signal             : 56%
         Radio type         : 802.11n
         Channel            : 6
"""


def _make_fake_wifi_scanner(*, available: bool = True, fail_mode: str | None = None) -> LaptopWifiScanner:
    def _runner(args: list[str]) -> tuple[int, str, str]:
        cmd = " ".join(args).lower()
        if fail_mode == "permission_denied" and "mode=bssid" in cmd:
            return 1, "", "Access is denied. Location permission is required."
        if fail_mode == "unavailable":
            return 1, "There is no wireless interface on the system.", ""
        if "show interfaces" in cmd:
            if not available:
                return 0, "There is no wireless interface on the system.", ""
            return 0, NETSH_INTERFACE_CONNECTED, ""
        if "mode=bssid" in cmd:
            return 0, NETSH_NETWORKS_SAMPLE, ""
        return 1, "", "unexpected command"

    return LaptopWifiScanner(
        platform_name="win32",
        command_runner=_runner,
        trigger_wlan_refresh=False,
    )


def _make_fake_ble_scanner(*, available: bool = True, fail_mode: str | None = None) -> LaptopBleScanner:
    async def _discover(duration: float) -> dict[str, tuple[Any, Any]]:
        if fail_mode == "unavailable":
            raise LaptopBleScanError("unavailable", "Bluetooth adapter radio is powered off.")
        if fail_mode == "permission_denied":
            raise LaptopBleScanError("permission_denied", "Bluetooth permission denied.")
        if not available and duration == 0.0:
            raise LaptopBleScanError("unavailable", "Bluetooth adapter unavailable.")
        if not available:
            raise LaptopBleScanError("unavailable", "Bluetooth adapter radio is powered off.")

        dev = SimpleNamespace(address="AA:11:22:33:44:55", name="TileBeacon")
        adv = SimpleNamespace(
            local_name="TileBeacon",
            rssi=-63,
            service_uuids=["0000feed-0000-1000-8000-00805f9b34fb"],
            manufacturer_data={76: b"\x02\x15\x00\x01"},
            rssi_min=-63,
        )
        return {"AA:11:22:33:44:55": (dev, adv)}

    return LaptopBleScanner(discover_fn=_discover)


class _StubSerialManager(SerialManager):
    def __init__(self, *, wifi_connected: bool = False, ble_connected: bool = False) -> None:
        super().__init__()
        self._wifi_connected = wifi_connected
        self._ble_connected = ble_connected
        self.disconnect_all_calls = 0
        self.wifi_started = 0
        self.wifi_stopped = 0
        self.wifi_triggered = 0
        self.ble_started = 0
        self.ble_stopped = 0
        self.ble_triggered = 0

    def get_all_states(self):
        states = super().get_all_states()
        if self._wifi_connected:
            states["esp32_wifi"] = states["esp32_wifi"].model_copy(
                update={"status": "connected", "port": "COM4"}
            )
        if self._ble_connected:
            states["esp32_c6_ble"] = states["esp32_c6_ble"].model_copy(
                update={"status": "connected", "port": "COM7"}
            )
        return states

    def start_wifi_scan(self) -> bool:
        self.wifi_started += 1
        return self._wifi_connected

    def stop_wifi_scan(self) -> bool:
        self.wifi_stopped += 1
        return self._wifi_connected

    def trigger_wifi_scan(self) -> bool:
        self.wifi_triggered += 1
        return self._wifi_connected

    def start_ble_scan(self) -> bool:
        self.ble_started += 1
        return self._ble_connected

    def stop_ble_scan(self) -> bool:
        self.ble_stopped += 1
        return self._ble_connected

    def trigger_ble_scan(self) -> bool:
        self.ble_triggered += 1
        return self._ble_connected

    def disconnect_all(self) -> None:
        self.disconnect_all_calls += 1
        self._wifi_connected = False
        self._ble_connected = False


class TestModeManagerLifecycle:
    def test_switch_mode_never_auto_starts_releases_serial_and_clears_stale(self) -> None:
        async def _run() -> None:
            wifi_events: list[WifiScanSnapshot] = []
            ble_events: list[BleScanSummary] = []
            mode_broadcasts: list[str] = []
            clear_calls = 0

            async def _on_wifi(snap: WifiScanSnapshot, _norm) -> None:
                wifi_events.append(snap)

            async def _on_ble(summary: BleScanSummary, _norm) -> None:
                ble_events.append(summary)

            async def _on_mode(status) -> None:
                mode_broadcasts.append(status.operating_mode)

            async def _on_clear() -> None:
                nonlocal clear_calls
                clear_calls += 1
                wifi_events.clear()
                ble_events.clear()

            stub_serial = _StubSerialManager(wifi_connected=True, ble_connected=True)
            mgr = ModeManager(
                initial_mode="microcontroller",
                serial_manager=stub_serial,
                laptop_wifi_scanner=_make_fake_wifi_scanner(),
                laptop_ble_scanner=_make_fake_ble_scanner(),
                on_wifi_snapshot=_on_wifi,
                on_ble_summary=_on_ble,
                on_mode_state_changed=_on_mode,
                on_clear_observations=_on_clear,
                wifi_scan_interval=0.25,
                ble_scan_interval=0.25,
                ble_scan_duration=0.2,
            )

            # Switch to laptop_only -> must disconnect serial, clear stale, NOT auto-start
            snap = await mgr.switch_mode("laptop_only")
            assert snap.operating_mode == "laptop_only"
            assert snap.scanning_active is False
            assert stub_serial.disconnect_all_calls == 1
            assert clear_calls == 1
            assert snap.laptop_wifi.available is True
            assert snap.laptop_ble.available is True
            assert len(wifi_events) == 0

            # Explicitly start scanning in laptop_only mode
            started = await mgr.start_scanning()
            assert started.scanning_active is True
            await asyncio.sleep(0.35)
            assert len(wifi_events) >= 1
            assert len(ble_events) >= 1

            # Switch back to microcontroller -> stops loops, clears observations, keeps scanning_active=False
            switched_back = await mgr.switch_mode("microcontroller")
            assert switched_back.operating_mode == "microcontroller"
            assert switched_back.scanning_active is False
            assert clear_calls == 2
            assert len(wifi_events) == 0
            assert len(ble_events) == 0
            await mgr.shutdown()

        asyncio.run(_run())

    def test_rapid_concurrent_switches_do_not_leak_tasks(self) -> None:
        async def _run() -> None:
            mgr = ModeManager(
                initial_mode="microcontroller",
                serial_manager=_StubSerialManager(wifi_connected=False),
                laptop_wifi_scanner=_make_fake_wifi_scanner(),
                laptop_ble_scanner=_make_fake_ble_scanner(),
                wifi_scan_interval=0.2,
                ble_scan_interval=0.2,
                ble_scan_duration=0.2,
            )

            await mgr.switch_mode("laptop_only")
            await mgr.start_scanning()
            results = await asyncio.gather(
                mgr.switch_mode("microcontroller"),
                mgr.switch_mode("laptop_only"),
                mgr.switch_mode("microcontroller"),
            )
            assert all(r.scanning_active is False for r in results)
            assert mgr.operating_mode == "microcontroller"
            assert mgr.scanning_active is False
            await mgr.shutdown()

        asyncio.run(_run())

    def test_wifi_and_ble_fail_independently(self) -> None:
        async def _run() -> None:
            wifi_events: list[WifiScanSnapshot] = []
            ble_events: list[BleScanSummary] = []

            async def _on_wifi(snap: WifiScanSnapshot, _norm) -> None:
                wifi_events.append(snap)

            async def _on_ble(summary: BleScanSummary, _norm) -> None:
                ble_events.append(summary)

            # BLE radio powered off, Wi-Fi works
            mgr1 = ModeManager(
                initial_mode="laptop_only",
                laptop_wifi_scanner=_make_fake_wifi_scanner(available=True),
                laptop_ble_scanner=_make_fake_ble_scanner(fail_mode="unavailable"),
                on_wifi_snapshot=_on_wifi,
                on_ble_summary=_on_ble,
            )
            wifi_res = await mgr1.refresh_wifi_once()
            ble_res = await mgr1.refresh_ble_once()
            status1 = mgr1.get_status()
            assert wifi_res["triggered"] is True
            assert len(wifi_events) == 1
            assert wifi_events[0].ap_count == 2
            assert ble_res["triggered"] is False
            assert len(ble_events) == 0
            assert status1.laptop_wifi.available is True
            assert status1.laptop_ble.status == "unavailable"
            assert any("BLE:" in err for err in status1.errors)

            # Wi-Fi permission denied, BLE still works independently
            mgr2 = ModeManager(
                initial_mode="laptop_only",
                laptop_wifi_scanner=_make_fake_wifi_scanner(fail_mode="permission_denied"),
                laptop_ble_scanner=_make_fake_ble_scanner(available=True),
                on_wifi_snapshot=_on_wifi,
                on_ble_summary=_on_ble,
            )
            wifi_res2 = await mgr2.refresh_wifi_once()
            ble_res2 = await mgr2.refresh_ble_once()
            status2 = mgr2.get_status()
            assert wifi_res2["triggered"] is False
            assert status2.laptop_wifi.status == "permission_denied"
            assert ble_res2["triggered"] is True
            assert len(ble_events) == 1
            assert status2.laptop_ble.available is True

        asyncio.run(_run())

    def test_late_scan_completion_dropped_after_mode_switch(self) -> None:
        async def _run() -> None:
            captured_ble: list[BleScanSummary] = []
            switch_ready = asyncio.Event()

            async def _slow_discover(_duration: float) -> dict[str, tuple[Any, Any]]:
                switch_ready.set()
                await asyncio.sleep(0.15)
                dev = SimpleNamespace(address="AA:BB:CC:DD:EE:FF", name="LateDevice")
                adv = SimpleNamespace(local_name="LateDevice", rssi=-55, service_uuids=[], manufacturer_data={})
                return {"AA:BB:CC:DD:EE:FF": (dev, adv)}

            async def _on_ble(summary: BleScanSummary, _norm) -> None:
                captured_ble.append(summary)

            mgr = ModeManager(
                initial_mode="laptop_only",
                laptop_wifi_scanner=_make_fake_wifi_scanner(),
                laptop_ble_scanner=LaptopBleScanner(discover_fn=_slow_discover),
                on_ble_summary=_on_ble,
            )

            refresh_task = asyncio.create_task(mgr.refresh_ble_once())
            await switch_ready.wait()
            await mgr.switch_mode("microcontroller")
            res = await refresh_task
            assert res["triggered"] is False
            assert captured_ble == []

        asyncio.run(_run())

    def test_microcontroller_requires_at_least_one_connected_device_to_start(self) -> None:
        async def _run() -> None:
            mgr = ModeManager(
                initial_mode="microcontroller",
                serial_manager=_StubSerialManager(wifi_connected=False, ble_connected=False),
            )
            failed = False
            try:
                await mgr.start_scanning()
            except RuntimeError as exc:
                failed = True
                assert "No ESP32" in str(exc)
            assert failed is True

            mgr_ble_only = ModeManager(
                initial_mode="microcontroller",
                serial_manager=_StubSerialManager(wifi_connected=False, ble_connected=True),
            )
            ok_status = await mgr_ble_only.start_scanning()
            assert ok_status.scanning_active is True

        asyncio.run(_run())


class TestFastApiDualOperatingMode:
    def test_mode_endpoints_serial_guard_observations_and_websocket(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            store = GhostScanStorage(Path(tmpdir) / "dual_mode.db")
            try:
                stub_serial = _StubSerialManager(wifi_connected=True, ble_connected=False)
                app = create_app(
                    storage=store,
                    serial_manager=stub_serial,
                    laptop_wifi_scanner=_make_fake_wifi_scanner(available=True),
                    laptop_ble_scanner=_make_fake_ble_scanner(available=True),
                    admin_token="secret-mode-token",
                )
                headers = {"X-GhostScan-Token": "secret-mode-token"}

                with TestClient(app) as client:
                    with client.websocket_connect("/ws/live") as ws:
                        initial_sync = ws.receive_json()
                        assert initial_sync["event"] == "state_sync"
                        assert initial_sync["data"]["operating_mode"] == "microcontroller"

                        # Switch without token -> 401
                        assert client.post("/api/mode/switch", json={"mode": "laptop_only"}).status_code == 401

                        # Valid switch to laptop_only -> disconnects serial, scanning stays inactive
                        sw = client.post(
                            "/api/mode/switch",
                            json={"mode": "laptop_only", "clear_observations": True},
                            headers=headers,
                        )
                        assert sw.status_code == 200
                        sw_json = sw.json()
                        assert sw_json["operating_mode"] == "laptop_only"
                        assert sw_json["scanning_active"] is False
                        assert sw_json["laptop_wifi"]["available"] is True
                        assert sw_json["laptop_ble"]["available"] is True

                        # Receive mode_state and state_sync over WS
                        ws_events = [ws.receive_json()["event"], ws.receive_json()["event"]]
                        assert "mode_state" in ws_events
                        assert "state_sync" in ws_events

                        # Serial connect blocked with 409 in laptop_only mode
                        blocked_serial = client.post(
                            "/api/serial/connect",
                            json={"role": "esp32_wifi", "port": "COM4"},
                            headers=headers,
                        )
                        assert blocked_serial.status_code == 409

                        # Manual Wi-Fi refresh works via LaptopWifiScanner
                        wifi_ref = client.post("/api/wifi/scan/refresh", headers=headers)
                        assert wifi_ref.status_code == 200
                        assert wifi_ref.json()["ok"] is True

                        # Manual BLE refresh works via LaptopBleScanner
                        ble_ref = client.post("/api/ble/scan/refresh", headers=headers)
                        assert ble_ref.status_code == 200
                        assert ble_ref.json()["ok"] is True

                        latest_obs = client.get("/api/observations/latest").json()
                        assert latest_obs["operating_mode"] == "laptop_only"
                        assert latest_obs["wifi_count"] == 2
                        assert latest_obs["ble_count"] == 1
                        assert latest_obs["wifi"][0]["source_mode"] == "laptop_only"
                        assert latest_obs["ble"][0]["source_mode"] == "laptop_only"

                        # Verify demo mode still works and exit restores clean laptop_only live mode
                        demo = client.post("/api/demo/enable", json={"scenario": "lookalike_wifi"})
                        assert demo.status_code == 200
                        assert demo.json()["mode"] == "demo"
                        exit_demo = client.post("/api/demo/disable").json()
                        assert exit_demo["mode"] == "live"
                        assert exit_demo["snapshot"] is None

                        # Switch back to microcontroller
                        back = client.post(
                            "/api/mode/switch",
                            json={"mode": "microcontroller"},
                            headers=headers,
                        )
                        assert back.status_code == 200
                        assert back.json()["operating_mode"] == "microcontroller"
                        assert client.get("/api/observations/latest").json()["wifi_count"] == 0
            finally:
                store.close()

    def test_cloud_ingest_status_ble_and_hardware_agent_retry(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            store = GhostScanStorage(Path(tmpdir) / "cloud_dual.db")
            app = create_app(
                storage=store,
                deployment_mode="cloud",
                admin_token="cloud-secret",
                cors_origins=["https://ghost-scan-seven.vercel.app"],
            )
            headers = {"X-GhostScan-Token": "cloud-secret"}
            now_iso = datetime.now(timezone.utc).isoformat()

            with TestClient(app) as client:
                # Laptop BLE direct refresh disabled in cloud
                assert client.post("/api/ble/scan/refresh", headers=headers).status_code == 403

                # Unauthenticated ingest status/ble rejected
                assert (
                    client.post(
                        "/api/hardware/ingest/status",
                        json={"operating_mode": "laptop_only"},
                    ).status_code
                    == 401
                )

                # Agent reports laptop_only status heartbeat
                hb_payload = AgentStatusIngest(
                    operating_mode="laptop_only",
                    scanning_active=True,
                    reported_at=now_iso,
                ).model_dump(mode="json")
                hb_resp = client.post("/api/hardware/ingest/status", json=hb_payload, headers=headers)
                assert hb_resp.status_code == 200
                hb_data = hb_resp.json()
                assert hb_data["remote_agent_connected"] is True
                assert hb_data["operating_mode"] == "laptop_only"

                # Agent forwards laptop Wi-Fi snapshot
                wifi_snap = WifiScanSnapshot(
                    scan_id=10,
                    started_at=now_iso,
                    completed_at=now_iso,
                    duration_ms=420,
                    ap_count=1,
                    source="laptop",
                    source_mode="laptop_only",
                    source_device="Intel Wi-Fi 7 BE200",
                    networks=[
                        {
                            "ssid": "Campus_WiFi",
                            "bssid": "AA:BB:CC:DD:EE:01",
                            "rssi": -54,
                            "channel": 6,
                            "auth": "WPA2_ENTERPRISE",
                            "hidden": False,
                            "observed_at": now_iso,
                            "scan_id": 10,
                        }
                    ],
                ).model_dump(mode="json")
                wifi_ingest = client.post("/api/hardware/ingest/wifi", json=wifi_snap, headers=headers)
                assert wifi_ingest.status_code == 200
                assert wifi_ingest.json()["operating_mode"] == "laptop_only"

                # Agent forwards BLE summary
                ble_ingest = client.post(
                    "/api/hardware/ingest/ble",
                    json={
                        "operating_mode": "laptop_only",
                        "source_device": "laptop_ble_adapter",
                        "summary": {
                            "scan_id": 11,
                            "started_at": now_iso,
                            "completed_at": now_iso,
                            "duration_ms": 1500,
                            "adv_count": 1,
                            "manufacturer_counts": {"0x004C": 1},
                            "service_uuid_counts": {"FE2C": 1},
                            "rssi_min": -68,
                            "rssi_max": -68,
                            "observations": [
                                {
                                    "rssi": -68,
                                    "adv_type": "ADV_IND",
                                    "service_uuids": ["FE2C"],
                                    "manufacturer_id": "0x004C",
                                    "observed_at": now_iso,
                                    "scan_id": 11,
                                }
                            ],
                        },
                    },
                    headers=headers,
                )
                assert ble_ingest.status_code == 200
                assert ble_ingest.json()["adv_count"] == 1

                obs = client.get("/api/observations/latest").json()
                assert obs["wifi_count"] == 1
                assert obs["ble_count"] == 1

                # CORS check preserved
                preflight = client.options(
                    "/api/mode/switch",
                    headers={
                        "Origin": "https://ghost-scan-seven.vercel.app",
                        "Access-Control-Request-Method": "POST",
                    },
                )
                assert (
                    preflight.headers.get("access-control-allow-origin")
                    == "https://ghost-scan-seven.vercel.app"
                )

            store.close()


class TestHardwareAgentHelpers:
    def test_post_with_retry_handles_5xx_then_succeeds_and_fails_fast_on_401(self) -> None:
        mock_client = MagicMock(spec=httpx.Client)
        req = httpx.Request("POST", "https://api.example/ingest")
        resp_502 = httpx.Response(502, request=req)
        resp_200 = httpx.Response(200, request=req, json={"ok": True})
        mock_client.post.side_effect = [resp_502, resp_200]

        res = hardware_agent.post_with_retry(
            mock_client,
            "https://api.example/ingest",
            {"scan_id": 1},
            {"X-GhostScan-Token": "tok"},
            max_attempts=3,
            base_backoff=0.01,
            sleep_fn=lambda _s: None,
        )
        assert res.status_code == 200
        assert mock_client.post.call_count == 2

        # 401 should NOT retry
        mock_client.reset_mock()
        resp_401 = httpx.Response(401, request=req)
        mock_client.post.side_effect = [resp_401]
        failed_401 = False
        try:
            hardware_agent.post_with_retry(
                mock_client,
                "https://api.example/ingest",
                {"scan_id": 1},
                {"X-GhostScan-Token": "bad"},
                max_attempts=3,
                base_backoff=0.01,
                sleep_fn=lambda _s: None,
            )
        except httpx.HTTPStatusError as exc:
            failed_401 = exc.response.status_code == 401
        assert failed_401 is True
        assert mock_client.post.call_count == 1

    def test_cli_mode_resolution(self) -> None:
        parser = hardware_agent.build_arg_parser()
        a1 = parser.parse_args([])
        assert hardware_agent._resolve_mode_from_args(a1) == "laptop_only"

        a2 = parser.parse_args(["--wifi-port", "COM4", "--ble-port", "COM7"])
        assert hardware_agent._resolve_mode_from_args(a2) == "microcontroller"

        a3 = parser.parse_args(["--mode", "laptop_only"])
        assert hardware_agent._resolve_mode_from_args(a3) == "laptop_only"
