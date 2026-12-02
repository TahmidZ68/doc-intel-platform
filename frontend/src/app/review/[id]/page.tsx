"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import { api } from "@/lib/api";
import { StatusBadge } from "@/components/StatusBadge";
import { RtlText } from "@/components/RtlText";

const HEADER_FIELDS = [
  "invoice_number",
  "invoice_date",
  "supplier_name",
  "customer_name",
  "currency",
  "displayed_subtotal",
  "net_subtotal",
  "invoice_discount_amount",
  "shipping_amount",
  "additional_fees",
  "credit_or_adjustment",
  "tax_amount",
  "tax_mode",
  "total",
];

export default function FinancialReviewDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [detail, setDetail] = useState<any>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  const load = () => {
    api.getFinancialRecord(id).then((d) => {
      setDetail(d);
      const init: Record<string, string> = {};
      HEADER_FIELDS.forEach((f) => {
        init[f] = d.record[f] ?? "";
      });
      setDraft(init);
    });
  };

  useEffect(() => {
    load();
  }, [id]);

  if (!detail) return <div className="text-sm text-slate-500">Loading review inspector...</div>;

  const rec = detail.record;
  const evMap: Record<string, any> = {};
  (detail.derived_evidence || []).forEach((e: any) => {
    evMap[e.field_path] = e;
  });

  const handleSaveCorrections = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setMessage(null);
    const updates: Record<string, any> = {};
    HEADER_FIELDS.forEach((f) => {
      const orig = rec[f] ?? "";
      if (String(draft[f]) !== String(orig)) {
        updates[f] = draft[f] === "" ? null : draft[f];
      }
    });
    try {
      await api.correctFinancialRecord(id, {
        header_updates: updates,
        line_item_patches: [],
        reason: reason || "Manual review adjustment",
        corrected_by: "reviewer",
      });
      setMessage("Correction saved to immutable audit log & validation re-run.");
      load();
    } catch (err: any) {
      setMessage(`Error: ${err.message}`);
    } finally {
      setSaving(false);
    }
  };

  const handleReviewAction = async (action: "approve" | "reject") => {
    await api.reviewFinancialRecord(id, action, reason || undefined);
    setMessage(`Record marked ${action.toUpperCase()}.`);
    load();
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <Link href="/review" className="text-xs text-indigo-600 hover:underline">
            ← Back to Review Queue
          </Link>
          <h1 className="text-2xl font-bold text-slate-900 mt-1">
            Review: {rec.invoice_number || "Unnumbered Record"}
          </h1>
          <div className="text-xs text-slate-600 mt-1">
            File: {rec.filename} ({rec.source_location}) · Provisional Confidence Heuristic: {rec.confidence_heuristic}
          </div>
        </div>
        <div className="flex items-center gap-2">
          <StatusBadge value={rec.review_status} />
          <button
            type="button"
            onClick={() => handleReviewAction("approve")}
            className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-medium hover:bg-emerald-700"
          >
            Approve
          </button>
          <button
            type="button"
            onClick={() => handleReviewAction("reject")}
            className="px-3 py-1.5 rounded-lg bg-rose-600 text-white text-xs font-medium hover:bg-rose-700"
          >
            Reject
          </button>
        </div>
      </div>

      {message && (
        <div className="p-3 rounded-lg bg-indigo-50 border border-indigo-200 text-xs text-indigo-800">{message}</div>
      )}

      {detail.validation_issues.length > 0 && (
        <div className="bg-white rounded-xl border border-slate-200 p-5 space-y-2">
          <h2 className="font-semibold text-slate-900">Validation Issues</h2>
          {detail.validation_issues.map((iss: any) => (
            <div key={iss.id} className="p-3 rounded-lg bg-slate-50 border border-slate-200 flex items-start justify-between gap-3">
              <div>
                <div className="text-xs font-bold text-slate-800">
                  {iss.rule_code} {iss.field_name ? `(${iss.field_name})` : ""}
                </div>
                <div className="text-xs text-slate-600 mt-0.5">{iss.message}</div>
              </div>
              <StatusBadge value={iss.severity} />
            </div>
          ))}
        </div>
      )}

      <form onSubmit={handleSaveCorrections} className="bg-white rounded-xl border border-slate-200 p-5 space-y-4">
        <h2 className="font-semibold text-slate-900">
          Extracted Fields, Write-Once Evidence &amp; Active Projection Edit
        </h2>
        <div className="overflow-x-auto">
          <table className="w-full text-xs text-left">
            <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 uppercase">
              <tr>
                <th className="px-3 py-2">Field</th>
                <th className="px-3 py-2">Active Value (Editable)</th>
                <th className="px-3 py-2">Original Source Text (Immutable)</th>
                <th className="px-3 py-2">Verification State</th>
                <th className="px-3 py-2">Provenance</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {HEADER_FIELDS.map((f) => {
                const ev = evMap[f];
                return (
                  <tr key={f}>
                    <td className="px-3 py-2 font-medium text-slate-700">{f}</td>
                    <td className="px-3 py-2">
                      <input
                        type="text"
                        dir="auto"
                        value={draft[f] ?? ""}
                        onChange={(e) => setDraft({ ...draft, [f]: e.target.value })}
                        className="w-full px-2 py-1 rounded border border-slate-300 text-xs font-mono"
                      />
                    </td>
                    <td className="px-3 py-2 text-slate-600 max-w-xs truncate">
                      {ev?.original_text ? (
                        <RtlText>{ev.original_text}</RtlText>
                      ) : (
                        <span className="italic text-slate-400">
                          {ev?.missing_reason || "Not present"}
                        </span>
                      )}
                    </td>
                    <td className="px-3 py-2">
                      {ev ? <StatusBadge value={ev.effective_verification_status} /> : <StatusBadge value="MISSING" />}
                    </td>
                    <td className="px-3 py-2 text-slate-500">
                      {ev ? (
                        <div>
                          <div>{ev.page_or_sheet_ref}{ev.row_index ? `:row_${ev.row_index}` : ""}</div>
                          <div className="text-[10px] font-mono text-slate-400">{ev.model_or_parser_version}</div>
                        </div>
                      ) : (
                        "—"
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        <div className="flex flex-wrap items-center gap-3 pt-2">
          <input
            type="text"
            placeholder="Correction reason (stored in audit log)..."
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            className="flex-1 min-w-[240px] px-3 py-2 rounded-lg border border-slate-300 text-sm"
          />
          <button
            type="submit"
            disabled={saving}
            className="px-4 py-2 rounded-lg bg-indigo-600 text-white text-sm font-medium hover:bg-indigo-700"
          >
            {saving ? "Saving..." : "Save Corrections & Re-Validate"}
          </button>
        </div>
      </form>

      {detail.line_items.length > 0 && (
        <div className="bg-white rounded-xl border border-slate-200 p-5">
          <h2 className="font-semibold text-slate-900 mb-3">Line Items ({detail.line_items.length})</h2>
          <table className="w-full text-xs text-left">
            <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 uppercase">
              <tr>
                <th className="px-3 py-2">#</th>
                <th className="px-3 py-2">Description</th>
                <th className="px-3 py-2">Qty</th>
                <th className="px-3 py-2">Unit Price</th>
                <th className="px-3 py-2">Line Total</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {detail.line_items.map((li: any) => (
                <tr key={li.id}>
                  <td className="px-3 py-2">{li.line_index + 1}</td>
                  <td className="px-3 py-2"><RtlText>{li.description || "—"}</RtlText></td>
                  <td className="px-3 py-2 font-mono">{li.quantity ?? "—"}</td>
                  <td className="px-3 py-2 font-mono">{li.unit_price ?? "—"}</td>
                  <td className="px-3 py-2 font-mono">{li.line_total ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="bg-white rounded-xl border border-slate-200 p-5">
        <h2 className="font-semibold text-slate-900 mb-3">Append-Only Audit &amp; Correction History</h2>
        <div className="space-y-2 text-xs">
          {detail.manual_corrections.map((c: any) => (
            <div key={c.id} className="p-2.5 rounded bg-indigo-50 border border-indigo-100">
              <strong>Correction ({c.field_path})</strong>: &ldquo;{c.previous_value ?? "NULL"}&rdquo; → &ldquo;
              {c.corrected_value ?? "NULL"}&rdquo; by {c.corrected_by} ({c.reason || "No reason"})
            </div>
          ))}
          {detail.audit_history.map((a: any) => (
            <div key={a.id} className="p-2.5 rounded bg-slate-50 border border-slate-200 flex justify-between gap-4">
              <span>
                <strong>{a.action}</strong> by {a.actor}
              </span>
              <span className="font-mono text-slate-400">hash:{a.entry_hash.slice(0, 12)}…</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
