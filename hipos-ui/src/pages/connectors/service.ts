import { request } from '@umijs/max';

export interface ConnectorItem {
  id: string;
  code: string;
  name: string;
  description: string;
  type: string;
  base_url: string;
  auth_type: string;
  auth_config: Record<string, unknown>;
  field_map: Record<string, unknown>;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface ConnectorListResult {
  items: ConnectorItem[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

/** 连接器调用记录（与后端 ConnectorCallRepository.to_dict 对齐）。 */
export interface ConnectorCall {
  id: string;
  connector_id: string;
  workflow_id: string | null;
  execution_id: string | null;
  /** success / failed / pending */
  status: string;
  request_payload: Record<string, unknown>;
  response_payload: unknown;
  http_status: number | null;
  error: string | null;
  duration_ms: number;
  /** 幂等键（幂等动作落库；失败重试复用它；非幂等为 null/缺省） */
  idempotency_key?: string | null;
  created_at: string;
}

export interface ConnectorCallListResult {
  items: ConnectorCall[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

// ── 调用异常台账 ──────────────────────────────────────

/** 跨连接器调用异常明细（失败/被拒合并单表）。在 ConnectorCall 基础上补连接器名与
 * 动作 code；status 字段区分行处置：failed 可勾选批量重试，denied 走「授权并重放」。 */
export interface FailedCall extends ConnectorCall {
  connector_name: string;
  action_code: string;
}

/** 批量重试逐条结果 + 汇总（ok=true 附回写后调用记录，ok=false 附固定错误文案）。 */
export interface BatchRetryResult {
  results: Array<{
    call_id: string;
    ok: boolean;
    error?: string;
    call?: ConnectorCall;
  }>;
  succeeded: number;
  failed: number;
  total: number;
}

/** 测试连接结果（任何 HTTP 响应视为连通；超时/不可达 ok=false + error）。 */
export interface ConnectorTestResult {
  ok: boolean;
  http_status: number | null;
  duration_ms: number;
  error: string;
}

const API = '/api/v1/connectors';

/**
 * 分页列出连接器。
 * @param params - 分页参数
 * @param params.keyword - 综合搜索词（后端 ilike 匹配编号/名称/描述）
 */
export async function fetchConnectors(params?: {
  keyword?: string;
  page?: number;
  page_size?: number;
}): Promise<ConnectorListResult> {
  return request(API, { params });
}

/**
 * 创建连接器。
 * @param data - 连接器配置字段
 */
export async function createConnector(
  data: Partial<ConnectorItem>,
): Promise<ConnectorItem> {
  return request(API, { method: 'POST', data });
}

/**
 * 更新连接器。
 * @param id - 连接器 id
 * @param data - 待更新字段
 */
export async function updateConnector(
  id: string,
  data: Partial<ConnectorItem>,
): Promise<ConnectorItem> {
  return request(`${API}/${id}`, { method: 'PUT', data });
}

/**
 * 删除连接器。
 * @param id - 连接器 id
 */
export async function deleteConnector(id: string): Promise<void> {
  return request(`${API}/${id}`, { method: 'DELETE' });
}

/**
 * 测试连接：GET 探测 base_url，验证地址 + 认证是否通（后端不落调用记录）。
 * @param id - 连接器 id
 */
export async function testConnector(id: string): Promise<ConnectorTestResult> {
  return request(`${API}/${id}/test`, { method: 'POST' });
}

/**
 * 分页拉取某连接器的调用历史。
 * @param id - 连接器 id
 * @param params - 分页参数
 */
export async function fetchConnectorCalls(
  id: string,
  params?: { page?: number; page_size?: number },
): Promise<ConnectorCallListResult> {
  return request(`${API}/${id}/calls`, { params });
}

/**
 * 重试一条失败调用（仅 status=failed 可重试；成功结果就地回写该记录）。
 * @param callId - 调用记录 id
 */
export async function retryCall(callId: string): Promise<ConnectorCall> {
  return request(`${API}/calls/${callId}/retry`, { method: 'POST' });
}

/**
 * 拉取跨连接器调用异常台账（失败+被拒合并，分页、按创建时间倒序）。
 * 行内以 status 区分：failed 可勾选批量重试；denied 走「授权并重放」。
 * @param params - 分页参数
 */
export async function fetchAnomalyCalls(params?: {
  page?: number;
  page_size?: number;
}): Promise<{
  items: FailedCall[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}> {
  return request(`${API}/anomalies/calls`, { params });
}

/**
 * 批量重试失败调用（顺序逐条，单条失败不中断整批）。
 * @param callIds - 待重试调用 id 列表（1~100）
 */
export async function batchRetryCalls(
  callIds: string[],
): Promise<BatchRetryResult> {
  return request(`${API}/calls/batch-retry`, {
    method: 'POST',
    data: { call_ids: callIds },
  });
}

// ── 业务动作目录 ─────────────────────────────────────────

/** 动作入参契约项（params_schema 条目：name/type/required/description）。 */
export interface ConnectorActionParam {
  name: string;
  type: string;
  required?: boolean;
  description?: string;
}

/** 连接器业务动作（语义化调用替代裸拼 REST，与后端 to_dict 对齐）。 */
export interface ConnectorActionItem {
  id: string;
  connector_id: string;
  /** 全局唯一的语义编号，如 create_ticket */
  code: string;
  name: string;
  description: string;
  /** GET / POST / PUT / PATCH / DELETE */
  method: string;
  /** 动作路径，支持 {参数名} 占位由入参值替换 */
  path: string;
  params_schema: ConnectorActionParam[];
  /** read（只读）/ write（写）/ destructive（破坏性） */
  danger: string;
  /** 幂等标记：重复执行结果一致（供后续幂等层使用） */
  idempotent: boolean;
  output_fields: unknown;
  is_active: boolean;
  created_at: string;
}

export interface ConnectorActionListResult {
  items: ConnectorActionItem[];
  total: number;
}

/**
 * 拉取某连接器的动作清单。
 * @param connectorId - 连接器 id
 */
export async function fetchConnectorActions(
  connectorId: string,
): Promise<ConnectorActionListResult> {
  return request(`${API}/${connectorId}/actions`);
}

/**
 * 创建连接器动作。
 * @param connectorId - 连接器 id
 * @param data - 动作契约字段
 */
export async function createConnectorAction(
  connectorId: string,
  data: Partial<ConnectorActionItem>,
): Promise<ConnectorActionItem> {
  return request(`${API}/${connectorId}/actions`, { method: 'POST', data });
}

/**
 * 更新连接器动作（非空字段；code 冲突 409）。
 * @param actionId - 动作 id
 * @param data - 待更新字段
 */
export async function updateConnectorAction(
  actionId: string,
  data: Partial<ConnectorActionItem>,
): Promise<ConnectorActionItem> {
  return request(`${API}/actions/${actionId}`, { method: 'PUT', data });
}

/**
 * 删除连接器动作（存量调用记录保留，action_id 由后端 FK 置空）。
 * @param actionId - 动作 id
 */
export async function deleteConnectorAction(
  actionId: string,
): Promise<{ deleted: boolean; id: string }> {
  return request(`${API}/actions/${actionId}`, { method: 'DELETE' });
}

// ── 流程动作授权 + 被拒对账 ─────────────────────────────

/** 流程动作授权行（动作管理弹窗 grant 子区，join 流程名展示）。 */
export interface ConnectorGrant {
  id: string;
  workflow_id: string;
  connector_id: string;
  action_code: string;
  /** read / write / destructive（≥ 动作 danger 才放行） */
  max_danger: string;
  workflow_name: string;
  created_at: string;
}

/**
 * 拉取某动作的全部流程授权（动作管理弹窗 grant 子区）。
 * @param actionId - 动作 id
 */
export async function fetchActionGrants(
  actionId: string,
): Promise<{ items: ConnectorGrant[]; total: number }> {
  return request(`${API}/actions/${actionId}/grants`);
}

/**
 * upsert 一条流程授权（同 workflow/connector/action 已存在则刷新 max_danger）。
 * @param actionId - 动作 id
 * @param data - workflow_id + max_danger（danger 上限）
 */
export async function createActionGrant(
  actionId: string,
  data: { workflow_id: string; max_danger: string },
): Promise<ConnectorGrant> {
  return request(`${API}/actions/${actionId}/grants`, {
    method: 'POST',
    data,
  });
}

/**
 * 撤销一条流程授权（回退默认只读）。
 * @param grantId - 授权 id
 */
export async function deleteActionGrant(
  grantId: string,
): Promise<{ deleted: boolean; id: string }> {
  return request(`${API}/grants/${grantId}`, { method: 'DELETE' });
}

/**
 * 授权被拒调用并重放（upsert grant 持久生效后原地重跑）。
 * @param callId - 被拒调用记录 id（仅 status=denied）
 */
export async function replayDeniedCall(
  callId: string,
): Promise<ConnectorCall & { grant_id?: string }> {
  return request(`${API}/calls/${callId}/denied-replay`, { method: 'POST' });
}
