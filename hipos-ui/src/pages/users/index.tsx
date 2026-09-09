/** 用户管理 —— 用户 CRUD + 角色分配 + CSV 批量导入。路由: /users */
import { createStyles } from 'antd-style';
import React, { useCallback, useEffect, useState } from 'react';
import {
  CancelButton,
  Chip,
  CodeCell,
  confirmDelete,
  EmptyRow,
  FormField,
  LoadingRow,
  OutlineButton,
  PageHeader,
  Panel,
  PrimaryButton,
  SelectInput,
  SvgIcon,
  TextInput,
} from '@/components';
import ModalShell from '@/components/ModalShell';
import PaginationBar from '@/components/PaginationBar';
import { useAppMessage, useAppModal } from '@/infra/useAppMessage';
import { fetchRoles } from '@/pages/permissions/service';
import {
  ButtonTokens,
  FONT_FAMILY,
  PAGEC,
  TableTokens,
} from '@/styles/form-tokens';
import { triggerDownload } from '@/utils/format';
import type { UserItem } from './service';
import {
  assignRoles,
  createUser,
  deleteUser as delUser,
  fetchUserStats,
  fetchUsers,
  importUsers,
  resetPassword,
  updateUser,
} from './service';

const CSV_TEMPLATE = `username,full_name,email,password,role
zhangsan,张三,zhangsan@example.com,123456,user
lisi,李四,lisi@example.com,mypass,user
wangwu,王五,wangwu@example.com,pass123,admin
`;

const C = PAGEC;

const useStyles = createStyles(({ css }) => ({
  kpis: css`display:grid;grid-template-columns:repeat(3,1fr);gap:16px;margin-bottom:24px;@media(max-width:860px){grid-template-columns:repeat(1,1fr);}`,
  kpi: css`border:1px solid var(--db-border);border-radius:14px;padding:20px;background:var(--db-card);transition:border-color .16s,box-shadow .16s;&:hover{border-color:color-mix(in srgb,var(--db-primary) 30%,var(--db-border));box-shadow:0 2px 8px color-mix(in srgb,var(--db-primary) 8%,transparent);}`,
  kpiV: css`font-size:28px;font-weight:700;line-height:1.2;`,
  kpiSub: css`font-size:12px;margin-top:4px;`,
  kpiUp: css`color:var(--db-c2);`,
  kpiDim: css`color:var(--db-muted-fg);`,
  kpiLbl: css`font-size:13px;color:var(--db-muted-fg);margin-top:8px;`,
  /* ── 综合搜索框（header 工具条，对齐 agents/skills/prompts 页同款胶囊） ── */
  searchBox: css`
    display:inline-flex;align-items:center;gap:8px;height:${ButtonTokens.height};
    width:248px;padding:0 12px;box-sizing:border-box;
    border:1px solid var(--db-border);border-radius:${ButtonTokens.radiusPill};
    background:var(--db-card);color:var(--db-muted-fg);
    transition:border-color .16s,box-shadow .16s;
    &:focus-within{border-color:var(--db-primary);box-shadow:0 0 0 3px color-mix(in srgb,var(--db-primary) 18%,transparent);}
    @media(max-width:1180px){width:200px;}
    @media(max-width:980px){width:160px;}
  `,
  searchIcon: css`display:flex;flex-shrink:0;`,
  searchInput: css`
    flex:1;min-width:0;height:100%;border:0;outline:none;background:transparent;
    font:13px ${FONT_FAMILY};color:var(--db-fg);&::placeholder{color:var(--db-muted-fg);}
  `,
  table: css`width:100%;border-collapse:collapse;@media(max-width:860px){min-width:760px;}`,
  th: css`text-align:left;font:600 ${TableTokens.thFont}/1 ${FONT_FAMILY};color:var(--db-muted-fg);padding:12px 16px;border-bottom:1px solid var(--db-border);`,
  td: css`padding:${TableTokens.tdPadding};border-bottom:1px solid color-mix(in srgb,var(--db-border) 60%,transparent);font-size:${TableTokens.tdFont};height:${TableTokens.tdHeight};`,
  tr: css`transition:background .12s;&:hover{background:${TableTokens.rowHoverBg};}`,
  userCell: css`display:flex;align-items:center;gap:10px;`,
  avatar: css`width:34px;height:34px;flex:none;border-radius:50%;display:grid;place-items:center;font:600 14px ${FONT_FAMILY};color:var(--db-primary-fg);`,
  userMeta: css`display:flex;flex-direction:column;`,
  userName: css`font-size:13px;font-weight:500;`,
  userSub: css`font-size:12px;color:var(--db-muted-fg);`,
  dim: css`color:var(--db-muted-fg);`,
  /* modal */
  mBody: css`display:flex;flex-direction:column;gap:22px;`,
  /* ── 导入弹框局部：说明→字段表→操作 三段呼吸感布局（仅本弹框用，不动共享 mBody） ── */
  impBody: css`display:flex;flex-direction:column;gap:16px;min-height:min(44vh,400px);`,
  impTable: css`width:100%;border-collapse:collapse;`,
  impTh: css`text-align:left;padding:10px 12px;font:600 12px/1 ${FONT_FAMILY};color:var(--db-muted-fg);border-bottom:1px solid var(--db-border);white-space:nowrap;`,
  impTd: css`padding:10px 12px;font-size:13px;line-height:1.5;border-bottom:1px solid color-mix(in srgb,var(--db-border) 55%,transparent);vertical-align:middle;`,
  impTdMono: css`font-family:'JetBrains Mono',monospace;color:var(--db-fg);white-space:nowrap;`,
  impActions: css`display:flex;align-items:center;justify-content:flex-end;gap:10px;margin-top:auto;`,
  impFile: css`display:inline-flex;align-items:center;justify-content:center;gap:${ButtonTokens.gap};height:${ButtonTokens.height};padding:${ButtonTokens.padding};border:1px solid transparent;border-radius:${ButtonTokens.radiusPill};background:${ButtonTokens.primaryBg};color:${ButtonTokens.primaryFg};font:${ButtonTokens.font} ${FONT_FAMILY};cursor:pointer;transition:opacity .14s;&:hover{opacity:.9;}`,
}));

