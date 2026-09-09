import { request } from '@umijs/max';

export interface NotifItem {
  id: string;
  category: string;
  action: string;
  action_label: string;
  resource: string;
  detail: string;
  status: string;
  time: string;
  date: string;
  read: boolean;
  user_id: string;
}

export interface NotifListResult {
  items: NotifItem[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  unread: number;
  all_unread: number;
}

const API = '/api/v1/notifications';

/**
 * Fetch a paginated list of notifications with unread counts.
 * @param page - Page number (1-based, default 1)
 * @returns Notification list with page-level and global unread counts
 */
export async function fetchNotifs(page = 1): Promise<NotifListResult> {
  return request(API, { params: { page, page_size: 20 } });
}

/**
 * Mark a single notification as read.
 * @param id - Notification ID
 */
export async function markRead(id: string): Promise<void> {
  return request(`${API}/${id}/read`, { method: 'POST' });
}

/**
 * Mark all notifications as read.
 */
export async function markAllRead(): Promise<void> {
  return request(`${API}/read-all`, { method: 'POST' });
}
