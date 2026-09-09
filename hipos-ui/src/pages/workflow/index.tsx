/** 工作流 —— 列表页 + 拖拽式流程设计器。路由: /workflow 和 /workflow/:id */

import { history } from '@umijs/max';
import { createStyles } from 'antd-style';
import React, { useCallback, useEffect, useState } from 'react';
import {
  confirmDelete,
  FormField,
  PageHeader,
  SvgIcon,
  TextArea,
  TextInput,
} from '@/components';
import ModalShell from '@/components/ModalShell';
import PaginationBar from '@/components/PaginationBar';
import { useAppMessage, useAppModal } from '@/infra/useAppMessage';
import { ButtonTokens, FONT_FAMILY, TableTokens } from '@/styles/form-tokens';
import type {
  AwaitingNodeInfo,
  WorkflowExecutionItem,
  WorkflowItem,
  WorkflowRunResult,
} from './service';
import {
  createWorkflow,
  deleteWorkflow,
  fetchWorkflow,
  fetchWorkflowExecutions,
  fetchWorkflowStats,
  fetchWorkflows,
  resumeWorkflowExecution,
  runWorkflow,
  updateWorkflow,
} from './service';

const FlowEditor = React.lazy(() => import('./FlowEditor'));

const useStyles = createStyles(({ css }) => ({
  btnP: css`
    display:inline-flex;align-items:center;justify-content:center;
    gap:${ButtonTokens.gap};height:${ButtonTokens.height};
    padding:${ButtonTokens.padding};border:1px solid transparent;
    border-radius:${ButtonTokens.radiusPill};background:var(--db-primary);
    color:var(--db-primary-fg);font:${ButtonTokens.font} ${FONT_FAMILY};
    cursor:pointer;transition:opacity .14s;&:hover{opacity:.9;}
  `,
  btnRun: css`
    display:inline-flex;align-items:center;justify-content:center;
    gap:${ButtonTokens.gap};height:${ButtonTokens.height};
    padding:${ButtonTokens.padding};border:1px solid transparent;
    border-radius:${ButtonTokens.radiusPill};background:#16a34a;
    color:#fff;font:${ButtonTokens.font} ${FONT_FAMILY};
    cursor:pointer;transition:opacity .14s;&:hover{opacity:.9;}
  `,
  panel: css`border:1px solid var(--db-border);border-radius:14px;background:var(--db-card);overflow-x:auto;`,
  table: css`width:100%;border-collapse:collapse;@media(max-width:860px){min-width:860px;}`,
  th: css`text-align:left;font:600 ${TableTokens.thFont}/1 ${FONT_FAMILY};color:var(--db-muted-fg);padding:12px 16px;border-bottom:1px solid var(--db-border);`,
  td: css`padding:${TableTokens.tdPadding};border-bottom:1px solid color-mix(in srgb,var(--db-border) 60%,transparent);font-size:${TableTokens.tdFont};height:${TableTokens.tdHeight};vertical-align:middle;`,
  code: css`font:13px 'JetBrains Mono',monospace;color:var(--db-primary);background:color-mix(in srgb,var(--db-primary) 8%,transparent);padding:2px 8px;border-radius:6px;`,
  tr: css`transition:background .12s;&:hover{background:${TableTokens.rowHoverBg};}`,
  btnG: css`
    display:inline-flex;align-items:center;justify-content:center;gap:6px;
    height:${ButtonTokens.height};padding:${ButtonTokens.padding};border:1px solid var(--db-border);
    border-radius:${ButtonTokens.radiusPill};background:var(--db-bg);color:var(--db-fg);
    font:500 13px/1 ${FONT_FAMILY};cursor:pointer;transition:all .14s;
    &:hover{background:var(--db-muted);border-color:color-mix(in srgb,var(--db-primary) 30%,var(--db-border));}
  `,
  btnD: css`
    display:inline-flex;align-items:center;justify-content:center;gap:6px;
    height:34px;padding:0 18px;border:1px solid transparent;
    border-radius:8px;background:#ef4444;color:#fff;
    font:500 13px/1 ${FONT_FAMILY};cursor:pointer;transition:all .14s;
    &:hover{opacity:.88;box-shadow:0 2px 8px rgba(239,68,68,.35);}
  `,
  actBtn: css`
    border:0;background:transparent;color:var(--db-primary);font:500 13px/1 ${FONT_FAMILY};
    cursor:pointer;padding:4px 8px;border-radius:4px;transition:background .12s;
    &:hover{background:color-mix(in srgb,var(--db-primary) 10%,transparent);}
  `,
  actBtnDel: css`
    border:0;background:transparent;color:var(--db-muted-fg);font:500 13px/1 ${FONT_FAMILY};
    cursor:pointer;padding:4px 8px;border-radius:4px;transition:background .12s,color .12s;
    &:hover{color:#ef4444;background:color-mix(in srgb,#ef4444 10%,transparent);}
  `,
  actBtnWarn: css`
    border:0;background:transparent;color:#d97706;font:500 13px/1 ${FONT_FAMILY};
    cursor:pointer;padding:4px 8px;border-radius:4px;transition:background .12s;
    &:hover{background:color-mix(in srgb,#d97706 10%,transparent);}
  `,
  actBtnOk: css`
    border:0;background:transparent;color:#16a34a;font:500 13px/1 ${FONT_FAMILY};
    cursor:pointer;padding:4px 8px;border-radius:4px;transition:background .12s;
    &:hover{background:color-mix(in srgb,#16a34a 10%,transparent);}
  `,
  actBtnDim: css`
    border:0;background:transparent;color:var(--db-muted-fg);font:500 13px/1 ${FONT_FAMILY};
    cursor:pointer;padding:4px 8px;border-radius:4px;transition:background .12s,color .12s;
    &:hover{background:var(--db-muted);color:var(--db-fg);}
  `,
  chipDraft: css`display:inline-flex;align-items:center;padding:3px 10px;border-radius:999px;font-size:12px;font-weight:500;background:color-mix(in srgb,#d97706 14%,transparent);color:#d97706;`,
  chipActive: css`display:inline-flex;align-items:center;padding:3px 10px;border-radius:999px;font-size:12px;font-weight:500;background:color-mix(in srgb,#16a34a 14%,transparent);color:#16a34a;`,
  chipDisabled: css`display:inline-flex;align-items:center;padding:3px 10px;border-radius:999px;font-size:12px;font-weight:500;background:color-mix(in srgb,#ef4444 14%,transparent);color:#ef4444;`,
  // designer
  designerMain: css`
    display:flex;flex-direction:column;overflow:hidden;background:var(--db-bg);
    /* 设计器走 PageShell 全宽分支（不套 wrap），高度撑满 TabsBar 下方可视区 */
    height:calc(100vh - 84px);min-height:520px;
  `,
  topBar: css`
    height:56px;min-height:56px;display:flex;align-items:center;gap:14px;
    padding:0 20px;border-bottom:1px solid var(--db-border);background:var(--db-card);
    flex-shrink:0;position:relative;
  `,
  h1d: css`margin:0;font-size:15px;font-weight:600;position:absolute;left:50%;transform:translateX(-50%);max-width:40%;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;`,
  saveBtn: css`
    display:inline-flex;align-items:center;justify-content:center;
    gap:${ButtonTokens.gap};height:${ButtonTokens.height};
    padding:${ButtonTokens.padding};border:1px solid transparent;
    border-radius:${ButtonTokens.radiusPill};background:var(--db-primary);
    color:var(--db-primary-fg);font:${ButtonTokens.font} ${FONT_FAMILY};
    cursor:pointer;transition:opacity .14s;&:hover{opacity:.9;}
  `,
  editorWrap: css`flex:1;overflow:hidden;`,

  // designer
  statGrid: css`display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin-bottom:24px;@media(max-width:860px){grid-template-columns:repeat(2,1fr);}`,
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
}));

