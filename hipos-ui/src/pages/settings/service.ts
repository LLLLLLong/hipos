import { request } from '@umijs/max';

export interface SettingsData {
  app_name: string;
  default_model: string;
  max_context_length: number;
  stream_enabled: boolean;
  temperature: number;
  rate_limit_per_min: number;
  guard_injection: boolean;
  guard_mask: boolean;
  audit_enabled: boolean;
  /** 会话成本预算上限：null/0 = 不限额；由后端 system_config.chat_budget_per_session 回填 */
  chat_budget_per_session: number | null;
}

export interface SettingsUpdateData {
  app_name?: string;
  default_model?: string;
  max_context_length?: number;
  stream_enabled?: boolean;
  temperature?: number;
  rate_limit_per_min?: number;
  guard_injection?: boolean;
  guard_mask?: boolean;
  audit_enabled?: boolean;
  chat_budget_per_session?: number | null;
}

export interface AboutInfo {
  name: string;
  version: string;
  commit: string;
  python: string;
  framework: string;
  frontend: string;
  description: string;
}

const API = '/api/v1';

/**
 * Fetch the current system settings.
 * @param options - 请求配置，如启动期传 `{ skipErrorHandler: true }` 静默拉取，失败由调用方兜底
 * @returns All system configuration values
 */
export async function fetchSettings(options?: {
  skipErrorHandler?: boolean;
}): Promise<SettingsData> {
  return request(`${API}/settings`, { ...options });
}

/**
 * Update one or more system settings.
 * @param data - Partial settings fields to update
 * @returns Updated full settings object
 */
export async function updateSettings(
  data: SettingsUpdateData,
): Promise<SettingsData> {
  return request(`${API}/settings`, { method: 'PUT', data });
}

/**
 * Fetch application version and environment information.
 * @returns App name, version, commit hash, and runtime info
 */
export async function fetchAbout(): Promise<AboutInfo> {
  return request(`${API}/settings/about`);
}

export interface ObservabilityComponent {
  name: string;
  key: string;
  installed: boolean;
  configured: boolean;
  status: 'healthy' | 'warning' | 'inactive';
  detail: string;
}

export interface ObservabilityStatus {
  overall_status: string;
  healthy_count: number;
  total_count: number;
  components: ObservabilityComponent[];
}

/**
 * Fetch observability component status (sentry, prometheus, etc.).
 * @returns Overall health status and per-component details
 */
export async function fetchObservability(): Promise<ObservabilityStatus> {
  return request(`${API}/settings/observability`);
}
