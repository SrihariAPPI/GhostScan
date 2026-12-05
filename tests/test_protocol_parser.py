"""Unit tests for ghostscan.v1 JSON Lines parser and WifiScanAssembler."""

from __future__ import annotations

import json

import pytest

from app.models import (
    AckMessage,
    BleAdvMessage,
    BootMessage,
    ErrorMessage,
    PongMessage,
    StatusMessage,
    WifiApMessage,
    WifiScanEndMessage,
    WifiScanStartMessage,
)
from app.serial_manager import (
    MAX_LINE_LENGTH,
    ProtocolParseError,
    WifiScanAssembler,
    parse_protocol_line,
)


class TestProtocolParserValid:
    def test_parses_all_nine_message_types(self) -> None:
        samples = [
            (
                {
                    "schema": "ghostscan.v1",
                    "device": "esp32_wifi",
                    "type": "boot",
                    "fw_version": "1.0.0",
                    "scan_interval_ms": 5000,
                    "scanning_enabled": True,
                    "passive": True,
                    "uptime_ms": 205,
                },
                BootMessage,
            ),
            (
                {
                    "schema": "ghostscan.v1",
                    "device": "esp32_wifi",
                    "type": "wifi_scan_start",
                    "scan_id": 1,
                    "passive": True,
                    "uptime_ms": 210,
                },
                WifiScanStartMessage,
            ),
            (
                {
                    "schema": "ghostscan.v1",
                    "device": "esp32_wifi",
                    "type": "wifi_ap",
                    "scan_id": 1,
                    "ssid": "Campus_WiFi",
                    "bssid": "aa:bb:cc:dd:ee:ff",
                    "rssi": -58,
                    "channel": 6,
                    "auth": "WPA2_PSK",
                    "hidden": False,
                    "uptime_ms": 2500,
                },
                WifiApMessage,
            ),
            (
                {
                    "schema": "ghostscan.v1",
                    "device": "esp32_wifi",
                    "type": "wifi_scan_end",
                    "scan_id": 1,
                    "ap_count": 1,
                    "duration_ms": 2290,
                    "uptime_ms": 2505,
                },
                WifiScanEndMessage,
            ),
            (
                {
                    "schema": "ghostscan.v1",
                    "device": "esp32_wifi",
                    "type": "status",
                    "fw_version": "1.0.0",
                    "scanning_enabled": True,
                    "scan_interval_ms": 5000,
                    "scan_seq": 3,
                    "last_ap_count": 7,
                    "uptime_ms": 9000,
                },
                StatusMessage,
            ),
            (
                {
                    "schema": "ghostscan.v1",
                    "device": "esp32_wifi",
                    "type": "ack",
                    "command": "INTERVAL",
                    "ok": True,
                    "scan_interval_ms": 10000,
                    "uptime_ms": 9100,
                },
                AckMessage,
            ),
            (
                {
                    "schema": "ghostscan.v1",
                    "device": "esp32_wifi",
                    "type": "ack",
                    "command": "BADCMD",
                    "ok": False,
                    "error": "UNKNOWN_COMMAND",
                    "uptime_ms": 9110,
                },
                AckMessage,
            ),
            (
                {
                    "schema": "ghostscan.v1",
                    "device": "esp32_wifi",
                    "type": "pong",
                    "uptime_ms": 9200,
                },
                PongMessage,
            ),
            (
                {
                    "schema": "ghostscan.v1",
                    "device": "esp32_wifi",
                    "type": "error",
                    "code": "SCAN_FAILED",
                    "detail": -2,
                    "scan_id": 4,
                    "uptime_ms": 9300,
                },
                ErrorMessage,
            ),
            (
                {
                    "schema": "ghostscan.v1",
                    "device": "esp32_c6_ble",
                    "type": "ble_adv",
                    "rssi": -71,
                    "adv_type": "ADV_IND",
                    "service_uuids": ["180A"],
                    "manufacturer_id": "0x004C",
                    "local_name": None,
                    "uptime_ms": 1200,
                },
                BleAdvMessage,
            ),
        ]

        for payload, expected_cls in samples:
            msg = parse_protocol_line(json.dumps(payload))
            assert isinstance(msg, expected_cls)

    def test_hidden_ssid_escaped_chars_and_bssid_normalization(self) -> None:
        hidden_ap = parse_protocol_line(
            json.dumps(
                {
                    "schema": "ghostscan.v1",
                    "device": "esp32_wifi",
                    "type": "wifi_ap",
                    "scan_id": 2,
                    "ssid": "",
                    "bssid": "10:20:30:ab:cd:ef",
                    "rssi": -79,
                    "channel": 11,
                    "auth": "WPA2_PSK",
                    "hidden": True,
                    "uptime_ms": 1000,
                }
            )
        )
        assert isinstance(hidden_ap, WifiApMessage)
        assert hidden_ap.hidden is True
        assert hidden_ap.ssid == ""
        assert hidden_ap.bssid == "10:20:30:AB:CD:EF"

        escaped_ssid = 'Cafe "Free"\\WiFi\n\x01'
        escaped_ap = parse_protocol_line(
            json.dumps(
                {
                    "schema": "ghostscan.v1",
                    "device": "esp32_wifi",
                    "type": "wifi_ap",
                    "scan_id": 2,
                    "ssid": escaped_ssid,
                    "bssid": "AA:BB:CC:11:22:33",
                    "rssi": -65,
                    "channel": 1,
                    "auth": "OPEN",
                    "hidden": False,
                    "uptime_ms": 1001,
                }
            )
        )
        assert isinstance(escaped_ap, WifiApMessage)
        assert escaped_ap.ssid == escaped_ssid


