/**
 * Sidebar — 共享侧边栏组件。品牌、导航，所有页面统一使用。
 * 用户菜单已迁移至 PageShell/UserMenu（顶部条右侧）。
 * 菜单来自 GET /api/v1/menus 扁平数据，按 parent_id 组树：有子=分组（可折叠），
 * 无子=跳转按钮；权限按 menu:{code} 递归裁剪。
 */
import { history, request, useModel } from '@umijs/max';
import { Popover, Tooltip } from 'antd';
import { createStyles } from 'antd-style';
import React, { useEffect, useMemo, useState } from 'react';
import { FONT_FAMILY, PAGEC } from '@/styles/form-tokens';
import { renderIcon } from './icons';

/** flyout 面板在 body portal 内，取不到 --db-* 变量，故用 PAGEC 常量直写颜色 */
const C = PAGEC;

const svg = (w: number, h: number, sw: number, c: React.ReactElement) => (
  <svg
    aria-hidden
    width={w}
    height={h}
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth={sw}
    strokeLinecap="round"
    strokeLinejoin="round"
  >
    {c}
  </svg>
);

/* ── nav data ──────────────────────────────────────────── */
const TOP_PARENT = '0';

interface NavItem {
  id: string;
  code: string;
  name: string;
  path: string;
  icon: string;
  parent_id: string;
  parent_ids: string;
  sort_order: number;
  is_active: boolean;
}

interface NavNode extends NavItem {
  children: NavNode[];
}

/** 扁平菜单 → 树（根=parent_id 顶级哨兵，每层按 sort_order 排）。 */
function buildNavNodes(items: NavItem[]): NavNode[] {
  const byParent = new Map<string, NavItem[]>();
  for (const it of items) {
    const list = byParent.get(it.parent_id);
    if (list) list.push(it);
    else byParent.set(it.parent_id, [it]);
  }
  const toNodes = (parentId: string): NavNode[] => {
    const list = byParent.get(parentId) ?? [];
    list.sort(
      (a, b) => a.sort_order - b.sort_order || a.code.localeCompare(b.code),
    );
    return list.map((it) => ({ ...it, children: toNodes(it.id) }));
  };
  return toNodes(TOP_PARENT);
}

/** 返回 activeKey 所在路径节点（含自身），供默认展开祖先分组。 */
function findPath(nodes: NavNode[], code: string): NavNode[] | null {
  for (const n of nodes) {
    if (n.code === code) return [n];
    const sub = findPath(n.children, code);
    if (sub) return [n, ...sub];
  }
  return null;
}

interface Props {
  activeKey: string;
  /** 桌面折叠窄栏态（260⇄68）。≤860px 走抽屉，不受此影响 */
  collapsed?: boolean;
  /** 小屏（≤860px）时是否以抽屉形式展开侧边栏 */
  visible?: boolean;
  /** 收起侧边栏抽屉：点击遮罩、关闭按钮或任一导航项时调用 */
  onClose?: () => void;
}

