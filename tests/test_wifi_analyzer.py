"""Unit tests for WifiAnalyzer and SSID lookalike detection (including Scenarios A & B)."""

from __future__ import annotations

from app.models import TrustedProfile, WifiObservation, WifiScanSnapshot
from app.wifi_analyzer import WifiAnalyzer, compute_ssid_similarity


def _make_profile(
    profile_id: int = 1,
    name: str = "University Main Wi-Fi",
    ssid: str = "Campus_WiFi",
    expected_bssids: list[str] | None = None,
    expected_auth_modes: list[str] | None = None,
    official_portal_domain: str | None = "wifi.campus.edu",
) -> TrustedProfile:
    return TrustedProfile(
        id=profile_id,
        name=name,
        ssid=ssid,
        expected_bssids=expected_bssids if expected_bssids is not None else ["AA:BB:CC:DD:EE:01"],
        expected_auth_modes=(
            expected_auth_modes if expected_auth_modes is not None else ["WPA2_ENTERPRISE"]
        ),
        official_portal_domain=official_portal_domain,
        notes="Configured reference profile",
        created_at="2026-12-05T07:00:00Z",
        updated_at="2026-12-05T07:00:00Z",
    )


def _make_obs(
    ssid: str,
    bssid: str = "AA:BB:CC:DD:EE:01",
    rssi: int = -55,
    channel: int = 6,
    auth: str = "WPA2_ENTERPRISE",
    hidden: bool = False,
    scan_id: int = 1,
) -> WifiObservation:
    return WifiObservation(
        ssid=ssid,
        bssid=bssid,
        rssi=rssi,
        channel=channel,
        auth=auth,
        hidden=hidden,
        observed_at="2026-12-05T07:05:00Z",
        scan_id=scan_id,
    )


