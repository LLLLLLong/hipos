/**
 * 连接器管理 —— 配置外部系统（Webhook/REST）连接器，供工作流节点同步调用。
 * 路由: /connectors
 */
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
  TextArea,
  TextInput,
} from '@/components';
import ModalShell from '@/components/ModalShell';
import { useAppMessage, useAppModal } from '@/infra/useAppMessage';
import { fetchWorkflows } from '@/pages/workflow/service';
import { ButtonTokens, FONT_FAMILY, TableTokens } from '@/styles/form-tokens';
import type {
  ConnectorActionItem,
  ConnectorActionParam,
  ConnectorCall,
  ConnectorGrant,
  ConnectorItem,
  FailedCall,
} from './service';
import {
  batchRetryCalls,
  createActionGrant,
  createConnector,
  createConnectorAction,
  deleteActionGrant,
  deleteConnector,
  deleteConnectorAction,
  fetchActionGrants,
  fetchAnomalyCalls,
  fetchConnectorActions,
  fetchConnectorCalls,
  fetchConnectors,
  replayDeniedCall,
  retryCall,
  testConnector,
  updateConnector,
  updateConnectorAction,
} from './service';

const TYPE_LABEL: Record<string, string> = {
  webhook: 'Webhook',
  rest: 'REST API',
};
const AUTH_LABEL: Record<string, string> = {
  none: '无认证',
  bearer: 'Bearer Token',
  api_key: 'API Key',
  custom_header: '自定义 Header',
};
/** 调用状态徽标映射（success/failed/pending/denied → Chip tone + 文案）。 */
const CALL_STATUS: Record<
  string,
  { label: string; tone: 'ok' | 'err' | 'run' | 'off' }
> = {
  success: { label: '成功', tone: 'ok' },
  failed: { label: '失败', tone: 'err' },
  pending: { label: '待回调', tone: 'run' },
  denied: { label: '被拒', tone: 'run' },
};

const ACTION_METHODS = ['GET', 'POST', 'PUT', 'PATCH', 'DELETE'];
/** 动作入参类型（params_schema.type 合法取值，与后端白名单一致）。 */
const PARAM_TYPES = ['string', 'int', 'float', 'bool', 'array', 'object'];
const PARAM_TYPE_LABEL: Record<string, string> = {
  string: '文本 string',
  int: '整数 int',
  float: '浮点 float',
  bool: '布尔 bool',
  array: '数组 array',
  object: '对象 object',
};
/** 危险等级徽标：语义色 read=蓝/write=橙/destructive=红（Chip 无色板，内联 pill）。 */
const DANGER_META: Record<string, { label: string; color: string }> = {
  read: { label: '只读', color: '#2563eb' },
  write: { label: '写', color: '#ea580c' },
  destructive: { label: '破坏性', color: '#dc2626' },
};

/** 时间列格式化：iso → YYYY-MM-DD HH:mm。 */
function fmtTime(iso?: string): string {
  return iso ? iso.slice(0, 16).replace('T', ' ') : '—';
}

/** 危险等级徽标：语义色内联 pill（只读蓝 / 写橙 / 破坏性红，Chip 无色板）。 */
const DangerPill: React.FC<{ danger: string }> = ({ danger }) => {
  const meta = DANGER_META[danger] || {
    label: danger || '未知',
    color: '#64748b',
  };
  return (
    <span
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        padding: '2px 10px',
        borderRadius: 999,
        fontSize: 12,
        fontWeight: 600,
        background: `color-mix(in srgb, ${meta.color} 12%, transparent)`,
        color: meta.color,
        whiteSpace: 'nowrap',
      }}
    >
      {meta.label}
    </span>
  );
};

/** 动作入参契约编辑行（name/type/required/description）。 */
interface ParamRow {
  name: string;
  type: string;
  required: boolean;
  description: string;
}

/** 操作列小按钮（编辑/调用记录/测试/删除共用，防 4 份重复内联样式）。 */
const ActionBtn: React.FC<{
  onClick?: () => void;
  tone?: 'primary' | 'muted' | 'danger';
  disabled?: boolean;
  title?: string;
  children: React.ReactNode;
}> = ({ onClick, tone = 'primary', disabled = false, title, children }) => {
  const danger = tone === 'danger';
  const color =
    tone === 'primary' && !disabled
      ? 'var(--db-primary)'
      : 'var(--db-muted-fg)';
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      title={title}
      onMouseEnter={
        danger && !disabled
          ? (e) => (e.currentTarget.style.color = '#ef4444')
          : undefined
      }
      onMouseLeave={
        danger
          ? (e) => (e.currentTarget.style.color = 'var(--db-muted-fg)')
          : undefined
      }
      style={{
        padding: '2px 8px',
        border: 'none',
        borderRadius: 4,
        background: 'transparent',
        color,
        font: '12px sans-serif',
        cursor: disabled ? 'default' : 'pointer',
        opacity: disabled ? 0.5 : 1,
      }}
    >
      {children}
    </button>
  );
};

/** 分页条样式（列表页脚 + 调用记录弹窗共用）。 */
const PAGE_BTN_STYLE = (disabled: boolean): React.CSSProperties => ({
  minWidth: 32,
  height: 32,
  padding: '0 10px',
  border: '1px solid var(--db-border)',
  borderRadius: 999,
  font: '500 13px/1 sans-serif',
  cursor: 'pointer',
  background: 'transparent',
  color: 'var(--db-muted-fg)',
  opacity: disabled ? 0.4 : 1,
});

/** 分页条（含页码文本 + 上一页/下一页）。bordered=false 用于弹窗 footer（自带分割线）。 */
const Pager: React.FC<{
  page: number;
  totalPages: number;
  onPrev: () => void;
  onNext: () => void;
  bordered?: boolean;
}> = ({ page, totalPages, onPrev, onNext, bordered = true }) => (
  <div
    style={{
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'space-between',
      width: bordered ? undefined : '100%',
      padding: bordered ? '12px 16px' : 0,
      borderTop: bordered ? '1px solid var(--db-border)' : 'none',
    }}
  >
    <span style={{ fontSize: 12, color: 'var(--db-muted-fg)' }}>
      第 {page} / {totalPages} 页
    </span>
    <div style={{ display: 'flex', gap: 8 }}>
      <button
        type="button"
        onClick={onPrev}
        disabled={page <= 1}
        style={PAGE_BTN_STYLE(page <= 1)}
      >
        上一页
      </button>
      <button
        type="button"
        onClick={onNext}
        disabled={page >= totalPages}
        style={PAGE_BTN_STYLE(page >= totalPages)}
      >
        下一页
      </button>
    </div>
  </div>
);

const useStyles = createStyles(({ css }) => ({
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
  table: css`width:100%;border-collapse:collapse;@media(max-width:860px){min-width:720px;}`,
  th: css`text-align:left;font:600 ${TableTokens.thFont}/1 ${FONT_FAMILY};color:var(--db-muted-fg);padding:12px 16px;border-bottom:1px solid var(--db-border);`,
  td: css`padding:${TableTokens.tdPadding};border-bottom:1px solid color-mix(in srgb,var(--db-border) 60%,transparent);font-size:${TableTokens.tdFont};height:${TableTokens.tdHeight};`,
  tr: css`transition:background .12s;&:hover{background:${TableTokens.rowHoverBg};}`,
  dim: css`color:var(--db-muted-fg);`,
  tag: css`display:inline-flex;align-items:center;padding:3px 10px;border-radius:999px;font-size:12px;font-weight:500;background:color-mix(in srgb,var(--db-primary) 10%,transparent);color:var(--db-primary);`,
  /* modal */
  mBody: css`display:flex;flex-direction:column;gap:22px;`,
  mToggleSw: css`position:relative;width:36px;height:20px;border-radius:10px;background:var(--db-border);transition:background .2s;flex-shrink:0;&.on{background:var(--db-primary);}&::after{content:'';position:absolute;top:2px;left:2px;width:16px;height:16px;border-radius:50%;background:var(--db-bg);box-shadow:0 1px 2px color-mix(in srgb,var(--db-fg) 20%,transparent);transition:transform .2s;}&.on::after{transform:translateX(16px);}`,
  mToggle: css`display:inline-flex;align-items:center;gap:8px;font-size:13px;cursor:pointer;user-select:none;`,
  mHint: css`font-size:11px;color:var(--db-muted-fg);margin-top:4px;`,
}));

