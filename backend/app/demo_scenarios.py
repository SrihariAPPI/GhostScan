"""Controlled demonstration scenarios (A, B, C) and allowlisted offline HTML fixtures."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .models import TrustedProfile, WifiObservation, WifiScanSnapshot

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"

SAFE_FIXTURES: dict[str, dict[str, str]] = {
    "trusted_portal.html": {
        "name": "trusted_portal.html",
        "title": "Scenario A — Authorized Campus Guest Portal",
        "suggested_url": "https://wifi.campus.edu/portal",
        "official_domain": "wifi.campus.edu",
        "description": "Clean HTTPS portal requesting only terms acceptance and an optional visitor voucher.",
    },
    "suspicious_otp_portal.html": {
        "name": "suspicious_otp_portal.html",
        "title": "Scenario C1 — Simulated Credential & OTP Portal",
        "suggested_url": "http://wifi-campus-edu-login.example/verify",
        "official_domain": "wifi.campus.edu",
        "description": "Unencrypted HTTP lookalike domain requesting account password, phone number, and SMS OTP.",
    },
    "excessive_info_portal.html": {
        "name": "excessive_info_portal.html",
        "title": "Scenario C2 — Simulated Excessive Information Portal",
        "suggested_url": "https://guest-verify.example/pay",
        "official_domain": "airport-guest.example",
        "description": "Requests payment card, CVV, and government ID while submitting to an HTTP cross-domain endpoint.",
    },
}

DEMO_SCENARIOS: dict[str, dict[str, Any]] = {
    "trusted": {
        "id": "trusted",
        "label": "Scenario A: Trusted Network & Authorized Portal",
        "description": (
            "Demonstrates an exact trusted profile match (Campus_WiFi, expected BSSID & "
            "WPA2_ENTERPRISE) paired with an authorized HTTPS guest portal."
        ),
        "default_portal_url": "https://wifi.campus.edu/portal",
        "default_official_domain": "wifi.campus.edu",
        "default_fixture_name": "trusted_portal.html",
    },
    "lookalike_wifi": {
        "id": "lookalike_wifi",
        "label": "Scenario B: Lookalike Wi-Fi & Mismatched Trusted Profile",
        "description": (
            "Demonstrates a legitimate Campus_WiFi AP alongside a lookalike Campus_WiFi_Free (OPEN), "
            "an unexpected-BSSID OPEN Campus_WiFi downgrade, and a WPA2 lookalike Campus_W1Fi."
        ),
        "default_portal_url": "https://wifi.campus.edu/portal",
        "default_official_domain": "wifi.campus.edu",
        "default_fixture_name": "trusted_portal.html",
    },
    "suspicious_portal": {
        "id": "suspicious_portal",
        "label": "Scenario C: Simulated Suspicious Captive Portal",
        "description": (
            "Demonstrates open guest networks paired with simulated captive portal fixtures "
            "requesting passwords, SMS OTPs, or excessive payment/government ID fields."
        ),
        "default_portal_url": "http://wifi-campus-edu-login.example/verify",
        "default_official_domain": "wifi.campus.edu",
        "default_fixture_name": "suspicious_otp_portal.html",
    },
}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def list_demo_scenarios() -> list[dict[str, Any]]:
    """Return metadata for all available controlled demo scenarios."""
    return [dict(item) for item in DEMO_SCENARIOS.values()]


def list_safe_fixtures() -> list[dict[str, str]]:
    """Return metadata for allowlisted offline HTML test fixtures."""
    return [dict(item) for item in SAFE_FIXTURES.values()]


def load_safe_fixture_html(fixture_name: str) -> str:
    """Load an allowlisted offline HTML fixture strictly from backend/fixtures/."""
    cleaned = fixture_name.strip()
    if cleaned not in SAFE_FIXTURES:
        raise ValueError(f"Unknown or disallowed fixture: {fixture_name!r}")
    target = (FIXTURES_DIR / cleaned).resolve()
    if target.parent != FIXTURES_DIR.resolve() or not target.is_file():
        raise ValueError(f"Fixture file missing: {cleaned!r}")
    return target.read_text(encoding="utf-8")


def build_demo_scenario_data(
    scenario_id: str,
) -> tuple[dict[str, Any], list[TrustedProfile], WifiScanSnapshot]:
    """Construct controlled profiles and Wi-Fi observations for a named demo scenario."""
    if scenario_id not in DEMO_SCENARIOS:
        raise ValueError(f"Unknown demo scenario: {scenario_id!r}")

    now = _utc_now_iso()
    meta = dict(DEMO_SCENARIOS[scenario_id])

    campus_profile = TrustedProfile(
        id=9001,
        name="University Main Wi-Fi",
        ssid="Campus_WiFi",
        expected_bssids=["AA:BB:CC:DD:EE:01"],
        expected_auth_modes=["WPA2_ENTERPRISE"],
        official_portal_domain="wifi.campus.edu",
        notes="Controlled Demo Reference Profile",
        created_at=now,
        updated_at=now,
    )

    airport_profile = TrustedProfile(
        id=9002,
        name="Airport Guest Network",
        ssid="Airport_Guest",
        expected_bssids=["AA:BB:CC:DD:EE:20"],
        expected_auth_modes=["OPEN", "OWE"],
        official_portal_domain="airport-guest.example",
        notes="Controlled Demo Airport Reference Profile",
        created_at=now,
        updated_at=now,
    )

    if scenario_id == "trusted":
        profiles = [campus_profile]
        networks = [
            WifiObservation(
                ssid="Campus_WiFi",
                bssid="AA:BB:CC:DD:EE:01",
                rssi=-52,
                channel=6,
                auth="WPA2_ENTERPRISE",
                hidden=False,
                observed_at=now,
                scan_id=1,
            ),
            WifiObservation(
                ssid="Library_Guest_5G",
                bssid="10:20:30:40:50:01",
                rssi=-64,
                channel=11,
                auth="WPA2_PSK",
                hidden=False,
                observed_at=now,
                scan_id=1,
            ),
            WifiObservation(
                ssid="Faculty_Lab_WPA3",
                bssid="10:20:30:40:50:02",
                rssi=-71,
                channel=1,
                auth="WPA3_PSK",
                hidden=False,
                observed_at=now,
                scan_id=1,
            ),
        ]
    elif scenario_id == "lookalike_wifi":
        profiles = [campus_profile]
        networks = [
            WifiObservation(
                ssid="Campus_WiFi_Free",
                bssid="DE:AD:BE:EF:10:01",
                rssi=-44,
                channel=6,
                auth="OPEN",
                hidden=False,
                observed_at=now,
                scan_id=2,
            ),
            WifiObservation(
                ssid="Campus_WiFi",
                bssid="DE:AD:BE:EF:10:02",
                rssi=-48,
                channel=1,
                auth="OPEN",
                hidden=False,
                observed_at=now,
                scan_id=2,
            ),
            WifiObservation(
                ssid="Campus_WiFi",
                bssid="AA:BB:CC:DD:EE:01",
                rssi=-61,
                channel=6,
                auth="WPA2_ENTERPRISE",
                hidden=False,
                observed_at=now,
                scan_id=2,
            ),
            WifiObservation(
                ssid="Campus_W1Fi",
                bssid="DE:AD:BE:EF:10:03",
                rssi=-66,
                channel=11,
                auth="WPA2_PSK",
                hidden=False,
                observed_at=now,
                scan_id=2,
            ),
        ]
    else:  # suspicious_portal
        profiles = [campus_profile, airport_profile]
        networks = [
            WifiObservation(
                ssid="Campus_Guest_Open",
                bssid="DE:AD:BE:EF:20:01",
                rssi=-50,
                channel=6,
                auth="OPEN",
                hidden=False,
                observed_at=now,
                scan_id=3,
            ),
            WifiObservation(
                ssid="Airport_HighSpeed_Free",
                bssid="DE:AD:BE:EF:20:02",
                rssi=-55,
                channel=11,
                auth="OPEN",
                hidden=False,
                observed_at=now,
                scan_id=3,
            ),
        ]

    snapshot = WifiScanSnapshot(
        scan_id=networks[0].scan_id,
        started_at=now,
        completed_at=now,
        duration_ms=1850,
        ap_count=len(networks),
        networks=networks,
        source="demo",
    )
    return meta, profiles, snapshot
