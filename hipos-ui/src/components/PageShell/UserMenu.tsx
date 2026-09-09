/**
 * UserMenu — 顶部条右侧用户菜单。
 * 头像 + 用户名 + 下拉菜单（用户信息 / API 密钥 / 修改密码 / 退出登录）。
 * 下拉浮层 absolute 相对触发点向下展开；三个弹窗 fixed 居中，均自包含。
 * 依赖外层注入 --db-* CSS 变量（PageShell .root），故弹窗留在原 DOM 位、不 portal 出树。
 * 注意：弹窗 fixed 居中的前提是祖先链无 filter/backdrop-filter/transform 等
 * containing-block 源（TabsBar 顶栏因此不使用 backdrop-filter 毛玻璃）。
 */
import { request, useModel } from '@umijs/max';
import { createStyles } from 'antd-style';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useAppMessage, useAppModal } from '@/infra/useAppMessage';
import { FONT_FAMILY } from '@/styles/form-tokens';
import type { ApiKeyCreateResult, ApiKeyItem } from './service';
import {
  createApiKey,
  deleteApiKey,
  fetchApiKeys,
  updateApiKeyScopes,
} from './service';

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

const fmtKeyTime = (iso: string) => iso.replace('T', ' ').slice(0, 16);

/** 密钥表格列模板：表头与数据行共享，保证跨行对齐。名称/密钥/作用域可伸缩，时间/状态/操作固定 */
const KEY_COLS = 'minmax(0,1fr) minmax(0,1fr) 100px 64px minmax(0,1.3fr) 74px';