/** 剥离 React Flow 节点的瞬态字段（measured/selected/dragging/resizing），持久化前调用 */
const sanitizeFlowDefinition = (
  flowDef: { nodes: any[]; edges: any[] } | null,
) => {
  if (!flowDef) return null;
  return {
    ...flowDef,
    nodes: (flowDef.nodes || []).map(
      ({ measured, selected, dragging, resizing, ...rest }) => rest,
    ),
  };
};

/** 解析 start 节点声明的入参。兼容旧格式（每行一个变量名的字符串）与新格式（{name,type,default} 数组），归一化为 [{name,type,default}] */
const getStartInputs = (
  flowDef: { nodes: any[] } | null,
): Array<{ name: string; type: string; default: string }> => {
  if (!flowDef?.nodes?.length) return [];
  const raw = flowDef.nodes.find((n) => n.data?.nodeType === 'start')?.data
    ?.inputs;
  if (Array.isArray(raw)) {
    return raw
      .map((i: any) => ({
        name: i?.name || '',
        type: i?.type || 'string',
        default: i?.default ?? '',
      }))
      .filter((i) => i.name);
  }
  if (typeof raw === 'string') {
    return raw
      .split('\n')
      .map((l) => l.trim())
      .filter(Boolean)
      .map((name) => ({ name, type: 'string', default: '' }));
  }
  return [];
};

/** awaiting 断点续跑时可注入的字段：outputs 声明优先，缺省回退 ref 单变量 */
const awaitingInputFields = (
  pending: AwaitingNodeInfo | null,
): Array<{ name: string; type: string }> => {
  const outs = (pending?.outputs || []).filter((o) => o?.name);
  if (outs.length > 0)
    return outs.map((o) => ({ name: o.name, type: o.type || 'string' }));
  return pending?.ref ? [{ name: pending.ref, type: 'string' }] : [];
};

/** 运行时审批：挂起是否为连接器动作授权待审（区别于画布 awaiting 断点） */
const isConnectorAuth = (p: AwaitingNodeInfo | null | undefined): boolean =>
  p?.kind === 'connector_action';

/** 执行步骤状态标记：ok ✓ 绿 / denied ! 琥珀（授权被拒）/ awaiting ⏳ 紫（人工断点）/ reject ✗ 红（已拒绝）。 */
const STEP_MARK: Record<string, { mark: string; color: string }> = {
  ok: { mark: '✓', color: '#16a34a' },
  denied: { mark: '!', color: '#d97706' },
  awaiting: { mark: '⏳', color: '#8b5cf6' },
  reject: { mark: '✗', color: '#ef4444' },
};

/** 执行步骤行列表 —— 执行历史抽屉与运行结果面板共用（✓/!/✗ + 节点类型 + result 截断） */
const StepRows: React.FC<{ steps: Array<Record<string, unknown>> }> = ({
  steps,
}) => (
  <>
    {(steps || []).map((s: any, i: number) => {
      // 执行步骤可能重复执行同一节点（node_id 不唯一），用位置 key
      const rowKey = `step-${i}`;
      const st = String(s.status || '');
      // awaiting 步骤分三态：未决 ⏳ / 已通过（approve→✓）/ 已拒绝（reject→✗）
      const decided = st === 'awaiting' ? s.decision?.decision : '';
      const meta = STEP_MARK[
        decided === 'approve' ? 'ok' : decided === 'reject' ? 'reject' : st
      ] || {
        mark: '✗',
        color: '#ef4444',
      };
      return (
        <div
          key={rowKey}
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 8,
            padding: '6px 0',
            borderBottom:
              '1px solid color-mix(in srgb,var(--db-border) 60%,transparent)',
          }}
        >
          <span
            style={{
              fontSize: 11,
              color: meta.color,
            }}
          >
            {meta.mark}
          </span>
          <span style={{ fontSize: 12, fontWeight: 500 }}>
            {s.type || s.node_id}
          </span>
          <span
            style={{
              flex: 1,
              fontSize: 11,
              color: 'var(--db-muted-fg)',
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
          >
            {st === 'awaiting'
              ? !decided
                ? s.prompt || s.label || '等待人工审批/输入'
                : decided === 'approve'
                  ? `已通过（${JSON.stringify(s.decision?.inputs || {})}）`
                  : '已拒绝，流程中止'
              : typeof s.result === 'string'
                ? s.result
                : JSON.stringify(s.result)}
          </span>
        </div>
      );
    })}
  </>
);