/** 解析自定义 Header 的 JSON 文本：非法返回 null 供调用方提示，空串视为空对象。 */
function parseJson(text: string): Record<string, unknown> | null {
  if (!text.trim()) return {};
  try {
    const value = JSON.parse(text);
    return typeof value === 'object' && value !== null ? value : null;
  } catch {
    return null;
  }
}

const ConnectorsPage: React.FC = () => {
  const { styles } = useStyles();
  const messageApi = useAppMessage();
  const modal = useAppModal();
  const [items, setItems] = useState<ConnectorItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState('');
  const [loading, setLoading] = useState(false);
  const pageSize = 20;

  // 弹窗状态（新建/编辑共用）
  const [open, setOpen] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [fName, setFName] = useState('');
  const [fDesc, setFDesc] = useState('');
  const [fType, setFType] = useState('webhook');
  const [fBaseUrl, setFBaseUrl] = useState('');
  const [fAuthType, setFAuthType] = useState('none');
  const [fFieldMap, setFFieldMap] = useState<
    Array<{ from: string; to: string }>
  >([]);
  const [fActive, setFActive] = useState(true);
  // 认证字段（按 auth_type 动态渲染，保存时拼回 auth_config JSON）
  const [fToken, setFToken] = useState('');
  const [fHeaderName, setFHeaderName] = useState('X-API-Key');
  const [fApiKey, setFApiKey] = useState('');
  const [fCustomHeaders, setFCustomHeaders] = useState('{}');
  // 测试连接：testingId 非空表示该连接器测试中（防连点）
  const [testingId, setTestingId] = useState<string | null>(null);
  // 重试进行中的调用 id：确认后在 onOk 置位/finally 复位，防重入重复外呼
  const [retryingCallId, setRetryingCallId] = useState<string | null>(null);
  // 调用记录弹窗状态
  const [historyConn, setHistoryConn] = useState<ConnectorItem | null>(null);
  const [calls, setCalls] = useState<ConnectorCall[]>([]);
  const [callsTotal, setCallsTotal] = useState(0);
  const [callsPage, setCallsPage] = useState(1);
  const [callsLoading, setCallsLoading] = useState(false);
  const callsPageSize = 10;
  // 动作目录状态：listConn 为当前打开动作管理的连接器
  const [listConn, setListConn] = useState<ConnectorItem | null>(null);
  const [actions, setActions] = useState<ConnectorActionItem[]>([]);
  const [actionsLoading, setActionsLoading] = useState(false);
  // 动作表单（新建/编辑共用）
  const [actOpen, setActOpen] = useState(false);
  const [actEditingId, setActEditingId] = useState<string | null>(null);
  const [actCode, setActCode] = useState('');
  const [actName, setActName] = useState('');
  const [actDesc, setActDesc] = useState('');
  const [actMethod, setActMethod] = useState('POST');
  const [actPath, setActPath] = useState('');
  const [actDanger, setActDanger] = useState('read');
  const [actIdempotent, setActIdempotent] = useState(false);
  const [actActive, setActActive] = useState(true);
  const [actParams, setActParams] = useState<ParamRow[]>([]);
  // 调用异常台账状态：failed + denied 合并单表（行内 status 区分处置）+ 复选/单行操作
  const [reconOpen, setReconOpen] = useState(false);
  const [recRows, setRecRows] = useState<FailedCall[]>([]);
  const [recTotal, setRecTotal] = useState(0);
  const [recPage, setRecPage] = useState(1);
  const [recLoading, setRecLoading] = useState(false);
  const [recSel, setRecSel] = useState<string[]>([]);
  const [recBatchBusy, setRecBatchBusy] = useState(false);
  /** 授权并重放进行中的被拒调用 id（防重入）。 */
  const [replayBusyId, setReplayBusyId] = useState<string | null>(null);
  const REC_PAGE_SIZE = 10;
  // 动作管理内流程授权子区：当前授权管理的动作 + 已放行清单 + 新增表单
  const [grantAction, setGrantAction] = useState<ConnectorActionItem | null>(
    null,
  );
  const [grants, setGrants] = useState<ConnectorGrant[]>([]);
  const [grantsLoading, setGrantsLoading] = useState(false);
  const [wfOptions, setWfOptions] = useState<
    Array<{ id: string; name: string }>
  >([]);
  const [gWfId, setGWfId] = useState('');
  const [gDanger, setGDanger] = useState('write');

  /** 加载列表（page/search 随依赖自动重取），失败静默保持旧数据避免闪空。 */
  const load = useCallback(async () => {
    setLoading(true);
    try {
      const result = await fetchConnectors({
        keyword: search.trim() || undefined,
        page,
        page_size: pageSize,
      });
      setItems(result.items || []);
      setTotal(result.total || 0);
    } catch {
      /* ignore */
    }
    setLoading(false);
  }, [page, search, pageSize]);

  useEffect(() => {
    load();
  }, [load]);

  const resetForm = () => {
    setEditingId(null);
    setFName('');
    setFDesc('');
    setFType('webhook');
    setFBaseUrl('');
    setFAuthType('none');
    setFFieldMap([]);
    setFActive(true);
    setFToken('');
    setFHeaderName('X-API-Key');
    setFApiKey('');
    setFCustomHeaders('{}');
  };

  const openCreate = () => {
    resetForm();
    setOpen(true);
  };

  const openEdit = (c: ConnectorItem) => {
    setEditingId(c.id);
    setFName(c.name);
    setFDesc(c.description || '');
    setFType(c.type || 'webhook');
    setFBaseUrl(c.base_url || '');
    setFAuthType(c.auth_type || 'none');
    setFFieldMap(
      Object.entries(c.field_map || {}).map(([from, to]) => ({
        from,
        to: String(to),
      })),
    );
    setFActive(c.is_active !== false);
    // 从 auth_config 解析认证字段，填充动态表单
    const ac = c.auth_config || {};
    setFToken((ac.token as string) || '');
    setFHeaderName((ac.header_name as string) || 'X-API-Key');
    setFApiKey((ac.api_key as string) || '');
    setFCustomHeaders(JSON.stringify(ac.headers || {}, null, 2));
    setOpen(true);
  };

  /** 保存连接器：逐字段校验 → 按认证方式拼回 auth_config → 过滤空映射 → 创建或更新。 */
  const handleSave = async () => {
    if (!fName.trim()) {
      messageApi.warning('请填写连接器名称');
      return;
    }
    if (!fBaseUrl.trim()) {
      messageApi.warning('请填写 Base URL');
      return;
    }
    // 按认证方式从字段拼回 auth_config。
    // 编辑态豁免必填：凭据字段留空 = "保持不变"（密钥不回显、空值不提交覆写，
    // 后端对空/占位跳过保留原值）；输入真值才覆写。新建态仍强制必填。
    let authConfig: Record<string, unknown> = {};
    if (fAuthType === 'bearer') {
      if (!editingId && !fToken.trim()) {
        messageApi.warning('请填写 Token');
        return;
      }
      if (fToken.trim()) {
        authConfig = { token: fToken.trim() };
      }
    } else if (fAuthType === 'api_key') {
      if (!editingId && !fApiKey.trim()) {
        messageApi.warning('请填写 API Key');
        return;
      }
      if (fApiKey.trim()) {
        authConfig = {
          header_name: fHeaderName.trim() || 'X-API-Key',
          api_key: fApiKey.trim(),
        };
      }
    } else if (fAuthType === 'custom_header') {
      const h = parseJson(fCustomHeaders);
      if (h === null) {
        messageApi.warning('自定义 Header 不是合法的 JSON');
        return;
      }
      if (Object.keys(h).length > 0) {
        authConfig = { headers: h };
      }
    }
    // 字段映射：过滤掉空 from 的条目，拼成 {from: to} 对象
    const fieldMap: Record<string, string> = {};
    for (const m of fFieldMap) {
      if (m.from.trim()) fieldMap[m.from.trim()] = m.to.trim();
    }
    const payload = {
      name: fName.trim(),
      description: fDesc,
      type: fType,
      base_url: fBaseUrl.trim(),
      auth_type: fAuthType,
      auth_config: authConfig,
      field_map: fieldMap,
      is_active: fActive,
    };
    try {
      if (editingId) {
        await updateConnector(editingId, payload);
        messageApi.success('已更新');
      } else {
        await createConnector(payload);
        messageApi.success('创建成功');
      }
      setOpen(false);
      load();
    } catch {
      messageApi.error(editingId ? '更新失败' : '创建失败');
    }
  };

  /** 删除连接器：统一走 confirmDelete 二次确认，成功后刷新列表。 */
  const handleDelete = (c: ConnectorItem) => {
    confirmDelete(
      modal,
      {
        noun: `连接器「${c.name}」`,
        onOk: async () => {
          await deleteConnector(c.id);
          load();
        },
      },
      messageApi,
    );
  };

  /** 测试连接：POST 探测 base_url；按 ok 分流提示，测试中防连点。 */
  const handleTest = async (c: ConnectorItem) => {
    if (testingId) return;
    setTestingId(c.id);
    try {
      const r = await testConnector(c.id);
      if (r.ok) {
        messageApi.success(
          `连接成功 · HTTP ${r.http_status} · ${r.duration_ms}ms`,
        );
      } else {
        messageApi.error(`${r.error || '连接失败'}（${r.duration_ms}ms）`);
      }
    } catch {
      // 后端 4xx（SSRF 拒绝 400 / 权限 403 等）走 request 抛错
      messageApi.error('测试失败：地址需为公网可访问的 http/https 地址');
    } finally {
      setTestingId(null);
    }
  };

  /** 拉取某连接器的调用历史（分页）。 */
  const loadCalls = useCallback(
    async (cid: string, pg: number) => {
      setCallsLoading(true);
      try {
        const result = await fetchConnectorCalls(cid, {
          page: pg,
          page_size: callsPageSize,
        });
        setCalls(result.items || []);
        setCallsTotal(result.total || 0);
      } catch {
        setCalls([]);
        setCallsTotal(0);
      }
      setCallsLoading(false);
    },
    [callsPageSize],
  );

  /** 打开调用记录弹窗并拉取第一页。 */
  const openHistory = (c: ConnectorItem) => {
    setHistoryConn(c);
    setCallsPage(1);
    loadCalls(c.id, 1);
  };

  /** 调用记录分页跳转（同一连接器内翻页）。 */
  const changeCallPage = (target: number) => {
    if (!historyConn) return;
    setCallsPage(target);
    loadCalls(historyConn.id, target);
  };

  /** 重试失败调用：先确认（如实告知会真实再次外呼）→ 调后端就地回写 → 刷新历史。 */
  const handleRetryCall = (call: ConnectorCall) => {
    if (retryingCallId || !historyConn) return;
    modal.confirm({
      title: '重试该失败调用？',
      content:
        '将按原调用记录重建参数，重新执行该外部调用；写/破坏性动作会真实再次外呼。',
      okText: '重试',
      cancelText: '取消',
      onOk: async () => {
        setRetryingCallId(call.id);
        try {
          const updated = await retryCall(call.id);
          if (historyConn) loadCalls(historyConn.id, callsPage);
          messageApi.success(
            updated.status === 'success' ? '重试成功' : '重试仍失败',
          );
        } catch (err) {
          const detail = (err as { response?: { data?: { detail?: string } } })
            ?.response?.data?.detail;
          messageApi.error(detail || '重试失败');
        } finally {
          setRetryingCallId(null);
        }
      },
    });
  };

  /** 拉取某连接器的动作清单（动作管理弹窗）。 */
  const loadActions = useCallback(async (connectorId: string) => {
    setActionsLoading(true);
    try {
      const result = await fetchConnectorActions(connectorId);
      setActions(result.items || []);
    } catch {
      setActions([]);
    }
    setActionsLoading(false);
  }, []);

  /** 打开动作管理弹窗并拉清单。 */
  const openActions = (c: ConnectorItem) => {
    setListConn(c);
    loadActions(c.id);
  };

  const resetActForm = () => {
    setActEditingId(null);
    setActCode('');
    setActName('');
    setActDesc('');
    setActMethod('POST');
    setActPath('');
    setActDanger('read');
    setActIdempotent(false);
    setActActive(true);
    setActParams([]);
  };

  const openActCreate = () => {
    resetActForm();
    setActOpen(true);
  };

  const openActEdit = (a: ConnectorActionItem) => {
    setActEditingId(a.id);
    setActCode(a.code);
    setActName(a.name);
    setActDesc(a.description || '');
    setActMethod(a.method || 'POST');
    setActPath(a.path || '');
    setActDanger(a.danger || 'read');
    setActIdempotent(!!a.idempotent);
    setActActive(a.is_active !== false);
    setActParams(
      (a.params_schema || []).map((p: ConnectorActionParam) => ({
        name: p.name || '',
        type: p.type || 'string',
        required: !!p.required,
        description: p.description || '',
      })),
    );
    setActOpen(true);
  };

  /** 保存动作：必填校验 → 过滤空参数行 → 拼 params_schema → 创建/更新后刷新清单。 */
  const handleActSave = async () => {
    if (!listConn) return;
    if (!actName.trim()) {
      messageApi.warning('请填写动作名称');
      return;
    }
    if (!actEditingId && !actCode.trim()) {
      messageApi.warning('请填写动作编号 code');
      return;
    }
    const params: Array<{
      name: string;
      type: string;
      required: boolean;
      description?: string;
    }> = actParams
      .filter((p) => p.name.trim())
      .map((p) => ({
        name: p.name.trim(),
        type: p.type,
        required: !!p.required,
        ...(p.description.trim() ? { description: p.description.trim() } : {}),
      }));
    const payload = {
      code: actCode.trim(),
      name: actName.trim(),
      description: actDesc,
      method: actMethod,
      path: actPath.trim(),
      danger: actDanger,
      idempotent: actIdempotent,
      is_active: actActive,
      params_schema: params,
    };
    try {
      if (actEditingId) {
        await updateConnectorAction(actEditingId, payload);
        messageApi.success('已更新');
      } else {
        await createConnectorAction(listConn.id, payload);
        messageApi.success('创建成功');
      }
      setActOpen(false);
      loadActions(listConn.id);
    } catch (err) {
      // 后端固定中文文案（code 冲突 409/方法白名单/入参契约非法）透传展示
      const detail = (err as { response?: { data?: { detail?: string } } })
        ?.response?.data?.detail;
      messageApi.error(detail || '保存失败');
    }
  };

  /** 启用/停用动作（写 is_active，动作本身保留，工作流执行时校验启用态）。 */
  const handleActToggle = async (a: ConnectorActionItem) => {
    try {
      await updateConnectorAction(a.id, { is_active: !a.is_active });
      messageApi.success(a.is_active ? '已停用' : '已启用');
      if (listConn) loadActions(listConn.id);
    } catch {
      messageApi.error('操作失败');
    }
  };

  /** 删除动作：二次确认；存量 ConnectorCall.action_id 由后端 FK SET NULL 置空。 */
  const handleActDelete = (a: ConnectorActionItem) => {
    confirmDelete(
      modal,
      {
        noun: `动作「${a.name}」`,
        content:
          '确定要删除该动作吗？已保存的调用记录将保留，但其动作引用会被清空。',
        onOk: async () => {
          await deleteConnectorAction(a.id);
          if (listConn) loadActions(listConn.id);
        },
      },
      messageApi,
    );
  };

  /** 拉取某动作的全部流程授权（grant 子区，打开授权管理时）。 */
  const loadGrants = async (a: ConnectorActionItem) => {
    setGrantsLoading(true);
    try {
      const result = await fetchActionGrants(a.id);
      setGrants(result.items || []);
    } catch {
      setGrants([]);
    }
    setGrantsLoading(false);
  };

  /** 懒加载流程下拉选项（动作管理弹窗首次打开授权子区时拉一次）。 */
  const loadWfOptions = async () => {
    if (wfOptions.length) return;
    try {
      const result = await fetchWorkflows({ page: 1, page_size: 100 });
      setWfOptions(
        (result.items || []).map((w) => ({ id: w.id, name: w.name })),
      );
    } catch {
      setWfOptions([]);
    }
  };

  /** 打开某动作的流程授权子区并拉清单（危险级默认对齐动作，read 默认给 write）。 */
  const openGrantManager = (a: ConnectorActionItem) => {
    setGrantAction(a);
    setGWfId('');
    setGDanger(a.danger === 'read' ? 'write' : a.danger);
    loadGrants(a);
    loadWfOptions();
  };

  /** 新增一条流程授权（同 workflow/connector/action 后端 upsert 刷新上限）。 */
  const handleGrantAdd = async () => {
    if (!grantAction) return;
    if (!gWfId) {
      messageApi.warning('请选择要放行的流程');
      return;
    }
    try {
      await createActionGrant(grantAction.id, {
        workflow_id: gWfId,
        max_danger: gDanger,
      });
      messageApi.success('已授权该流程');
      setGWfId('');
      loadGrants(grantAction);
    } catch (err) {
      const detail = (err as { response?: { data?: { detail?: string } } })
        ?.response?.data?.detail;
      messageApi.error(detail || '授权失败');
    }
  };

  /** 撤销一条流程授权（回退默认只读）。 */
  const handleGrantDelete = (gr: ConnectorGrant) => {
    confirmDelete(
      modal,
      {
        noun: `授权「${gr.workflow_name || gr.workflow_id}」`,
        content:
          '撤销后该流程的写/破坏性动作将回到默认只读，再次执行会被拒绝。',
        onOk: async () => {
          await deleteActionGrant(gr.id);
          if (grantAction) loadGrants(grantAction);
        },
      },
      messageApi,
    );
  };

  /** 拉取调用异常台账（失败+被拒合并）当前页。 */
  const fetchReconData = async (pg: number) => {
    setRecLoading(true);
    try {
      const result = await fetchAnomalyCalls({
        page: pg,
        page_size: REC_PAGE_SIZE,
      });
      setRecRows(result.items || []);
      setRecTotal(result.total || 0);
    } catch {
      setRecRows([]);
      setRecTotal(0);
    }
    setRecLoading(false);
  };

  /** 打开调用异常弹窗：清空复选并加载第一页。 */
  const openRecon = () => {
    setReconOpen(true);
    setRecPage(1);
    setRecSel([]);
    fetchReconData(1);
  };

  /** 台账翻页。 */
  const changeRecPage = (target: number) => {
    setRecPage(target);
    fetchReconData(target);
  };

  /** 刷新当前页明细（重试/重放成功后调用）。 */
  const refreshRecon = () => {
    fetchReconData(recPage);
  };

  /** 勾选/取消一条失败调用（批量重试待选集，仅失败视图）。 */
  const toggleSel = (id: string) =>
    setRecSel((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id],
    );

  /** 授权并重放一条被拒调用：确认（授权持久生效并真实外呼）→ 调后端 → 刷新。 */
  const handleDenyReplay = (row: FailedCall) => {
    if (replayBusyId) return;
    if (!row.workflow_id) {
      messageApi.warning('该被拒记录缺少流程归属，无法授权重放');
      return;
    }
    modal.confirm({
      title: `授权并重放「${row.connector_name} · ${row.action_code}」？`,
      content:
        '将为该流程补充动作授权（上限 = 动作危险级）并立即重跑这一外部调用；授权持久生效，后续同流程触发直接放行。',
      okText: '授权并重放',
      cancelText: '取消',
      onOk: async () => {
        setReplayBusyId(row.id);
        try {
          const updated = await replayDeniedCall(row.id);
          messageApi.success(
            updated.status === 'success'
              ? '已授权并重放成功'
              : `重放结果：${updated.status}`,
          );
          refreshRecon();
        } catch (err) {
          const detail = (err as { response?: { data?: { detail?: string } } })
            ?.response?.data?.detail;
          messageApi.error(detail || '授权重放失败');
        } finally {
          setReplayBusyId(null);
        }
      },
    });
  };

  /** 批量重试：确认闸（如实告知真实再次外呼）→ 逐条重试 → 刷新当前页台账。 */
  const handleBatchRetry = () => {
    if (recBatchBusy) return;
    if (!recSel.length) {
      messageApi.warning('请先勾选要重试的失败调用');
      return;
    }
    modal.confirm({
      title: `批量重试 ${recSel.length} 条失败调用？`,
      content:
        '将逐条按原调用记录重建参数重新外呼，写/破坏性动作会真实再次执行；成功重试的调用会移出失败列表。',
      okText: '批量重试',
      cancelText: '取消',
      onOk: async () => {
        setRecBatchBusy(true);
        try {
          const r = await batchRetryCalls(recSel);
          messageApi.success(
            `批量重试完成：成功 ${r.succeeded}，失败 ${r.failed}`,
          );
          setRecSel([]);
          refreshRecon();
        } catch (err) {
          const detail = (
            err as {
              response?: { data?: { detail?: string } };
            }
          )?.response?.data?.detail;
          messageApi.error(detail || '批量重试失败');
        } finally {
          setRecBatchBusy(false);
        }
      },
    });
  };

  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  return (
    <>
      <PageHeader
        title="外部系统"
        desc="配置外部系统连接器，供工作流节点同步调用"
        actions={
          <div style={{ display: 'flex', gap: 8 }}>
            <div className={styles.searchBox}>
              <span className={styles.searchIcon}>
                <SvgIcon width={15} height={15} strokeWidth={1.8}>
                  <circle cx="11" cy="11" r="7" />
                  <path d="m20 20-3.5-3.5" />
                </SvgIcon>
              </span>
              <input
                className={styles.searchInput}
                type="text"
                placeholder="搜索名称/编号/描述..."
                value={search}
                onChange={(e) => {
                  setSearch(e.target.value);
                  setPage(1);
                }}
              />
            </div>
            <OutlineButton
              onClick={openRecon}
              title="调用异常台账：失败可批量重试，被拒可授权放行"
            >
              调用异常
            </OutlineButton>
            <PrimaryButton onClick={openCreate}>
              <SvgIcon width={15} height={15} strokeWidth={1.8}>
                <path d="M12 5v14M5 12h14" />
              </SvgIcon>
              新建连接器
            </PrimaryButton>
          </div>
        }
      />
      <Panel title="连接器列表" sub={`· 共 ${total} 个`}>
        <table className={styles.table}>
          <thead>
            <tr>
              <th className={styles.th}>编号</th>
              <th className={styles.th}>名称</th>
              <th className={styles.th}>类型</th>
              <th className={styles.th}>认证方式</th>
              <th className={styles.th} style={{ whiteSpace: 'nowrap' }}>
                状态
              </th>
              <th className={styles.th}>更新时间</th>
              <th className={styles.th} style={{ whiteSpace: 'nowrap' }}>
                操作
              </th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <LoadingRow colSpan={7} tdClassName={styles.td} />
            ) : items.length === 0 ? (
              <EmptyRow
                colSpan={7}
                label="暂无连接器"
                tdClassName={styles.td}
              />
            ) : (
              items.map((c) => (
                <tr key={c.id} className={styles.tr}>
                  <td className={styles.td}>
                    <CodeCell value={c.code} />
                  </td>
                  <td className={styles.td}>
                    <div style={{ fontWeight: 500 }}>{c.name}</div>
                    {c.description ? (
                      <div className={styles.dim} style={{ fontSize: 12 }}>
                        {c.description}
                      </div>
                    ) : null}
                  </td>
                  <td className={styles.td}>
                    <span className={styles.tag}>
                      {TYPE_LABEL[c.type] || c.type}
                    </span>
                  </td>
                  <td className={styles.td}>
                    {AUTH_LABEL[c.auth_type] || c.auth_type}
                  </td>
                  <td className={styles.td} style={{ whiteSpace: 'nowrap' }}>
                    <Chip tone={c.is_active ? 'ok' : 'off'}>
                      {c.is_active ? '启用' : '禁用'}
                    </Chip>
                  </td>
                  <td className={`${styles.td} ${styles.dim}`}>
                    {fmtTime(c.updated_at)}
                  </td>
                  <td className={styles.td} style={{ whiteSpace: 'nowrap' }}>
                    <div style={{ display: 'flex', gap: 4 }}>
                      <ActionBtn onClick={() => openEdit(c)}>编辑</ActionBtn>
                      <ActionBtn tone="muted" onClick={() => openActions(c)}>
                        动作
                      </ActionBtn>
                      <ActionBtn tone="muted" onClick={() => openHistory(c)}>
                        调用记录
                      </ActionBtn>
                      <ActionBtn
                        onClick={() => handleTest(c)}
                        disabled={testingId === c.id}
                        title="GET 探测 base_url，验证地址与认证"
                      >
                        {testingId === c.id ? '测试中…' : '测试连接'}
                      </ActionBtn>
                      <ActionBtn tone="danger" onClick={() => handleDelete(c)}>
                        删除
                      </ActionBtn>
                    </div>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
        {totalPages > 1 && (
          <Pager
            page={page}
            totalPages={totalPages}
            onPrev={() => setPage((p) => Math.max(1, p - 1))}
            onNext={() => setPage((p) => Math.min(totalPages, p + 1))}
          />
        )}
      </Panel>

      {open && (
        <ModalShell
          open
          onClose={() => setOpen(false)}
          title={editingId ? '编辑连接器' : '新建连接器'}
          width="min(640px,calc(100vw - 32px))"
          maxHeight="92vh"
          bodyStyle={{ padding: '30px 38px 34px' }}
          footer={
            <>
              <CancelButton onClick={() => setOpen(false)}>取消</CancelButton>
              <PrimaryButton onClick={handleSave}>
                {editingId ? '保存' : '创建'}
              </PrimaryButton>
            </>
          }
        >
          <div className={styles.mBody}>
            <FormField label="名称" required>
              <TextInput
                type="text"
                placeholder="如 飞书工单 / 企业微信通知"
                value={fName}
                onChange={(e) => setFName(e.target.value)}
              />
            </FormField>
            <FormField label="描述">
              <TextArea
                mono
                rows={3}
                placeholder="简要描述用途"
                value={fDesc}
                onChange={(e) => setFDesc(e.target.value)}
              />
            </FormField>
            <FormField label="类型">
              <SelectInput
                value={fType}
                onChange={(e) => setFType(e.target.value)}
              >
                <option value="webhook">Webhook（完整 URL）</option>
                <option value="rest">REST API（Base URL + Path）</option>
              </SelectInput>
            </FormField>
            <FormField label="Base URL" required>
              <TextInput
                type="text"
                placeholder={
                  fType === 'webhook'
                    ? 'https://example.com/hook/xxx'
                    : 'https://api.example.com'
                }
                value={fBaseUrl}
                onChange={(e) => setFBaseUrl(e.target.value)}
              />
            </FormField>
            <FormField label="认证方式">
              <SelectInput
                value={fAuthType}
                onChange={(e) => setFAuthType(e.target.value)}
              >
                <option value="none">无认证</option>
                <option value="bearer">Bearer Token</option>
                <option value="api_key">API Key</option>
                <option value="custom_header">自定义 Header</option>
              </SelectInput>
            </FormField>
            {/* 认证字段：按认证方式动态渲染专用输入框 */}
            {fAuthType === 'bearer' && (
              <FormField label="Token" required={!editingId}>
                <TextInput
                  type="text"
                  placeholder={
                    editingId ? '留空保持不变（原密钥不回显）' : 'sk-...'
                  }
                  value={fToken}
                  onChange={(e) => setFToken(e.target.value)}
                />
                <span className={styles.mHint}>
                  {editingId
                    ? '已保存密钥不回显；留空保存则保持原值'
                    : '请求头将自动添加 Authorization: Bearer ' + '<token>'}
                </span>
              </FormField>
            )}
            {fAuthType === 'api_key' && (
              <>
                <FormField label="Header 名称">
                  <TextInput
                    type="text"
                    placeholder="X-API-Key"
                    value={fHeaderName}
                    onChange={(e) => setFHeaderName(e.target.value)}
                  />
                </FormField>
                <FormField label="API Key" required={!editingId}>
                  <TextInput
                    type="text"
                    placeholder={
                      editingId ? '留空保持不变（原密钥不回显）' : 'key-...'
                    }
                    value={fApiKey}
                    onChange={(e) => setFApiKey(e.target.value)}
                  />
                </FormField>
                <span className={styles.mHint}>
                  请求头将自动添加 {`{Header 名称}`}: {`{API Key}`}
                </span>
              </>
            )}
            {fAuthType === 'custom_header' && (
              <FormField label="自定义 Header（JSON）">
                <TextArea
                  mono
                  rows={4}
                  placeholder={
                    editingId
                      ? '留空 = 保持原 Header（不回显）'
                      : '{"X-Foo": "bar"}'
                  }
                  value={fCustomHeaders}
                  onChange={(e) => setFCustomHeaders(e.target.value)}
                />
                <span className={styles.mHint}>
                  这些 header 会原样添加到请求中
                </span>
              </FormField>
            )}
            <FormField label="字段映射">
              {fFieldMap.map((m, i) => {
                // 字段映射项可编辑无稳定 id，用位置 key 保输入框不失焦
                const rowKey = `fm-${i}`;
                return (
                  <div
                    key={rowKey}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: 6,
                      marginBottom: 6,
                    }}
                  >
                    <TextInput
                      type="text"
                      placeholder="业务参数名，如 description"
                      value={m.from}
                      onChange={(e) =>
                        setFFieldMap((prev) =>
                          prev.map((x, xi) =>
                            xi === i ? { ...x, from: e.target.value } : x,
                          ),
                        )
                      }
                    />
                    <span
                      style={{ color: 'var(--db-muted-fg)', flexShrink: 0 }}
                    >
                      →
                    </span>
                    <TextInput
                      type="text"
                      placeholder="请求体字段名，如 content"
                      value={m.to}
                      onChange={(e) =>
                        setFFieldMap((prev) =>
                          prev.map((x, xi) =>
                            xi === i ? { ...x, to: e.target.value } : x,
                          ),
                        )
                      }
                    />
                    <button
                      type="button"
                      onClick={() =>
                        setFFieldMap((prev) => prev.filter((_, xi) => xi !== i))
                      }
                      style={{
                        width: 26,
                        height: 26,
                        flexShrink: 0,
                        display: 'grid',
                        placeItems: 'center',
                        border: 0,
                        borderRadius: 6,
                        background: 'transparent',
                        color: '#ef4444',
                        cursor: 'pointer',
                      }}
                      title="删除映射"
                    >
                      <SvgIcon width={12} height={12} strokeWidth={2}>
                        <line x1="18" y1="6" x2="6" y2="18" />
                        <line x1="6" y1="6" x2="18" y2="18" />
                      </SvgIcon>
                    </button>
                  </div>
                );
              })}
              <button
                type="button"
                onClick={() =>
                  setFFieldMap((prev) => [...prev, { from: '', to: '' }])
                }
                style={{
                  height: 30,
                  border: '1px dashed var(--db-border)',
                  borderRadius: 8,
                  background: 'transparent',
                  color: 'var(--db-primary)',
                  fontSize: 12,
                  cursor: 'pointer',
                }}
              >
                + 添加映射
              </button>
              <span className={styles.mHint}>
                业务参数名 → 请求体字段名；留空则参数名直接透传
              </span>
            </FormField>
            <div
              className={styles.mToggle}
              onClick={() => setFActive(!fActive)}
            >
              <div className={`${styles.mToggleSw}${fActive ? ' on' : ''}`} />
              启用该连接器
            </div>
          </div>
        </ModalShell>
      )}

      {historyConn && (
        <ModalShell
          open
          onClose={() => setHistoryConn(null)}
          title={`调用记录 · ${historyConn.name}`}
          width="min(760px,calc(100vw - 32px))"
          maxHeight="80vh"
          footer={
            <Pager
              bordered={false}
              page={callsPage}
              totalPages={Math.max(1, Math.ceil(callsTotal / callsPageSize))}
              onPrev={() => changeCallPage(callsPage - 1)}
              onNext={() => changeCallPage(callsPage + 1)}
            />
          }
        >
          <table className={styles.table} style={{ minWidth: 0 }}>
            <thead>
              <tr>
                <th className={styles.th}>调用时间</th>
                <th className={styles.th}>状态</th>
                <th className={styles.th}>HTTP</th>
                <th className={styles.th}>耗时</th>
                <th className={styles.th}>错误 / 备注</th>
                <th className={styles.th}>操作</th>
              </tr>
            </thead>
            <tbody>
              {callsLoading ? (
                <LoadingRow colSpan={6} tdClassName={styles.td} />
              ) : calls.length === 0 ? (
                <EmptyRow
                  colSpan={6}
                  label="暂无调用记录"
                  tdClassName={styles.td}
                />
              ) : (
                calls.map((call) => {
                  const st = CALL_STATUS[call.status] ?? {
                    label: call.status || '未知',
                    tone: 'off',
                  };
                  return (
                    <tr key={call.id}>
                      <td className={`${styles.td} ${styles.dim}`}>
                        {fmtTime(call.created_at)}
                      </td>
                      <td className={styles.td}>
                        <Chip tone={st.tone} size="sm">
                          {st.label}
                        </Chip>
                      </td>
                      <td className={styles.td}>{call.http_status ?? '—'}</td>
                      <td className={styles.td}>{call.duration_ms}ms</td>
                      <td className={styles.td}>
                        {call.error ? (
                          <span
                            title={call.error}
                            style={{
                              display: 'block',
                              maxWidth: 240,
                              overflow: 'hidden',
                              textOverflow: 'ellipsis',
                              whiteSpace: 'nowrap',
                              color: 'var(--db-muted-fg)',
                            }}
                          >
                            {call.error}
                          </span>
                        ) : (
                          '—'
                        )}
                      </td>
                      <td
                        className={styles.td}
                        style={{ whiteSpace: 'nowrap' }}
                      >
                        {call.status === 'failed' ? (
                          <ActionBtn
                            disabled={retryingCallId === call.id}
                            onClick={() => handleRetryCall(call)}
                          >
                            {retryingCallId === call.id ? '重试中…' : '重试'}
                          </ActionBtn>
                        ) : (
                          <span className={styles.dim}>—</span>
                        )}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </ModalShell>
      )}

      {listConn && (
        <ModalShell
          open
          onClose={() => setListConn(null)}
          title={`动作管理 · ${listConn.name}`}
          width="min(920px,calc(100vw - 32px))"
          maxHeight="84vh"
          bodyStyle={{ display: 'flex', flexDirection: 'column' }}
        >
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 8,
              marginBottom: 12,
            }}
          >
            <PrimaryButton onClick={openActCreate}>
              <SvgIcon width={15} height={15} strokeWidth={1.8}>
                <path d="M12 5v14M5 12h14" />
              </SvgIcon>
              新建动作
            </PrimaryButton>
            <span className={styles.dim} style={{ fontSize: 12 }}>
              语义化调用：工作流选动作即按 method/path/入参契约执行，替代裸拼
              REST
            </span>
          </div>
          <div style={{ overflowY: 'auto' }}>
            <table className={styles.table} style={{ minWidth: 0 }}>
              <thead>
                <tr>
                  <th className={styles.th}>危险等级</th>
                  <th className={styles.th}>动作</th>
                  <th className={styles.th}>请求</th>
                  <th className={styles.th}>幂等</th>
                  <th className={styles.th}>状态</th>
                  <th className={styles.th} style={{ whiteSpace: 'nowrap' }}>
                    操作
                  </th>
                </tr>
              </thead>
              <tbody>
                {actionsLoading ? (
                  <LoadingRow colSpan={6} tdClassName={styles.td} />
                ) : actions.length === 0 ? (
                  <EmptyRow
                    colSpan={6}
                    label="该连接器暂无动作"
                    tdClassName={styles.td}
                  />
                ) : (
                  actions.map((a) => (
                    <tr key={a.id} className={styles.tr}>
                      <td className={styles.td}>
                        <DangerPill danger={a.danger} />
                      </td>
                      <td className={styles.td}>
                        <CodeCell value={a.code} />
                        <div style={{ fontWeight: 500 }}>{a.name}</div>
                        <div className={styles.dim} style={{ fontSize: 12 }}>
                          {(a.description || '') +
                            (a.params_schema?.length
                              ? ` · ${a.params_schema.length} 个入参`
                              : '')}
                        </div>
                      </td>
                      <td className={styles.td}>
                        <span
                          style={{
                            fontFamily: FONT_FAMILY,
                            fontSize: 12,
                            whiteSpace: 'nowrap',
                          }}
                        >
                          <span
                            style={{
                              color: 'var(--db-primary)',
                              fontWeight: 600,
                              marginRight: 6,
                            }}
                          >
                            {a.method || '—'}
                          </span>
                          {a.path || '—'}
                        </span>
                      </td>
                      <td className={styles.td}>
                        {a.idempotent ? (
                          <span style={{ color: 'var(--db-primary)' }}>
                            幂等
                          </span>
                        ) : (
                          <span className={styles.dim}>—</span>
                        )}
                      </td>
                      <td
                        className={styles.td}
                        style={{ whiteSpace: 'nowrap' }}
                      >
                        <Chip tone={a.is_active ? 'ok' : 'off'} size="sm">
                          {a.is_active ? '启用' : '停用'}
                        </Chip>
                      </td>
                      <td
                        className={styles.td}
                        style={{ whiteSpace: 'nowrap' }}
                      >
                        <div style={{ display: 'flex', gap: 4 }}>
                          <ActionBtn onClick={() => openActEdit(a)}>
                            编辑
                          </ActionBtn>
                          <ActionBtn onClick={() => handleActToggle(a)}>
                            {a.is_active ? '停用' : '启用'}
                          </ActionBtn>
                          <ActionBtn
                            tone="muted"
                            onClick={() => openGrantManager(a)}
                          >
                            授权
                          </ActionBtn>
                          <ActionBtn
                            tone="danger"
                            onClick={() => handleActDelete(a)}
                          >
                            删除
                          </ActionBtn>
                        </div>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
          {grantAction && (
            <div
              style={{
                borderTop: '1px solid var(--db-border)',
                marginTop: 14,
                paddingTop: 12,
              }}
            >
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  marginBottom: 8,
                }}
              >
                <div style={{ fontWeight: 600 }}>
                  流程授权 · <CodeCell value={grantAction.code} />
                  <span className={styles.dim} style={{ fontWeight: 400 }}>
                    {' '}
                    默认只读，仅受权流程可执行该动作
                  </span>
                </div>
                <ActionBtn tone="muted" onClick={() => setGrantAction(null)}>
                  收起
                </ActionBtn>
              </div>
              {grantsLoading ? (
                <div
                  className={styles.dim}
                  style={{ fontSize: 12, marginBottom: 8 }}
                >
                  加载中…
                </div>
              ) : grants.length === 0 ? (
                <div
                  className={styles.dim}
                  style={{ fontSize: 12, marginBottom: 8 }}
                >
                  暂无授权流程（write / destructive 动作按流程逐条授权后才放行）
                </div>
              ) : (
                <table className={styles.table} style={{ minWidth: 0 }}>
                  <thead>
                    <tr>
                      <th className={styles.th}>放行流程</th>
                      <th className={styles.th}>危险级上限</th>
                      <th className={styles.th}>授权时间</th>
                      <th className={styles.th}>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {grants.map((gr) => (
                      <tr key={gr.id}>
                        <td className={styles.td}>
                          {gr.workflow_name || gr.workflow_id}
                        </td>
                        <td className={styles.td}>
                          <DangerPill danger={gr.max_danger} />
                        </td>
                        <td className={`${styles.td} ${styles.dim}`}>
                          {fmtTime(gr.created_at)}
                        </td>
                        <td
                          className={styles.td}
                          style={{ whiteSpace: 'nowrap' }}
                        >
                          <ActionBtn
                            tone="danger"
                            onClick={() => handleGrantDelete(gr)}
                          >
                            撤销
                          </ActionBtn>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 8,
                  marginTop: 10,
                }}
              >
                <SelectInput
                  value={gWfId}
                  onChange={(e) => setGWfId(e.target.value)}
                  style={{ flex: 1, minWidth: 0 }}
                >
                  <option value="">选择要放行的流程…</option>
                  {wfOptions.map((w) => (
                    <option key={w.id} value={w.id}>
                      {w.name}
                    </option>
                  ))}
                </SelectInput>
                <SelectInput
                  value={gDanger}
                  onChange={(e) => setGDanger(e.target.value)}
                >
                  <option value="write">放行到 write</option>
                  <option value="destructive">放行到 destructive</option>
                </SelectInput>
                <PrimaryButton onClick={handleGrantAdd}>授权</PrimaryButton>
              </div>
            </div>
          )}
          <div
            className={styles.mHint}
            style={{ marginTop: 12, lineHeight: 1.6 }}
          >
            危险等级说明：只读 = 安全查询；写 = 修改数据；破坏性 =
            删除/不可逆，编排时谨慎。
            停用动作不删除定义；已保存工作流仍按动作执行（运行时校验启用态与入参契约）。
            参数 path 支持 {'{参数名}'} 占位，由工作流传入的对应参数值替换。
          </div>
        </ModalShell>
      )}

      {actOpen && (
        <ModalShell
          open
          onClose={() => setActOpen(false)}
          title={actEditingId ? '编辑动作' : '新建动作'}
          width="min(660px,calc(100vw - 32px))"
          maxHeight="92vh"
          bodyStyle={{ padding: '30px 38px 34px' }}
          footer={
            <>
              <CancelButton onClick={() => setActOpen(false)}>
                取消
              </CancelButton>
              <PrimaryButton onClick={handleActSave}>
                {actEditingId ? '保存' : '创建'}
              </PrimaryButton>
            </>
          }
        >
          <div className={styles.mBody}>
            <FormField label="动作编号 code" required={!actEditingId}>
              <TextInput
                type="text"
                placeholder="语义化标识，如 create_ticket"
                value={actCode}
                disabled={!!actEditingId}
                onChange={(e) => setActCode(e.target.value)}
              />
              {actEditingId && (
                <span className={styles.mHint}>
                  code 全局唯一，创建后不可修改
                </span>
              )}
            </FormField>
            <FormField label="动作名称" required>
              <TextInput
                type="text"
                placeholder="如 创建工单"
                value={actName}
                onChange={(e) => setActName(e.target.value)}
              />
            </FormField>
            <FormField label="描述">
              <TextArea
                mono
                rows={2}
                placeholder="该动作做什么、何时用"
                value={actDesc}
                onChange={(e) => setActDesc(e.target.value)}
              />
            </FormField>
            <FormField label="请求方法">
              <SelectInput
                value={actMethod}
                onChange={(e) => setActMethod(e.target.value)}
              >
                {ACTION_METHODS.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </SelectInput>
            </FormField>
            <FormField label="路径">
              <TextInput
                type="text"
                placeholder="/v1/tickets/{id}"
                value={actPath}
                onChange={(e) => setActPath(e.target.value)}
              />
              <span className={styles.mHint}>
                {'{参数名}'} 由下方入参契约同名参数值替换；无入参占位则透传完整
                path
              </span>
            </FormField>
            <FormField label="危险等级">
              <SelectInput
                value={actDanger}
                onChange={(e) => setActDanger(e.target.value)}
              >
                {Object.entries(DANGER_META).map(([value, meta]) => (
                  <option key={value} value={value}>
                    {meta.label}
                  </option>
                ))}
              </SelectInput>
            </FormField>
            <FormField label="入参契约">
              {actParams.map((p, i) => {
                // 参数行无稳定唯一字段（name 可为空）；位置 key 保输入不失焦
                const rowKey = `ap-${i}`;
                return (
                  <div
                    key={rowKey}
                    style={{
                      display: 'flex',
                      flexDirection: 'column',
                      gap: 6,
                      marginBottom: 6,
                      padding: 8,
                      border: '1px solid var(--db-border)',
                      borderRadius: 8,
                    }}
                  >
                    <div
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        gap: 6,
                      }}
                    >
                      <TextInput
                        type="text"
                        placeholder="参数名，如 id"
                        value={p.name}
                        onChange={(e) =>
                          setActParams((prev) =>
                            prev.map((x, xi) =>
                              xi === i ? { ...x, name: e.target.value } : x,
                            ),
                          )
                        }
                        style={{ flex: 1, width: 0 }}
                      />
                      <div style={{ flex: 1, width: 0 }}>
                        <SelectInput
                          value={p.type}
                          onChange={(e) =>
                            setActParams((prev) =>
                              prev.map((x, xi) =>
                                xi === i ? { ...x, type: e.target.value } : x,
                              ),
                            )
                          }
                        >
                          {PARAM_TYPES.map((t) => (
                            <option key={t} value={t}>
                              {PARAM_TYPE_LABEL[t]}
                            </option>
                          ))}
                        </SelectInput>
                      </div>
                      <button
                        type="button"
                        onClick={() =>
                          setActParams((prev) =>
                            prev.map((x, xi) =>
                              xi === i ? { ...x, required: !x.required } : x,
                            ),
                          )
                        }
                        style={{
                          flexShrink: 0,
                          padding: '5px 10px',
                          borderRadius: 999,
                          border: p.required
                            ? '1px solid var(--db-primary)'
                            : '1px solid var(--db-border)',
                          background: p.required
                            ? 'color-mix(in srgb, var(--db-primary) 10%, transparent)'
                            : 'transparent',
                          color: p.required
                            ? 'var(--db-primary)'
                            : 'var(--db-muted-fg)',
                          fontSize: 12,
                          cursor: 'pointer',
                        }}
                        title="切换是否必填"
                      >
                        {p.required ? '必填' : '选填'}
                      </button>
                      <button
                        type="button"
                        onClick={() =>
                          setActParams((prev) =>
                            prev.filter((_, xi) => xi !== i),
                          )
                        }
                        style={{
                          flexShrink: 0,
                          width: 26,
                          height: 26,
                          display: 'grid',
                          placeItems: 'center',
                          border: 0,
                          borderRadius: 6,
                          background: 'transparent',
                          color: '#ef4444',
                          cursor: 'pointer',
                        }}
                        title="删除参数"
                      >
                        <SvgIcon width={12} height={12} strokeWidth={2}>
                          <line x1="18" y1="6" x2="6" y2="18" />
                          <line x1="6" y1="6" x2="18" y2="18" />
                        </SvgIcon>
                      </button>
                    </div>
                    <TextInput
                      type="text"
                      placeholder="参数说明（可选），如 工单编号"
                      value={p.description}
                      onChange={(e) =>
                        setActParams((prev) =>
                          prev.map((x, xi) =>
                            xi === i
                              ? { ...x, description: e.target.value }
                              : x,
                          ),
                        )
                      }
                    />
                  </div>
                );
              })}
              <button
                type="button"
                onClick={() =>
                  setActParams((prev) => [
                    ...prev,
                    {
                      name: '',
                      type: 'string',
                      required: false,
                      description: '',
                    },
                  ])
                }
                style={{
                  height: 30,
                  border: '1px dashed var(--db-border)',
                  borderRadius: 8,
                  background: 'transparent',
                  color: 'var(--db-primary)',
                  fontSize: 12,
                  cursor: 'pointer',
                }}
              >
                + 添加参数
              </button>
              <span className={styles.mHint}>
                类型支持
                string/int/float/bool/array/object；工作流按此契约做必填与类型校验
              </span>
            </FormField>
            <div
              className={styles.mToggle}
              onClick={() => setActIdempotent(!actIdempotent)}
            >
              <div
                className={`${styles.mToggleSw}${actIdempotent ? ' on' : ''}`}
              />
              标记为幂等动作（重复执行结果一致）
            </div>
            <div
              className={styles.mToggle}
              onClick={() => setActActive(!actActive)}
            >
              <div className={`${styles.mToggleSw}${actActive ? ' on' : ''}`} />
              启用该动作
            </div>
          </div>
        </ModalShell>
      )}

      {reconOpen && (
        <ModalShell
          open
          onClose={() => setReconOpen(false)}
          title="调用异常"
          width="min(960px,calc(100vw - 32px))"
          maxHeight="84vh"
          bodyStyle={{ display: 'flex', flexDirection: 'column' }}
          footer={
            <div
              style={{
                display: 'flex',
                width: '100%',
                alignItems: 'center',
                justifyContent: 'space-between',
                gap: 10,
              }}
            >
              <span
                className={styles.dim}
                style={{ fontSize: 12, flexShrink: 0, minWidth: 150 }}
              >
                {`共 ${recTotal} 条调用异常`}
              </span>
              <Pager
                bordered={false}
                page={recPage}
                totalPages={Math.max(1, Math.ceil(recTotal / REC_PAGE_SIZE))}
                onPrev={() => changeRecPage(recPage - 1)}
                onNext={() => changeRecPage(recPage + 1)}
              />
            </div>
          }
        >
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 8,
              margin: '4px 0 10px',
            }}
          >
            <ActionBtn
              tone="muted"
              onClick={refreshRecon}
              disabled={recLoading}
            >
              刷新
            </ActionBtn>
            <ActionBtn onClick={handleBatchRetry} disabled={recBatchBusy}>
              {recBatchBusy
                ? '重试中…'
                : `批量重试${recSel.length ? `（${recSel.length}）` : ''}`}
            </ActionBtn>
            <span className={styles.dim} style={{ fontSize: 12 }}>
              勾选失败行可批量重试；被拒行可授权后重放
            </span>
          </div>
          <div style={{ overflowY: 'auto' }}>
            <table className={styles.table} style={{ minWidth: 0 }}>
              <thead>
                <tr>
                  <th className={styles.th} style={{ width: 60 }}>
                    勾选
                  </th>
                  <th className={styles.th}>状态</th>
                  <th className={styles.th}>调用时间</th>
                  <th className={styles.th}>连接器 / 动作</th>
                  <th className={styles.th}>HTTP</th>
                  <th className={styles.th}>错误</th>
                  <th className={styles.th} style={{ whiteSpace: 'nowrap' }}>
                    操作
                  </th>
                </tr>
              </thead>
              <tbody>
                {recLoading ? (
                  <LoadingRow colSpan={7} tdClassName={styles.td} />
                ) : recRows.length === 0 ? (
                  <EmptyRow
                    colSpan={7}
                    label="暂无调用异常"
                    tdClassName={styles.td}
                  />
                ) : (
                  recRows.map((row) => {
                    const st = CALL_STATUS[row.status] ?? {
                      label: row.status || '未知',
                      tone: 'off',
                    };
                    return (
                      <tr key={row.id}>
                        <td className={styles.td}>
                          {row.status === 'failed' ? (
                            <input
                              type="checkbox"
                              checked={recSel.includes(row.id)}
                              onChange={() => toggleSel(row.id)}
                              style={{
                                accentColor: 'var(--db-primary)',
                                cursor: 'pointer',
                              }}
                            />
                          ) : null}
                        </td>
                        <td
                          className={styles.td}
                          style={{ whiteSpace: 'nowrap' }}
                        >
                          <Chip tone={st.tone} size="sm">
                            {st.label}
                          </Chip>
                        </td>
                        <td className={`${styles.td} ${styles.dim}`}>
                          {fmtTime(row.created_at)}
                        </td>
                        <td className={styles.td}>
                          <div style={{ fontWeight: 500, marginBottom: 4 }}>
                            {row.connector_name}
                          </div>
                          <CodeCell value={row.action_code} />
                        </td>
                        <td className={styles.td}>{row.http_status ?? '—'}</td>
                        <td className={styles.td}>
                          {row.error ? (
                            <span
                              title={row.error}
                              style={{
                                display: 'block',
                                maxWidth: 220,
                                overflow: 'hidden',
                                textOverflow: 'ellipsis',
                                whiteSpace: 'nowrap',
                                color: 'var(--db-muted-fg)',
                              }}
                            >
                              {row.error}
                            </span>
                          ) : (
                            '—'
                          )}
                        </td>
                        <td
                          className={styles.td}
                          style={{ whiteSpace: 'nowrap' }}
                        >
                          {row.status === 'denied' ? (
                            <ActionBtn
                              disabled={replayBusyId === row.id}
                              onClick={() => handleDenyReplay(row)}
                            >
                              {replayBusyId === row.id
                                ? '重放中…'
                                : '授权并重放'}
                            </ActionBtn>
                          ) : (
                            <span className={styles.dim}>—</span>
                          )}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </ModalShell>
      )}
    </>
  );
};

export default ConnectorsPage;
