"""Unit tests for GhostScan SQLite persistence layer."""

from __future__ import annotations

from app.models import TrustedProfileCreate, WifiObservation, WifiScanSnapshot
from app.storage import GhostScanStorage


class TestGhostScanStorage:
    def test_trusted_profile_crud_and_normalization(self) -> None:
        storage = GhostScanStorage(":memory:")
        try:
            created = storage.create_trusted_profile(
                TrustedProfileCreate(
                    name="  Main Campus Wi-Fi  ",
                    ssid="  Campus_Net  ",
                    expected_bssids=["aa:bb:cc:dd:ee:01", "AA:BB:CC:DD:EE:01", "11:22:33:44:55:66"],
                    expected_auth_modes=["wpa2_enterprise", "wpa3_psk"],
                    official_portal_domain=" Portal.Campus.EDU. ",
                    notes="Verified IT helpdesk profile",
                )
            )
            assert created.id == 1
            assert created.name == "Main Campus Wi-Fi"
            assert created.ssid == "Campus_Net"
            assert created.expected_bssids == ["AA:BB:CC:DD:EE:01", "11:22:33:44:55:66"]
            assert created.expected_auth_modes == ["WPA2_ENTERPRISE", "WPA3_PSK"]
            assert created.official_portal_domain == "portal.campus.edu"

            fetched = storage.get_trusted_profile(created.id)
            assert fetched is not None
            assert fetched.ssid == "Campus_Net"

            listed = storage.list_trusted_profiles()
            assert len(listed) == 1

            updated = storage.update_trusted_profile(
                created.id,
                TrustedProfileCreate(
                    name="Updated Campus Wi-Fi",
                    ssid="Campus_Net",
                    expected_bssids=["AA:BB:CC:DD:EE:01"],
                    expected_auth_modes=["WPA3_PSK"],
                    official_portal_domain="login.campus.edu",
                    notes="Upgraded to WPA3",
                ),
            )
            assert updated is not None
            assert updated.name == "Updated Campus Wi-Fi"
            assert updated.official_portal_domain == "login.campus.edu"

            assert storage.update_trusted_profile(999, TrustedProfileCreate(name="X", ssid="X")) is None
            assert storage.delete_trusted_profile(created.id) is True
            assert storage.delete_trusted_profile(created.id) is False
            assert storage.get_trusted_profile(created.id) is None
        finally:
            storage.close()

    def test_scan_snapshot_round_trip(self) -> None:
        storage = GhostScanStorage(":memory:")
        try:
            snap = WifiScanSnapshot(
                scan_id=4,
                started_at="2026-12-05T07:10:00Z",
                completed_at="2026-12-05T07:10:02Z",
                duration_ms=2000,
                ap_count=2,
                source="hardware",
                networks=[
                    WifiObservation(
                        ssid="Cafe_Net",
                        bssid="aa:11:22:33:44:55",
                        rssi=-55,
                        channel=6,
                        auth="WPA2_PSK",
                        hidden=False,
                        observed_at="2026-12-05T07:10:01Z",
                        scan_id=4,
                    ),
                    WifiObservation(
                        ssid="",
                        bssid="bb:11:22:33:44:55",
                        rssi=-81,
                        channel=11,
                        auth="OPEN",
                        hidden=True,
                        observed_at="2026-12-05T07:10:01Z",
                        scan_id=4,
                    ),
                ],
            )
            row_id = storage.save_scan_snapshot(snap)
            assert row_id == 1

            history = storage.list_scan_history(limit=10)
            assert len(history) == 1
            assert history[0].scan_id == 4
            assert history[0].ap_count == 2
            assert history[0].networks[0].bssid == "AA:11:22:33:44:55"
            assert history[0].networks[1].hidden is True
        finally:
            storage.close()

    def test_assessment_round_trip(self) -> None:
        storage = GhostScanStorage(":memory:")
        try:
            saved = storage.save_assessment(
                target_ssid="Airport_Free_WiFi",
                target_bssid="DE:AD:BE:EF:00:01",
                portal_url="https://portal.example.org/login",
                overall_risk="MEDIUM",
                summary="Unverified portal domain requires caution",
                report={"findings": [{"severity": "MEDIUM", "code": "UNVERIFIED_DOMAIN"}]},
            )
            assert saved.id == 1
            assert saved.overall_risk == "MEDIUM"

            fetched = storage.get_assessment(saved.id)
            assert fetched is not None
            assert fetched.report["findings"][0]["code"] == "UNVERIFIED_DOMAIN"
            assert len(storage.list_assessments()) == 1
            assert storage.get_assessment(999) is None
        finally:
            storage.close()
