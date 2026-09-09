/** 智能体 —— ReAct Agent 任务启停/执行/日志与性能监控。路由: /agents */
import { createStyles } from 'antd-style';
import React, { useCallback, useEffect, useState } from 'react';
import {
  CancelButton,
  Chip,
  type ChipTone,
  CodeCell,
  confirmDelete,
  PageHeader,
  Panel,
  PrimaryButton,
  SvgIcon,
} from '@/components';
import ModalShell from '@/components/ModalShell';
import PaginationBar from '@/components/PaginationBar';
import { useAppMessage, useAppModal } from '@/infra/useAppMessage';
import {
  ButtonTokens,
  FONT_FAMILY,
  PAGEC,
  TableTokens,
} from '@/styles/form-tokens';
import { fetchModels } from '../models/service';
import type {
  AgentItem,
  AgentLog,
  AgentStats,
  DailyTrend,
  ToolUsage,
} from './service';
import {
  createAgent as createAgentApi,
  deleteAgent as deleteAgentApi,
  executeAgent,
  fetchAgentLogs,
  fetchAgentStats,
  fetchAgents,
  fetchAgentTrends,
  fetchToolsUsage,
  stopAgent,
  updateAgent as updateAgentApi,
} from './service';

const C = PAGEC;
/** 服务端分页每页条数（后端默认 page_size=10） */
const PAGE_SIZE = 10;

const useStyles = createStyles(({ css }) => ({
  kpis: css`display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin-bottom:24px;@media(max-width:860px){grid-template-columns:repeat(2,1fr);}`,
  kpi: css`border:1px solid var(--db-border);border-radius:14px;background:var(--db-card);padding:16px;`,
  kpiL: css`font-size:13px;color:var(--db-muted-fg);margin-bottom:8px;font-weight:500;`,
  kpiV: css`font-size:28px;font-weight:600;line-height:1.2;margin-bottom:4px;`,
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
  table: css`width:100%;border-collapse:collapse;@media(max-width:860px){min-width:900px;}`,
  th: css`text-align:left;font:600 ${TableTokens.thFont}/1 ${FONT_FAMILY};color:var(--db-muted-fg);padding:12px 16px;border-bottom:1px solid var(--db-border);`,
  td: css`padding:${TableTokens.tdPadding};border-bottom:1px solid color-mix(in srgb,var(--db-border) 60%,transparent);font-size:${TableTokens.tdFont};height:${TableTokens.tdHeight};`,
  name: css`display:flex;align-items:center;gap:10px;font-weight:500;`,
  ic: css`width:28px;height:28px;flex:none;border-radius:8px;display:grid;place-items:center;font-size:13px;font-weight:600;color:var(--db-primary-fg);`,
  dim: css`color:var(--db-muted-fg);`,
  metric: css`font-variant-numeric:tabular-nums;font-weight:600;`,
  act: css`display:inline-flex;align-items:center;gap:2px;flex-wrap:wrap;`,
  actBtn: css`border:0;background:transparent;color:var(--db-primary);font:500 13px/1 ${FONT_FAMILY};cursor:pointer;padding:4px 8px;border-radius:4px;transition:background .12s;&:hover{background:color-mix(in srgb,var(--db-primary) 10%,transparent);}`,
  actBtnDim: css`border:0;background:transparent;color:var(--db-muted-fg);font:500 13px/1 ${FONT_FAMILY};cursor:pointer;padding:4px 6px;border-radius:6px;transition:background .12s,color .12s;&:hover{background:var(--db-muted);color:var(--db-fg);}`,
  actBtnDel: css`border:0;background:transparent;color:#ef4444;font:500 13px/1 ${FONT_FAMILY};cursor:pointer;padding:4px 6px;border-radius:6px;transition:background .12s;&:hover{background:color-mix(in srgb,#ef4444 10%,transparent);}`,
  tr: css`transition:background .12s;&:hover{background:${TableTokens.rowHoverBg};}`,
  /* drawer */
  dTitle: css`font-size:15px;font-weight:600;`,
  /* 标题旁的实体名标签：无点中性胶囊（与状态徽标 Chip 同构，仅用于「名称归属」而非状态） */
  dChip: css`display:inline-flex;align-items:center;padding:3px 10px;border-radius:999px;font:500 12px ${FONT_FAMILY};background:color-mix(in srgb,var(--db-muted-fg) 12%,transparent);color:var(--db-muted-fg);margin-left:10px;`,
  dSection: css`margin-bottom:24px;`,
  dSecTitle: css`font-size:13px;font-weight:600;margin-bottom:14px;`,
  dInfoGrid: css`display:grid;grid-template-columns:repeat(2,1fr);gap:12px;@media(max-width:860px){grid-template-columns:repeat(1,1fr);}`,
  dInfoItem: css`display:flex;flex-direction:column;gap:4px;`,
  dInfoLabel: css`font-size:12px;color:var(--db-muted-fg);`,
  dInfoValue: css`font-size:13px;font-weight:500;`,
  dBars: css`display:flex;align-items:flex-end;gap:12px;height:80px;margin-bottom:8px;`,
  dBar: css`flex:1;border-radius:4px 4px 0 0;background:var(--db-primary);min-height:4px;opacity:.4;&:nth-child(4){opacity:.7;}&:nth-child(6){opacity:.8;}`,
  dBarLabels: css`display:flex;justify-content:space-between;font-size:11px;color:var(--db-muted-fg);`,
  dToolItem: css`display:flex;align-items:center;gap:10px;padding:8px 0;`,
  dToolName: css`font-size:13px;min-width:80px;`,
  dToolRight: css`display:flex;align-items:center;gap:10px;margin-left:auto;`,
  dToolCount: css`font-size:13px;font-weight:600;font-variant-numeric:tabular-nums;min-width:40px;text-align:right;`,
  dToolBarBg: css`flex:1;height:6px;border-radius:3px;background:var(--db-muted);max-width:200px;`,
  dToolBarFill: css`height:100%;border-radius:3px;background:var(--db-primary);`,
}));

