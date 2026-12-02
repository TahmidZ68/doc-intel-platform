"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { StatusBadge } from "@/components/StatusBadge";
import { RtlText } from "@/components/RtlText";

export default function ReviewQueuePage() {
  const [records, setRecords] = useState<any[]>([]);
  const [onlyNeedsReview, setOnlyNeedsReview] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setLoading(true);
    api
      .listFinancialRecords(onlyNeedsReview ? true : undefined)
      .then((res) => {
        setRecords(res.items);
        setError(null);
      })
      .catch((e: any) => setError(e?.message || "Failed to load review queue."))
      .finally(() => setLoading(false));
  }, [onlyNeedsReview]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Document Review Queue</h1>
          <p className="text-sm text-slate-600 mt-1">
            Inspect extracted values, derived field evidence, validation issues, and submit audited corrections
          </p>
        </div>
        <label className="text-sm flex items-center gap-2 bg-white px-3 py-2 rounded-lg border border-slate-200 cursor-pointer">
          <input
            type="checkbox"
            checked={onlyNeedsReview}
            onChange={(e) => setOnlyNeedsReview(e.target.checked)}
          />
          Needs review only
        </label>
      </div>

      {error && (
        <div className="p-3 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-700">
          {error}
        </div>
      )}

      <div className="bg-white rounded-xl border border-slate-200 overflow-x-auto">
        <table className="w-full text-sm text-left">
          <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-600">
            <tr>
              <th className="px-3 py-3">Invoice #</th>
              <th className="px-3 py-3">Supplier</th>
              <th className="px-3 py-3">Source File</th>
              <th className="px-3 py-3">Total</th>
              <th className="px-3 py-3">Heuristic</th>
              <th className="px-3 py-3">Status</th>
              <th className="px-3 py-3 text-right">Action</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {records.map((r) => (
              <tr key={r.id} className="hover:bg-slate-50">
                <td className="px-3 py-3 font-medium whitespace-nowrap">{r.invoice_number || "—"}</td>
                <td className="px-3 py-3 max-w-[180px] truncate">
                  <RtlText>{r.supplier_name || "—"}</RtlText>
                </td>
                <td className="px-3 py-3 text-xs text-slate-600 max-w-[200px] truncate">
                  {r.filename} ({r.source_location})
                </td>
                <td className="px-3 py-3 font-mono whitespace-nowrap">
                  {r.total ?? "—"} {r.currency || ""}
                </td>
                <td className="px-3 py-3 text-xs whitespace-nowrap">{r.confidence_heuristic}</td>
                <td className="px-3 py-3 whitespace-nowrap">
                  <StatusBadge value={r.needs_review ? "WARNING" : r.review_status} />
                </td>
                <td className="px-3 py-3 text-right whitespace-nowrap">
                  <Link
                    href={`/review/${r.id}`}
                    className="inline-block px-2.5 py-1 rounded bg-indigo-50 text-indigo-700 text-xs font-medium hover:bg-indigo-100"
                  >
                    Review →
                  </Link>
                </td>
              </tr>
            ))}
            {loading && records.length === 0 && (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-slate-500">
                  Loading review queue...
                </td>
              </tr>
            )}
            {!loading && records.length === 0 && (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-slate-500">
                  No financial records in queue.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
