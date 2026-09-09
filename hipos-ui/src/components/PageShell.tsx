/**
 * PageShell — 统一页面壳组件。注入 --db-* CSS 变量 + shell 布局 + 响应式 Sidebar + main 内容区。
 * 各管理页面共享同一套布局，不再各自重复定义 root/shell/main/wrap 与侧边栏状态。
 */

import { Outlet, useLocation } from '@umijs/max';
import { createStyles } from 'antd-style';
import React, { useState } from 'react';
import TabsBar from '@/components/PageShell/TabsBar';
import Sidebar from '@/components/Sidebar';
import SidebarToggle from '@/components/SidebarToggle';
import { DEFAULT_HOME, PAGES } from '@/constants/pages';
import { FONT_FAMILY, PAGEC } from '@/styles/form-tokens';

/** 桌面侧栏折叠状态持久化 key（折叠偏好跨刷新/换页记忆） */
const COLLAPSE_KEY = 'hipos_sidebar_collapsed';

/* ── color tokens（统一引用 PAGEC，单一事实来源）── */
const C = PAGEC;

/** pathname → 页面 code：精确匹配优先，前缀匹配兜底（/workflow/xxx → workflow），未知回退首页 */
const codeFromPath = (pathname: string): string => {
  const exact = PAGES.find((p) => p.path === pathname);
  if (exact) return exact.code;
  const prefix = PAGES.find((p) => pathname.startsWith(`${p.path}/`));
  return prefix?.code ?? DEFAULT_HOME.code;
};

/** 全宽子页面路由前缀：内容不套 wrap 的 max-width/padding，直接铺满内容区（如流程设计器） */
const FULL_WIDTH_PREFIXES = ['/workflow/'];

/* ── styles ─────────────────────────────────────────────── */
const useStyles = createStyles(({ css }) => ({
  root: css`
    --db-bg:${C.background};--db-fg:${C.foreground};--db-card:${C.card};--db-card-fg:${C['card-foreground']};
    --db-primary:${C.primary};--db-primary-fg:${C['primary-foreground']};
    --db-secondary:${C.secondary};--db-secondary-fg:${C['secondary-foreground']};
    --db-muted:${C.muted};--db-muted-fg:${C['muted-foreground']};
    --db-accent:${C.accent};--db-accent-fg:${C['accent-foreground']};
    --db-destructive:${C.destructive};--db-destructive-fg:${C['destructive-foreground']};
    --db-border:${C.border};--db-input:${C.input};--db-ring:${C.ring};
    --db-chart1:${C.c1};--db-chart2:${C.c2};--db-chart3:${C.c3};--db-chart4:${C.c4};--db-chart5:${C.c5};
    --db-c1:${C.c1};--db-c2:${C.c2};--db-c3:${C.c3};--db-c4:${C.c4};--db-c5:${C.c5};
    --db-sidebar:${C.sidebar};--db-sidebar-fg:${C['sidebar-foreground']};
    --db-sidebar-primary:${C['sidebar-primary']};--db-sidebar-primary-fg:${C['sidebar-primary-foreground']};
    --db-sidebar-accent:${C['sidebar-accent']};--db-sidebar-accent-fg:${C['sidebar-accent-foreground']};
    --db-sidebar-border:${C['sidebar-border']};--db-sidebar-ring:${C['sidebar-ring']};
    --db-radius:1.2rem;--db-font:${FONT_FAMILY};
    font-family:var(--db-font);color:var(--db-fg);font-size:13px;line-height:1.4;
  `,
  shell: css`display:flex;height:100vh;overflow:hidden;`,
  main: css`flex:1;overflow:auto;background:var(--db-bg);`,
  wrap: css`max-width:1440px;margin:0 auto;padding:32px 40px 48px;@media(max-width:860px){padding:20px 14px 28px;max-width:100%;}`,
}));

/* ── component ──────────────────────────────────────────── */
type ActiveKey = React.ComponentProps<typeof Sidebar>['activeKey'];

interface PageShellProps {
  /** 页面 code；作为根布局（routes 父路由）时省略，改从当前 pathname 推导 */
  activeKey?: ActiveKey;
}

const PageShell: React.FC<PageShellProps> = ({ activeKey }) => {
  const { pathname } = useLocation();
  const resolvedKey = activeKey ?? codeFromPath(pathname);
  const { styles } = useStyles();
  const [sidebarVisible, setSidebarVisible] = useState(false);
  // 桌面侧栏折叠（260⇄68）：偏好持久化，读写一致失败回退展开态
  const [collapsed, setCollapsed] = useState<boolean>(() => {
    try {
      return localStorage.getItem(COLLAPSE_KEY) === '1';
    } catch {
      return false;
    }
  });
  const toggleCollapsed = () => {
    setCollapsed((prev) => {
      const next = !prev;
      try {
        localStorage.setItem(COLLAPSE_KEY, next ? '1' : '0');
      } catch {
        /* ignore */
      }
      return next;
    });
  };
  const isFullWidth = FULL_WIDTH_PREFIXES.some((p) => pathname.startsWith(p));
  return (
    <div className={styles.root}>
      <div className={styles.shell}>
        <Sidebar
          activeKey={resolvedKey}
          collapsed={collapsed}
          visible={sidebarVisible}
          onClose={() => setSidebarVisible(false)}
        />
        <SidebarToggle onClick={() => setSidebarVisible(true)} />
        <div className={styles.main}>
          <TabsBar
            activeKey={resolvedKey}
            collapsed={collapsed}
            onToggleCollapsed={toggleCollapsed}
          />
          {isFullWidth ? (
            <Outlet />
          ) : (
            <div className={styles.wrap}>
              <Outlet />
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

export default PageShell;