/* ── styles ────────────────────────────────────────────── */
const useStyles = createStyles(({ css }) => ({
  sidebar: css`
    width:260px;min-width:260px;height:100vh;background:var(--db-sidebar);
    border-right:1px solid var(--db-sidebar-border);display:flex;flex-direction:column;overflow:hidden;
    /* 折叠宽度过渡：rail 收窄无 transform 等价物（整行布局须让位给 main），按 accordion 类例外用 width；
       280ms 强 ease-out 收敛，与 nav 内容 160ms 交叉淡出同速相协；reduced-motion 下瞬时切换 */
    transition:width .28s cubic-bezier(0.23,1,0.32,1);
    @media(prefers-reduced-motion:reduce){transition:none;}
    @media(max-width:860px){display:none;position:fixed;inset:0 0 0 0;z-index:60;width:100%;min-width:100%;}
  `,
  rail: css`width:68px;min-width:68px;`,
  sidebarVisible: css`@media(max-width:860px){display:flex!important;}`,
  /* 抽屉遮罩 — 仅小屏展开时显示，点击收起 */
  mask: css`
    position:fixed;inset:0;z-index:50;background:color-mix(in srgb,var(--db-fg) 30%,transparent);
    @media(min-width:861px){display:none;}
  `,
  /* 抽屉内关闭按钮 — 仅小屏显示 */
  brandClose: css`
    position:absolute;right:12px;top:50%;transform:translateY(-50%);
    display:grid;place-items:center;width:26px;height:26px;border:0;border-radius:8px;
    background:transparent;color:var(--db-muted-fg);cursor:pointer;
    @media(min-width:861px){display:none;}
    /* hover 底基于 sidebar-fg 透明混色：白底呈浅灰，chatbot 暗色下自动反白可见 */
    &:hover{background:color-mix(in srgb,var(--db-sidebar-fg) 8%,transparent);}
  `,
  brand: css`height:56px;padding:14px 16px;display:flex;align-items:center;gap:10px;flex-shrink:0;position:relative;
    &::after{content:'';position:absolute;bottom:0;left:16px;right:16px;height:1px;background:linear-gradient(to right,var(--db-sidebar-border),transparent);}
  `,
  brandLogo: css`width:36px;height:36px;border-radius:50%;background:linear-gradient(135deg,var(--db-primary),var(--db-chart4));display:grid;place-items:center;color:var(--db-primary-fg);font-size:15px;font-weight:600;line-height:1;`,
  brandText: css`display:flex;flex-direction:column;gap:2px;`,
  brandName: css`font-size:13px;font-weight:600;line-height:1.2;`,
  brandSub: css`font-size:12px;color:var(--db-muted-fg);line-height:1.2;`,
  nav: css`
    padding:4px 10px 8px;display:grid;grid-template-columns:1fr;
    /* 展开树与 rail 图标层叠同一格，rail 切换时 opacity 交叉淡出，宽度收缩不再伴随内容瞬切；
       列宽固定 1fr：auto 列会被标签撑宽，令 rail 图标在超宽轨道内「居中」而实际偏离容器中心 */
  `,
  /* 内容层：展开态树(A) 与 折叠态 rail(B) 永远同挂 DOM、同格叠放；hidden 层 opacity0+visibility:hidden
     （visibility 延迟切换使淡出可过渡、且不可聚焦/hover），避免拆层重挂载的「闪没」。
     overflow:hidden+min-width:0：grid item 默认 min-width:auto 按内容撑宽，须归零避免层溢出窄栏 */
  layer: css`
    grid-area:1/1;display:flex;flex-direction:column;gap:2px;min-width:0;overflow:hidden;
    transition:opacity .16s ease-out;
    @media(prefers-reduced-motion:reduce){transition:none;}
  `,
  layerHidden: css`
    opacity:0;visibility:hidden;
    transition:opacity .16s ease-out,visibility 0s linear .16s;
    @media(prefers-reduced-motion:reduce){transition:none;}
  `,
  navScroll: css`
    flex:1;overflow-y:auto;
    &::-webkit-scrollbar{width:0;height:0;}
    scrollbar-width:none;
    -ms-overflow-style:none;
  `,
  navItem: css`
    display:flex;align-items:center;gap:11px;width:100%;padding:9px 11px;border:0;border-radius:10px;
    background:transparent;color:var(--db-sidebar-fg);font:13px ${FONT_FAMILY};text-align:left;cursor:pointer;
    transition:background .14s,color .14s;
    /* hover 底基于 sidebar-fg 透明混色：白底呈浅灰，chatbot 暗色下自动反白可见 */
    &:hover{background:color-mix(in srgb,var(--db-sidebar-fg) 8%,transparent);}
  `,
  navItemActive: css`
    background:color-mix(in srgb, var(--db-primary) 8%, transparent);font-weight:600;color:var(--db-primary);
    border-left:3px solid var(--db-primary);padding-left:8px;
    &:hover{background:color-mix(in srgb, var(--db-primary) 8%, transparent);}
  `,
  /* 分组标题行：仅展示/折叠层级，不跳转 */
  navGroup: css`
    display:flex;align-items:center;gap:11px;width:100%;padding:9px 11px;border:0;border-radius:10px;
    background:transparent;color:var(--db-sidebar-fg);font:600 13px ${FONT_FAMILY};text-align:left;cursor:pointer;
    transition:background .14s,color .14s;
    /* hover 底基于 sidebar-fg 透明混色：白底呈浅灰，chatbot 暗色下自动反白可见 */
    &:hover{background:color-mix(in srgb,var(--db-sidebar-fg) 8%,transparent);}
  `,
  navCaret: css`
    flex:none;width:14px;height:14px;display:grid;place-items:center;color:var(--db-muted-fg);
    transition:transform .16s;
    &.open{transform:rotate(180deg);}
  `,
  /* 分组下子项容器：左侧缩进 + 竖向树线 */
  navSub: css`
    display:flex;flex-direction:column;gap:2px;margin:2px 0 2px 8px;padding-left:10px;
    border-left:1px solid var(--db-sidebar-border);
  `,
  navIcon: css`width:18px;height:18px;flex-shrink:0;color:var(--db-sidebar-fg);`,
  navIconActive: css`color:var(--db-primary);`,
  navLabel: css`flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;`,
  /* ── 折叠窄栏（rail）样式：collapsed 时叠加 ── */
  railBrand: css`justify-content:center;padding:14px 0;`,
  railItem: css`
    /* flex-start + 左距 13px = 22px 图标在 48px 内容区居中的偏移（稳态视觉与 justify-center 等价），
       但展开过渡中图标不随容器加宽而横向漂移，与展开层图标原位交叉淡出，比居中切换平滑 */
    justify-content:flex-start;padding:9px 0 9px 13px;
    /* 68px 窄栏难容 3px 左条+居中图标，激活改用填充 pill + 蓝图标表达 */
  `,
  railItemActive: css`
    background:color-mix(in srgb, var(--db-primary) 12%, transparent);color:var(--db-primary);font-weight:600;
    &:hover{background:color-mix(in srgb, var(--db-primary) 12%, transparent);}
  `,
  /* rail 图标 22px（比展开态 18px 大，窄栏辨识优先） */
  railIcon: css`width:22px;height:22px;flex-shrink:0;display:grid;place-items:center;color:var(--db-sidebar-fg);`,
  railIconActive: css`color:var(--db-primary);`,
  /* ── flyout 面板（Popover 弹到 body，--db-* 取不到，故用 PAGEC 常量直写）── */
  flyList: css`width:204px;padding:2px;`,
  flyRow: css`
    display:flex;align-items:center;gap:9px;width:100%;padding:7px 9px;border:0;border-radius:8px;
    background:transparent;color:${C['muted-foreground']};font:12px ${FONT_FAMILY};text-align:left;cursor:pointer;
    transition:background .14s;
    &:hover{background:${C.muted};}
  `,
  flyRowActive: css`
    background:${C.accent};color:${C.primary};font-weight:600;
    &:hover{background:${C.accent};}
  `,
  flyRowGroup: css`
    display:flex;align-items:center;gap:9px;width:100%;padding:7px 9px;border:0;border-radius:8px;
    background:transparent;color:${C.foreground};font:600 12px ${FONT_FAMILY};text-align:left;cursor:pointer;
    transition:background .14s;
    &:hover{background:${C.muted};}
  `,
  flyCaret: css`
    flex:none;width:12px;height:12px;display:grid;place-items:center;color:${C['muted-foreground']};
    transition:transform .16s;
    &.open{transform:rotate(180deg);}
  `,
  flySub: css`
    display:flex;flex-direction:column;margin:2px 0 2px 8px;padding-left:9px;border-left:1px solid ${C.border};
  `,
  flyIcon: css`width:16px;height:16px;flex-shrink:0;color:${C['muted-foreground']};`,
  flyIconActive: css`color:${C.primary};`,
  flyLabel: css`flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;`,
}));

