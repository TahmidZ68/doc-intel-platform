"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import { api } from "@/lib/api";
import { StatusBadge } from "@/components/StatusBadge";
import { RtlText } from "@/components/RtlText";

export default function DocumentDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [data, setData] = useState<any>(null);
  const [versionId, setVersionId] = useState<string | undefined>(undefined);
  const [showNormalized, setShowNormalized] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .getDocument(id, versionId)
      .then((d) => {
        setData(d);
        setError(null);
      })
      .catch((e: any) => setError(e?.message || "Failed to load document details."));
  }, [id, versionId]);

  if (error) {
    return (
      <div className="space-y-4">
        <Link href="/documents" className="text-xs text-indigo-600 hover:underline">
          ← Back to Documents
        </Link>
        <div className="p-4 rounded-lg bg-rose-50 border border-rose-200 text-sm text-rose-700">{error}</div>
      </div>
    );
  }
  if (!data) return <div className="text-sm text-slate-500">Loading document...</div>;
  const doc = data.document;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <Link href="/documents" className="text-xs text-indigo-600 hover:underline">
            ← Back to Documents
          </Link>
          <h1 className="text-2xl font-bold text-slate-900 mt-1">{doc.filename}</h1>
          <div className="text-xs text-slate-600 mt-1">
            Script: {doc.detected_script} · Language: {doc.detected_language} · Category: {doc.category} · Pages/Sheets:{" "}
            {doc.page_count}
          </div>
        </div>

        <div className="flex items-center gap-3">
          <select
            value={doc.viewing_version_id || ""}
            onChange={(e) => setVersionId(e.target.value)}
            className="px-3 py-1.5 rounded-lg border border-slate-300 bg-white text-sm"
          >
            {data.versions.map((v: any) => (
              <option key={v.id} value={v.id}>
                v{v.version_number} ({v.trigger_reason}){v.is_active ? " — Active" : ""}
              </option>
            ))}
          </select>
          <StatusBadge value={doc.status} />
        </div>
      </div>

      {data.financial_records.length > 0 && (
        <div className="bg-white rounded-xl border border-slate-200 p-5">
          <h2 className="font-semibold text-slate-900 mb-3">Extracted Financial Records</h2>
          <div className="space-y-2">
            {data.financial_records.map((r: any) => (
              <div key={r.id} className="flex flex-wrap items-center justify-between p-3 rounded-lg bg-slate-50 border border-slate-200">
                <div>
                  <div className="text-sm font-semibold">
                    {r.invoice_number || "No Invoice #"} — <RtlText>{r.supplier_name || "Unknown Supplier"}</RtlText>
                  </div>
                  <div className="text-xs text-slate-600">
                    Location: {r.source_location} · Total: {r.total ?? "N/A"} {r.currency || ""} · Heuristic Confidence:{" "}
                    {r.confidence_heuristic}
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <StatusBadge value={r.review_status} />
                  <Link
                    href={`/review/${r.id}`}
                    className="px-3 py-1.5 rounded bg-indigo-600 text-white text-xs font-medium hover:bg-indigo-700"
                  >
                    Inspect &amp; Review
                  </Link>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="bg-white rounded-xl border border-slate-200 p-5 space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="font-semibold text-slate-900">Extracted Pages / Sheets ({data.pages.length})</h2>
          <label className="text-xs flex items-center gap-2 text-slate-600 cursor-pointer">
            <input
              type="checkbox"
              checked={showNormalized}
              onChange={(e) => setShowNormalized(e.target.checked)}
            />
            Show NFC-normalized text (instead of raw_text)
          </label>
        </div>

        <div className="space-y-3">
          {data.pages.map((p: any) => (
            <div key={p.id} className="border border-slate-200 rounded-lg p-4">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600 mb-2">
                <span className="font-semibold text-slate-900">{p.page_or_sheet_ref}</span>
                <span>
                  Route: {p.extraction_route} {p.ocr_engine ? `(${p.ocr_engine})` : ""} · Script: {p.detected_script} · Lang:{" "}
                  {p.detected_language} {p.ocr_confidence !== null ? `· OCR conf: ${p.ocr_confidence}` : ""}
                </span>
              </div>
              <pre className="text-xs bg-slate-50 p-3 rounded border border-slate-100 whitespace-pre-wrap font-mono overflow-x-auto max-h-60">
                <RtlText>{showNormalized ? p.normalized_text : p.raw_text}</RtlText>
              </pre>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
