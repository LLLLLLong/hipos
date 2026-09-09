import { request } from '@umijs/max';

export interface SkillItem {
  id: string;
  code: string;
  name: string;
  version: string;
  description: string;
  when_to_use?: string;
  type: string;
  author: string;
  installed: boolean;
  variables?: Array<{ name: string; type?: string; enabled: boolean }>;
}

export interface SkillListResult {
  skills: SkillItem[];
  total: number;
  /** 分页信息：仅当请求携带 page/page_size 时才由后端返回（无参全量请求无此键） */
  page?: number;
  page_size?: number;
  total_pages?: number;
}

export interface SkillDetail {
  id?: string;
  name: string;
  version: string;
  description: string;
  when_to_use?: string;
  type?: string;
  system: string;
  few_shots: Array<{ user: string; assistant: string }>;
  variables: Array<{
    name: string;
    type?: string;
    default?: string;
    description?: string;
  }>;
}

export interface SkillStats {
  installed: number;
  total: number;
  official: number;
  community: number;
  today_executions: number;
}

const API = '/api/v1/skills';

/**
 * Fetch available skills (installed and marketplace), optionally filtered by keyword / start state.
 * @param params - Optional query params; `q` matches name/code/description/type/author,
 *                 `installed` filters by start state; pass `page` + `page_size` to paginate
 *                 server-side. No params → full list (dropdowns / export consumers rely on it).
 * @returns Skill list with total count; page/page_size/total_pages only present when paged
 */
export async function fetchSkills(params?: {
  q?: string;
  installed?: boolean;
  page?: number;
  page_size?: number;
}): Promise<SkillListResult> {
  return request(API, { params });
}

/**
 * Fetch the full definition of a single skill, including system prompt and few-shots.
 * @param id - Skill id (skill_id)
 * @returns Skill detail with system prompt, few-shots, and variables
 */
export async function fetchSkill(id: string): Promise<SkillDetail> {
  return request(`${API}/${id}`);
}

export interface SkillExportResult {
  filename: string;
  content: string;
}

/**
 * Export a single skill as standard SKILL.md text (re-importable).
 * @param id - Skill id (skill_id)
 * @returns { filename, content } where content is the SKILL.md markdown text
 */
export async function fetchSkillExport(id: string): Promise<SkillExportResult> {
  return request(`${API}/${id}/export`);
}

/**
 * Fetch skill stats overview (total / installed / official / community).
 * @returns Stats mapping: field name to count
 */
export async function fetchStats(): Promise<SkillStats> {
  return request(`${API}/stats`);
}

/**
 * Import a skill from a SKILL.md / YAML file.
 * @param file - Uploaded skill definition file
 * @returns Imported skill item
 */
export async function importSkill(file: File): Promise<SkillItem> {
  const fd = new FormData();
  fd.append('file', file);
  return request(`${API}/import`, { method: 'POST', data: fd });
}

/**
 * Install a skill from the marketplace.
 * @param name - Skill name to install
 * @returns Installation confirmation
 */
export async function installSkill(
  name: string,
): Promise<{ installed: boolean }> {
  return request(`${API}/${name}/install`, { method: 'POST' });
}

/**
 * Create a new custom skill.
 * @param data - Skill definition (name, description, type, system_prompt, variables)
 * @returns Created skill item
 */
export async function createSkill(data: {
  name: string;
  description: string;
  when_to_use?: string;
  type: string;
  system_prompt: string;
  variables: Array<{ name: string; type: string; enabled: boolean }>;
  few_shots: Array<{ user: string; assistant: string }>;
}): Promise<SkillItem> {
  return request(API, { method: 'POST', data });
}

/**
 * Update an existing skill definition.
 * @param name - Skill name
 * @param data - Updated skill fields
 * @returns Updated skill item
 */
export async function updateSkill(
  name: string,
  data: {
    name: string;
    description: string;
    when_to_use?: string;
    type: string;
    system_prompt: string;
    variables: Array<{ name: string; type: string; enabled: boolean }>;
    few_shots: Array<{ user: string; assistant: string }>;
  },
): Promise<SkillItem> {
  return request(`${API}/${name}`, { method: 'PUT', data });
}

/**
 * Delete a skill.
 * @param name - Skill name
 */
export async function deleteSkill(name: string): Promise<void> {
  return request(`${API}/${name}`, { method: 'DELETE' });
}