/* ── flyout 面板：折叠窄栏 hover 分组时在右侧弹出子项，支持多级分组缩进 ── */
const FlyoutPanel: React.FC<{
  nodes: NavNode[];
  activeKey: string;
  onNavigate: (path: string) => void;
}> = ({ nodes, activeKey, onNavigate }) => {
  const { styles } = useStyles();
  const [openCodes, setOpenCodes] = useState<Set<string>>(() => new Set());
  const toggleGroup = (code: string) =>
    setOpenCodes((prev) => {
      const next = new Set(prev);
      if (next.has(code)) next.delete(code);
      else next.add(code);
      return next;
    });
  const renderRows = (list: NavNode[]): React.ReactNode[] =>
    list.map((n) => {
      // 子分组：标题可点击展开/收起子树
      if (n.children.length > 0) {
        const open = openCodes.has(n.code);
        return (
          <div key={n.code}>
            <button
              type="button"
              className={styles.flyRowGroup}
              onClick={() => toggleGroup(n.code)}
            >
              <span className={styles.flyIcon}>{renderIcon(n.icon, 16)}</span>
              <span className={styles.flyLabel}>{n.name}</span>
              <span className={`${styles.flyCaret}${open ? ' open' : ''}`}>
                {svg(12, 12, 2, <path d="M6 9l6 6 6-6" />)}
              </span>
            </button>
            {open && (
              <div className={styles.flySub}>{renderRows(n.children)}</div>
            )}
          </div>
        );
      }
      const ac = n.code === activeKey;
      return (
        <button
          key={n.code}
          type="button"
          className={`${styles.flyRow}${ac ? ` ${styles.flyRowActive}` : ''}`}
          onClick={() => onNavigate(n.path)}
        >
          <span
            className={`${styles.flyIcon}${ac ? ` ${styles.flyIconActive}` : ''}`}
          >
            {renderIcon(n.icon, 16)}
          </span>
          <span className={styles.flyLabel}>{n.name}</span>
        </button>
      );
    });
  return <div className={styles.flyList}>{renderRows(nodes)}</div>;
};

