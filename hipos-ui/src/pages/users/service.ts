import { request } from '@umijs/max';

export interface UserItem {
  id: string;
  code: string;
  username: string;
  email: string;
  full_name: string;
  roles: string[];
  role_label: string;
  is_active: boolean;
  created_at: string;
  last_login: string;
}

export interface UserStats {
  total: number;
  active: number;
  today_new: number;
}

const API = '/api/v1/users';

/**
 * Fetch a paginated, searchable list of users.
 * @param search - Optional search keyword for username/email
 * @param page - Page number (1-based, default 1)
 * @param pageSize - Items per page (default 20)
 * @returns Paginated user list with total and total_pages
 */
export async function fetchUsers(search?: string, page = 1, pageSize = 20): Promise<{ items: UserItem[]; total: number; page: number; total_pages: number }> {
  const params: Record<string, string | number> = { page, page_size: pageSize };
  if (search) params.search = search;
  return request(API, { params });
}

/**
 * Fetch aggregate user statistics.
 * @returns Total, active, and today's new user counts
 */
export async function fetchUserStats(): Promise<UserStats> {
  return request(`${API}/stats`);
}

/**
 * Create a new user account.
 * @param data - User registration fields (username, email, password, full_name, role)
 * @returns Created user record
 */
export async function createUser(data: { username: string; email: string; password: string; full_name: string; role: string }): Promise<UserItem> {
  return request(API, { method: 'POST', data });
}

/**
 * Update user profile fields (full_name, email, password, active status).
 * @param id - User ID
 * @param data - Partial user fields to update
 * @returns Updated user record
 */
export async function updateUser(id: string, data: Partial<{ full_name: string; email: string; password: string; is_active: boolean }>): Promise<UserItem> {
  return request(`${API}/${id}`, { method: 'PUT', data });
}

/**
 * Assign one or more roles to a user.
 * @param id - User ID
 * @param roles - Array of role names to assign
 * @returns Updated user record
 */
export async function assignRoles(id: string, roles: string[]): Promise<UserItem> {
  return request(`${API}/${id}/roles`, { method: 'PUT', data: { roles } });
}

/**
 * Delete a user account.
 * @param id - User ID
 */
export async function deleteUser(id: string): Promise<void> {
  return request(`${API}/${id}`, { method: 'DELETE' });
}

/**
 * Batch-import user accounts.
 * @param users - Array of user registration objects
 * @returns Count of created users
 */
export async function importUsers(users: Array<{ username: string; full_name: string; email: string; password: string; role: string }>): Promise<{ created: number }> {
  return request(`${API}/import`, { method: 'POST', data: { users } });
}

/**
 * Reset a user's password to a new value.
 * @param id - User ID
 * @param password - New password
 * @returns Confirmation that password was reset
 */
export async function resetPassword(id: string, password: string): Promise<{ reset: boolean }> {
  return request(`${API}/${id}/reset-password`, { method: 'POST', data: { password } });
}