class TestProtocolParserErrors:
    @pytest.mark.parametrize("raw", ["", "   \r\n  ", "\t"])
    def test_rejects_empty_lines(self, raw: str) -> None:
        with pytest.raises(ProtocolParseError) as exc_info:
            parse_protocol_line(raw)
        assert exc_info.value.reason == "empty_line"

    def test_rejects_oversized_line(self) -> None:
        oversized = "{" + ("a" * (MAX_LINE_LENGTH + 10)) + "}"
        with pytest.raises(ProtocolParseError) as exc_info:
            parse_protocol_line(oversized)
        assert exc_info.value.reason == "line_too_long"

    @pytest.mark.parametrize("raw", ["{truncated", "[1, 2, 3]", '"just-a-string"'])
    def test_rejects_invalid_json_or_non_object(self, raw: str) -> None:
        with pytest.raises(ProtocolParseError) as exc_info:
            parse_protocol_line(raw)
        assert exc_info.value.reason == "invalid_json"

    @pytest.mark.parametrize(
        "payload",
        [
            {"schema": "wrong.v0", "device": "esp32_wifi", "type": "pong", "uptime_ms": 1},
            {"schema": "ghostscan.v1", "device": "esp32_wifi", "type": "unknown_msg", "uptime_ms": 1},
            {"schema": "ghostscan.v1", "device": "esp32_wifi", "type": "pong"},  # missing uptime_ms
            {
                "schema": "ghostscan.v1",
                "device": "esp32_wifi",
                "type": "pong",
                "uptime_ms": 1,
                "extra_field": 42,
            },
            {
                "schema": "ghostscan.v1",
                "device": "esp32_wifi",
                "type": "wifi_ap",
                "scan_id": 1,
                "ssid": "BadMac",
                "bssid": "INVALID-MAC",
                "rssi": -50,
                "channel": 6,
                "auth": "OPEN",
                "hidden": False,
                "uptime_ms": 100,
            },
            {
                "schema": "ghostscan.v1",
                "device": "esp32_wifi",
                "type": "wifi_ap",
                "scan_id": 1,
                "ssid": "HighRssi",
                "bssid": "AA:BB:CC:DD:EE:FF",
                "rssi": 5,
                "channel": 6,
                "auth": "OPEN",
                "hidden": False,
                "uptime_ms": 100,
            },
            {
                "schema": "ghostscan.v1",
                "device": "esp32_wifi",
                "type": "wifi_ap",
                "scan_id": 1,
                "ssid": "LowRssi",
                "bssid": "AA:BB:CC:DD:EE:FF",
                "rssi": -150,
                "channel": 6,
                "auth": "OPEN",
                "hidden": False,
                "uptime_ms": 100,
            },
        ],
    )
    def test_rejects_schema_violations(self, payload: dict) -> None:
        with pytest.raises(ProtocolParseError) as exc_info:
            parse_protocol_line(json.dumps(payload))
        assert exc_info.value.reason == "schema_validation_failed"


