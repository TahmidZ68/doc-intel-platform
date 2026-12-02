"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { StatusBadge } from "@/components/StatusBadge";

export default function MonitoringPage() {
  const [jobs, setJobs] = useState<any[]>([]);
  const [caps, setCaps] = useState<any>(null);
  const [summary, setSummary] = useState<any>(null);

  const load = () => {
    api.listJobs().then((r) => setJobs(r.items)).catch(() => {});
    api.getCapabilities().then(setCaps).catch(() => {});
    api.getSummary().then(setSummary).catch(() => {});
  };

  useEffect(() => {
    load();
  }, []);

  const handleReprocess = async (jobId: string) => {
    await api.reprocessJob(jobId);
    load();
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">System Monitoring &amp; OCR Capabilities</h1>
        <p className="text-sm text-slate-600 mt-1">
          Background jobs, failed-job versioned reprocessing, measured runtime stats, and verified OCR language packs
        </p>
      </div>

      {caps && (
        <div className="bg-white rounded-xl border border-slate-200 p-5 space-y-3">
          <h2 className="font-semibold text-slate-900">Verified OCR Runtime Capabilities</h2>
          <div className="text-xs text-slate-600">
            Tesseract Installed: <strong>{String(caps.tesseract_installed)}</strong> · RapidOCR Available:{" "}
            <strong>{String(caps.rapidocr_available)}</strong>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-4 gap-3">
            {Object.entries(caps.language_routes || {}).map(([lang, info]: [string, any]) => (
              <div key={lang} className="p-3 rounded-lg border border-slate-200 bg-slate-50 text-xs">
                <div className="font-semibold uppercase">{lang}</div>
                <div className="mt-1">Detection: {info.language_detection}</div>
                <div>OCR: {info.available ? info.engines.join(", ") : info.status}</div>
              </div>
            ))}
          </div>
        </div>
      )}

      {summary && (
        <div className="bg-white rounded-xl border border-slate-200 p-5 text-xs text-slate-700 flex flex-wrap gap-6">
          <div>
            Avg Duration: <strong>{summary.avg_processing_duration_ms ?? "N/A"} ms</strong>
          </div>
          <div>
            Total Jobs: <strong>{summary.total_jobs}</strong>
          </div>
          <div>
            Failed Jobs: <strong>{summary.failed_jobs}</strong>
          </div>
        </div>
      )}

      <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
        <table className="w-full text-xs text-left">
          <thead className="bg-slate-50 border-b border-slate-200 uppercase text-slate-600">
            <tr>
              <th className="px-4 py-3">Job ID</th>
              <th className="px-4 py-3">Type</th>
              <th className="px-4 py-3">Progress</th>
              <th className="px-4 py-3">Duration</th>
              <th className="px-4 py-3">Tokens / Cost</th>
              <th className="px-4 py-3">Status</th>
              <th className="px-4 py-3">Action</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {jobs.map((j) => (
              <tr key={j.id}>
                <td className="px-4 py-3 font-mono">{j.id.slice(0, 8)}…</td>
                <td className="px-4 py-3">{j.job_type} (attempt {j.attempt_count})</td>
                <td className="px-4 py-3">
                  {j.completed_units}/{j.total_units} ({j.failed_units} failed)
                </td>
                <td className="px-4 py-3">{j.duration_ms !== null ? `${j.duration_ms} ms` : "—"}</td>
                <td className="px-4 py-3 font-mono">
                  {j.tokens_prompt + j.tokens_completion} tok / ${j.estimated_cost_usd}
                </td>
                <td className="px-4 py-3">
                  <StatusBadge value={j.status} />
                </td>
                <td className="px-4 py-3">
                  <button
                    type="button"
                    onClick={() => handleReprocess(j.id)}
                    className="px-2.5 py-1 rounded bg-slate-800 text-white hover:bg-slate-900"
                  >
                    Reprocess (v+1)
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
