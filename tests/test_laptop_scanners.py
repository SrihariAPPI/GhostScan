"""Unit tests for NormalizedObservation, LaptopWifiScanner, and LaptopBleScanner."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from app.laptop_ble_scanner import LaptopBleScanError, LaptopBleScanner
from app.laptop_wifi_scanner import (
    LaptopWifiScanError,
    LaptopWifiScanner,
    normalize_windows_auth,
    parse_netsh_interfaces,
    parse_netsh_networks,
    signal_percent_to_dbm,
)
from app.models import (
    BleAdvertisementObservation,
    BleScanSummary,
    WifiObservation,
    WifiScanSnapshot,
    ble_summary_to_normalized,
    wifi_snapshot_to_normalized,
)

SAMPLE_INTERFACES_OK = """
There is 1 interface on the system:

    Name                   : Wi-Fi
    Description            : Intel(R) Wi-Fi 7 BE200 320MHz
    GUID                   : 55f36585-0575-4af9-b069-e05a560378e0
    Physical address       : 28:a4:4a:29:85:1f
    State                  : connected
"""

SAMPLE_NETWORKS_OK = """
Interface name : Wi-Fi
There are 3 networks currently visible.

SSID 1 : Campus_WiFi
    Network type            : Infrastructure
    Authentication          : WPA2-Enterprise
    Encryption              : CCMP
    BSSID 1                 : aa:bb:cc:dd:ee:01
         Signal             : 86%
         Radio type         : 802.11ax
         Band               : 5 GHz
         Channel            : 44
    BSSID 2                 : aa:bb:cc:dd:ee:01
         Signal             : 72%
         Radio type         : 802.11ax
         Band               : 5 GHz
         Channel            : 44

SSID 2 :
    Network type            : Infrastructure
    Authentication          : Open
    Encryption              : None
    BSSID 1                 : 11:22:33:44:55:66
         Signal             : 40%
         Radio type         : 802.11n
         Band               : 2.4 GHz
         Channel            : 6

SSID 3 : Café_Guest_5G
    Network type            : Infrastructure
    Authentication          : WPA3-Personal
    Encryption              : CCMP
    BSSID 1                 : de:ad:be:ef:00:11
         Signal             : 64%
         Radio type         : 802.11ac
         Band               : 5 GHz
         Channel            : 149
