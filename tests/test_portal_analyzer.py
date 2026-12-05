"""Unit and mocked-HTTP tests for PortalAnalyzer SSRF protections and HTML fixtures."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from app.portal_analyzer import PortalAnalyzer

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "backend" / "fixtures"


def _public_dns(_hostname: str, _port: int) -> list[str]:
    return ["93.184.216.34"]


class TestPortalSecurityPolicy:
    @pytest.mark.parametrize(
        "blocked_url",
        [
            "file:///etc/passwd",
            "ftp://example.com/resource",
            "javascript:alert(1)",
            "data:text/html,<h1>test</h1>",
            "https://user:secret@portal.example/login",
            "http://localhost/admin",
            "https://sub.localhost/login",
            "http://127.0.0.1:8080/",
            "http://[::1]/",
            "http://10.0.0.1/login",
            "http://172.16.0.5/login",
            "http://192.168.1.1/login",
            "http://100.64.0.1/login",
            "http://169.254.169.254/latest/meta-data/",
            "http://metadata.google.internal/computeMetadata/v1/",
            "http://printer.local/portal",
        ],
    )
    def test_blocks_unsafe_schemes_credentials_localhost_private_and_metadata(
        self,
        blocked_url: str,
    ) -> None:
        called = False

        def fail_if_called(request: httpx.Request) -> httpx.Response:
            nonlocal called
            called = True
            return httpx.Response(200, text="<html></html>")

        analyzer = PortalAnalyzer(
            dns_resolver=_public_dns,
            transport=httpx.MockTransport(fail_if_called),
        )
        result = analyzer.analyze_url(blocked_url)

        assert called is False
        assert result.analysis_mode == "blocked"
        assert result.risk_level == "UNKNOWN"
        assert result.verification_status == "insufficient_evidence"
        assert result.verification_label == "Insufficient evidence"
        assert result.blocked_reason is not None
        assert any(f.code == "URL_BLOCKED_BY_SAFETY_POLICY" for f in result.findings)

    def test_blocks_dns_rebinding_to_private_or_metadata_ip(self) -> None:
        called = False

        def fail_if_called(request: httpx.Request) -> httpx.Response:
            nonlocal called
            called = True
            return httpx.Response(200, text="<html></html>")

        analyzer = PortalAnalyzer(
            dns_resolver=lambda _h, _p: ["169.254.169.254"],
            transport=httpx.MockTransport(fail_if_called),
        )
        result = analyzer.analyze_url("https://rebind-test.example/login")

        assert called is False
        assert result.analysis_mode == "blocked"
        assert result.risk_level == "UNKNOWN"
        assert "169.254.169.254" in (result.blocked_reason or "")

    def test_blocks_redirect_into_cloud_metadata_before_second_hop(self) -> None:
        requested_urls: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requested_urls.append(str(request.url))
            return httpx.Response(
                302,
                headers={"Location": "http://169.254.169.254/latest/meta-data/"},
            )

        analyzer = PortalAnalyzer(
            dns_resolver=_public_dns,
            transport=httpx.MockTransport(handler),
        )
        result = analyzer.analyze_url("https://portal.example/start")

        assert requested_urls == ["https://portal.example/start"]
        assert result.analysis_mode == "blocked"
        assert result.risk_level == "UNKNOWN"
        assert result.blocked_reason is not None


class TestOfflineHtmlFixtures:
    def test_scenario_a_trusted_portal_fixture(self) -> None:
        html = (FIXTURES_DIR / "trusted_portal.html").read_text(encoding="utf-8")
        analyzer = PortalAnalyzer()

        result = analyzer.analyze_html(
            url="https://wifi.campus.edu/portal",
            html=html,
            official_domain="wifi.campus.edu",
        )

        assert result.analysis_mode == "offline_html"
        assert result.risk_level == "LOW"
        assert result.domain_verification_status == "verified_against_reference"
        assert result.domain_verification_label == "Verified against configured reference"
        assert result.verification_label == "Verified against configured reference"
        assert "SAFE" not in result.verification_label.upper()
        assert result.sensitive_field_categories == []
        assert "terms_checkbox" in result.visible_field_categories
        assert "access_code_or_voucher" in result.visible_field_categories

    def test_scenario_c1_suspicious_otp_and_password_portal_fixture(self) -> None:
        html = (FIXTURES_DIR / "suspicious_otp_portal.html").read_text(encoding="utf-8")
        analyzer = PortalAnalyzer()

        result = analyzer.analyze_html(
            url="http://wifi-campus-edu-login.example/verify",
            html=html,
            official_domain="wifi.campus.edu",
        )

        assert result.risk_level == "HIGH"
        assert result.verification_status == "warning_indicators_detected"
        assert result.verification_label == "Warning indicators detected"
        assert set(result.sensitive_field_categories) >= {"password", "otp_code"}
        codes = {f.code for f in result.findings}
        assert {
            "HTTP_UNENCRYPTED",
            "PORTAL_DOMAIN_MISMATCH",
            "PASSWORD_REQUESTED",
            "OTP_REQUESTED",
        } <= codes

    def test_scenario_c2_excessive_info_portal_fixture(self) -> None:
        html = (FIXTURES_DIR / "excessive_info_portal.html").read_text(encoding="utf-8")
        analyzer = PortalAnalyzer()

        result = analyzer.analyze_html(
            url="https://guest-verify.example/pay",
            html=html,
            official_domain="airport-guest.example",
        )

        assert result.risk_level == "HIGH"
        assert result.forms[0].hidden_field_count == 1
        assert result.forms[0].submits_over_http is True
        assert result.forms[0].cross_domain_action is True
        codes = {f.code for f in result.findings}
        assert {
            "PAYMENT_INFO_REQUESTED",
            "GOVERNMENT_ID_REQUESTED",
            "INSECURE_FORM_ACTION",
            "CROSS_DOMAIN_FORM_ACTION",
        } <= codes


class TestMockedHttpPortalAnalysis:
    def test_get_only_ignores_cookies_and_flags_https_downgrade(self) -> None:
        methods_seen: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            methods_seen.append(request.method)
            if str(request.url) == "https://login.hotspot.example/start":
                return httpx.Response(
                    302,
                    headers={
                        "Location": "http://login.hotspot.example/portal",
                        "Set-Cookie": "SESSIONID=secret123; HttpOnly",
                    },
                )
            return httpx.Response(
                200,
                headers={"Content-Type": "text/html; charset=utf-8"},
                text="<html><head><title>Hotspot</title></head><body><form><input type='checkbox' name='terms' /></form></body></html>",
            )

        analyzer = PortalAnalyzer(
            dns_resolver=_public_dns,
            transport=httpx.MockTransport(handler),
        )
        result = analyzer.analyze_url("https://login.hotspot.example/start")

        assert methods_seen == ["GET", "GET"]
        assert result.analysis_mode == "live_http"
        assert result.https_downgrade is True
        assert result.risk_level == "HIGH"
        assert any(f.code == "HTTPS_DOWNGRADE_REDIRECT" for f in result.findings)
        assert len(result.redirect_chain) == 1
        assert "SESSIONID" not in result.model_dump_json()

    def test_response_truncation_non_html_and_redirect_limit(self) -> None:
        def large_handler(request: httpx.Request) -> httpx.Response:
            big_body = "<html><title>Big</title><body>" + ("x" * 2048) + "</body></html>"
            return httpx.Response(
                200,
                headers={"Content-Type": "text/html"},
                text=big_body,
            )

        analyzer_small = PortalAnalyzer(
            dns_resolver=_public_dns,
            transport=httpx.MockTransport(large_handler),
            max_bytes=512,
        )
        truncated_res = analyzer_small.analyze_url("https://portal.example/big")
        assert truncated_res.truncated is True
        assert any("truncated" in item.lower() for item in truncated_res.missing_evidence)

        def pdf_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                headers={"Content-Type": "application/pdf"},
                content=b"%PDF-1.4...",
            )

        analyzer_pdf = PortalAnalyzer(
            dns_resolver=_public_dns,
            transport=httpx.MockTransport(pdf_handler),
        )
        pdf_res = analyzer_pdf.analyze_url("https://portal.example/terms.pdf")
        assert pdf_res.risk_level == "LOW"
        assert pdf_res.verification_status == "unverified"
        assert any("content-type" in item.lower() for item in pdf_res.missing_evidence)

        def loop_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(302, headers={"Location": "https://portal.example/loop"})

        analyzer_loop = PortalAnalyzer(
            dns_resolver=_public_dns,
            transport=httpx.MockTransport(loop_handler),
            max_redirects=2,
        )
        loop_res = analyzer_loop.analyze_url("https://portal.example/loop")
        assert loop_res.risk_level == "UNKNOWN"
        assert loop_res.verification_status == "insufficient_evidence"
        assert any(f.code == "PORTAL_FETCH_FAILED" for f in loop_res.findings)

    def test_punycode_and_public_ip_literal_portals(self) -> None:
        analyzer = PortalAnalyzer()

        puny = analyzer.analyze_html(
            url="https://xn--campu-9sa.example/login",
            html="<html><body><form><input type='checkbox' name='terms' /></form></body></html>",
        )
        assert puny.risk_level == "MEDIUM"
        assert any(f.code == "PUNYCODE_DOMAIN" for f in puny.findings)

        ip_res = analyzer.analyze_html(
            url="https://93.184.216.34/login",
            html="<html><body><form><input type='checkbox' name='terms' /></form></body></html>",
        )
        assert ip_res.risk_level == "MEDIUM"
        assert any(f.code == "IP_ADDRESS_PORTAL" for f in ip_res.findings)
