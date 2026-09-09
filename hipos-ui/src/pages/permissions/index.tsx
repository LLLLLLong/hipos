/** 权限管理 —— RBAC 角色 CRUD + 权限矩阵编辑 + 服务端缓存刷新。路由: /permissions */
import { createStyles } from 'antd-style';
import React, { useCallback, useEffect, useState } from 'react';
import {
  confirmDelete,
  OutlineButton,
  PageHeader,
  Panel,
  PrimaryButton,
  SvgIcon,
} from '@/components';
import ModalShell from '@/components/ModalShell';
import { useAppMessage, useAppModal } from '@/infra/useAppMessage';
import { FONT_FAMILY, PAGEC, TableTokens } from '@/styles/form-tokens';
import type {
  PermissionDef,
  PermissionsMatrix,
  PermissionsSummary,
  RoleItem,
} from './service';
import {
  createRole,
  deleteRole as delRole,
  fetchMatrix,
  fetchRoles,
  fetchSummary,
  refreshCache,
  updateRole,
  updateRolePermissions,
} from './service';

const C = PAGEC;

const useStyles = createStyles(({ css }) => ({
  secTitle: css`display:flex;align-items:center;gap:10px;margin-bottom:14px;`,
  sH2: css`margin:0;font-size:15px;font-weight:600;line-height:1.3;`,
  sBadge: css`display:inline-flex;align-items:center;justify-content:center;min-width:22px;height:22px;padding:0 7px;border-radius:999px;background:var(--db-muted);color:var(--db-muted-fg);font:600 11px/1 ${FONT_FAMILY};`,
  rGrid: css`display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin-bottom:28px;@media(max-width:860px){grid-template-columns:repeat(2,1fr);}`,
  statGrid: css`display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-bottom:20px;@media(max-width:860px){grid-template-columns:repeat(2,1fr);}`,
  rCard: css`border:1px solid var(--db-border);border-radius:14px;background:var(--db-card);padding:16px;cursor:pointer;transition:border-color .18s,box-shadow .18s,transform .15s;&:hover{border-color:color-mix(in srgb,var(--db-primary) 50%,var(--db-border));box-shadow:0 2px 12px color-mix(in srgb,var(--db-primary) 10%,transparent);transform:translateY(-1px);}&:active{transform:translateY(0);}`,
  rCardSel: css`border-color:var(--db-primary);`,
  rCardH: css`display:flex;align-items:center;gap:10px;margin-bottom:10px;`,
  rIcon: css`width:36px;height:36px;flex:none;border-radius:10px;display:grid;place-items:center;color:var(--db-primary-fg);`,
  rName: css`font-size:13px;font-weight:600;line-height:1.3;`,
  rDesc: css`margin:0 0 10px;font-size:13px;color:var(--db-muted-fg);line-height:1.4;`,
  rCount: css`font-size:12px;color:var(--db-muted-fg);`,
  table: css`width:100%;border-collapse:collapse;@media(max-width:860px){min-width:900px;}`,
  th: css`font:600 ${TableTokens.thFont}/1 ${FONT_FAMILY};color:var(--db-muted-fg);padding:12px 16px;border-bottom:1px solid var(--db-border);`,
  td: css`padding:${TableTokens.tdPadding};border-bottom:1px solid color-mix(in srgb,var(--db-border) 60%,transparent);font-size:${TableTokens.tdFont};font-weight:500;height:${TableTokens.tdHeight};`,
  tdC: css`padding:0 6px;border-bottom:1px solid color-mix(in srgb,var(--db-border) 60%,transparent);text-align:center;vertical-align:middle;height:${TableTokens.tdHeight};& svg{display:block;margin:0 auto;}`,
  tr: css`transition:background .12s;&:hover{background:${TableTokens.rowHoverBg};}`,
  /* ── 搜索框 ── */
  permSearchWrap: css`display:flex;align-items:center;gap:10px;height:42px;padding:0 14px;margin-bottom:12px;border:1px solid var(--db-border);border-radius:12px;background:var(--db-card);color:var(--db-fg);max-width:340px;transition:border-color .18s,box-shadow .18s,background .18s;&:hover{border-color:color-mix(in srgb,var(--db-primary) 40%,var(--db-border));}&:focus-within{border-color:var(--db-primary);box-shadow:0 0 0 3px color-mix(in srgb,var(--db-primary) 15%,transparent);}`,
  permSearchInput: css`flex:1;min-width:0;border:0;outline:0;background:transparent;color:inherit;font:13px ${FONT_FAMILY};&::placeholder{color:var(--db-muted-fg);font-size:13px;}`,
}));

