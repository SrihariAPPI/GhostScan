"""Dedicated modular RiskEngine combining Wi-Fi, portal, and profile evidence."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from .models import (
    FindingSeverity,
    PortalAssessment,
    RiskLevel,
    WifiNetworkAssessment,
)
from .wifi_analyzer import VERIFICATION_LABELS


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _deduplicate_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    output: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            output.append(item)
    return output


class TriggeringEvidence(BaseModel):
    """Normalized warning indicator contributing to an overall risk classification."""

    source: Literal["network", "portal", "correlation"]
    code: str
    severity: FindingSeverity
    title: str
    description: str


class OverallRiskAssessment(BaseModel):
    """Explainable overall assessment combining Wi-Fi, portal, and uncertainty evidence."""

    risk_level: RiskLevel
    verification_label: str
    confidence: Literal["LOW", "MEDIUM", "HIGH"]
    confidence_reason: str
    classification_reason: str
    summary: str
    triggering_evidence: list[TriggeringEvidence] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    recommended_actions: list[str] = Field(default_factory=list)
    disclaimer: str = (
        "Risk indicators highlight observable anomalies or missing verification and do not "
        "prove a malicious attack."
    )


class CombinedAssessmentReport(BaseModel):
    """Three-section security report returned by RiskEngine and /api/assessment/run."""

    generated_at: str
    network_assessment: Optional[WifiNetworkAssessment] = None
    portal_assessment: Optional[PortalAssessment] = None
    overall_assessment: OverallRiskAssessment


class RiskEngine:
    """Combines wireless, captive portal, and trusted-profile evidence into explainable risk."""

    _SINGLE_INDICATOR_NON_ESCALATING_CODES = frozenset(
        {"SSID_LOOKALIKE_DETECTED", "TRUSTED_BSSID_UNEXPECTED"}
    )

    def assess(
        self,
        network_assessment: Optional[WifiNetworkAssessment] = None,
        portal_assessment: Optional[PortalAssessment] = None,
    ) -> dict[str, Any]:
        """Produce a structured 3-section assessment report dictionary."""
        report = self.build_report(
            network_assessment=network_assessment,
            portal_assessment=portal_assessment,
        )
        return report.model_dump()

    def build_report(
        self,
        network_assessment: Optional[WifiNetworkAssessment] = None,
        portal_assessment: Optional[PortalAssessment] = None,
    ) -> CombinedAssessmentReport:
        """Build a validated CombinedAssessmentReport from network and portal assessments."""
        triggering: list[TriggeringEvidence] = []
        missing_evidence: list[str] = []
        recommended_actions: list[str] = []

        net_warnings = []
        portal_warnings = []

        if network_assessment is not None:
            for finding in network_assessment.findings:
                if finding.severity in ("MEDIUM", "HIGH"):
                    net_warnings.append(finding)
                    triggering.append(
                        TriggeringEvidence(
                            source="network",
                            code=finding.code,
                            severity=finding.severity,
                            title=finding.title,
                            description=finding.description,
                        )
                    )
            missing_evidence.extend(network_assessment.missing_evidence)
            recommended_actions.extend(network_assessment.recommended_actions)
        else:
            missing_evidence.append(
                "No Wi-Fi network observation was selected for this assessment."
            )

        if portal_assessment is not None:
            for finding in portal_assessment.findings:
                if finding.severity in ("MEDIUM", "HIGH"):
                    portal_warnings.append(finding)
                    triggering.append(
                        TriggeringEvidence(
                            source="portal",
                            code=finding.code,
                            severity=finding.severity,
                            title=finding.title,
                            description=finding.description,
                        )
                    )
            missing_evidence.extend(portal_assessment.missing_evidence)
            recommended_actions.extend(portal_assessment.recommended_actions)
        else:
            missing_evidence.append(
                "No captive portal URL or HTML sample was assessed."
            )

        # Cross-domain correlation: independent Wi-Fi and portal warnings together elevate risk.
        has_cross_domain = bool(net_warnings and portal_warnings)
        if has_cross_domain:
            triggering.append(
                TriggeringEvidence(
                    source="correlation",
                    code="CROSS_DOMAIN_NETWORK_AND_PORTAL_ANOMALY",
                    severity="HIGH",
                    title="Warning indicators observed on both Wi-Fi and captive portal",
                    description=(
                        f"{len(net_warnings)} wireless warning(s) co-occur with "
                        f"{len(portal_warnings)} captive portal warning(s)."
                    ),
                )
            )
            recommended_actions.insert(
                0,
                "Avoid submitting credentials or OTPs when both wireless and portal warning indicators are present.",
            )

        available_levels = [
            item.risk_level
            for item in (network_assessment, portal_assessment)
            if item is not None
        ]
        non_unknown_levels = [lvl for lvl in available_levels if lvl != "UNKNOWN"]

        if not non_unknown_levels:
            overall_risk: RiskLevel = "UNKNOWN"
            verification_label = VERIFICATION_LABELS["insufficient_evidence"]
            confidence: Literal["LOW", "MEDIUM", "HIGH"] = "LOW"
            confidence_reason = (
                "Insufficient evaluable evidence because network and/or portal inspection could "
                "not be completed."
            )
            classification_reason = (
                "Classified as UNKNOWN because neither wireless observation nor portal inspection "
                "provided sufficient verifiable evidence."
            )
            summary = (
                "Insufficient evidence to classify overall risk; provide network or portal evidence."
            )
            if not recommended_actions:
                recommended_actions.append(
                    "Provide an observed Wi-Fi network or an inspectable public captive portal URL/HTML."
                )
        elif has_cross_domain or "HIGH" in non_unknown_levels:
            # Explicit guard: single lookalike-SSID or single unfamiliar-BSSID warning cannot be HIGH.
            only_single_non_escalating = (
                not has_cross_domain
                and len(triggering) == 1
                and triggering[0].code in self._SINGLE_INDICATOR_NON_ESCALATING_CODES
            )
            if only_single_non_escalating:
                overall_risk = "MEDIUM"
                verification_label = VERIFICATION_LABELS["warning_indicators_detected"]
                confidence = "MEDIUM"
                confidence_reason = (
                    "Single wireless anomaly observed without corroborating encryption downgrade or "
                    "portal warning indicators."
                )
                classification_reason = (
                    f"Classified as MEDIUM (not HIGH) because '{triggering[0].code}' alone can "
                    "occur on legitimate networks and requires operator verification."
                )
                summary = f"One warning indicator requires verification: {triggering[0].title}."
            else:
                overall_risk = "HIGH"
                verification_label = VERIFICATION_LABELS["warning_indicators_detected"]
                has_trusted_ref = bool(
                    (network_assessment and network_assessment.matched_profile_id is not None)
                    or (portal_assessment and portal_assessment.official_domain)
                )
                if has_cross_domain or len(triggering) >= 2 or has_trusted_ref:
                    confidence = "HIGH"
                    confidence_reason = (
                        "Corroborating warning indicators across multiple attributes or against a "
                        "configured trusted reference."
                    )
                else:
                    confidence = "MEDIUM"
                    confidence_reason = (
                        "High-impact indicator observed, though a configured reference baseline was "
                        "not available for all dimensions."
                    )
                classification_reason = (
                    "Classified as HIGH due to correlated wireless and captive portal warning indicators."
                    if has_cross_domain
                    else f"Classified as HIGH due to {len(triggering)} warning indicator(s) including high-severity findings."
                )
                summary = (
                    f"Multiple or high-impact warning indicators ({len(triggering)} total) "
                    "require attention before trusting this network or portal."
                )
        elif "MEDIUM" in non_unknown_levels:
            overall_risk = "MEDIUM"
            verification_label = VERIFICATION_LABELS["warning_indicators_detected"]
            confidence = "MEDIUM"
            confidence_reason = (
                "One or more moderate warning indicators were observed without corroborating "
                "cross-domain anomalies."
            )
            classification_reason = (
                "Classified as MEDIUM because one or more warning indicators require verification "
                "before trusting the connection."
            )
            summary = (
                f"Warning indicators detected ({len(triggering)} total) require user "
                "verification prior to login."
            )
        else:
            overall_risk = "LOW"
            net_verified = bool(
                network_assessment
                and network_assessment.verification_status == "verified_against_reference"
            )
            portal_verified = bool(
                portal_assessment
                and portal_assessment.verification_status == "verified_against_reference"
            )
            portal_unusable = bool(
                portal_assessment
                and (portal_assessment.analysis_mode == "blocked" or portal_assessment.truncated)
            )
            if net_verified or portal_verified:
                verification_label = VERIFICATION_LABELS["verified_against_reference"]
                if (
                    network_assessment is not None
                    and portal_assessment is not None
                    and net_verified
                    and portal_verified
                    and not portal_unusable
                ):
                    confidence = "HIGH"
                    confidence_reason = (
                        "Both wireless attributes and captive portal domain matched configured "
                        "trusted references."
                    )
                else:
                    confidence = "MEDIUM"
                    confidence_reason = (
                        "One dimension matched a configured reference while the remaining "
                        "dimension was unverified or omitted."
                    )
                classification_reason = (
                    "Classified as LOW because no selected warning indicators were identified and "
                    "observed attributes matched configured references."
                )
                summary = (
                    "No warning indicators were detected, and evaluated attributes match "
                    "configured references."
                )
            else:
                verification_label = VERIFICATION_LABELS["unverified"]
                confidence = "LOW"
                confidence_reason = (
                    "No trusted network profile or official portal domain matched the observed "
                    "targets, leaving ownership unverified."
                )
                classification_reason = (
                    "Classified as LOW because no warning indicators were detected, though "
                    "authenticity against trusted references remains unverified."
                )
                summary = (
                    "No selected warning indicators were identified, though one or more attributes "
                    "remain unverified against trusted references."
                )

        return CombinedAssessmentReport(
            generated_at=_utc_now_iso(),
            network_assessment=network_assessment,
            portal_assessment=portal_assessment,
            overall_assessment=OverallRiskAssessment(
                risk_level=overall_risk,
                verification_label=verification_label,
                confidence=confidence,
                confidence_reason=confidence_reason,
                classification_reason=classification_reason,
                summary=summary,
                triggering_evidence=triggering,
                missing_evidence=_deduplicate_preserve_order(missing_evidence),
                recommended_actions=_deduplicate_preserve_order(recommended_actions),
            ),
        )
