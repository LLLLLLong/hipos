import { request } from '@umijs/max';

export interface PromptItem {
  name: string;
  code: string;
  version: string;
  description: string;
  variables: Array<{ name: string; type: string }>;
  updated: string;
  type: string;
  is_active: boolean;
}

export interface PromptDetail extends PromptItem {
  system: string;
  few_shots: Array<{ user: string; assistant: string }>;
}

const API = '/api/v1/prompts';

export interface PromptListResult {
  templates: PromptItem[];
  total: number;
  /** 分页信息：仅当请求携带 page/page_size 时才由后端返回（无参全量请求无此键） */
  page?: number;
  page_size?: number;
  total_pages?: number;
}

/**
 * Fetch prompt templates, optionally filtered by keyword / type and paginated.
 * @param params - Optional query params; `q` matches name/description, `type` filters
 *                 by template type; pass `page` + `page_size` to paginate server-side.
 *                 No params → full list (PropertyPanel dropdown relies on it).
 * @returns Prompt list with total count; page/page_size/total_pages only present when paged
 */
export async function fetchPrompts(params?: {
  q?: string;
  type?: string;
  page?: number;
  page_size?: number;
}): Promise<PromptListResult> {
  return request(API, { params });
}

/**
 * Fetch the full content of a single prompt template.
 * @param name - Prompt template name
 * @returns Prompt detail including system text and few-shots
 */
export async function fetchPrompt(name: string): Promise<PromptDetail> {
  return request(`${API}/${name}`);
}

/**
 * Create a new prompt template.
 * @param data - Prompt definition (name, description, version, system, few_shots, variables)
 * @returns Created prompt detail
 */
export async function createPrompt(data: {
  name: string;
  description: string;
  version: string;
  type?: string;
  system: string;
  few_shots: Array<{ user: string; assistant: string }>;
  variables: Array<{ name: string; type: string }>;
}): Promise<PromptDetail> {
  return request(API, { method: 'POST', data });
}

/**
 * Update an existing prompt template.
 * @param name - Prompt template name
 * @param data - Updated prompt fields
 * @returns Updated prompt detail
 */
export async function updatePrompt(
  name: string,
  data: {
    name: string;
    description: string;
    version: string;
    type?: string;
    system: string;
    few_shots: Array<{ user: string; assistant: string }>;
    variables: Array<{ name: string; type: string }>;
  },
): Promise<PromptDetail> {
  return request(`${API}/${name}`, { method: 'PUT', data });
}

/**
 * Delete a prompt template.
 * @param name - Prompt template name
 */
export async function deletePrompt(name: string): Promise<void> {
  return request(`${API}/${name}`, { method: 'DELETE' });
}

/**
 * Toggle prompt template active status.
 * @param name - Prompt template name
 * @param isActive - Target active status
 */
export async function togglePrompt(
  name: string,
  isActive: boolean,
): Promise<PromptDetail> {
  return request(`${API}/${name}`, {
    method: 'PUT',
    data: { name, is_active: isActive },
  });
}

/**
 * Batch-import prompt templates from a YAML string.
 * @param yaml - YAML content containing one or more prompt definitions
 * @returns Counts of created and skipped templates
 */
export async function importPrompts(
  yaml: string,
): Promise<{ created: number; skipped: number }> {
  return request(`${API}/import`, { method: 'POST', data: { yaml } });
}
