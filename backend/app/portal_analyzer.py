"""Security-hardened, passive captive portal analyzer using BeautifulSoup and httpx."""

from __future__ import annotations

import ipaddress
import re
import socket
from typing import Any, Callable, Optional
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup

from .models import (
    AssessmentFinding,
    FormFieldSummary,
    PortalAssessment,
    PortalFormSummary,
    RedirectHop,
    RiskLevel,
    VerificationStatus,
)
from .wifi_analyzer import VERIFICATION_LABELS

ALLOWED_SCHEMES = {"http", "https"}
DEFAULT_TIMEOUT_SECONDS = 5.0
MAX_RESPONSE_BYTES = 512 * 1024
MAX_REDIRECTS = 5

CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")
METADATA_IPS = {"169.254.169.254", "100.100.100.200", "fd00:ec2::254"}
BLOCKED_HOSTNAMES = {
    "localhost",
    "metadata.google.internal",
    "metadata",
    "instance-data",
}
BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".home.arpa")
REDIRECT_STATUS_CODES = {301, 302, 303, 307, 308}

DnsResolver = Callable[[str, int], list[Any]]

_THIRD_PARTY_AUTH_PHRASES = (
    "sign in with google",
    "continue with google",
    "sign in with microsoft",
    "continue with microsoft",
    "sign in with apple",
    "sign in with facebook",
    "login with facebook",
)

_GENERIC_DOMAIN_TOKENS = {
    "www",
    "wifi",
    "portal",
    "login",
    "auth",
    "guest",
    "hotspot",
    "com",
    "net",
    "org",
    "edu",
    "gov",
    "co",
    "in",
    "io",
}


class PortalBlockedError(ValueError):
    """Raised when a target URL or redirect destination violates SSRF/safety policy."""


class PortalDnsError(OSError):
    """Raised when DNS resolution fails for a target hostname."""


def is_blocked_ip(ip_str: str) -> tuple[bool, Optional[str]]:
    """Return (True, reason) if an IP address belongs to loopback, private, CGNAT, or metadata space."""
    try:
        ip_obj = ipaddress.ip_address(ip_str)
    except ValueError:
        return True, f"Unparseable IP address: {ip_str!r}"

    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped

    if str(ip_obj) in METADATA_IPS:
        return True, f"Cloud metadata endpoint IP {ip_obj} is blocked"
    if isinstance(ip_obj, ipaddress.IPv4Address) and ip_obj in CGNAT_NETWORK:
        return True, f"CGNAT IP {ip_obj} is blocked"
    if ip_obj.is_loopback:
        return True, f"Loopback IP {ip_obj} is blocked"
    if ip_obj.is_private:
        return True, f"Private network IP {ip_obj} is blocked"
    if ip_obj.is_link_local:
        return True, f"Link-local IP {ip_obj} is blocked"
    if ip_obj.is_multicast:
        return True, f"Multicast IP {ip_obj} is blocked"
    if ip_obj.is_reserved:
        return True, f"Reserved IP {ip_obj} is blocked"
    if ip_obj.is_unspecified:
        return True, f"Unspecified IP {ip_obj} is blocked"
    if not ip_obj.is_global:
        return True, f"Non-global IP {ip_obj} is blocked"

    return False, None


def _is_ip_literal(hostname: str) -> bool:
    try:
        ipaddress.ip_address(hostname)
        return True
    except ValueError:
        return False


def _default_dns_resolver(hostname: str, port: int) -> list[Any]:
    return socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)


def _extract_ips_from_dns_results(results: list[Any]) -> list[str]:
    ips: list[str] = []
    for item in results:
        if isinstance(item, str):
            ips.append(item)
        elif isinstance(item, (tuple, list)) and len(item) >= 5:
            sockaddr = item[4]
            if isinstance(sockaddr, (tuple, list)) and len(sockaddr) >= 1:
                ips.append(str(sockaddr[0]).split("%")[0])
    return ips


