"""Tests for Phase 7 ESP32-C6 BLE protocol parsing, assembler, serial worker, and API."""

from __future__ import annotations

import json
import queue
import time
from typing import Any, Callable

import pytest
from fastapi.testclient import TestClient
from serial import SerialException

from app.main import create_app
from app.models import BleAdvMessage, BleScanEndMessage, BleScanStartMessage
from app.serial_manager import BleScanAssembler, SerialManager, parse_protocol_line
from app.storage import GhostScanStorage


def _wait_until(predicate: Callable[[], bool], timeout: float = 2.5) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


class _FakeBleSerial:
    def __init__(self, port: str, baudrate: int, timeout: float = 0.25) -> None:
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self.is_open = True
        self._rx: queue.Queue[bytes] = queue.Queue()
        self.tx: list[bytes] = []

    def push_json(self, payload: dict[str, Any]) -> None:
        self._rx.put((json.dumps(payload) + "\n").encode("utf-8"))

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


class TestBleProtocolAndAssembler:
    def test_parses_ble_scan_bracket_and_enforces_non_tracking_summary(self) -> None:
        start = parse_protocol_line(
            json.dumps(
                {
                    "schema": "ghostscan.v1",
                    "device": "esp32_c6_ble",
                    "type": "ble_scan_start",
                    "scan_id": 1,
                    "passive": True,
                    "uptime_ms": 210,
                }
            )
        )
        adv1 = parse_protocol_line(
            json.dumps(
                {
                    "schema": "ghostscan.v1",
                    "device": "esp32_c6_ble",
                    "type": "ble_adv",
                    "scan_id": 1,
                    "rssi": -68,
                    "adv_type": "PASSIVE_ADV",
                    "service_uuids": ["180A", "FE9F"],
                    "manufacturer_id": "0x004C",
                    "local_name": None,
                    "uptime_ms": 1500,
                }
            )
        )
        adv2 = parse_protocol_line(
            json.dumps(
                {
                    "schema": "ghostscan.v1",
                    "device": "esp32_c6_ble",
                    "type": "ble_adv",
                    "scan_id": 1,
                    "rssi": -54,
                    "adv_type": "PASSIVE_ADV",
                    "service_uuids": ["180A"],
                    "manufacturer_id": "0x004C",
                    "local_name": None,
                    "uptime_ms": 1510,
                }
            )
        )
        end = parse_protocol_line(
            json.dumps(
                {
                    "schema": "ghostscan.v1",
                    "device": "esp32_c6_ble",
                    "type": "ble_scan_end",
                    "scan_id": 1,
                    "adv_count": 2,
                    "duration_ms": 3005,
                    "uptime_ms": 3215,
                }
            )
        )

        assert isinstance(start, BleScanStartMessage)
        assert isinstance(adv1, BleAdvMessage)
        assert isinstance(end, BleScanEndMessage)

        assembler = BleScanAssembler()
        assert assembler.handle_message(start) is None
        assert assembler.handle_message(adv1) is None
        assert assembler.handle_message(adv2) is None
        summary = assembler.handle_message(end)

        assert summary is not None
        assert summary.adv_count == 2
        assert summary.rssi_min == -68
        assert summary.rssi_max == -54
        assert summary.manufacturer_counts == {"0x004C": 2}
        assert summary.service_uuid_counts == {"180A": 2, "FE9F": 1}
        assert [obs.rssi for obs in summary.observations] == [-54, -68]
        # Verify no MAC address or local_name fields exist in stored observations
        obs_dict = summary.observations[0].model_dump()
        assert "mac" not in obs_dict and "address" not in obs_dict and "local_name" not in obs_dict

    def test_ble_scan_failed_clears_batch(self) -> None:
        assembler = BleScanAssembler()
        assembler.handle_message(
            parse_protocol_line(
                json.dumps(
                    {
                        "schema": "ghostscan.v1",
                        "device": "esp32_c6_ble",
                        "type": "ble_scan_start",
                        "scan_id": 4,
                        "passive": True,
                        "uptime_ms": 50,
                    }
                )
            )
        )
        res = assembler.handle_message(
            parse_protocol_line(
                json.dumps(
                    {
                        "schema": "ghostscan.v1",
                        "device": "esp32_c6_ble",
                        "type": "error",
                        "code": "BLE_SCAN_FAILED",
                        "detail": -2,
                        "scan_id": 4,
                        "uptime_ms": 60,
                    }
                )
            )
        )
        assert res is None
        assert assembler.incomplete_scans_dropped == 1


