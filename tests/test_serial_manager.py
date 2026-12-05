"""Tests for SerialManager port discovery, dual workers, commands, and reconnects."""

from __future__ import annotations

import json
import queue
import threading
import time
from types import SimpleNamespace
from typing import Any, Callable

import pytest
from serial import SerialException

from app.serial_manager import SerialManager


def _wait_until(predicate: Callable[[], bool], timeout: float = 2.5) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


class FakeSerial:
    """Thread-safe simulated pyserial.Serial connection."""

    def __init__(self, port: str, baudrate: int, timeout: float = 0.25) -> None:
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self.is_open = True
        self._rx_queue: queue.Queue[Any] = queue.Queue()
        self.tx_lines: list[bytes] = []

    def push_line(self, line: bytes) -> None:
        self._rx_queue.put(line)

    def push_exception(self, exc: Exception) -> None:
        self._rx_queue.put(exc)

    def readline(self, size: int = -1) -> bytes:
        if not self.is_open:
            raise SerialException("Port closed")
        try:
            item = self._rx_queue.get(timeout=min(self.timeout, 0.02))
        except queue.Empty:
            return b""
        if isinstance(item, Exception):
            raise item
        return item

    def write(self, data: bytes) -> int:
        if not self.is_open:
            raise SerialException("Port closed")
        self.tx_lines.append(data)
        return len(data)

    def flush(self) -> None:
        return None

    def close(self) -> None:
        self.is_open = False


