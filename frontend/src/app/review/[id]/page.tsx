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
  const [lineDrafts, setLineDrafts] = useState<any[]>([]);
  const [newLines, setNewLines] = useState<Array<{ description: string; quantity: string; unit_price: string; line_total: string }>>([]);
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  const load = () => {
    api
      .getFinancialRecord(id)
      .then((d) => {
        setDetail(d);
        setLoadError(null);
        const init: Record<string, string> = {};
        HEADER_FIELDS.forEach((f) => {
          init[f] = d.record[f] ?? "";
        });
        setDraft(init);
        setLineDrafts(
          (d.line_items || []).map((li: any) => ({
            id: li.id,
            line_index: li.line_index,
            orig_description: li.description ?? "",
            orig_quantity: li.quantity ?? "",
            orig_unit_price: li.unit_price ?? "",
            orig_line_total: li.line_total ?? "",
            description: li.description ?? "",
            quantity: li.quantity !== null && li.quantity !== undefined ? String(li.quantity) : "",
            unit_price: li.unit_price !== null && li.unit_price !== undefined ? String(li.unit_price) : "",
            line_total: li.line_total !== null && li.line_total !== undefined ? String(li.line_total) : "",
          }))
        );
        setNewLines([]);
      })
      .catch((e: any) => setLoadError(e?.message || "Failed to load financial record."));
  };

  useEffect(() => {
    load();
  }, [id]);

  if (loadError) {
    return (
      <div className="space-y-4">
        <Link href="/review" className="text-xs text-indigo-600 hover:underline">
          ← Back to Review Queue
        </Link>
        <div className="p-4 rounded-lg bg-rose-50 border border-rose-200 text-sm text-rose-700">{loadError}</div>
      </div>
    );
  }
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

    const linePatches: any[] = [];
    lineDrafts.forEach((ld) => {
      const changed =
        String(ld.description) !== String(ld.orig_description) ||
        String(ld.quantity) !== String(ld.orig_quantity) ||
        String(ld.unit_price) !== String(ld.orig_unit_price) ||
        String(ld.line_total) !== String(ld.orig_line_total);
      if (changed) {
        linePatches.push({
          action: "UPDATE_LINE",
          line_item_id: ld.id,
          description: ld.description || null,
          quantity: ld.quantity === "" ? null : ld.quantity,
          unit_price: ld.unit_price === "" ? null : ld.unit_price,
          line_total: ld.line_total === "" ? null : ld.line_total,
        });
      }
    });
    newLines.forEach((nl) => {
      if (nl.description.trim() || nl.line_total.trim()) {
        linePatches.push({
          action: "ADD_LINE",
          description: nl.description.trim() || "Added Line Item",
          quantity: nl.quantity === "" ? null : nl.quantity,
          unit_price: nl.unit_price === "" ? null : nl.unit_price,
          line_total: nl.line_total === "" ? null : nl.line_total,
        });
      }
    });

    try {
      await api.correctFinancialRecord(id, {
        header_updates: updates,
        line_item_patches: linePatches,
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
    try {
      await api.reviewFinancialRecord(id, action, reason || undefined);
      setMessage(`Record marked ${action.toUpperCase()}.`);
      load();
    } catch (err: any) {
      setMessage(`Error: ${err?.message || "Failed to submit review decision."}`);
    }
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

      <div className="bg-white rounded-xl border border-slate-200 p-5">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
          <h2 className="font-semibold text-slate-900">
            Line Items ({lineDrafts.length + newLines.length})
          </h2>
          <button
            type="button"
            onClick={() =>
              setNewLines([...newLines, { description: "", quantity: "1", unit_price: "", line_total: "" }])
            }
            className="px-2.5 py-1 rounded border border-slate-300 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            + Add Line Item
          </button>
        </div>
        {lineDrafts.length === 0 && newLines.length === 0 ? (
          <div className="text-xs text-slate-500">No line items recorded yet.</div>
        ) : (
          <div className="overflow-x-auto">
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
                {lineDrafts.map((li, idx) => (
                  <tr key={li.id}>
                    <td className="px-3 py-2">{li.line_index + 1}</td>
                    <td className="px-3 py-2 min-w-[180px]">
                      <input
                        type="text"
                        dir="auto"
                        value={li.description}
                        onChange={(e) => {
                          const next = [...lineDrafts];
                          next[idx] = { ...li, description: e.target.value };
                          setLineDrafts(next);
                        }}
                        className="w-full px-2 py-1 rounded border border-slate-300 text-xs"
                      />
                    </td>
                    <td className="px-3 py-2 w-24">
                      <input
                        type="text"
                        value={li.quantity}
                        onChange={(e) => {
                          const next = [...lineDrafts];
                          next[idx] = { ...li, quantity: e.target.value };
                          setLineDrafts(next);
                        }}
                        className="w-full px-2 py-1 rounded border border-slate-300 text-xs font-mono"
                      />
                    </td>
                    <td className="px-3 py-2 w-28">
                      <input
                        type="text"
                        value={li.unit_price}
                        onChange={(e) => {
                          const next = [...lineDrafts];
                          next[idx] = { ...li, unit_price: e.target.value };
                          setLineDrafts(next);
                        }}
                        className="w-full px-2 py-1 rounded border border-slate-300 text-xs font-mono"
                      />
                    </td>
                    <td className="px-3 py-2 w-28">
                      <input
                        type="text"
                        value={li.line_total}
                        onChange={(e) => {
                          const next = [...lineDrafts];
                          next[idx] = { ...li, line_total: e.target.value };
                          setLineDrafts(next);
                        }}
                        className="w-full px-2 py-1 rounded border border-slate-300 text-xs font-mono"
                      />
                    </td>
                  </tr>
                ))}
                {newLines.map((nl, idx) => (
                  <tr key={`new-${idx}`} className="bg-indigo-50/40">
                    <td className="px-3 py-2 text-indigo-600 font-semibold">+</td>
                    <td className="px-3 py-2 min-w-[180px]">
                      <input
                        type="text"
                        placeholder="Line description..."
                        value={nl.description}
                        onChange={(e) => {
                          const next = [...newLines];
                          next[idx] = { ...nl, description: e.target.value };
                          setNewLines(next);
                        }}
                        className="w-full px-2 py-1 rounded border border-indigo-300 text-xs"
                      />
                    </td>
                    <td className="px-3 py-2 w-24">
                      <input
                        type="text"
                        value={nl.quantity}
                        onChange={(e) => {
                          const next = [...newLines];
                          next[idx] = { ...nl, quantity: e.target.value };
                          setNewLines(next);
                        }}
                        className="w-full px-2 py-1 rounded border border-indigo-300 text-xs font-mono"
                      />
                    </td>
                    <td className="px-3 py-2 w-28">
                      <input
                        type="text"
                        value={nl.unit_price}
                        onChange={(e) => {
                          const next = [...newLines];
                          next[idx] = { ...nl, unit_price: e.target.value };
                          setNewLines(next);
                        }}
                        className="w-full px-2 py-1 rounded border border-indigo-300 text-xs font-mono"
                      />
                    </td>
                    <td className="px-3 py-2 w-28">
                      <input
                        type="text"
                        value={nl.line_total}
                        onChange={(e) => {
                          const next = [...newLines];
                          next[idx] = { ...nl, line_total: e.target.value };
                          setNewLines(next);
                        }}
                        className="w-full px-2 py-1 rounded border border-indigo-300 text-xs font-mono"
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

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
