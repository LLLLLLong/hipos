/**
 * 嵌入方用量页数据层 —— GET /api/v1/usage/principals。
 * owner 自看当前登录用户凭证；admin 传 userId 跨用户查看。
 */
import { request } from '@umijs/max';

export interface UsagePrincipalItem {
  principal_kind: 'api_key' | 'agent_sa';
  principal_id: string;
  name: string;
  key_prefix: string;
  calls: number;
  error_calls: number;
  tokens: number;
  cost: number;
  last_used_at: string | null;
}

export interface UsageTotals {
  calls: number;
  error_calls: number;
  tokens: number;
  cost: number;
}

export interface UsageResponse {
  items: UsagePrincipalItem[];
  total: UsageTotals;
  days: number;
}

/**
 * Fetch usage aggregated by call credential (API Key / Agent SA).
 * @param params.days - Window in days (default 30, backend clamp 1..365)
 * @param params.userId - Admin only: view another user's credentials; omit = self
 */
export async function fetchPrincipalUsage(
  params: { days?: number; userId?: string } = {},
): Promise<UsageResponse> {
  const q: Record<string, string | number> = {};
  if (params.days) q.days = params.days;
  if (params.userId) q.user_id = params.userId;
  return request('/api/v1/usage/principals', { params: q });
}
