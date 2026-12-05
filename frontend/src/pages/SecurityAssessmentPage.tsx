import React, { useEffect, useState } from "react";
import { Info, ShieldAlert } from "lucide-react";
import type {
  CombinedAssessmentReport,
  SafeFixtureInfo,
  WifiNetworkAssessment,
  WifiScanSnapshot,
} from "../types/ghostscan";
import { api } from "../api/client";
import { FindingCard } from "../components/FindingCard";
import { RiskBadge } from "../components/RiskBadge";

interface SecurityAssessmentPageProps {
  snapshot: WifiScanSnapshot | null;
  preselectedNetwork: WifiNetworkAssessment | null;
  fixtures: SafeFixtureInfo[];
  latestReport: CombinedAssessmentReport | null;
  onReportGenerated: (report: CombinedAssessmentReport) => void;
}

export const SecurityAssessmentPage: React.FC<SecurityAssessmentPageProps> = ({
  snapshot,
  preselectedNetwork,
  fixtures,
  latestReport,
  onReportGenerated,
}) => {
  const [selectedBssid, setSelectedBssid] = useState(
    preselectedNetwork?.observation.bssid ?? "",
  );
  const [portalUrl, setPortalUrl] = useState("");
  const [officialDomain, setOfficialDomain] = useState("");
  const [fixtureName, setFixtureName] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (preselectedNetwork) {
      setSelectedBssid(preselectedNetwork.observation.bssid);
    }
  }, [preselectedNetwork]);

  const handleRun = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const res = await api.runAssessment({
        bssid: selectedBssid || null,
        portal_url: portalUrl.trim() || null,
        official_domain: officialDomain.trim() || null,
        fixture_name: fixtureName || null,
        save_to_history: true,
      });
      onReportGenerated(res.report);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to run assessment");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-4">
      {/* Configuration Bar */}
      <form onSubmit={handleRun} className="gs-panel p-4 space-y-3">
        <div className="flex items-center gap-2">
          <ShieldAlert className="w-4 h-4 text-[#3985FF]" />
          <h2 className="text-xs font-semibold uppercase tracking-wider text-[#93A4B8]">
            Evidence-Based Security Assessment Builder
          </h2>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
          <div>
            <label className="block text-[11px] font-medium text-[#93A4B8] mb-1">
              Observed Wi-Fi Network
            </label>
            <select
              value={selectedBssid}
              onChange={(e) => setSelectedBssid(e.target.value)}
              className="gs-input font-mono text-xs"
            >
              <option value="">None (Portal Only)</option>
              {(snapshot?.networks ?? []).map((n) => (
                <option key={n.bssid} value={n.bssid}>
                  {(n.hidden ? "<Hidden>" : n.ssid) + ` (${n.bssid})`}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-[11px] font-medium text-[#93A4B8] mb-1">
              Portal URL (Optional)
            </label>
            <input
              type="text"
              value={portalUrl}
              onChange={(e) => setPortalUrl(e.target.value)}
              placeholder="https://portal.example/login"
              className="gs-input font-mono text-xs"
            />
          </div>

          <div>
            <label className="block text-[11px] font-medium text-[#93A4B8] mb-1">
              Official Domain (Optional)
            </label>
            <input
              type="text"
              value={officialDomain}
              onChange={(e) => setOfficialDomain(e.target.value)}
              placeholder="wifi.campus.edu"
              className="gs-input font-mono text-xs"
            />
          </div>

          <div>
            <label className="block text-[11px] font-medium text-[#93A4B8] mb-1">
              Offline Fixture (Optional)
            </label>
            <select
              value={fixtureName}
              onChange={(e) => {
                const name = e.target.value;
                setFixtureName(name);
                const match = fixtures.find((f) => f.name === name);
                if (match) {
                  setPortalUrl(match.suggested_url);
                  setOfficialDomain(match.official_domain);
                }
              }}
              className="gs-input font-mono text-xs"
            >
              <option value="">Live URL Fetch</option>
              {fixtures.map((f) => (
                <option key={f.name} value={f.name}>
                  {f.name}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 text-[11px] text-[#93A4B8]">
            <Info className="w-3.5 h-3.5 text-[#3985FF]" />
            <span>
              Risk indicators highlight observable anomalies or missing evidence and do not prove an
              attack.
            </span>
          </div>
          <button type="submit" className="gs-btn-primary" disabled={loading}>
            <span>{loading ? "Evaluating..." : "Generate Assessment Report"}</span>
          </button>
        </div>

        {error && (
          <div className="text-xs text-[#EF4444] bg-[#EF4444]/10 border border-[#EF4444]/30 rounded px-3 py-2">
            {error}
          </div>
        )}
      </form>

      {/* Risk Level Reference Strip */}
      <div className="gs-surface px-4 py-2.5 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2 text-[11px]">
        <div>
          <span className="font-mono font-semibold text-[#22C55E]">LOW:</span>{" "}
          <span className="text-[#93A4B8]">No selected warning indicators were identified.</span>
        </div>
        <div>
          <span className="font-mono font-semibold text-[#F59E0B]">MEDIUM:</span>{" "}
          <span className="text-[#93A4B8]">One or more warning indicators require verification.</span>
        </div>
        <div>
          <span className="font-mono font-semibold text-[#EF4444]">HIGH:</span>{" "}
          <span className="text-[#93A4B8]">Multiple significant warning indicators require attention.</span>
        </div>
        <div>
          <span className="font-mono font-semibold text-[#93A4B8]">UNKNOWN:</span>{" "}
          <span className="text-[#93A4B8]">Insufficient evidence to make an assessment.</span>
        </div>
      </div>

      {/* Three-Section Assessment Report */}
      {latestReport && (
        <div className="space-y-4">
          {/* SECTION 1: NETWORK ASSESSMENT */}
          <section className="gs-panel p-4 space-y-3">
            <div className="flex items-center justify-between border-b border-[#263344] pb-2">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E8EEF5]">
                NETWORK ASSESSMENT
              </h3>
              {latestReport.network_assessment ? (
                <RiskBadge level={latestReport.network_assessment.risk_level} />
              ) : (
                <RiskBadge level="UNKNOWN" />
              )}
            </div>

            {!latestReport.network_assessment ? (
              <p className="text-xs text-[#93A4B8]">
                No wireless access point was included in this assessment.
              </p>
            ) : (
              <div className="space-y-2.5">
                <div className="gs-surface p-3 text-xs space-y-1">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-semibold text-[#E8EEF5]">
                      {latestReport.network_assessment.observation.hidden
                        ? "<Hidden SSID>"
                        : latestReport.network_assessment.observation.ssid}{" "}
                      <span className="font-mono text-[#93A4B8]">
                        ({latestReport.network_assessment.observation.bssid})
                      </span>
                    </span>
                    <span className="font-mono text-[#93A4B8]">
                      {latestReport.network_assessment.verification_label}
                    </span>
                  </div>
                  <p className="text-[#93A4B8]">{latestReport.network_assessment.summary}</p>
                </div>

                {latestReport.network_assessment.findings.map((f, idx) => (
                  <FindingCard key={`net-${f.code}-${idx}`} finding={f} />
                ))}
              </div>
            )}
          </section>

          {/* SECTION 2: PORTAL ASSESSMENT */}
          <section className="gs-panel p-4 space-y-3">
            <div className="flex items-center justify-between border-b border-[#263344] pb-2">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E8EEF5]">
                PORTAL ASSESSMENT
              </h3>
              {latestReport.portal_assessment ? (
                <RiskBadge level={latestReport.portal_assessment.risk_level} />
              ) : (
                <RiskBadge level="UNKNOWN" />
              )}
            </div>

            {!latestReport.portal_assessment ? (
              <p className="text-xs text-[#93A4B8]">
                No captive portal URL or offline HTML fixture was included in this assessment.
              </p>
            ) : (
              <div className="space-y-2.5">
                <div className="gs-surface p-3 text-xs space-y-1">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono text-[#E8EEF5] truncate">
                      {latestReport.portal_assessment.final_url}
                    </span>
                    <span className="font-mono text-[#93A4B8]">
                      {latestReport.portal_assessment.verification_label}
                    </span>
                  </div>
                  <p className="text-[#93A4B8]">{latestReport.portal_assessment.summary}</p>
                </div>

                {latestReport.portal_assessment.findings.map((f, idx) => (
                  <FindingCard key={`portal-${f.code}-${idx}`} finding={f} />
                ))}
              </div>
            )}
          </section>

          {/* SECTION 3: OVERALL ASSESSMENT */}
          <section className="gs-panel p-4 space-y-3 border-l-4 border-l-[#3985FF]">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#263344] pb-2">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E8EEF5]">
                OVERALL ASSESSMENT
              </h3>
              <div className="flex items-center gap-2">
                <span className="text-[11px] font-mono text-[#93A4B8]">
                  Confidence: {latestReport.overall_assessment.confidence}
                </span>
                <RiskBadge level={latestReport.overall_assessment.risk_level} />
              </div>
            </div>

            <div className="text-sm font-semibold text-[#E8EEF5]">
              {latestReport.overall_assessment.verification_label}
            </div>
            <p className="text-xs text-[#E8EEF5]/90">{latestReport.overall_assessment.summary}</p>

            {latestReport.overall_assessment.recommended_actions.length > 0 && (
              <div className="gs-surface p-3 space-y-1">
                <div className="text-[11px] font-semibold uppercase tracking-wider text-[#3985FF]">
                  Recommended User Actions
                </div>
                <ul className="list-disc list-inside text-xs text-[#E8EEF5]/90 space-y-0.5">
                  {latestReport.overall_assessment.recommended_actions.map((act, idx) => (
                    <li key={idx}>{act}</li>
                  ))}
                </ul>
              </div>
            )}

            {latestReport.overall_assessment.missing_evidence.length > 0 && (
              <div className="gs-surface p-3 space-y-1">
                <div className="text-[11px] font-semibold uppercase tracking-wider text-[#93A4B8]">
                  Missing Evidence / Uncertainty Notes
                </div>
                <ul className="list-disc list-inside text-xs text-[#93A4B8] space-y-0.5">
                  {latestReport.overall_assessment.missing_evidence.map((m, idx) => (
                    <li key={idx}>{m}</li>
                  ))}
                </ul>
              </div>
            )}

            <div className="text-[11px] font-mono text-[#93A4B8]">
              {latestReport.overall_assessment.disclaimer}
            </div>
          </section>
        </div>
      )}
    </div>
  );
};
