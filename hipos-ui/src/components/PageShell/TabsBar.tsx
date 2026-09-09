/**
 * TabsBar — PageShell 顶部条：面包屑 + 多页标签。
 * 已打开页面记录在 localStorage（hipos_pages_tabs），刷新后保留；dashboard 标签固定不可关闭。
 */
import {
  ClearOutlined,
  CloseOutlined,
  EllipsisOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  ReloadOutlined,
  SwitcherOutlined,
} from '@ant-design/icons';
import { history, useModel } from '@umijs/max';
import type { MenuProps } from 'antd';
import { Breadcrumb, Dropdown } from 'antd';
import { createStyles } from 'antd-style';
import React, { useEffect, useState } from 'react';
import type { PageMeta } from '@/constants/pages';
import { DEFAULT_HOME, PAGE_META } from '@/constants/pages';
import { FONT_FAMILY } from '@/styles/form-tokens';
import UserMenu from './UserMenu';

const STORAGE_KEY = 'hipos_pages_tabs';
const MAX_TABS = 20;

interface TabsBarProps {
  activeKey: string;
  /** 桌面侧栏是否处于折叠窄栏态（决定切换钮图标方向） */
  collapsed: boolean;
  /** 点击切换侧栏折叠/展开 */
  onToggleCollapsed: () => void;
}

const isPageMeta = (v: unknown): v is PageMeta =>
  !!v &&
  typeof v === 'object' &&
  typeof (v as PageMeta).code === 'string' &&
  typeof (v as PageMeta).path === 'string' &&
  typeof (v as PageMeta).name === 'string';

const loadTabs = (): PageMeta[] => {
  let list: PageMeta[];
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    const parsed: unknown = raw ? JSON.parse(raw) : [];
    // 只保留仍存在的页面，剔除已删除/改名的历史标签（防点击 404）
    list = Array.isArray(parsed)
      ? parsed.filter(
          (v): v is PageMeta => isPageMeta(v) && v.code in PAGE_META,
        )
      : [];
  } catch {
    list = [];
  }
  // dashboard 固定标签始终存在
  if (!list.some((t) => t.code === DEFAULT_HOME.code))
    list.unshift(DEFAULT_HOME);
  return list;
};

const persistTabs = (list: PageMeta[]) => {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(list));
  } catch {
    /* ignore */
  }
};

/* ── styles ─────────────────────────────────────────────── */
const useStyles = createStyles(({ css }) => ({
  bar: css`
    position:sticky;top:0;z-index:30;border-bottom:1px solid var(--db-border);
    /* 不加 backdrop-filter：它会为该栏的 fixed/absolute 后代建立 containing block，
       使 UserMenu 弹窗相对本栏而非视口定位 → 不居中。背景已 94% 不透明，无需毛玻璃。 */
    background:color-mix(in srgb,var(--db-bg) 94%,transparent);
  `,
  topRow: css`
    display:flex;align-items:center;padding:5px 32px 0 20px;
    /* 左 20px 与下方标签条(innerTabs)同缘，折叠钮不至于比标签更右突 */
    @media(max-width:860px){padding:5px 14px 0;}
  `,
  /* 侧栏折叠切换钮：crumbs 前最左；小屏走抽屉模式(汉堡)故隐藏 */
  collapser: css`
    display:grid;place-items:center;width:30px;height:30px;margin-right:10px;flex-shrink:0;
    border:1px solid transparent;border-radius:9px;background:transparent;color:var(--db-muted-fg);
    font-size:15px;cursor:pointer;transition:background .14s,color .14s;
    &:hover{background:color-mix(in srgb,var(--db-muted) 60%,transparent);color:var(--db-fg);}
    @media(max-width:860px){display:none;}
  `,
  inner: css`
    max-width:1280px;flex-shrink:0;
  `,
  crumbs: css`
    display:flex;align-items:center;height:38px;font-size:11px;color:var(--db-muted-fg);
  `,
  bc: css`
    display:flex;align-items:center;
    :global(.ant-breadcrumb){font-size:11px;line-height:20px;color:var(--db-muted-fg);}
    :global(.ant-breadcrumb-separator){color:color-mix(in srgb,var(--db-muted-fg) 55%,transparent);margin-inline:6px;}
    :global(.ant-breadcrumb-link){color:var(--db-muted-fg);transition:color .14s;}
    :global(.ant-breadcrumb-link:hover){color:var(--db-primary);}
    :global(li:last-child .ant-breadcrumb-link){color:var(--db-fg);font-weight:600;}
    :global(li:last-child .ant-breadcrumb-link:hover){color:var(--db-fg);}
  `,
  tabs: css`
    display:flex;align-items:center;border-top:1px solid var(--db-border);
  `,
  innerTabs: css`
    display:flex;align-items:center;gap:4px;max-width:1280px;min-width:0;
    padding:6px 20px 8px;overflow-x:auto;
    @media(max-width:860px){padding:6px 14px 8px;max-width:100%;}
    &::-webkit-scrollbar{height:0;}scrollbar-width:none;-ms-overflow-style:none;
  `,
  tab: css`
    display:inline-flex;align-items:center;gap:6px;flex-shrink:0;padding:3px 6px 3px 10px;
    border:1px solid transparent;border-radius:9px;background:transparent;color:var(--db-muted-fg);
    font:12px ${FONT_FAMILY};cursor:pointer;transition:background .14s,color .14s;
    &:hover{background:color-mix(in srgb,var(--db-muted) 60%,transparent);color:var(--db-fg);}
  `,
  tabActive: css`
    color:var(--db-primary);font-weight:600;
    background:color-mix(in srgb,var(--db-primary) 8%,transparent);
  `,
  tabClose: css`
    display:grid;place-items:center;width:16px;height:16px;padding:0;border:0;border-radius:5px;
    background:transparent;color:inherit;font:12px/1 ${FONT_FAMILY};cursor:pointer;transition:background .14s;
    &:hover{background:color-mix(in srgb,var(--db-muted-fg) 22%,transparent);}
  `,
  // 最右操作区：margin-left:auto 顶到标签行右缘（标签溢出滚动时不随内容滚走）
  tabActions: css`
    margin-left:auto;flex-shrink:0;display:grid;place-items:center;padding:6px 20px 8px 2px;
  `,
  more: css`
    display:grid;place-items:center;width:26px;height:26px;padding:0;border:0;border-radius:8px;
    background:transparent;color:var(--db-muted-fg);font-size:15px;cursor:pointer;transition:background .14s,color .14s;
    &:hover{background:color-mix(in srgb,var(--db-muted) 60%,transparent);color:var(--db-fg);}
  `,
}));

