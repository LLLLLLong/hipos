import { request } from '@umijs/max';

/**
 * Register a new user account.
 * @param data - Registration fields
 * @param data.username - Desired username
 * @param data.email - Email address
 * @param data.password - Account password
 * @param data.full_name - Optional display name
 * @returns Created user or success response
 */
export async function register(data: {
  username: string;
  email: string;
  password: string;
  full_name?: string;
}) {
  return request('/api/v1/auth/register', {
    method: 'POST',
    data,
  });
}
