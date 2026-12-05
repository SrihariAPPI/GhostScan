import React from "react";
import type { FindingSeverity, RiskLevel } from "../types/ghostscan";

const RISK_STYLES: Record<RiskLevel, string> = {
  LOW: "bg-[#22C55E]/15 text-[#22C55E] border-[#22C55E]/40",
  MEDIUM: "bg-[#F59E0B]/15 text-[#F59E0B] border-[#F59E0B]/40",
  HIGH: "bg-[#EF4444]/15 text-[#EF4444] border-[#EF4444]/40",
  UNKNOWN: "bg-[#93A4B8]/15 text-[#93A4B8] border-[#93A4B8]/40",
};

const SEVERITY_STYLES: Record<FindingSeverity, string> = {
  INFO: "bg-[#3985FF]/15 text-[#3985FF] border-[#3985FF]/40",
  LOW: "bg-[#22C55E]/15 text-[#22C55E] border-[#22C55E]/40",
  MEDIUM: "bg-[#F59E0B]/15 text-[#F59E0B] border-[#F59E0B]/40",
  HIGH: "bg-[#EF4444]/15 text-[#EF4444] border-[#EF4444]/40",
};

export const RiskBadge: React.FC<{ level: RiskLevel; prefix?: string }> = ({
  level,
  prefix,
}) => (
  <span
    className={`inline-flex items-center px-2 py-0.5 text-[11px] font-mono font-semibold tracking-wider border rounded-sm ${RISK_STYLES[level]}`}
  >
    {prefix ? `${prefix}: ${level}` : level}
  </span>
);

export const SeverityBadge: React.FC<{ severity: FindingSeverity }> = ({ severity }) => (
  <span
    className={`inline-flex items-center px-1.5 py-0.5 text-[10px] font-mono font-semibold tracking-wider border rounded-sm ${SEVERITY_STYLES[severity]}`}
  >
    {severity}
  </span>
);
