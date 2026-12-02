"use client";

import { useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { RtlText } from "@/components/RtlText";
import { StatusBadge } from "@/components/StatusBadge";

export default function SearchPage() {
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState("hybrid");
  const [language, setLanguage] = useState("");
  const [results, setResults] = useState<any[]>([]);
  const [askAnswer, setAskAnswer] = useState<any>(null);
  const [loading, setLoading] = useState(false);

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!query.trim()) return;
    setLoading(true);
    try {
      const params: Record<string, string> = { q: query, mode };
      if (language) params.language = language;
      const [sRes, aRes] = await Promise.all([api.search(params), api.ask(query)]);
      setResults(sRes.results || []);
      setAskAnswer(aRes);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Intelligent Search &amp; Grounded RAG</h1>
        <p className="text-sm text-slate-600 mt-1">
          Active-version hybrid retrieval (PostgreSQL FTS + pgvector) and evidence-tagged Q&amp;A
        </p>
      </div>

      <form onSubmit={handleSearch} className="bg-white rounded-xl border border-slate-200 p-5 space-y-3">
        <div className="flex flex-wrap gap-3">
          <input
            type="text"
            dir="auto"
            placeholder="Search invoices, suppliers, line items, or ask e.g. 'What is the total amount across invoices?'"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            className="flex-1 min-w-[260px] px-3 py-2 rounded-lg border border-slate-300 text-sm"
          />
          <select
            value={mode}
            onChange={(e) => setMode(e.target.value)}
            className="px-3 py-2 rounded-lg border border-slate-300 text-sm"
          >
            <option value="hybrid">Hybrid (RRF)</option>
            <option value="keyword">Keyword</option>
            <option value="semantic">Semantic</option>
          </select>
          <select
            value={language}
            onChange={(e) => setLanguage(e.target.value)}
            className="px-3 py-2 rounded-lg border border-slate-300 text-sm"
          >
            <option value="">Any Language</option>
            <option value="en">en</option>
            <option value="bn">bn</option>
            <option value="ar">ar</option>
            <option value="zh">zh</option>
          </select>
          <button
            type="submit"
            disabled={loading}
            className="px-4 py-2 rounded-lg bg-indigo-600 text-white text-sm font-medium hover:bg-indigo-700"
          >
            {loading ? "Searching..." : "Search & Ask"}
          </button>
        </div>
      </form>

      {askAnswer && (
        <div className="bg-white rounded-xl border border-slate-200 p-5 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="font-semibold text-slate-900">Grounded Answer</h2>
            <StatusBadge value={askAnswer.status} />
          </div>
          <p className="text-sm text-slate-800 whitespace-pre-line">
            <RtlText>{askAnswer.answer}</RtlText>
          </p>
          {askAnswer.sections && askAnswer.sections.length > 0 && (
            <div className="space-y-2 pt-2">
              {askAnswer.sections.map((sec: any, idx: number) => (
                <div key={idx} className="p-3 rounded-lg bg-slate-50 border border-slate-200 text-xs">
                  <span className="font-semibold text-indigo-700">[{sec.type}]</span>{" "}
                  {sec.statement ? (
                    <RtlText>{sec.statement}</RtlText>
                  ) : (
                    <span>
                      <strong>{sec.filename}</strong> ({sec.page_or_sheet_ref}):{" "}
                      <RtlText>{sec.quote}</RtlText>
                    </span>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      <div className="space-y-3">
        {results.map((r) => (
          <div key={r.chunk_id} className="bg-white rounded-xl border border-slate-200 p-4 space-y-1">
            <div className="flex items-center justify-between text-xs">
              <Link href={`/documents/${r.document_id}`} className="font-semibold text-indigo-600 hover:underline">
                {r.filename} — {r.page_or_sheet_ref}
              </Link>
              <span className="text-slate-500">
                {r.category} · {r.detected_language} · RRF {r.score}
              </span>
            </div>
            <p className="text-xs text-slate-700 whitespace-pre-wrap">
              <RtlText>{r.snippet}</RtlText>
            </p>
          </div>
        ))}
      </div>
    </div>
  );
}
