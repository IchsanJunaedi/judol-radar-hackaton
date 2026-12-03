export type UserRole = "admin" | "reviewer" | "submitter";

export type CandidateStatus =
  | "DISCOVERED"
  | "ANALYZED"
  | "EVIDENCE_READY"
  | "REVIEWED"
  | "SUBMITTED"
  | "PENDING"
  | "ACCEPTED"
  | "REJECTED";

export interface User {
  id: number;
  name: string;
  role: UserRole;
  is_active: boolean;
  token_prefix: string;
  created_at: string;
  last_used_at: string | null;
}

export interface UserWithToken extends User {
  token: string;
}

export interface Candidate {
  id: number;
  host: string;
  registrable_domain: string;
  first_url?: string;
  status: CandidateStatus;
  risk_score: number | null;
  version: number;
  needs_investigation: boolean;
  locked_by_user_id: number | null;
  locked_until: string | null;
  lock_active?: boolean;
  decision_source: string | null;
  rejection_reason: string | null;
  created_at: string;
  updated_at?: string;
}

export interface Observation {
  id: number;
  source: string;
  method: string;
  observed_at: string;
  raw_ref: string | null;
  fetch_status: string;
  was_duplicate: boolean;
}

export interface CrawlRun {
  id: number;
  url: string;
  final_url: string | null;
  status_code: number | null;
  fetch_status: string;
  engine: string;
  resolved_ip: string | null;
  elapsed_ms: number | null;
  error: string | null;
  created_at: string;
}

export interface EvidenceRecord {
  id: number;
  crawl_run_id: number | null;
  kind: string;
  content_sha256: string | null;
  payload_json: Record<string, unknown> | null;
  created_at: string;
}

export interface InfraRelation {
  domain: string;
  shared_nodes: [string, string][];
  note: string;
}

export interface ReviewHistoryItem {
  id: number;
  reviewer_user_id: number;
  reviewer_name: string;
  decision: "approve" | "reject" | "investigate";
  decision_source: string;
  from_status: string;
  to_status: string;
  reason: string | null;
  notes: string | null;
  created_at: string;
}

export interface CandidateDetail {
  candidate: Candidate;
  observations: Observation[];
  crawl_runs: CrawlRun[];
  evidence: EvidenceRecord[];
  latest_bundle: {
    extracted_text?: string;
    reasons?: string[];
    redirect_chain?: string[];
    [key: string]: unknown;
  } | null;
  screenshot_url: string | null;
  infra_relations: InfraRelation[];
  infra_disclaimer: string;
  reviews: ReviewHistoryItem[];
}

export interface SourceYieldEntry {
  total: number;
  unique_created: number;
  duplicates: number;
}

export interface DashboardMetrics {
  total_discovered: number;
  unique_candidates: number;
  by_status: Record<CandidateStatus, number>;
  analyzed: number;
  evidence_ready: number;
  awaiting_review: number;
  needs_investigation: number;
  approved_internal: number;
  rejected: number;
  rejected_reviewer: number;
  rejected_committee: number;
  submitted: number;
  pending: number;
  accepted_committee: number;
  internal_duplicate_rate: number;
  rejection_rate: number | null;
  false_positive_rate: number | null;
  acceptance_rate: number | null;
  official_results_available: boolean;
  source_yield: Record<string, SourceYieldEntry>;
}

export interface JobStats {
  queued: number;
  running: number;
  done: number;
  failed: number;
  [key: string]: number;
}

export interface DiscoverySourceQuota {
  daily_limit: number | null;
  used_today: number;
  remaining: number | null;
  [key: string]: unknown;
}

export interface DiscoverySourceInfo {
  name: string;
  method: string;
  confidence: string;
  requires_api_key: boolean;
  configured: boolean;
  description: string;
  default_rate_per_minute: number;
  default_daily_quota: number | null;
  quota?: DiscoverySourceQuota;
}

export interface DiscoveryRunReport {
  source: string;
  method: string;
  fetch_status: string;
  discovered: number;
  created: number;
  duplicates: number;
  invalid: number;
  filtered_noise?: number;
  invalid_samples: { input: string; reason: string }[];
  raw_ref: string | null;
  error: string | null;
  retry_after_seconds: number | null;
  quota_remaining: number | null;
}