def validate_url_target(
    url: str,
    resolve_dns: bool = True,
    dns_resolver: Optional[DnsResolver] = None,
) -> tuple[str, str, int]:
    """Validate URL scheme, hostname, port, and resolved destination IP addresses."""
    cleaned = url.strip()
    if not cleaned:
        raise PortalBlockedError("URL cannot be empty")

    parsed = urlsplit(cleaned)
    scheme = parsed.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise PortalBlockedError(
            f"Unsupported URL scheme {scheme!r}; only HTTP and HTTPS are permitted"
        )

    if parsed.username is not None or parsed.password is not None:
        raise PortalBlockedError("URLs containing embedded credentials are not permitted")

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise PortalBlockedError("URL is missing a valid hostname")

    try:
        port = parsed.port if parsed.port is not None else (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise PortalBlockedError(f"Invalid port in URL: {exc}") from exc

    if hostname in BLOCKED_HOSTNAMES or any(
        hostname.endswith(suffix) for suffix in BLOCKED_HOST_SUFFIXES
    ):
        raise PortalBlockedError(f"Destination hostname {hostname!r} is blocked by safety policy")

    if _is_ip_literal(hostname):
        blocked, reason = is_blocked_ip(hostname)
        if blocked:
            raise PortalBlockedError(reason or f"IP literal {hostname} is blocked")
        return scheme, hostname, port

    if resolve_dns:
        resolver = dns_resolver or _default_dns_resolver
        try:
            raw_results = resolver(hostname, port)
        except OSError as exc:
            raise PortalDnsError(f"DNS lookup failed for {hostname!r}: {exc}") from exc

        resolved_ips = _extract_ips_from_dns_results(raw_results)
        if not resolved_ips:
            raise PortalDnsError(f"DNS lookup returned no addresses for {hostname!r}")

        for ip_str in resolved_ips:
            blocked, reason = is_blocked_ip(ip_str)
            if blocked:
                raise PortalBlockedError(
                    f"Hostname {hostname!r} resolved to blocked address ({reason})"
                )

    return scheme, hostname, port


def _is_same_or_subdomain(domain: str, reference: str) -> bool:
    return domain == reference or domain.endswith(f".{reference}")


def _compare_domain(
    domain: str,
    official_domain: Optional[str],
) -> tuple[VerificationStatus, Optional[AssessmentFinding], bool]:
    """Compare portal domain against an explicitly configured official domain."""
    if not official_domain:
        return "unverified", None, False

    official = official_domain.strip().lower().rstrip(".")
    if not official:
        return "unverified", None, False

    if _is_same_or_subdomain(domain, official):
        return (
            "verified_against_reference",
            AssessmentFinding(
                code="PORTAL_DOMAIN_VERIFIED",
                severity="INFO",
                title="Portal domain matches configured official domain",
                description=(
                    f"Domain '{domain}' matches configured reference '{official}'."
                ),
                evidence={"domain": domain, "official_domain": official},
                explanation=(
                    "The hostname matches or is a direct subdomain of the configured official "
                    "portal domain."
                ),
                suggested_action="Proceed cautiously and still verify HTTPS and form prompts.",
            ),
            True,
        )

    official_tokens = [
        tok for tok in re.split(r"[.\-]+", official) if len(tok) >= 3 and tok not in _GENERIC_DOMAIN_TOKENS
    ]
    domain_tokens = set(re.split(r"[.\-]+", domain))
    token_overlap = [tok for tok in official_tokens if tok in domain or tok in domain_tokens]
    masquerade_cue = len(token_overlap) >= 1

    severity = "HIGH" if masquerade_cue else "MEDIUM"
    finding = AssessmentFinding(
        code="PORTAL_DOMAIN_MISMATCH",
        severity=severity,
        title="Portal domain does not match configured official domain",
        description=(
            f"Portal host '{domain}' differs from configured official domain '{official}'."
        ),
        evidence={
            "domain": domain,
            "official_domain": official,
            "brand_token_overlap": token_overlap,
            "masquerade_cue": masquerade_cue,
        },
        explanation=(
            "The captive portal domain does not match the configured official provider domain. "
            + (
                "It also reuses brand/domain keywords from the official domain, which is a "
                "common lookalike pattern."
                if masquerade_cue
                else "Legitimate networks occasionally outsource captive portals to third-party "
                "domains, so confirm ownership before entering sensitive information."
            )
        ),
        suggested_action=(
            f"Do not submit credentials unless the network operator confirms '{domain}' is an "
            f"authorized domain for '{official}'."
        ),
    )
    return "warning_indicators_detected", finding, False


def _classify_field(
    input_type: str,
    name: Optional[str],
    label: Optional[str],
    element_id: Optional[str],
    placeholder: Optional[str],
    autocomplete: Optional[str],
) -> tuple[str, bool]:
    """Categorize a visible form field safely without reading or collecting values."""
    norm_type = input_type.strip().lower()
    combined = " ".join(
        part
        for part in (name, label, element_id, placeholder, autocomplete)
        if part
    ).lower()

    # Check high-sensitivity financial/identity/OTP categories before generic password input_type
    if any(
        kw in combined
        for kw in ("credit card", "debit card", "card number", "card_number", "cc-number", "cvv", "cvc", "cc-csc", "expiry", "exp_date")
    ):
        return "payment_card", True

    if any(
        kw in combined
        for kw in ("aadhaar", "aadhar", "ssn", "social security", "passport", "national id", "national_id", "driver license", "pan_number", "tax id")
    ):
        return "government_id", True

    if any(
        kw in combined
        for kw in ("atm pin", "upi pin", "netbanking", "bank pin", "iban", "routing number", "account_pin")
    ):
        return "banking_credentials", True

    if any(
        kw in combined
        for kw in ("otp", "one-time", "one time", "one-time-code", "sms code", "verification code", "2fa", "mfa", "totp")
    ):
        return "otp_code", True

    if norm_type == "password" or any(kw in combined for kw in ("password", "passwd", "passphrase")):
        return "password", True

    if norm_type == "checkbox" and any(
        kw in combined for kw in ("terms", "agree", "accept", "policy", "conditions", "aup")
    ):
        return "terms_checkbox", False

    if any(kw in combined for kw in ("voucher", "access code", "access_code", "promo", "ticket", "passcode")):
        return "access_code_or_voucher", False

    if any(kw in combined for kw in ("room", "seat", "booking", "pnr", "flight")):
        return "room_or_seat_number", False

    if norm_type == "email" or "email" in combined:
        return "email", False

    if norm_type == "tel" or any(kw in combined for kw in ("phone", "mobile", "cell")):
        return "phone", False

    if any(kw in combined for kw in ("full_name", "full name", "first_name", "last_name", "your name")):
        return "name", False

    return "text_input", False


def _deduplicate_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    output: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            output.append(item)
    return output


def inspect_html_forms(
    html: str,
    page_url: str,
    official_domain: Optional[str] = None,
) -> dict[str, Any]:
    """Parse static HTML using BeautifulSoup and categorize visible form fields."""
    soup = BeautifulSoup(html, "html.parser")
    page_host = (urlsplit(page_url).hostname or "").lower().rstrip(".")
    official = official_domain.strip().lower().rstrip(".") if official_domain else None

    title_tag = soup.find("title")
    page_title = title_tag.get_text(strip=True) if title_tag else None
    if page_title == "":
        page_title = None

    label_by_for: dict[str, str] = {}
    for lbl in soup.find_all("label"):
        for_attr = lbl.get("for")
        text = lbl.get_text(" ", strip=True)
        if for_attr and text:
            label_by_for[str(for_attr)] = text

    def _resolve_label(el: Any) -> Optional[str]:
        el_id = el.get("id")
        if el_id and str(el_id) in label_by_for:
            return label_by_for[str(el_id)]
        parent_lbl = el.find_parent("label")
        if parent_lbl is not None:
            txt = parent_lbl.get_text(" ", strip=True)
            if txt:
                return txt
        aria = el.get("aria-label")
        return str(aria).strip() if aria else None

    def _summarize_form_controls(controls: list[Any], raw_action: Optional[str], method: str) -> PortalFormSummary:
        resolved_action = urljoin(page_url, raw_action) if raw_action else page_url
        action_parsed = urlsplit(resolved_action)
        action_scheme = action_parsed.scheme.lower()
        action_host = (action_parsed.hostname or "").lower().rstrip(".")

        submits_over_http = action_scheme == "http"
        cross_domain_action = bool(
            action_host
            and page_host
            and action_host != page_host
            and not (official and _is_same_or_subdomain(action_host, official))
        )

        hidden_count = 0
        visible_fields: list[FormFieldSummary] = []

        for ctrl in controls:
            tag_name = ctrl.name.lower()
            raw_type = str(ctrl.get("type") or ("select" if tag_name == "select" else "text")).lower()
            if raw_type in ("hidden", "submit", "button", "reset", "image"):
                if raw_type == "hidden":
                    hidden_count += 1
                continue

            field_name = str(ctrl.get("name")) if ctrl.get("name") else None
            field_id = str(ctrl.get("id")) if ctrl.get("id") else None
            placeholder = str(ctrl.get("placeholder")) if ctrl.get("placeholder") else None
            autocomplete = str(ctrl.get("autocomplete")) if ctrl.get("autocomplete") else None
            label_text = _resolve_label(ctrl)

            category, sensitive = _classify_field(
                input_type=raw_type,
                name=field_name,
                label=label_text,
                element_id=field_id,
                placeholder=placeholder,
                autocomplete=autocomplete,
            )
            visible_fields.append(
                FormFieldSummary(
                    category=category,
                    input_type=raw_type,
                    name=field_name,
                    label=label_text,
                    sensitive=sensitive,
                )
            )

        return PortalFormSummary(
            action=raw_action,
            resolved_action_url=resolved_action,
            method=method.upper(),
            submits_over_http=submits_over_http,
            cross_domain_action=cross_domain_action,
            hidden_field_count=hidden_count,
            visible_fields=visible_fields,
        )

    forms_out: list[PortalFormSummary] = []
    seen_control_ids: set[int] = set()

    for form_el in soup.find_all("form"):
        controls = form_el.find_all(["input", "select", "textarea"])
        for c in controls:
            seen_control_ids.add(id(c))
        raw_action = str(form_el.get("action")).strip() if form_el.get("action") is not None else None
        method = str(form_el.get("method") or "GET").strip().upper()
        forms_out.append(_summarize_form_controls(controls, raw_action, method))

    orphan_controls = [
        c
        for c in soup.find_all(["input", "select", "textarea"])
        if id(c) not in seen_control_ids
    ]
    if orphan_controls:
        summary = _summarize_form_controls(orphan_controls, None, "GET")
        if summary.visible_fields or summary.hidden_field_count > 0:
            forms_out.append(summary)

    visible_categories = _deduplicate_preserve_order(
        [f.category for form in forms_out for f in form.visible_fields]
    )
    sensitive_categories = _deduplicate_preserve_order(
        [f.category for form in forms_out for f in form.visible_fields if f.sensitive]
    )

    page_text_lower = soup.get_text(" ", strip=True).lower()
    third_party_prompts = [
        phrase for phrase in _THIRD_PARTY_AUTH_PHRASES if phrase in page_text_lower
    ]

    return {
        "page_title": page_title,
        "forms": forms_out,
        "visible_categories": visible_categories,
        "sensitive_categories": sensitive_categories,
        "third_party_prompts": third_party_prompts,
    }


class PortalAnalyzer:
    """Authorized, GET-only captive portal URL and static HTML risk assessor."""

    def __init__(
        self,
        dns_resolver: Optional[DnsResolver] = None,
        transport: Optional[httpx.BaseTransport] = None,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        max_bytes: int = MAX_RESPONSE_BYTES,
        max_redirects: int = MAX_REDIRECTS,
    ) -> None:
        self._dns_resolver = dns_resolver
        self._transport = transport
        self._timeout_seconds = timeout_seconds
        self._max_bytes = max_bytes
        self._max_redirects = max_redirects

    def analyze_html(
        self,
        url: str,
        html: str,
        official_domain: Optional[str] = None,
        redirect_chain: Optional[list[RedirectHop]] = None,
        status_code: Optional[int] = 200,
        truncated: bool = False,
    ) -> PortalAssessment:
        """Analyze supplied HTML safely without making network calls."""
        try:
            scheme, domain, _ = validate_url_target(url, resolve_dns=False)
        except PortalBlockedError as exc:
            return self._build_blocked_assessment(url, official_domain, str(exc))

        return self._evaluate_portal(
            submitted_url=url.strip(),
            final_url=url.strip(),
            scheme=scheme,
            domain=domain,
            official_domain=official_domain,
            redirect_chain=redirect_chain or [],
            status_code=status_code,
            html=html,
            content_type="text/html",
            analysis_mode="offline_html",
            truncated=truncated,
        )

    def analyze_url(
        self,
        url: str,
        official_domain: Optional[str] = None,
    ) -> PortalAssessment:
        """Safely fetch and assess a portal URL via validated GET requests."""
        submitted = url.strip()
        try:
            initial_scheme, initial_domain, _ = validate_url_target(
                submitted,
                resolve_dns=True,
                dns_resolver=self._dns_resolver,
            )
        except PortalBlockedError as exc:
            return self._build_blocked_assessment(submitted, official_domain, str(exc))
        except PortalDnsError as exc:
            return self._build_fetch_error_assessment(
                submitted_url=submitted,
                final_url=submitted,
                scheme=urlsplit(submitted).scheme.lower(),
                domain=(urlsplit(submitted).hostname or "").lower(),
                official_domain=official_domain,
                redirect_chain=[],
                error_detail=str(exc),
            )

        redirect_chain: list[RedirectHop] = []
        current_url = submitted
        current_scheme = initial_scheme
        current_domain = initial_domain

        headers = {
            "User-Agent": "GhostScan-PortalInspector/1.0",
            "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.1",
        }

        try:
            with httpx.Client(
                follow_redirects=False,
                timeout=self._timeout_seconds,
                transport=self._transport,
            ) as client:
                for hop_idx in range(self._max_redirects + 1):
                    current_scheme, current_domain, _ = validate_url_target(
                        current_url,
                        resolve_dns=True,
                        dns_resolver=self._dns_resolver,
                    )

                    with client.stream("GET", current_url, headers=headers) as response:
                        status_code = response.status_code
                        location = response.headers.get("location")
                        if status_code in REDIRECT_STATUS_CODES and location:
                            if hop_idx >= self._max_redirects:
                                return self._build_fetch_error_assessment(
                                    submitted_url=submitted,
                                    final_url=current_url,
                                    scheme=current_scheme,
                                    domain=current_domain,
                                    official_domain=official_domain,
                                    redirect_chain=redirect_chain,
                                    error_detail=f"Exceeded maximum redirect limit ({self._max_redirects})",
                                    initial_https=(initial_scheme == "https"),
                                )
                            redirect_chain.append(
                                RedirectHop(
                                    url=current_url,
                                    domain=current_domain,
                                    status_code=status_code,
                                    uses_https=(current_scheme == "https"),
                                )
                            )
                            current_url = urljoin(current_url, location)
                            continue

                        content_type = response.headers.get("content-type", "")
                        chunks: list[bytes] = []
                        total_bytes = 0
                        truncated = False
                        for chunk in response.iter_bytes():
                            if not chunk:
                                continue
                            remaining = self._max_bytes - total_bytes
                            if len(chunk) > remaining:
                                if remaining > 0:
                                    chunks.append(chunk[:remaining])
                                truncated = True
                                break
                            chunks.append(chunk)
                            total_bytes += len(chunk)

                        body_text = b"".join(chunks).decode("utf-8", errors="replace")
                        return self._evaluate_portal(
                            submitted_url=submitted,
                            final_url=current_url,
                            scheme=current_scheme,
                            domain=current_domain,
                            official_domain=official_domain,
                            redirect_chain=redirect_chain,
                            status_code=status_code,
                            html=body_text,
                            content_type=content_type,
                            analysis_mode="live_http",
                            truncated=truncated,
                            initial_https=(initial_scheme == "https"),
                        )
        except PortalBlockedError as exc:
            return self._build_blocked_assessment(submitted, official_domain, str(exc))
        except (PortalDnsError, httpx.HTTPError) as exc:
            return self._build_fetch_error_assessment(
                submitted_url=submitted,
                final_url=current_url,
                scheme=current_scheme,
                domain=current_domain,
                official_domain=official_domain,
                redirect_chain=redirect_chain,
                error_detail=str(exc),
                initial_https=(initial_scheme == "https"),
            )

        return self._build_fetch_error_assessment(
            submitted_url=submitted,
            final_url=current_url,
            scheme=current_scheme,
            domain=current_domain,
            official_domain=official_domain,
            redirect_chain=redirect_chain,
            error_detail="Redirect loop did not produce a final response",
            initial_https=(initial_scheme == "https"),
        )

    def _build_blocked_assessment(
        self,
        submitted_url: str,
        official_domain: Optional[str],
        reason: str,
    ) -> PortalAssessment:
        parsed = urlsplit(submitted_url.strip())
        domain = (parsed.hostname or "").lower().rstrip(".")
        finding = AssessmentFinding(
            code="URL_BLOCKED_BY_SAFETY_POLICY",
            severity="INFO",
            title="Target URL blocked by safety policy",
            description=reason,
            evidence={"submitted_url": submitted_url, "reason": reason},
            explanation=(
                "GhostScan blocks non-HTTP(S) schemes, localhost, private network ranges, "
                "CGNAT ranges, and cloud metadata endpoints to prevent unsafe requests."
            ),
            suggested_action=(
                "Supply a public captive portal HTTP/HTTPS URL or paste captured HTML for "
                "offline inspection."
            ),
        )
        return PortalAssessment(
            submitted_url=submitted_url,
            final_url=submitted_url,
            domain=domain,
            official_domain=official_domain.strip().lower().rstrip(".") if official_domain else None,
            uses_https=parsed.scheme.lower() == "https",
            initial_https=parsed.scheme.lower() == "https",
            domain_verification_status="insufficient_evidence",
            domain_verification_label=VERIFICATION_LABELS["insufficient_evidence"],
            risk_level="UNKNOWN",
            verification_status="insufficient_evidence",
            verification_label=VERIFICATION_LABELS["insufficient_evidence"],
            confidence="LOW",
            summary=f"URL inspection blocked by safety policy: {reason}",
            findings=[finding],
            missing_evidence=["Portal was not fetched because the target violated URL safety rules."],
            recommended_actions=[finding.suggested_action],
            analysis_mode="blocked",
            blocked_reason=reason,
        )

    def _build_fetch_error_assessment(
        self,
        submitted_url: str,
        final_url: str,
        scheme: str,
        domain: str,
        official_domain: Optional[str],
        redirect_chain: list[RedirectHop],
        error_detail: str,
        initial_https: Optional[bool] = None,
    ) -> PortalAssessment:
        uses_https = scheme == "https"
        init_https = uses_https if initial_https is None else initial_https
        domain_status, domain_finding, _ = _compare_domain(domain, official_domain)
        findings: list[AssessmentFinding] = []
        if domain_finding is not None:
            findings.append(domain_finding)
        findings.append(
            AssessmentFinding(
                code="PORTAL_FETCH_FAILED",
                severity="INFO",
                title="Unable to retrieve captive portal page",
                description=error_detail,
                evidence={"final_url": final_url, "error": error_detail},
                explanation=(
                    "The portal endpoint did not return an inspectable response within safety "
                    "limits (timeout, DNS error, connection error, or redirect limit)."
                ),
                suggested_action=(
                    "Verify the URL or use offline HTML inspection if you are currently isolated "
                    "from external DNS."
                ),
            )
        )
        return PortalAssessment(
            submitted_url=submitted_url,
            final_url=final_url,
            domain=domain,
            official_domain=official_domain.strip().lower().rstrip(".") if official_domain else None,
            uses_https=uses_https,
            initial_https=init_https,
            https_downgrade=(init_https and not uses_https)
            or any(not hop.uses_https for hop in redirect_chain),
            redirect_chain=redirect_chain,
            domain_verification_status=domain_status,
            domain_verification_label=VERIFICATION_LABELS[domain_status],
            risk_level="UNKNOWN",
            verification_status="insufficient_evidence",
            verification_label=VERIFICATION_LABELS["insufficient_evidence"],
            confidence="LOW",
            summary=f"Insufficient evidence: could not fetch portal ({error_detail}).",
            findings=findings,
            missing_evidence=[f"HTTP retrieval failed: {error_detail}"],
            recommended_actions=[
                "Confirm the portal URL or inspect the page offline before entering any data."
            ],
            analysis_mode="live_http",
        )

    def _evaluate_portal(
        self,
        submitted_url: str,
        final_url: str,
        scheme: str,
        domain: str,
        official_domain: Optional[str],
        redirect_chain: list[RedirectHop],
        status_code: Optional[int],
        html: str,
        content_type: str,
        analysis_mode: str,
        truncated: bool,
        initial_https: Optional[bool] = None,
    ) -> PortalAssessment:
        uses_https = scheme == "https"
        init_https = uses_https if initial_https is None else initial_https
        https_downgrade = (init_https and not uses_https) or any(
            not hop.uses_https for hop in redirect_chain
        )

        findings: list[AssessmentFinding] = []
        missing_evidence: list[str] = []
        recommended_actions: list[str] = []

        # 1. Domain checks
        domain_status, domain_finding, domain_verified = _compare_domain(domain, official_domain)
        if domain_finding is not None:
            findings.append(domain_finding)
            if domain_finding.severity != "INFO":
                recommended_actions.append(domain_finding.suggested_action)
        elif not official_domain:
            missing_evidence.append(
                "No official provider domain was supplied for comparison; domain ownership is unverified."
            )

        if any(label.startswith("xn--") for label in domain.split(".")):
            findings.append(
                AssessmentFinding(
                    code="PUNYCODE_DOMAIN",
                    severity="MEDIUM",
                    title="Internationalized Punycode domain detected",
                    description=f"Domain '{domain}' contains Punycode ('xn--') labels.",
                    evidence={"domain": domain},
                    explanation=(
                        "Punycode domains are legitimate for non-ASCII domain names, but can also "
                        "be used for visual lookalike (IDN homograph) domains."
                    ),
                    suggested_action="Inspect the rendered domain name carefully before trusting it.",
                )
            )
            recommended_actions.append("Verify the exact domain spelling with the network provider.")

        if _is_ip_literal(domain):
            findings.append(
                AssessmentFinding(
                    code="IP_ADDRESS_PORTAL",
                    severity="MEDIUM",
                    title="Portal served from a raw IP address",
                    description=f"Portal host '{domain}' is an IP literal rather than a domain name.",
                    evidence={"domain": domain},
                    explanation=(
                        "Serving a login page directly from an IP address prevents normal domain "
                        "verification against an organization's hostname."
                    ),
                    suggested_action="Verify with the venue before submitting personal data to an IP host.",
                )
            )
            recommended_actions.append("Prefer portals hosted on verified organization domains.")

        # 2. HTML inspection (if HTML/text content)
        ct_lower = content_type.lower()
        is_html_like = (not ct_lower) or ("html" in ct_lower) or ("text/plain" in ct_lower)
        page_title: Optional[str] = None
        forms: list[PortalFormSummary] = []
        visible_categories: list[str] = []
        sensitive_categories: list[str] = []
        third_party_prompts: list[str] = []

        if is_html_like and html.strip():
            parsed_html = inspect_html_forms(html, final_url, official_domain)
            page_title = parsed_html["page_title"]
            forms = parsed_html["forms"]
            visible_categories = parsed_html["visible_categories"]
            sensitive_categories = parsed_html["sensitive_categories"]
            third_party_prompts = parsed_html["third_party_prompts"]
        else:
            missing_evidence.append(
                f"Response content-type ({content_type or 'empty'}) did not yield inspectable HTML forms."
            )

        if truncated:
            missing_evidence.append(
                f"Response body exceeded {self._max_bytes} bytes and was truncated for safety."
            )

        # 3. Transport / HTTPS checks
        if https_downgrade:
            findings.append(
                AssessmentFinding(
                    code="HTTPS_DOWNGRADE_REDIRECT",
                    severity="HIGH",
                    title="HTTPS downgraded to unencrypted HTTP during redirect",
                    description="An initial HTTPS portal URL redirected to an HTTP endpoint.",
                    evidence={
                        "submitted_url": submitted_url,
                        "final_url": final_url,
                        "redirect_hops": [hop.model_dump() for hop in redirect_chain],
                    },
                    explanation=(
                        "Downgrading from HTTPS to plaintext HTTP strips transport encryption "
                        "and exposes submitted form inputs on the network."
                    ),
                    suggested_action="Do not enter credentials or personal details on this page.",
                )
            )
            recommended_actions.append("Abort login if HTTPS was downgraded to HTTP.")
        elif not uses_https:
            has_sensitive_or_form = bool(sensitive_categories or forms)
            findings.append(
                AssessmentFinding(
                    code="HTTP_UNENCRYPTED",
                    severity="HIGH" if sensitive_categories else "MEDIUM",
                    title="Portal uses unencrypted HTTP",
                    description=f"Portal URL '{final_url}' does not use HTTPS.",
                    evidence={
                        "final_url": final_url,
                        "has_forms": bool(forms),
                        "sensitive_fields": sensitive_categories,
                    },
                    explanation=(
                        "Plaintext HTTP provides no transport encryption or server certificate "
                        "verification, allowing local observers to read or alter page contents."
                    ),
                    suggested_action=(
                        "Avoid submitting passwords, OTPs, or personal data over unencrypted HTTP."
                    ),
                )
            )
            if has_sensitive_or_form:
                recommended_actions.append(
                    "Do not submit sensitive fields over an unencrypted HTTP portal."
                )

        # 4. Sensitive form field checks
        if "payment_card" in sensitive_categories:
            findings.append(
                AssessmentFinding(
                    code="PAYMENT_INFO_REQUESTED",
                    severity="HIGH",
                    title="Portal requests payment card details",
                    description="Visible form fields ask for credit/debit card or CVV data.",
                    evidence={"categories": sensitive_categories},
                    explanation=(
                        "Public Wi-Fi captive portals claiming free or guest access should not "
                        "request credit card or CVV numbers without verified merchant branding."
                    ),
                    suggested_action="Do not enter payment card details on this captive portal.",
                )
            )
            recommended_actions.append("Never enter payment card numbers on an unverified portal.")

        if "government_id" in sensitive_categories:
            findings.append(
                AssessmentFinding(
                    code="GOVERNMENT_ID_REQUESTED",
                    severity="HIGH",
                    title="Portal requests government or national ID numbers",
                    description="Visible form fields ask for government ID / passport / Aadhaar / SSN.",
                    evidence={"categories": sensitive_categories},
                    explanation=(
                        "Collecting national ID or passport numbers directly in an unverified "
                        "captive portal poses a high identity-exposure risk."
                    ),
                    suggested_action="Refrain from submitting government identification numbers.",
                )
            )
            recommended_actions.append("Avoid submitting government ID numbers on Wi-Fi login pages.")

        if "banking_credentials" in sensitive_categories:
            findings.append(
                AssessmentFinding(
                    code="BANKING_CREDENTIALS_REQUESTED",
                    severity="HIGH",
                    title="Portal requests banking PIN or financial credentials",
                    description="Visible form fields reference banking PINs or account credentials.",
                    evidence={"categories": sensitive_categories},
                    explanation=(
                        "Legitimate Wi-Fi captive portals do not require banking PINs or netbanking credentials."
                    ),
                    suggested_action="Close the portal immediately and avoid submitting any data.",
                )
            )
            recommended_actions.append("Never share banking PINs or netbanking credentials with a Wi-Fi portal.")

        if "password" in sensitive_categories:
            pwd_sev = "MEDIUM" if (domain_verified and uses_https) else "HIGH"
            findings.append(
                AssessmentFinding(
                    code="PASSWORD_REQUESTED",
                    severity=pwd_sev,
                    title="Portal requests an account password",
                    description="A visible password input field was detected in the portal form.",
                    evidence={
                        "domain": domain,
                        "uses_https": uses_https,
                        "domain_verified": domain_verified,
                    },
                    explanation=(
                        "Password prompts on captive portals require strict HTTPS and domain "
                        "verification so personal email or account passwords are not exposed."
                    ),
                    suggested_action=(
                        "Verify the portal domain matches your organization before entering any password."
                    ),
                )
            )
            recommended_actions.append(
                "Confirm domain authenticity before entering an account password."
            )

        if "otp_code" in sensitive_categories:
            otp_sev = "MEDIUM" if (domain_verified and uses_https) else "HIGH"
            findings.append(
                AssessmentFinding(
                    code="OTP_REQUESTED",
                    severity=otp_sev,
                    title="Portal requests a one-time passcode (OTP)",
                    description="Visible form fields ask for an SMS or multi-factor OTP code.",
                    evidence={
                        "domain": domain,
                        "uses_https": uses_https,
                        "domain_verified": domain_verified,
                    },
                    explanation=(
                        "Captive portals requesting OTP codes—especially alongside passwords or "
                        "unverified domains—can be used in credential or OTP relay phishing."
                    ),
                    suggested_action="Do not enter SMS/authenticator OTPs unless the portal is verified.",
                )
            )
            recommended_actions.append(
                "Verify why an OTP is requested and ensure it is not for an unrelated account."
            )

        if third_party_prompts and not domain_verified:
            findings.append(
                AssessmentFinding(
                    code="THIRD_PARTY_CREDENTIAL_PROMPT",
                    severity="MEDIUM",
                    title="Third-party account sign-in prompt on unverified domain",
                    description=(
                        f"Page text includes third-party login prompts ({third_party_prompts}) "
                        f"on '{domain}'."
                    ),
                    evidence={"prompts": third_party_prompts, "domain": domain},
                    explanation=(
                        "Embedded social or enterprise login prompts on an unverified portal "
                        "domain require careful checking of the actual identity provider URL."
                    ),
                    suggested_action=(
                        "Avoid signing in with external Google/Microsoft/Apple accounts through an "
                        "unverified captive portal."
                    ),
                )
            )
            recommended_actions.append(
                "Do not sign in with external email/cloud accounts on unverified captive portals."
            )

        # 5. Form submission target checks
        for form in forms:
            if form.submits_over_http:
                findings.append(
                    AssessmentFinding(
                        code="INSECURE_FORM_ACTION",
                        severity="HIGH" if (uses_https or sensitive_categories) else "MEDIUM",
                        title="Form submits data over unencrypted HTTP",
                        description=(
                            f"Form action '{form.resolved_action_url}' uses plaintext HTTP."
                        ),
                        evidence={"action": form.resolved_action_url, "method": form.method},
                        explanation=(
                            "Even if a landing page loads over HTTPS, a form action pointing to "
                            "HTTP transmits submitted data without encryption."
                        ),
                        suggested_action="Do not submit this form.",
                    )
                )
                recommended_actions.append("Do not submit forms whose action URL uses HTTP.")
                break

        for form in forms:
            if form.cross_domain_action:
                findings.append(
                    AssessmentFinding(
                        code="CROSS_DOMAIN_FORM_ACTION",
                        severity="MEDIUM",
                        title="Form submits to a different domain",
                        description=(
                            f"Form on '{domain}' submits to external target '{form.resolved_action_url}'."
                        ),
                        evidence={
                            "page_domain": domain,
                            "resolved_action_url": form.resolved_action_url,
                        },
                        explanation=(
                            "Submitting form inputs to an external domain may reflect a cloud "
                            "captive-portal controller or an unexpected third-party collector."
                        ),
                        suggested_action="Verify the destination domain before submitting information.",
                    )
                )
                recommended_actions.append(
                    "Check why the login form sends data to a different external domain."
                )
                break

        # 6. Static analysis boundary note (always explicit about what was not verified)
        missing_evidence.append(
            "Static HTML inspection does not execute client-side JavaScript or validate full TLS certificate chains."
        )

        # 7. Risk level & verification status synthesis (never claims "SAFE")
        warning_findings = [f for f in findings if f.severity in ("MEDIUM", "HIGH")]
        high_findings = [f for f in findings if f.severity == "HIGH"]

        if high_findings or len(warning_findings) >= 2:
            risk_level: RiskLevel = "HIGH"
            verification_status: VerificationStatus = "warning_indicators_detected"
            confidence = "HIGH" if (official_domain or high_findings) else "MEDIUM"
            summary = (
                f"{len(warning_findings)} captive portal warning indicators require attention "
                "before trusting this page."
            )
        elif len(warning_findings) == 1:
            risk_level = "MEDIUM"
            verification_status = "warning_indicators_detected"
            confidence = "MEDIUM"
            summary = (
                f"One captive portal warning indicator requires verification: "
                f"{warning_findings[0].title}."
            )
        else:
            risk_level = "LOW"
            verification_status = domain_status
            confidence = "HIGH" if domain_verified else "LOW"
            if domain_verified:
                summary = (
                    f"Portal domain matches '{official_domain}' over HTTPS with no sensitive "
                    "credential prompts observed."
                )
            else:
                summary = (
                    "No sensitive credential prompts or HTTPS issues were detected, but the "
                    "portal domain is unverified against a configured reference."
                )
            if not recommended_actions:
                recommended_actions.append(
                    "Confirm the portal URL matches venue signage before accepting terms."
                )

        return PortalAssessment(
            submitted_url=submitted_url,
            final_url=final_url,
            domain=domain,
            official_domain=official_domain.strip().lower().rstrip(".") if official_domain else None,
            uses_https=uses_https,
            initial_https=init_https,
            https_downgrade=https_downgrade,
            status_code=status_code,
            page_title=page_title,
            redirect_chain=redirect_chain,
            domain_verification_status=domain_status,
            domain_verification_label=VERIFICATION_LABELS[domain_status],
            risk_level=risk_level,
            verification_status=verification_status,
            verification_label=VERIFICATION_LABELS[verification_status],
            confidence=confidence,  # type: ignore[arg-type]
            summary=summary,
            visible_field_categories=visible_categories,
            sensitive_field_categories=sensitive_categories,
            forms=forms,
            findings=findings,
            missing_evidence=missing_evidence,
            recommended_actions=_deduplicate_preserve_order(recommended_actions),
            analysis_mode=analysis_mode,  # type: ignore[arg-type]
            truncated=truncated,
        )
