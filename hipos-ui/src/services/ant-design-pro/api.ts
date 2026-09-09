// @ts-ignore
/* eslint-disable */
import { request } from '@umijs/max';

export async function currentUser(options?: { [key: string]: any }) {
  const data = await request<any>('/api/v1/auth/me', {
    method: 'GET',
    ...(options || {}),
  });
  return {
    data: {
      name: data.full_name || data.username,
      avatar: '',
      userid: data.user_id,
      email: data.email,
      access: data.roles?.includes('admin') ? 'admin' : 'user',
      roles: data.roles || [],
      permissions: data.permissions || [],
    } as API.CurrentUser,
  };
}

export async function outLogin(options?: { [key: string]: any }) {
  return request<Record<string, any>>('/api/v1/auth/logout', {
    method: 'POST',
    ...(options || {}),
  });
}

export async function login(body: API.LoginParams, options?: { [key: string]: any }) {
  const data = await request<any>('/api/v1/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    data: body,
    ...(options || {}),
  });
  return {
    status: 'ok',
    type: body.type || 'account',
    currentAuthority: data.roles?.includes('admin') ? 'admin' : 'user',
  } as API.LoginResult;
}
