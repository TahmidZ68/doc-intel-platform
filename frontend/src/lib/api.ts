export const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    cache: "no-store",
  });
  if (!res.ok) {
    const body = await res.text();
    throw new Error(`API ${res.status}: ${body}`);
  }
  return res.json();
}

export const api = {
  getSummary: () => request<any>("/api/v1/metrics/summary"),
  getCapabilities: () => request<any>("/api/v1/health/capabilities"),
  getReady: () => request<any>("/api/v1/ready"),

  listDocuments: (params?: { status?: string; category?: string; language?: string }) => {
    const qs = new URLSearchParams();
    if (params?.status) qs.set("status", params.status);
    if (params?.category) qs.set("category", params.category);
    if (params?.language) qs.set("language", params.language);
    return request<{ items: any[]; count: number }>(`/api/v1/documents?${qs.toString()}`);
  },
  getDocument: (id: string, versionId?: string) =>
    request<any>(`/api/v1/documents/${id}${versionId ? `?version_id=${versionId}` : ""}`),
  uploadDocuments: async (files: File[]) => {
    const form = new FormData();
    files.forEach((f) => form.append("files", f));
    const res = await fetch(`${API_BASE}/api/v1/documents/upload`, {
      method: "POST",
      body: form,
    });
    if (!res.ok) throw new Error(await res.text());
    return res.json();
  },

  listJobs: () => request<{ items: any[] }>("/api/v1/jobs"),
  getJob: (id: string) => request<any>(`/api/v1/jobs/${id}`),
  reprocessJob: (id: string) => request<any>(`/api/v1/jobs/${id}/reprocess`, { method: "POST" }),

  listFinancialRecords: (needsReview?: boolean) =>
    request<{ items: any[] }>(
      `/api/v1/financial-records${needsReview !== undefined ? `?needs_review=${needsReview}` : ""}`
    ),
  getFinancialRecord: (id: string) => request<any>(`/api/v1/financial-records/${id}`),
  correctFinancialRecord: (id: string, payload: any) =>
    request<any>(`/api/v1/financial-records/${id}/correct`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  reviewFinancialRecord: (id: string, action: "approve" | "reject", note?: string) =>
    request<any>(`/api/v1/financial-records/${id}/review`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action, note, actor: "reviewer" }),
    }),
  listValidationIssues: () => request<{ items: any[] }>("/api/v1/validation-issues"),

  listReconciliations: () => request<{ items: any[] }>("/api/v1/reconcile"),
  getReconciliation: (id: string) => request<any>(`/api/v1/reconcile/${id}`),
  runReconciliation: (payload: { mode: string; source_document_ids: string[]; target_document_ids: string[] }) =>
    request<any>("/api/v1/reconcile", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  updateFindingStatus: (id: string, review_status: string) =>
    request<any>(`/api/v1/reconcile/findings/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ review_status, actor: "reviewer" }),
    }),

  search: (params: Record<string, string>) => {
    const qs = new URLSearchParams(params);
    return request<any>(`/api/v1/search?${qs.toString()}`);
  },
  ask: (question: string) =>
    request<any>("/api/v1/search/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
    }),

  listAuditLogs: () => request<{ items: any[] }>("/api/v1/audit-logs"),
  verifyAuditChain: () =>
    request<{ valid: boolean; checked_entries: number; broken_entry_id: string | null; reason: string | null }>(
      "/api/v1/audit-logs/verify"
    ),
};