const UsersPage: React.FC = () => {
  const { styles } = useStyles();
  const messageApi = useAppMessage();
  const modal = useAppModal();
  const [users, setUsers] = useState<UserItem[]>([]);
  const [totalUsers, setTotalUsers] = useState(0);
  const [totalPages, setTotalPages] = useState(1);
  const [page, setPage] = useState(1);
  const [stats, setStats] = useState<{
    total: number;
    active: number;
    today_new: number;
  } | null>(null);
  /** 列表加载态（与统计卡解耦）：搜索击键只闪列表、不闪 KPI 统计 */
  const [listLoading, setListLoading] = useState(false);
  const [search, setSearch] = useState('');

  // 新增
  const [showAdd, setShowAdd] = useState(false);
  const [mName, setMName] = useState('');
  const [mEmail, setMEmail] = useState('');
  const [mRole, setMRole] = useState('user');
  const [mPassword, setMPassword] = useState('');
  const [mFullName, setMFullName] = useState('');
  const [showImport, setShowImport] = useState(false);

  // 编辑
  const [showEdit, setShowEdit] = useState(false);
  const [editUser, setEditUser] = useState<UserItem | null>(null);
  const [editName, setEditName] = useState('');
  const [editEmail, setEditEmail] = useState('');
  const [editRole, setEditRole] = useState('');
  const [editActive, setEditActive] = useState(true);
  const [editPassword, setEditPassword] = useState('');
  const [roleList, setRoleList] = useState<{ id: string; name: string }[]>([]);

  const pageSize = 15;

  // ── 数据加载 ──
  /** 按当前页加载用户列表与统计：搜索词/分页变化自动重新拉取（搜索走后端 search） */
  const load = useCallback(async () => {
    setListLoading(true);
    try {
      const [result, s] = await Promise.all([
        fetchUsers(search.trim() || undefined, page, pageSize),
        fetchUserStats().catch(() => null),
      ]);
      setUsers(result.items);
      setTotalUsers(result.total);
      setTotalPages(result.total_pages);
      setStats(s);
    } catch {
      /* ignore */
    }
    setListLoading(false);
  }, [search, page]);

  useEffect(() => {
    load();
  }, [load]);
  // 初始化角色列表，供新增/编辑表单下拉选择
  useEffect(() => {
    fetchRoles()
      .then(setRoleList)
      .catch(() => {});
  }, []);

  /** 编辑回填：角色取首个，密码留空表示不修改 */
  const openEdit = (u: UserItem) => {
    setEditUser(u);
    setEditName(u.full_name || u.username);
    setEditEmail(u.email);
    setEditRole(u.roles[0] || 'user');
    setEditActive(u.is_active);
    setEditPassword('');
    setShowEdit(true);
  };

  /** 编辑保存：姓名/邮箱必填；密码 ≥6 位才重置，角色变更才重分配，避免多余请求 */
  const handleEdit = async () => {
    if (!editUser) return;
    if (!editName.trim()) {
      messageApi.warning('请填写姓名');
      return;
    }
    if (!editEmail.trim()) {
      messageApi.warning('请填写邮箱');
      return;
    }
    try {
      await updateUser(editUser.id, {
        full_name: editName,
        email: editEmail,
        is_active: editActive,
      });
      if (editPassword.length >= 6) {
        await resetPassword(editUser.id, editPassword);
      }
      if (editRole && editRole !== (editUser.roles[0] || 'user')) {
        await assignRoles(editUser.id, [editRole]);
      }
      messageApi.success('已更新');
      setShowEdit(false);
      load();
    } catch {
      messageApi.error('更新失败');
    }
  };

  /** 启停切换：调用更新接口成功后刷新列表 */
  const handleToggleActive = async (u: UserItem) => {
    try {
      await updateUser(u.id, { is_active: !u.is_active });
      messageApi.success(u.is_active ? '已停用' : '已激活');
      load();
    } catch {
      messageApi.error('操作失败');
    }
  };

  /** 新增用户：必填校验后提交，姓名缺省回退为用户名 */
  const handleCreate = async () => {
    if (!mName.trim()) {
      messageApi.warning('请填写用户名');
      return;
    }
    if (!mEmail.trim()) {
      messageApi.warning('请填写邮箱');
      return;
    }
    if (!mPassword.trim()) {
      messageApi.warning('请填写初始密码');
      return;
    }
    try {
      await createUser({
        username: mName,
        email: mEmail,
        password: mPassword,
        full_name: mFullName || mName,
        role: mRole,
      });
      messageApi.success('用户创建成功');
      setShowAdd(false);
      setMName('');
      setMEmail('');
      setMPassword('');
      setMFullName('');
      load();
    } catch {
      messageApi.error('创建失败');
    }
  };

  /** 下载导入模板：前置 BOM 便于 Excel 识别 UTF-8 中文 */
  const handleDownloadTemplate = () => {
    const blob = new Blob([`﻿${CSV_TEMPLATE}`], {
      type: 'text/csv;charset=utf-8',
    });
    triggerDownload(blob, 'user-import-template.csv');
  };

  /** 解析 CSV 批量导入：跳过表头、过滤用户名/邮箱不全的行，成功后重置 input 以支持重复选择 */
  const handleImport = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = async (ev) => {
      const text = ev.target?.result as string;
      const lines = text.trim().split('\n');
      if (lines.length < 2) {
        messageApi.error('CSV 文件至少需要表头 + 一行数据');
        return;
      }
      const users = lines
        .slice(1)
        .map((line) => {
          const cols = line
            .split(',')
            .map((c) => c.trim().replace(/^"|"$/g, ''));
          return {
            username: cols[0] || '',
            full_name: cols[1] || '',
            email: cols[2] || '',
            password: cols[3] || '123456',
            role: cols[4] || 'user',
          };
        })
        .filter((u) => u.username && u.email);
      if (users.length === 0) {
        messageApi.error('没有有效的用户数据');
        return;
      }
      try {
        const result = await importUsers(users);
        messageApi.success(`成功导入 ${result.created} 个用户`);
        load();
      } catch {
        messageApi.error('导入失败，请检查数据格式');
      }
    };
    reader.readAsText(file);
    // 重置 input 以便重复选择同一文件
    (e.target as HTMLInputElement).value = '';
  };
  return (
    <>
      <PageHeader
        title="用户管理"
        desc="用户账号、角色分配与服务账户管理"
        actions={
          <>
            {/* 综合搜索：用户名/邮箱/姓名（后端 search 三字段 ilike），击键回第一页 */}
            <div className={styles.searchBox}>
              <span className={styles.searchIcon}>
                <SvgIcon width={15} height={15} strokeWidth={1.9}>
                  <circle cx="11" cy="11" r="7" />
                  <path d="m20 20-3.5-3.5" />
                </SvgIcon>
              </span>
              <input
                type="text"
                className={styles.searchInput}
                placeholder="搜索用户名/邮箱/姓名..."
                value={search}
                onChange={(e) => {
                  setSearch(e.target.value);
                  setPage(1); // 搜索条件变化回到第一页，避免停留在旧页码
                }}
              />
            </div>
            <OutlineButton onClick={() => setShowImport(true)}>
              <SvgIcon width={15} height={15} strokeWidth={1.8}>
                <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                <polyline points="17 8 12 3 7 8" />
                <line x1="12" y1="3" x2="12" y2="15" />
              </SvgIcon>
              导入
            </OutlineButton>
            <PrimaryButton onClick={() => setShowAdd(true)}>
              <SvgIcon width={15} height={15} strokeWidth={1.8}>
                <path d="M12 5v14M5 12h14" />
              </SvgIcon>
              添加用户
            </PrimaryButton>
          </>
        }
      />
      {/* ── 统计区（全局统计，与搜索词无关，不受列表加载态闪烁） ── */}
      <div className={styles.kpis}>
        <div className={styles.kpi}>
          <div className={styles.kpiV}>{stats?.total ?? '—'}</div>
          <div className={`${styles.kpiSub} ${styles.kpiDim}`}>
            活跃 {stats?.active ?? '—'}
          </div>
          <div className={styles.kpiLbl}>总用户数</div>
        </div>
        <div className={styles.kpi}>
          <div className={styles.kpiV}>{stats?.today_new ?? '—'}</div>
          <div className={`${styles.kpiSub} ${styles.kpiUp}`}>今日新增</div>
          <div className={styles.kpiLbl}>当日注册</div>
        </div>
        <div className={styles.kpi}>
          <div className={styles.kpiV}>{stats?.active ?? '—'}</div>
          <div className={`${styles.kpiSub} ${styles.kpiUp}`}>活跃用户</div>
          <div className={styles.kpiLbl}>当前活跃</div>
        </div>
      </div>
      {/* ── 用户列表 ── */}
      <Panel title="用户列表" sub={`· ${users.length} 个用户`}>
        <table className={styles.table}>
          <thead>
            <tr>
              <th className={styles.th}>编号</th>
              <th className={styles.th}>用户</th>
              <th className={styles.th}>邮箱</th>
              <th className={styles.th}>角色</th>
              <th className={styles.th} style={{ whiteSpace: 'nowrap' }}>
                状态
              </th>
              <th className={styles.th}>最近登录</th>
              <th className={styles.th}>创建时间</th>
              <th className={styles.th} style={{ whiteSpace: 'nowrap' }}>
                操作
              </th>
            </tr>
          </thead>
          <tbody>
            {listLoading ? (
              <LoadingRow colSpan={8} tdClassName={styles.td} />
            ) : users.length === 0 ? (
              <EmptyRow colSpan={8} label="暂无用户" tdClassName={styles.td} />
            ) : (
              users.map((u) => {
                return (
                  <tr key={u.id} className={styles.tr}>
                    <td className={styles.td}>
                      <CodeCell value={u.code} />
                    </td>
                    <td className={styles.td}>
                      <div className={styles.userCell}>
                        <div
                          className={styles.avatar}
                          style={{
                            background: `linear-gradient(135deg,${C.c1},${C.c4})`,
                          }}
                        >
                          {(u.full_name || u.username)[0]?.toUpperCase() || '?'}
                        </div>
                        <div className={styles.userMeta}>
                          <span className={styles.userName}>
                            {u.full_name || u.username}
                          </span>
                          <span className={styles.userSub}>{u.username}</span>
                        </div>
                      </div>
                    </td>
                    <td className={`${styles.td} ${styles.dim}`}>{u.email}</td>
                    <td className={styles.td}>
                      <span
                        style={{
                          display: 'inline-block',
                          padding: '2px 10px',
                          borderRadius: 999,
                          fontSize: 12,
                          fontWeight: 500,
                          background:
                            u.role_label === 'admin'
                              ? 'color-mix(in srgb, var(--db-primary) 12%, transparent)'
                              : 'color-mix(in srgb, var(--db-accent) 50%, transparent)',
                          color:
                            u.role_label === 'admin'
                              ? 'var(--db-primary)'
                              : 'var(--db-accent-fg)',
                        }}
                      >
                        {u.role_label}
                      </span>
                    </td>
                    <td className={styles.td} style={{ whiteSpace: 'nowrap' }}>
                      <Chip tone={u.is_active ? 'ok' : 'off'}>
                        {u.is_active ? '活跃' : '未激活'}
                      </Chip>
                    </td>
                    <td className={`${styles.td} ${styles.dim}`}>
                      {u.last_login || '—'}
                    </td>
                    <td className={`${styles.td} ${styles.dim}`}>
                      {u.created_at?.slice(0, 10) || '—'}
                    </td>
                    <td className={styles.td} style={{ whiteSpace: 'nowrap' }}>
                      <div style={{ display: 'flex', gap: 4 }}>
                        <button
                          type="button"
                          onClick={() => openEdit(u)}
                          style={{
                            padding: '2px 8px',
                            border: 'none',
                            borderRadius: 4,
                            background: 'transparent',
                            color: 'var(--db-primary)',
                            font: '12px sans-serif',
                            cursor: 'pointer',
                          }}
                        >
                          编辑
                        </button>
                        <button
                          type="button"
                          onClick={() => handleToggleActive(u)}
                          style={{
                            padding: '2px 8px',
                            border: 'none',
                            borderRadius: 4,
                            background: 'transparent',
                            color: u.is_active ? '#d97706' : '#16a34a',
                            font: '12px sans-serif',
                            cursor: 'pointer',
                          }}
                        >
                          {u.is_active ? '停用' : '激活'}
                        </button>
                        {u.username !== 'admin' && (
                          <button
                            type="button"
                            onClick={() =>
                              confirmDelete(
                                modal,
                                {
                                  noun: `用户「${u.username}」`,
                                  onOk: async () => {
                                    await delUser(u.id);
                                    load();
                                  },
                                },
                                messageApi,
                              )
                            }
                            style={{
                              padding: '2px 8px',
                              border: 'none',
                              borderRadius: 4,
                              background: 'transparent',
                              color: 'var(--db-muted-fg)',
                              font: '12px sans-serif',
                              cursor: 'pointer',
                            }}
                            onMouseEnter={(e) =>
                              (e.currentTarget.style.color = '#ef4444')
                            }
                            onMouseLeave={(e) =>
                              (e.currentTarget.style.color =
                                'var(--db-muted-fg)')
                            }
                          >
                            删除
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
        <PaginationBar
          page={page}
          totalPages={totalPages}
          totalItems={totalUsers}
          onChange={setPage}
        />
      </Panel>

      {/* ── 新增用户弹窗 ── */}
      {showAdd && (
        <ModalShell
          open
          onClose={() => setShowAdd(false)}
          title="添加用户"
          width="min(640px,calc(100vw - 32px))"
          bodyStyle={{ padding: '30px 38px 34px' }}
          footer={
            <>
              <CancelButton onClick={() => setShowAdd(false)}>
                取消
              </CancelButton>
              <PrimaryButton onClick={handleCreate}>添加</PrimaryButton>
            </>
          }
        >
          <div className={styles.mBody}>
            {/* 账号信息：用户名 + 姓名并排；窄屏自动折行 */}
            <div
              style={{
                display: 'grid',
                gridTemplateColumns: 'repeat(auto-fit, minmax(250px, 1fr))',
                gap: 20,
              }}
            >
              <FormField label="用户名" required>
                <TextInput
                  type="text"
                  required
                  placeholder="输入用户名"
                  value={mName}
                  onChange={(e) => setMName(e.target.value)}
                />
              </FormField>
              <FormField label="姓名">
                <TextInput
                  type="text"
                  placeholder="输入姓名"
                  value={mFullName}
                  onChange={(e) => setMFullName(e.target.value)}
                />
              </FormField>
            </div>
            <div
              style={{
                display: 'grid',
                gridTemplateColumns: 'repeat(auto-fit, minmax(250px, 1fr))',
                gap: 20,
              }}
            >
              <FormField label="邮箱" required>
                <TextInput
                  type="email"
                  required
                  placeholder="user@example.com"
                  value={mEmail}
                  onChange={(e) => setMEmail(e.target.value)}
                />
              </FormField>
              <FormField label="角色">
                <SelectInput
                  value={mRole}
                  onChange={(e) => setMRole(e.target.value)}
                >
                  {roleList.map((r) => (
                    <option key={r.id} value={r.name}>
                      {r.name === 'admin' ? '超级管理员' : r.name}
                    </option>
                  ))}
                </SelectInput>
              </FormField>
            </div>
            <FormField label="初始密码" required>
              <TextInput
                type="password"
                required
                placeholder="设置初始密码"
                value={mPassword}
                onChange={(e) => setMPassword(e.target.value)}
              />
            </FormField>
          </div>
        </ModalShell>
      )}

      {/* ── 导入用户弹窗 ── */}
      {showImport && (
        <ModalShell
          open
          onClose={() => setShowImport(false)}
          title="导入用户"
          width="min(620px,calc(100vw - 32px))"
          maxHeight="92vh"
        >
          <div className={styles.impBody}>
            <p
              style={{
                fontSize: 13,
                color: 'var(--db-muted-fg)',
                lineHeight: 1.6,
                margin: 0,
              }}
            >
              请上传 CSV 格式文件，包含以下列：
            </p>
            <div style={{ overflowX: 'auto' }}>
              <table className={styles.impTable}>
                <thead>
                  <tr>
                    {['列名', '字段', '必填', '说明'].map((h) => (
                      <th key={h} className={styles.impTh}>
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {[
                    ['username', '用户名', '✅', '唯一，2-64 字符'],
                    ['full_name', '姓名', '', '可选，默认同用户名'],
                    ['email', '邮箱', '✅', '如 user@example.com'],
                    ['password', '密码', '', '默认 123456'],
                    ['role', '角色', '', '角色名（如 user / admin）'],
                  ].map((r) => (
                    <tr key={r[0]}>
                      {r.map((c, j) => {
                        // 单元格文本可能重复，用列位置 key
                        const cellKey = `td-${j}`;
                        return (
                          <td
                            key={cellKey}
                            className={`${styles.impTd}${j === 0 ? ` ${styles.impTdMono}` : ''}`}
                          >
                            {c}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className={styles.impActions}>
              <CancelButton onClick={handleDownloadTemplate}>
                下载模板
              </CancelButton>
              <label className={styles.impFile}>
                <SvgIcon width={15} height={15} strokeWidth={1.8}>
                  <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                  <polyline points="17 8 12 3 7 8" />
                  <line x1="12" y1="3" x2="12" y2="15" />
                </SvgIcon>
                上传 CSV
                <input
                  type="file"
                  accept=".csv"
                  style={{ display: 'none' }}
                  onChange={(e) => {
                    handleImport(e);
                    setShowImport(false);
                  }}
                />
              </label>
            </div>
          </div>
        </ModalShell>
      )}
      {/* ── 编辑用户弹窗 ── */}
      {showEdit && editUser && (
        <ModalShell
          open
          onClose={() => setShowEdit(false)}
          title="编辑用户"
          width="min(640px,calc(100vw - 32px))"
          bodyStyle={{ padding: '30px 38px 34px' }}
          footer={
            <>
              <CancelButton onClick={() => setShowEdit(false)}>
                取消
              </CancelButton>
              <PrimaryButton onClick={handleEdit}>保存</PrimaryButton>
            </>
          }
        >
          <div className={styles.mBody}>
            {/* 基础信息：姓名 + 邮箱并排；窄屏自动折行 */}
            <div
              style={{
                display: 'grid',
                gridTemplateColumns: 'repeat(auto-fit, minmax(250px, 1fr))',
                gap: 20,
              }}
            >
              <FormField label="姓名" required>
                <TextInput
                  type="text"
                  required
                  value={editName}
                  onChange={(e) => setEditName(e.target.value)}
                />
              </FormField>
              <FormField label="邮箱" required>
                <TextInput
                  type="email"
                  required
                  value={editEmail}
                  onChange={(e) => setEditEmail(e.target.value)}
                />
              </FormField>
            </div>
            <div
              style={{
                display: 'grid',
                gridTemplateColumns: 'repeat(auto-fit, minmax(250px, 1fr))',
                gap: 20,
              }}
            >
              <FormField label="角色">
                <SelectInput
                  value={editRole}
                  onChange={(e) => setEditRole(e.target.value)}
                >
                  {roleList.map((r) => (
                    <option key={r.id} value={r.name}>
                      {r.name === 'admin' ? '超级管理员' : r.name}
                    </option>
                  ))}
                </SelectInput>
              </FormField>
              <FormField label="状态">
                {/* 与左侧角色下拉等高（40px），胶囊按钮组垂直居中 */}
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 10,
                    height: 40,
                  }}
                >
                  <button
                    type="button"
                    onClick={() => setEditActive(true)}
                    style={{
                      padding: '4px 14px',
                      border: editActive
                        ? '2px solid #16a34a'
                        : '2px solid var(--db-border)',
                      borderRadius: 999,
                      background: editActive
                        ? 'color-mix(in srgb, #22c55e 10%, transparent)'
                        : 'transparent',
                      color: editActive ? '#16a34a' : 'var(--db-muted-fg)',
                      font: '500 13px/1 sans-serif',
                      cursor: 'pointer',
                    }}
                  >
                    活跃
                  </button>
                  <button
                    type="button"
                    onClick={() => setEditActive(false)}
                    style={{
                      padding: '4px 14px',
                      border: !editActive
                        ? '2px solid var(--db-muted-fg)'
                        : '2px solid var(--db-border)',
                      borderRadius: 999,
                      background: !editActive
                        ? 'color-mix(in srgb, var(--db-muted-fg) 10%, transparent)'
                        : 'transparent',
                      color: !editActive
                        ? 'var(--db-muted-fg)'
                        : 'var(--db-muted-fg)',
                      font: '500 13px/1 sans-serif',
                      cursor: 'pointer',
                    }}
                  >
                    停用
                  </button>
                </div>
              </FormField>
            </div>
            <FormField label="新密码（留空不修改）">
              <TextInput
                type="password"
                placeholder="留空则不修改"
                value={editPassword}
                onChange={(e) => setEditPassword(e.target.value)}
              />
            </FormField>
          </div>
        </ModalShell>
      )}
    </>
  );
};
export default UsersPage;
