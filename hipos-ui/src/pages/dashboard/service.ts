import { request } from '@umijs/max';

export interface ReliabilityLatency {
  p50: number | null;
  p95: number | null;
  p99: number | null;
}

export interface ReliabilityErrorItem {
  error_type: string;
  count: number;
}

export interface ReliabilityDaily {
  date: string;
  calls: number;
  p95_ms: number | null;
}

export interface ReliabilityGroup {
  key: string;
  calls: number;
  success_calls: number;
  error_calls: number;
  success_rate: number | null;
  latency_ms: ReliabilityLatency;
}

export interface ReliabilityStats {
  total_calls: number;
  success_calls: number;
  error_calls: number;
  success_rate: number | null;
  latency_ms: ReliabilityLatency;
  error_top: ReliabilityErrorItem[];
  by_day: ReliabilityDaily[];
  groups?: ReliabilityGroup[];
}

const RELIABILITY_BASE = '/api/v1/dashboard/reliability';

/**
 * Fetch call-level reliability stats (success rate / latency percentiles / error types).
 * Global scope, bounded window (defaults to last 7 days).
 * @param params - Optional model/endpoint filter, window days, grouping
 * @returns Reliability summary with overall + daily p95 series + error top5
 */
export async function fetchReliability(
  params: {
    model?: string;
    endpoint?: string;
    days?: number;
    group_by?: 'model' | 'endpoint';
  } = {},
): Promise<ReliabilityStats> {
  const clean: Record<string, string | number> = {};
  if (params.model) clean.model = params.model;
  if (params.endpoint) clean.endpoint = params.endpoint;
  if (params.days && params.days !== 7) clean.days = params.days;
  if (params.group_by) clean.group_by = params.group_by;
  return request<ReliabilityStats>(RELIABILITY_BASE, { params: clean });
}

// ── 反馈质量聚合 ──────────────────────────────────────

export interface QualityCategory {
  /** 分类 key；null 语义 = "未分类"（后端归桶） */
  category: string | null;
  count: number;
}

export interface QualityDaily {
  date: string;
  feedback_count: number;
  like_count: number;
  dislike_count: number;
}

/** 质量归属维度下钻：单组（key="_unknown" = 无归属/消息已删，前端呈现"未知"） */
export interface QualityGroup {
  key: string;
  feedback_count: number;
  likes: number;
  dislikes: number;
  /** like/(like+dislike)，该组无评分行为 null */
  satisfaction_rate: number | null;
  resolved_count: number;
  /** resolved_count/feedback_count，无数据为 null */
  resolved_rate: number | null;
}

export interface QualityStats {
  total: number;
  likes: number;
  dislikes: number;
  /** like/(like+dislike)，无评分行为 null */
  satisfaction_rate: number | null;
  resolved_count: number;
  /** resolved_count/total，无数据为 null */
  resolved_rate: number | null;
  by_category: QualityCategory[];
  by_day: QualityDaily[];
  /** 仅请求 group_by 时返回：回显维度名 */
  dimension?: 'model' | 'agent';
  /** 仅请求 group_by 时返回：按归属维度分组的质量指标（按 feedback_count 降序） */
  groups?: QualityGroup[];
}

const QUALITY_BASE = '/api/v1/dashboard/quality';

/**
 * Fetch feedback quality aggregation (satisfaction / category mix / resolved / daily).
 * Global scope, bounded window (defaults to last 7 days).
 * @param params - Optional rating/category filter, window days, dimension grouping (model/agent)
 * @returns Quality summary with overall rates + category distribution + daily like/dislike
 */
export async function fetchQuality(
  params: {
    days?: number;
    rating?: 'like' | 'dislike';
    category?: string;
    group_by?: 'model' | 'agent';
  } = {},
): Promise<QualityStats> {
  const clean: Record<string, string | number> = {};
  if (params.days && params.days !== 7) clean.days = params.days;
  if (params.rating) clean.rating = params.rating;
  if (params.category) clean.category = params.category;
  if (params.group_by) clean.group_by = params.group_by;
  return request<QualityStats>(QUALITY_BASE, { params: clean });
}