/* ── component ──────────────────────────────────────────── */
const TabsBar: React.FC<TabsBarProps> = ({
  activeKey,
  collapsed,
  onToggleCollapsed,
}) => {
  const { styles } = useStyles();
  const { initialState } = useModel('@@initialState');
  const user = initialState?.currentUser;
  // 标签可见性：管理员全保留；普通用户仅保留有 menu:{code} 权限的标签，dashboard 固定
  const isAdmin = user?.access === 'admin';
  const perms: string[] = user?.permissions || [];
  const [tabs, setTabs] = useState<PageMeta[]>(() =>
    isAdmin
      ? loadTabs()
      : loadTabs().filter(
          (t) =>
            t.code === DEFAULT_HOME.code || perms.includes(`menu:${t.code}`),
        ),
  );
  const meta = PAGE_META[activeKey];

  // 进入页面：当前页加入标签（去重，普通用户无 menu 权限的页面不加入）；
  // 超上限淘汰最旧（dashboard 固定保留）
  useEffect(() => {
    if (!meta) return;
    if (!isAdmin && !perms.includes(`menu:${meta.code}`)) return;
    setTabs((prev) => {
      if (prev.some((t) => t.code === meta.code)) return prev;
      const next = [...prev, meta];
      if (next.length <= MAX_TABS) return next;
      const homeIdx = next.findIndex((t) => t.code === DEFAULT_HOME.code);
      const evictable =
        homeIdx >= 0 ? next.filter((_, i) => i !== homeIdx) : next;
      const drop = new Set(
        evictable.slice(0, next.length - MAX_TABS).map((t) => t.code),
      );
      return next.filter((t) => !drop.has(t.code));
    });
  }, [meta]);

  // 持久化
  useEffect(() => {
    persistTabs(tabs);
  }, [tabs]);

  const handleTabClick = (path: string) => {
    if (path !== history.location.pathname) history.push(path);
  };

  const handleTabClose = (code: string) => {
    const idx = tabs.findIndex((t) => t.code === code);
    if (idx < 0) return;
    const next = tabs.filter((t) => t.code !== code);
    setTabs(next);
    // 同步落盘：路由跳转会重挂载 TabsBar，须保证重挂载读取到的是删除后的数据
    persistTabs(next);
    // 关闭的是当前激活标签 → 跳右侧相邻（无则左侧）；标签全关时回首页
    if (code === activeKey) {
      if (next.length === 0) {
        history.push(DEFAULT_HOME.path);
      } else {
        history.push(next[Math.min(idx, next.length - 1)].path);
      }
    }
  };

  // dashboard 固定不可关：据此决定批量关闭各项的可用性
  const activeIsHome = activeKey === DEFAULT_HOME.code;
  const closableCount = tabs.filter((t) => t.code !== DEFAULT_HOME.code).length;
  const othersCount = tabs.filter(
    (t) => t.code !== DEFAULT_HOME.code && t.code !== activeKey,
  ).length;

  const menuItems: MenuProps['items'] = [
    { key: 'refresh', label: '刷新', icon: <ReloadOutlined /> },
    { type: 'divider' },
    {
      key: 'closeCurrent',
      label: '关闭当前',
      icon: <CloseOutlined />,
      disabled: activeIsHome,
    },
    {
      key: 'closeOthers',
      label: '关闭其他',
      icon: <SwitcherOutlined />,
      disabled: othersCount === 0,
    },
    {
      key: 'closeAll',
      label: '关闭全部',
      icon: <ClearOutlined />,
      disabled: closableCount === 0,
    },
  ];

  const handleMenuClick: MenuProps['onClick'] = ({ key }) => {
    // 刷新：整页重载（标签已持久化 localStorage，重载后保留）
    if (key === 'refresh') {
      window.location.reload();
      return;
    }
    if (key === 'closeCurrent') {
      handleTabClose(activeKey);
      return;
    }
    if (key === 'closeOthers') {
      const next = tabs.filter(
        (t) => t.code === DEFAULT_HOME.code || t.code === activeKey,
      );
      setTabs(next);
      persistTabs(next);
      return;
    }
    // closeAll：仅保留固定 dashboard；当前非首页则回首页
    const next = tabs.filter((t) => t.code === DEFAULT_HOME.code);
    setTabs(next);
    persistTabs(next);
    if (!activeIsHome) history.push(DEFAULT_HOME.path);
  };

  return (
    <div className={styles.bar}>
      <div className={styles.topRow}>
        {/* 桌面侧栏折叠切换：展开态显「收窄」，折叠态显「展开」；小屏隐藏(用 SidebarToggle 汉堡) */}
        <button
          type="button"
          className={styles.collapser}
          onClick={onToggleCollapsed}
          aria-label={collapsed ? '展开侧边栏' : '折叠侧边栏'}
          title={collapsed ? '展开侧边栏' : '折叠侧边栏'}
        >
          {collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
        </button>
        <div className={styles.inner}>
          <div className={styles.crumbs}>
            <div className={styles.bc}>
              <Breadcrumb
                separator="/"
                items={
                  activeKey === DEFAULT_HOME.code
                    ? [{ title: DEFAULT_HOME.name }]
                    : [
                        {
                          title: DEFAULT_HOME.name,
                          onClick: () => history.push(DEFAULT_HOME.path),
                        },
                        { title: meta?.name ?? activeKey },
                      ]
                }
              />
            </div>
          </div>
        </div>
        {/* 用户菜单：margin-left:auto 由 UserMenu root 提供，推到视口最右 */}
        <UserMenu />
      </div>
      <div className={styles.tabs}>
        <div className={styles.innerTabs}>
          {tabs.map((t) => {
            const active = t.code === activeKey;
            return (
              <div
                key={t.code}
                className={`${styles.tab}${active ? ` ${styles.tabActive}` : ''}`}
                onClick={() => handleTabClick(t.path)}
              >
                <span>{t.name}</span>
                {t.code !== DEFAULT_HOME.code && (
                  <button
                    type="button"
                    className={styles.tabClose}
                    aria-label={`关闭${t.name}`}
                    onClick={(e) => {
                      e.stopPropagation();
                      handleTabClose(t.code);
                    }}
                  >
                    ×
                  </button>
                )}
              </div>
            );
          })}
        </div>
        {/* 标签批量操作（刷新/关闭当前/关闭其他/关闭全部），固定最右不随标签滚动 */}
        <div className={styles.tabActions}>
          <Dropdown
            menu={{ items: menuItems, onClick: handleMenuClick }}
            trigger={['click']}
            placement="bottomRight"
          >
            <button
              type="button"
              className={styles.more}
              aria-label="标签操作"
              title="标签操作"
            >
              <EllipsisOutlined />
            </button>
          </Dropdown>
        </div>
      </div>
    </div>
  );
};

export default TabsBar;
