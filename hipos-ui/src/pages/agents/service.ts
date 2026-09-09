import { request } from '@umijs/max';

export interface AgentItem {
  id: string;
  code: string;
  name: string;
  icon: string;
  description: string;
  tools: string[];
  model: string;
  gradient: string;
  status: 'running' | 'idle' | 'error';
  status_label: string;
  today_calls: number;
  today_tokens: number;
  avg_latency_ms: number;
  success_rate: number;
}

/** 服务端分页响应：items 为当页数据，total 为过滤命中全量 */
export interface AgentPage {
  items: AgentItem[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface AgentStats {
  active_agents: number;
  today_calls: number;
  avg_latency_ms: number;
  total_tokens: number;
}

export interface AgentLog {
  id: string;
  task_id: string;
  status: string;
  status_label: string;
  iterations: number;
  result: string;
  created_at: string;
  agent: string;
}

export interface DailyTrend {
  date: string;
  calls: number;
}

export interface ToolUsage {
  name: string;
  description: string;
  today_calls: number;
}

const API = '/api/v1/agent/monitor';

/**
 * Fetch a page of configured agents with status and metrics, optionally filtered by keyword.
 * @param params - { q } fuzzy keyword matching name/code/description/model; { page, page_size } pagination
 * @returns Server-side paginated { items, total, page, page_size, total_pages }
 */
export async function fetchAgents(params?: {
  q?: string;
  page?: number;
  page_size?: number;
}): Promise<AgentPage> {
  return request(`${API}/agents`, { params });
}

/**
 * Fetch aggregate agent monitoring statistics.
 * @returns Active agent count, today's calls, avg latency, and total tokens
 */
export async function fetchAgentStats(): Promise<AgentStats> {
  return request(`${API}/stats`);
}

/**
 * Fetch recent agent execution logs.
 * @returns List of agent execution log entries
 */
export async function fetchAgentLogs(): Promise<AgentLog[]> {
  return request(`${API}/logs`);
}

/**
 * Fetch daily agent call trends for charts.
 * @returns Daily trend data with date and call count pairs
 */
export async function fetchAgentTrends(): Promise<{ daily: DailyTrend[] }> {
  return request(`${API}/trends`);
}

/**
 * Fetch per-tool usage statistics across all agents.
 * @returns List of tools with call counts, duration, and success rates
 */
export async function fetchToolsUsage(): Promise<ToolUsage[]> {
  return request(`${API}/tools-usage`);
}

/**
 * Create a new agent definition.
 * @param data - Agent definition (name, description, model, tools, icon, gradient)
 * @returns Created agent record
 */
export async function createAgent(data: {
  name: string;
  description: string;
  model: string;
  tools: string[];
  icon: string;
  gradient: string;
}): Promise<AgentItem> {
  return request(`${API}/agents`, { method: 'POST', data });
}

/**
 * Update an existing agent definition.
 * @param id - Agent ID
 * @param data - Partial agent fields to update
 * @returns Updated agent record
 */
export async function updateAgent(
  id: string,
  data: Partial<{
    name: string;
    description: string;
    model: string;
    tools: string[];
    icon: string;
    gradient: string;
  }>,
): Promise<AgentItem> {
  return request(`${API}/agents/${id}`, { method: 'PUT', data });
}

/**
 * Delete an agent definition.
 * @param id - Agent ID
 */
export async function deleteAgent(id: string): Promise<void> {
  return request(`${API}/agents/${id}`, { method: 'DELETE' });
}

/**
 * Execute an agent with an optional user input.
 * @param agentId - Agent ID to execute
 * @param userInput - Optional user input text to pass to the agent
 * @returns Task ID and initial status
 */
export async function executeAgent(
  agentId: string,
  userInput?: string,
): Promise<{ task_id: string; status: string }> {
  return request(`${API}/agents/${agentId}/run`, {
    method: 'POST',
    data: { user_input: userInput },
  });
}

/**
 * Stop a running agent execution.
 * @param agentId - Agent ID to stop
 * @returns Stop confirmation status
 */
export async function stopAgent(agentId: string): Promise<{ status: string }> {
  return request(`${API}/agents/${agentId}/stop`, { method: 'POST' });
}
