import { request } from '@umijs/max';

export interface AuditLogItem {
  id: string;
  time: string;
  date: string;
  user_id: string | null;
  action: string;
  action_label: string;
  resource: string;
  resource_id: string | null;
  detail: string;
  severity: 'info' | 'warning' | 'critical';
  severity_label: string;
  ip_address: string;
  user_agent: string;
  is_system: boolean;
}

export interface AuditListResult {
  items: AuditLogItem[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface AuditStats {
  total: number;
  today: number;
  security_events: number;
  api_calls: number;
  anomaly_rate: number;
  by_action: Array<{ action: string; label: string; count: number }>;
}

const AUDIT_BASE = '/api/v1/audit-logs';

/**
 * Fetch a paginated, filterable list of audit log entries.
 * @param params - Filter/pagination options
 * @param params.page - Page number (1-based)
 * @param params.page_size - Items per page
 * @param params.action - Filter by action type
 * @param params.severity - Filter by severity level
 * @param params.timeRange - Time range filter (e.g. '7d', '30d')
 * @param params.search - Keyword search
 * @returns Paginated audit log list with total and total_pages
 */
export async function fetchAuditLogs(params: {
  page?: number;
  page_size?: number;
  action?: string;
  severity?: string;
  timeRange?: string;
  search?: string;
}): Promise<AuditListResult> {
  const clean: Record<string, string | number> = {};
  if (params.page && params.page > 1) clean.page = params.page;
  if (params.page_size) clean.page_size = params.page_size;
  if (params.action && params.action !== 'all') clean.action = params.action;
  if (params.severity && params.severity !== 'all') clean.severity = params.severity;
  if (params.timeRange) clean.timeRange = params.timeRange;
  if (params.search) clean.search = params.search;

  return request<AuditListResult>(AUDIT_BASE, { params: clean });
}

/**
 * Fetch aggregated audit log statistics for a given time range.
 * @param timeRange - Time range filter (default: '7d')
 * @returns Audit stats with totals, security events, and action breakdown
 */
export async function fetchAuditStats(timeRange = '7d'): Promise<AuditStats> {
  return request<AuditStats>(`${AUDIT_BASE}/stats`, { params: { timeRange } });
}

/**
 * Preview what would be purged based on current retention rules.
 * @returns Total eligible logs, breakdown by age, and top 5 actions
 */
export async function fetchPurgePreview(): Promise<{
  total: number;
  by_age: Record<string, number>;
  by_action_top5: Array<{ action: string; label: string; count: number }>;
}> {
  return request(`${AUDIT_BASE}/purge/preview`);
}

/**
 * Execute a purge of audit logs based on specified rules.
 * @param rule - Purge rule configuration (e.g. { older_than_days: number, dry_run: boolean })
 * @returns Purge result with matched and deleted counts
 */
export async function postPurge(
  rule: Record<string, unknown>,
): Promise<{ rule: string; deleted_count?: number; matched_count?: number; dry_run?: boolean; message: string }> {
  return request(`${AUDIT_BASE}/purge`, { method: 'POST', data: rule });
}