"""


class TestLaptopWifiScanner:
    def test_interface_parsing_variants_and_unsupported_os(self) -> None:
        ok_status = parse_netsh_interfaces(SAMPLE_INTERFACES_OK)
        assert ok_status.available is True
        assert ok_status.status == "available"
        assert "Intel(R) Wi-Fi 7 BE200" in (ok_status.detail or "")

        missing = parse_netsh_interfaces("There is no wireless interface on the system.")
        assert missing.available is False
        assert missing.status == "unavailable"

        stopped = parse_netsh_interfaces("The Wireless AutoConfig Service (wlansvc) is not running.")
        assert stopped.available is False
        assert stopped.status == "unavailable"

        denied = parse_netsh_interfaces("This operation requires location permission to access Wi-Fi.")
        assert denied.available is False
        assert denied.status == "permission_denied"

        linux_scanner = LaptopWifiScanner(platform_name="linux", trigger_wlan_refresh=False)
        linux_status = linux_scanner.probe_adapter()
        assert linux_status.available is False
        assert linux_status.status == "unsupported"

    def test_netsh_network_parsing_dedup_hidden_and_auth_normalization(self) -> None:
        assert normalize_windows_auth("WPA2-Personal") == "WPA2_PSK"
        assert normalize_windows_auth("Open") == "OPEN"
        assert signal_percent_to_dbm(86) == -57

        networks = parse_netsh_networks(SAMPLE_NETWORKS_OK, scan_id=3, observed_at="2026-12-05T12:00:00Z")
        assert len(networks) == 3  # Duplicate BSSID deduplicated keeping stronger 86%
        assert networks[0].ssid == "Campus_WiFi"
        assert networks[0].bssid == "AA:BB:CC:DD:EE:01"
        assert networks[0].auth == "WPA2_ENTERPRISE"
        assert networks[0].channel == 44
        assert networks[0].rssi == -57

        hidden_net = next(n for n in networks if n.bssid == "11:22:33:44:55:66")
        assert hidden_net.hidden is True
        assert hidden_net.ssid == ""
        assert hidden_net.auth == "OPEN"

        unicode_net = next(n for n in networks if n.bssid == "DE:AD:BE:EF:00:11")
        assert unicode_net.ssid == "Café_Guest_5G"
        assert unicode_net.auth == "WPA3_PSK"

    def test_scan_once_returns_normalized_observations_and_handles_permission_error(self) -> None:
        def ok_runner(cmd: list[str]) -> tuple[int, str, str]:
            if "interfaces" in cmd:
                return 0, SAMPLE_INTERFACES_OK, ""
            return 0, SAMPLE_NETWORKS_OK, ""

        scanner = LaptopWifiScanner(
            platform_name="win32",
            command_runner=ok_runner,
            trigger_wlan_refresh=False,
        )
        snapshot, normalized = scanner.scan_once(scan_id=5)
        assert snapshot.source == "laptop"
        assert snapshot.source_mode == "laptop_only"
        assert snapshot.source_device == "laptop_wifi_adapter"
        assert snapshot.ap_count == 3
        assert len(normalized) == 3
        assert normalized[0].source_mode == "laptop_only"
        assert normalized[0].observation_type == "wifi"
        assert normalized[0].channel == 44

        def denied_runner(cmd: list[str]) -> tuple[int, str, str]:
            if "interfaces" in cmd:
                return 0, SAMPLE_INTERFACES_OK, ""
            return 1, "", "Access denied: requires location permission"

        denied_scanner = LaptopWifiScanner(
            platform_name="win32",
            command_runner=denied_runner,
            trigger_wlan_refresh=False,
        )
        with pytest.raises(LaptopWifiScanError) as exc_info:
            denied_scanner.scan_once(scan_id=6)
        assert exc_info.value.status == "permission_denied"


class TestLaptopBleScanner:
    def test_ble_scan_extracts_metadata_and_deduplicates(self) -> None:
        async def fake_discover(_timeout: float):
            return {
                "dev1": (
                    SimpleNamespace(address="aa:bb:cc:11:22:33", name="Beacon_A", rssi=-64),
                    SimpleNamespace(
                        local_name="Beacon_A",
                        rssi=-62,
                        service_uuids=["0000fe9f-0000-1000-8000-00805f9b34fb"],
                        manufacturer_data={76: b"\x02\x15\x00\x01"},
                    ),
                ),
                "dev1_dup": (
                    SimpleNamespace(address="AA:BB:CC:11:22:33", name="Beacon_A", rssi=-75),
                    SimpleNamespace(
                        local_name="Beacon_A",
                        rssi=-75,
                        service_uuids=["0000fe9f-0000-1000-8000-00805f9b34fb"],
                        manufacturer_data={76: b"\x02\x15\x00\x01"},
                    ),
                ),
                "dev2_unnamed": (
                    SimpleNamespace(address="11:22:33:44:55:66", name=None, rssi=-80),
                    SimpleNamespace(
                        local_name=None,
                        rssi=-80,
                        service_uuids=[],
                        manufacturer_data={},
                    ),
                ),
            }

        async def _run() -> None:
            scanner = LaptopBleScanner(discover_fn=fake_discover)
            status = await scanner.probe_adapter()
            assert status.available is True
            assert status.status == "available"

            summary, normalized = await scanner.scan_once(scan_id=2, duration_seconds=1.0)
            assert summary.adv_count == 2
            assert summary.manufacturer_counts == {"0x004C": 1}
            assert summary.rssi_max == -62
            assert summary.rssi_min == -80

            assert len(normalized) == 2
            first = normalized[0]
            assert first.source_mode == "laptop_only"
            assert first.source_device == "laptop_ble_adapter"
            assert first.observation_type == "ble"
            assert first.ssid_or_name == "Beacon_A"
            assert first.bssid_or_address == "AA:BB:CC:11:22:33"
            assert first.manufacturer_data == {"0x004C": "4 bytes"}
            assert normalized[1].ssid_or_name is None

        asyncio.run(_run())

    def test_ble_unavailable_does_not_affect_wifi_scanning(self) -> None:
        async def failing_discover(_timeout: float):
            raise OSError("Bluetooth radio is turned off / unavailable")

        async def _run() -> None:
            ble_scanner = LaptopBleScanner(discover_fn=failing_discover)
            ble_status = await ble_scanner.probe_adapter()
            assert ble_status.available is False
            assert ble_status.status == "unavailable"

            with pytest.raises(LaptopBleScanError) as exc_info:
                await ble_scanner.scan_once(scan_id=1)
            assert exc_info.value.status == "unavailable"

        asyncio.run(_run())

        # Wi-Fi scanner still works completely independently
        wifi_scanner = LaptopWifiScanner(
            platform_name="win32",
            command_runner=lambda cmd: (
                (0, SAMPLE_INTERFACES_OK, "")
                if "interfaces" in cmd
                else (0, SAMPLE_NETWORKS_OK, "")
            ),
            trigger_wlan_refresh=False,
        )
        snap, norm = wifi_scanner.scan_once(scan_id=1)
        assert snap.ap_count == 3
        assert len(norm) == 3


class TestNormalizedObservationConverters:
    def test_wifi_and_ble_normalization_for_microcontroller_mode(self) -> None:
        snap = WifiScanSnapshot(
            scan_id=9,
            started_at="2026-12-05T12:00:00Z",
            completed_at="2026-12-05T12:00:02Z",
            duration_ms=2000,
            ap_count=1,
            source="hardware",
            networks=[
                WifiObservation(
                    ssid="Office_Net",
                    bssid="AA:11:22:33:44:55",
                    rssi=-55,
                    channel=6,
                    auth="WPA2_PSK",
                    hidden=False,
                    observed_at="2026-12-05T12:00:01Z",
                    scan_id=9,
                )
            ],
        )
        wifi_norm = wifi_snapshot_to_normalized(snap)
        assert len(wifi_norm) == 1
        assert wifi_norm[0].source_mode == "microcontroller"
        assert wifi_norm[0].source_device == "esp32_wifi"
        assert wifi_norm[0].service_uuids is None

        ble_sum = BleScanSummary(
            scan_id=4,
            started_at="2026-12-05T12:00:00Z",
            completed_at="2026-12-05T12:00:03Z",
            duration_ms=3000,
            adv_count=1,
            observations=[
                BleAdvertisementObservation(
                    rssi=-70,
                    adv_type="PASSIVE_ADV",
                    service_uuids=["FE9F"],
                    manufacturer_id="0x00E0",
                    observed_at="2026-12-05T12:00:02Z",
                    scan_id=4,
                )
            ],
        )
        ble_norm = ble_summary_to_normalized(ble_sum)
        assert len(ble_norm) == 1
        assert ble_norm[0].source_mode == "microcontroller"
        assert ble_norm[0].source_device == "esp32_c6_ble"
        assert ble_norm[0].bssid_or_address is None
        assert ble_norm[0].manufacturer_data == {"company_id": "0x00E0"}
