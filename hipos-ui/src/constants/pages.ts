/**
 * 管理页元数据表 — 供 PageShell 面包屑与多页标签使用。
 * code 与 PageShell activeKey、Sidebar 菜单 code 一一对应。
 */
export interface PageMeta {
  /** 页面唯一标识（对应 Sidebar 菜单 code / PageShell activeKey） */
  code: string;
  /** 路由路径 */
  path: string;
  /** 中文页面标题 */
  name: string;
}

export const PAGES: PageMeta[] = [
  { code: 'dashboard', path: '/dashboard', name: '首页' },
  { code: 'usage', path: '/usage', name: '用量统计' },
  { code: 'skills', path: '/skills', name: '技能管理' },
  { code: 'connectors', path: '/connectors', name: '外部系统' },
  { code: 'models', path: '/models', name: '模型网关' },
  { code: 'documents', path: '/documents', name: '知识库' },
  { code: 'prompts', path: '/prompts', name: '提示词' },
  { code: 'agents', path: '/agents', name: '智能体' },
  { code: 'workflow', path: '/workflow', name: '工作流' },
  { code: 'permissions', path: '/permissions', name: '权限管理' },
  { code: 'users', path: '/users', name: '用户管理' },
  { code: 'settings', path: '/settings', name: '系统设置' },
  { code: 'doctor', path: '/doctor', name: '环境自检' },
  { code: 'audit', path: '/audit', name: '审计日志' },
  { code: 'menus', path: '/menus', name: '菜单管理' },
  { code: 'notifications', path: '/notifications', name: '通知' },
];

/** 按 code 索引的管理页元数据 */
export const PAGE_META: Record<string, PageMeta> = Object.fromEntries(
  PAGES.map((p): [string, PageMeta] => [p.code, p]),
);

/** 首页元数据（dashboard 标签固定不可关闭） */
export const DEFAULT_HOME: PageMeta = PAGE_META.dashboard;