class TestBleSerialAndApiIntegration:
    def test_independent_esp32_c6_serial_worker_and_api_endpoints(self) -> None:
        devices: dict[str, _FakeBleSerial] = {}

        def factory(port: str, baudrate: int, timeout: float = 0.25) -> _FakeBleSerial:
            dev = _FakeBleSerial(port, baudrate, timeout)
            devices[port] = dev
            return dev

        storage = GhostScanStorage(":memory:")
        serial_mgr = SerialManager(serial_factory=factory, port_lister=list, read_timeout=0.02)
        app = create_app(storage=storage, serial_manager=serial_mgr)

        try:
            with TestClient(app) as client:
                # Before connection, control commands fail gracefully without blocking Wi-Fi
                assert client.post("/api/ble/scan/start").json()["ok"] is False
                assert client.get("/api/ble/latest").json()["summary"] is None

                serial_mgr.connect("esp32_c6_ble", "COM9")
                assert _wait_until(
                    lambda: "COM9" in devices and serial_mgr.get_state("esp32_c6_ble").status == "connected"
                )
                dev = devices["COM9"]

                assert client.post("/api/ble/scan/start").json()["ok"] is True
                assert client.post("/api/ble/scan/refresh").json()["ok"] is True
                assert client.post("/api/ble/scan/stop").json()["ok"] is True
                assert dev.tx == [b"START\n", b"SCAN\n", b"STOP\n"]

                with pytest.raises(ValueError):
                    serial_mgr.set_ble_scan_interval(1000)

                dev.push_json(
                    {
                        "schema": "ghostscan.v1",
                        "device": "esp32_c6_ble",
                        "type": "boot",
                        "fw_version": "1.0.0",
                        "scan_interval_ms": 8000,
                        "scanning_enabled": True,
                        "passive": True,
                        "uptime_ms": 200,
                    }
                )
                dev.push_json(
                    {
                        "schema": "ghostscan.v1",
                        "device": "esp32_c6_ble",
                        "type": "ble_scan_start",
                        "scan_id": 1,
                        "passive": True,
                        "uptime_ms": 210,
                    }
                )
                dev.push_json(
                    {
                        "schema": "ghostscan.v1",
                        "device": "esp32_c6_ble",
                        "type": "ble_adv",
                        "scan_id": 1,
                        "rssi": -62,
                        "adv_type": "PASSIVE_ADV",
                        "service_uuids": ["FEAA"],
                        "manufacturer_id": "0x00E0",
                        "local_name": None,
                        "uptime_ms": 1400,
                    }
                )
                dev.push_json(
                    {
                        "schema": "ghostscan.v1",
                        "device": "esp32_c6_ble",
                        "type": "ble_scan_end",
                        "scan_id": 1,
                        "adv_count": 1,
                        "duration_ms": 3002,
                        "uptime_ms": 3212,
                    }
                )

                assert _wait_until(lambda: serial_mgr.get_latest_ble_summary() is not None)
                ble_latest = client.get("/api/ble/latest").json()
                assert ble_latest["device"]["fw_version"] == "1.0.0"
                assert ble_latest["summary"]["adv_count"] == 1
                assert ble_latest["summary"]["manufacturer_counts"] == {"0x00E0": 1}
        finally:
            serial_mgr.disconnect_all()
            storage.close()
