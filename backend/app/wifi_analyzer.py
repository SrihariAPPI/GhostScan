"""Explainable Wi-Fi observation analyzer and trusted-profile comparator."""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone
from typing import Any, Optional

from .models import (
    AssessmentFinding,
    RiskLevel,
    TrustedProfile,
    VerificationStatus,
    WifiNetworkAssessment,
    WifiObservation,
    WifiScanAnalysis,
    WifiScanSnapshot,
)

VERIFICATION_LABELS: dict[VerificationStatus, str] = {
    "verified_against_reference": "Verified against configured reference",
    "unverified": "Unverified",
    "warning_indicators_detected": "Warning indicators detected",
    "insufficient_evidence": "Insufficient evidence",
}

AUTH_STRENGTH_RANK: dict[str, int] = {
    "OPEN": 0,
    "WEP": 1,
    "WPA_PSK": 2,
    "WPA_WPA2_PSK": 3,
    "WPA2_PSK": 4,
    "OWE": 4,
    "WAPI_PSK": 4,
    "WPA2_ENTERPRISE": 5,
    "WPA2_WPA3_PSK": 5,
    "WPA3_PSK": 6,
    "WPA3_EXT_PSK": 6,
    "WPA3_EXT_PSK_MIXED_MODE": 6,
    "DPP": 6,
    "WPA3_ENT_192": 7,
}

_CONFUSABLE_MAP = str.maketrans(
    {
        # Cyrillic homoglyphs
        "а": "a",
        "е": "e",
        "о": "o",
        "р": "p",
        "с": "c",
        "х": "x",
        "і": "i",
        "у": "y",
        "к": "k",
        "т": "t",
        "н": "h",
        "в": "b",
        "м": "m",
        # Greek homoglyphs
        "α": "a",
        "ε": "e",
        "ο": "o",
        "ρ": "p",
        "τ": "t",
        "κ": "k",
        "ν": "v",
        "χ": "x",
        # Common ASCII leet substitutions
        "0": "o",
        "1": "l",
        "3": "e",
        "4": "a",
        "5": "s",
        "7": "t",
        "@": "a",
        "$": "s",
    }
)

_SEPARATOR_RE = re.compile(r"[\s_\-.]+")