/** 分组当前是否展开：页面默认收起——未显式操作过的分组(键缺失)视为收起，仅 collapsed[g]===false 才展开 */
const isOpen = (collapsed: Record<string, boolean>, group: string): boolean =>
  collapsed[group] === false;

const PermissionsPage: React.FC = () => {
  const { styles } = useStyles();
  const messageApi = useAppMessage();
  const modal = useAppModal();
  const [matrix, setMatrix] = useState<PermissionsMatrix | null>(null);
  const [roles, setRoles] = useState<RoleItem[]>([]);
  const [summary, setSummary] = useState<PermissionsSummary | null>(null);
  const [loading, setLoading] = useState(false);
  const [selectedRole, setSelectedRole] = useState<RoleItem | null>(null);
  // 分组收起状态：空对象默认全部收起（见 isOpen：键缺失视为收起）
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});
  const [permSearch, setPermSearch] = useState('');

  // 权限搜索：按 code / 描述模糊匹配，空搜索返回全部
  const filteredPerms = matrix
    ? permSearch
      ? matrix.permissions.filter(
          (p: PermissionDef) =>
            p.code.toLowerCase().includes(permSearch.toLowerCase()) ||
            p.description.toLowerCase().includes(permSearch.toLowerCase()),
        )
      : matrix.permissions
    : [];

  const toggleGroup = (group: string) => {
    // 键缺失=默认收起，故翻转前先按有效状态(isOpen)取反，避免 undefined 首击后仍收起
    setCollapsed((p) => ({ ...p, [group]: isOpen(p, group) ? true : false }));
  };

  // 新建/编辑角色
  const [showCreate, setShowCreate] = useState(false);
  const [editingRoleId, setEditingRoleId] = useState<string | null>(null);
  const [newName, setNewName] = useState('');
  const [newDesc, setNewDesc] = useState('');
  const [newPerms, setNewPerms] = useState<string[]>([]);

  const openEdit = (r: RoleItem) => {
    setEditingRoleId(r.id);
    setNewName(r.name);
    setNewDesc(r.description || '');
    setNewPerms(r.permissions);
    setShowCreate(true);
  };

  const closeModal = () => {
    setShowCreate(false);
    setEditingRoleId(null);
    setNewName('');
    setNewDesc('');
    setNewPerms([]);
  };

  /** 新建/编辑角色共用保存：名称必填，按 editingRoleId 分流提交后刷新 */
  const handleSave = async () => {
    if (!newName.trim()) {
      messageApi.warning('请填写角色名称');
      return;
    }
    try {
      if (editingRoleId) {
        await updateRole(editingRoleId, {
          name: newName,
          description: newDesc,
          permissions: newPerms,
        });
        messageApi.success('角色已更新');
      } else {
        await createRole({
          name: newName,
          description: newDesc,
          permissions: newPerms,
        });
        messageApi.success('角色创建成功');
      }
      closeModal();
      load();
    } catch {
      messageApi.error('操作失败');
    }
  };

  // ── 数据加载 ──
  /** 并行加载矩阵/角色/摘要，单接口失败降级；默认选中列表首个角色 */
  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [m, r, s] = await Promise.all([
        fetchMatrix().catch(() => null as PermissionsMatrix | null),
        fetchRoles().catch(() => [] as RoleItem[]),
        fetchSummary().catch(() => null as PermissionsSummary | null),
      ]);
      setSummary(s);
      setMatrix(m);
      setRoles(r);
      if (r.length && !selectedRole) setSelectedRole(r[0]);
    } catch {}
    setLoading(false);
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  /** 刷新服务端 RBAC 缓存：权限变更即时生效，无需重启 */
  const handleRefresh = async () => {
    try {
      await refreshCache();
      messageApi.success('缓存已刷新');
      load();
    } catch {
      messageApi.error('刷新失败');
    }
  };

  const togglePerm = (code: string) => {
    setNewPerms((p) =>
      p.includes(code) ? p.filter((c) => c !== code) : [...p, code],
    );
  };

  /** 矩阵点击切换权限：本地乐观更新选中角色 + 静默持久化，失败提示 */
  const toggleMatrixPerm = async (
    roleId: string,
    code: string,
    granted: boolean,
  ) => {
    if (!selectedRole) return;
    const curPerms = selectedRole.permissions;
    const newPermsList = granted
      ? curPerms.filter((c) => c !== code)
      : [...curPerms, code];
    try {
      await updateRolePermissions(roleId, newPermsList);
      setSelectedRole({ ...selectedRole, permissions: newPermsList });
      messageApi.success(granted ? `已撤销 ${code}` : `已授予 ${code}`);
      load();
    } catch {
      messageApi.error(`更新 ${code} 失败`);
    }
  };
  return (
    <>
      <PageHeader
        title="权限管理"
        desc="基于角色的访问控制 (RBAC) 与安全审计"
        actions={
          <>
            <OutlineButton onClick={handleRefresh}>刷新缓存</OutlineButton>
            <PrimaryButton onClick={() => setShowCreate(true)}>
              <SvgIcon width={15} height={15} strokeWidth={1.8}>
                <path d="M12 5v14M5 12h14" />
              </SvgIcon>
              新建角色
            </PrimaryButton>
          </>
        }
      />
      {/* ── 统计区 ── */}
      {summary && (
        <div className={styles.statGrid}>
          {[
            ['角色总数', summary.total_roles],
            ['权限规则', summary.total_permissions],
            ['已分配用户', summary.total_users_with_roles],
            ['管理员', summary.admin_count],
          ].map(([label, val]) => (
            <div
              key={label}
              style={{
                border: '1px solid var(--db-border)',
                borderRadius: 14,
                padding: '16px',
                background: 'var(--db-card)',
              }}
            >
              <div style={{ fontSize: 12, color: 'var(--db-muted-fg)' }}>
                {label}
              </div>
              <div
                style={{
                  fontSize: 22,
                  fontWeight: 700,
                  marginTop: 6,
                  lineHeight: 1.2,
                }}
              >
                {val}
              </div>
            </div>
          ))}
        </div>
      )}
      {/* ── 角色列表 ── */}
      <div className={styles.secTitle}>
        <h2 className={styles.sH2}>角色</h2>
        <span className={styles.sBadge}>
          {loading ? '—' : (matrix?.total_roles ?? '—')}
        </span>
      </div>
      <div className={styles.rGrid}>
        {roles.map((r) => (
          <div
            key={r.id}
            className={`${styles.rCard}${selectedRole?.id === r.id ? ` ${styles.rCardSel}` : ''}`}
            onClick={() => setSelectedRole(r)}
            style={{ display: 'flex', flexDirection: 'column' }}
          >
            <div className={styles.rCardH}>
              <div
                className={styles.rIcon}
                style={{
                  background: `linear-gradient(135deg,${C.primary},${C.c4})`,
                }}
              >
                {
                  <SvgIcon width={18} height={18} strokeWidth={1.7}>
                    <circle cx="12" cy="12" r="4" />
                    <path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2" />
                  </SvgIcon>
                }
              </div>
              <span className={styles.rName}>{r.name}</span>
            </div>
            <code
              style={{
                font: "12px 'JetBrains Mono', monospace",
                color: 'var(--db-primary)',
                background:
                  'color-mix(in srgb, var(--db-primary) 8%, transparent)',
                padding: '2px 8px',
                borderRadius: 6,
                alignSelf: 'flex-start',
                marginBottom: 8,
              }}
            >
              {r.code || '—'}
            </code>
            <p className={styles.rDesc}>{r.description || '—'}</p>
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
              }}
            >
              <span className={styles.rCount}>
                {r.user_count} 位 · {r.permissions.length} 权限
              </span>
              {r.name !== 'admin' && (
                <div style={{ display: 'flex', gap: 2 }}>
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      openEdit(r);
                    }}
                    style={{
                      padding: '2px 6px',
                      border: 'none',
                      borderRadius: 4,
                      background: 'transparent',
                      color: 'var(--db-muted-fg)',
                      font: '11px sans-serif',
                      cursor: 'pointer',
                    }}
                    onMouseEnter={(e) =>
                      (e.currentTarget.style.color = 'var(--db-primary)')
                    }
                    onMouseLeave={(e) =>
                      (e.currentTarget.style.color = 'var(--db-muted-fg)')
                    }
                  >
                    编辑
                  </button>
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      confirmDelete(
                        modal,
                        {
                          noun: `角色「${r.name}」`,
                          onOk: async () => {
                            await delRole(r.id);
                            load();
                          },
                        },
                        messageApi,
                      );
                    }}
                    style={{
                      padding: '2px 6px',
                      border: 'none',
                      borderRadius: 4,
                      background: 'transparent',
                      color: 'var(--db-muted-fg)',
                      font: '11px sans-serif',
                      cursor: 'pointer',
                    }}
                    onMouseEnter={(e) =>
                      (e.currentTarget.style.color = '#ef4444')
                    }
                    onMouseLeave={(e) =>
                      (e.currentTarget.style.color = 'var(--db-muted-fg)')
                    }
                  >
                    删除
                  </button>
                </div>
              )}
            </div>
          </div>
        ))}
      </div>
      {/* ── 权限矩阵 ── */}
      <div className={styles.secTitle}>
        <h2 className={styles.sH2}>权限矩阵</h2>
        {matrix && (
          <button
            type="button"
            onClick={() => {
              const groups = [
                ...new Set(
                  matrix.permissions.map(
                    (p: PermissionDef) => p.code.split(':')[0],
                  ),
                ),
              ];
              const allOpen = groups.every((g) => isOpen(collapsed, g));
              setCollapsed(Object.fromEntries(groups.map((g) => [g, allOpen])));
            }}
            style={{
              marginLeft: 12,
              fontSize: 12,
              color: 'var(--db-primary)',
              border: 'none',
              background: 'transparent',
              cursor: 'pointer',
            }}
          >
            {(() => {
              const groups = [
                ...new Set(
                  matrix.permissions.map(
                    (p: PermissionDef) => p.code.split(':')[0],
                  ),
                ),
              ];
              return groups.every((g) => isOpen(collapsed, g))
                ? '收起全部'
                : '展开全部';
            })()}
          </button>
        )}
      </div>
      {matrix && matrix.permissions.length > 8 && (
        <div className={styles.permSearchWrap}>
          {
            <SvgIcon width={16} height={16} strokeWidth={1.8}>
              <circle cx="11" cy="11" r="7" />
              <path d="m20 20-3.5-3.5" />
            </SvgIcon>
          }
          <input
            type="text"
            placeholder="搜索权限..."
            value={permSearch}
            onChange={(e) => setPermSearch(e.target.value)}
            className={styles.permSearchInput}
          />
        </div>
      )}
      <Panel style={{ marginBottom: 28 }}>
        <table className={styles.table}>
          <colgroup>
            <col style={{ width: '250px' }} />
            <col style={{ width: '26%' }} />
            {(matrix?.roles || []).map((r: string) => (
              <col
                key={r}
                style={{
                  background:
                    selectedRole?.name === r
                      ? 'color-mix(in srgb, var(--db-primary) 4%, transparent)'
                      : undefined,
                }}
              />
            ))}
          </colgroup>
          <thead>
            <tr>
              <th
                className={styles.th}
                style={{ textAlign: 'left', padding: '11px 16px' }}
              >
                编号
              </th>
              <th
                className={styles.th}
                style={{ textAlign: 'left', padding: '11px 16px' }}
              >
                资源 / 操作
              </th>
              {(matrix?.roles || []).map((h: string) => (
                <th
                  key={h}
                  className={styles.th}
                  style={{
                    textAlign: 'center',
                    padding: '11px 8px',
                    background:
                      selectedRole?.name === h
                        ? 'color-mix(in srgb, var(--db-primary) 10%, transparent)'
                        : undefined,
                    color:
                      selectedRole?.name === h
                        ? 'var(--db-primary)'
                        : undefined,
                    fontWeight: selectedRole?.name === h ? 600 : undefined,
                    borderBottom:
                      selectedRole?.name === h
                        ? '2px solid var(--db-primary)'
                        : undefined,
                    transition: 'background .16s, color .16s',
                  }}
                >
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {!matrix ? (
              <tr>
                <td
                  colSpan={6}
                  className={styles.td}
                  style={{ textAlign: 'center', color: 'var(--db-muted-fg)' }}
                >
                  加载中...
                </td>
              </tr>
            ) : filteredPerms.length === 0 ? (
              <tr>
                <td
                  colSpan={2 + matrix.roles.length}
                  className={styles.td}
                  style={{ textAlign: 'center', color: 'var(--db-muted-fg)' }}
                >
                  {permSearch ? '无匹配权限' : '暂无权限数据'}
                </td>
              </tr>
            ) : (
              (() => {
                const groups = new Map<string, PermissionDef[]>();
                for (const perm of filteredPerms) {
                  const category = perm.code.split(':')[0];
                  if (!groups.has(category)) groups.set(category, []);
                  groups.get(category)?.push(perm);
                }
                // menu 分组固定沉底展示，其余保持原顺序
                return [...groups.entries()]
                  .sort(([a], [b]) => {
                    if (a === 'menu') return 1;
                    if (b === 'menu') return -1;
                    return 0;
                  })
                  .flatMap(([group, perms]) => {
                    const hidden = !isOpen(collapsed, group);
                    const groupLabel: Record<string, string> = {
                      conversation: '对话管理',
                      system: '系统',
                      user: '用户管理',
                      api_key: 'API Key',
                      agent: 'Agent',
                      document: '文档',
                      chat: '对话',
                      skill: '技能',
                      menu: '菜单可见性',
                    };
                    return [
                      <tr
                        key={`g-${group}`}
                        className={styles.tr}
                        onClick={() => toggleGroup(group)}
                        style={{
                          cursor: 'pointer',
                          background:
                            'color-mix(in srgb, var(--db-muted) 40%, transparent)',
                        }}
                      >
                        <td className={styles.td} colSpan={2}>
                          <span
                            style={{
                              fontWeight: 600,
                              fontSize: 13,
                              color: 'var(--db-fg)',
                            }}
                          >
                            {hidden ? '▸' : '▾'} {groupLabel[group] || group}
                          </span>
                          <span
                            style={{
                              fontSize: 11,
                              color: 'var(--db-muted-fg)',
                              marginLeft: 8,
                            }}
                          >
                            {perms.length} 项
                          </span>
                        </td>
                        {matrix.roles.map((roleName: string) => (
                          <td key={roleName} className={styles.tdC}>
                            {hidden ? (
                              <span
                                style={{
                                  fontSize: 11,
                                  color: 'var(--db-muted-fg)',
                                }}
                              >
                                {
                                  perms.filter(
                                    (p: PermissionDef) =>
                                      matrix.matrix[roleName]?.[p.code],
                                  ).length
                                }
                                /{perms.length}
                              </span>
                            ) : null}
                          </td>
                        ))}
                      </tr>,
                      ...(hidden
                        ? []
                        : perms.map((perm: PermissionDef) => (
                            <tr key={perm.code} className={styles.tr}>
                              <td className={styles.td}>
                                <code
                                  style={{
                                    font: "12px 'JetBrains Mono', monospace",
                                    color: 'var(--db-primary)',
                                    background:
                                      'color-mix(in srgb, var(--db-primary) 8%, transparent)',
                                    padding: '2px 8px',
                                    borderRadius: 6,
                                  }}
                                >
                                  {perm.serial || '—'}
                                </code>
                              </td>
                              <td
                                className={styles.td}
                                style={{ paddingLeft: 24 }}
                              >
                                <div style={{ fontWeight: 500, fontSize: 12 }}>
                                  {perm.code.split(':')[1] || perm.code}
                                </div>
                                <div
                                  style={{
                                    fontSize: 11,
                                    color: 'var(--db-muted-fg)',
                                  }}
                                >
                                  {perm.description}
                                </div>
                              </td>
                              {matrix.roles.map((roleName: string) => {
                                const granted =
                                  matrix.matrix[roleName]?.[perm.code];
                                const roleObj = (roles as RoleItem[]).find(
                                  (rr: RoleItem) => rr.name === roleName,
                                );
                                const isSelected =
                                  selectedRole?.name === roleName;
                                // 仅当前选中角色且非 admin 才可切换权限格
                                const canEdit =
                                  isSelected && roleObj && roleName !== 'admin';
                                return (
                                  <td
                                    key={roleName}
                                    className={styles.tdC}
                                    onClick={() => {
                                      if (canEdit && roleObj)
                                        toggleMatrixPerm(
                                          roleObj.id,
                                          perm.code,
                                          granted,
                                        );
                                    }}
                                    style={{
                                      cursor: canEdit ? 'pointer' : 'default',
                                    }}
                                    title={
                                      canEdit ? `点击切换 ${perm.code}` : ''
                                    }
                                  >
                                    {granted ? (
                                      <svg
                                        width="16"
                                        height="16"
                                        viewBox="0 0 24 24"
                                      >
                                        <path
                                          d="M20 6 9 17l-5-5"
                                          fill="none"
                                          stroke={
                                            granted
                                              ? isSelected
                                                ? C.primary
                                                : '#22c55e'
                                              : 'var(--db-muted-fg)'
                                          }
                                          strokeWidth="2"
                                          strokeLinecap="round"
                                          strokeLinejoin="round"
                                        />
                                      </svg>
                                    ) : (
                                      <svg
                                        width="16"
                                        height="16"
                                        viewBox="0 0 24 24"
                                      >
                                        <line
                                          x1="18"
                                          y1="6"
                                          x2="6"
                                          y2="18"
                                          stroke="var(--db-muted-fg)"
                                          strokeWidth="1.5"
                                          strokeLinecap="round"
                                        />
                                      </svg>
                                    )}
                                  </td>
                                );
                              })}
                            </tr>
                          ))),
                    ];
                  });
              })()
            )}
          </tbody>
        </table>
      </Panel>

      {/* ── 角色弹窗 ── */}
      {showCreate && (
        <ModalShell
          open
          onClose={closeModal}
          title={editingRoleId ? '编辑角色' : '新建角色'}
          width="min(660px,calc(100vw - 32px))"
          bodyStyle={{ padding: '30px 38px 34px' }}
          footer={
            <>
              <OutlineButton onClick={closeModal}>取消</OutlineButton>
              <PrimaryButton onClick={handleSave}>
                {editingRoleId ? '保存' : '创建'}
              </PrimaryButton>
            </>
          }
        >
          <div style={{ marginBottom: 18 }}>
            <label
              htmlFor="perm-name"
              style={{
                display: 'block',
                fontSize: 13,
                fontWeight: 600,
                marginBottom: 10,
              }}
            >
              角色名称 <span style={{ color: '#ef4444' }}>*</span>
            </label>
            <input
              id="perm-name"
              className={styles.permSearchWrap}
              style={{ width: '100%', maxWidth: 'none', marginBottom: 0 }}
              required
              placeholder="例如：数据分析员"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
            />
          </div>
          <div style={{ marginBottom: 18 }}>
            <label
              htmlFor="perm-desc"
              style={{
                display: 'block',
                fontSize: 13,
                fontWeight: 600,
                marginBottom: 10,
              }}
            >
              角色描述
            </label>
            <textarea
              id="perm-desc"
              style={{
                width: '100%',
                height: 90,
                border: '1px solid var(--db-border)',
                borderRadius: 10,
                padding: '10px 14px',
                font: `14px/1.6 ${FONT_FAMILY}`,
                color: 'var(--db-fg)',
                background: 'var(--db-card)',
                outline: 'none',
                resize: 'vertical',
                boxSizing: 'border-box',
              }}
              placeholder="描述该角色的职责..."
              value={newDesc}
              onChange={(e) => setNewDesc(e.target.value)}
            />
          </div>
          {matrix && matrix.permissions.length > 0 && (
            <div style={{ marginBottom: 8 }}>
              {/* 权限分配是分区标题，非单个控件标签，用 div 避免误用 label */}
              <div
                style={{
                  display: 'block',
                  fontSize: 12,
                  fontWeight: 500,
                  marginBottom: 8,
                }}
              >
                权限分配
              </div>
              {(() => {
                const apiPerms = matrix.permissions.filter(
                  (p) => !p.code.startsWith('menu:'),
                );
                const menuPerms = matrix.permissions.filter((p) =>
                  p.code.startsWith('menu:'),
                );
                return (
                  <>
                    {/* API 操作权限 */}
                    <div
                      style={{
                        fontSize: 11,
                        color: 'var(--db-muted-fg)',
                        marginBottom: 6,
                        marginTop: 4,
                      }}
                    >
                      API 操作权限
                    </div>
                    <div
                      style={{
                        display: 'flex',
                        flexWrap: 'wrap',
                        gap: 6,
                        marginBottom: 14,
                      }}
                    >
                      {apiPerms.map((p) => (
                        <button
                          key={p.code}
                          type="button"
                          onClick={() => togglePerm(p.code)}
                          style={{
                            padding: '4px 12px',
                            border: `1px solid ${newPerms.includes(p.code) ? 'var(--db-primary)' : 'var(--db-border)'}`,
                            borderRadius: 999,
                            fontSize: 12,
                            cursor: 'pointer',
                            background: newPerms.includes(p.code)
                              ? 'color-mix(in srgb, var(--db-primary) 10%, transparent)'
                              : 'transparent',
                            color: newPerms.includes(p.code)
                              ? 'var(--db-primary)'
                              : 'var(--db-muted-fg)',
                          }}
                        >
                          {p.code}
                        </button>
                      ))}
                    </div>
                    {/* 菜单权限 */}
                    <div
                      style={{
                        fontSize: 11,
                        color: 'var(--db-muted-fg)',
                        marginBottom: 6,
                      }}
                    >
                      菜单可见性
                    </div>
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                      {menuPerms.map((p) => (
                        <button
                          key={p.code}
                          type="button"
                          onClick={() => togglePerm(p.code)}
                          style={{
                            padding: '4px 12px',
                            border: `1px solid ${newPerms.includes(p.code) ? 'var(--db-primary)' : 'var(--db-border)'}`,
                            borderRadius: 999,
                            fontSize: 12,
                            cursor: 'pointer',
                            background: newPerms.includes(p.code)
                              ? 'color-mix(in srgb, var(--db-primary) 10%, transparent)'
                              : 'transparent',
                            color: newPerms.includes(p.code)
                              ? 'var(--db-primary)'
                              : 'var(--db-muted-fg)',
                          }}
                        >
                          {p.code.replace('menu:', '')}
                        </button>
                      ))}
                    </div>
                  </>
                );
              })()}
            </div>
          )}
        </ModalShell>
      )}
    </>
  );
};
export default PermissionsPage;
