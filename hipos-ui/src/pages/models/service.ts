import { request } from '@umijs/max';

export interface ModelItem {
  id: string;
  code: string;
  name: string;
  provider: string;
  pricing: string;
  context_window: number;
  today_calls?: number;
  today_tokens?: number;
  today_cost?: number;
  avg_latency_ms?: number;
  is_custom?: boolean;
  is_active?: boolean;
  api_base_url?: string;
  priority?: number;
}

export interface ModelStats {
  today: {
    calls: number;
    tokens: number;
    cost: number;
    avg_latency_ms: number;
  };
  by_model: Array<{
    model: string;
    calls: number;
    tokens: number;
    cost: number;
  }>;
}

export interface RouteConfig {
  smart_route: boolean;
  failover: boolean;
  route_rules?: { simple: string; default: string; complex: string };
  /** 故障降级链：{ 主模型: 备用模型 }，EnhancedGateway 按链依次切换 */
  fallback_chain?: Record<string, string>;
}

const API = '/api/v1/models';

/**
 * Fetch configured model providers with usage metrics.
 * 不传 params → 全量（顶层仅 models/total/default，供下拉/批量等全量消费方）；
 * 传 { page, page_size } → 服务端分页，追加 page/page_size/total_pages。
 * @param params - 可选 { page, page_size } 分页参数（页码 1 起，page_size ≤ 100）
 * @returns Model list with total count, default model name, and pagination keys when paged
 */
export async function fetchModels(params?: {
  page?: number;
  page_size?: number;
}): Promise<{
  models: ModelItem[];
  total: number;
  default: string;
  page?: number;
  page_size?: number;
  total_pages?: number;
}> {
  return request(API, { params });
}

/**
 * Fetch aggregated usage statistics for all models.
 * @returns Today's call/token/cost totals and per-model breakdown
 */
export async function fetchModelStats(): Promise<ModelStats> {
  return request(`${API}/stats`);
}

/**
 * Fetch the current smart-routing configuration.
 * @returns Route configuration with smart-route and failover flags
 */
export async function fetchRouteConfig(): Promise<RouteConfig> {
  return request(`${API}/config`);
}

/**
 * Update the smart-routing configuration.
 * @param data - Partial route configuration to merge
 * @returns Updated route configuration
 */
export async function saveRouteConfig(
  data: Partial<RouteConfig>,
): Promise<RouteConfig> {
  return request(`${API}/config`, { method: 'PUT', data });
}

/**
 * Send a test prompt to a specific model and measure latency/tokens.
 * @param model - Model name to test
 * @param prompt - Test prompt text
 * @returns Test result with latency, output, tokens, and optional error
 */
export async function testModel(
  model: string,
  prompt: string,
): Promise<{
  model: string;
  latency_ms: number;
  output: string;
  tokens: number;
  error?: string;
}> {
  return request(`${API}/test`, { method: 'POST', data: { model, prompt } });
}

/**
 * Create a new custom model configuration.
 * @param data - Model configuration fields (name, provider, api_base_url, etc.)
 * @returns Created model record
 */
export async function createModel(
  data: Record<string, unknown>,
): Promise<Record<string, unknown>> {
  return request(API, { method: 'POST', data });
}

/**
 * Update an existing model configuration.
 * @param id - Model ID
 * @param data - Fields to update
 * @returns Updated model record
 */
export async function updateModel(
  id: string,
  data: Record<string, unknown>,
): Promise<Record<string, unknown>> {
  return request(`${API}/${id}`, { method: 'PUT', data });
}

/**
 * Delete a model configuration.
 * @param id - Model ID
 */
export async function deleteModel(id: string): Promise<void> {
  return request(`${API}/${id}`, { method: 'DELETE' });
}
