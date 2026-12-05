import type {
  AssessmentFinding,
  AssessmentRecord,
  BleLatestResponse,
  CombinedAssessmentReport,
  DemoScenarioInfo,
  DeviceConnectionState,
  DeviceRole,
  FormFieldSummary,
  HealthResponse,
  LatestObservationsResponse,
  ModeStatusSnapshot,
  OperatingMode,
  PortalAssessment,
  PortalFormSummary,
  RiskLevel,
  SafeFixtureInfo,
  TrustedProfile,
  TrustedProfileCreate,
  VerificationStatus,
  WifiLatestResponse,
  WifiNetworkAssessment,
  WifiObservation,
  WifiScanAnalysis,
  WifiScanSnapshot,
} from "../types/ghostscan";

const STORAGE_PROFILES_KEY = "ghostscan.standalone.trusted_profiles.v1";

const FIXTURE_HTML: Record<string, string> = {
  "trusted_portal.html": `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8" /><title>Campus Wi-Fi Guest Access</title></head><body><main><h1>Campus Wi-Fi Guest Access</h1><form action="/accept" method="POST"><div><label for="voucher_code">Visitor Access Code (Optional)</label><input id="voucher_code" name="voucher_code" type="text" placeholder="Enter visitor code if provided" /></div><div><input id="terms_accepted" name="terms_accepted" type="checkbox" required /><label for="terms_accepted">I agree to the Campus Acceptable Use Policy</label></div><button type="submit">Continue to Network</button></form></main></body></html>`,
  "suspicious_otp_portal.html": `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8" /><title>Campus Wi-Fi Verification Required</title></head><body><main><h1>Urgent: Verify Your Campus Account to Stay Connected</h1><form action="/verify-session" method="POST"><div><label for="mobile_num">Mobile Phone Number</label><input id="mobile_num" name="mobile_number" type="tel" /></div><div><label for="acct_pwd">Email / Campus Account Password</label><input id="acct_pwd" name="account_password" type="password" autocomplete="current-password" /></div><div><label for="otp_code">Enter 6-digit SMS OTP</label><input id="otp_code" name="otp_code" type="text" autocomplete="one-time-code" /></div><button type="submit">Verify Now</button></form></main></body></html>`,
  "excessive_info_portal.html": `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8" /><title>Airport High-Speed Wi-Fi Activation</title></head><body><main><h1>Airport High-Speed Wi-Fi Activation</h1><form action="http://collect-data.example/submit" method="POST"><input type="hidden" name="session_nonce" value="demo-123" /><div><label for="full_name">Full Name</label><input id="full_name" name="full_name" type="text" /></div><div><label for="card_number">Credit or Debit Card Number</label><input id="card_number" name="card_number" type="text" autocomplete="cc-number" /></div><div><label for="cvv">Card Security Code (CVV)</label><input id="cvv" name="cvv" type="password" autocomplete="cc-csc" /></div><div><label for="aadhaar_number">Government / National ID (Aadhaar / Passport)</label><input id="aadhaar_number" name="aadhaar_number" type="text" /></div><button type="submit">Activate Wi-Fi</button></form></main></body></html>`,
};

const FIXTURE_LIST: SafeFixtureInfo[] = [
  {
    name: "trusted_portal.html",
    title: "Scenario A — Authorized Campus Guest Portal",
    suggested_url: "https://wifi.campus.edu/portal",
    official_domain: "wifi.campus.edu",
    description:
      "Clean HTTPS portal requesting only terms acceptance and an optional visitor voucher.",
  },
  {
    name: "suspicious_otp_portal.html",
    title: "Scenario C1 — Simulated Credential & OTP Portal",
    suggested_url: "http://wifi-campus-edu-login.example/verify",
    official_domain: "wifi.campus.edu",
    description:
      "Unencrypted HTTP lookalike domain requesting account password, phone number, and SMS OTP.",
  },
  {
    name: "excessive_info_portal.html",
    title: "Scenario C2 — Simulated Excessive Information Portal",
    suggested_url: "https://guest-verify.example/pay",
    official_domain: "airport-guest.example",
    description:
      "Requests payment card, CVV, and government ID while submitting to an HTTP cross-domain endpoint.",
  },
];

const DEMO_SCENARIOS: DemoScenarioInfo[] = [
  {
    id: "trusted",
    label: "Scenario A: Trusted Network & Authorized Portal",
    description:
      "Demonstrates an exact trusted profile match (Campus_WiFi, expected BSSID & WPA2_ENTERPRISE) paired with an authorized HTTPS guest portal.",
    default_portal_url: "https://wifi.campus.edu/portal",
    default_official_domain: "wifi.campus.edu",
    default_fixture_name: "trusted_portal.html",
  },
  {
    id: "lookalike_wifi",
    label: "Scenario B: Lookalike Wi-Fi & Mismatched Trusted Profile",
    description:
      "Demonstrates a legitimate Campus_WiFi AP alongside a lookalike Campus_WiFi_Free (OPEN), an unexpected-BSSID OPEN Campus_WiFi downgrade, and a WPA2 lookalike Campus_W1Fi.",
    default_portal_url: "https://wifi.campus.edu/portal",
    default_official_domain: "wifi.campus.edu",
    default_fixture_name: "trusted_portal.html",
  },
  {
    id: "suspicious_portal",
    label: "Scenario C: Simulated Suspicious Captive Portal",
    description:
      "Demonstrates open guest networks paired with simulated captive portal fixtures requesting passwords, SMS OTPs, or excessive payment/government ID fields.",
    default_portal_url: "http://wifi-campus-edu-login.example/verify",
    default_official_domain: "wifi.campus.edu",
    default_fixture_name: "suspicious_otp_portal.html",
  },
];

const VERIFICATION_LABELS: Record<VerificationStatus, string> = {
  verified_against_reference: "Verified against configured reference",
  unverified: "Unverified",
  warning_indicators_detected: "Warning indicators detected",
  insufficient_evidence: "Insufficient evidence",
};

