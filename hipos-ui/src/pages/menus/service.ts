import { request } from '@umijs/max';

export interface MenuItem {
  id: string;
  serial: string;
  code: string;
  name: string;
  path: string;
  icon: string;
  /** "0"=顶级哨兵，否则为父菜单 id 的 uuid 字符串 */
  parent_id: string;
  /** 祖先链（含哨兵不含自身），如 "0" 或 "0,<父id>" */
  parent_ids: string;
  sort_order: number;
  is_active: boolean;
}

const API = '/api/v1/menus';

/** 拉取菜单列表（按 sort_order 排序，驱动侧边栏） */
export async function fetchMenus(): Promise<MenuItem[]> {
  return request(API);
}

/** 创建菜单 */
export async function createMenu(data: Partial<MenuItem>): Promise<MenuItem> {
  return request(API, { method: 'POST', data });
}

/** 更新菜单（按 code 定位） */
export async function updateMenu(
  code: string,
  data: Partial<MenuItem>,
): Promise<MenuItem> {
  return request(`${API}/${code}`, { method: 'PUT', data });
}

/** 删除菜单 */
export async function deleteMenu(code: string): Promise<void> {
  return request(`${API}/${code}`, { method: 'DELETE' });
}

/** 批量排序：传入有序 code 数组，重写 sort_order */
export async function reorderMenus(codes: string[]): Promise<MenuItem[]> {
  return request(`${API}/reorder`, { method: 'POST', data: { codes } });
}
