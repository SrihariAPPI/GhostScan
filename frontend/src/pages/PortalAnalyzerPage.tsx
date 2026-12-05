import React, { useState } from "react";
import { FileCode, Globe, Lock, LockOpen, ShieldAlert } from "lucide-react";
import type {
  PortalAssessment,
  SafeFixtureInfo,
  TrustedProfile,
} from "../types/ghostscan";
import { api } from "../api/client";
import { FindingCard } from "../components/FindingCard";
import { RiskBadge } from "../components/RiskBadge";

interface PortalAnalyzerPageProps {
  profiles: TrustedProfile[];
  fixtures: SafeFixtureInfo[];
  latestPortal: PortalAssessment | null;
  onPortalAssessed: (assessment: PortalAssessment) => void;
}

export const PortalAnalyzerPage: React.FC<PortalAnalyzerPageProps> = ({
  profiles,
  fixtures,
  latestPortal,
  onPortalAssessed,
}) => {
  const [url, setUrl] = useState(latestPortal?.submitted_url ?? "");
  const [officialDomain, setOfficialDomain] = useState(latestPortal?.official_domain ?? "");
  const [useOfflineMode, setUseOfflineMode] = useState(false);
  const [selectedFixture, setSelectedFixture] = useState("");
  const [customHtml, setCustomHtml] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const profileDomains = Array.from(
    new Set(
      profiles
        .map((p) => p.official_portal_domain)
        .filter((d): d is string => Boolean(d && d.trim())),
    ),
  );

  const handleAnalyze = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!url.trim()) {
      setError("Enter a captive portal URL to inspect.");
      return;
    }
    setError(null);
    setLoading(true);
    try {
      const result = await api.analyzePortal({
        url: url.trim(),
        official_domain: officialDomain.trim() || null,
        html: useOfflineMode && !selectedFixture ? customHtml : null,
        fixture_name: useOfflineMode && selectedFixture ? selectedFixture : null,
      });
      onPortalAssessed(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Portal analysis failed");
    } finally {
      setLoading(false);
    }
  };

  const applyFixture = (fix: SafeFixtureInfo) => {
    setUseOfflineMode(true);
    setSelectedFixture(fix.name);
    setUrl(fix.suggested_url);
    setOfficialDomain(fix.official_domain);
  };

  return (
    <div className="space-y-4">
      {/* Input Form */}
      <form onSubmit={handleAnalyze} className="gs-panel p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Globe className="w-4 h-4 text-[#3985FF]" />
            <h2 className="text-xs font-semibold uppercase tracking-wider text-[#93A4B8]">
              Authorized Captive Portal Inspection (GET-Only)
            </h2>
          </div>
          <button
            type="button"
            className="gs-btn-secondary"
            onClick={() => setUseOfflineMode((prev) => !prev)}
          >
            <FileCode className="w-3.5 h-3.5" />
            <span>{useOfflineMode ? "Switch to Live URL Fetch" : "Offline HTML / Fixtures"}</span>
          </button>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          <div className="md:col-span-2">
            <label className="block text-[11px] font-medium text-[#93A4B8] mb-1">
              Captive Portal URL
            </label>
            <input
              type="text"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              placeholder="https://portal.example.org/login"
              className="gs-input font-mono text-xs"
            />
          </div>

          <div>
            <label className="block text-[11px] font-medium text-[#93A4B8] mb-1">
              Official Provider Domain (Reference)
            </label>
            <input
              type="text"
              list="official-domain-suggestions"
              value={officialDomain}
              onChange={(e) => setOfficialDomain(e.target.value)}
              placeholder="e.g. wifi.campus.edu"
              className="gs-input font-mono text-xs"
            />
            <datalist id="official-domain-suggestions">
              {profileDomains.map((d) => (
                <option key={d} value={d} />
              ))}
              <option value="wifi.campus.edu" />
              <option value="airport-guest.example" />
            </datalist>
          </div>
        </div>

        {useOfflineMode && (
          <div className="gs-surface p-3 space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs font-medium text-[#E8EEF5]">
                Controlled HTML Fixtures &amp; Safe Offline Parser
              </span>
              <div className="flex flex-wrap gap-1.5">
                {fixtures.map((fix) => (
                  <button
                    key={fix.name}
                    type="button"
                    onClick={() => applyFixture(fix)}
                    className={`px-2 py-1 text-[11px] font-mono rounded border ${
                      selectedFixture === fix.name
                        ? "bg-[#3985FF]/20 border-[#3985FF] text-[#E8EEF5]"
                        : "bg-[#090D14] border-[#263344] text-[#93A4B8] hover:text-[#E8EEF5]"
                    }`}
                  >
                    {fix.name}
                  </button>
                ))}
              </div>
            </div>

            {!selectedFixture ? (
              <textarea
                rows={4}
                value={customHtml}
                onChange={(e) => setCustomHtml(e.target.value)}
                placeholder="Paste static captive portal HTML here for safe offline BeautifulSoup inspection..."
                className="gs-input font-mono text-xs"
              />
            ) : (
              <div className="flex items-center justify-between text-xs text-[#93A4B8]">
                <span>
                  Using controlled fixture{" "}
                  <code className="font-mono text-[#E8EEF5]">{selectedFixture}</code>
                </span>
                <button
                  type="button"
                  className="text-[#3985FF] hover:underline"
                  onClick={() => setSelectedFixture("")}
                >
                  Paste custom HTML instead
                </button>
              </div>
            )}
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
          <span className="text-[11px] text-[#93A4B8]">
            Never submits forms, enters OTPs/passwords, collects cookies, or connects to private/local IPs.
          </span>
          <button type="submit" className="gs-btn-primary" disabled={loading}>
            <ShieldAlert className="w-3.5 h-3.5" />
            <span>{loading ? "Assessing..." : "Start Assessment"}</span>
          </button>
        </div>

        {error && (
          <div className="text-xs text-[#EF4444] bg-[#EF4444]/10 border border-[#EF4444]/30 rounded px-3 py-2">
            {error}
          </div>
        )}
      </form>

      {/* Assessment Results */}
      {latestPortal && (
        <div className="space-y-4">
          {/* Summary Metadata Grid */}
          <div className="gs-panel p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#263344] pb-2.5">
              <div className="flex items-center gap-2.5">
                <RiskBadge level={latestPortal.risk_level} />
                <span className="text-sm font-semibold text-[#E8EEF5]">
                  {latestPortal.verification_label}
                </span>
              </div>
              <span className="text-[11px] font-mono text-[#93A4B8]">
                Mode: {latestPortal.analysis_mode} | Confidence: {latestPortal.confidence}
              </span>
            </div>

            <p className="text-xs text-[#E8EEF5]/90">{latestPortal.summary}</p>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5 text-xs">
              <div className="gs-surface p-2.5">
                <div className="text-[10px] font-mono uppercase text-[#93A4B8]">Domain</div>
                <div className="mt-1 font-mono text-[#E8EEF5] truncate">
                  {latestPortal.domain || "—"}
                </div>
              </div>

              <div className="gs-surface p-2.5">
                <div className="text-[10px] font-mono uppercase text-[#93A4B8]">HTTPS Status</div>
                <div className="mt-1 flex items-center gap-1.5 font-mono">
                  {latestPortal.uses_https ? (
                    <>
                      <Lock className="w-3.5 h-3.5 text-[#22C55E]" />
                      <span className="text-[#22C55E]">HTTPS</span>
                    </>
                  ) : (
                    <>
                      <LockOpen className="w-3.5 h-3.5 text-[#EF4444]" />
                      <span className="text-[#EF4444]">Unencrypted HTTP</span>
                    </>
                  )}
                </div>
              </div>

              <div className="gs-surface p-2.5">
                <div className="text-[10px] font-mono uppercase text-[#93A4B8]">
                  Domain Verification
                </div>
                <div className="mt-1 text-[#E8EEF5]">{latestPortal.domain_verification_label}</div>
              </div>

              <div className="gs-surface p-2.5">
                <div className="text-[10px] font-mono uppercase text-[#93A4B8]">Redirects</div>
                <div className="mt-1 font-mono text-[#E8EEF5]">
                  {latestPortal.redirect_chain.length} hop(s)
                  {latestPortal.https_downgrade ? " (HTTPS Downgrade)" : ""}
                </div>
              </div>
            </div>

            {/* Form Field Categories */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div className="gs-surface p-3 space-y-1.5">
                <div className="text-[11px] font-semibold uppercase tracking-wider text-[#93A4B8]">
                  Visible Form Field Categories
                </div>
                {latestPortal.visible_field_categories.length === 0 ? (
                  <div className="text-xs text-[#93A4B8]">No visible form inputs detected.</div>
                ) : (
                  <div className="flex flex-wrap gap-1.5">
                    {latestPortal.visible_field_categories.map((cat) => {
                      const isSensitive = latestPortal.sensitive_field_categories.includes(cat);
                      return (
                        <span
                          key={cat}
                          className={`px-2 py-0.5 text-[11px] font-mono rounded-sm border ${
                            isSensitive
                              ? "bg-[#EF4444]/15 border-[#EF4444]/40 text-[#EF4444]"
                              : "bg-[#090D14] border-[#263344] text-[#E8EEF5]"
                          }`}
                        >
                          {cat}
                        </span>
                      );
                    })}
                  </div>
                )}
              </div>

              <div className="gs-surface p-3 space-y-1.5">
                <div className="text-[11px] font-semibold uppercase tracking-wider text-[#93A4B8]">
                  Missing Information &amp; Limits
                </div>
                <ul className="list-disc list-inside text-xs text-[#93A4B8] space-y-0.5">
                  {latestPortal.missing_evidence.map((item, idx) => (
                    <li key={idx}>{item}</li>
                  ))}
                </ul>
              </div>
            </div>

            {/* Recommended Precautions */}
            {latestPortal.recommended_actions.length > 0 && (
              <div className="gs-surface p-3 space-y-1">
                <div className="text-[11px] font-semibold uppercase tracking-wider text-[#3985FF]">
                  Recommended Precautions
                </div>
                <ul className="list-disc list-inside text-xs text-[#E8EEF5]/90 space-y-0.5">
                  {latestPortal.recommended_actions.map((act, idx) => (
                    <li key={idx}>{act}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>

          {/* Detailed Findings */}
          {latestPortal.findings.length > 0 && (
            <div className="gs-panel p-4 space-y-2.5">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-[#93A4B8]">
                Portal Evidence &amp; Indicators ({latestPortal.findings.length})
              </h3>
              <div className="space-y-2">
                {latestPortal.findings.map((f, idx) => (
                  <FindingCard key={`${f.code}-${idx}`} finding={f} />
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