/* ── styles ────────────────────────────────────────────── */
const useStyles = createStyles(({ css }) => ({
  root: css`position:relative;margin-left:auto;flex-shrink:0;display:flex;align-items:center;`,
  trigger: css`
    display:flex;align-items:center;gap:8px;padding:2px 8px 2px 4px;border:0;border-radius:999px;
    background:transparent;color:var(--db-fg);cursor:pointer;transition:background .14s;
    &:hover{background:color-mix(in srgb,var(--db-muted) 60%,transparent);}
  `,
  avatar: css`
    width:28px;height:28px;flex-shrink:0;border-radius:50%;display:grid;place-items:center;
    font:600 13px/1 ${FONT_FAMILY};color:var(--db-primary-fg);
    background:linear-gradient(135deg,var(--db-chart1,#557fff),var(--db-chart4,#0043ad));
  `,
  name: css`
    max-width:120px;font-size:13px;line-height:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
    @media(max-width:860px){display:none;}
  `,
  chevron: css`width:14px;height:14px;flex-shrink:0;color:var(--db-muted-fg);`,
  /* 下拉浮层：遮罩盖页面点击关闭，菜单 absolute 相对 root 向下展开 */
  menuMask: css`position:fixed;inset:0;z-index:40;`,
  menu: css`
    position:absolute;top:calc(100% + 6px);right:0;width:228px;z-index:41;
    background:var(--db-card);border:1px solid var(--db-border);border-radius:12px;
    box-shadow:0 8px 32px color-mix(in srgb,var(--db-fg) 14%,transparent);
    overflow:hidden;padding:4px;
  `,
  menuItem: css`
    display:flex;align-items:center;gap:8px;width:100%;padding:9px 12px;border:0;border-radius:8px;
    background:transparent;color:var(--db-fg);font:14px ${FONT_FAMILY};text-align:left;cursor:pointer;
    transition:background .12s;
    &:hover{background:var(--db-muted);}
  `,
  menuItemDanger: css`color:#ef4444;`,
  /* 弹窗通用（fixed 居中，不依赖触发点） */
  backdrop: css`position:fixed;inset:0;background:rgba(14,17,21,0.3);z-index:66;`,
  card: css`
    position:fixed;top:50%;left:50%;transform:translate(-50%,-50%);
    background:var(--db-card);border:1px solid var(--db-border);border-radius:19.2px;
    box-shadow:0 8px 32px color-mix(in srgb,var(--db-fg) 12%,transparent);z-index:67;
  `,
  cardHeader: css`
    display:flex;justify-content:space-between;align-items:center;
    padding:20px 24px 16px;border-bottom:1px solid var(--db-border);
  `,
  cardTitle: css`font-size:16px;font-weight:600;`,
  close: css`
    width:24px;height:24px;display:grid;place-items:center;border:0;border-radius:999px;
    background:transparent;color:var(--db-muted-fg);cursor:pointer;
  `,
  cardBody: css`padding:24px;`,
  cardFooter: css`
    display:flex;justify-content:flex-end;gap:10px;padding:16px 24px;border-top:1px solid var(--db-border);
  `,
  btnPrimary: css`
    height:38px;padding:0 16px;border:0;border-radius:999px;background:var(--db-primary);
    color:var(--db-primary-fg);font:500 14px/1 ${FONT_FAMILY};cursor:pointer;
  `,
  btnGhost: css`
    height:38px;padding:0 16px;border:1px solid var(--db-border);border-radius:999px;
    background:var(--db-muted);color:var(--db-fg);font:500 14px/1 ${FONT_FAMILY};cursor:pointer;
  `,
  input: css`
    width:100%;height:38px;padding:0 12px;border:1px solid var(--db-border);border-radius:10px;
    font:14px ${FONT_FAMILY};color:var(--db-fg);background:var(--db-card);outline:none;box-sizing:border-box;
  `,
  field: css`margin-bottom:16px;`,
  label: css`display:block;font-size:12px;font-weight:500;margin-bottom:6px;`,
  avatarBig: css`
    width:52px;height:52px;border-radius:50%;display:grid;place-items:center;font-size:22px;font-weight:600;
    color:var(--db-primary-fg);
    background:linear-gradient(135deg,var(--db-chart1,#557fff),var(--db-chart4,#0043ad));
  `,
  infoRow: css`
    display:flex;justify-content:space-between;padding:8px 0;font-size:14px;border-bottom:1px solid var(--db-border);
    &:last-child{border-bottom:0;}
  `,
  pwdEye: css`
    position:absolute;right:8px;top:50%;transform:translateY(-50%);display:grid;place-items:center;
    width:28px;height:28px;border:0;border-radius:6px;background:transparent;color:var(--db-muted-fg);cursor:pointer;
  `,
  keyScroll: css`padding:24px;max-height:420px;overflow-y:auto;`,
  keyItem: css`padding:12px 0;border-bottom:1px solid var(--db-border);&:last-child{border-bottom:0;}`,
  /* margin-top:与上方创建区/提示条拉开距离，形成「新建 → 列表」两段节奏；padding-bottom 撑出表头下沿到首行的呼吸 */
  keyHead: css`
    display:grid;grid-template-columns:${KEY_COLS};column-gap:12px;
    margin-top:20px;padding:0 0 10px;
    border-bottom:1px solid var(--db-border);color:var(--db-muted-fg);font:600 11px/1 ${FONT_FAMILY};
  `,
  keyRow: css`
    display:grid;grid-template-columns:${KEY_COLS};column-gap:12px;align-items:center;
  `,
  /* scope 单元格：等宽文本 + 编辑钮；编辑态展开为整行编辑条(scopeEditRow)，避免窄列里挤输入框 */
  keyScopes: css`display:flex;align-items:center;gap:8px;min-width:0;font-size:12px;`,
  scopeEditRow: css`
    display:flex;align-items:center;gap:8px;margin-top:10px;padding:9px 12px;border-radius:10px;
    background:color-mix(in srgb,var(--db-muted) 40%,transparent);
  `,
  scopeText: css`font:12px 'JetBrains Mono',monospace;color:var(--db-accent);flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;`,
  scopeInput: css`flex:1;min-width:0;height:28px;padding:0 8px;border:1px solid var(--db-border);border-radius:8px;font:12px 'JetBrains Mono',monospace;color:var(--db-fg);background:var(--db-card);outline:none;box-sizing:border-box;`,
  scopeBtn: css`flex:none;height:26px;padding:0 10px;border:1px solid var(--db-border);border-radius:999px;background:var(--db-muted);color:var(--db-muted-fg);font:500 12px/1 ${FONT_FAMILY};cursor:pointer;`,
  scopeSave: css`flex:none;height:26px;padding:0 10px;border:0;border-radius:999px;background:var(--db-primary);color:var(--db-primary-fg);font:500 12px/1 ${FONT_FAMILY};cursor:pointer;`,
  keyName: css`min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:13px;font-weight:500;`,
  keyVal: css`min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font:12px 'JetBrains Mono',monospace;color:var(--db-muted-fg);`,
  keyTime: css`font-size:12px;color:var(--db-muted-fg);white-space:nowrap;`,
  chip: css`justify-self:start;display:inline-flex;align-items:center;gap:5px;padding:2px 9px;border-radius:999px;font:500 11px ${FONT_FAMILY};&::before{content:'';width:5px;height:5px;border-radius:50%;background:currentColor;}`,
  chipOk: css`background:color-mix(in srgb,var(--db-primary) 18%,transparent);color:var(--db-primary);`,
  chipDim: css`background:color-mix(in srgb,var(--db-muted-fg) 16%,transparent);color:var(--db-muted-fg);`,
  keyOpsBtn: css`
    justify-self:start;height:30px;min-width:62px;padding:0 14px;border:0;border-radius:999px;
    background:var(--db-muted);color:#ef4444;font:500 12px/1 ${FONT_FAMILY};white-space:nowrap;cursor:pointer;
    transition:background .14s;
    &:hover{background:color-mix(in srgb,#ef4444 14%,var(--db-muted));}
  `,
  keyEmpty: css`padding:32px 0;text-align:center;font-size:13px;color:var(--db-muted-fg);`,
}));

