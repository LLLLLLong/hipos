import { request } from '@umijs/max';

export interface RoleItem {
  id: string;
  code: string;
  name: string;
  description: string;
  user_count: number;
  permissions: string[];
}

export interface PermissionDef {
  code: string;
  serial: string;
  description: string;
}

export interface PermissionsMatrix {
  permissions: PermissionDef[];
  roles: string[];
  matrix: Record<string, Record<string, boolean>>;
  total_roles: number;
  total_permissions: number;
}

export interface PermissionsSummary {
  total_roles: number;
  total_permissions: number;
  total_users_with_roles: number;
  admin_count: number;
}

const API = '/api/v1/permissions';

/**
 * Fetch the full role-permission matrix (roles x permissions).
 * @returns Matrix with permission definitions, roles, and boolean mapping
 */
export async function fetchMatrix(): Promise<PermissionsMatrix> {
  return request(API);
}

/**
 * Fetch all roles with their assigned permissions and user counts.
 * @returns List of roles with permission arrays
 */
export async function fetchRoles(): Promise<RoleItem[]> {
  return request(`${API}/roles`);
}

/**
 * Create a new role with assigned permissions.
 * @param data - Role definition (name, description, permissions array)
 * @returns Created role record
 */
export async function createRole(data: { name: string; description: string; permissions: string[] }): Promise<RoleItem> {
  return request(`${API}/roles`, { method: 'POST', data });
}

/**
 * Update role metadata and permissions.
 * @param id - Role ID
 * @param data - Updated role fields
 * @returns Updated role record
 */
export async function updateRole(id: string, data: { name: string; description: string; permissions: string[] }): Promise<RoleItem> {
  return request(`${API}/roles/${id}`, { method: 'PUT', data });
}

/**
 * Update only the permissions array for a specific role.
 * @param id - Role ID
 * @param permissions - New array of permission codes
 * @returns Updated permissions and cache refresh status
 */
export async function updateRolePermissions(id: string, permissions: string[]): Promise<{ permissions: string[]; cache_refreshed: boolean }> {
  return request(`${API}/roles/${id}/permissions`, { method: 'PUT', data: { permissions } });
}

/**
 * Delete a role.
 * @param id - Role ID
 */
export async function deleteRole(id: string): Promise<void> {
  return request(`${API}/roles/${id}`, { method: 'DELETE' });
}

/**
 * Fetch a summary of permissions system state.
 * @returns Total roles, permissions, users with roles, and admin count
 */
export async function fetchSummary(): Promise<PermissionsSummary> {
  return request(`${API}/summary`);
}

/**
 * Force-refresh the permissions cache.
 * @returns Cache refresh status and number of roles reloaded
 */
export async function refreshCache(): Promise<{ status: string; roles_loaded: number }> {
  return request(`${API}/refresh`, { method: 'POST' });
}
