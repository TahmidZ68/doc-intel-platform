import React from "react";

const TONE_MAP: Record<string, string> = {
  COMPLETED: "bg-emerald-50 text-emerald-700 border-emerald-200",
  EXACT_MATCH: "bg-emerald-50 text-emerald-700 border-emerald-200",
  APPROVED: "bg-emerald-50 text-emerald-700 border-emerald-200",
  GROUNDED_EXACT: "bg-emerald-50 text-emerald-700 border-emerald-200",
  HUMAN_VERIFIED: "bg-emerald-50 text-emerald-700 border-emerald-200",
  RESOLVED: "bg-emerald-50 text-emerald-700 border-emerald-200",
  HUMAN_CORRECTED: "bg-indigo-50 text-indigo-700 border-indigo-200",
  CORRECTED: "bg-indigo-50 text-indigo-700 border-indigo-200",
  GROUNDED_FUZZY: "bg-sky-50 text-sky-700 border-sky-200",
  PROCESSING: "bg-amber-50 text-amber-700 border-amber-200",
  RUNNING: "bg-amber-50 text-amber-700 border-amber-200",
  PARTIAL: "bg-amber-50 text-amber-700 border-amber-200",
  WARNING: "bg-amber-50 text-amber-700 border-amber-200",
  UNREVIEWED: "bg-slate-100 text-slate-700 border-slate-200",
  MISSING: "bg-slate-100 text-slate-600 border-slate-200",
  FAILED: "bg-rose-50 text-rose-700 border-rose-200",
  ERROR: "bg-rose-50 text-rose-700 border-rose-200",
  DISCREPANCY: "bg-rose-50 text-rose-700 border-rose-200",
  UNGROUNDED: "bg-rose-50 text-rose-700 border-rose-200",
  REJECTED: "bg-rose-50 text-rose-700 border-rose-200",
};

export function StatusBadge({ value }: { value: string }) {
  const cls = TONE_MAP[value] || "bg-slate-100 text-slate-700 border-slate-200";
  return (
    <span className={`inline-flex items-center px-2 py-0.5 rounded-md text-xs font-medium border ${cls}`}>
      {value}
    </span>
  );
}