class TestWifiScanAssembler:
    def test_complete_scan_sorted_and_deduplicated(self) -> None:
        assembler = WifiScanAssembler()
        assert (
            assembler.handle_message(
                parse_protocol_line(
                    json.dumps(
                        {
                            "schema": "ghostscan.v1",
                            "device": "esp32_wifi",
                            "type": "wifi_scan_start",
                            "scan_id": 1,
                            "passive": True,
                            "uptime_ms": 100,
                        }
                    )
                ),
                observed_at="2026-12-05T07:00:00Z",
            )
            is None
        )

        aps = [
            ("Weak_Net", "AA:AA:AA:AA:AA:01", -82, 1),
            ("Strong_Net", "AA:AA:AA:AA:AA:02", -45, 6),
            ("Strong_Net", "AA:AA:AA:AA:AA:02", -52, 6),  # weaker duplicate ignored
            ("Mid_Net", "AA:AA:AA:AA:AA:03", -63, 11),
        ]
        for idx, (ssid, bssid, rssi, ch) in enumerate(aps):
            res = assembler.handle_message(
                parse_protocol_line(
                    json.dumps(
                        {
                            "schema": "ghostscan.v1",
                            "device": "esp32_wifi",
                            "type": "wifi_ap",
                            "scan_id": 1,
                            "ssid": ssid,
                            "bssid": bssid,
                            "rssi": rssi,
                            "channel": ch,
                            "auth": "WPA2_PSK",
                            "hidden": False,
                            "uptime_ms": 200 + idx,
                        }
                    )
                ),
                observed_at="2026-12-05T07:00:01Z",
            )
            assert res is None

        snapshot = assembler.handle_message(
            parse_protocol_line(
                json.dumps(
                    {
                        "schema": "ghostscan.v1",
                        "device": "esp32_wifi",
                        "type": "wifi_scan_end",
                        "scan_id": 1,
                        "ap_count": 3,
                        "duration_ms": 1500,
                        "uptime_ms": 1600,
                    }
                )
            ),
            observed_at="2026-12-05T07:00:02Z",
        )
        assert snapshot is not None
        assert snapshot.scan_id == 1
        assert snapshot.ap_count == 3
        assert [n.ssid for n in snapshot.networks] == ["Strong_Net", "Mid_Net", "Weak_Net"]
        assert snapshot.networks[0].rssi == -45

    def test_interrupted_scan_and_scan_failed_error(self) -> None:
        assembler = WifiScanAssembler()
        assembler.handle_message(
            parse_protocol_line(
                json.dumps(
                    {
                        "schema": "ghostscan.v1",
                        "device": "esp32_wifi",
                        "type": "wifi_scan_start",
                        "scan_id": 1,
                        "passive": True,
                        "uptime_ms": 10,
                    }
                )
            )
        )
        # New scan starts without wifi_scan_end for scan 1
        assembler.handle_message(
            parse_protocol_line(
                json.dumps(
                    {
                        "schema": "ghostscan.v1",
                        "device": "esp32_wifi",
                        "type": "wifi_scan_start",
                        "scan_id": 2,
                        "passive": True,
                        "uptime_ms": 20,
                    }
                )
            )
        )
        assert assembler.incomplete_scans_dropped == 1

        # SCAN_FAILED cancels active scan 2
        res = assembler.handle_message(
            parse_protocol_line(
                json.dumps(
                    {
                        "schema": "ghostscan.v1",
                        "device": "esp32_wifi",
                        "type": "error",
                        "code": "SCAN_FAILED",
                        "detail": -2,
                        "scan_id": 2,
                        "uptime_ms": 30,
                    }
                )
            )
        )
        assert res is None
        assert assembler.incomplete_scans_dropped == 2

    def test_ap_without_scan_start_auto_initializes_batch(self) -> None:
        assembler = WifiScanAssembler()
        assembler.handle_message(
            parse_protocol_line(
                json.dumps(
                    {
                        "schema": "ghostscan.v1",
                        "device": "esp32_wifi",
                        "type": "wifi_ap",
                        "scan_id": 7,
                        "ssid": "LateJoin_AP",
                        "bssid": "11:22:33:44:55:66",
                        "rssi": -60,
                        "channel": 1,
                        "auth": "OPEN",
                        "hidden": False,
                        "uptime_ms": 500,
                    }
                )
            )
        )
        snapshot = assembler.handle_message(
            parse_protocol_line(
                json.dumps(
                    {
                        "schema": "ghostscan.v1",
                        "device": "esp32_wifi",
                        "type": "wifi_scan_end",
                        "scan_id": 7,
                        "ap_count": 1,
                        "duration_ms": 900,
                        "uptime_ms": 1400,
                    }
                )
            )
        )
        assert snapshot is not None
        assert snapshot.ap_count == 1
        assert snapshot.networks[0].ssid == "LateJoin_AP"