/* ── component ─────────────────────────────────────────── */
const UserMenu: React.FC = () => {
  const { styles } = useStyles();
  const messageApi = useAppMessage();
  const modal = useAppModal();
  const { initialState } = useModel('@@initialState');
  const user = initialState?.currentUser;
  const username = user?.name || user?.userid || '管理员';
  const avatarLetter = username[0]?.toUpperCase() || '管';
  const roleLabel =
    initialState?.currentUser?.access === 'admin' ? '管理员' : '普通用户';

  // 下拉菜单
  const [menuOpen, setMenuOpen] = useState(false);
  const [infoOpen, setInfoOpen] = useState(false);
  const [pwdOpen, setPwdOpen] = useState(false);
  const [oldPwd, setOldPwd] = useState('');
  const [newPwd, setNewPwd] = useState('');
  const [confirmPwd, setConfirmPwd] = useState('');
  const [showPwd, setShowPwd] = useState(false);
  const [pwdSubmitting, setPwdSubmitting] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);
  // 点击下拉外部任意处关闭（mousedown 阶段判断，早于 click，避免与触发按钮点击竞态）
  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node))
        setMenuOpen(false);
    };
    if (menuOpen) document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, [menuOpen]);
  /** 退出登录：清除本地 token 后整页跳转登录页（不依赖后端会话失效接口） */
  const doLogout = () => {
    localStorage.removeItem('hipos-token');
    window.location.href = '/user/login';
  };

  // 强制首登改密（交付默认口令建档用户）：登录后自动弹出改密弹窗。
  // 可手动关闭，但改密前业务端点被后端拦截（403），改密成功重登才解除。
  const mustResetPassword = Boolean(initialState?.mustChangePassword);
  useEffect(() => {
    if (mustResetPassword) {
      setOldPwd('');
      setNewPwd('');
      setConfirmPwd('');
      setShowPwd(false);
      setPwdOpen(true);
    }
  }, [mustResetPassword]);

  /** 修改密码：调用后端 change-password（校验旧密码 + 复杂度，成功后吊销其余
   *  token 并清 cookie），随后登出回登录页用新密码重登。 */
  const handleChangePassword = async () => {
    if (!oldPwd || !newPwd || newPwd !== confirmPwd) {
      messageApi.warning('请填写完整且确保两次密码一致');
      return;
    }
    if (newPwd.length < 8) {
      messageApi.warning('新密码至少 8 位');
      return;
    }
    setPwdSubmitting(true);
    try {
      await request('/api/v1/auth/change-password', {
        method: 'POST',
        data: { old_password: oldPwd, new_password: newPwd },
      });
      messageApi.success('密码修改成功，请重新登录');
      setPwdOpen(false);
      doLogout();
    } catch {
      // 失败（旧密码错误/强度不足）为后端 4xx：全局 errorConfig 已弹后端 detail，不重复提示
    } finally {
      setPwdSubmitting(false);
    }
  };

  // API 密钥弹窗
  const [apiKeyOpen, setApiKeyOpen] = useState(false);
  const [apiKeys, setApiKeys] = useState<ApiKeyItem[]>([]);
  const [created, setCreated] = useState<ApiKeyCreateResult | null>(null);
  const [keyName, setKeyName] = useState('');
  const [keyLoading, setKeyLoading] = useState(false);
  const [keyCreating, setKeyCreating] = useState(false);
  const [editingScopeId, setEditingScopeId] = useState<string | null>(null);
  const [editingScopes, setEditingScopes] = useState('');

  /** 拉取 API 密钥列表：弹窗打开时触发，保证每次展示最新数据 */
  const loadKeys = useCallback(async () => {
    setKeyLoading(true);
    try {
      setApiKeys(await fetchApiKeys());
    } catch {
      /* ignore */
    }
    setKeyLoading(false);
  }, []);

  useEffect(() => {
    if (apiKeyOpen) {
      setEditingScopeId(null); // 重开弹窗复位 scope 编辑态，避免残留上次行
      loadKeys();
    }
  }, [apiKeyOpen, loadKeys]);

  const handleCreateKey = async () => {
    if (!keyName.trim()) {
      messageApi.warning('请输入密钥名称');
      return;
    }
    setKeyCreating(true);
    try {
      const result = await createApiKey(keyName.trim());
      setCreated(result);
      setKeyName('');
      setApiKeys(await fetchApiKeys());
    } catch {
      messageApi.error('创建失败');
    }
    setKeyCreating(false);
  };

  const handleDeleteKey = (item: ApiKeyItem) => {
    modal.confirm({
      title: '删除 API 密钥',
      content: `确定要删除「${item.name}」吗？删除后该密钥将立即失效。`,
      okText: '删除',
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: async () => {
        try {
          await deleteApiKey(item.id);
          setApiKeys((prev) => prev.filter((k) => k.id !== item.id));
        } catch {
          messageApi.error('删除失败');
        }
      },
    });
  };

  /** 进入 scope 编辑态：以该 key 当前 scope 为初值 */
  const startEditScope = (item: ApiKeyItem) => {
    setEditingScopeId(item.id);
    setEditingScopes(item.scopes || '*');
  };

  const cancelEditScope = () => setEditingScopeId(null);

  /** 保存 scope 变更：PATCH 后重拉列表，让 scope 即时生效可见 */
  const handleSaveScope = async (item: ApiKeyItem) => {
    const scopes = editingScopes.trim();
    if (!scopes) {
      messageApi.warning('scope 不能为空');
      return;
    }
    try {
      await updateApiKeyScopes(item.id, scopes);
      setEditingScopeId(null);
      setApiKeys(await fetchApiKeys());
      messageApi.success('权限范围已更新');
    } catch {
      messageApi.error(
        '更新失败：scope 需为 resource:action（如 chat:write）、逗号分隔多项，或 * 表示全部',
      );
    }
  };

  // 菜单项：点击关闭下拉并打开对应弹窗（打开前重置弹窗表单，避免残留上次输入）
  const menuItems = [
    {
      label: '👤 用户信息',
      action: () => {
        setMenuOpen(false);
        setInfoOpen(true);
      },
    },
    {
      label: '🔑 API 密钥',
      action: () => {
        setMenuOpen(false);
        setCreated(null);
        setKeyName('');
        setApiKeyOpen(true);
      },
    },
    {
      label: '🔑 修改密码',
      action: () => {
        setMenuOpen(false);
        setOldPwd('');
        setNewPwd('');
        setConfirmPwd('');
        setShowPwd(false);
        setPwdOpen(true);
      },
    },
    { label: '↗ 退出登录', action: doLogout, danger: true },
  ];

  return (
    <>
      <div ref={menuRef} className={styles.root}>
        <button
          type="button"
          className={styles.trigger}
          onClick={() => setMenuOpen(!menuOpen)}
          aria-label="用户菜单"
        >
          <span className={styles.avatar}>{avatarLetter}</span>
          <span className={styles.name}>{username}</span>
          <span className={styles.chevron}>
            {svg(14, 14, 1.7, <path d="m6 9 6 6 6-6" />)}
          </span>
        </button>
        {menuOpen && (
          <>
            <div
              className={styles.menuMask}
              onClick={() => setMenuOpen(false)}
            />
            <div className={styles.menu}>
              {menuItems.map((item) => (
                <button
                  key={item.label}
                  type="button"
                  className={`${styles.menuItem}${item.danger ? ` ${styles.menuItemDanger}` : ''}`}
                  onClick={item.action}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </>
        )}
      </div>

      {/* 用户信息弹窗 */}
      {infoOpen && (
        <>
          <div className={styles.backdrop} onClick={() => setInfoOpen(false)} />
          <div
            className={styles.card}
            style={{ width: 'min(520px, calc(100vw - 32px))' }}
          >
            <div className={styles.cardHeader}>
              <span className={styles.cardTitle}>用户信息</span>
              <button
                type="button"
                className={styles.close}
                onClick={() => setInfoOpen(false)}
              >
                {svg(
                  14,
                  14,
                  2,
                  <>
                    <line x1="18" y1="6" x2="6" y2="18" />
                    <line x1="6" y1="6" x2="18" y2="18" />
                  </>,
                )}
              </button>
            </div>
            <div className={styles.cardBody}>
              <div style={{ display: 'flex', gap: 14, marginBottom: 20 }}>
                <span className={styles.avatarBig}>{avatarLetter}</span>
                <div>
                  <div style={{ fontSize: 16, fontWeight: 600 }}>
                    {username}
                  </div>
                  <div
                    style={{
                      fontSize: 13,
                      color: 'var(--db-muted-fg)',
                      marginTop: 2,
                    }}
                  >
                    {roleLabel}
                  </div>
                </div>
              </div>
              {[`用户名:${username}`, `角色:${roleLabel}`, '状态:已登录'].map(
                (item) => {
                  const [l, v] = item.split(':');
                  return (
                    <div key={item} className={styles.infoRow}>
                      <span style={{ color: 'var(--db-muted-fg)' }}>{l}</span>
                      <span
                        style={{
                          color: v === '已登录' ? '#16a34a' : 'inherit',
                        }}
                      >
                        {v}
                      </span>
                    </div>
                  );
                },
              )}
            </div>
            <div className={styles.cardFooter}>
              <button
                type="button"
                className={styles.btnGhost}
                onClick={() => setInfoOpen(false)}
              >
                关闭
              </button>
            </div>
          </div>
        </>
      )}

      {/* 修改密码弹窗 */}
      {pwdOpen && (
        <>
          <div className={styles.backdrop} onClick={() => setPwdOpen(false)} />
          <div
            className={styles.card}
            style={{ width: 'min(520px, calc(100vw - 32px))' }}
          >
            <div className={styles.cardHeader}>
              <span className={styles.cardTitle}>
                修改密码{mustResetPassword ? '（首次登录需先改密）' : ''}
              </span>
              <button
                type="button"
                className={styles.close}
                onClick={() => setPwdOpen(false)}
              >
                {svg(
                  14,
                  14,
                  2,
                  <>
                    <line x1="18" y1="6" x2="6" y2="18" />
                    <line x1="6" y1="6" x2="18" y2="18" />
                  </>,
                )}
              </button>
            </div>
            <div className={styles.cardBody}>
              {[
                ['旧密码', oldPwd, setOldPwd] as const,
                ['新密码', newPwd, setNewPwd] as const,
                ['确认密码', confirmPwd, setConfirmPwd] as const,
              ].map(([label, val, setter]) => (
                <div key={label} className={styles.field}>
                  <label
                    htmlFor={`pwd-field-${label}`}
                    className={styles.label}
                  >
                    {label}
                  </label>
                  <div style={{ position: 'relative' }}>
                    <input
                      id={`pwd-field-${label}`}
                      type={showPwd ? 'text' : 'password'}
                      value={val}
                      onChange={(e) => setter(e.target.value)}
                      className={styles.input}
                      style={{ paddingRight: 40 }}
                    />
                    <button
                      type="button"
                      className={styles.pwdEye}
                      onClick={() => setShowPwd(!showPwd)}
                    >
                      {showPwd
                        ? svg(
                            16,
                            16,
                            1.6,
                            <>
                              <path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24" />
                              <line x1="1" y1="1" x2="23" y2="23" />
                            </>,
                          )
                        : svg(
                            16,
                            16,
                            1.6,
                            <>
                              <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8Z" />
                              <circle cx="12" cy="12" r="3" />
                            </>,
                          )}
                    </button>
                  </div>
                </div>
              ))}
            </div>
            <div className={styles.cardFooter}>
              <button
                type="button"
                className={styles.btnGhost}
                onClick={() => setPwdOpen(false)}
              >
                取消
              </button>
              <button
                type="button"
                className={styles.btnPrimary}
                disabled={pwdSubmitting}
                onClick={handleChangePassword}
              >
                {pwdSubmitting ? '提交中...' : '确认修改'}
              </button>
            </div>
          </div>
        </>
      )}

      {/* API 密钥弹窗 */}
      {apiKeyOpen && (
        <>
          <div
            className={styles.backdrop}
            onClick={() => setApiKeyOpen(false)}
          />
          <div
            className={styles.card}
            style={{ width: 'min(680px, calc(100vw - 32px))' }}
          >
            <div className={styles.cardHeader}>
              <span className={styles.cardTitle}>API 密钥</span>
              <button
                type="button"
                className={styles.close}
                onClick={() => setApiKeyOpen(false)}
              >
                {svg(
                  14,
                  14,
                  2,
                  <>
                    <line x1="18" y1="6" x2="6" y2="18" />
                    <line x1="6" y1="6" x2="18" y2="18" />
                  </>,
                )}
              </button>
            </div>
            <div className={styles.keyScroll}>
              <div className={styles.field}>
                <label htmlFor="api-key-name" className={styles.label}>
                  密钥名称
                  <span style={{ color: '#ef4444', marginLeft: 2 }}>*</span>
                </label>
                <div style={{ display: 'flex', gap: 8 }}>
                  <input
                    id="api-key-name"
                    value={keyName}
                    maxLength={128}
                    placeholder="如：生产环境"
                    onChange={(e) => setKeyName(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') handleCreateKey();
                    }}
                    className={styles.input}
                    style={{ flex: 1, minWidth: 0 }}
                  />
                  <button
                    type="button"
                    onClick={handleCreateKey}
                    disabled={keyCreating}
                    className={styles.btnPrimary}
                    style={{ opacity: keyCreating ? 0.6 : 1 }}
                  >
                    创建
                  </button>
                </div>
              </div>
              {created && (
                <div
                  style={{
                    padding: '12px 14px',
                    background:
                      'color-mix(in srgb,var(--db-accent) 30%,transparent)',
                    borderRadius: 10,
                    marginBottom: 16,
                  }}
                >
                  <span style={{ fontWeight: 600, fontSize: 13 }}>
                    密钥已创建，请立即复制保存：
                  </span>
                  <span
                    style={{
                      display: 'block',
                      font: "13px 'JetBrains Mono',monospace",
                      wordBreak: 'break-all',
                      marginTop: 4,
                    }}
                  >
                    {created.key}
                  </span>
                  <div
                    style={{
                      marginTop: 4,
                      fontSize: 12,
                      color: 'var(--db-muted-fg)',
                    }}
                  >
                    {created.message}
                  </div>
                </div>
              )}
              {keyLoading ? (
                <div className={styles.keyEmpty}>加载中...</div>
              ) : apiKeys.length === 0 ? (
                <div className={styles.keyEmpty}>暂无 API 密钥</div>
              ) : (
                <>
                  <div className={styles.keyHead}>
                    <span>密钥名称</span>
                    <span>密钥</span>
                    <span>创建时间</span>
                    <span>状态</span>
                    <span>作用域</span>
                    <span>操作</span>
                  </div>
                  {apiKeys.map((k) => {
                    const editing = editingScopeId === k.id;
                    return (
                      <div key={k.id} className={styles.keyItem}>
                        <div className={styles.keyRow}>
                          <span className={styles.keyName} title={k.name}>
                            {k.name}
                          </span>
                          <span className={styles.keyVal}>
                            {k.key_prefix}****
                          </span>
                          <span className={styles.keyTime}>
                            {fmtKeyTime(k.created_at)}
                          </span>
                          <span
                            className={`${styles.chip} ${k.is_active ? styles.chipOk : styles.chipDim}`}
                          >
                            {k.is_active ? '已启用' : '已停用'}
                          </span>
                          <div className={styles.keyScopes}>
                            <span
                              className={styles.scopeText}
                              title={k.scopes || '*'}
                            >
                              {k.scopes || '*'}
                            </span>
                            {/* 编辑态行下方已有整行编辑条，隐藏此钮避免重入把未保存输入重置回初值 */}
                            {!editing && (
                              <button
                                type="button"
                                className={styles.scopeBtn}
                                onClick={() => startEditScope(k)}
                              >
                                编辑
                              </button>
                            )}
                          </div>
                          <button
                            type="button"
                            className={styles.keyOpsBtn}
                            onClick={() => handleDeleteKey(k)}
                          >
                            删除
                          </button>
                        </div>
                        {editing && (
                          <div className={styles.scopeEditRow}>
                            <span className={styles.keyTime}>scope</span>
                            <input
                              value={editingScopes}
                              placeholder="chat:read,chat:write 或 *"
                              spellCheck={false}
                              // biome-ignore lint/a11y/noAutofocus: 编辑条由点击「编辑」显式展开，聚焦输入框是预期的对话框式行为
                              autoFocus
                              onChange={(e) => setEditingScopes(e.target.value)}
                              onKeyDown={(e) => {
                                if (e.key === 'Enter') handleSaveScope(k);
                                if (e.key === 'Escape') cancelEditScope();
                              }}
                              className={styles.scopeInput}
                            />
                            <button
                              type="button"
                              className={styles.scopeSave}
                              onClick={() => handleSaveScope(k)}
                            >
                              保存
                            </button>
                            <button
                              type="button"
                              className={styles.scopeBtn}
                              onClick={cancelEditScope}
                            >
                              取消
                            </button>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </>
              )}
            </div>
            <div className={styles.cardFooter}>
              <button
                type="button"
                className={styles.btnGhost}
                onClick={() => setApiKeyOpen(false)}
              >
                关闭
              </button>
            </div>
          </div>
        </>
      )}
    </>
  );
};

export default UserMenu;