const FlowPage: React.FC = () => {
  const { styles } = useStyles();
  const messageApi = useAppMessage();
  const modal = useAppModal();

  const pathParts = window.location.pathname.split('/').filter(Boolean);
  const designerId =
    pathParts.length > 1 && pathParts[1] !== 'workflow' ? pathParts[1] : '';
  const isDesigner = Boolean(designerId);

  // 服务端分页 + 搜索（q 走后端 ilike 匹配），与文档列表页数据流一致
  const PAGE_SIZE = 10;
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [totalItems, setTotalItems] = useState(0);

  const [items, setItems] = useState<WorkflowItem[]>([]);
  const [search, setSearch] = useState('');
  const [loading, setLoading] = useState(true);
  const [stats, setStats] = useState({
    total: 0,
    draft: 0,
    active: 0,
    disabled: 0,
  });

  // 设计器状态
  const [wfName, setWfName] = useState('');
  const [flowDef, setFlowDef] = useState<{ nodes: any[]; edges: any[] } | null>(
    null,
  );

  // 执行历史
  const [showExec, setShowExec] = useState(false);
  const [execItems, setExecItems] = useState<WorkflowExecutionItem[]>([]);
  const [execLoading, setExecLoading] = useState(false);
  const [execPage, setExecPage] = useState(1);
  const [execTotalPages, setExecTotalPages] = useState(1);
  const [expandedExec, setExpandedExec] = useState<string | null>(null);

  // 新建弹窗
  const [showCreate, setShowCreate] = useState(false);
  const [newName, setNewName] = useState('');
  const [newDesc, setNewDesc] = useState('');

  // 编辑弹窗
  const [showEdit, setShowEdit] = useState(false);
  const [editId, setEditId] = useState('');
  const [editName, setEditName] = useState('');
  const [editDesc, setEditDesc] = useState('');

  // 运行流程：runId 非空即运行中（防重入）；runTarget 为待确认入参的运行目标
  const [runId, setRunId] = useState<string | null>(null);
  const [runTarget, setRunTarget] = useState<{
    id: string;
    params: Array<{ name: string; type: string; default: string }>;
  } | null>(null);
  const [runValues, setRunValues] = useState<Record<string, string>>({});
  const [runResult, setRunResult] = useState<WorkflowRunResult | null>(null);
  const [showRunResult, setShowRunResult] = useState(false);

  // awaiting：人工审批目标（来自运行结果面板的 awaiting_node / 执行历史 awaiting 行）
  const [approval, setApproval] = useState<{
    executionId: string;
    pending: AwaitingNodeInfo | null;
  } | null>(null);
  const [approveValues, setApproveValues] = useState<Record<string, string>>(
    {},
  );
  const [approveBusy, setApproveBusy] = useState(false);

  /** 加载当前页流程：携带搜索词与分页参数；搜索或翻页都触发（load 依赖变化重跑）。 */
  const load = useCallback(() => {
    const q = search.trim();
    setLoading(true);
    fetchWorkflows({ q: q || undefined, page, page_size: PAGE_SIZE })
      .then((r) => {
        setItems(r.items || []);
        setTotalPages(r.total_pages || 1);
        setTotalItems(r.total || 0);
      })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [search, page]);

  useEffect(() => {
    load();
  }, [load]);

  /** 全库统计独立于分页列表：仅初始拉一次，增删/发布/启停成功后显式刷新（不随翻页重拉）。 */
  const refreshStats = useCallback(() => {
    fetchWorkflowStats()
      .then(setStats)
      .catch(() => {});
  }, []);

  useEffect(() => {
    refreshStats();
  }, [refreshStats]);

  // 进入设计器时加载流程数据
  useEffect(() => {
    if (isDesigner && designerId) {
      fetchWorkflow(designerId)
        .then((w) => {
          setWfName(w.name);
          setFlowDef(w.flow_definition || null);
        })
        .catch(() => history.push('/workflow'));
    }
  }, [isDesigner, designerId]);

  const handleCreate = async () => {
    if (!newName.trim()) {
      messageApi.warning('请输入流程名称');
      return;
    }
    try {
      const wf = await createWorkflow({
        name: newName.trim(),
        description: newDesc.trim(),
      });
      messageApi.success('流程已创建');
      refreshStats();
      setShowCreate(false);
      setNewName('');
      setNewDesc('');
      history.push(`/workflow/${wf.id}`);
    } catch (e: any) {
      messageApi.error(e?.data?.detail || '创建失败');
    }
  };

  const handleSave = async () => {
    if (!designerId) return;
    try {
      await updateWorkflow(designerId, {
        flow_definition: sanitizeFlowDefinition(flowDef),
      } as any);
      messageApi.success('流程已保存');
    } catch {
      messageApi.error('保存失败');
    }
  };

  const handleEdit = (w: WorkflowItem) => {
    setEditId(w.id);
    setEditName(w.name);
    setEditDesc(w.description || '');
    setShowEdit(true);
  };

  const handleSaveEdit = async () => {
    if (!editName.trim()) {
      messageApi.warning('请输入流程名称');
      return;
    }
    try {
      await updateWorkflow(editId, {
        name: editName.trim(),
        description: editDesc.trim(),
      });
      messageApi.success('已更新');
      setShowEdit(false);
      load();
    } catch (e: any) {
      messageApi.error(e?.data?.detail || '更新失败');
    }
  };

  const handleDelete = (id: string, name: string) => {
    confirmDelete(
      modal,
      {
        noun: `流程「${name}」`,
        title: `确认删除流程「${name}」？`,
        content: '删除后不可恢复。',
        okText: '确认删除',
        onOk: async () => {
          await deleteWorkflow(id);
          load();
          refreshStats();
        },
      },
      messageApi,
    );
  };

  const loadExecutions = useCallback(
    async (page: number) => {
      if (!designerId) return;
      setExecLoading(true);
      try {
        const r = await fetchWorkflowExecutions(designerId, {
          page,
          page_size: 10,
        });
        setExecItems(r.items || []);
        setExecTotalPages(r.total_pages || 1);
      } catch {
        setExecItems([]);
      }
      setExecLoading(false);
    },
    [designerId],
  );

  const openExecHistory = () => {
    setShowExec(true);
    setExecPage(1);
    setExpandedExec(null);
    loadExecutions(1);
  };

  const execPageChange = (p: number) => {
    setExecPage(p);
    setExpandedExec(null);
    loadExecutions(p);
  };

  // ── 运行流程 ──
  /** 发起运行：有入参则弹窗填值，无入参直接执行 */
  const startRun = (id: string, def: { nodes: any[] } | null) => {
    const params = getStartInputs(def);
    if (params.length > 0) {
      setRunTarget({ id, params });
      setRunValues(Object.fromEntries(params.map((p) => [p.name, p.default])));
      return;
    }
    executeRun(id, {});
  };

  /** 运行入参弹窗确认：收集表单值后执行 */
  const confirmRun = () => {
    if (!runTarget) return;
    const inputs: Record<string, string> = {};
    for (const p of runTarget.params) inputs[p.name] = runValues[p.name] ?? '';
    const id = runTarget.id;
    setRunTarget(null);
    executeRun(id, inputs);
  };

  /** 实际执行：防重入 + 结果面板 + 刷新执行历史 */
  const executeRun = async (id: string, inputs: Record<string, string>) => {
    if (runId) return;
    setRunId(id);
    try {
      const res = await runWorkflow(id, inputs);
      setRunResult(res);
      setShowRunResult(true);
      if (res.status === 'awaiting') {
        // 执行到人工断点挂起（无 error）；结果面板展示挂起卡，点「去审批」续跑
        messageApi.info('流程已挂起，等待人工审批');
      } else if (res.error) messageApi.error('流程运行失败');
      else messageApi.success('流程运行成功');
      if (isDesigner) loadExecutions(execPage);
    } catch (e: any) {
      messageApi.error(e?.data?.detail || '流程运行失败');
    } finally {
      setRunId(null);
    }
  };

  // 人工审批：打开审批弹窗（预填 outputs/ref 字段空值）
  const openApproval = (
    executionId: string,
    pending: AwaitingNodeInfo | null,
  ) => {
    const fields = awaitingInputFields(pending);
    setApproveValues(Object.fromEntries(fields.map((f) => [f.name, ''])));
    setApproval({ executionId, pending });
  };

  /** 审批提交：approve=通过（注入字段值续跑，留空则执行器默认 approved）/ reject=拒绝中止 */
  const submitApproval = async (decision: 'approve' | 'reject') => {
    if (!approval || approveBusy) return;
    setApproveBusy(true);
    try {
      const fields = awaitingInputFields(approval.pending);
      const inputs: Record<string, unknown> = {};
      for (const [name, raw] of Object.entries(approveValues)) {
        const trimmed = (raw ?? '').toString().trim();
        // 审批留空：不注入该字段（执行器对缺失 ref 写默认 approved）
        if (!trimmed && decision === 'approve') continue;
        // 按断点声明类型做基础转换（number/json），字符串原样
        const type = fields.find((f) => f.name === name)?.type;
        let value: unknown = trimmed;
        if (type === 'number') {
          const n = Number(trimmed);
          if (!Number.isNaN(n)) value = n;
        } else if (type === 'json' && trimmed) {
          try {
            value = JSON.parse(trimmed);
          } catch {
            /* 非法 JSON 按字符串注入，后端照单全收 */
          }
        }
        inputs[name] = value;
      }
      const res = await resumeWorkflowExecution(approval.executionId, {
        decision,
        ...(decision === 'approve' ? { inputs } : {}),
      });
      setApproval(null);
      setRunResult(res);
      setShowRunResult(true);
      if (res.status === 'awaiting')
        messageApi.info('续跑再次挂起，请继续审批');
      else if (res.error) messageApi.warning('审批已处理，流程中止');
      else messageApi.success('审批通过，流程已继续执行');
      if (isDesigner) loadExecutions(execPage);
    } catch (e: any) {
      messageApi.error(e?.data?.detail || '审批操作失败');
    } finally {
      setApproveBusy(false);
    }
  };

  /** 列表页运行入口：先拉取详情拿 flow_definition，再解析入参运行 */
  const handleListRun = async (w: WorkflowItem) => {
    if (runId) return;
    try {
      const detail = await fetchWorkflow(w.id);
      startRun(detail.id, detail.flow_definition);
    } catch (e: any) {
      messageApi.error(e?.data?.detail || '获取流程失败');
    }
  };

  // 运行入参弹窗 + 运行结果面板（设计器与列表共用）
  const runModals = (
    <>
      {/* 运行入参弹窗：按类型渲染（string/number=输入框、json=文本域），预填默认值 */}
      {runTarget && (
        <ModalShell
          open
          onClose={() => setRunTarget(null)}
          title="运行流程入参"
          width="min(480px,calc(100vw - 32px))"
          bodyStyle={{ display: 'flex', flexDirection: 'column', gap: 14 }}
          footer={
            <>
              <button
                type="button"
                className={styles.btnG}
                onClick={() => setRunTarget(null)}
                style={{ height: 38 }}
              >
                取消
              </button>
              <button
                type="button"
                className={styles.btnP}
                onClick={confirmRun}
                style={{ height: 38 }}
              >
                运行
              </button>
            </>
          }
        >
          {runTarget.params.map((p) => (
            <FormField key={p.name} label={p.name}>
              {p.type === 'json' ? (
                <TextArea
                  rows={4}
                  mono
                  value={runValues[p.name] ?? ''}
                  onChange={(e) =>
                    setRunValues({ ...runValues, [p.name]: e.target.value })
                  }
                  placeholder="JSON 内容"
                />
              ) : (
                <TextInput
                  type={p.type === 'number' ? 'number' : 'text'}
                  value={runValues[p.name] ?? ''}
                  onChange={(e) =>
                    setRunValues({ ...runValues, [p.name]: e.target.value })
                  }
                  placeholder={
                    p.type === 'number' ? '请输入数字' : '请输入文本'
                  }
                />
              )}
            </FormField>
          ))}
        </ModalShell>
      )}

      {/* 运行结果面板：状态徽标 + 输出 + 逐节点步骤（✓/✗），与执行历史抽屉结构一致 */}
      {showRunResult && runResult && (
        <ModalShell
          open
          onClose={() => setShowRunResult(false)}
          title="运行结果"
          width="min(560px,calc(100vw - 32px))"
          bodyStyle={{ display: 'flex', flexDirection: 'column', gap: 12 }}
          footer={
            <button
              type="button"
              className={styles.btnP}
              onClick={() => setShowRunResult(false)}
              style={{ height: 38 }}
            >
              关闭
            </button>
          }
        >
          {/* 状态徽标：awaiting 紫 / error 红 / 终态成功 绿 */}
          <span
            style={{
              alignSelf: 'flex-start',
              fontSize: 11,
              fontWeight: 600,
              padding: '3px 10px',
              borderRadius: 999,
              background: runResult.error
                ? 'color-mix(in srgb,#ef4444 14%,transparent)'
                : runResult.status === 'awaiting'
                  ? 'color-mix(in srgb,#8b5cf6 16%,transparent)'
                  : 'color-mix(in srgb,#16a34a 14%,transparent)',
              color: runResult.error
                ? '#ef4444'
                : runResult.status === 'awaiting'
                  ? '#8b5cf6'
                  : '#16a34a',
            }}
          >
            {runResult.error
              ? '失败'
              : runResult.status === 'awaiting'
                ? '待审批'
                : '成功'}
          </span>
          {runResult.error && (
            <div style={{ fontSize: 12, color: '#ef4444' }}>
              错误：{runResult.error}
            </div>
          )}
          {/* awaiting：挂起卡 + 去审批入口（execution_id 由 run/resume 响应返回） */}
          {runResult.status === 'awaiting' && (
            <div
              style={{
                display: 'flex',
                flexDirection: 'column',
                gap: 8,
                padding: 12,
                borderRadius: 10,
                border: '1px solid color-mix(in srgb,#8b5cf6 30%,transparent)',
                background: 'color-mix(in srgb,#8b5cf6 8%,transparent)',
              }}
            >
              <div style={{ fontSize: 12, color: '#7c3aed', fontWeight: 600 }}>
                {isConnectorAuth(runResult.awaiting_node)
                  ? '🔐 连接器动作待授权，流程已挂起'
                  : '⏳ 流程已挂起，等待人工审批'}
              </div>
              {runResult.awaiting_node?.prompt && (
                <div style={{ fontSize: 12, color: 'var(--db-muted-fg)' }}>
                  说明：{runResult.awaiting_node.prompt}
                </div>
              )}
              {isConnectorAuth(runResult.awaiting_node) && (
                <div style={{ display: 'flex', gap: 6, fontSize: 11 }}>
                  <span
                    style={{
                      padding: '1px 8px',
                      borderRadius: 999,
                      fontWeight: 600,
                      color: '#b45309',
                      background: '#fef3c7',
                    }}
                  >
                    分级：{runResult.awaiting_node?.danger || 'write'}
                  </span>
                  <span style={{ color: 'var(--db-muted-fg)' }}>
                    {runResult.awaiting_node?.connector_name || '连接器'} /{' '}
                    {runResult.awaiting_node?.action_code || ''}
                  </span>
                </div>
              )}
              <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
                <button
                  type="button"
                  onClick={() =>
                    runResult.execution_id &&
                    openApproval(
                      runResult.execution_id,
                      runResult.awaiting_node || null,
                    )
                  }
                  style={{
                    height: 30,
                    padding: '0 14px',
                    border: 0,
                    borderRadius: 999,
                    background: '#8b5cf6',
                    color: '#fff',
                    fontSize: 12,
                    fontWeight: 600,
                    cursor: 'pointer',
                  }}
                >
                  去审批 →
                </button>
              </div>
            </div>
          )}
          <div
            style={{
              fontSize: 11,
              fontWeight: 600,
              color: 'var(--db-muted-fg)',
            }}
          >
            输出
          </div>
          <div
            style={{
              fontSize: 12,
              color: 'var(--db-fg)',
              whiteSpace: 'pre-wrap',
              wordBreak: 'break-all',
              maxHeight: 180,
              overflowY: 'auto',
              background: 'var(--db-muted)',
              borderRadius: 8,
              padding: 10,
            }}
          >
            {runResult.output || '—'}
          </div>
          <div
            style={{
              fontSize: 11,
              fontWeight: 600,
              color: 'var(--db-muted-fg)',
            }}
          >
            执行步骤（{runResult.steps?.length || 0}）
          </div>
          <StepRows steps={runResult.steps} />
        </ModalShell>
      )}

      {/* 人工审批弹窗：断点说明 + outputs/ref 注入表单；通过/拒绝触发 resume 续跑 */}
      {approval && (
        <ModalShell
          open
          onClose={() => !approveBusy && setApproval(null)}
          title={
            isConnectorAuth(approval.pending)
              ? '连接器动作授权'
              : approval.pending?.mode === 'input'
                ? '人工输入'
                : '人工审批'
          }
          width="min(480px,calc(100vw - 32px))"
          bodyStyle={{ display: 'flex', flexDirection: 'column', gap: 14 }}
          footer={
            <>
              <button
                type="button"
                className={styles.btnG}
                onClick={() => setApproval(null)}
                style={{ height: 38 }}
                disabled={approveBusy}
              >
                取消
              </button>
              <button
                type="button"
                className={styles.btnD}
                onClick={() => submitApproval('reject')}
                style={{ height: 38 }}
                disabled={approveBusy}
              >
                {approveBusy ? '处理中…' : '拒绝'}
              </button>
              <button
                type="button"
                className={styles.btnP}
                onClick={() => submitApproval('approve')}
                style={{ height: 38 }}
                disabled={approveBusy}
              >
                {approveBusy
                  ? '处理中…'
                  : approval.pending?.mode === 'input'
                    ? '提交并继续'
                    : '通过'}
              </button>
            </>
          }
        >
          <div
            style={{
              fontSize: 12,
              color: 'var(--db-muted-fg)',
              lineHeight: 1.6,
            }}
          >
            {approval.pending?.prompt || '该流程等待人工介入后继续执行。'}
          </div>
          {isConnectorAuth(approval.pending) && (
            <div style={{ display: 'flex', gap: 6, fontSize: 11 }}>
              <span
                style={{
                  padding: '1px 8px',
                  borderRadius: 999,
                  fontWeight: 600,
                  color: '#b45309',
                  background: '#fef3c7',
                }}
              >
                分级：{approval.pending?.danger || 'write'}
              </span>
              <span style={{ color: 'var(--db-muted-fg)' }}>
                {approval.pending?.connector_name || '连接器'} /{' '}
                {approval.pending?.action_code || ''}
              </span>
            </div>
          )}
          {awaitingInputFields(approval.pending).map((f) => (
            <FormField
              key={f.name}
              label={`${f.name}${f.type !== 'string' ? `（${f.type}）` : ''}`}
            >
              {f.type === 'json' ? (
                <TextArea
                  rows={3}
                  mono
                  value={approveValues[f.name] ?? ''}
                  onChange={(e) =>
                    setApproveValues({
                      ...approveValues,
                      [f.name]: e.target.value,
                    })
                  }
                  placeholder="JSON 内容"
                />
              ) : (
                <TextInput
                  type={f.type === 'number' ? 'number' : 'text'}
                  value={approveValues[f.name] ?? ''}
                  onChange={(e) =>
                    setApproveValues({
                      ...approveValues,
                      [f.name]: e.target.value,
                    })
                  }
                  placeholder={`注入变量 ${f.name}`}
                />
              )}
            </FormField>
          ))}
          {!isConnectorAuth(approval.pending) &&
            awaitingInputFields(approval.pending).length === 0 && (
              <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                该断点未声明注入变量，通过后直接续跑。
              </div>
            )}
          <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
            {isConnectorAuth(approval.pending)
              ? '「通过」为当前流程授予该动作执行权限并重跑放行（可在连接器动作授权管理中撤销）；「拒绝」中止流程并记录拒绝。'
              : approval.pending?.mode === 'input'
                ? '填写上方变量后提交，值将写入流程上下文供后续节点使用。'
                : '「通过」放行流程（输入留空则默认记录为通过）；「拒绝」中止流程。'}
          </div>
        </ModalShell>
      )}
    </>
  );

  // ── 设计器视图 ──
  if (isDesigner) {
    return (
      <>
        <div className={styles.designerMain}>
          <div className={styles.topBar}>
            <button
              type="button"
              className={styles.btnG}
              onClick={() => history.push('/workflow')}
            >
              <SvgIcon width={14} height={14} strokeWidth={2}>
                <path d="M15 18l-6-6 6-6" />
              </SvgIcon>
              返回
            </button>
            <h1 className={styles.h1d}>{wfName || designerId} — 流程设计</h1>
            <button
              type="button"
              className={styles.btnG}
              onClick={openExecHistory}
            >
              执行历史
            </button>
            <button
              type="button"
              className={styles.saveBtn}
              onClick={handleSave}
            >
              保存
            </button>
            <button
              type="button"
              className={styles.btnRun}
              onClick={() => startRun(designerId, flowDef)}
              disabled={runId !== null}
              style={
                runId !== null
                  ? { opacity: 0.6, cursor: 'not-allowed' }
                  : undefined
              }
            >
              {runId !== null ? '运行中…' : '运行'}
            </button>
          </div>
          <div className={styles.editorWrap}>
            <React.Suspense
              fallback={
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    height: '100%',
                    color: 'var(--db-muted-fg)',
                  }}
                >
                  加载编辑器...
                </div>
              }
            >
              <FlowEditor
                key={designerId}
                flowDefinition={flowDef}
                onChange={setFlowDef}
              />
            </React.Suspense>
          </div>
        </div>

        {/* 执行历史抽屉 */}
        {showExec && (
          <>
            <div
              style={{
                position: 'fixed',
                inset: 0,
                background: 'rgba(14,17,21,0.3)',
                zIndex: 50,
              }}
              onClick={() => setShowExec(false)}
            />
            <div
              style={{
                position: 'fixed',
                top: 0,
                right: 0,
                bottom: 0,
                width: 'min(520px, 100vw)',
                background: 'var(--db-card)',
                borderLeft: '1px solid var(--db-border)',
                zIndex: 51,
                display: 'flex',
                flexDirection: 'column',
              }}
            >
              <div
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  padding: '18px 20px',
                  borderBottom: '1px solid var(--db-border)',
                  flexShrink: 0,
                }}
              >
                <span style={{ fontSize: 15, fontWeight: 600 }}>执行历史</span>
                <button
                  type="button"
                  onClick={() => setShowExec(false)}
                  style={{
                    width: 28,
                    height: 28,
                    display: 'grid',
                    placeItems: 'center',
                    border: 0,
                    borderRadius: 8,
                    background: 'transparent',
                    color: 'var(--db-muted-fg)',
                    cursor: 'pointer',
                  }}
                >
                  <SvgIcon width={14} height={14} strokeWidth={2}>
                    <line x1="18" y1="6" x2="6" y2="18" />
                    <line x1="6" y1="6" x2="18" y2="18" />
                  </SvgIcon>
                </button>
              </div>
              <div style={{ flex: 1, overflowY: 'auto', padding: 16 }}>
                {execLoading ? (
                  <div
                    style={{
                      padding: 40,
                      textAlign: 'center',
                      color: 'var(--db-muted-fg)',
                    }}
                  >
                    加载中...
                  </div>
                ) : execItems.length === 0 ? (
                  <div
                    style={{
                      padding: 40,
                      textAlign: 'center',
                      color: 'var(--db-muted-fg)',
                      fontSize: 13,
                    }}
                  >
                    暂无执行记录
                  </div>
                ) : (
                  execItems.map((exe) => (
                    <div
                      key={exe.id}
                      style={{
                        border: '1px solid var(--db-border)',
                        borderRadius: 10,
                        marginBottom: 10,
                        overflow: 'hidden',
                      }}
                    >
                      <div
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          gap: 10,
                          padding: '12px 14px',
                          cursor: 'pointer',
                          background:
                            expandedExec === exe.id
                              ? 'var(--db-muted)'
                              : 'transparent',
                        }}
                        onClick={() =>
                          setExpandedExec(
                            expandedExec === exe.id ? null : exe.id,
                          )
                        }
                      >
                        <span
                          style={{
                            fontSize: 11,
                            fontWeight: 600,
                            padding: '3px 10px',
                            borderRadius: 999,
                            background:
                              exe.status === 'success'
                                ? 'color-mix(in srgb,#16a34a 14%,transparent)'
                                : exe.status === 'awaiting'
                                  ? 'color-mix(in srgb,#8b5cf6 16%,transparent)'
                                  : 'color-mix(in srgb,#ef4444 14%,transparent)',
                            color:
                              exe.status === 'success'
                                ? '#16a34a'
                                : exe.status === 'awaiting'
                                  ? '#8b5cf6'
                                  : '#ef4444',
                          }}
                        >
                          {exe.status === 'success'
                            ? '成功'
                            : exe.status === 'awaiting'
                              ? '待审批'
                              : '失败'}
                        </span>
                        <span
                          style={{
                            flex: 1,
                            fontSize: 12,
                            color: 'var(--db-muted-fg)',
                          }}
                        >
                          {exe.created_at?.slice(0, 19)?.replace('T', ' ') ||
                            '—'}
                        </span>
                        {exe.cost > 0 && (
                          <span
                            style={{
                              fontSize: 12,
                              color: 'var(--db-muted-fg)',
                            }}
                            title="本次运行成本"
                          >
                            {`$${exe.cost}`}
                          </span>
                        )}
                        {exe.total_tokens > 0 && (
                          <span
                            style={{
                              fontSize: 12,
                              color: 'var(--db-muted-fg)',
                            }}
                            title="本次运行总 Token"
                          >
                            {exe.total_tokens} tok
                          </span>
                        )}
                        <span
                          style={{ fontSize: 12, color: 'var(--db-muted-fg)' }}
                        >
                          {exe.duration_ms}ms
                        </span>
                      </div>
                      {expandedExec === exe.id && (
                        <div
                          style={{
                            padding: '12px 14px',
                            borderTop: '1px solid var(--db-border)',
                          }}
                        >
                          {exe.status === 'awaiting' && (
                            <div
                              style={{
                                display: 'flex',
                                alignItems: 'center',
                                gap: 8,
                                marginBottom: 8,
                              }}
                            >
                              <div
                                style={{
                                  flex: 1,
                                  fontSize: 12,
                                  color: '#7c3aed',
                                }}
                              >
                                {exe.pending_info?.prompt ||
                                  '流程挂起等待人工审批/输入'}
                              </div>
                              <button
                                type="button"
                                onClick={() =>
                                  openApproval(exe.id, exe.pending_info || null)
                                }
                                style={{
                                  height: 26,
                                  padding: '0 12px',
                                  border: 0,
                                  borderRadius: 999,
                                  background: '#8b5cf6',
                                  color: '#fff',
                                  fontSize: 11,
                                  fontWeight: 600,
                                  cursor: 'pointer',
                                  flexShrink: 0,
                                }}
                              >
                                ⏳ 审批
                              </button>
                            </div>
                          )}
                          {exe.error && (
                            <div
                              style={{
                                fontSize: 12,
                                color: '#ef4444',
                                marginBottom: 8,
                              }}
                            >
                              错误：{exe.error}
                            </div>
                          )}
                          <div
                            style={{
                              display: 'flex',
                              justifyContent: 'flex-end',
                              marginBottom: 8,
                            }}
                          >
                            <button
                              type="button"
                              onClick={() => {
                                navigator.clipboard.writeText(
                                  JSON.stringify(
                                    {
                                      inputs: exe.inputs,
                                      output: exe.output,
                                      steps: exe.steps,
                                    },
                                    null,
                                    2,
                                  ),
                                );
                                messageApi.success('已复制');
                              }}
                              style={{
                                height: 26,
                                padding: '0 10px',
                                border: '1px solid var(--db-border)',
                                borderRadius: 6,
                                background: 'transparent',
                                color: 'var(--db-fg)',
                                fontSize: 11,
                                cursor: 'pointer',
                              }}
                            >
                              复制
                            </button>
                          </div>
                          <div
                            style={{
                              fontSize: 11,
                              fontWeight: 600,
                              color: 'var(--db-muted-fg)',
                              marginBottom: 6,
                            }}
                          >
                            输入
                          </div>
                          <div
                            style={{
                              fontSize: 12,
                              color: 'var(--db-fg)',
                              whiteSpace: 'pre-wrap',
                              wordBreak: 'break-all',
                              maxHeight: 120,
                              overflowY: 'auto',
                              background: 'var(--db-muted)',
                              borderRadius: 8,
                              padding: 10,
                              marginBottom: 10,
                            }}
                          >
                            {exe.inputs
                              ? JSON.stringify(exe.inputs, null, 2)
                              : '—'}
                          </div>
                          <div
                            style={{
                              fontSize: 11,
                              fontWeight: 600,
                              color: 'var(--db-muted-fg)',
                              marginBottom: 6,
                            }}
                          >
                            输出
                          </div>
                          <div
                            style={{
                              fontSize: 12,
                              color: 'var(--db-fg)',
                              whiteSpace: 'pre-wrap',
                              wordBreak: 'break-all',
                              maxHeight: 120,
                              overflowY: 'auto',
                              background: 'var(--db-muted)',
                              borderRadius: 8,
                              padding: 10,
                              marginBottom: 10,
                            }}
                          >
                            {exe.output || '—'}
                          </div>
                          <div
                            style={{
                              fontSize: 11,
                              fontWeight: 600,
                              color: 'var(--db-muted-fg)',
                              marginBottom: 6,
                            }}
                          >
                            执行步骤（{exe.steps?.length || 0}）
                          </div>
                          <StepRows steps={exe.steps} />
                        </div>
                      )}
                    </div>
                  ))
                )}
              </div>
              {execTotalPages > 1 && (
                <div
                  style={{
                    display: 'flex',
                    justifyContent: 'center',
                    gap: 8,
                    padding: '12px 16px',
                    borderTop: '1px solid var(--db-border)',
                    flexShrink: 0,
                  }}
                >
                  <button
                    type="button"
                    onClick={() => execPageChange(execPage - 1)}
                    disabled={execPage <= 1}
                    className={styles.btnG}
                    style={{ height: 30, padding: '0 12px' }}
                  >
                    上一页
                  </button>
                  <span
                    style={{
                      fontSize: 12,
                      color: 'var(--db-muted-fg)',
                      lineHeight: '30px',
                    }}
                  >
                    {execPage} / {execTotalPages}
                  </span>
                  <button
                    type="button"
                    onClick={() => execPageChange(execPage + 1)}
                    disabled={execPage >= execTotalPages}
                    className={styles.btnG}
                    style={{ height: 30, padding: '0 12px' }}
                  >
                    下一页
                  </button>
                </div>
              )}
            </div>
          </>
        )}
        {runModals}
      </>
    );
  }

  // ── 列表视图 ──
  return (
    <>
      <PageHeader
        title="工作流"
        desc="拖拽设计 Agent 执行流程"
        actions={
          <>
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
                placeholder="搜索流程名称/编号/描述..."
                value={search}
                onChange={(e) => {
                  setSearch(e.target.value);
                  setPage(1); // 搜索条件变化回到第一页，避免停留在旧页码
                }}
              />
            </div>
            <button
              type="button"
              className={styles.btnP}
              onClick={() => {
                setNewName('');
                setNewDesc('');
                setShowCreate(true);
              }}
            >
              <SvgIcon width={15} height={15} strokeWidth={1.8}>
                <path d="M12 5v14M5 12h14" />
              </SvgIcon>
              新建流程
            </button>
          </>
        }
      />

      {/* 统计卡片 */}
      <div className={styles.statGrid}>
        <div
          style={{
            border: '1px solid var(--db-border)',
            borderRadius: 14,
            background: 'var(--db-card)',
            padding: '20px 18px',
            display: 'flex',
            flexDirection: 'column',
            gap: 8,
          }}
        >
          <div
            style={{
              fontSize: 12,
              color: 'var(--db-muted-fg)',
              fontWeight: 500,
            }}
          >
            总流程
          </div>
          <div style={{ fontSize: 22, fontWeight: 700, lineHeight: 1.2 }}>
            {stats.total}
          </div>
        </div>
        <div
          style={{
            border: '1px solid var(--db-border)',
            borderRadius: 14,
            background: 'var(--db-card)',
            padding: '20px 18px',
            display: 'flex',
            flexDirection: 'column',
            gap: 8,
          }}
        >
          <div
            style={{
              fontSize: 12,
              color: 'var(--db-muted-fg)',
              fontWeight: 500,
            }}
          >
            已发布
          </div>
          <div
            style={{
              fontSize: 22,
              fontWeight: 700,
              lineHeight: 1.2,
              color: '#16a34a',
            }}
          >
            {stats.active}
          </div>
        </div>
        <div
          style={{
            border: '1px solid var(--db-border)',
            borderRadius: 14,
            background: 'var(--db-card)',
            padding: '20px 18px',
            display: 'flex',
            flexDirection: 'column',
            gap: 8,
          }}
        >
          <div
            style={{
              fontSize: 12,
              color: 'var(--db-muted-fg)',
              fontWeight: 500,
            }}
          >
            草稿
          </div>
          <div
            style={{
              fontSize: 22,
              fontWeight: 700,
              lineHeight: 1.2,
              color: '#d97706',
            }}
          >
            {stats.draft}
          </div>
        </div>
        <div
          style={{
            border: '1px solid var(--db-border)',
            borderRadius: 14,
            background: 'var(--db-card)',
            padding: '20px 18px',
            display: 'flex',
            flexDirection: 'column',
            gap: 8,
          }}
        >
          <div
            style={{
              fontSize: 12,
              color: 'var(--db-muted-fg)',
              fontWeight: 500,
            }}
          >
            已禁用
          </div>
          <div
            style={{
              fontSize: 22,
              fontWeight: 700,
              lineHeight: 1.2,
              color: '#ef4444',
            }}
          >
            {stats.disabled}
          </div>
        </div>
      </div>

      <div className={styles.panel}>
        {loading ? (
          <div
            style={{
              padding: 40,
              textAlign: 'center',
              color: 'var(--db-muted-fg)',
            }}
          >
            加载中...
          </div>
        ) : totalItems === 0 ? (
          <div
            style={{
              padding: 40,
              textAlign: 'center',
              color: 'var(--db-muted-fg)',
              fontSize: 14,
            }}
          >
            {search.trim()
              ? `未找到匹配「${search.trim()}」的流程`
              : '暂无流程，点击右上角新建'}
          </div>
        ) : (
          <table className={styles.table}>
            <thead>
              <tr>
                <th className={styles.th}>编号</th>
                <th className={styles.th}>流程名称</th>
                <th className={styles.th}>描述</th>
                <th className={styles.th} style={{ whiteSpace: 'nowrap' }}>
                  发布状态
                </th>
                <th className={styles.th} style={{ whiteSpace: 'nowrap' }}>
                  启用状态
                </th>
                <th className={styles.th}>更新时间</th>
                <th className={styles.th} style={{ whiteSpace: 'nowrap' }}>
                  操作
                </th>
              </tr>
            </thead>
            <tbody>
              {items.map((w) => (
                <tr key={w.id} className={styles.tr}>
                  <td className={styles.td}>
                    <code className={styles.code}>{w.code || '—'}</code>
                  </td>
                  <td className={styles.td} style={{ fontWeight: 500 }}>
                    {w.name}
                  </td>
                  <td
                    className={styles.td}
                    style={{
                      color: 'var(--db-muted-fg)',
                      maxWidth: 260,
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                      whiteSpace: 'nowrap',
                    }}
                  >
                    {w.description || '—'}
                  </td>
                  <td className={styles.td} style={{ whiteSpace: 'nowrap' }}>
                    <span
                      className={
                        w.status === 'active'
                          ? styles.chipActive
                          : styles.chipDraft
                      }
                    >
                      {w.status === 'active' ? '已发布' : '草稿'}
                    </span>
                  </td>
                  <td className={styles.td} style={{ whiteSpace: 'nowrap' }}>
                    <span
                      className={
                        w.is_active ? styles.chipActive : styles.chipDisabled
                      }
                    >
                      {w.is_active ? '启用' : '禁用'}
                    </span>
                  </td>
                  <td
                    className={styles.td}
                    style={{ fontSize: 12, color: 'var(--db-muted-fg)' }}
                  >
                    {w.updated_at?.slice(0, 10) || '—'}
                  </td>
                  <td className={styles.td} style={{ whiteSpace: 'nowrap' }}>
                    <button
                      type="button"
                      className={styles.actBtn}
                      onClick={() => history.push(`/workflow/${w.id}`)}
                    >
                      设计
                    </button>
                    <button
                      type="button"
                      className={styles.actBtn}
                      onClick={() => handleEdit(w)}
                    >
                      编辑
                    </button>
                    <button
                      type="button"
                      className={styles.actBtn}
                      onClick={() => handleListRun(w)}
                      disabled={runId !== null}
                      style={
                        runId === w.id
                          ? { color: 'var(--db-muted-fg)', cursor: 'wait' }
                          : undefined
                      }
                    >
                      {runId === w.id ? '运行中…' : '运行'}
                    </button>
                    <button
                      type="button"
                      className={
                        w.status === 'active'
                          ? styles.actBtnWarn
                          : styles.actBtn
                      }
                      onClick={async () => {
                        try {
                          await updateWorkflow(w.id, {
                            status: w.status === 'active' ? 'draft' : 'active',
                          });
                          messageApi.success(
                            w.status === 'active' ? '已下架' : '已发布',
                          );
                          load();
                          refreshStats();
                        } catch {
                          messageApi.error('操作失败');
                        }
                      }}
                    >
                      {w.status === 'active' ? '下架' : '发布'}
                    </button>
                    <button
                      type="button"
                      className={
                        w.is_active === false
                          ? styles.actBtnOk
                          : styles.actBtnDim
                      }
                      onClick={async () => {
                        try {
                          await updateWorkflow(w.id, {
                            is_active: !w.is_active,
                          });
                          load();
                          refreshStats();
                        } catch {
                          messageApi.error('操作失败');
                        }
                      }}
                    >
                      {w.is_active === false ? '启用' : '禁用'}
                    </button>
                    <button
                      type="button"
                      className={styles.actBtnDel}
                      onClick={() => handleDelete(w.id, w.name)}
                    >
                      删除
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {!loading && totalItems > 0 && (
          <PaginationBar
            page={page}
            totalPages={totalPages}
            totalItems={totalItems}
            onChange={setPage}
          />
        )}
      </div>

      {/* 新建流程弹窗 */}
      {showCreate && (
        <ModalShell
          open
          onClose={() => setShowCreate(false)}
          title="新建流程"
          width="min(600px,calc(100vw - 32px))"
          bodyStyle={{
            display: 'flex',
            flexDirection: 'column',
            gap: 22,
            padding: '30px 38px 34px',
          }}
          footer={
            <>
              <button
                type="button"
                className={styles.btnG}
                onClick={() => setShowCreate(false)}
                style={{ height: 38 }}
              >
                取消
              </button>
              <button
                type="button"
                className={styles.btnP}
                onClick={handleCreate}
              >
                创建
              </button>
            </>
          }
        >
          <FormField label="流程名称" required>
            <TextInput
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder="客服工单处理流程"
              autoFocus
            />
          </FormField>
          <FormField label="描述">
            <TextArea
              rows={4}
              value={newDesc}
              onChange={(e) => setNewDesc(e.target.value)}
              placeholder="自动识别意图并分发处理"
            />
          </FormField>
        </ModalShell>
      )}

      {/* 编辑流程弹窗 */}
      {showEdit && (
        <ModalShell
          open
          onClose={() => setShowEdit(false)}
          title="编辑流程"
          width="min(600px,calc(100vw - 32px))"
          bodyStyle={{
            display: 'flex',
            flexDirection: 'column',
            gap: 22,
            padding: '30px 38px 34px',
          }}
          footer={
            <>
              <button
                type="button"
                className={styles.btnG}
                onClick={() => setShowEdit(false)}
                style={{ height: 38 }}
              >
                取消
              </button>
              <button
                type="button"
                className={styles.btnP}
                onClick={handleSaveEdit}
              >
                保存
              </button>
            </>
          }
        >
          <FormField label="流程名称" required>
            <TextInput
              value={editName}
              onChange={(e) => setEditName(e.target.value)}
              autoFocus
            />
          </FormField>
          <FormField label="描述">
            <TextArea
              rows={4}
              value={editDesc}
              onChange={(e) => setEditDesc(e.target.value)}
            />
          </FormField>
        </ModalShell>
      )}

      {runModals}
    </>
  );
};

export default FlowPage;