_DECOY_AFFIX_WORDS = (
    "free",
    "guest",
    "public",
    "login",
    "portal",
    "5g",
    "2g",
    "fast",
    "vip",
    "secure",
    "official",
    "wifi",
    "hotspot",
    "open",
    "connect",
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _fold_confusables(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text).strip().lower()
    return normalized.translate(_CONFUSABLE_MAP)


def _compact_ssid(text: str) -> str:
    return _SEPARATOR_RE.sub("", _fold_confusables(text))


def _levenshtein_distance(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)

    prev = list(range(len(b) + 1))
    for i, ch_a in enumerate(a, start=1):
        curr = [i]
        for j, ch_b in enumerate(b, start=1):
            cost = 0 if ch_a == ch_b else 1
            curr.append(min(curr[-1] + 1, prev[j] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1]


def compute_ssid_similarity(observed_ssid: str, reference_ssid: str) -> dict[str, Any]:
    """Compare an observed SSID against a trusted reference SSID for lookalike variants."""
    if not observed_ssid or not reference_ssid or observed_ssid == reference_ssid:
        return {
            "is_lookalike": False,
            "score": 1.0 if observed_ssid == reference_ssid and observed_ssid else 0.0,
            "reason": None,
            "edit_distance": 0 if observed_ssid == reference_ssid else len(observed_ssid),
        }

    obs_compact = _compact_ssid(observed_ssid)
    ref_compact = _compact_ssid(reference_ssid)
    edit_dist = _levenshtein_distance(obs_compact, ref_compact)

    # 1. Trailing/leading whitespace or pure casing difference
    if observed_ssid.strip().lower() == reference_ssid.strip().lower():
        return {
            "is_lookalike": True,
            "score": 0.98,
            "reason": "whitespace_or_case_variant",
            "edit_distance": edit_dist,
        }

    # 2. Homoglyph, leet substitution, or separator differences (_, -, ., space)
    if obs_compact and obs_compact == ref_compact:
        return {
            "is_lookalike": True,
            "score": 0.95,
            "reason": "confusable_or_separator_variant",
            "edit_distance": edit_dist,
        }

    # 3. Decoy public-Wi-Fi affixes added around a trusted SSID
    if len(ref_compact) >= 5 and ref_compact in obs_compact:
        remainder = obs_compact.replace(ref_compact, "", 1)
        if any(word in remainder for word in _DECOY_AFFIX_WORDS):
            return {
                "is_lookalike": True,
                "score": 0.85,
                "reason": "decoy_affix_variant",
                "edit_distance": edit_dist,
            }
    if len(obs_compact) >= 5 and obs_compact in ref_compact:
        remainder = ref_compact.replace(obs_compact, "", 1)
        if any(word in remainder for word in _DECOY_AFFIX_WORDS):
            return {
                "is_lookalike": True,
                "score": 0.85,
                "reason": "decoy_affix_variant",
                "edit_distance": edit_dist,
            }

    # 4. Small character typo / single-character substitution
    max_len = max(len(obs_compact), len(ref_compact), 1)
    norm_sim = round(1.0 - (edit_dist / max_len), 3)
    if len(ref_compact) >= 4 and edit_dist <= 2 and norm_sim >= 0.78:
        return {
            "is_lookalike": True,
            "score": norm_sim,
            "reason": "edit_distance_near_match",
            "edit_distance": edit_dist,
        }

    return {
        "is_lookalike": False,
        "score": norm_sim,
        "reason": None,
        "edit_distance": edit_dist,
    }


def _deduplicate_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    output: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            output.append(item)
    return output


class WifiAnalyzer:
    """Evaluates passive Wi-Fi observations against configured trusted profiles."""

    def analyze_observation(
        self,
        observation: WifiObservation,
        trusted_profiles: list[TrustedProfile],
        peer_observations: Optional[list[WifiObservation]] = None,
    ) -> WifiNetworkAssessment:
        findings: list[AssessmentFinding] = []
        missing_evidence: list[str] = []
        recommended_actions: list[str] = []

        is_hidden = observation.hidden or observation.ssid == ""
        matched_profile: Optional[TrustedProfile] = None
        match_type: str = "none"
        similarity_score: Optional[float] = None

        bssid_verified = False
        auth_verified = False

        # Step A: Hidden SSID handling
        if is_hidden:
            findings.append(
                AssessmentFinding(
                    code="HIDDEN_SSID",
                    severity="INFO",
                    title="Hidden SSID broadcast",
                    description="This access point does not broadcast a network name (SSID).",
                    evidence={
                        "bssid": observation.bssid,
                        "channel": observation.channel,
                        "auth": observation.auth,
                    },
                    explanation=(
                        "Hidden SSIDs omit their network name in beacon frames. "
                        "This is common in enterprise or private deployments, but prevents "
                        "matching against SSID-based trusted profiles."
                    ),
                    suggested_action=(
                        "Confirm the BSSID and expected security configuration with the "
                        "network administrator before connecting."
                    ),
                )
            )
            missing_evidence.append(
                "Network SSID is hidden, so SSID-based trusted profile matching cannot be performed."
            )
            recommended_actions.append(
                "Verify the BSSID with the venue or network owner before associating."
            )
        else:
            # Step B: Match against trusted profiles (exact SSID first, then lookalike)
            for profile in trusted_profiles:
                if observation.ssid == profile.ssid:
                    matched_profile = profile
                    match_type = "exact_ssid"
                    similarity_score = 1.0
                    break

            if matched_profile is None and trusted_profiles:
                best_score = 0.0
                best_sim: Optional[dict[str, Any]] = None
                for profile in trusted_profiles:
                    sim = compute_ssid_similarity(observation.ssid, profile.ssid)
                    if sim["is_lookalike"] and sim["score"] > best_score:
                        best_score = float(sim["score"])
                        matched_profile = profile
                        best_sim = sim

                if matched_profile is not None and best_sim is not None:
                    match_type = "lookalike_ssid"
                    similarity_score = float(best_sim["score"])
                    findings.append(
                        AssessmentFinding(
                            code="SSID_LOOKALIKE_DETECTED",
                            severity="MEDIUM",
                            title="Network name closely resembles a trusted profile",
                            description=(
                                f"Observed SSID '{observation.ssid}' is visually or lexically "
                                f"similar to trusted profile '{matched_profile.ssid}'."
                            ),
                            evidence={
                                "observed_ssid": observation.ssid,
                                "reference_ssid": matched_profile.ssid,
                                "profile_name": matched_profile.name,
                                "similarity_score": similarity_score,
                                "edit_distance": best_sim["edit_distance"],
                                "match_reason": best_sim["reason"],
                            },
                            explanation=(
                                "Lookalike network names can indicate an impersonation attempt "
                                "(such as an evil-twin or decoy guest hotspot), or a legitimate "
                                "secondary SSID operated nearby. Name similarity alone does not "
                                "prove malicious intent."
                            ),
                            suggested_action=(
                                f"Verify with the network operator whether '{observation.ssid}' "
                                f"is officially affiliated with '{matched_profile.name}' before connecting."
                            ),
                        )
                    )
                    recommended_actions.append(
                        f"Confirm whether '{observation.ssid}' is officially operated by {matched_profile.name}."
                    )

        # Step C: Exact profile attribute verification (BSSID + security mode)
        if match_type == "exact_ssid" and matched_profile is not None:
            if matched_profile.expected_bssids:
                if observation.bssid in matched_profile.expected_bssids:
                    bssid_verified = True
                    findings.append(
                        AssessmentFinding(
                            code="TRUSTED_BSSID_MATCHED",
                            severity="INFO",
                            title="BSSID matches trusted profile",
                            description=(
                                f"Observed BSSID {observation.bssid} is listed in trusted "
                                f"profile '{matched_profile.name}'."
                            ),
                            evidence={
                                "bssid": observation.bssid,
                                "expected_bssids": matched_profile.expected_bssids,
                            },
                            explanation=(
                                "The hardware MAC address matches a previously recorded access "
                                "point for this trusted network."
                            ),
                            suggested_action="Continue normal verification if a captive portal appears.",
                        )
                    )
                else:
                    findings.append(
                        AssessmentFinding(
                            code="TRUSTED_BSSID_UNEXPECTED",
                            severity="MEDIUM",
                            title="Unexpected BSSID for trusted network name",
                            description=(
                                f"SSID '{observation.ssid}' was observed from BSSID "
                                f"{observation.bssid}, which is not in the configured trusted BSSID list."
                            ),
                            evidence={
                                "observed_bssid": observation.bssid,
                                "expected_bssids": matched_profile.expected_bssids,
                                "profile_name": matched_profile.name,
                            },
                            explanation=(
                                "An unfamiliar BSSID broadcasting a trusted SSID may indicate an "
                                "unauthorized access point, or a benign hardware replacement, mesh "
                                "extender, or additional access point added by the administrator."
                            ),
                            suggested_action=(
                                "Check whether the venue added or replaced access points before trusting "
                                "this connection."
                            ),
                        )
                    )
                    recommended_actions.append(
                        "Verify the unfamiliar BSSID with the network administrator or use a VPN if unsure."
                    )
            else:
                missing_evidence.append(
                    f"Trusted profile '{matched_profile.name}' has no pinned expected BSSIDs."
                )

            obs_auth = observation.auth.upper()
            if matched_profile.expected_auth_modes:
                if obs_auth in matched_profile.expected_auth_modes:
                    auth_verified = True
                    findings.append(
                        AssessmentFinding(
                            code="TRUSTED_SECURITY_MATCHED",
                            severity="INFO",
                            title="Security mode matches trusted profile",
                            description=(
                                f"Observed security '{obs_auth}' matches trusted profile "
                                f"'{matched_profile.name}'."
                            ),
                            evidence={
                                "observed_auth": obs_auth,
                                "expected_auth_modes": matched_profile.expected_auth_modes,
                            },
                            explanation=(
                                "The wireless authentication mode matches the expected configuration "
                                "for this network."
                            ),
                            suggested_action="No wireless security downgrade was detected.",
                        )
                    )
                else:
                    obs_rank = AUTH_STRENGTH_RANK.get(obs_auth)
                    expected_ranks = [
                        AUTH_STRENGTH_RANK[m]
                        for m in matched_profile.expected_auth_modes
                        if m in AUTH_STRENGTH_RANK
                    ]
                    min_expected = min(expected_ranks) if expected_ranks else None
                    is_downgrade = (
                        obs_rank is not None
                        and min_expected is not None
                        and obs_rank < min_expected
                    )
                    if is_downgrade:
                        downgrade_severity = "HIGH" if obs_auth in ("OPEN", "WEP") else "MEDIUM"
                        findings.append(
                            AssessmentFinding(
                                code="SECURITY_DOWNGRADE_VS_PROFILE",
                                severity=downgrade_severity,
                                title="Weaker security mode than trusted profile",
                                description=(
                                    f"Observed '{obs_auth}' on '{observation.ssid}', whereas trusted "
                                    f"profile '{matched_profile.name}' expects {matched_profile.expected_auth_modes}."
                                ),
                                evidence={
                                    "observed_auth": obs_auth,
                                    "expected_auth_modes": matched_profile.expected_auth_modes,
                                },
                                explanation=(
                                    "A weaker encryption or open authentication mode compared to the "
                                    "configured trusted baseline can expose link-layer traffic or "
                                    "indicate a misconfigured or spoofed access point."
                                ),
                                suggested_action=(
                                    "Avoid connecting to this SSID until the security configuration "
                                    "mismatch is explained by the network operator."
                                ),
                            )
                        )
                    else:
                        findings.append(
                            AssessmentFinding(
                                code="SECURITY_MISMATCH_VS_PROFILE",
                                severity="MEDIUM",
                                title="Security mode differs from trusted profile",
                                description=(
                                    f"Observed '{obs_auth}' on '{observation.ssid}', which differs "
                                    f"from expected modes {matched_profile.expected_auth_modes}."
                                ),
                                evidence={
                                    "observed_auth": obs_auth,
                                    "expected_auth_modes": matched_profile.expected_auth_modes,
                                },
                                explanation=(
                                    "The security mode differs from the recorded profile. This may "
                                    "reflect a legitimate network configuration update or an unverified AP."
                                ),
                                suggested_action=(
                                    "Confirm with the network operator whether encryption settings changed."
                                ),
                            )
                        )
                    recommended_actions.append(
                        "Do not enter credentials on this network until the security mode mismatch is verified."
                    )
            else:
                missing_evidence.append(
                    f"Trusted profile '{matched_profile.name}' has no pinned expected security modes."
                )

        # Step D: Baseline RF encryption checks
        obs_auth = observation.auth.upper()
        if obs_auth == "OPEN":
            findings.append(
                AssessmentFinding(
                    code="OPEN_NETWORK",
                    severity="MEDIUM",
                    title="Open (unencrypted) wireless network",
                    description="This access point uses OPEN authentication with no Wi-Fi link encryption.",
                    evidence={"auth": obs_auth, "bssid": observation.bssid},
                    explanation=(
                        "Traffic transmitted over an OPEN Wi-Fi link is not encrypted at the "
                        "wireless layer. While common on public guest/captive-portal hotspots, "
                        "it requires strict HTTPS verification and avoids sensitive activity without a VPN."
                    ),
                    suggested_action=(
                        "Ensure any captive portal and websites use valid HTTPS, and avoid sensitive "
                        "logins without trusted end-to-end encryption."
                    ),
                )
            )
            recommended_actions.append(
                "Inspect any captive portal URL before submitting data and prefer HTTPS/VPN."
            )
        elif obs_auth in ("WEP", "WPA_PSK"):
            findings.append(
                AssessmentFinding(
                    code="LEGACY_ENCRYPTION",
                    severity="MEDIUM",
                    title="Deprecated Wi-Fi security protocol",
                    description=f"This access point advertises legacy '{obs_auth}' security.",
                    evidence={"auth": obs_auth, "bssid": observation.bssid},
                    explanation=(
                        f"{obs_auth} relies on deprecated cryptographic mechanisms that offer weaker "
                        "protection than WPA2/WPA3."
                    ),
                    suggested_action="Prefer WPA2/WPA3 networks or use an encrypted VPN tunnel.",
                )
            )
            recommended_actions.append(
                "Use a trusted VPN if you must communicate over a legacy-encrypted network."
            )
        elif obs_auth == "UNKNOWN":
            missing_evidence.append("Wi-Fi authentication mode was reported as UNKNOWN by the scanner.")

        # Step E: Same-SSID peer consistency check across scan snapshot
        if peer_observations and not is_hidden:
            peers = [
                p
                for p in peer_observations
                if p.ssid == observation.ssid and p.bssid != observation.bssid
            ]
            if peers:
                peer_auths = sorted({p.auth.upper() for p in peers})
                all_auths = {obs_auth, *peer_auths}
                if len(all_auths) > 1:
                    findings.append(
                        AssessmentFinding(
                            code="SAME_SSID_MIXED_SECURITY",
                            severity="MEDIUM",
                            title="Inconsistent security across access points sharing this SSID",
                            description=(
                                f"Multiple access points broadcast '{observation.ssid}' with "
                                f"different security configurations: {sorted(all_auths)}."
                            ),
                            evidence={
                                "ssid": observation.ssid,
                                "observed_bssid": observation.bssid,
                                "observed_auth": obs_auth,
                                "peer_bssids": [p.bssid for p in peers],
                                "peer_auth_modes": peer_auths,
                            },
                            explanation=(
                                "Access points sharing the same SSID normally use consistent "
                                "encryption settings. Mixed open and encrypted APs on one SSID "
                                "can indicate a misconfiguration or an unauthorized parallel AP."
                            ),
                            suggested_action=(
                                "Check BSSID details and avoid associating with the weaker AP."
                            ),
                        )
                    )
                    recommended_actions.append(
                        "Compare BSSIDs sharing this SSID and avoid open/weaker variants."
                    )

        # Step F: Synthesize non-accusatory risk classification
        warning_findings = [f for f in findings if f.severity in ("MEDIUM", "HIGH")]

        if not warning_findings:
            if is_hidden:
                risk_level: RiskLevel = "UNKNOWN"
                verification_status: VerificationStatus = "insufficient_evidence"
                confidence: str = "LOW"
                summary = (
                    "Insufficient evidence to verify this hidden access point against SSID profiles."
                )
            elif match_type == "exact_ssid" and (bssid_verified or auth_verified):
                risk_level = "LOW"
                verification_status = "verified_against_reference"
                confidence = "HIGH" if (bssid_verified and auth_verified) else "MEDIUM"
                summary = (
                    f"Observed wireless attributes match configured profile '{matched_profile.name}'."
                )
                if not recommended_actions:
                    recommended_actions.append(
                        "No wireless warning indicators found; still verify any captive portal URL before logging in."
                    )
            else:
                risk_level = "LOW"
                verification_status = "unverified"
                confidence = "LOW"
                if match_type == "none":
                    missing_evidence.append(
                        "No trusted network profile is configured for this SSID; ownership and BSSID authenticity are unverified."
                    )
                summary = (
                    "No wireless warning indicators were observed, but this network is unverified "
                    "against configured trusted profiles."
                )
                recommended_actions.append(
                    "Confirm the official network name with the venue or add a trusted profile if verified."
                )
        else:
            # Explicit guard: never classify HIGH solely from SSID similarity or an unfamiliar BSSID alone.
            if len(warning_findings) == 1:
                risk_level = "MEDIUM"
                verification_status = "warning_indicators_detected"
                confidence = "MEDIUM"
                summary = (
                    f"One warning indicator requires verification: {warning_findings[0].title}."
                )
            else:
                risk_level = "HIGH"
                verification_status = "warning_indicators_detected"
                confidence = "HIGH" if match_type == "exact_ssid" else "MEDIUM"
                summary = (
                    f"{len(warning_findings)} wireless warning indicators require attention before "
                    "trusting this network."
                )

        return WifiNetworkAssessment(
            observation=observation,
            risk_level=risk_level,
            verification_status=verification_status,
            verification_label=VERIFICATION_LABELS[verification_status],
            matched_profile_id=matched_profile.id if matched_profile else None,
            matched_profile_name=matched_profile.name if matched_profile else None,
            match_type=match_type,  # type: ignore[arg-type]
            similarity_score=similarity_score,
            confidence=confidence,  # type: ignore[arg-type]
            summary=summary,
            findings=findings,
            missing_evidence=missing_evidence,
            recommended_actions=_deduplicate_preserve_order(recommended_actions),
        )

    def analyze_snapshot(
        self,
        snapshot: WifiScanSnapshot,
        trusted_profiles: list[TrustedProfile],
    ) -> WifiScanAnalysis:
        assessments = [
            self.analyze_observation(
                observation=obs,
                trusted_profiles=trusted_profiles,
                peer_observations=snapshot.networks,
            )
            for obs in snapshot.networks
        ]
        risk_counts: dict[RiskLevel, int] = {
            "LOW": 0,
            "MEDIUM": 0,
            "HIGH": 0,
            "UNKNOWN": 0,
        }
        for item in assessments:
            risk_counts[item.risk_level] += 1

        return WifiScanAnalysis(
            scan_id=snapshot.scan_id,
            analyzed_at=_utc_now_iso(),
            total_networks=len(assessments),
            risk_counts=risk_counts,
            assessments=assessments,
        )