const DISCONNECTED_DEVICES: Record<DeviceRole, DeviceConnectionState> = {
  esp32_wifi: {
    role: "esp32_wifi",
    port: null,
    baudrate: 115200,
    status: "disconnected",
    last_error: null,
    connected_at: null,
    last_message_at: null,
    messages_received: 0,
    parse_errors: 0,
    reconnect_attempts: 0,
    fw_version: null,
    scanning_enabled: null,
    scan_interval_ms: null,
  },
  esp32_c6_ble: {
    role: "esp32_c6_ble",
    port: null,
    baudrate: 115200,
    status: "disconnected",
    last_error: null,
    connected_at: null,
    last_message_at: null,
    messages_received: 0,
    parse_errors: 0,
    reconnect_attempts: 0,
    fw_version: null,
    scanning_enabled: null,
    scan_interval_ms: null,
  },
};

let currentMode: "live" | "demo" = "live";
let currentOperatingMode: OperatingMode = "microcontroller";
let activeScenario: DemoScenarioInfo["id"] | null = null;
let demoProfiles: TrustedProfile[] = [];
let currentSnapshot: WifiScanSnapshot | null = null;
let currentAnalysis: WifiScanAnalysis | null = null;
let scanHistory: WifiScanSnapshot[] = [];
let assessmentHistory: AssessmentRecord[] = [];
let nextAssessmentId = 1;

function buildStandaloneModeStatus(): ModeStatusSnapshot {
  const staticNote =
    "Static Vercel preview has no local backend URL; run local backend + hardware_agent.py or enable Demo Mode.";
  return {
    operating_mode: currentOperatingMode,
    deployment_mode: "cloud",
    active_source:
      currentOperatingMode === "laptop_only"
        ? "Standalone Preview (Run local backend for Laptop-Only Mode)"
        : "Standalone Preview (Run local backend for Microcontroller Mode)",
    scanning_active: false,
    last_successful_scan_at: currentSnapshot?.completed_at ?? null,
    laptop_wifi: {
      adapter: "wifi",
      available: false,
      status: "unsupported",
      detail: staticNote,
      error: null,
      last_checked_at: new Date().toISOString(),
    },
    laptop_ble: {
      adapter: "ble",
      available: false,
      status: "unsupported",
      detail: staticNote,
      error: null,
      last_checked_at: new Date().toISOString(),
    },
    esp32_wifi: DISCONNECTED_DEVICES.esp32_wifi,
    esp32_c6_ble: DISCONNECTED_DEVICES.esp32_c6_ble,
    remote_agent_connected: false,
    remote_agent_last_seen_at: null,
    errors: [],
  };
}