export interface IntakeBatchSummary {
  total: number;
  created: number;
  duplicates: number;
  invalid: number;
  filtered_noise?: number;
  invalid_samples: { input: string; reason: string }[];
}

export interface IntakeOneResult {
  created: boolean;
  candidate: Candidate;
}

export interface SubmissionConfigInfo {
  max_batch_size: number;
  batch_interval_seconds: number;
  limits_verified: boolean;
  notice: string;
  manual_export_only: boolean;
}

export interface SubmissionQueueResponse {
  config: SubmissionConfigInfo;
  count: number;
  candidates: Candidate[];
}

export interface SubmissionBatch {
  id: number;
  created_by_user_id: number;
  status: string;
  export_format: "csv" | "txt";
  item_count: number;
  max_batch_size_used: number;
  batch_interval_seconds_used: number;
  config_unverified_notice: string | null;
  notes: string | null;
  exported_at: string | null;
  submitted_at: string | null;
  created_at: string | null;
}

export interface SubmissionItem {
  id: number;
  batch_id: number;
  candidate_id: number;
  host: string;
  url: string;
  item_status: string;
  committee_ref: string | null;
  committee_notes: string | null;
  confirmed_by_user_id: number | null;
  confirmed_at: string | null;
}

export interface SubmissionBatchDetail {
  batch: SubmissionBatch;
  items: SubmissionItem[];
}

export interface AuditLogEntry {
  id: number;
  ts: string;
  actor_user_id: number | null;
  action: string;
  entity_type: string;
  entity_id: number | null;
  detail: Record<string, unknown> | null;
}

export interface DiscoveryLiveRun {
  id: number;
  ts: string;
  source: string | null;
  query?: string | null;
  fetch_status?: string;
  discovered?: number;
  created?: number;
  duplicates?: number;
  filtered_noise?: number;
  error?: string | null;
}

export interface DiscoveryLiveCrawl {
  id: number;
  candidate_id: number;
  host: string;
  url: string;
  status_code: number | null;
  fetch_status: string;
  engine: string;
  elapsed_ms: number;
  risk_score: number | null;
  candidate_status: string;
  created_at: string;
}

export interface DiscoveryLiveStatus {
  auto_interval_seconds: number;
  auto_sources: string[];
  rotation_providers: string[];
  next_provider: string | null;
  active_discovery_jobs: Array<{
    id: number;
    status: string;
    payload: Record<string, unknown>;
    created_at: string;
  }>;
  active_crawls: Array<{
    job_id: number;
    candidate_id: number | null;
    host: string;
    url: string;
    worker: string | null;
  }>;
  recent_crawls: DiscoveryLiveCrawl[];
  job_queue: {
    queued: number;
    running: number;
    done: number;
    failed: number;
  };
  evidence_ready_count: number;
  token_balances?: {
    context_dev_credits: number | null;
    twitter_x_credits: number | null;
  };
  recent_runs: DiscoveryLiveRun[];
}

export interface TwitterResultItem {
  observation_id: number;
  candidate_id: number;
  host: string;
  first_url: string;
  status: string;
  risk_score: number | null;
  username: string;
  tweet_url: string | null;
  was_duplicate: boolean;
  observed_at: string;
}

export interface TwitterResultsResponse {
  total_links: number;
  unique_candidates: number;
  total_accounts: number;
  evidence_ready_count: number;
  items: TwitterResultItem[];
}

export type LinkBoardGroupKey =
  | "approved"
  | "analyzed"
  | "discovered"
  | "investigation"
  | "rejected";

export interface LinkCardEntry {
  candidate_id: number;
  url: string;
  host: string;
  status: string;
  risk_score: number | null;
  needs_investigation: boolean;
  used?: boolean;
}

export interface LinkCard {
  card_index: number;
  link_count: number;
  links: LinkCardEntry[];
  copy_text: string;
}

export interface LinkBoardGroup {
  key: LinkBoardGroupKey;
  label: string;
  total_links: number;
  card_count: number;
  cards: LinkCard[];
}

export interface LinkBoardResponse {
  config: {
    card_size: number;
    batch_interval_seconds: number;
    config_unverified_notice: string;
  };
  used_candidate_ids: number[];
  groups: LinkBoardGroup[];
}
