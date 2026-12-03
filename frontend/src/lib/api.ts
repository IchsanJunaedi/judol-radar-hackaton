import type {
  AuditLogEntry,
  Candidate,
  CandidateDetail,
  DashboardMetrics,
  DiscoveryLiveStatus,
  DiscoveryRunReport,
  DiscoverySourceInfo,
  TwitterResultsResponse,
  LinkBoardResponse,
  IntakeBatchSummary,
  IntakeOneResult,
  JobStats,
  SubmissionBatch,
  SubmissionBatchDetail,
  SubmissionItem,
  SubmissionQueueResponse,
  User,
  UserRole,
  UserWithToken,
} from "./types";

export class ApiError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

async function parseErrorMessage(res: Response): Promise<string> {
  const text = await res.text();
  if (!text) return `HTTP ${res.status}`;
  try {
    const parsed = JSON.parse(text);
    if (typeof parsed?.detail === "string") return parsed.detail;
    if (Array.isArray(parsed?.detail)) {
      return parsed.detail
        .map((item: { msg?: string; loc?: string[] }) =>
          item.loc ? `${item.loc.join(".")}: ${item.msg}` : item.msg
        )
        .filter(Boolean)
        .join("; ");
    }
    return text;
  } catch {
    return text;
  }
}

export async function apiRequest<T>(
  path: string,
  token: string,
  options: RequestInit = {}
): Promise<T> {
  const headers = new Headers(options.headers || {});
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (options.body && !(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(path, { ...options, headers });
  if (!res.ok) {
    const detail = await parseErrorMessage(res);
    throw new ApiError(res.status, detail);
  }
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  return (text ? JSON.parse(text) : null) as T;
}

export async function apiBlob(
  path: string,
  token: string
): Promise<{ blob: Blob; filename: string | null }> {
  const headers = new Headers();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const res = await fetch(path, { headers });
  if (!res.ok) {
    const detail = await parseErrorMessage(res);
    throw new ApiError(res.status, detail);
  }
  const cd = res.headers.get("Content-Disposition") || "";
  const match = cd.match(/filename="?([^"]+)"?/i);
  const filename = match ? match[1] : null;
  const blob = await res.blob();
  return { blob, filename };
}

// ---------- Auth & Users ----------
export const fetchMe = (token: string) => apiRequest<User>("/api/users/me", token);

export const fetchUsers = (token: string) => apiRequest<User[]>("/api/users", token);

export const createUser = (token: string, payload: { name: string; role: UserRole }) =>
  apiRequest<UserWithToken>("/api/users", token, {
    method: "POST",
    body: JSON.stringify(payload),
  });

export const revokeUser = (token: string, userId: number) =>
  apiRequest<User>(`/api/users/${userId}/revoke`, token, { method: "POST" });

export const rotateUserToken = (token: string, userId: number) =>
  apiRequest<UserWithToken>(`/api/users/${userId}/rotate-token`, token, { method: "POST" });

// ---------- Dashboard / Metrics & Jobs ----------
export const fetchMetrics = (token: string) => apiRequest<DashboardMetrics>("/api/metrics", token);

export const fetchJobStats = (token: string) => apiRequest<JobStats>("/api/jobs/stats", token);

export const requeueFailedJobs = (token: string, limit = 50) =>
  apiRequest<{ requeued: number }>(`/api/jobs/requeue-failed?limit=${limit}`, token, {
    method: "POST",
  });

// ---------- Discovery & Intake ----------
export const fetchDiscoverySources = (token: string) =>
  apiRequest<DiscoverySourceInfo[]>("/api/discovery/sources", token);

export const fetchDiscoveryLiveStatus = (token: string) =>
  apiRequest<DiscoveryLiveStatus>("/api/discovery/live-status", token);

export const fetchTwitterResults = (token: string, limit = 200) =>
  apiRequest<TwitterResultsResponse>(`/api/discovery/twitter-results?limit=${limit}`, token);

export const runDiscovery = (
  token: string,
  payload: { source: string; query?: string | null; limit?: number | null }
) =>
  apiRequest<DiscoveryRunReport>("/api/discovery/run", token, {
    method: "POST",
    body: JSON.stringify(payload),
  });

export const enqueueDiscovery = (
  token: string,
  payload: { source: string; query?: string | null; limit?: number | null }
) =>
  apiRequest<{ queued: boolean; job_id: number | null; source: string }>(
    "/api/discovery/enqueue",
    token,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );

export const importDiscoveryReport = (
  token: string,
  payload: { file: File; source_label: string; raw_ref?: string; fmt: string }
) => {
  const fd = new FormData();
  fd.append("file", payload.file);
  fd.append("source_label", payload.source_label || "public_report");
  if (payload.raw_ref?.trim()) fd.append("raw_ref", payload.raw_ref.trim());
  fd.append("fmt", payload.fmt || "auto");
  return apiRequest<IntakeBatchSummary>("/api/discovery/import-report", token, {
    method: "POST",
    body: fd,
  });
};

export const createCandidate = (
  token: string,
  payload: { url: string; source?: string; raw_ref?: string | null }
) =>
  apiRequest<IntakeOneResult>("/api/candidates", token, {
    method: "POST",
    body: JSON.stringify(payload),
  });

export const importCandidatesCsv = (token: string, file: File) => {
  const fd = new FormData();
  fd.append("file", file);
  return apiRequest<IntakeBatchSummary>("/api/candidates/import-csv", token, {
    method: "POST",
    body: fd,
  });
};

// ---------- Review & Evidence ----------
export interface CandidateListParams {
  status?: string;
  needs_investigation?: boolean;
  search?: string;
  sort?: "risk_desc" | "risk_asc" | "newest" | "oldest";
  limit?: number;
  offset?: number;
}

export const fetchCandidates = (token: string, params: CandidateListParams = {}) => {
  const sp = new URLSearchParams();
  if (params.status) sp.set("status", params.status);
  if (params.needs_investigation) sp.set("needs_investigation", "true");
  if (params.search?.trim()) sp.set("search", params.search.trim());
  if (params.sort) sp.set("sort", params.sort);
  if (params.limit != null) sp.set("limit", String(params.limit));
  if (params.offset != null) sp.set("offset", String(params.offset));
  const qs = sp.toString();
  return apiRequest<Candidate[]>(`/api/candidates${qs ? `?${qs}` : ""}`, token);
};

export const fetchCandidateDetail = (token: string, id: number) =>
  apiRequest<CandidateDetail>(`/api/candidates/${id}/detail`, token);

export const fetchCandidateScreenshotBlob = (token: string, id: number) =>
  apiBlob(`/api/candidates/${id}/screenshot`, token);

export const lockCandidate = (token: string, id: number, forceAdmin = false) =>
  apiRequest<Candidate>(`/api/candidates/${id}/lock`, token, {
    method: "POST",
    body: JSON.stringify({ force_admin: forceAdmin }),
  });

export const unlockCandidate = (token: string, id: number) =>
  apiRequest<Candidate>(`/api/candidates/${id}/unlock`, token, { method: "POST" });

export const submitReview = (
  token: string,
  id: number,
  payload: {
    decision: "approve" | "reject" | "investigate";
    reason?: string | null;
    notes?: string | null;
    expected_version?: number;
  }
) =>
  apiRequest<{
    review_id: number;
    candidate_id: number;
    decision: string;
    decision_source: string;
    from_status: string;
    to_status: string;
    reason: string | null;
    notes: string | null;
    candidate_version: number;
    needs_investigation: boolean;
  }>(`/api/candidates/${id}/review`, token, {
    method: "POST",
    body: JSON.stringify(payload),
  });

export const changeCandidateStatus = (
  token: string,
  id: number,
  payload: {
    status: string;
    reason?: string;
    expected_version?: number;
  }
) =>
  apiRequest<Candidate>(`/api/candidates/${id}/status`, token, {
    method: "POST",
    body: JSON.stringify(payload),
  });

// ---------- Submissions & Committee Confirmation ----------
export const fetchSubmissionQueue = (token: string, limit = 100) =>
  apiRequest<SubmissionQueueResponse>(`/api/submissions/queue?limit=${limit}`, token);

export const fetchSubmissionBatches = (token: string, limit = 50) =>
  apiRequest<SubmissionBatch[]>(`/api/submissions/batches?limit=${limit}`, token);

export const fetchSubmissionBatchDetail = (token: string, batchId: number) =>
  apiRequest<SubmissionBatchDetail>(`/api/submissions/batches/${batchId}`, token);

export const createSubmissionBatch = (
  token: string,
  payload: {
    candidate_ids?: number[];
    batch_size?: number;
    export_format: "csv" | "txt";
    notes?: string | null;
  }
) =>
  apiRequest<SubmissionBatchDetail>("/api/submissions/batches", token, {
    method: "POST",
    body: JSON.stringify(payload),
  });

export const exportSubmissionBatch = (token: string, batchId: number, fmt?: "csv" | "txt") => {
  const qs = fmt ? `?fmt=${fmt}` : "";
  return apiBlob(`/api/submissions/batches/${batchId}/export${qs}`, token);
};

export const markBatchPending = (
  token: string,
  batchId: number,
  payload: { committee_ref?: string | null; notes?: string | null }
) =>
  apiRequest<{ batch_id: number; updated_items: number; batch_status: string }>(
    `/api/submissions/batches/${batchId}/pending`,
    token,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );

export const confirmSubmissionItem = (
  token: string,
  itemId: number,
  payload: {
    outcome: "PENDING" | "ACCEPTED" | "REJECTED";
    evidence_note: string;
    committee_ref?: string | null;
  }
) =>
  apiRequest<{
    item: SubmissionItem;
    candidate_status: string;
    decision_source: string | null;
    candidate_version: number;
  }>(`/api/submissions/items/${itemId}/confirm`, token, {
    method: "POST",
    body: JSON.stringify(payload),
  });

// ---------- Audit ----------
export const fetchAuditLogs = (
  token: string,
  params: { action?: string; entity_type?: string; limit?: number } = {}
) => {
  const sp = new URLSearchParams();
  if (params.action?.trim()) sp.set("action", params.action.trim());
  if (params.entity_type?.trim()) sp.set("entity_type", params.entity_type.trim());
  if (params.limit != null) sp.set("limit", String(params.limit));
  const qs = sp.toString();
  return apiRequest<AuditLogEntry[]>(`/api/audit${qs ? `?${qs}` : ""}`, token);
};

// ---------- Link board ----------
export const fetchLinkBoard = (token: string, groups?: string) => {
  const qs = groups?.trim() ? `?groups=${encodeURIComponent(groups.trim())}` : "";
  return apiRequest<LinkBoardResponse>(`/api/link-board${qs}`, token);
};

export const setLinkBoardUsage = (
  token: string,
  payload: { candidate_id: number; used: boolean }
) =>
  apiRequest<{ candidate_id: number; used: boolean }>("/api/link-board/usage", token, {
    method: "PUT",
    body: JSON.stringify(payload),
  });

export const bulkSetLinkBoardUsage = (
  token: string,
  payload: { candidate_ids: number[]; used: boolean }
) =>
  apiRequest<{ updated: number; used: boolean }>("/api/link-board/usage/bulk", token, {
    method: "PUT",
    body: JSON.stringify(payload),
  });

export const resetLinkBoardUsage = (token: string) =>
  apiRequest<{ cleared: number }>("/api/link-board/usage/reset", token, {
    method: "POST",
  });
