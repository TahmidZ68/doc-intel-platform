"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { StatusBadge } from "@/components/StatusBadge";

export default function OverviewPage() {
  const [summary, setSummary] = useState<any>(null);
  const [docs, setDocs] = useState<any[]>([]);
  const [issues, setIssues] = useState<any[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([api.getSummary(), api.listDocuments(), api.listValidationIssues()])
      .then(([s, d, i]) => {
        setSummary(s);
        setDocs(d.items.slice(0, 6));
        setIssues(i.items.slice(0, 6));
      })
      .catch((e) => setError(e.message));
  }, []);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Platform Overview</h1>
          <p className="text-sm text-slate-600 mt-1">
            Universal Multilingual Document Intelligence &amp; Financial Reconciliation Workbench
          </p>
        </div>
        <div className="flex gap-3">
          <Link
            href="/documents"
            className="px-4 py-2 rounded-lg bg-indigo-600 text-white text-sm font-medium hover:bg-indigo-700"
          >
            Upload Documents
          </Link>
          <Link
            href="/reconcile"
            className="px-4 py-2 rounded-lg bg-white border border-slate-300 text-slate-700 text-sm font-medium hover:bg-slate-50"
          >
            Run Reconciliation
          </Link>
        </div>
      </div>

      {error && (
        <div className="p-4 rounded-lg bg-rose-50 border border-rose-200 text-sm text-rose-700">
          Backend unreachable ({error}). Start FastAPI or Docker Compose to view live metrics.
        </div>
      )}

      {summary && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4">
          <StatCard label="Documents" value={summary.total_documents} />
          <StatCard label="Total Jobs" value={summary.total_jobs} sub={`${summary.failed_jobs} failed`} />
          <StatCard label="Open Validation Issues" value={summary.open_validation_issues} />
          <StatCard label="Records Needing Review" value={summary.records_needing_review} />
          <StatCard label="Open Recon Discrepancies" value={summary.open_reconciliation_discrepancies} />
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-white rounded-xl border border-slate-200 p-5">
          <div className="flex items-center justify-between mb-4">
            <h2 className="font-semibold text-slate-900">Recent Documents</h2>
            <Link href="/documents" className="text-xs text-indigo-600 hover:underline">
              View all
            </Link>
          </div>
          <div className="divide-y divide-slate-100">
            {docs.length === 0 ? (
              <p className="text-sm text-slate-500 py-4">No documents processed yet.</p>
            ) : (
              docs.map((d) => (
                <Link
                  key={d.id}
                  href={`/documents/${d.id}`}
                  className="py-3 flex items-center justify-between hover:bg-slate-50 px-2 rounded"
                >
                  <div className="min-w-0">
                    <div className="text-sm font-medium text-slate-900 truncate">{d.filename}</div>
                    <div className="text-xs text-slate-500">
                      {d.category} · {d.detected_language} ({d.detected_script}) · {d.page_count} unit(s)
                    </div>
                  </div>
                  <StatusBadge value={d.status} />
                </Link>
              ))
            )}
          </div>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-5">
          <div className="flex items-center justify-between mb-4">
            <h2 className="font-semibold text-slate-900">Active Validation Issues</h2>
            <Link href="/review" className="text-xs text-indigo-600 hover:underline">
              Open Review Queue
            </Link>
          </div>
          <div className="divide-y divide-slate-100">
            {issues.length === 0 ? (
              <p className="text-sm text-slate-500 py-4">No unresolved validation issues.</p>
            ) : (
              issues.map((iss) => (
                <Link
                  key={iss.id}
                  href={`/review/${iss.financial_record_id}`}
                  className="py-3 block hover:bg-slate-50 px-2 rounded"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-slate-800">{iss.rule_code}</span>
                    <StatusBadge value={iss.severity} />
                  </div>
                  <div className="text-xs text-slate-600 mt-1 line-clamp-2">{iss.message}</div>
                </Link>
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

function StatCard({ label, value, sub }: { label: string; value: number; sub?: string }) {
  return (
    <div className="bg-white rounded-xl border border-slate-200 p-4">
      <div className="text-xs font-medium text-slate-500">{label}</div>
      <div className="text-2xl font-bold text-slate-900 mt-1">{value}</div>
      {sub && <div className="text-xs text-slate-500 mt-1">{sub}</div>}
    </div>
  );
}
