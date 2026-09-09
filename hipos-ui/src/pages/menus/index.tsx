/** 菜单管理 —— 侧边栏菜单数据驱动增删改/排序/启停；支持 parent 多级层级。
 * 路由: /menus。code 关联页面 activeKey 与 menu:code 可见性权限；树按 DFS 平铺，
 * 上移/下移为同父兄弟交换，删除有子节点时前端拦截提示。
 */

import { ConfigProvider, Popover, Switch } from 'antd';
import { createStyles } from 'antd-style';
import React, { useState } from 'react';
import {
  CancelButton,
  Chip,
  confirmDelete,
  EmptyRow,
  FormField,
  PageHeader,
  Panel,
  PrimaryButton,
  SelectInput,
  TextInput,
} from '@/components';
import ModalShell from '@/components/ModalShell';
import { MENU_ICONS, renderIcon } from '@/components/Sidebar/icons';
import { useAppMessage, useAppModal } from '@/infra/useAppMessage';
import { ColorTokens, FONT_FAMILY } from '@/styles/form-tokens';
import type { MenuItem } from './service';
import {
  createMenu,
  deleteMenu,
  fetchMenus,
  reorderMenus,
  updateMenu,
} from './service';

/** 行内 SVG 包装，供表格图标预览与按钮图标共用。 */
const svg = (w: number, h: number, sw: number, c: React.ReactNode) => (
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

/* ── 层级工具 ─────────────────────────────────────────── */

const TOP_PARENT = '0'; // parent_id 顶级哨兵（"0" 非 UUID，故用字符串列）

interface TreeRow {
  m: MenuItem;
  depth: number;
  parent: MenuItem | null;
}

/** parent_id → 子菜单（每层按 sort_order 排序），供建树/移动定位同父兄弟。 */
function buildGroups(menus: MenuItem[]): Map<string, MenuItem[]> {
  const groups = new Map<string, MenuItem[]>();
  for (const m of menus) {
    const list = groups.get(m.parent_id);
    if (list) list.push(m);
    else groups.set(m.parent_id, [m]);
  }
  for (const list of groups.values()) {
    list.sort(
      (a, b) => a.sort_order - b.sort_order || a.code.localeCompare(b.code),
    );
  }
  return groups;
}

/** 组树为 DFS 平铺行（含层级深度与父信息），列表全量展示不切分树序。 */
function buildRows(
  menus: MenuItem[],
  groups: Map<string, MenuItem[]>,
): TreeRow[] {
  const byId = new Map<string, MenuItem>(menus.map((m) => [m.id, m] as const));
  const rows: TreeRow[] = [];
  const walk = (parentId: string, depth: number) => {
    for (const m of groups.get(parentId) ?? []) {
      rows.push({ m, depth, parent: byId.get(m.parent_id) ?? null });
      walk(m.id, depth + 1);
    }
  };
  walk(TOP_PARENT, 0);
  return rows;
}

/** 收集 rootId 及整棵子树的 id，编辑时排除（自身/子孙不可作自己的父）。 */
function collectSubtreeIds(
  groups: Map<string, MenuItem[]>,
  rootId: string,
): Set<string> {
  const out = new Set<string>([rootId]);
  const walk = (pid: string) => {
    for (const c of groups.get(pid) ?? []) {
      if (out.has(c.id)) continue;
      out.add(c.id);
      walk(c.id);
    }
  };
  walk(rootId);
  return out;
}

/** 按 swap 重排某父下兄弟后，输出完整 DFS code 全序（子块随父整体移动）。 */
function buildOrderedCodes(
  groups: Map<string, MenuItem[]>,
  swap?: { parentId: string; codes: string[] },
): string[] {
  const out: string[] = [];
  const walk = (pid: string) => {
    let children = groups.get(pid) ?? [];
    if (swap && swap.parentId === pid) {
      const byCode = new Map<string, MenuItem>(
        children.map((c) => [c.code, c] as const),
      );
      children = swap.codes
        .map((code) => byCode.get(code))
        .filter((m): m is MenuItem => Boolean(m));
    }
    for (const c of children) {
      out.push(c.code);
      walk(c.id);
    }
  };
  walk(TOP_PARENT);
  return out;
}

const useStyles = createStyles(({ css }) => ({
  table: css`width:100%;border-collapse:collapse;@media(max-width:1080px){min-width:1080px;}`,
  th: css`text-align:left;font:600 11px/1 ${FONT_FAMILY};color:var(--db-muted-fg);padding:12px 16px;border-bottom:1px solid var(--db-border);white-space:nowrap;`,
  td: css`padding:12px 16px;border-bottom:1px solid color-mix(in srgb,var(--db-border) 60%,transparent);font-size:13px;white-space:nowrap;`,
  trHov: css`transition:background .12s;&:hover{background:color-mix(in srgb,var(--db-bg) 64%,var(--db-muted));}`,
  code: css`font:13px 'JetBrains Mono',monospace;color:var(--db-primary);background:color-mix(in srgb,var(--db-primary) 8%,transparent);padding:2px 8px;border-radius:6px;`,
  nameIndent: css`display:inline-flex;align-items:center;gap:6px;min-width:0;`,
  treeGuide: css`flex:none;color:var(--db-muted-fg);font-size:11px;`,
  actGroup: css`display:flex;gap:4px;`,
  actBtn: css`border:0;background:transparent;color:var(--db-primary);font:500 12px/1 ${FONT_FAMILY};cursor:pointer;padding:4px 8px;border-radius:4px;transition:background .12s;&:hover{background:color-mix(in srgb,var(--db-primary) 10%,transparent);}`,
  actBtnDim: css`border:0;background:transparent;color:var(--db-muted-fg);font:500 12px/1 ${FONT_FAMILY};cursor:pointer;padding:4px 8px;border-radius:4px;transition:background .12s;&:hover{background:var(--db-muted);color:var(--db-fg);}&:disabled{opacity:.4;cursor:not-allowed;&:hover{background:transparent;color:var(--db-muted-fg);}}`,
  actBtnDel: css`border:0;background:transparent;color:var(--db-muted-fg);font:500 12px/1 ${FONT_FAMILY};cursor:pointer;padding:4px 8px;border-radius:4px;transition:background .12s,color .12s;&:hover{color:#ef4444;background:color-mix(in srgb,#ef4444 10%,transparent);}`,
  hint: css`display:block;font-size:11px;color:var(--db-muted-fg);margin-top:4px;line-height:1.5;`,
  stateText: css`font-size:12px;color:var(--db-muted-fg);`,
  iconPreview: css`width:34px;height:34px;border-radius:8px;background:color-mix(in srgb,var(--db-primary) 10%,transparent);color:var(--db-primary);display:grid;place-items:center;flex:none;`,
  iconGrid: css`display:grid;grid-template-columns:repeat(auto-fill,minmax(84px,1fr));gap:8px;max-height:260px;overflow-y:auto;padding-right:6px;`,
  iconCell: css`display:flex;flex-direction:column;align-items:center;gap:6px;padding:10px 6px 8px;border:1px solid var(--db-border);border-radius:8px;background:var(--db-card);color:var(--db-fg);cursor:pointer;font:500 11px/1 ${FONT_FAMILY};transition:border-color .14s,background .14s,color .14s;max-width:100%;&:hover{border-color:color-mix(in srgb,var(--db-primary) 55%,var(--db-border));}`,
  iconCellOn: css`border-color:var(--db-primary);background:color-mix(in srgb,var(--db-primary) 6%,transparent);color:var(--db-primary);`,
  iconCellLabel: css`max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;`,
  iconPicker: css`display:flex;align-items:center;gap:8px;width:100%;height:40px;padding:0 14px;border:1px solid var(--db-border);border-radius:10px;background:var(--db-card);color:var(--db-fg);cursor:pointer;font:500 13px ${FONT_FAMILY};transition:border-color .16s;&:hover{border-color:color-mix(in srgb,var(--db-primary) 40%,var(--db-border));}`,
  iconCaret: css`flex:none;color:var(--db-muted-fg);display:inline-flex;`,
  iconPickerName: css`flex:1;text-align:left;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;`,
}));

// 新建表单的初始值（编辑时按当前菜单项回填）；parent_id="0" 默认顶级
const FORM_EMPTY = {
  code: '',
  name: '',
  path: '',
  icon: 'dashboard',
  parent_id: TOP_PARENT,
  sort_order: 0,
  is_active: true,
};

const MenusPage: React.FC = () => {
  const { styles } = useStyles();
  const messageApi = useAppMessage();
  const modal = useAppModal();
  const [menus, setMenus] = useState<MenuItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const [iconOpen, setIconOpen] = useState(false); // 图标选择浮层开关
  const [editing, setEditing] = useState<string | null>(null); // null=新增，否则为被编辑的 code
  const [form, setForm] = useState(FORM_EMPTY);

  const load = React.useCallback(async () => {
    setLoading(true);
    try {
      setMenus(await fetchMenus());
    } catch (e) {
      messageApi.error((e as { message?: string })?.message || '加载菜单失败');
    }
    setLoading(false);
  }, [messageApi]);

  React.useEffect(() => {
    load();
  }, [load]);

  const set = (patch: Partial<typeof FORM_EMPTY>) =>
    setForm((f) => ({ ...f, ...patch }));

  // 层级派生（数据量小，每次渲染重建足够）
  const groups = buildGroups(menus);
  const rows = buildRows(menus, groups);

  /** 新建：表单重置为初始值，editing 置空区分弹窗标题。 */
  const openAdd = () => {
    setForm(FORM_EMPTY);
    setEditing(null);
    setIconOpen(false);
    setModalOpen(true);
  };
  /** 编辑：回填当前菜单项（含 parent_id），code 作为编辑锚点。 */
  const openEdit = (m: MenuItem) => {
    setForm({
      code: m.code,
      name: m.name,
      path: m.path,
      icon: m.icon || 'dashboard',
      parent_id: m.parent_id,
      sort_order: m.sort_order,
      is_active: m.is_active,
    });
    setEditing(m.code);
    setIconOpen(false);
    setModalOpen(true);
  };

  /** 提交：必填（名称/标识/路径）校验后按编辑/新建分流，成功刷新列表。 */
  const handleSubmit = async () => {
    if (!form.name.trim() || !form.code.trim() || !form.path.trim()) {
      messageApi.warning('请填写必填字段（名称 / 标识 / 路径）');
      return;
    }
    try {
      if (editing) {
        await updateMenu(editing, form);
        messageApi.success('菜单已更新');
      } else {
        await createMenu(form);
        messageApi.success('菜单已创建');
      }
      setModalOpen(false);
      await load();
    } catch (e) {
      messageApi.error(
        (e as { message?: string })?.message ||
          (editing ? '更新失败' : '创建失败'),
      );
    }
  };

  const handleDelete = (m: MenuItem) => {
    if (menus.some((x) => x.parent_id === m.id)) {
      messageApi.warning('该菜单存在子菜单，请先删除或迁移其子菜单');
      return;
    }
    confirmDelete(
      modal,
      {
        noun: `菜单「${m.name}」`,
        content: `确定要删除菜单「${m.name}」吗？其可见性权限 menu:${m.code} 将失去锚点。`,
        onOk: async () => {
          await deleteMenu(m.code);
          await load();
        },
      },
      messageApi,
    );
  };

  /** 上移/下移：在同一父下兄弟间交换整块（含子树），提交完整 DFS 全序。 */
  const moveMenu = async (target: MenuItem, dir: -1 | 1) => {
    const siblings = groups.get(target.parent_id) ?? [];
    const idx = siblings.findIndex((s) => s.code === target.code);
    const j = idx + dir;
    if (idx < 0 || j < 0 || j >= siblings.length) return;
    const codes = siblings.map((s) => s.code);
    [codes[idx], codes[j]] = [codes[j], codes[idx]];
    try {
      setMenus(
        await reorderMenus(
          buildOrderedCodes(groups, { parentId: target.parent_id, codes }),
        ),
      );
    } catch (e) {
      messageApi.error((e as { message?: string })?.message || '排序失败');
    }
  };

  // 编辑时的父级候选：排除自身及整棵子树（顶级可作为父，故含在内）
  const editingMenu = editing
    ? (menus.find((m) => m.code === editing) ?? null)
    : null;
  const excludedIds = editingMenu
    ? collectSubtreeIds(groups, editingMenu.id)
    : new Set<string>();
  const parentOptions = rows.filter((r) => !excludedIds.has(r.m.id));

  return (
    <>
      <PageHeader
        title="菜单管理"
        desc="侧边栏导航由菜单数据驱动；支持上级菜单多级层级。code 对应页面 activeKey 与 menu:code 可见性权限"
        actions={
          <PrimaryButton onClick={openAdd}>
            {svg(15, 15, 1.8, <path d="M12 5v14M5 12h14" />)} 新增菜单
          </PrimaryButton>
        }
      />

      {/* ── 菜单列表 ── */}
      <Panel
        title="菜单列表"
        sub={`· ${menus.length} 项 · 上移/下移为同层兄弟交换 · 名称缩进表示层级`}
        style={{ marginBottom: 28 }}
      >
        <table className={styles.table}>
          <thead>
            <tr>
              <th className={styles.th}>编号</th>
              <th className={styles.th}>名称</th>
              <th className={styles.th}>上级菜单</th>
              <th className={styles.th}>标识 code</th>
              <th className={styles.th}>路径</th>
              <th className={styles.th}>图标</th>
              <th className={styles.th}>排序</th>
              <th className={styles.th}>状态</th>
              <th className={styles.th}>操作</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const { m, depth } = row;
              const siblings = groups.get(m.parent_id) ?? [];
              const upDisabled = siblings[0]?.code === m.code;
              const downDisabled =
                siblings[siblings.length - 1]?.code === m.code;
              return (
                <tr key={m.code} className={styles.trHov}>
                  <td className={styles.td}>
                    <code className={styles.code}>{m.serial}</code>
                  </td>
                  <td className={styles.td} style={{ fontWeight: 500 }}>
                    <span
                      className={styles.nameIndent}
                      style={{ paddingLeft: depth * 18 }}
                    >
                      {depth > 0 && <span className={styles.treeGuide}>└</span>}
                      {m.name}
                    </span>
                  </td>
                  <td className={styles.td}>
                    {row.parent ? (
                      row.parent.name
                    ) : (
                      <span style={{ color: 'var(--db-muted-fg)' }}>—</span>
                    )}
                  </td>
                  <td className={styles.td}>
                    <code className={styles.code}>{m.code}</code>
                  </td>
                  <td
                    className={styles.td}
                    style={{
                      fontFamily: 'JetBrains Mono,monospace',
                      color: 'var(--db-muted-fg)',
                    }}
                  >
                    {m.path}
                  </td>
                  <td className={styles.td}>
                    <span className={styles.iconPreview}>
                      {renderIcon(m.icon, 17)}
                    </span>
                  </td>
                  <td
                    className={styles.td}
                    style={{ fontVariantNumeric: 'tabular-nums' }}
                  >
                    {m.sort_order}
                  </td>
                  <td className={styles.td}>
                    <Chip size="sm" tone={m.is_active ? 'ok' : 'off'}>
                      {m.is_active ? '启用' : '停用'}
                    </Chip>
                  </td>
                  <td className={styles.td}>
                    <div className={styles.actGroup}>
                      <button
                        type="button"
                        className={styles.actBtn}
                        onClick={() => openEdit(m)}
                      >
                        编辑
                      </button>
                      <button
                        type="button"
                        className={styles.actBtnDim}
                        onClick={() => moveMenu(m, -1)}
                        disabled={upDisabled}
                      >
                        上移
                      </button>
                      <button
                        type="button"
                        className={styles.actBtnDim}
                        onClick={() => moveMenu(m, 1)}
                        disabled={downDisabled}
                      >
                        下移
                      </button>
                      <button
                        type="button"
                        className={styles.actBtnDel}
                        onClick={() => handleDelete(m)}
                      >
                        删除
                      </button>
                    </div>
                  </td>
                </tr>
              );
            })}
            {!loading && menus.length === 0 && (
              <EmptyRow colSpan={9} label="暂无菜单" tdClassName={styles.td} />
            )}
          </tbody>
        </table>
      </Panel>

      {/* ── 新建/编辑弹窗 ── */}
      {modalOpen && (
        <ModalShell
          open
          onClose={() => setModalOpen(false)}
          title={editing ? '编辑菜单' : '新增菜单'}
          width="min(660px,calc(100vw - 32px))"
          maxHeight="80vh"
          bodyStyle={{
            display: 'flex',
            flexDirection: 'column',
            gap: 22,
            padding: '30px 38px 34px',
          }}
          footer={
            <>
              <CancelButton onClick={() => setModalOpen(false)}>
                取消
              </CancelButton>
              <PrimaryButton onClick={handleSubmit}>
                {editing ? '保存' : '创建'}
              </PrimaryButton>
            </>
          }
        >
          {/* 名称 + 标识：两列并排；窄屏自动折行 */}
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fit, minmax(250px, 1fr))',
              gap: 20,
            }}
          >
            <FormField label="名称" required>
              <TextInput
                id="menu-name"
                value={form.name}
                maxLength={64}
                onChange={(e) => set({ name: e.target.value })}
                placeholder="如：工作台"
              />
            </FormField>
            <FormField label="标识 code" required>
              <TextInput
                mono
                id="menu-code"
                value={form.code}
                maxLength={64}
                onChange={(e) => set({ code: e.target.value })}
                placeholder="如：dashboard"
              />
              {editing && (
                <span className={styles.hint}>
                  修改 code 会影响 menu:{editing}{' '}
                  可见性权限匹配与页面高亮，请同步调整权限
                </span>
              )}
            </FormField>
          </div>
          {/* 路径 + 上级菜单：两列并排 */}
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fit, minmax(250px, 1fr))',
              gap: 20,
            }}
          >
            <FormField label="路径" required>
              <TextInput
                mono
                id="menu-path"
                value={form.path}
                maxLength={128}
                onChange={(e) => set({ path: e.target.value })}
                placeholder="如：/dashboard"
              />
            </FormField>
            <FormField label="上级菜单">
              <SelectInput
                id="menu-parent"
                value={form.parent_id}
                onChange={(e) => set({ parent_id: e.target.value })}
              >
                <option value={TOP_PARENT}>顶级菜单（无父级）</option>
                {parentOptions.map((r) => (
                  <option key={r.m.id} value={r.m.id}>
                    {'　'.repeat(r.depth)}
                    {r.m.name}（{r.m.code}）
                  </option>
                ))}
              </SelectInput>
              <span className={styles.hint}>
                选「顶级菜单」或不选即挂在最外层；编辑时会隐藏自身及其子菜单
              </span>
            </FormField>
          </div>
          <FormField label="图标">
            {/* 触发器形似输入框；点开浮层在网格里选，选中即收起，不撑高表单弹窗 */}
            <Popover
              trigger="click"
              placement="bottomLeft"
              open={iconOpen}
              onOpenChange={setIconOpen}
              content={
                <div style={{ width: 420, padding: 4 }}>
                  <div className={styles.iconGrid}>
                    {Object.keys(MENU_ICONS).map((key) => (
                      <button
                        key={key}
                        type="button"
                        className={`${styles.iconCell}${form.icon === key ? ` ${styles.iconCellOn}` : ''}`}
                        onClick={() => {
                          set({ icon: key });
                          setIconOpen(false);
                        }}
                      >
                        {renderIcon(key, 17)}
                        <span className={styles.iconCellLabel}>{key}</span>
                      </button>
                    ))}
                  </div>
                </div>
              }
            >
              <button type="button" className={styles.iconPicker}>
                <span
                  className={styles.iconPreview}
                  style={{ width: 24, height: 24, borderRadius: 6 }}
                >
                  {renderIcon(form.icon, 14)}
                </span>
                <span className={styles.iconPickerName}>{form.icon}</span>
                <span className={styles.iconCaret}>
                  {svg(14, 14, 1.8, <path d="m6 9 6 6 6-6" />)}
                </span>
              </button>
            </Popover>
          </FormField>
          <div style={{ display: 'flex', gap: 20 }}>
            <FormField label="排序" style={{ flex: 1 }}>
              <TextInput
                id="menu-sort"
                type="number"
                min={0}
                value={form.sort_order}
                onChange={(e) => set({ sort_order: Number(e.target.value) })}
              />
            </FormField>
            <FormField label="状态" style={{ flex: 1 }}>
              {/* 开关选中色跟随表单主蓝；与左侧排序输入框等高容器内垂直居中 */}
              <div
                style={{
                  height: 40,
                  display: 'flex',
                  alignItems: 'center',
                  gap: 10,
                }}
              >
                <ConfigProvider
                  theme={{ token: { colorPrimary: ColorTokens.brandPrimary } }}
                >
                  <Switch
                    checked={form.is_active}
                    onChange={(v) => set({ is_active: v })}
                  />
                </ConfigProvider>
                <span className={styles.stateText}>
                  {form.is_active ? '启用' : '停用'}
                </span>
              </div>
            </FormField>
          </div>
        </ModalShell>
      )}
    </>
  );
};

export default MenusPage;