class TestSerialManager:
    def test_port_discovery_and_conflict_prevention(self) -> None:
        ports = [
            SimpleNamespace(
                device="COM5",
                description="Silicon Labs CP210x",
                hwid="USB VID:PID=10C4:EA60",
                vid=0x10C4,
                pid=0xEA60,
                manufacturer="Silicon Labs",
            ),
            SimpleNamespace(
                device="COM3",
                description="USB Serial Device",
                hwid="USB VID:PID=303A:1001",
                vid=0x303A,
                pid=0x1001,
                manufacturer="Espressif",
            ),
        ]

        created: dict[str, FakeSerial] = {}

        def factory(port: str, baudrate: int, timeout: float = 0.25) -> FakeSerial:
            dev = FakeSerial(port, baudrate, timeout)
            created[port] = dev
            return dev

        manager = SerialManager(
            serial_factory=factory,
            port_lister=lambda: ports,
            read_timeout=0.02,
        )
        try:
            listed = manager.list_ports()
            assert [p.device for p in listed] == ["COM3", "COM5"]
            assert listed[0].vid == 0x303A

            manager.connect("esp32_wifi", "COM3")
            with pytest.raises(ValueError, match="already assigned"):
                manager.connect("esp32_c6_ble", "com3")
        finally:
            manager.disconnect_all()

    def test_end_to_end_wifi_scan_and_listener_events(self) -> None:
        devices: dict[str, FakeSerial] = {}

        def factory(port: str, baudrate: int, timeout: float = 0.25) -> FakeSerial:
            dev = FakeSerial(port, baudrate, timeout)
            devices[port] = dev
            return dev

        events: list[dict[str, Any]] = []
        events_lock = threading.Lock()

        def on_event(evt: dict[str, Any]) -> None:
            with events_lock:
                events.append(evt)

        manager = SerialManager(
            serial_factory=factory,
            port_lister=list,
            read_timeout=0.02,
        )
        manager.add_listener(on_event)

        try:
            manager.connect("esp32_wifi", "COM4")
            assert _wait_until(lambda: "COM4" in devices and manager.get_state("esp32_wifi").status == "connected")
            dev = devices["COM4"]

            lines = [
                {
                    "schema": "ghostscan.v1",
                    "device": "esp32_wifi",
                    "type": "boot",
                    "fw_version": "1.0.0",
                    "scan_interval_ms": 5000,
                    "scanning_enabled": True,
                    "passive": True,
                    "uptime_ms": 200,
                },
                {
                    "schema": "ghostscan.v1",
                    "device": "esp32_wifi",
                    "type": "wifi_scan_start",
                    "scan_id": 1,
                    "passive": True,
                    "uptime_ms": 210,
                },
                {
                    "schema": "ghostscan.v1",
                    "device": "esp32_wifi",
                    "type": "wifi_ap",
                    "scan_id": 1,
                    "ssid": "CoffeeShop_Guest",
                    "bssid": "AA:BB:CC:DD:EE:01",
                    "rssi": -68,
                    "channel": 1,
                    "auth": "OPEN",
                    "hidden": False,
                    "uptime_ms": 500,
                },
                {
                    "schema": "ghostscan.v1",
                    "device": "esp32_wifi",
                    "type": "wifi_ap",
                    "scan_id": 1,
                    "ssid": "Corp_Secure",
                    "bssid": "AA:BB:CC:DD:EE:02",
                    "rssi": -51,
                    "channel": 6,
                    "auth": "WPA2_ENTERPRISE",
                    "hidden": False,
                    "uptime_ms": 510,
                },
                {
                    "schema": "ghostscan.v1",
                    "device": "esp32_wifi",
                    "type": "wifi_ap",
                    "scan_id": 1,
                    "ssid": "",
                    "bssid": "AA:BB:CC:DD:EE:03",
                    "rssi": -80,
                    "channel": 11,
                    "auth": "WPA2_PSK",
                    "hidden": True,
                    "uptime_ms": 520,
                },
                {
                    "schema": "ghostscan.v1",
                    "device": "esp32_wifi",
                    "type": "wifi_scan_end",
                    "scan_id": 1,
                    "ap_count": 3,
                    "duration_ms": 1400,
                    "uptime_ms": 1610,
                },
            ]
            for item in lines:
                dev.push_line((json.dumps(item) + "\n").encode("utf-8"))

            assert _wait_until(lambda: manager.get_latest_wifi_snapshot() is not None)
            snapshot = manager.get_latest_wifi_snapshot()
            assert snapshot is not None
            assert snapshot.ap_count == 3
            assert [n.ssid for n in snapshot.networks] == ["Corp_Secure", "CoffeeShop_Guest", ""]

            state = manager.get_state("esp32_wifi")
            assert state.fw_version == "1.0.0"
            assert state.messages_received == 6
            assert state.parse_errors == 0

            with events_lock:
                event_types = [e["event"] for e in events]
            assert "wifi_scan_snapshot" in event_types
            assert "protocol_message" in event_types
        finally:
            manager.disconnect_all()

    def test_dual_independent_ports_and_command_tx(self) -> None:
        devices: dict[str, FakeSerial] = {}

        def factory(port: str, baudrate: int, timeout: float = 0.25) -> FakeSerial:
            dev = FakeSerial(port, baudrate, timeout)
            devices[port] = dev
            return dev

        manager = SerialManager(
            serial_factory=factory,
            port_lister=list,
            read_timeout=0.02,
        )
        try:
            # Disconnected TX returns False
            assert manager.start_wifi_scan() is False

            manager.connect("esp32_wifi", "COM4")
            manager.connect("esp32_c6_ble", "COM7")
            assert _wait_until(
                lambda: manager.get_state("esp32_wifi").status == "connected"
                and manager.get_state("esp32_c6_ble").status == "connected"
            )

            assert manager.start_wifi_scan() is True
            assert manager.stop_wifi_scan() is True
            assert manager.trigger_wifi_scan() is True
            assert manager.set_wifi_scan_interval(5000) is True
            assert manager.request_status("esp32_wifi") is True
            assert manager.ping("esp32_wifi") is True
            assert manager.ping("esp32_c6_ble") is True

            assert devices["COM4"].tx_lines == [
                b"START\n",
                b"STOP\n",
                b"SCAN\n",
                b"INTERVAL:5000\n",
                b"STATUS\n",
                b"PING\n",
            ]
            assert devices["COM7"].tx_lines == [b"PING\n"]

            with pytest.raises(ValueError):
                manager.set_wifi_scan_interval(500)
            with pytest.raises(ValueError):
                manager.send_command("esp32_wifi", "PING\nINJECTED")

            devices["COM7"].push_line(
                (
                    json.dumps(
                        {
                            "schema": "ghostscan.v1",
                            "device": "esp32_c6_ble",
                            "type": "ble_adv",
                            "rssi": -66,
                            "adv_type": "ADV_IND",
                            "service_uuids": ["180D"],
                            "uptime_ms": 420,
                        }
                    )
                    + "\n"
                ).encode("utf-8")
            )
            assert _wait_until(lambda: manager.get_state("esp32_c6_ble").messages_received == 1)
        finally:
            manager.disconnect_all()

    def test_malformed_lines_and_invalid_utf8_do_not_drop_connection(self) -> None:
        devices: dict[str, FakeSerial] = {}

        def factory(port: str, baudrate: int, timeout: float = 0.25) -> FakeSerial:
            dev = FakeSerial(port, baudrate, timeout)
            devices[port] = dev
            return dev

        manager = SerialManager(
            serial_factory=factory,
            port_lister=list,
            read_timeout=0.02,
        )
        try:
            manager.connect("esp32_wifi", "COM8")
            assert _wait_until(lambda: manager.get_state("esp32_wifi").status == "connected")
            dev = devices["COM8"]

            dev.push_line(b"{bad json\n")
            dev.push_line(b"\xff\xfe\xfd\n")
            dev.push_line(
                (
                    json.dumps(
                        {
                            "schema": "ghostscan.v1",
                            "device": "esp32_wifi",
                            "type": "pong",
                            "uptime_ms": 777,
                        }
                    )
                    + "\n"
                ).encode("utf-8")
            )

            assert _wait_until(lambda: manager.get_state("esp32_wifi").messages_received == 1)
            state = manager.get_state("esp32_wifi")
            assert state.parse_errors == 2
            assert state.status == "connected"
        finally:
            manager.disconnect_all()

    def test_disconnect_and_automatic_reconnect_recovery(self) -> None:
        attempts = 0
        instances: list[FakeSerial] = []

        def factory(port: str, baudrate: int, timeout: float = 0.25) -> FakeSerial:
            nonlocal attempts
            attempts += 1
            if attempts == 2:
                raise SerialException("Device temporarily unplugged")
            dev = FakeSerial(port, baudrate, timeout)
            instances.append(dev)
            return dev

        manager = SerialManager(
            serial_factory=factory,
            port_lister=list,
            reconnect_base_delay=0.03,
            reconnect_max_delay=0.1,
            read_timeout=0.02,
        )
        try:
            manager.connect("esp32_wifi", "COM9")
            assert _wait_until(lambda: len(instances) == 1 and manager.get_state("esp32_wifi").status == "connected")

            # Simulate mid-stream USB disconnect
            instances[0].push_exception(SerialException("USB cable removed"))

            assert _wait_until(lambda: len(instances) == 2 and manager.get_state("esp32_wifi").status == "connected")
            instances[1].push_line(
                (
                    json.dumps(
                        {
                            "schema": "ghostscan.v1",
                            "device": "esp32_wifi",
                            "type": "pong",
                            "uptime_ms": 150,
                        }
                    )
                    + "\n"
                ).encode("utf-8")
            )
            assert _wait_until(lambda: manager.get_state("esp32_wifi").messages_received == 1)
            assert manager.get_state("esp32_wifi").reconnect_attempts >= 2
        finally:
            manager.disconnect_all()