function loadStoredProfiles(): TrustedProfile[] {
  try {
    const raw = window.localStorage.getItem(STORAGE_PROFILES_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? (parsed as TrustedProfile[]) : [];
  } catch {
    return [];
  }
}

function saveStoredProfiles(items: TrustedProfile[]): void {
  try {
    window.localStorage.setItem(STORAGE_PROFILES_KEY, JSON.stringify(items));
  } catch {
    // ignore storage quota errors
  }
}

function compactSsid(ssid: string): string {
  return ssid
    .normalize("NFKC")
    .trim()
    .toLowerCase()
    .replace(/0/g, "o")
    .replace(/1/g, "l")
    .replace(/3/g, "e")
    .replace(/4/g, "a")
    .replace(/5/g, "s")
    .replace(/7/g, "t")
    .replace(/[\s_\-.]+/g, "");
}

function isLookalikeSsid(observed: string, reference: string): boolean {
  if (!observed || !reference || observed === reference) return false;
  const obsC = compactSsid(observed);
  const refC = compactSsid(reference);
  if (!obsC || !refC) return false;
  if (obsC === refC) return true;
  if (refC.length >= 5 && obsC.includes(refC)) {
    return /(free|guest|public|login|portal|5g|2g|fast|vip|secure|official|wifi|hotspot|open|connect)/.test(
      obsC.replace(refC, ""),
    );
  }
  return false;
}

function analyzeObservation(
  obs: WifiObservation,
  profiles: TrustedProfile[],
  peers: WifiObservation[],
): WifiNetworkAssessment {
  const findings: AssessmentFinding[] = [];
  const missingEvidence: string[] = [];
  const recommendedActions: string[] = [];

  let matched: TrustedProfile | null = null;
  let matchType: "exact_ssid" | "lookalike_ssid" | "none" = "none";
  let bssidVerified = false;
  let authVerified = false;

  if (obs.hidden || !obs.ssid) {
    findings.push({
      code: "HIDDEN_SSID",
      severity: "INFO",
      title: "Hidden SSID broadcast",
      description: "This access point does not broadcast a network name (SSID).",
      evidence: { bssid: obs.bssid, channel: obs.channel, auth: obs.auth },
      explanation: "Hidden SSIDs cannot be matched to SSID-based trusted profiles.",
      suggested_action: "Confirm the BSSID with the network administrator before connecting.",
    });
    missingEvidence.push("Network SSID is hidden.");
  } else {
    matched = profiles.find((p) => p.ssid === obs.ssid) ?? null;
    if (matched) {
      matchType = "exact_ssid";
    } else {
      matched = profiles.find((p) => isLookalikeSsid(obs.ssid, p.ssid)) ?? null;
      if (matched) {
        matchType = "lookalike_ssid";
        findings.push({
          code: "SSID_LOOKALIKE_DETECTED",
          severity: "MEDIUM",
          title: "Network name closely resembles a trusted profile",
          description: `Observed SSID '${obs.ssid}' resembles trusted profile '${matched.ssid}'.`,
          evidence: { observed_ssid: obs.ssid, reference_ssid: matched.ssid },
          explanation:
            "Lookalike network names can indicate an impersonation attempt or a legitimate adjacent hotspot. Similarity alone does not prove an attack.",
          suggested_action: `Confirm whether '${obs.ssid}' is officially operated by ${matched.name}.`,
        });
        recommendedActions.push(`Verify ownership of '${obs.ssid}' with ${matched.name}.`);
      }
    }
  }

  if (matchType === "exact_ssid" && matched) {
    if (matched.expected_bssids.length > 0) {
      if (matched.expected_bssids.includes(obs.bssid)) {
        bssidVerified = true;
        findings.push({
          code: "TRUSTED_BSSID_MATCHED",
          severity: "INFO",
          title: "BSSID matches trusted profile",
          description: `Observed BSSID ${obs.bssid} matches '${matched.name}'.`,
          evidence: { bssid: obs.bssid },
          explanation: "Hardware MAC matches the configured baseline.",
          suggested_action: "Continue normal portal verification if prompted.",
        });
      } else {
        findings.push({
          code: "TRUSTED_BSSID_UNEXPECTED",
          severity: "MEDIUM",
          title: "Unexpected BSSID for trusted network name",
          description: `SSID '${obs.ssid}' was observed from unfamiliar BSSID ${obs.bssid}.`,
          evidence: { observed_bssid: obs.bssid, expected_bssids: matched.expected_bssids },
          explanation:
            "An unfamiliar BSSID can indicate an unauthorized AP or a benign hardware replacement/extender.",
          suggested_action: "Verify the unfamiliar BSSID with the network operator.",
        });
        recommendedActions.push("Verify the unfamiliar BSSID before entering credentials.");
      }
    }

    if (matched.expected_auth_modes.length > 0) {
      if (matched.expected_auth_modes.includes(obs.auth.toUpperCase())) {
        authVerified = true;
        findings.push({
          code: "TRUSTED_SECURITY_MATCHED",
          severity: "INFO",
          title: "Security mode matches trusted profile",
          description: `Observed '${obs.auth}' matches '${matched.name}'.`,
          evidence: { observed_auth: obs.auth },
          explanation: "Wireless encryption mode matches the trusted profile.",
          suggested_action: "No wireless security downgrade detected.",
        });
      } else {
        findings.push({
          code: "SECURITY_DOWNGRADE_VS_PROFILE",
          severity: obs.auth === "OPEN" || obs.auth === "WEP" ? "HIGH" : "MEDIUM",
          title: "Security mode differs from trusted profile",
          description: `Observed '${obs.auth}' instead of expected ${matched.expected_auth_modes.join(", ")}.`,
          evidence: { observed_auth: obs.auth, expected_auth_modes: matched.expected_auth_modes },
          explanation: "A weaker security configuration exposes traffic or indicates a spoofed AP.",
          suggested_action: "Avoid connecting until the security mismatch is confirmed.",
        });
        recommendedActions.push("Do not enter credentials over a downgraded security mode.");
      }
    }
  }

  if (obs.auth === "OPEN") {
    findings.push({
      code: "OPEN_NETWORK",
      severity: "MEDIUM",
      title: "Open (unencrypted) wireless network",
      description: "This access point uses OPEN authentication with no Wi-Fi link encryption.",
      evidence: { auth: obs.auth, bssid: obs.bssid },
      explanation: "Traffic on an OPEN Wi-Fi link is unencrypted and requires strict HTTPS/VPN use.",
      suggested_action: "Verify HTTPS on all login pages and avoid sensitive activity without a VPN.",
    });
    recommendedActions.push("Inspect any captive portal URL before submitting information.");
  }

  const sameSsidPeers = peers.filter((p) => p.ssid === obs.ssid && p.bssid !== obs.bssid);
  if (sameSsidPeers.length > 0 && new Set([obs.auth, ...sameSsidPeers.map((p) => p.auth)]).size > 1) {
    findings.push({
      code: "SAME_SSID_MIXED_SECURITY",
      severity: "MEDIUM",
      title: "Inconsistent security across access points sharing this SSID",
      description: `Multiple APs broadcast '${obs.ssid}' with different security modes.`,
      evidence: { ssid: obs.ssid, observed_auth: obs.auth },
      explanation: "Mixed open and encrypted APs on the same SSID require verification.",
      suggested_action: "Avoid associating with the weaker AP.",
    });
  }

  const warnings = findings.filter((f) => f.severity === "MEDIUM" || f.severity === "HIGH");
  let riskLevel: RiskLevel = "LOW";
  let verificationStatus: VerificationStatus = "unverified";
  let confidence: "LOW" | "MEDIUM" | "HIGH" = "LOW";
  let summary = "";

  if (warnings.length === 0) {
    if (obs.hidden || !obs.ssid) {
      riskLevel = "UNKNOWN";
      verificationStatus = "insufficient_evidence";
      summary = "Insufficient evidence to verify this hidden access point.";
    } else if (matchType === "exact_ssid" && (bssidVerified || authVerified)) {
      riskLevel = "LOW";
      verificationStatus = "verified_against_reference";
      confidence = bssidVerified && authVerified ? "HIGH" : "MEDIUM";
      summary = `Observed wireless attributes match configured profile '${matched!.name}'.`;
    } else {
      riskLevel = "LOW";
      verificationStatus = "unverified";
      missingEvidence.push("No trusted network profile matches this SSID.");
      summary = "No wireless warning indicators observed, though this network is unverified.";
    }
  } else if (warnings.length === 1) {
    riskLevel = "MEDIUM";
    verificationStatus = "warning_indicators_detected";
    confidence = "MEDIUM";
    summary = `One warning indicator requires verification: ${warnings[0].title}.`;
  } else {
    riskLevel = "HIGH";
    verificationStatus = "warning_indicators_detected";
    confidence = matchType === "exact_ssid" ? "HIGH" : "MEDIUM";
    summary = `${warnings.length} wireless warning indicators require attention before trusting this network.`;
  }

  return {
    observation: obs,
    risk_level: riskLevel,
    verification_status: verificationStatus,
    verification_label: VERIFICATION_LABELS[verificationStatus],
    matched_profile_id: matched?.id ?? null,
    matched_profile_name: matched?.name ?? null,
    match_type: matchType,
    similarity_score: matchType === "exact_ssid" ? 1 : matchType === "lookalike_ssid" ? 0.9 : null,
    confidence,
    summary,
    disclaimer:
      "Risk indicators highlight anomalies requiring verification and do not prove an attack.",
    findings,
    missing_evidence: missingEvidence,
    recommended_actions: Array.from(new Set(recommendedActions)),
  };
}

function analyzeSnapshot(snapshot: WifiScanSnapshot, profiles: TrustedProfile[]): WifiScanAnalysis {
  const assessments = snapshot.networks.map((obs) =>
    analyzeObservation(obs, profiles, snapshot.networks),
  );
  const risk_counts: Record<RiskLevel, number> = { LOW: 0, MEDIUM: 0, HIGH: 0, UNKNOWN: 0 };
  for (const a of assessments) {
    risk_counts[a.risk_level] += 1;
  }
  return {
    scan_id: snapshot.scan_id,
    analyzed_at: new Date().toISOString(),
    total_networks: assessments.length,
    risk_counts,
    assessments,
  };
}

function isBlockedTargetHost(hostname: string): string | null {
  const h = hostname.toLowerCase();
  if (
    h === "localhost" ||
    h.endsWith(".localhost") ||
    h.endsWith(".local") ||
    h.endsWith(".internal") ||
    h === "metadata.google.internal" ||
    h === "169.254.169.254" ||
    h === "127.0.0.1" ||
    h === "::1" ||
    h.startsWith("10.") ||
    h.startsWith("192.168.") ||
    /^172\.(1[6-9]|2\d|3[0-1])\./.test(h) ||
    /^100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\./.test(h)
  ) {
    return `Destination '${hostname}' is blocked by GhostScan URL safety policy`;
  }
  return null;
}

function classifyHtmlPortal(
  urlStr: string,
  html: string,
  officialDomain?: string | null,
): PortalAssessment {
  let parsed: URL;
  try {
    parsed = new URL(urlStr);
  } catch {
    return {
      submitted_url: urlStr,
      final_url: urlStr,
      domain: "",
      official_domain: officialDomain ?? null,
      uses_https: false,
      initial_https: false,
      https_downgrade: false,
      status_code: null,
      page_title: null,
      redirect_chain: [],
      domain_verification_status: "insufficient_evidence",
      domain_verification_label: VERIFICATION_LABELS.insufficient_evidence,
      risk_level: "UNKNOWN",
      verification_status: "insufficient_evidence",
      verification_label: VERIFICATION_LABELS.insufficient_evidence,
      confidence: "LOW",
      summary: "Invalid portal URL syntax.",
      disclaimer:
        "Portal indicators highlight observable technical and form anomalies and do not prove malicious intent.",
      visible_field_categories: [],
      sensitive_field_categories: [],
      forms: [],
      findings: [],
      missing_evidence: ["A valid HTTP or HTTPS URL is required."],
      recommended_actions: ["Provide a complete http:// or https:// captive portal URL."],
      analysis_mode: "blocked",
      blocked_reason: "Invalid URL",
      truncated: false,
    };
  }

  const scheme = parsed.protocol.replace(":", "").toLowerCase();
  const domain = parsed.hostname.toLowerCase();
  const blocked =
    scheme !== "http" && scheme !== "https"
      ? `Unsupported scheme '${scheme}'`
      : isBlockedTargetHost(domain);

  if (blocked) {
    return {
      submitted_url: urlStr,
      final_url: urlStr,
      domain,
      official_domain: officialDomain ?? null,
      uses_https: scheme === "https",
      initial_https: scheme === "https",
      https_downgrade: false,
      status_code: null,
      page_title: null,
      redirect_chain: [],
      domain_verification_status: "insufficient_evidence",
      domain_verification_label: VERIFICATION_LABELS.insufficient_evidence,
      risk_level: "UNKNOWN",
      verification_status: "insufficient_evidence",
      verification_label: VERIFICATION_LABELS.insufficient_evidence,
      confidence: "LOW",
      summary: `URL inspection blocked by safety policy: ${blocked}`,
      disclaimer:
        "Portal indicators highlight observable technical and form anomalies and do not prove malicious intent.",
      visible_field_categories: [],
      sensitive_field_categories: [],
      forms: [],
      findings: [
        {
          code: "URL_BLOCKED_BY_SAFETY_POLICY",
          severity: "INFO",
          title: "Target URL blocked by safety policy",
          description: blocked,
          evidence: { submitted_url: urlStr },
          explanation: "GhostScan blocks non-HTTP(S), loopback, private, and cloud metadata destinations.",
          suggested_action: "Select a controlled offline fixture or paste static HTML for inspection.",
        },
      ],
      missing_evidence: ["Target URL was blocked by safety policy."],
      recommended_actions: ["Use an authorized public portal URL or offline HTML fixture."],
      analysis_mode: "blocked",
      blocked_reason: blocked,
      truncated: false,
    };
  }

  const findings: AssessmentFinding[] = [];
  const missingEvidence: string[] = [];
  const recommendedActions: string[] = [];

  const normOfficial = officialDomain?.trim().toLowerCase() || null;
  let domainStatus: VerificationStatus = "unverified";
  let domainVerified = false;

  if (normOfficial) {
    if (domain === normOfficial || domain.endsWith(`.${normOfficial}`)) {
      domainStatus = "verified_against_reference";
      domainVerified = true;
      findings.push({
        code: "PORTAL_DOMAIN_VERIFIED",
        severity: "INFO",
        title: "Portal domain matches configured official domain",
        description: `Domain '${domain}' matches configured reference '${normOfficial}'.`,
        evidence: { domain, official_domain: normOfficial },
        explanation: "Hostname matches the configured official reference domain.",
        suggested_action: "Still verify HTTPS and avoid unnecessary personal data.",
      });
    } else {
      domainStatus = "warning_indicators_detected";
      findings.push({
        code: "PORTAL_DOMAIN_MISMATCH",
        severity: "HIGH",
        title: "Portal domain does not match configured official domain",
        description: `Portal host '${domain}' differs from official domain '${normOfficial}'.`,
        evidence: { domain, official_domain: normOfficial },
        explanation: "The portal host does not match the configured reference domain.",
        suggested_action: `Do not enter credentials unless '${domain}' is officially confirmed.`,
      });
      recommendedActions.push(`Verify why the portal is hosted on '${domain}' instead of '${normOfficial}'.`);
    }
  } else {
    missingEvidence.push("No official provider domain was supplied; domain ownership is unverified.");
  }

  const doc = new DOMParser().parseFromString(html || "<html></html>", "text/html");
  const pageTitle = doc.querySelector("title")?.textContent?.trim() || null;

  const forms: PortalFormSummary[] = [];
  const visibleCategories: string[] = [];
  const sensitiveCategories: string[] = [];

  doc.querySelectorAll("form").forEach((formEl) => {
    const rawAction = formEl.getAttribute("action");
    const method = (formEl.getAttribute("method") || "GET").toUpperCase();
    const resolvedAction = rawAction ? new URL(rawAction, urlStr).toString() : urlStr;
    const actionUrl = new URL(resolvedAction);
    const submitsHttp = actionUrl.protocol === "http:";
    const crossDomain =
      actionUrl.hostname.toLowerCase() !== domain &&
      !(normOfficial && actionUrl.hostname.toLowerCase().endsWith(normOfficial));

    let hiddenCount = 0;
    const visibleFields: FormFieldSummary[] = [];

    formEl.querySelectorAll("input, select, textarea").forEach((ctrl) => {
      const inputType = (ctrl.getAttribute("type") || "text").toLowerCase();
      if (["hidden", "submit", "button", "reset"].includes(inputType)) {
        if (inputType === "hidden") hiddenCount += 1;
        return;
      }
      const name = ctrl.getAttribute("name");
      const id = ctrl.getAttribute("id");
      const label = id
        ? doc.querySelector(`label[for="${CSS.escape(id)}"]`)?.textContent?.trim() ?? null
        : null;
      const combined = `${name ?? ""} ${label ?? ""} ${ctrl.getAttribute("autocomplete") ?? ""}`.toLowerCase();

      let category = "text_input";
      let sensitive = false;
      if (/(card|cvv|cvc|cc-number|cc-csc)/.test(combined)) {
        category = "payment_card";
        sensitive = true;
      } else if (/(aadhaar|passport|ssn|national)/.test(combined)) {
        category = "government_id";
        sensitive = true;
      } else if (/(otp|one-time|sms code)/.test(combined)) {
        category = "otp_code";
        sensitive = true;
      } else if (inputType === "password" || /password/.test(combined)) {
        category = "password";
        sensitive = true;
      } else if (inputType === "checkbox" && /(terms|agree|accept|policy)/.test(combined)) {
        category = "terms_checkbox";
      } else if (/(voucher|access code)/.test(combined)) {
        category = "access_code_or_voucher";
      } else if (inputType === "tel" || /(mobile|phone)/.test(combined)) {
        category = "phone";
      }

      if (!visibleCategories.includes(category)) visibleCategories.push(category);
      if (sensitive && !sensitiveCategories.includes(category)) sensitiveCategories.push(category);

      visibleFields.push({ category, input_type: inputType, name, label, sensitive });
    });

    forms.push({
      action: rawAction,
      resolved_action_url: resolvedAction,
      method,
      submits_over_http: submitsHttp,
      cross_domain_action: crossDomain,
      hidden_field_count: hiddenCount,
      visible_fields: visibleFields,
    });
  });

  const usesHttps = scheme === "https";
  if (!usesHttps) {
    findings.push({
      code: "HTTP_UNENCRYPTED",
      severity: sensitiveCategories.length > 0 ? "HIGH" : "MEDIUM",
      title: "Portal uses unencrypted HTTP",
      description: `Portal URL '${urlStr}' does not use HTTPS.`,
      evidence: { final_url: urlStr, sensitive_fields: sensitiveCategories },
      explanation: "Plaintext HTTP provides no transport encryption.",
      suggested_action: "Do not submit passwords, OTPs, or personal data over HTTP.",
    });
    recommendedActions.push("Avoid entering sensitive fields on unencrypted HTTP pages.");
  }
  if (sensitiveCategories.includes("payment_card")) {
    findings.push({
      code: "PAYMENT_INFO_REQUESTED",
      severity: "HIGH",
      title: "Portal requests payment card details",
      description: "Visible form fields ask for payment card or CVV numbers.",
      evidence: { categories: sensitiveCategories },
      explanation: "Free public Wi-Fi portals should not demand card numbers.",
      suggested_action: "Do not enter payment card details.",
    });
  }
  if (sensitiveCategories.includes("government_id")) {
    findings.push({
      code: "GOVERNMENT_ID_REQUESTED",
      severity: "HIGH",
      title: "Portal requests government or national ID numbers",
      description: "Visible form fields ask for government ID / passport / Aadhaar.",
      evidence: { categories: sensitiveCategories },
      explanation: "Sharing national ID numbers on unverified portals creates identity exposure risk.",
      suggested_action: "Refrain from submitting government ID numbers.",
    });
  }
  if (sensitiveCategories.includes("password")) {
    findings.push({
      code: "PASSWORD_REQUESTED",
      severity: domainVerified && usesHttps ? "MEDIUM" : "HIGH",
      title: "Portal requests an account password",
      description: "A visible password field was detected in the portal form.",
      evidence: { domain, uses_https: usesHttps },
      explanation: "Password prompts require strict HTTPS and domain verification.",
      suggested_action: "Confirm domain authenticity before entering any password.",
    });
  }
  if (sensitiveCategories.includes("otp_code")) {
    findings.push({
      code: "OTP_REQUESTED",
      severity: domainVerified && usesHttps ? "MEDIUM" : "HIGH",
      title: "Portal requests a one-time passcode (OTP)",
      description: "Visible form fields ask for an SMS or multi-factor OTP code.",
      evidence: { domain, uses_https: usesHttps },
      explanation: "Unexpected OTP prompts on captive portals can indicate OTP relay phishing.",
      suggested_action: "Do not enter SMS OTP codes unless the portal is verified.",
    });
  }
  if (forms.some((f) => f.submits_over_http)) {
    findings.push({
      code: "INSECURE_FORM_ACTION",
      severity: "HIGH",
      title: "Form submits data over unencrypted HTTP",
      description: "Form action points to an unencrypted HTTP endpoint.",
      evidence: { action: forms.find((f) => f.submits_over_http)?.resolved_action_url },
      explanation: "Form submissions over HTTP expose entered fields on the wire.",
      suggested_action: "Do not submit this form.",
    });
  }
  if (forms.some((f) => f.cross_domain_action)) {
    findings.push({
      code: "CROSS_DOMAIN_FORM_ACTION",
      severity: "MEDIUM",
      title: "Form submits to a different domain",
      description: "Form submits data to an external third-party domain.",
      evidence: { action: forms.find((f) => f.cross_domain_action)?.resolved_action_url },
      explanation: "Cross-domain form posts require confirming external controller ownership.",
      suggested_action: "Verify the destination domain before submitting.",
    });
  }

  missingEvidence.push(
    "Static Vercel demo inspection parses offline HTML/fixtures only and does not fetch external live URLs from browser origins.",
  );

  const warnings = findings.filter((f) => f.severity === "MEDIUM" || f.severity === "HIGH");
  const highs = findings.filter((f) => f.severity === "HIGH");

  let riskLevel: RiskLevel = "LOW";
  let verificationStatus: VerificationStatus = domainStatus;
  let confidence: "LOW" | "MEDIUM" | "HIGH" = domainVerified ? "HIGH" : "LOW";
  let summary = "";

  if (highs.length > 0 || warnings.length >= 2) {
    riskLevel = "HIGH";
    verificationStatus = "warning_indicators_detected";
    confidence = "HIGH";
    summary = `${warnings.length} captive portal warning indicators require attention before trusting this page.`;
  } else if (warnings.length === 1) {
    riskLevel = "MEDIUM";
    verificationStatus = "warning_indicators_detected";
    confidence = "MEDIUM";
    summary = `One captive portal warning indicator requires verification: ${warnings[0].title}.`;
  } else {
    summary = domainVerified
      ? `Portal domain matches '${normOfficial}' over HTTPS with no sensitive credential prompts observed.`
      : "No sensitive credential prompts were detected, though the portal domain is unverified.";
  }

  return {
    submitted_url: urlStr,
    final_url: urlStr,
    domain,
    official_domain: normOfficial,
    uses_https: usesHttps,
    initial_https: usesHttps,
    https_downgrade: false,
    status_code: 200,
    page_title: pageTitle,
    redirect_chain: [],
    domain_verification_status: domainStatus,
    domain_verification_label: VERIFICATION_LABELS[domainStatus],
    risk_level: riskLevel,
    verification_status: verificationStatus,
    verification_label: VERIFICATION_LABELS[verificationStatus],
    confidence,
    summary,
    disclaimer:
      "Portal indicators highlight observable technical and form anomalies and do not prove malicious intent.",
    visible_field_categories: visibleCategories,
    sensitive_field_categories: sensitiveCategories,
    forms,
    findings,
    missing_evidence: missingEvidence,
    recommended_actions: Array.from(new Set(recommendedActions)),
    analysis_mode: "offline_html",
    blocked_reason: null,
    truncated: false,
  };
}

export const standaloneDemo = {
  getHealth: (): HealthResponse => ({
    status: "ok",
    deployment_mode: "cloud",
    hardware_available: false,
    mode: currentMode,
    operating_mode: currentOperatingMode,
    mode_status: buildStandaloneModeStatus(),
    active_demo_scenario: activeScenario,
    devices: DISCONNECTED_DEVICES,
    latest_scan_at: currentSnapshot?.completed_at ?? null,
    trusted_profile_count:
      currentMode === "demo" ? demoProfiles.length : loadStoredProfiles().length,
    assessment_count: assessmentHistory.length,
    scan_history_count: scanHistory.length,
    recent_parse_errors: [],
  }),

  getModeStatus: (): ModeStatusSnapshot => buildStandaloneModeStatus(),

  switchMode: (mode: OperatingMode, clearObservations = true): ModeStatusSnapshot => {
    currentOperatingMode = mode;
    if (clearObservations && currentMode === "live") {
      currentSnapshot = null;
      currentAnalysis = null;
    }
    return buildStandaloneModeStatus();
  },

  getLatestObservations: (): LatestObservationsResponse => {
    const status = buildStandaloneModeStatus();
    const wifiObs = (currentSnapshot?.networks ?? []).map((n, idx) => ({
      observation_id: `wifi:${currentMode}:${n.scan_id}:${n.bssid}:${idx}`,
      timestamp: n.observed_at,
      source_mode: (currentMode === "demo" ? "demo" : currentOperatingMode) as
        | "laptop_only"
        | "microcontroller"
        | "demo",
      source_device: currentMode === "demo" ? "demo_simulator" : currentOperatingMode,
      observation_type: "wifi" as const,
      ssid_or_name: n.hidden ? "<Hidden SSID>" : n.ssid,
      bssid_or_address: n.bssid,
      rssi: n.rssi,
      channel: n.channel,
      security_type: n.auth,
      service_uuids: null,
      manufacturer_data: null,
    }));
    return {
      mode: currentMode,
      operating_mode: currentOperatingMode,
      active_source: status.active_source,
      wifi: wifiObs,
      ble: [],
      wifi_count: wifiObs.length,
      ble_count: 0,
    };
  },

  getLatestBle: (): BleLatestResponse => {
    const status = buildStandaloneModeStatus();
    return {
      operating_mode: currentOperatingMode,
      device: DISCONNECTED_DEVICES.esp32_c6_ble,
      laptop_ble: status.laptop_ble,
      summary: null,
      observations: [],
    };
  },

  getLatestWifi: (): WifiLatestResponse => ({
    mode: currentMode,
    active_demo_scenario: activeScenario,
    snapshot: currentSnapshot,
    analysis: currentAnalysis,
  }),

  listDemoScenarios: (): DemoScenarioInfo[] => DEMO_SCENARIOS,

  listPortalFixtures: (): SafeFixtureInfo[] => FIXTURE_LIST,

  listTrustedProfiles: (): TrustedProfile[] => loadStoredProfiles(),

  createTrustedProfile: (payload: TrustedProfileCreate): TrustedProfile => {
    const items = loadStoredProfiles();
    const now = new Date().toISOString();
    const nextId = items.reduce((max, item) => Math.max(max, item.id), 0) + 1;
    const created: TrustedProfile = {
      ...payload,
      expected_bssids: payload.expected_bssids.map((b) => b.trim().toUpperCase()),
      expected_auth_modes: payload.expected_auth_modes.map((m) => m.trim().toUpperCase()),
      id: nextId,
      created_at: now,
      updated_at: now,
    };
    saveStoredProfiles([...items, created]);
    return created;
  },

  updateTrustedProfile: (id: number, payload: TrustedProfileCreate): TrustedProfile => {
    const items = loadStoredProfiles();
    const now = new Date().toISOString();
    const updatedList = items.map((item) =>
      item.id === id
        ? {
            ...item,
            ...payload,
            expected_bssids: payload.expected_bssids.map((b) => b.trim().toUpperCase()),
            expected_auth_modes: payload.expected_auth_modes.map((m) => m.trim().toUpperCase()),
            updated_at: now,
          }
        : item,
    );
    saveStoredProfiles(updatedList);
    const found = updatedList.find((i) => i.id === id);
    if (!found) throw new Error("Trusted profile not found");
    return found;
  },

  deleteTrustedProfile: (id: number): { deleted: boolean } => {
    const items = loadStoredProfiles();
    saveStoredProfiles(items.filter((i) => i.id !== id));
    return { deleted: true };
  },

  enableDemoMode: (scenarioId: DemoScenarioInfo["id"]) => {
    const now = new Date().toISOString();
    const meta = DEMO_SCENARIOS.find((s) => s.id === scenarioId) ?? DEMO_SCENARIOS[1];
    const campusProfile: TrustedProfile = {
      id: 9001,
      name: "University Main Wi-Fi",
      ssid: "Campus_WiFi",
      expected_bssids: ["AA:BB:CC:DD:EE:01"],
      expected_auth_modes: ["WPA2_ENTERPRISE"],
      official_portal_domain: "wifi.campus.edu",
      notes: "Controlled Demo Reference Profile",
      created_at: now,
      updated_at: now,
    };
    const airportProfile: TrustedProfile = {
      id: 9002,
      name: "Airport Guest Network",
      ssid: "Airport_Guest",
      expected_bssids: ["AA:BB:CC:DD:EE:20"],
      expected_auth_modes: ["OPEN", "OWE"],
      official_portal_domain: "airport-guest.example",
      notes: "Controlled Demo Airport Profile",
      created_at: now,
      updated_at: now,
    };

    let networks: WifiObservation[];
    if (scenarioId === "trusted") {
      demoProfiles = [campusProfile];
      networks = [
        { ssid: "Campus_WiFi", bssid: "AA:BB:CC:DD:EE:01", rssi: -52, channel: 6, auth: "WPA2_ENTERPRISE", hidden: false, observed_at: now, scan_id: 1 },
        { ssid: "Library_Guest_5G", bssid: "10:20:30:40:50:01", rssi: -64, channel: 11, auth: "WPA2_PSK", hidden: false, observed_at: now, scan_id: 1 },
        { ssid: "Faculty_Lab_WPA3", bssid: "10:20:30:40:50:02", rssi: -71, channel: 1, auth: "WPA3_PSK", hidden: false, observed_at: now, scan_id: 1 },
      ];
    } else if (scenarioId === "lookalike_wifi") {
      demoProfiles = [campusProfile];
      networks = [
        { ssid: "Campus_WiFi_Free", bssid: "DE:AD:BE:EF:10:01", rssi: -44, channel: 6, auth: "OPEN", hidden: false, observed_at: now, scan_id: 2 },
        { ssid: "Campus_WiFi", bssid: "DE:AD:BE:EF:10:02", rssi: -48, channel: 1, auth: "OPEN", hidden: false, observed_at: now, scan_id: 2 },
        { ssid: "Campus_WiFi", bssid: "AA:BB:CC:DD:EE:01", rssi: -61, channel: 6, auth: "WPA2_ENTERPRISE", hidden: false, observed_at: now, scan_id: 2 },
        { ssid: "Campus_W1Fi", bssid: "DE:AD:BE:EF:10:03", rssi: -66, channel: 11, auth: "WPA2_PSK", hidden: false, observed_at: now, scan_id: 2 },
      ];
    } else {
      demoProfiles = [campusProfile, airportProfile];
      networks = [
        { ssid: "Campus_Guest_Open", bssid: "DE:AD:BE:EF:20:01", rssi: -50, channel: 6, auth: "OPEN", hidden: false, observed_at: now, scan_id: 3 },
        { ssid: "Airport_HighSpeed_Free", bssid: "DE:AD:BE:EF:20:02", rssi: -55, channel: 11, auth: "OPEN", hidden: false, observed_at: now, scan_id: 3 },
      ];
    }

    currentMode = "demo";
    activeScenario = scenarioId;
    currentSnapshot = {
      scan_id: networks[0].scan_id,
      started_at: now,
      completed_at: now,
      duration_ms: 1850,
      ap_count: networks.length,
      networks,
      source: "demo",
    };
    currentAnalysis = analyzeSnapshot(currentSnapshot, demoProfiles);
    scanHistory = [currentSnapshot, ...scanHistory].slice(0, 50);

    const portalAssessment = classifyHtmlPortal(
      meta.default_portal_url,
      FIXTURE_HTML[meta.default_fixture_name] ?? "",
      meta.default_official_domain,
    );

    return {
      mode: "demo" as const,
      scenario: meta,
      snapshot: currentSnapshot,
      analysis: currentAnalysis,
      portal_assessment: portalAssessment,
    };
  },

  disableDemoMode: () => {
    currentMode = "live";
    activeScenario = null;
    demoProfiles = [];
    currentSnapshot = null;
    currentAnalysis = null;
    return {
      mode: "live" as const,
      active_demo_scenario: null,
      snapshot: null,
      analysis: null,
    };
  },

  analyzePortal: (payload: {
    url: string;
    official_domain?: string | null;
    html?: string | null;
    fixture_name?: string | null;
  }): PortalAssessment => {
    const html = payload.fixture_name
      ? FIXTURE_HTML[payload.fixture_name] ?? ""
      : payload.html ?? "";
    if (!html.trim()) {
      return classifyHtmlPortal(payload.url, "", payload.official_domain);
    }
    return classifyHtmlPortal(payload.url, html, payload.official_domain);
  },

  runAssessment: (payload: {
    bssid?: string | null;
    ssid?: string | null;
    portal_url?: string | null;
    official_domain?: string | null;
    html?: string | null;
    fixture_name?: string | null;
    save_to_history?: boolean;
  }): { record: AssessmentRecord | null; report: CombinedAssessmentReport } => {
    const profiles = currentMode === "demo" ? demoProfiles : loadStoredProfiles();
    let netAssessment: WifiNetworkAssessment | null = null;
    const obs = currentSnapshot?.networks.find(
      (n) =>
        (payload.bssid && n.bssid === payload.bssid.toUpperCase()) ||
        (payload.ssid && n.ssid === payload.ssid),
    );
    if (obs && currentSnapshot) {
      netAssessment = analyzeObservation(obs, profiles, currentSnapshot.networks);
    }

    const portalAssessment = payload.portal_url
      ? standaloneDemo.analyzePortal({
          url: payload.portal_url,
          official_domain: payload.official_domain,
          html: payload.html,
          fixture_name: payload.fixture_name,
        })
      : null;

    const levels = [netAssessment?.risk_level, portalAssessment?.risk_level].filter(
      (v): v is RiskLevel => Boolean(v),
    );
    let overallRisk: RiskLevel = "UNKNOWN";
    let verificationLabel = VERIFICATION_LABELS.insufficient_evidence;
    if (levels.includes("HIGH")) {
      overallRisk = "HIGH";
      verificationLabel = VERIFICATION_LABELS.warning_indicators_detected;
    } else if (levels.includes("MEDIUM")) {
      overallRisk = "MEDIUM";
      verificationLabel = VERIFICATION_LABELS.warning_indicators_detected;
    } else if (levels.includes("LOW")) {
      overallRisk = "LOW";
      verificationLabel =
        netAssessment?.verification_status === "verified_against_reference" ||
        portalAssessment?.verification_status === "verified_against_reference"
          ? VERIFICATION_LABELS.verified_against_reference
          : VERIFICATION_LABELS.unverified;
    }

    const triggering = [
      ...(netAssessment?.findings ?? [])
        .filter((f) => f.severity === "MEDIUM" || f.severity === "HIGH")
        .map((f) => ({
          source: "network" as const,
          code: f.code,
          severity: f.severity,
          title: f.title,
          description: f.description,
        })),
      ...(portalAssessment?.findings ?? [])
        .filter((f) => f.severity === "MEDIUM" || f.severity === "HIGH")
        .map((f) => ({
          source: "portal" as const,
          code: f.code,
          severity: f.severity,
          title: f.title,
          description: f.description,
        })),
    ];

    const report: CombinedAssessmentReport = {
      generated_at: new Date().toISOString(),
      network_assessment: netAssessment,
      portal_assessment: portalAssessment,
      overall_assessment: {
        risk_level: overallRisk,
        verification_label: verificationLabel,
        confidence: overallRisk === "HIGH" ? "HIGH" : overallRisk === "MEDIUM" ? "MEDIUM" : "LOW",
        summary:
          triggering.length > 0
            ? `${triggering.length} warning indicator(s) require attention.`
            : overallRisk === "UNKNOWN"
              ? "Insufficient evidence to classify overall risk."
              : "No selected warning indicators were identified.",
        triggering_evidence: triggering,
        missing_evidence: [
          ...(netAssessment?.missing_evidence ?? []),
          ...(portalAssessment?.missing_evidence ?? []),
        ],
        recommended_actions: Array.from(
          new Set([
            ...(netAssessment?.recommended_actions ?? []),
            ...(portalAssessment?.recommended_actions ?? []),
          ]),
        ),
        disclaimer:
          "Risk indicators highlight observable anomalies or missing verification and do not prove a malicious attack.",
      },
    };

    const record: AssessmentRecord | null =
      payload.save_to_history === false
        ? null
        : {
            id: nextAssessmentId++,
            created_at: report.generated_at,
            target_ssid: obs?.ssid ?? payload.ssid ?? null,
            target_bssid: obs?.bssid ?? payload.bssid ?? null,
            portal_url: portalAssessment?.final_url ?? payload.portal_url ?? null,
            overall_risk: overallRisk,
            summary: report.overall_assessment.summary,
            report,
          };

    if (record) {
      assessmentHistory = [record, ...assessmentHistory].slice(0, 50);
    }
    return { record, report };
  },

  listScanHistory: (): WifiScanSnapshot[] => scanHistory,
  listAssessmentHistory: (): AssessmentRecord[] => assessmentHistory,
};