class TestWifiAnalyzer:
    def test_scenario_a_trusted_network_verified(self) -> None:
        analyzer = WifiAnalyzer()
        profile = _make_profile()
        obs = _make_obs(ssid="Campus_WiFi", bssid="AA:BB:CC:DD:EE:01", auth="WPA2_ENTERPRISE")

        result = analyzer.analyze_observation(obs, [profile])

        assert result.risk_level == "LOW"
        assert result.verification_status == "verified_against_reference"
        assert result.verification_label == "Verified against configured reference"
        assert result.confidence == "HIGH"
        assert result.match_type == "exact_ssid"
        assert result.matched_profile_id == 1
        warning_codes = [f.code for f in result.findings if f.severity in ("MEDIUM", "HIGH")]
        assert warning_codes == []
        assert "do not prove an attack" in result.disclaimer.lower()

    def test_scenario_b1_lookalike_ssid_alone_not_classified_high(self) -> None:
        analyzer = WifiAnalyzer()
        profile = _make_profile()
        obs = _make_obs(ssid="Campus_W1Fi", bssid="12:34:56:78:9A:BC", auth="WPA2_PSK")

        result = analyzer.analyze_observation(obs, [profile])

        assert result.match_type == "lookalike_ssid"
        assert result.risk_level == "MEDIUM"  # Guard: never HIGH on SSID similarity alone
        assert result.verification_status == "warning_indicators_detected"
        assert result.verification_label == "Warning indicators detected"
        assert [f.code for f in result.findings] == ["SSID_LOOKALIKE_DETECTED"]
        assert result.similarity_score is not None and result.similarity_score >= 0.9

    def test_scenario_b2_lookalike_ssid_plus_open_security_is_high(self) -> None:
        analyzer = WifiAnalyzer()
        profile = _make_profile()
        obs = _make_obs(ssid="Campus_WiFi_Free", bssid="12:34:56:78:9A:BC", auth="OPEN")

        result = analyzer.analyze_observation(obs, [profile])

        assert result.match_type == "lookalike_ssid"
        assert result.risk_level == "HIGH"
        codes = {f.code for f in result.findings}
        assert {"SSID_LOOKALIKE_DETECTED", "OPEN_NETWORK"} <= codes

    def test_scenario_b3_unexpected_bssid_alone_not_classified_high(self) -> None:
        analyzer = WifiAnalyzer()
        profile = _make_profile()
        obs = _make_obs(ssid="Campus_WiFi", bssid="DE:AD:BE:EF:00:99", auth="WPA2_ENTERPRISE")

        result = analyzer.analyze_observation(obs, [profile])

        assert result.match_type == "exact_ssid"
        assert result.risk_level == "MEDIUM"  # Guard: never HIGH on unfamiliar BSSID alone
        warning_codes = [f.code for f in result.findings if f.severity in ("MEDIUM", "HIGH")]
        assert warning_codes == ["TRUSTED_BSSID_UNEXPECTED"]

    def test_scenario_b4_unexpected_bssid_and_security_downgrade_is_high(self) -> None:
        analyzer = WifiAnalyzer()
        profile = _make_profile()
        obs = _make_obs(ssid="Campus_WiFi", bssid="DE:AD:BE:EF:00:99", auth="OPEN")

        result = analyzer.analyze_observation(obs, [profile])

        assert result.match_type == "exact_ssid"
        assert result.risk_level == "HIGH"
        codes = {f.code for f in result.findings}
        assert {
            "TRUSTED_BSSID_UNEXPECTED",
            "SECURITY_DOWNGRADE_VS_PROFILE",
            "OPEN_NETWORK",
        } <= codes

    def test_unicode_homoglyph_and_trailing_space_lookalike_detection(self) -> None:
        cyrillic_sim = compute_ssid_similarity("C\u0430mpus_WiFi", "Campus_WiFi")
        assert cyrillic_sim["is_lookalike"] is True
        assert cyrillic_sim["reason"] == "confusable_or_separator_variant"

        trailing_space_sim = compute_ssid_similarity("Campus_WiFi ", "Campus_WiFi")
        assert trailing_space_sim["is_lookalike"] is True
        assert trailing_space_sim["reason"] == "whitespace_or_case_variant"

        typo_sim = compute_ssid_similarity("Campuz_WiFi", "Campus_WiFi")
        assert typo_sim["is_lookalike"] is True
        assert typo_sim["reason"] == "edit_distance_near_match"

        unrelated = compute_ssid_similarity("CoffeeShop_Guest", "Campus_WiFi")
        assert unrelated["is_lookalike"] is False

    def test_same_ssid_mixed_security_across_snapshot_peers(self) -> None:
        analyzer = WifiAnalyzer()
        snapshot = WifiScanSnapshot(
            scan_id=10,
            started_at="2026-12-05T07:05:00Z",
            completed_at="2026-12-05T07:05:02Z",
            duration_ms=2000,
            ap_count=2,
            networks=[
                _make_obs(ssid="Hotel_WiFi", bssid="11:22:33:44:55:01", auth="WPA2_PSK", scan_id=10),
                _make_obs(ssid="Hotel_WiFi", bssid="11:22:33:44:55:02", auth="OPEN", scan_id=10),
            ],
        )

        analysis = analyzer.analyze_snapshot(snapshot, [])

        assert analysis.total_networks == 2
        assert analysis.risk_counts["MEDIUM"] == 1
        assert analysis.risk_counts["HIGH"] == 1
        for assessment in analysis.assessments:
            assert any(f.code == "SAME_SSID_MIXED_SECURITY" for f in assessment.findings)

    def test_legacy_encryption_wep_and_wpa_psk(self) -> None:
        analyzer = WifiAnalyzer()
        for auth_mode in ("WEP", "WPA_PSK"):
            obs = _make_obs(ssid="Old_Router", bssid="22:33:44:55:66:77", auth=auth_mode)
            result = analyzer.analyze_observation(obs, [])
            assert result.risk_level == "MEDIUM"
            assert any(f.code == "LEGACY_ENCRYPTION" for f in result.findings)

    def test_unfamiliar_encrypted_network_without_trusted_profile(self) -> None:
        analyzer = WifiAnalyzer()
        obs = _make_obs(ssid="Neighbor_5G", bssid="33:44:55:66:77:88", auth="WPA2_PSK")

        result = analyzer.analyze_observation(obs, [_make_profile()])

        assert result.risk_level == "LOW"
        assert result.verification_status == "unverified"
        assert result.verification_label == "Unverified"
        assert result.confidence == "LOW"
        assert result.match_type == "none"
        assert len(result.missing_evidence) >= 1

    def test_hidden_ssid_reports_unknown_insufficient_evidence(self) -> None:
        analyzer = WifiAnalyzer()
        obs = _make_obs(ssid="", bssid="44:55:66:77:88:99", auth="WPA2_PSK", hidden=True)

        result = analyzer.analyze_observation(obs, [_make_profile()])

        assert result.risk_level == "UNKNOWN"
        assert result.verification_status == "insufficient_evidence"
        assert result.verification_label == "Insufficient evidence"
        assert any(f.code == "HIDDEN_SSID" for f in result.findings)
        assert len(result.missing_evidence) >= 1
