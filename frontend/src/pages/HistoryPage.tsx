import React, { useState } from "react";
import { ChevronDown, ChevronRight, History as HistoryIcon, RefreshCw } from "lucide-react";
import type { AssessmentRecord, WifiScanSnapshot } from "../types/ghostscan";
import { RiskBadge } from "../components/RiskBadge";

interface HistoryPageProps {
  assessments: AssessmentRecord[];
  scanHistory: WifiScanSnapshot[];
  onRefreshHistory: () => Promise<void>;
}

export const HistoryPage: React.FC<HistoryPageProps> = ({
  assessments,
  scanHistory,
  onRefreshHistory,
}) => {
  const [tab, setTab] = useState<"assessments" | "scans">("assessments");
  const [expandedId, setExpandedId] = useState<number | null>(null);
  const [expandedScanIdx, setExpandedScanIdx] = useState<number | null>(null);

  return (
    <div className="space-y-4">
      <div className="gs-panel p-3.5 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setTab("assessments")}
            className={tab === "assessments" ? "gs-btn-primary" : "gs-btn-secondary"}
          >
            Assessment History ({assessments.length})
          </button>
          <button
            type="button"
            onClick={() => setTab("scans")}
            className={tab === "scans" ? "gs-btn-primary" : "gs-btn-secondary"}
          >
            Wi-Fi Scan History ({scanHistory.length})
          </button>
        </div>

        <button type="button" className="gs-btn-secondary" onClick={() => onRefreshHistory()}>
          <RefreshCw className="w-3.5 h-3.5" />
          <span>Refresh History</span>
        </button>
      </div>

      {tab === "assessments" ? (
        <div className="gs-panel p-4 space-y-2">
          {assessments.length === 0 ? (
            <div className="py-10 text-center space-y-1.5 text-xs text-[#93A4B8]">
              <HistoryIcon className="w-6 h-6 mx-auto text-[#93A4B8]" />
              <div>No stored security assessments yet.</div>
            </div>
          ) : (
            assessments.map((rec) => {
              const isOpen = expandedId === rec.id;
              return (
                <div key={rec.id} className="gs-surface p-3 space-y-2">
                  <button
                    type="button"
                    className="w-full flex flex-wrap items-center justify-between gap-2 text-left"
                    onClick={() => setExpandedId(isOpen ? null : rec.id)}
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      {isOpen ? (
                        <ChevronDown className="w-4 h-4 text-[#93A4B8] shrink-0" />
                      ) : (
                        <ChevronRight className="w-4 h-4 text-[#93A4B8] shrink-0" />
                      )}
                      <RiskBadge level={rec.overall_risk} />
                      <span className="text-xs font-semibold text-[#E8EEF5] truncate">
                        {rec.target_ssid || rec.portal_url || `Assessment #${rec.id}`}
                      </span>
                      {rec.target_bssid && (
                        <span className="text-[11px] font-mono text-[#93A4B8]">
                          ({rec.target_bssid})
                        </span>
                      )}
                    </div>
                    <span className="text-[11px] font-mono text-[#93A4B8]">
                      {new Date(rec.created_at).toLocaleString()}
                    </span>
                  </button>

                  <p className="text-xs text-[#93A4B8] pl-6">{rec.summary}</p>

                  {isOpen && (
                    <div className="pl-6 pt-2 border-t border-[#263344] text-xs space-y-2">
                      {rec.portal_url && (
                        <div className="font-mono text-[#E8EEF5]">
                          Portal URL: {rec.portal_url}
                        </div>
                      )}
                      <div className="text-[#93A4B8]">
                        Triggering indicators:{" "}
                        {rec.report.overall_assessment?.triggering_evidence?.length ?? 0}
                      </div>
                      {rec.report.overall_assessment?.recommended_actions?.length > 0 && (
                        <ul className="list-disc list-inside text-[#E8EEF5]/85 space-y-0.5">
                          {rec.report.overall_assessment.recommended_actions.map((act, i) => (
                            <li key={i}>{act}</li>
                          ))}
                        </ul>
                      )}
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      ) : (
        <div className="gs-panel p-4 space-y-2">
          {scanHistory.length === 0 ? (
            <div className="py-10 text-center space-y-1.5 text-xs text-[#93A4B8]">
              <HistoryIcon className="w-6 h-6 mx-auto text-[#93A4B8]" />
              <div>No Wi-Fi scan snapshots stored in SQLite yet.</div>
            </div>
          ) : (
            scanHistory.map((snap, idx) => {
              const isOpen = expandedScanIdx === idx;
              return (
                <div key={`${snap.scan_id}-${snap.completed_at}-${idx}`} className="gs-surface p-3 space-y-2">
                  <button
                    type="button"
                    className="w-full flex flex-wrap items-center justify-between gap-2 text-left"
                    onClick={() => setExpandedScanIdx(isOpen ? null : idx)}
                  >
                    <div className="flex items-center gap-2">
                      {isOpen ? (
                        <ChevronDown className="w-4 h-4 text-[#93A4B8]" />
                      ) : (
                        <ChevronRight className="w-4 h-4 text-[#93A4B8]" />
                      )}
                      <span className="text-xs font-mono font-semibold text-[#E8EEF5]">
                        Scan #{snap.scan_id}
                      </span>
                      <span className="px-1.5 py-0.5 text-[10px] font-mono uppercase rounded-sm border border-[#263344] text-[#93A4B8]">
                        {snap.source}
                      </span>
                      <span className="text-xs text-[#93A4B8]">
                        {snap.ap_count} APs ({snap.duration_ms} ms)
                      </span>
                    </div>
                    <span className="text-[11px] font-mono text-[#93A4B8]">
                      {new Date(snap.completed_at).toLocaleString()}
                    </span>
                  </button>

                  {isOpen && (
                    <div className="pl-6 pt-2 border-t border-[#263344] overflow-x-auto">
                      <table className="w-full text-left text-[11px] font-mono">
                        <thead>
                          <tr className="text-[#93A4B8] border-b border-[#263344]">
                            <th className="py-1 pr-3">SSID</th>
                            <th className="py-1 pr-3">BSSID</th>
                            <th className="py-1 pr-3">RSSI</th>
                            <th className="py-1 pr-3">Ch</th>
                            <th className="py-1">Auth</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-[#263344]/50">
                          {snap.networks.map((n) => (
                            <tr key={n.bssid}>
                              <td className="py-1 pr-3 text-[#E8EEF5]">
                                {n.hidden ? "<Hidden>" : n.ssid}
                              </td>
                              <td className="py-1 pr-3 text-[#93A4B8]">{n.bssid}</td>
                              <td className="py-1 pr-3 text-[#E8EEF5]">{n.rssi} dBm</td>
                              <td className="py-1 pr-3 text-[#93A4B8]">{n.channel}</td>
                              <td className="py-1 text-[#93A4B8]">{n.auth}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      )}
    </div>
  );
};
