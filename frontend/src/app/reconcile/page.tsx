"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { StatusBadge } from "@/components/StatusBadge";

export default function ReconcilePage() {
  const [docs, setDocs] = useState<any[]>([]);
  const [runs, setRuns] = useState<any[]>([]);
  const [selectedRun, setSelectedRun] = useState<any>(null);
  const [mode, setMode] = useState("PDF_TO_EXCEL");
  const [sourceIds, setSourceIds] = useState<string[]>([]);
  const [targetIds, setTargetIds] = useState<string[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);

  const load = () => {
    setLoading(true);
    Promise.all([api.listDocuments(), api.listReconciliations()])
      .then(([d, r]) => {
        setDocs(d.items);
        setRuns(r.items);
        setErr(null);
      })
      .catch((e: any) => setErr(e?.message || "Failed to load reconciliation data."))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    load();
  }, []);

  const toggle = (list: string[], setList: (v: string[]) => void, id: string) => {
    setList(list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);
  };

  const handleRun = async () => {
    setErr(null);
    setRunning(true);
    try {
      const res = await api.runReconciliation({
        mode,
        source_document_ids: sourceIds,
        target_document_ids: targetIds,
      });
      setSelectedRun(res);
      load();
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setRunning(false);
    }
  };

  const handleFindingStatus = async (findingId: string, status: string) => {
    setErr(null);
    try {
      await api.updateFindingStatus(findingId, status);
      if (selectedRun) {
        const refreshed = await api.getReconciliation(selectedRun.id);
        setSelectedRun(refreshed);
      }
    } catch (e: any) {
      setErr(e?.message || "Failed to update finding status.");
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Reconciliation Workspace</h1>
        <p className="text-sm text-slate-600 mt-1">
          Versioned PDF-to-PDF and PDF-to-Excel cross-verification comparing all fields &amp; line items
        </p>
      </div>

      <div className="bg-white rounded-xl border border-slate-200 p-5 space-y-4">
        <div className="flex flex-wrap items-center gap-4">
          <select
            value={mode}
            onChange={(e) => setMode(e.target.value)}
            className="px-3 py-2 rounded-lg border border-slate-300 text-sm"
          >
            <option value="PDF_TO_EXCEL">PDF-to-Excel Verification</option>
            <option value="PDF_TO_PDF">PDF-to-PDF Verification</option>
            <option value="MULTI_DOC">Multi-Document Batch</option>
          </select>
          <button
            type="button"
            onClick={handleRun}
            disabled={running || sourceIds.length === 0 || targetIds.length === 0}
            className="px-4 py-2 rounded-lg bg-indigo-600 text-white text-sm font-medium disabled:opacity-50 hover:bg-indigo-700"
          >
            {running ? "Running..." : "Run Cross-Verification"}
          </button>
        </div>

        {loading && <div className="text-xs text-slate-500">Loading documents and past reconciliation runs...</div>}
        {err && <div className="text-xs text-rose-700 bg-rose-50 p-3 rounded border border-rose-200">{err}</div>}

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div className="border border-slate-200 rounded-lg p-3">
            <div className="text-xs font-semibold uppercase text-slate-500 mb-2">Source Document(s)</div>
            <div className="space-y-1 max-h-48 overflow-y-auto">
              {docs.map((d) => (
                <label key={d.id} className="flex items-center gap-2 text-xs cursor-pointer py-1">
                  <input
                    type="checkbox"
                    checked={sourceIds.includes(d.id)}
                    onChange={() => toggle(sourceIds, setSourceIds, d.id)}
                  />
                  <span>{d.filename} ({d.financial_record_count} rec)</span>
                </label>
              ))}
            </div>
          </div>

          <div className="border border-slate-200 rounded-lg p-3">
            <div className="text-xs font-semibold uppercase text-slate-500 mb-2">Target Document(s)</div>
            <div className="space-y-1 max-h-48 overflow-y-auto">
              {docs.map((d) => (
                <label key={d.id} className="flex items-center gap-2 text-xs cursor-pointer py-1">
                  <input
                    type="checkbox"
                    checked={targetIds.includes(d.id)}
                    onChange={() => toggle(targetIds, setTargetIds, d.id)}
                  />
                  <span>{d.filename} ({d.financial_record_count} rec)</span>
                </label>
              ))}
            </div>
          </div>
        </div>
      </div>

      {selectedRun && (
        <div className="bg-white rounded-xl border border-slate-200 p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-semibold text-slate-900">
              Reconciliation Findings ({selectedRun.mode} · {selectedRun.algorithm_version})
            </h2>
            <div className="text-xs text-slate-600">
              Exact: {selectedRun.summary.exact_matches} · Discrepancies: {selectedRun.summary.discrepancies} ·
              Missing Source: {selectedRun.summary.missing_in_source} · Missing Target:{" "}
              {selectedRun.summary.missing_in_target}
            </div>
          </div>

          <div className="space-y-3">
            {selectedRun.findings.map((f: any) => (
              <div key={f.id} className="border border-slate-200 rounded-lg p-4 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-sm font-semibold">
                    Invoice: {f.matched_invoice_number || "Unmatched"}{" "}
                    <span className="text-xs font-normal text-slate-500">({f.match_method})</span>
                  </div>
                  <div className="flex items-center gap-2">
                    <StatusBadge value={f.match_status} />
                    <StatusBadge value={f.review_status} />
                    {f.review_status === "OPEN" && (
                      <button
                        type="button"
                        onClick={() => handleFindingStatus(f.id, "RESOLVED")}
                        className="px-2 py-1 rounded bg-emerald-600 text-white text-xs"
                      >
                        Resolve
                      </button>
                    )}
                  </div>
                </div>
                <p className="text-xs text-slate-700">{f.explanation}</p>
                {f.field_diffs.length > 0 && (
                  <table className="w-full text-xs border border-slate-100">
                    <thead className="bg-slate-50 text-slate-600">
                      <tr>
                        <th className="px-2 py-1 text-left">Field</th>
                        <th className="px-2 py-1 text-left">Source Value</th>
                        <th className="px-2 py-1 text-left">Target Value</th>
                        <th className="px-2 py-1 text-left">Delta</th>
                      </tr>
                    </thead>
                    <tbody>
                      {f.field_diffs.map((d: any, idx: number) => (
                        <tr key={idx} className="border-t border-slate-100">
                          <td className="px-2 py-1 font-medium">{d.field}</td>
                          <td className="px-2 py-1 font-mono">{String(d.source_value ?? "NULL")}</td>
                          <td className="px-2 py-1 font-mono">{String(d.target_value ?? "NULL")}</td>
                          <td className="px-2 py-1 text-rose-700 font-mono">{String(d.delta)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {runs.length > 0 && (
        <div className="bg-white rounded-xl border border-slate-200 p-5">
          <h2 className="font-semibold text-slate-900 mb-3">Previous Reconciliation Runs</h2>
          <div className="space-y-2">
            {runs.map((r) => (
              <button
                key={r.id}
                type="button"
                onClick={() => api.getReconciliation(r.id).then(setSelectedRun)}
                className="w-full text-left p-3 rounded-lg border border-slate-200 hover:bg-slate-50 flex items-center justify-between text-xs"
              >
                <span>
                  <strong>{r.mode}</strong> · Discrepancies: {r.summary.discrepancies} · Exact:{" "}
                  {r.summary.exact_matches}
                </span>
                <span className="text-slate-400">{new Date(r.created_at).toLocaleString()}</span>
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
