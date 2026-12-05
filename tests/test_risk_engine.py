"""Unit tests for the dedicated RiskEngine module."""

from __future__ import annotations

from pathlib import Path

from app.models import TrustedProfile, WifiObservation
from app.portal_analyzer import PortalAnalyzer
from app.risk_engine import RiskEngine
from app.wifi_analyzer import WifiAnalyzer

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "backend" / "fixtures"


def _campus_profile() -> TrustedProfile:
    return TrustedProfile(
        id=1,
        name="University Main Wi-Fi",
        ssid="Campus_WiFi",
        expected_bssids=["AA:BB:CC:DD:EE:01"],
        expected_auth_modes=["WPA2_ENTERPRISE"],
        official_portal_domain="wifi.campus.edu",
        notes="Official campus profile",
        created_at="2026-12-05T07:00:00Z",
        updated_at="2026-12-05T07:00:00Z",
    )


def _obs(
    ssid: str,
    bssid: str = "AA:BB:CC:DD:EE:01",
    auth: str = "WPA2_ENTERPRISE",
    hidden: bool = False,
) -> WifiObservation:
    return WifiObservation(
        ssid=ssid,
        bssid=bssid,
        rssi=-54,
        channel=6,
        auth=auth,
        hidden=hidden,
        observed_at="2026-12-05T07:00:00Z",
        scan_id=1,
    )


class TestRiskEngine:
    def test_scenario_a_verified_wifi_and_verified_portal_is_low_high_confidence(self) -> None:
        wifi_ana = WifiAnalyzer()
        portal_ana = PortalAnalyzer()
        engine = RiskEngine()

        net = wifi_ana.analyze_observation(_obs("Campus_WiFi"), [_campus_profile()])
        html = (FIXTURES_DIR / "trusted_portal.html").read_text(encoding="utf-8")
        portal = portal_ana.analyze_html("https://wifi.campus.edu/portal", html, "wifi.campus.edu")

        report = engine.assess(net, portal)
        overall = report["overall_assessment"]

        assert overall["risk_level"] == "LOW"
        assert overall["confidence"] == "HIGH"
        assert overall["verification_label"] == "Verified against configured reference"
        assert "SAFE" not in overall["verification_label"].upper()
        assert overall["triggering_evidence"] == []
        assert "do not prove" in overall["disclaimer"].lower()

    def test_non_accusatory_guards_single_lookalike_or_bssid_not_high(self) -> None:
        wifi_ana = WifiAnalyzer()
        engine = RiskEngine()

        lookalike_net = wifi_ana.analyze_observation(
            _obs("Campus_W1Fi", bssid="12:34:56:78:9A:BC", auth="WPA2_PSK"),
            [_campus_profile()],
        )
        r1 = engine.assess(lookalike_net, None)["overall_assessment"]
        assert r1["risk_level"] == "MEDIUM"
        assert r1["confidence"] == "MEDIUM"

        bssid_net = wifi_ana.analyze_observation(
            _obs("Campus_WiFi", bssid="DE:AD:BE:EF:00:99", auth="WPA2_ENTERPRISE"),
            [_campus_profile()],
        )
        r2 = engine.assess(bssid_net, None)["overall_assessment"]
        assert r2["risk_level"] == "MEDIUM"

    def test_cross_domain_correlation_elevates_medium_wifi_plus_medium_portal_to_high(self) -> None:
        wifi_ana = WifiAnalyzer()
        portal_ana = PortalAnalyzer()
        engine = RiskEngine()

        # MEDIUM Wi-Fi (lookalike WPA2) + MEDIUM portal (HTTPS Punycode portal)
        net = wifi_ana.analyze_observation(
            _obs("Campus_W1Fi", bssid="12:34:56:78:9A:BC", auth="WPA2_PSK"),
            [_campus_profile()],
        )
        portal = portal_ana.analyze_html(
            url="https://xn--campu-9sa.example/login",
            html="<html><body><form><input type='checkbox' name='terms' /></form></body></html>",
        )
        assert net.risk_level == "MEDIUM"
        assert portal.risk_level == "MEDIUM"

        overall = engine.assess(net, portal)["overall_assessment"]
        assert overall["risk_level"] == "HIGH"
        assert overall["confidence"] == "HIGH"
        codes = {item["code"] for item in overall["triggering_evidence"]}
        assert "CROSS_DOMAIN_NETWORK_AND_PORTAL_ANOMALY" in codes
        assert "correlated" in overall["classification_reason"].lower()

    def test_scenario_c_open_wifi_and_suspicious_otp_portal(self) -> None:
        wifi_ana = WifiAnalyzer()
        portal_ana = PortalAnalyzer()
        engine = RiskEngine()

        net = wifi_ana.analyze_observation(
            _obs("Campus_Guest_Open", bssid="DE:AD:BE:EF:20:01", auth="OPEN"),
            [_campus_profile()],
        )
        html = (FIXTURES_DIR / "suspicious_otp_portal.html").read_text(encoding="utf-8")
        portal = portal_ana.analyze_html(
            "http://wifi-campus-edu-login.example/verify",
            html,
            "wifi.campus.edu",
        )

        overall = engine.assess(net, portal)["overall_assessment"]
        assert overall["risk_level"] == "HIGH"
        assert overall["verification_label"] == "Warning indicators detected"

    def test_unknown_when_no_evidence_or_blocked_hidden_only(self) -> None:
        wifi_ana = WifiAnalyzer()
        portal_ana = PortalAnalyzer()
        engine = RiskEngine()

        empty = engine.assess(None, None)["overall_assessment"]
        assert empty["risk_level"] == "UNKNOWN"
        assert empty["verification_label"] == "Insufficient evidence"
        assert empty["confidence"] == "LOW"

        hidden_net = wifi_ana.analyze_observation(
            _obs("", bssid="44:55:66:77:88:99", auth="WPA2_PSK", hidden=True),
            [_campus_profile()],
        )
        blocked_portal = portal_ana.analyze_url("http://127.0.0.1/admin")
        both_unknown = engine.assess(hidden_net, blocked_portal)["overall_assessment"]
        assert both_unknown["risk_level"] == "UNKNOWN"
        assert both_unknown["confidence"] == "LOW"

    def test_unverified_encrypted_network_alone_is_low_with_low_confidence(self) -> None:
        wifi_ana = WifiAnalyzer()
        engine = RiskEngine()

        net = wifi_ana.analyze_observation(
            _obs("Cafe_5G", bssid="33:44:55:66:77:88", auth="WPA2_PSK"),
            [_campus_profile()],
        )
        overall = engine.assess(net, None)["overall_assessment"]
        assert overall["risk_level"] == "LOW"
        assert overall["confidence"] == "LOW"
        assert overall["verification_label"] == "Unverified"
        assert len(overall["missing_evidence"]) >= 2