const Sidebar: React.FC<Props> = ({
  activeKey,
  collapsed = false,
  visible = false,
  onClose,
}) => {
  const { styles } = useStyles();
  const { initialState } = useModel('@@initialState');
  const user = initialState?.currentUser;
  // 菜单权限过滤：管理员全部显示，普通用户按 permissions 的 menu: 前缀过滤
  const perms: string[] = user?.permissions || [];
  const isAdmin = user?.access === 'admin';

  // DB 驱动导航：菜单只以 menus 表数据为准，无内置兜底
  const [nav, setNav] = useState<NavItem[]>([]);
  const [navLoading, setNavLoading] = useState(true);
  useEffect(() => {
    let cancelled = false;
    request('/api/v1/menus')
      .then((data: NavItem[] | { menus?: NavItem[] }) => {
        if (cancelled) return;
        const list = Array.isArray(data) ? data : data?.menus || [];
        setNav(
          list.map((m) => ({
            id: m.id,
            code: m.code,
            name: m.name,
            path: m.path,
            icon: m.icon || m.code,
            parent_id: m.parent_id,
            parent_ids: m.parent_ids,
            sort_order: m.sort_order ?? 0,
            is_active: m.is_active !== false,
          })),
        );
      })
      .catch(() => {
        /* 拉取失败：侧边栏保持空态，不展示任何非 DB 数据 */
      })
      .finally(() => {
        if (!cancelled) setNavLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // 全量树（含不可见节点），随后按权限递归裁剪
  const navTree = useMemo(() => buildNavNodes(nav), [nav]);

  // 分组展开状态：默认只展开包含 activeKey 的路径分组
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set());
  useEffect(() => {
    const path = findPath(navTree, activeKey);
    const codes = path ? path.slice(0, -1).map((n) => n.code) : [];
    if (codes.length === 0) return;
    setExpanded((prev) => {
      const missing = codes.filter((c) => !prev.has(c));
      if (missing.length === 0) return prev;
      const next = new Set(prev);
      for (const c of missing) next.add(c);
      return next;
    });
  }, [activeKey, navTree]);

  const canShow = (n: NavNode): boolean => {
    if (!n.is_active) return false;
    return perms.length === 0 || isAdmin
      ? true
      : perms.includes(`menu:${n.code}`);
  };

  /** 递归裁剪：自身不可见→整组隐藏；仅剩自身→有 path 降级叶子，纯分组不渲染。 */
  const prune = (n: NavNode): NavNode | null => {
    if (!canShow(n)) return null;
    const children = n.children
      .map(prune)
      .filter((c): c is NavNode => Boolean(c));
    if (children.length > 0) return { ...n, children };
    return n.path ? { ...n, children: [] } : null;
  };

  const visibleTree = navTree
    .map(prune)
    .filter((n): n is NavNode => Boolean(n));

  const renderNodes = (nodes: NavNode[]): React.ReactNode[] =>
    nodes.map((node) => {
      const ac = node.code === activeKey;
      // 叶子：跳转按钮（样式与旧版一致）
      if (node.children.length === 0) {
        return (
          <button
            key={node.code}
            type="button"
            className={`${styles.navItem}${ac ? ` ${styles.navItemActive}` : ''}`}
            onClick={() => {
              history.push(node.path);
              onClose?.();
            }}
          >
            <span
              className={`${styles.navIcon}${ac ? ` ${styles.navIconActive}` : ''}`}
            >
              {renderIcon(node.icon, 18)}
            </span>
            <span className={styles.navLabel}>{node.name}</span>
          </button>
        );
      }
      // 分组：标题行展示层级，点击展开/收起，不跳转
      const open = expanded.has(node.code);
      return (
        <div key={node.code}>
          <button
            type="button"
            className={styles.navGroup}
            aria-expanded={open}
            onClick={() =>
              setExpanded((prev) => {
                const next = new Set(prev);
                if (next.has(node.code)) next.delete(node.code);
                else next.add(node.code);
                return next;
              })
            }
          >
            <span className={styles.navIcon}>{renderIcon(node.icon, 18)}</span>
            <span className={styles.navLabel}>{node.name}</span>
            <span className={`${styles.navCaret}${open ? ' open' : ''}`}>
              {svg(14, 14, 2, <path d="M6 9l6 6 6-6" />)}
            </span>
          </button>
          {open && (
            <div className={styles.navSub}>{renderNodes(node.children)}</div>
          )}
        </div>
      );
    });

  /* ── 折叠窄栏（rail）逻辑：仅桌面 ≥861px 生效，小屏抽屉恒为全宽 ── */
  const [isDesktop, setIsDesktop] = useState<boolean>(
    () =>
      typeof window === 'undefined' ||
      window.matchMedia('(min-width:861px)').matches,
  );
  useEffect(() => {
    const mq = window.matchMedia('(min-width:861px)');
    const onChange = () => setIsDesktop(mq.matches);
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);
  const rail = collapsed && isDesktop;

  // hover 中的分组 flyout（同一时刻至多一个）
  const [flyOpen, setFlyOpen] = useState<string | null>(null);

  /** 子树内是否含激活页：折叠时子项不可见，激活指示转移到其父分组图标 */
  const hasActiveInside = (nodes: NavNode[]): boolean =>
    nodes.some((n) => n.code === activeKey || hasActiveInside(n.children));

  const closeFly = () => setFlyOpen(null);

  const renderRail = (nodes: NavNode[]): React.ReactNode[] =>
    nodes.map((node) => {
      const isGroup = node.children.length > 0;
      const isActive = isGroup
        ? hasActiveInside(node.children)
        : node.code === activeKey;
      const btnClass = `${styles.navItem} ${styles.railItem}${
        isActive ? ` ${styles.railItemActive}` : ''
      }`;
      const icon = (
        <span
          className={`${styles.railIcon}${
            isActive ? ` ${styles.railIconActive}` : ''
          }`}
        >
          {renderIcon(node.icon, 22)}
        </span>
      );
      // 叶子：图标 + hover tooltip 名称
      if (!isGroup) {
        return (
          <Tooltip
            key={node.code}
            title={node.name}
            placement="right"
            mouseEnterDelay={0.15}
          >
            <button
              type="button"
              className={btnClass}
              aria-label={node.name}
              onClick={() => {
                closeFly();
                history.push(node.path);
                onClose?.();
              }}
            >
              {icon}
            </button>
          </Tooltip>
        );
      }
      // 分组：hover 弹出 flyout 列子项；其内含激活页时图标同步高亮
      return (
        <Popover
          key={node.code}
          trigger="hover"
          placement="rightTop"
          mouseEnterDelay={0.18}
          mouseLeaveDelay={0.1}
          open={rail && flyOpen === node.code}
          onOpenChange={(open) => setFlyOpen(open ? node.code : null)}
          styles={{ content: { padding: 6 } }}
          content={
            <FlyoutPanel
              nodes={node.children}
              activeKey={activeKey}
              onNavigate={(path) => {
                closeFly();
                history.push(path);
                onClose?.();
              }}
            />
          }
        >
          <button type="button" className={btnClass} aria-label={node.name}>
            {icon}
          </button>
        </Popover>
      );
    });

  return (
    <>
      {/* 小屏抽屉遮罩 */}
      {visible && <div className={styles.mask} onClick={onClose} />}
      <aside
        className={`${styles.sidebar}${rail ? ` ${styles.rail}` : ''}${
          visible ? ` ${styles.sidebarVisible}` : ''
        }`}
      >
        {/* 品牌：窄栏只留 H 标（居中） */}
        <div className={`${styles.brand}${rail ? ` ${styles.railBrand}` : ''}`}>
          <div className={styles.brandLogo}>H</div>
          {!rail && (
            <div className={styles.brandText}>
              <span className={styles.brandName}>
                {initialState?.appName ?? 'Hipos AI'}
              </span>
              <span className={styles.brandSub}>全栈 AI 开发平台</span>
            </div>
          )}
          {visible && (
            <button
              type="button"
              className={styles.brandClose}
              onClick={onClose}
              aria-label="关闭菜单"
            >
              <svg
                width="14"
                height="14"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
              >
                <line x1="18" y1="6" x2="6" y2="18" />
                <line x1="6" y1="6" x2="18" y2="18" />
              </svg>
            </button>
          )}
        </div>

        {/* 导航：展开树(A) 与 rail 图标层(B) 常驻叠放，rail 切换时 opacity 交叉淡出——
            文字随宽度收缩同步溶解，而非瞬切重挂载。A 负责撑起导航高度，B 叠其上调 tooltip/flyout */}
        <div className={styles.navScroll}>
          <nav className={styles.nav}>
            <div
              className={`${styles.layer}${rail ? ` ${styles.layerHidden}` : ''}`}
              aria-hidden={rail}
            >
              {navLoading && nav.length === 0 ? (
                <div
                  style={{ padding: '12px 16px', fontSize: 12, opacity: 0.55 }}
                >
                  加载中…
                </div>
              ) : (
                renderNodes(visibleTree)
              )}
            </div>
            <div
              className={`${styles.layer}${
                rail ? '' : ` ${styles.layerHidden}`
              }`}
              aria-hidden={!rail}
            >
              {renderRail(visibleTree)}
            </div>
          </nav>
        </div>
      </aside>
    </>
  );
};

export default Sidebar;