/** 数字友好格式化：≥1 万转「万」、≥1 千转 K，用于 KPI 与 Token 列展示 */
function fmtNum(n: number): string {
  if (n >= 10000) return `${(n / 10000).toFixed(1)}万`;
  if (n >= 1000) return `${(n / 1000).toFixed(1)}K`;
  return String(n);
}

/** Agent 运行状态 → 状态徽标语义色（与 workflow 色板一致：running=琥珀 / idle=绿 / error=红） */
function agentStatusTone(status: string): ChipTone {
  return status === 'running' ? 'run' : status === 'idle' ? 'ok' : 'err';
}

const AgentsPage: React.FC = () => {
  const { styles } = useStyles();
  const messageApi = useAppMessage();
  const modal = useAppModal();
  const [agents, setAgents] = useState<AgentItem[]>([]);
  const [stats, setStats] = useState<AgentStats | null>(null);
  const [trends, setTrends] = useState<DailyTrend[]>([]);
  const [toolsUsage, setToolsUsage] = useState<ToolUsage[]>([]);
  const [loading, setLoading] = useState(false);
  /** 列表加载态（与 KPI 的 loading 分离）：搜索击键只闪列表、不惊动统计卡 */
  const [listLoading, setListLoading] = useState(false);
  const [search, setSearch] = useState('');
  /** 服务端分页 state：agents 只存当页 items，翻页/搜索重拉列表 */
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [totalItems, setTotalItems] = useState(0);
  const [drawer, setDrawer] = useState<string | null>(null);

  const sel = agents.find((a) => a.id === drawer);

  // 新建/编辑 Agent
  const [showNewAgent, setShowNewAgent] = useState(false);
  const [isEditing, setIsEditing] = useState(false);
  const [editTargetId, setEditTargetId] = useState('');
  const [naName, setNaName] = useState('');
  const [naDesc, setNaDesc] = useState('');
  const [naModel, setNaModel] = useState('deepseek-v4-flash');
  const [defaultModel, setDefaultModel] = useState('deepseek-v4-flash');
  const [modelList, setModelList] = useState<{ id: string; name: string }[]>(
    [],
  );
  const [naTools, setNaTools] = useState<string[]>([]);

  // 启动弹框：目标 agent + 任务描述 + 提交中标记
  const [runTarget, setRunTarget] = useState<AgentItem | null>(null);
  const [runTask, setRunTask] = useState('');
  const [runLoading, setRunLoading] = useState(false);

  // 日志弹窗
  const [showLogs, setShowLogs] = useState(false);
  const [logsAgent, setLogsAgent] = useState<AgentItem | null>(null);
  const [logs, setLogs] = useState<AgentLog[]>([]);
  const [logsLoading, setLogsLoading] = useState(false);

  const openEdit = (a: AgentItem) => {
    setIsEditing(true);
    setEditTargetId(a.id);
    setNaName(a.name);
    setNaDesc(a.description || '');
    setNaModel(a.model);
    setNaTools([...a.tools]);
    setShowNewAgent(true);
  };

  const openCreate = () => {
    setIsEditing(false);
    setEditTargetId('');
    setNaName('');
    setNaDesc('');
    setNaModel(defaultModel);
    setNaTools([]);
    setShowNewAgent(true);
  };

  /** 新建/编辑共用保存：名称必填，icon 取名称首字母；成功刷新列表 */
  const handleSaveAgent = async () => {
    if (!naName.trim()) {
      messageApi.warning('请填写 Agent 名称');
      return;
    }
    try {
      const icon = naName[0]?.toUpperCase() || 'A';
      if (isEditing) {
        await updateAgentApi(editTargetId, {
          name: naName,
          description: naDesc,
          model: naModel,
          tools: naTools,
          icon,
          gradient: '#557fff,#0043ad',
        });
        messageApi.success('Agent 已更新');
      } else {
        await createAgentApi({
          name: naName,
          description: naDesc,
          model: naModel,
          tools: naTools,
          icon,
          gradient: '#557fff,#0043ad',
        });
        messageApi.success('Agent 创建成功');
      }
      setShowNewAgent(false);
      setNaName('');
      setNaDesc('');
      setNaTools([]);
      refreshAll();
    } catch {
      messageApi.error(isEditing ? '更新失败' : '创建失败');
    }
  };

  const handleDeleteAgent = async (id: string) => {
    confirmDelete(
      modal,
      {
        noun: `Agent「${id}」`,
        content: `确定要删除 Agent「${id}」吗？`,
        onOk: async () => {
          await deleteAgentApi(id);
          refreshAll();
        },
      },
      messageApi,
    );
  };

  /** 启停：运行中点「暂停」发停止请求；空闲点「启动」打开启动弹框填任务描述 */
  const handleToggleStatus = async (a: AgentItem) => {
    if (a.status !== 'running') {
      setRunTask('');
      setRunTarget(a);
      return;
    }
    try {
      await stopAgent(a.id);
      messageApi.success('已发送停止请求');
      refreshAll();
    } catch (e: any) {
      const msg = e?.data?.detail || e?.message || '操作失败';
      messageApi.error(msg);
    }
  };

  /** 启动弹框确认：校验任务描述非空后触发执行 */
  const handleRunStart = async () => {
    if (!runTarget) return;
    const task = runTask.trim();
    if (!task) {
      messageApi.warning('请输入任务描述');
      return;
    }
    setRunLoading(true);
    try {
      await executeAgent(runTarget.id, task);
      messageApi.success('已启动执行');
      setRunTarget(null);
      setRunTask('');
      refreshAll();
    } catch (e: any) {
      const msg = e?.data?.detail || e?.message || '启动失败';
      messageApi.error(msg);
    } finally {
      setRunLoading(false);
    }
  };

  /** 打开日志：拉取全部日志后按 agent 或 task_id 前缀过滤，避免逐条请求 */
  const handleOpenLogs = async (a: AgentItem) => {
    setLogsAgent(a);
    setShowLogs(true);
    setLogsLoading(true);
    try {
      const allLogs = await fetchAgentLogs();
      setLogs(
        allLogs.filter(
          (l: AgentLog) => l.agent === a.id || l.task_id?.startsWith(a.id),
        ),
      );
    } catch {
      setLogs([]);
    }
    setLogsLoading(false);
  };

  // ── 数据加载 ──
  /** 拉取当页被过滤的智能体：依赖搜索词与页码，击键/翻页只重拉列表不惊动 KPI/趋势/工具用量 */
  const loadAgents = useCallback(async () => {
    setListLoading(true);
    try {
      const r = await fetchAgents({
        q: search.trim() || undefined,
        page,
        page_size: PAGE_SIZE,
      }).catch(() => ({
        items: [] as AgentItem[],
        total: 0,
        page,
        page_size: PAGE_SIZE,
        total_pages: 1,
      }));
      // 容错：成功响应缺 items（旧后端返回裸数组等结构漂移）时不写坏数组态
      setAgents(r.items ?? []);
      setTotalPages(r.total_pages || 1);
      setTotalItems(r.total || 0);
    } catch {
      messageApi.error('数据加载失败');
    }
    setListLoading(false);
  }, [search, page]);

  /** 拉取统计/趋势/工具用量（KPI + 详情抽屉数据源）：与搜索词无关，仅初始与增删/启停后刷新 */
  const loadMeta = useCallback(async () => {
    setLoading(true);
    try {
      const [st, td, tl] = await Promise.all([
        fetchAgentStats().catch(() => null as AgentStats | null),
        fetchAgentTrends()
          .then((r) => r.daily)
          .catch(() => [] as DailyTrend[]),
        fetchToolsUsage().catch(() => [] as ToolUsage[]),
      ]);
      setStats(st);
      setTrends(
        td.length
          ? td
          : Array.from({ length: 7 }, (_, i) => ({
              date: `0${i + 1}-01`.slice(-5),
              calls: 0,
            })),
      );
      setToolsUsage(tl.length ? tl : []);
    } catch {
      messageApi.error('数据加载失败');
    }
    setLoading(false);
  }, []);

  // 挂载两路并行；search 变化时 loadAgents 因依赖重跑、loadMeta 不重跑
  useEffect(() => {
    loadAgents();
  }, [loadAgents]);

  useEffect(() => {
    loadMeta();
  }, [loadMeta]);

  /** 增删/启停成功后全量刷新（列表按当前搜索词 + KPI） */
  const refreshAll = useCallback(() => {
    loadAgents();
    loadMeta();
  }, [loadAgents, loadMeta]);
  // 初始化模型列表供新建/编辑下拉选择，仅保留启用中的模型（接口失败静默）
  useEffect(() => {
    fetchModels()
      .then((r) => {
        const list = r.models as
          | {
              id: string;
              name: string;
              is_active?: boolean;
              is_custom?: boolean;
              provider?: string;
            }[]
          | undefined;
        if (list) setModelList(list.filter((m) => m.is_active !== false));
        if (r.default) setDefaultModel(r.default);
      })
      .catch(() => {});
  }, []);

  return (
    <>
      <PageHeader
        title="智能体"
        desc="ReAct Agent 任务执行与性能监控"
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
                placeholder="搜索名称/编号/描述/模型..."
                value={search}
                onChange={(e) => {
                  setSearch(e.target.value);
                  setPage(1); // 搜索条件变化回到第一页，避免停留在旧页码
                }}
              />
            </div>
            <PrimaryButton onClick={openCreate}>
              <SvgIcon width={15} height={15} strokeWidth={1.8}>
                <path d="M12 5v14M5 12h14" />
              </SvgIcon>
              新建 Agent
            </PrimaryButton>
          </>
        }
      />
      {/* ── KPI 统计区 ── */}
      <div className={styles.kpis}>
        <div className={styles.kpi}>
          <div className={styles.kpiL}>Agent 总数</div>
          <div className={styles.kpiV} style={{ color: C.c1 }}>
            {loading ? '—' : (stats?.active_agents ?? '—')}
          </div>
        </div>
        <div className={styles.kpi}>
          <div className={styles.kpiL}>今日调用</div>
          <div className={styles.kpiV}>
            {loading ? '—' : fmtNum(stats?.today_calls ?? 0)}
          </div>
        </div>
        <div className={styles.kpi}>
          <div className={styles.kpiL}>今日 Token</div>
          <div className={styles.kpiV}>
            {loading ? '—' : fmtNum(stats?.total_tokens ?? 0)}
          </div>
        </div>
        <div className={styles.kpi}>
          <div className={styles.kpiL}>平均耗时</div>
          <div className={styles.kpiV}>
            {loading
              ? '—'
              : stats?.avg_latency_ms
                ? `${(stats.avg_latency_ms / 1000).toFixed(1)}s`
                : '—'}
          </div>
        </div>
      </div>
      {/* ── Agent 任务列表 ── */}
      <Panel title="Agent 任务" sub={`· ${totalItems} 个任务`}>
        <table className={styles.table}>
          <thead>
            <tr>
              <th className={styles.th}>编号</th>
              <th className={styles.th}>任务名称</th>
              <th className={styles.th}>描述</th>
              <th className={styles.th}>工具</th>
              <th className={styles.th} style={{ whiteSpace: 'nowrap' }}>
                状态
              </th>
              <th className={styles.th}>调用次数</th>
              <th className={styles.th}>Token</th>
              <th className={styles.th}>耗时</th>
              <th className={styles.th} style={{ whiteSpace: 'nowrap' }}>
                操作
              </th>
            </tr>
          </thead>
          <tbody>
            {agents.length === 0 ? (
              <tr>
                <td
                  colSpan={9}
                  style={{
                    padding: 28,
                    textAlign: 'center',
                    color: 'var(--db-muted-fg)',
                    fontSize: 13,
                  }}
                >
                  {listLoading
                    ? '加载中...'
                    : search.trim()
                      ? `未找到匹配「${search.trim()}」的智能体`
                      : '暂无智能体，点击右上角新建'}
                </td>
              </tr>
            ) : (
              agents.map((a) => {
                const sc = agentStatusTone(a.status);
                return (
                  <tr key={a.id} className={styles.tr}>
                    <td className={styles.td}>
                      <CodeCell value={a.code} />
                    </td>
                    <td className={styles.td}>
                      <span className={styles.name}>
                        <span
                          className={styles.ic}
                          style={{
                            background: `linear-gradient(135deg,${a.gradient})`,
                          }}
                        >
                          {a.icon}
                        </span>
                        <div>
                          <div>{a.name}</div>
                          <div
                            style={{
                              fontSize: 11,
                              color: 'var(--db-muted-fg)',
                            }}
                          >
                            {a.model}
                          </div>
                        </div>
                      </span>
                    </td>
                    <td className={`${styles.td} ${styles.dim}`}>
                      <div
                        style={{
                          maxWidth: 160,
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                          whiteSpace: 'nowrap',
                        }}
                      >
                        {a.description || '—'}
                      </div>
                    </td>
                    <td className={styles.td}>
                      {a.tools.length > 0 ? (
                        a.tools.map((t: string) => (
                          <span
                            key={t}
                            style={{
                              display: 'inline-block',
                              padding: '2px 8px',
                              margin: '1px 3px 1px 0',
                              borderRadius: 999,
                              fontSize: 11,
                              background: 'var(--db-muted)',
                              color: 'var(--db-muted-fg)',
                              fontFamily: 'monospace',
                            }}
                          >
                            {t}
                          </span>
                        ))
                      ) : (
                        <span className={styles.dim}>—</span>
                      )}
                    </td>
                    <td className={styles.td} style={{ whiteSpace: 'nowrap' }}>
                      <Chip tone={sc}>{a.status_label}</Chip>
                    </td>
                    <td className={styles.td}>
                      {a.today_calls > 0 ? (
                        <span className={styles.metric}>{a.today_calls}</span>
                      ) : (
                        <span className={styles.dim}>—</span>
                      )}
                    </td>
                    <td className={styles.td}>
                      {a.today_calls > 0 ? (
                        <span className={styles.metric}>
                          {fmtNum(a.today_tokens)}
                        </span>
                      ) : (
                        <span className={styles.dim}>—</span>
                      )}
                    </td>
                    <td className={styles.td}>
                      <span className={styles.metric}>
                        {a.avg_latency_ms}ms
                      </span>
                    </td>
                    <td className={styles.td} style={{ whiteSpace: 'nowrap' }}>
                      <div className={styles.act}>
                        <button
                          type="button"
                          className={styles.actBtn}
                          onClick={() => setDrawer(a.id)}
                        >
                          查看
                        </button>
                        <button
                          type="button"
                          className={styles.actBtnDim}
                          onClick={(e) => {
                            e.stopPropagation();
                            handleToggleStatus(a);
                          }}
                        >
                          {a.status === 'idle' ? '启动' : '暂停'}
                        </button>
                        <button
                          type="button"
                          className={styles.actBtnDim}
                          onClick={(e) => {
                            e.stopPropagation();
                            handleOpenLogs(a);
                          }}
                        >
                          日志
                        </button>
                        {![
                          'rag_qa',
                          'code_review',
                          'data_analysis',
                          'translator',
                          'sql_agent',
                          'monitor',
                        ].includes(a.id) && (
                          <>
                            <button
                              type="button"
                              className={styles.actBtnDim}
                              onClick={(e) => {
                                e.stopPropagation();
                                openEdit(a);
                              }}
                            >
                              编辑
                            </button>
                            <button
                              type="button"
                              className={styles.actBtnDel}
                              onClick={(e) => {
                                e.stopPropagation();
                                handleDeleteAgent(a.id);
                              }}
                            >
                              删除
                            </button>
                          </>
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
          totalItems={totalItems}
          onChange={setPage}
        />
      </Panel>

      {/* ── Agent 详情抽屉 ── */}
      {sel && (
        <ModalShell
          open
          onClose={() => setDrawer(null)}
          title={
            <div style={{ display: 'flex', alignItems: 'center' }}>
              <span className={styles.dTitle}>{sel.name}</span>
              <Chip
                tone={agentStatusTone(sel.status)}
                style={{ marginLeft: 10 }}
              >
                {sel.status_label}
              </Chip>
              {![
                'rag_qa',
                'code_review',
                'data_analysis',
                'translator',
                'sql_agent',
                'monitor',
              ].includes(sel.id) && (
                <>
                  <button
                    type="button"
                    onClick={() => {
                      setDrawer(null);
                      openEdit(sel);
                    }}
                    style={{
                      marginLeft: 10,
                      height: 28,
                      padding: '0 10px',
                      border: '1px solid var(--db-border)',
                      borderRadius: 999,
                      background: 'transparent',
                      color: 'var(--db-fg)',
                      font: '500 11px/1 sans-serif',
                      cursor: 'pointer',
                    }}
                  >
                    编辑
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      handleDeleteAgent(sel.id);
                      setDrawer(null);
                    }}
                    style={{
                      height: 28,
                      padding: '0 10px',
                      border: '1px solid #ef4444',
                      borderRadius: 999,
                      background: 'transparent',
                      color: '#ef4444',
                      font: '500 11px/1 sans-serif',
                      cursor: 'pointer',
                    }}
                  >
                    删除
                  </button>
                </>
              )}
            </div>
          }
          width="min(540px,calc(100vw - 32px))"
        >
          <div className={styles.dSection}>
            <div className={styles.dSecTitle}>基本信息</div>
            <div className={styles.dInfoGrid}>
              <div className={styles.dInfoItem}>
                <span className={styles.dInfoLabel}>描述</span>
                <span className={styles.dInfoValue}>{sel.description}</span>
              </div>
              <div className={styles.dInfoItem}>
                <span className={styles.dInfoLabel}>模型</span>
                <span className={styles.dInfoValue}>{sel.model}</span>
              </div>
              <div className={styles.dInfoItem}>
                <span className={styles.dInfoLabel}>工具</span>
                <span className={styles.dInfoValue}>
                  {sel.tools.join(', ') || '无'}
                </span>
              </div>
              <div className={styles.dInfoItem}>
                <span className={styles.dInfoLabel}>成功率</span>
                <span className={styles.dInfoValue}>{sel.success_rate}%</span>
              </div>
            </div>
          </div>
          <div className={styles.dSection}>
            <div className={styles.dSecTitle}>性能趋势</div>
            <div className={styles.dBars}>
              {/* 无真实趋势数据时用演示占位柱高 */}
              {(trends.length
                ? trends.map((t: { calls: number }) => t.calls)
                : [40, 55, 35, 70, 60, 80, 45]
              ).map((h, i) => {
                // 柱高占位元素无稳定 id，用位置 key
                const rowKey = `bar-${i}`;
                return (
                  <div
                    key={rowKey}
                    className={styles.dBar}
                    style={{ height: h }}
                  />
                );
              })}
            </div>
            <div className={styles.dBarLabels}>
              <span>一</span>
              <span>二</span>
              <span>三</span>
              <span>四</span>
              <span>五</span>
              <span>六</span>
              <span>日</span>
            </div>
          </div>
          <div className={styles.dSection}>
            <div className={styles.dSecTitle}>工具调用</div>
            {toolsUsage.map((t) => (
              <div key={t.name} className={styles.dToolItem}>
                <span className={styles.dToolName}>{t.name}</span>
                <span className={styles.dToolRight}>
                  <span className={styles.dToolCount}>{t.today_calls}</span>
                  <div className={styles.dToolBarBg}>
                    <div
                      className={styles.dToolBarFill}
                      style={{
                        width: `${Math.min(100, (t.today_calls / Math.max(1, toolsUsage[0]?.today_calls || 1)) * 100)}%`,
                      }}
                    />
                  </div>
                </span>
              </div>
            ))}
          </div>
        </ModalShell>
      )}

      {/* Agent 日志弹窗 */}
      {showLogs && logsAgent && (
        <ModalShell
          open
          onClose={() => setShowLogs(false)}
          title={
            <div style={{ display: 'flex', alignItems: 'center' }}>
              <span className={styles.dTitle}>执行日志</span>
              <span className={styles.dChip}>{logsAgent.name}</span>
            </div>
          }
          width="min(540px,calc(100vw - 32px))"
        >
          {logsLoading ? (
            <div
              style={{
                padding: 24,
                textAlign: 'center',
                color: 'var(--db-muted-fg)',
                fontSize: 13,
              }}
            >
              加载中...
            </div>
          ) : logs.length === 0 ? (
            <div
              style={{
                padding: 24,
                textAlign: 'center',
                color: 'var(--db-muted-fg)',
                fontSize: 13,
              }}
            >
              暂无执行记录
            </div>
          ) : (
            logs.map((l: AgentLog) => {
              const statusColors: Record<string, ChipTone> = {
                completed: 'ok',
                running: 'run',
                failed: 'err',
                paused: 'wait',
              };
              const statusLabels: Record<string, string> = {
                completed: '已完成',
                running: '执行中',
                failed: '失败',
                paused: '暂停',
              };
              return (
                <div
                  key={l.id}
                  style={{
                    display: 'flex',
                    gap: 12,
                    padding: '12px 0',
                    borderBottom:
                      '1px solid color-mix(in srgb,var(--db-border) 60%,transparent)',
                    alignItems: 'flex-start',
                  }}
                >
                  <Chip
                    tone={statusColors[l.status] || 'wait'}
                    style={{ flexShrink: 0, marginTop: 2 }}
                  >
                    {statusLabels[l.status] || l.status_label || l.status}
                  </Chip>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={{ fontSize: 13, fontWeight: 500 }}>
                      {l.task_id || '—'}
                    </div>
                    {l.result && (
                      <div
                        style={{
                          fontSize: 12,
                          color: 'var(--db-muted-fg)',
                          marginTop: 4,
                          lineHeight: 1.5,
                          wordBreak: 'break-all',
                        }}
                      >
                        {l.result}
                      </div>
                    )}
                    <div
                      style={{
                        fontSize: 11,
                        color: 'var(--db-muted-fg)',
                        marginTop: 4,
                      }}
                    >
                      {l.iterations || 0} 次迭代 ·{' '}
                      {l.created_at?.slice(0, 16)?.replace('T', ' ') || '—'}
                    </div>
                  </div>
                </div>
              );
            })
          )}
        </ModalShell>
      )}

      {/* 启动 Agent 弹窗：任务描述必填，确认后执行 */}
      {runTarget && (
        <ModalShell
          open
          onClose={() => {
            if (!runLoading) {
              setRunTarget(null);
              setRunTask('');
            }
          }}
          title={
            <div style={{ display: 'flex', alignItems: 'center' }}>
              <span className={styles.dTitle}>启动执行</span>
              <span className={styles.dChip}>{runTarget.name}</span>
            </div>
          }
          width="min(540px,calc(100vw - 32px))"
          footer={
            <>
              <CancelButton
                disabled={runLoading}
                onClick={() => {
                  setRunTarget(null);
                  setRunTask('');
                }}
              >
                取消
              </CancelButton>
              <PrimaryButton disabled={runLoading} onClick={handleRunStart}>
                {runLoading ? '执行中...' : '开始执行'}
              </PrimaryButton>
            </>
          }
        >
          <div>
            <label
              htmlFor="agent-run-task"
              style={{
                display: 'block',
                fontSize: 13,
                fontWeight: 600,
                marginBottom: 10,
              }}
            >
              任务描述 <span style={{ color: '#ef4444' }}>*</span>
            </label>
            <textarea
              id="agent-run-task"
              style={{
                width: '100%',
                height: 108,
                border: '1px solid var(--db-border)',
                borderRadius: 10,
                padding: '10px 14px',
                font: `14px/1.6 ${FONT_FAMILY}`,
                color: 'var(--db-fg)',
                background: 'var(--db-bg)',
                outline: 'none',
                resize: 'none',
                boxSizing: 'border-box',
              }}
              placeholder={`描述要交给「${runTarget.name}」执行的任务...`}
              value={runTask}
              onChange={(e) => setRunTask(e.target.value)}
            />
          </div>
        </ModalShell>
      )}

      {/* ── 新建 / 编辑 Agent 弹窗 ── */}
      {showNewAgent && (
        <ModalShell
          open
          onClose={() => {
            setShowNewAgent(false);
            setIsEditing(false);
          }}
          title={isEditing ? '编辑 Agent' : '新建 Agent'}
          width="min(680px,calc(100vw - 32px))"
          bodyStyle={{
            padding: '30px 38px 34px',
            display: 'flex',
            flexDirection: 'column',
            gap: 24,
            // 两列宽版需要更高身位：给足最小高度让按钮沉底、中下部留白显大气
            minHeight: 'min(440px, calc(85vh - 120px))',
          }}
          footer={
            <>
              <CancelButton
                onClick={() => {
                  setShowNewAgent(false);
                  setIsEditing(false);
                }}
              >
                取消
              </CancelButton>
              <PrimaryButton onClick={handleSaveAgent}>
                {isEditing ? '保存' : '创建'}
              </PrimaryButton>
            </>
          }
        >
          {/* 名称 + 模型：两列并排；窄于 560 视口自动换行成单列 */}
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fit, minmax(250px, 1fr))',
              gap: 20,
            }}
          >
            <div>
              <label
                htmlFor="agent-name"
                style={{
                  display: 'block',
                  fontSize: 13,
                  fontWeight: 600,
                  marginBottom: 10,
                }}
              >
                Agent 名称 <span style={{ color: '#ef4444' }}>*</span>
              </label>
              <input
                id="agent-name"
                style={{
                  width: '100%',
                  height: 42,
                  border: '1px solid var(--db-border)',
                  borderRadius: 10,
                  padding: '0 14px',
                  font: `14px ${FONT_FAMILY}`,
                  color: 'var(--db-fg)',
                  background: 'var(--db-bg)',
                  outline: 'none',
                  boxSizing: 'border-box',
                }}
                required
                placeholder="例如：数据分析助手"
                value={naName}
                onChange={(e) => setNaName(e.target.value)}
              />
            </div>
            <div>
              <label
                htmlFor="agent-model"
                style={{
                  display: 'block',
                  fontSize: 13,
                  fontWeight: 600,
                  marginBottom: 10,
                }}
              >
                模型
              </label>
              <select
                id="agent-model"
                style={{
                  width: '100%',
                  height: 42,
                  border: '1px solid var(--db-border)',
                  borderRadius: 10,
                  padding: '0 14px',
                  font: `14px ${FONT_FAMILY}`,
                  color: 'var(--db-fg)',
                  background: 'var(--db-bg)',
                  outline: 'none',
                }}
                value={naModel}
                onChange={(e) => setNaModel(e.target.value)}
              >
                {modelList.length > 0 ? (
                  modelList.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.name}
                    </option>
                  ))
                ) : (
                  // fallback：模型列表接口未就绪时回退到内置模型，保证下拉可选
                  <option value="deepseek-v4-flash">DeepSeek V4</option>
                )}
              </select>
            </div>
          </div>

          {/* 描述：独占一行、加高留白供多行介绍 */}
          <div>
            <label
              htmlFor="agent-desc"
              style={{
                display: 'block',
                fontSize: 13,
                fontWeight: 600,
                marginBottom: 10,
              }}
            >
              描述
            </label>
            <textarea
              id="agent-desc"
              style={{
                width: '100%',
                height: 104,
                border: '1px solid var(--db-border)',
                borderRadius: 10,
                padding: '10px 14px',
                font: `14px/1.6 ${FONT_FAMILY}`,
                color: 'var(--db-fg)',
                background: 'var(--db-bg)',
                outline: 'none',
                resize: 'none',
                boxSizing: 'border-box',
              }}
              placeholder="描述 Agent 的功能..."
              value={naDesc}
              onChange={(e) => setNaDesc(e.target.value)}
            />
          </div>

          {/* 工具：按钮组分区标题，非单个控件标签，用 div 避免误用 label */}
          <div>
            <div
              style={{
                display: 'block',
                fontSize: 13,
                fontWeight: 600,
                marginBottom: 10,
              }}
            >
              工具
            </div>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
              {['calculator', 'current_time', 'json_parser'].map((tool) => (
                <button
                  key={tool}
                  type="button"
                  onClick={() =>
                    setNaTools((prev) =>
                      prev.includes(tool)
                        ? prev.filter((t) => t !== tool)
                        : [...prev, tool],
                    )
                  }
                  style={{
                    padding: '8px 18px',
                    border: `1px solid ${naTools.includes(tool) ? 'var(--db-primary)' : 'var(--db-border)'}`,
                    borderRadius: 999,
                    fontSize: 13,
                    cursor: 'pointer',
                    background: naTools.includes(tool)
                      ? 'color-mix(in srgb, var(--db-primary) 10%, transparent)'
                      : 'transparent',
                    color: naTools.includes(tool)
                      ? 'var(--db-primary)'
                      : 'var(--db-muted-fg)',
                  }}
                >
                  {tool}
                </button>
              ))}
            </div>
          </div>
        </ModalShell>
      )}
    </>
  );
};
export default AgentsPage;
