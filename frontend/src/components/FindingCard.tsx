import React from "react";
import type { AssessmentFinding } from "../types/ghostscan";
import { SeverityBadge } from "./RiskBadge";

export const FindingCard: React.FC<{ finding: AssessmentFinding }> = ({ finding }) => {
  const evidenceEntries = Object.entries(finding.evidence ?? {});

  return (
    <div className="gs-surface p-3 space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <SeverityBadge severity={finding.severity} />
          <span className="text-sm font-semibold text-[#E8EEF5]">{finding.title}</span>
        </div>
        <span className="text-[11px] font-mono text-[#93A4B8]">{finding.code}</span>
      </div>

      <p className="text-xs text-[#E8EEF5]/90">{finding.description}</p>

      {evidenceEntries.length > 0 && (
        <div className="bg-[#090D14] border border-[#263344] rounded-sm p-2 grid grid-cols-1 sm:grid-cols-2 gap-x-4 gap-y-1">
          {evidenceEntries.map(([key, val]) => (
            <div key={key} className="text-[11px] font-mono flex gap-1.5 min-w-0">
              <span className="text-[#93A4B8] shrink-0">{key}:</span>
              <span className="text-[#E8EEF5] truncate">
                {typeof val === "object" ? JSON.stringify(val) : String(val)}
              </span>
            </div>
          ))}
        </div>
      )}

      <div className="text-xs text-[#93A4B8] leading-relaxed">
        <span className="text-[#E8EEF5]/80 font-medium">Reason: </span>
        {finding.explanation}
      </div>

      <div className="text-xs text-[#3985FF] leading-relaxed">
        <span className="font-medium">Suggested action: </span>
        {finding.suggested_action}
      </div>
    </div>
  );
};
