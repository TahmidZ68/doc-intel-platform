"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { StatusBadge } from "@/components/StatusBadge";

export default function DocumentsPage() {
  const [docs, setDocs] = useState<any[]>([]);
  const [files, setFiles] = useState<File[]>([]);
  const [uploading, setUploading] = useState(false);
  const [uploadReport, setUploadReport] = useState<any[]>([]);
  const [langFilter, setLangFilter] = useState("");
  const [catFilter, setCatFilter] = useState("");

  const load = () => {
    api
      .listDocuments({
        language: langFilter || undefined,
        category: catFilter || undefined,
      })
      .then((res) => setDocs(res.items))
      .catch(() => {});
  };

  useEffect(() => {
    load();
    const timer = setInterval(load, 2500);
    return () => clearInterval(timer);
  }, [langFilter, catFilter]);

  const handleUpload = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!files.length) return;
    setUploading(true);
    try {
      const res = await api.uploadDocuments(files);
      setUploadReport(res.uploaded || []);
      setFiles([]);
      load();
    } finally {
      setUploading(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Document Workspace</h1>
        <p className="text-sm text-slate-600 mt-1">
          Multi-format upload (PDF, JPG, PNG, TIFF, XLSX, XLS, CSV) with adaptive routing &amp; live job status
        </p>
      </div>

      <form onSubmit={handleUpload} className="bg-white rounded-xl border border-slate-200 p-5 space-y-4">
        <div className="flex flex-wrap items-center gap-4">
          <input
            type="file"
            multiple
            accept=".pdf,.jpg,.jpeg,.png,.tiff,.tif,.xlsx,.xls,.csv"
            onChange={(e) => setFiles(Array.from(e.target.files || []))}
            className="text-sm text-slate-700 file:mr-4 file:py-2 file:px-4 file:rounded-lg file:border-0 file:bg-indigo-50 file:text-indigo-700 file:font-medium hover:file:bg-indigo-100"
          />
          <button
            type="submit"
            disabled={uploading || files.length === 0}
            className="px-4 py-2 rounded-lg bg-indigo-600 text-white text-sm font-medium disabled:opacity-50 hover:bg-indigo-700"
          >
            {uploading ? "Uploading..." : `Upload ${files.length || ""} File(s)`}
          </button>
        </div>

        {uploadReport.length > 0 && (
          <div className="space-y-1 text-xs">
            {uploadReport.map((r, i) => (
              <div
                key={i}
                className={`p-2 rounded border ${
                  r.accepted ? "bg-emerald-50 border-emerald-200 text-emerald-800" : "bg-rose-50 border-rose-200 text-rose-800"
                }`}
              >
                <strong>{r.filename}</strong>:{" "}
                {r.accepted ? `Queued/Processed (${r.status})` : `Rejected (${r.error_code}): ${r.error_message}`}
              </div>
            ))}
          </div>
        )}
      </form>

      <div className="flex flex-wrap gap-3">
        <select
          value={langFilter}
          onChange={(e) => setLangFilter(e.target.value)}
          className="px-3 py-1.5 rounded-lg border border-slate-300 bg-white text-sm"
        >
          <option value="">All Languages</option>
          <option value="en">English (en)</option>
          <option value="bn">Bengali (bn)</option>
          <option value="ar">Arabic (ar)</option>
          <option value="zh">Chinese (zh)</option>
          <option value="mixed">Mixed</option>
        </select>
        <select
          value={catFilter}
          onChange={(e) => setCatFilter(e.target.value)}
          className="px-3 py-1.5 rounded-lg border border-slate-300 bg-white text-sm"
        >
          <option value="">All Categories</option>
          <option value="INVOICE">Invoice</option>
          <option value="RECEIPT">Receipt</option>
          <option value="PURCHASE_ORDER">Purchase Order</option>
          <option value="STATEMENT">Statement</option>
          <option value="CONTRACT">Contract</option>
          <option value="OTHER">Other</option>
        </select>
      </div>

      <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
        <table className="w-full text-sm text-left">
          <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-600">
            <tr>
              <th className="px-4 py-3">Document</th>
              <th className="px-4 py-3">Category</th>
              <th className="px-4 py-3">Script / Language</th>
              <th className="px-4 py-3">Units</th>
              <th className="px-4 py-3">Records</th>
              <th className="px-4 py-3">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {docs.map((d) => (
              <tr key={d.id} className="hover:bg-slate-50">
                <td className="px-4 py-3 font-medium">
                  <Link href={`/documents/${d.id}`} className="text-indigo-600 hover:underline">
                    {d.filename}
                  </Link>
                  <div className="text-xs text-slate-400">{d.file_ext.toUpperCase()}</div>
                </td>
                <td className="px-4 py-3">{d.category}</td>
                <td className="px-4 py-3 text-xs">
                  {d.detected_script} / <strong>{d.detected_language}</strong>
                </td>
                <td className="px-4 py-3">{d.page_count}</td>
                <td className="px-4 py-3 text-xs">
                  {d.financial_record_count} extracted
                  {d.needs_review_count > 0 && (
                    <span className="ml-1 text-rose-600 font-semibold">({d.needs_review_count} review)</span>
                  )}
                </td>
                <td className="px-4 py-3">
                  <StatusBadge value={d.status} />
                </td>
              </tr>
            ))}
            {docs.length === 0 && (
              <tr>
                <td colSpan={6} className="px-4 py-8 text-center text-slate-500">
                  No documents found.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
