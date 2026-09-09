import { request } from '@umijs/max';

export interface ApiKeyItem {
  id: string;
  name: string;
  key_prefix: string;
  scopes: string;
  is_active: boolean;
  expires_at: string | null;
  last_used_at: string | null;
  created_at: string;
}

export interface ApiKeyCreateResult {
  id: string;
  name: string;
  key: string;
  key_prefix: string;
  scopes: string;
  expires_at: string | null;
  created_at: string;
  message: string;
}

const API = '/api/v1';

export async function fetchApiKeys(): Promise<ApiKeyItem[]> {
  return request(`${API}/api-keys`);
}

export async function createApiKey(
  name: string,
  scopes = 'chat:read,chat:write',
): Promise<ApiKeyCreateResult> {
  return request(`${API}/api-keys`, { method: 'POST', data: { name, scopes } });
}

export async function deleteApiKey(id: string): Promise<void> {
  return request(`${API}/api-keys/${id}`, { method: 'DELETE' });
}

export interface ApiKeyScopesUpdate {
  id: string;
  scopes: string;
}

export async function updateApiKeyScopes(
  id: string,
  scopes: string,
): Promise<ApiKeyScopesUpdate> {
  return request(`${API}/api-keys/${id}/scopes`, {
    method: 'PATCH',
    data: { scopes },
  });
}
