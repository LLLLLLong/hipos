/** 工作流 API */
import { request } from '@umijs/max';

export interface WorkflowItem {
  id: string;
  code: string;
  name: string;
  description: string;
  flow_definition: any;
  status: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

const API = '/api/v1/workflows';

export async function fetchWorkflows(params?: {
  q?: string;
  page?: number;
  page_size?: number;
}): Promise<{
  items: WorkflowItem[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}> {
  return request(API, { params });
}

export async function fetchWorkflow(id: string): Promise<WorkflowItem> {
  return request(`${API}/${id}`);
}

export async function createWorkflow(data: {
  name: string;
  description?: string;
}): Promise<WorkflowItem> {
  return request(API, { method: 'POST', data });
}

export async function updateWorkflow(
  id: string,
  data: {
    name?: string;
    description?: string;
    flow_definition?: any;
    status?: string;
    is_active?: boolean;
  },
): Promise<WorkflowItem> {
  return request(`${API}/${id}`, { method: 'PUT', data });
}

export async function deleteWorkflow(id: string): Promise<void> {
  return request(`${API}/${id}`, { method: 'DELETE' });
}

export async function fetchWorkflowStats(): Promise<{
  total: number;
  draft: number;
  active: number;
  disabled: number;
}> {
  return request(`${API}/stats`);
}

export interface WorkflowExecutionItem {
  id: string;
  workflow_id: string;
  user_id: string | null;
  status: 'success' | 'error' | 'awaiting' | string;
  inputs: Record<string, unknown>;
  output: string;
  steps: Array<Record<string, unknown>>;
  duration_ms: number;
  cost: number;
  total_tokens: number;
  error: string | null;
  /** awaiting 挂起元数据（mode/prompt/ref/outputs，供挂起卡片与审批弹窗） */
  pending_info?: AwaitingNodeInfo | null;
  created_at: string;
}

/** 人工断点挂起信息 —— 后端 execution.awaiting_node / execution.pending_info 对齐 */
export interface AwaitingNodeInfo {
  /** 挂起来源：node=画布 awaiting 断点；connector_action=连接器动作授权待审 */
  kind?: 'node' | 'connector_action' | string;
  node_id?: string;
  mode?: 'approval' | 'input' | string;
  prompt?: string;
  ref?: string;
  outputs?: Array<{ name: string; type?: string }>;
  label?: string;
  /** connector_action 待审补充：连接器/动作身份与分级，供授权弹窗展示 */
  connector_id?: string;
  connector_name?: string;
  action_code?: string;
  danger?: string;
}

export async function fetchWorkflowExecutions(
  id: string,
  params?: { page?: number; page_size?: number },
): Promise<{
  items: WorkflowExecutionItem[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}> {
  return request(`${API}/${id}/executions`, { params });
}

export interface WorkflowRunResult {
  workflow_id?: string;
  execution_id?: string;
  /** awaiting=挂起待人工审批（无 error）；缺省视为终态 */
  status?: string;
  output: string;
  steps: Array<Record<string, unknown>>;
  awaiting_node?: AwaitingNodeInfo | null;
  error?: string | null;
}

export async function runWorkflow(
  id: string,
  inputs?: Record<string, unknown>,
): Promise<WorkflowRunResult> {
  return request(`${API}/${id}/run`, {
    method: 'POST',
    data: { inputs: inputs || {} },
  });
}

/** 人工断点续跑：approve=通过（可带注入值）/ reject=拒绝中止。返回同 runWorkflow 结构 */
export async function resumeWorkflowExecution(
  executionId: string,
  data: {
    decision: 'approve' | 'reject';
    inputs?: Record<string, unknown>;
  },
): Promise<WorkflowRunResult> {
  return request(`${API}/executions/${executionId}/resume`, {
    method: 'POST',
    data: {
      decision: data.decision,
      ...(data.decision === 'approve' && data.inputs
        ? { inputs: data.inputs }
        : {}),
    },
  });
}
