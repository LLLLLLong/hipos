/** 模型网关 —— 提供商/模型 CRUD + 智能路由/故障降级配置 + 连接/批量测试。路由: /models */

import { createStyles } from 'antd-style';
import React, { useCallback, useEffect, useState } from 'react';
import {
  CancelButton,
  Chip,
  CodeCell,
  confirmDelete,
  EmptyRow,
  OutlineButton,
  PageHeader,
  Panel,
  PrimaryButton,
  SvgIcon,
} from '@/components';
import ModalShell from '@/components/ModalShell';
import PaginationBar from '@/components/PaginationBar';
import { useAppMessage, useAppModal } from '@/infra/useAppMessage';
import {
  FONT_FAMILY,
  FormTokens,
  PAGEC,
  TableTokens,
} from '@/styles/form-tokens';
import { triggerDownload } from '@/utils/format';
import type { ModelItem, ModelStats } from './service';
import {
  createModel,
  deleteModel,
  fetchModelStats,
  fetchModels,
  fetchRouteConfig,
  saveRouteConfig,
  testModel,
  updateModel,
} from './service';

// PAGEC 调色板简写，供内联样式取色
const C = PAGEC;

/** 降级链编辑行：from 模型失败重试耗尽 → 降级到 to（key 仅作列表稳定 id） */
interface FallbackRow {
  key: string;
  from: string;
  to: string;
}

/** 行为配置生成的局部随机 key（非持久字段，仅保证 React 列表稳定） */
const genRowKey = () => Math.random().toString(36).slice(2);

/** 服务端分页每页条数（与 GET /models?page_size 对齐） */
const PAGE_SIZE = 10;

/** 行数组 → gateway_config.fallback_chain 映射（过滤空选择与降级到自身） */
function toChainDict(rows: FallbackRow[]): Record<string, string> {
  const dict: Record<string, string> = {};
  for (const r of rows) {
    if (r.from && r.to && r.from !== r.to) dict[r.from] = r.to;
  }
  return dict;
}

const useStyles = createStyles(({ css }) => ({
  kpis: css`display:grid;grid-template-columns:repeat(3,1fr);gap:16px;margin-bottom:28px;@media(max-width:860px){grid-template-columns:repeat(1,1fr);}`,
  kpiCard: css`border:1px solid var(--db-border);border-radius:14px;padding:16px;`,
  kpiLbl: css`font-size:13px;color:var(--db-muted-fg);margin-bottom:8px;`,
  kpiV: css`font-size:28px;font-weight:700;font-variant-numeric:tabular-nums;line-height:1.2;`,
  panel: css`border:1px solid var(--db-border);border-radius:14px;overflow-x:auto;margin-bottom:28px;`,
  pBtn: css`display:inline-flex;align-items:center;gap:6px;height:32px;padding:0 13px;border:1px solid var(--db-border);border-radius:999px;background:var(--db-bg);color:var(--db-fg);font:500 12px ${FONT_FAMILY};cursor:pointer;transition:background .14s;&:hover{background:var(--db-muted);}`,
  table: css`width:100%;border-collapse:collapse;@media(max-width:860px){min-width:720px;}`,
  th: css`text-align:left;font:600 ${TableTokens.thFont}/1 ${FONT_FAMILY};color:var(--db-muted-fg);padding:12px 16px;border-bottom:1px solid var(--db-border);`,
  td: css`padding:${TableTokens.tdPadding};border-bottom:1px solid color-mix(in srgb,var(--db-border) 60%,transparent);font-size:${TableTokens.tdFont};height:${TableTokens.tdHeight};`,
  trHov: css`transition:background .12s;&:hover{background:${TableTokens.rowHoverBg};}`,
  name: css`display:flex;align-items:center;gap:10px;font-weight:500;`,
  ic: css`width:28px;height:28px;flex:none;border-radius:8px;display:grid;place-items:center;font-size:13px;color:var(--db-primary-fg);`,
  metric: css`font-variant-numeric:tabular-nums;font-weight:600;`,
  act: css`display:inline-flex;align-items:center;justify-content:center;width:28px;height:28px;border:0;border-radius:8px;background:transparent;color:var(--db-muted-fg);cursor:pointer;&:hover{background:var(--db-muted);color:var(--db-fg);}`,
  sectTitle: css`margin-bottom:16px;`,
  sH2: css`margin:0 0 4px;font-size:15px;font-weight:600;`,
  sDesc: css`margin:0;font-size:13px;color:var(--db-muted-fg);line-height:1.5;`,
  rGrid: css`display:grid;grid-template-columns:repeat(2,1fr);gap:16px;@media(max-width:860px){grid-template-columns:repeat(1,1fr);}`,
  routeGrid: css`display:grid;grid-template-columns:repeat(3,1fr);gap:14px;@media(max-width:860px){grid-template-columns:repeat(1,1fr);}`,
  rCard: css`border:1px solid var(--db-border);border-radius:14px;padding:20px;`,
  rCardH: css`display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:12px;`,
  rCardIcon: css`width:36px;height:36px;flex:none;border-radius:10px;display:grid;place-items:center;background:color-mix(in srgb,var(--db-primary) 12%,transparent);`,
  rCardTitle: css`margin:0;font-size:13px;font-weight:600;`,
  rCardDesc: css`margin:0;font-size:13px;color:var(--db-muted-fg);line-height:1.6;`,
  toggle: css`width:40px;height:22px;border-radius:999px;border:0;background:var(--db-primary);position:relative;cursor:pointer;transition:background .2s;flex-shrink:0;&.off{background:var(--db-muted-fg);}&::after{content:'';position:absolute;top:2px;left:20px;width:18px;height:18px;border-radius:50%;background:var(--db-primary-fg);transition:left .2s;box-shadow:0 1px 2px color-mix(in srgb,var(--db-fg) 15%,transparent);}&.off::after{left:2px;}`,
  fbHint: css`font-size:12px;color:var(--db-muted-fg);`,
  fbRow: css`display:flex;align-items:center;gap:10px;margin-bottom:10px;&:last-child{margin-bottom:0;}`,
  fbSel: css`flex:1;min-width:0;height:${FormTokens.inputHeight};padding:0 32px 0 12px;border:1px solid var(--db-border);border-radius:${FormTokens.inputRadius};background:var(--db-bg);color:var(--db-fg);font:13px ${FONT_FAMILY};outline:none;appearance:none;cursor:pointer;background-image:${FormTokens.selectArrow};background-repeat:no-repeat;background-position:${FormTokens.selectArrowPosition};background-size:${FormTokens.selectArrowSize};transition:border-color .16s,box-shadow .16s;&:hover:not(:focus):not(:disabled){border-color:color-mix(in srgb,var(--db-primary) 40%,var(--db-border));}&:focus{border-color:var(--db-primary);box-shadow:0 0 0 3px color-mix(in srgb,var(--db-primary) 15%,transparent);}`,
  fbDel: css`flex:none;width:30px;height:30px;border:0;border-radius:8px;background:transparent;color:var(--db-muted-fg);font-size:13px;line-height:1;cursor:pointer;transition:background .12s,color .12s;&:hover{background:color-mix(in srgb,#ef4444 10%,transparent);color:#ef4444;}`,
  fbEmpty: css`font-size:13px;color:var(--db-muted-fg);margin:2px 0 14px;line-height:1.6;`,
  modalInput: css`
    width:100%;height:40px;
    border:1px solid var(--db-border);border-radius:${FormTokens.inputRadius};
    padding:0 16px;font:14px ${FONT_FAMILY};
    color:var(--db-fg);background:var(--db-card);
    outline:none;box-sizing:border-box;
    transition:border-color .16s,box-shadow .16s,background .16s;
    &::placeholder{color:var(--db-muted-fg);font-size:14px;}
    &:hover:not(:focus):not(:disabled){
      border-color:color-mix(in srgb,var(--db-primary) 40%,var(--db-border));
      background:color-mix(in srgb,var(--db-primary) 2%,var(--db-card));
    }
    &:focus{
      border-color:var(--db-primary);
      box-shadow:0 0 0 4px color-mix(in srgb,var(--db-primary) 15%,transparent);
    }
    &:disabled{background:var(--db-muted);opacity:0.5;cursor:not-allowed;}
  `,
  modalSelect: css`
    width:100%;height:40px;
    border:1px solid var(--db-border);border-radius:${FormTokens.inputRadius};
    padding:0 36px 0 16px;font:14px ${FONT_FAMILY};
    color:var(--db-fg);background:var(--db-card);
    background-image:${FormTokens.selectArrow};background-repeat:no-repeat;
    background-position:${FormTokens.selectArrowPosition};background-size:${FormTokens.selectArrowSize};
    outline:none;appearance:none;cursor:pointer;box-sizing:border-box;
    transition:border-color .16s,box-shadow .16s,background .16s;
    &:hover:not(:focus):not(:disabled){
      border-color:color-mix(in srgb,var(--db-primary) 40%,var(--db-border));
    }
    &:focus{
      border-color:var(--db-primary);
      box-shadow:0 0 0 4px color-mix(in srgb,var(--db-primary) 15%,transparent);
    }
  `,
  /** 卡片内 select（路由规则/连接测试共用）：与 audit pgSelect 同构 —— appearance:none 时补箭头 + focus ring */
  pgSel: css`
    width:100%;height:${FormTokens.inputHeight};
    border:1px solid var(--db-border);border-radius:${FormTokens.inputRadius};
    padding:0 32px 0 12px;font:13px ${FONT_FAMILY};
    color:var(--db-fg);background:var(--db-bg);
    background-image:${FormTokens.selectArrow};background-repeat:no-repeat;
    background-position:${FormTokens.selectArrowPosition};background-size:${FormTokens.selectArrowSize};
    outline:none;appearance:none;cursor:pointer;box-sizing:border-box;
    transition:border-color .16s,box-shadow .16s;
    &:hover:not(:focus):not(:disabled){
      border-color:color-mix(in srgb,var(--db-primary) 40%,var(--db-border));
    }
    &:focus{
      border-color:var(--db-primary);
      box-shadow:0 0 0 3px color-mix(in srgb,var(--db-primary) 15%,transparent);
    }
  `,
  modalLabel: css`
    display:block;font-size:${FormTokens.labelSize};font-weight:${FormTokens.labelWeight};
    margin-bottom:${FormTokens.labelMarginBottom};
  `,
}));

const PROVIDER_OPTIONS = [
  ['custom', '自定义'],
  ['openai', 'OpenAI'],
  ['deepseek', 'DeepSeek'],
  ['anthropic', 'Anthropic'],
  ['google', 'Google (Gemini)'],
  ['mistral', 'Mistral AI'],
  ['groq', 'Groq'],
  ['ollama', 'Ollama (本地)'],
  ['baidu', '百度 (文心)'],
  ['alibaba', '阿里 (通义)'],
  ['zhipu', '智谱 (GLM)'],
  ['moonshot', '月之暗面 (Kimi)'],
  ['bytedance', '字节 (豆包)'],
] as const;

const ModelsPage: React.FC = () => {
  const { styles } = useStyles();
  /** 当页模型 items（服务端分页切片，表格 body 用） */
  const [models, setModels] = useState<ModelItem[]>([]);
  /** 全量模型源：下拉/批量测试/导出等需要跨页完整列表的消费方使用 */
  const [allModels, setAllModels] = useState<ModelItem[]>([]);
  /** 服务端分页态：page 为请求页码，totalItems/totalPages 由后端 total/total_pages 回填 */
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [totalItems, setTotalItems] = useState(0);
  const [stats, setStats] = useState<ModelStats | null>(null);
  /** meta（统计/路由）加载态：gate KPI 区，与列表加载态分离避免翻页抖动 */
  const [loading, setLoading] = useState(false);
  /** 列表加载态（翻页/重拉当页时置位，gate 表格空态/指标占位） */
  const [listLoading, setListLoading] = useState(false);
  const [sRoute, setSmartRoute] = useState(true);
  const [failover, setFailover] = useState(true);
  const [fallbackRows, setFallbackRows] = useState<FallbackRow[]>([]);
  const messageApi = useAppMessage();
  const modal = useAppModal();
  const [showForm, setShowForm] = useState(false);
  const [editTarget, setEditTarget] = useState<ModelItem | null>(null);
  const [formName, setFormName] = useState('');
  const [formProvider, setFormProvider] = useState('custom');
  const [formModelId, setFormModelId] = useState('');
  const [formEndpoint, setFormEndpoint] = useState('');
  const [formApiKey, setFormApiKey] = useState('');
  const [formPriority, setFormPriority] = useState(1);
  const [formCtx, setFormCtx] = useState(0);
  const [formPricing, setFormPricing] = useState('');
  const [formIsActive, setFormIsActive] = useState(true);
  const [formSubmitting, setFormSubmitting] = useState(false);
  const [showApiKey, setShowApiKey] = useState(false);
  const [showTest, setShowTest] = useState(false);
  const [testModelId, setTestModelId] = useState('deepseek-v4-flash');
  const [testResult, setTestResult] = useState<{
    model: string;
    latency_ms: number;
    output: string;
    tokens: number;
    error?: string;
  } | null>(null);
  const [testLoading, setTestLoading] = useState(false);
  const [batchTesting, setBatchTesting] = useState(false);
  const [batchResults, setBatchResults] = useState<any[]>([]);
  const [showBatchTest, setShowBatchTest] = useState(false);
  const [batchPrompt, setBatchPrompt] = useState(
    'Hello, 请用一句话介绍你自己。',
  );

  /** 批量测试：串行遍历全部模型，单个失败仅记入结果不中断；延迟缺失时用本地计时兜底 */
  const handleBatchTest = async () => {
    setBatchTesting(true);
    setBatchResults([]);
    const results: any[] = [];
    for (const model of allModels) {
      try {
        const start = Date.now();
        const data = await testModel(model.id, batchPrompt);
        results.push({
          model: model.id,
          name: model.name,
          latency_ms: data.latency_ms || Date.now() - start,
          tokens: data.tokens || 0,
          output: (data.output || '-').slice(0, 60), // 输出截断，避免结果表被撑开
          error: data.error || '',
        });
      } catch {
        results.push({
          model: model.id,
          name: model.name,
          latency_ms: 0,
          tokens: 0,
          output: '-',
          error: '请求失败',
        });
      }
      setBatchResults([...results]);
    }
    setBatchTesting(false);
  };
  const [routeRules, setRouteRules] = useState<{
    simple: string;
    default: string;
    complex: string;
  }>({
    // 与后端 GatewayConfig.route_rules 默认一致：无显式模型一律 V4（思考默认开启）
    simple: 'deepseek-v4-flash',
    default: 'deepseek-v4-flash',
    complex: 'deepseek-v4-flash',
  });

  /** 拉取当页模型 items（服务端分页切片）；翻页只重拉列表，不惊动 KPI/统计/路由区 */
  const loadList = useCallback(async () => {
    setListLoading(true);
    try {
      const r = await fetchModels({ page, page_size: PAGE_SIZE }).catch(
        () =>
          ({
            models: [] as ModelItem[],
            total: 0,
            default: '',
            total_pages: 1,
          }) as { models: ModelItem[]; total: number; total_pages: number },
      );
      setModels(r.models || []);
      setTotalPages(r.total_pages || 1);
      setTotalItems(r.total || 0);
    } catch {}
    setListLoading(false);
  }, [page]);

  /** 拉取全量模型 + 今日统计 + 路由配置：与分页无关，仅挂载与增删改后刷新 */
  const loadMeta = useCallback(async () => {
    setLoading(true);
    try {
      const [r, s, cfg] = await Promise.all([
        fetchModels().catch(() => null),
        fetchModelStats().catch(() => null),
        fetchRouteConfig().catch(
          () =>
            ({
              smart_route: true,
              failover: true,
              route_rules: {
                simple: 'deepseek-v4-flash',
                default: 'deepseek-v4-flash',
                complex: 'deepseek-v4-flash',
              },
            }) as any,
        ),
      ]);
      if (r) {
        setAllModels(r.models || []);
        if (r.default) setTestModelId(r.default); // 测试弹窗默认模型跟随后端默认（LLM_DEFAULT_MODEL）
      }
      setStats(s as ModelStats | null);
      setSmartRoute(cfg.smart_route);
      setFailover(cfg.failover);
      if (cfg.route_rules) setRouteRules(cfg.route_rules);
      // fallback_chain 经 Promise.all 联合类型推断为 unknown，按业务契约显式收紧
      const chain = cfg.fallback_chain as Record<string, string> | undefined;
      if (chain)
        setFallbackRows(
          Object.entries(chain).map(([from, to]) => ({
            key: genRowKey(),
            from,
            to,
          })),
        );
    } catch {}
    setLoading(false);
  }, []);

  // 挂载两路并行；page 变化时 loadList 因依赖重跑、loadMeta 不重跑
  useEffect(() => {
    loadList();
  }, [loadList]);

  useEffect(() => {
    loadMeta();
  }, [loadMeta]);

  /** 增删/启停成功后原地刷新当前页 + meta（不跳回第一页，与 agents/skills 一致） */
  const refreshAll = useCallback(() => {
    loadList();
    loadMeta();
  }, [loadList, loadMeta]);

  // ── 路由配置 ──
  /** 开关本地即时生效，再静默持久化（保存失败不打扰用户） */
  const toggleRoute = async (v: boolean) => {
    setSmartRoute(v);
    await saveRouteConfig({ smart_route: v }).catch(() => {});
  };

  const toggleFailover = async (v: boolean) => {
    setFailover(v);
    await saveRouteConfig({ failover: v }).catch(() => {});
  };

  const saveRouteRules = async (rules: typeof routeRules) => {
    setRouteRules(rules);
    await saveRouteConfig({ route_rules: rules } as any).catch(() => {});
  };

  /** 降级链行：本地即时生效，过滤空/降级到自身后静默持久化 */
  const saveFallbackRows = async (rows: FallbackRow[]) => {
    setFallbackRows(rows);
    await saveRouteConfig({ fallback_chain: toChainDict(rows) }).catch(
      () => {},
    );
  };
  const setFallbackRow = (i: number, patch: Partial<FallbackRow>) =>
    saveFallbackRows(
      fallbackRows.map((r, x) => (x === i ? { ...r, ...patch } : r)),
    );
  const addFallbackRow = () =>
    saveFallbackRows([...fallbackRows, { key: genRowKey(), from: '', to: '' }]);
  const removeFallbackRow = (i: number) =>
    saveFallbackRows(fallbackRows.filter((_, x) => x !== i));

  /** 导出模型与路由配置快照为 JSON 文件，便于备份/迁移 */
  const handleExport = () => {
    const data = {
      models: allModels,
      config: { smart_route: sRoute, failover },
      exported_at: new Date().toISOString(),
    };
    const blob = new Blob([JSON.stringify(data, null, 2)], {
      type: 'application/json',
    });
    triggerDownload(blob, 'models-config.json');
    messageApi.success('配置已导出');
  };

  // ── 模型 CRUD ──
  const openAddModal = () => {
    setFormName('');
    setFormProvider('custom');
    setFormModelId('');
    setFormEndpoint('');
    setFormApiKey('');
    setFormPriority(1);
    setFormCtx(0);
    setFormPricing('');
    setShowApiKey(false);
    setEditTarget(null);
    setShowForm(true);
  };

  /** 编辑回填表单；API 密钥留空需重新输入（服务端不回传明文密钥） */
  const openEditModal = (m: ModelItem) => {
    setEditTarget(m);
    setFormName(m.name || '');
    setFormProvider(m.provider || 'custom');
    setFormModelId(m.id);
    setFormEndpoint(m.api_base_url || '');
    setFormApiKey('');
    setFormPriority(m.priority || 1);
    setFormCtx(m.context_window || 0);
    setFormPricing(m.pricing || '');
    setFormIsActive(m.is_active !== false);
    setShowApiKey(false);
    setShowForm(true);
  };

  /** 新增模型：必填校验通过后提交，成功则关闭弹窗并刷新列表 */
  const handleAddSubmit = async () => {
    if (!formModelId.trim() || !formName.trim()) {
      messageApi.warning('请填写必填字段（标 * 的字段）');
      return;
    }
    if (!formEndpoint.trim()) {
      messageApi.warning('请填写 API Endpoint');
      return;
    }
    if (!formApiKey.trim()) {
      messageApi.warning('请填写 API 密钥');
      return;
    }
    setFormSubmitting(true);
    try {
      await createModel({
        id: formModelId.trim(),
        name: formName.trim(),
        provider: formProvider,
        api_base_url: formEndpoint.trim(),
        api_key: formApiKey.trim(),
        priority: formPriority,
        is_active: true,
        context_window: formCtx,
        pricing: formPricing.trim(),
      });
      setShowForm(false);
      refreshAll();
      messageApi.success('模型添加成功');
    } catch (e: any) {
      messageApi.error(e?.message || '添加失败');
    }
    setFormSubmitting(false);
  };

  /** 编辑模型：ID 创建后固定不可改，其余字段可更新，成功则刷新列表 */
  const handleEditSubmit = async () => {
    if (!editTarget || !formName.trim()) {
      messageApi.warning('请填写必填字段（标 * 的字段）');
      return;
    }
    if (!formEndpoint.trim()) {
      messageApi.warning('请填写 API Endpoint');
      return;
    }
    setFormSubmitting(true);
    try {
      await updateModel(editTarget.id, {
        name: formName.trim(),
        provider: formProvider,
        api_base_url: formEndpoint.trim(),
        api_key: formApiKey.trim(),
        priority: formPriority,
        context_window: formCtx,
        is_active: formIsActive,
        pricing: formPricing.trim(),
      });
      setShowForm(false);
      setEditTarget(null);
      refreshAll();
      messageApi.success('模型更新成功');
    } catch (e: any) {
      messageApi.error(e?.message || '更新失败');
    }
    setFormSubmitting(false);
  };

  const handleDeleteModel = (m: ModelItem) => {
    confirmDelete(
      modal,
      {
        noun: `模型「${m.name}」`,
        onOk: async () => {
          await deleteModel(m.id);
          refreshAll();
        },
      },
      messageApi,
    );
  };

  const handleTest = async () => {
    setTestLoading(true);
    setTestResult(null);
    try {
      const result = await testModel(
        testModelId,
        'Hello, 请用一句话介绍你自己。',
      );
      setTestResult(result);
    } catch {
      // 失败也回填错误结果，让弹窗展示失败原因
      setTestResult({
        model: testModelId,
        latency_ms: 0,
        output: '',
        tokens: 0,
        error: '测试失败',
      });
    }
    setTestLoading(false);
  };

  // ── 页面渲染 ──
  return (
    <>
      <PageHeader
        title="模型网关"
        desc="统一管理 LLM 提供商、路由策略与成本控制"
        actions={
          <>
            <OutlineButton onClick={handleExport}>
              {
                <SvgIcon width={15} height={15} strokeWidth={1.8}>
                  <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                  <polyline points="7 10 12 15 17 10" />
                  <line x1="12" y1="15" x2="12" y2="3" />
                </SvgIcon>
              }
              导出配置
            </OutlineButton>
            <OutlineButton
              onClick={() => {
                setTestResult(null);
                setShowTest(true);
              }}
            >
              {
                <SvgIcon width={15} height={15} strokeWidth={1.8}>
                  <path d="M13 3 5 14h6l-1 7 8-11h-6l1-7Z" />
                </SvgIcon>
              }
              连接测试
            </OutlineButton>
            <OutlineButton
              onClick={() => {
                setBatchResults([]);
                setShowBatchTest(true);
              }}
            >
              {
                <SvgIcon width={15} height={15} strokeWidth={1.8}>
                  <path d="M22 12h-4l-3 9L9 3l-3 9H2" />
                </SvgIcon>
              }
              批量测试
            </OutlineButton>
            <PrimaryButton onClick={openAddModal}>
              {
                <SvgIcon width={15} height={15} strokeWidth={1.8}>
                  <path d="M12 5v14M5 12h14" />
                </SvgIcon>
              }
              添加模型
            </PrimaryButton>
          </>
        }
      />
      {/* ── KPI 统计区 ── */}
      <div className={styles.kpis}>
        {[
          [
            '今日 Token',
            loading
              ? '—'
              : (stats?.today.tokens || 0) >= 1000
                ? `${((stats?.today.tokens || 0) / 1000).toFixed(1)}K`
                : String(stats?.today.tokens || 0),
            '',
          ],
          [
            '今日成本',
            loading ? '—' : `¥${(stats?.today.cost || 0).toFixed(2)}`,
            '',
          ],
          ['API 调用', loading ? '—' : stats?.today.calls || 0, ''],
          [
            '平均延迟',
            loading ? '—' : `${stats?.today.avg_latency_ms || 0} ms`,
            '',
          ],
        ].map(([label, val]) => (
          <div key={label} className={styles.kpiCard}>
            <div className={styles.kpiLbl}>{label}</div>
            <div className={styles.kpiV}>{val}</div>
          </div>
        ))}
      </div>
      {/* ── 模型列表 ── */}
      <Panel
        title="提供商列表"
        sub={`· ${totalItems} 个模型`}
        style={{ marginBottom: 28 }}
      >
        <table className={styles.table}>
          <thead>
            <tr>
              <th className={styles.th}>编号</th>
              <th className={styles.th}>提供商</th>
              <th className={styles.th}>模型</th>
              <th className={styles.th} style={{ whiteSpace: 'nowrap' }}>
                状态
              </th>
              <th className={styles.th}>Token 消耗</th>
              <th className={styles.th}>延迟</th>
              <th className={styles.th} style={{ whiteSpace: 'nowrap' }}>
                操作
              </th>
            </tr>
          </thead>
          <tbody>
            {models.map((p) => {
              const isCustom = p.is_custom;
              return (
                <tr key={p.id} className={`${styles.trHov}`}>
                  <td className={styles.td}>
                    <CodeCell value={p.code} />
                  </td>
                  <td className={styles.td}>
                    <span className={styles.name}>
                      <span
                        className={styles.ic}
                        style={{
                          background: `linear-gradient(135deg, ${C.c1}, ${C.c4})`,
                        }}
                      >
                        {(p.name || '?')[0].toUpperCase()}
                      </span>
                      <div>
                        <div>{p.name}</div>
                        <div
                          style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}
                        >
                          {p.id}
                        </div>
                      </div>
                    </span>
                  </td>
                  <td className={styles.td}>
                    {p.pricing ||
                      (p.context_window
                        ? `${p.context_window / 1000}K ctx`
                        : '—')}
                  </td>
                  <td className={styles.td} style={{ whiteSpace: 'nowrap' }}>
                    {/* 状态推导：停用 > 未测试（自定义且无调用记录）> 运行中 */}
                    {(() => {
                      const inactive = p.is_active === false;
                      const untested =
                        isCustom && !p.today_calls && !p.avg_latency_ms;
                      const tone = inactive ? 'off' : untested ? 'wait' : 'ok';
                      const label = inactive
                        ? '已停用'
                        : untested
                          ? '未测试'
                          : '运行中';
                      return (
                        <Chip size="sm" tone={tone}>
                          {label}
                        </Chip>
                      );
                    })()}
                  </td>
                  <td className={styles.td} style={{ textAlign: 'right' }}>
                    <span className={styles.metric}>
                      {(p.today_tokens || 0) >= 1000
                        ? `${((p.today_tokens || 0) / 1000).toFixed(1)}K`
                        : String(p.today_tokens || 0)}
                    </span>
                  </td>
                  <td className={styles.td} style={{ textAlign: 'right' }}>
                    {(p.avg_latency_ms || 0) > 0 ? (
                      <span className={styles.metric}>
                        {p.avg_latency_ms} ms
                      </span>
                    ) : (
                      '—'
                    )}
                  </td>
                  <td className={styles.td} style={{ whiteSpace: 'nowrap' }}>
                    {isCustom ? (
                      <div style={{ display: 'flex', gap: 6 }}>
                        <button
                          type="button"
                          className={styles.act}
                          onClick={() => openEditModal(p)}
                          title="编辑"
                        >
                          {
                            <SvgIcon width={15} height={15} strokeWidth={1.5}>
                              <path d="M17 3a2.83 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z" />
                              <path d="M15 5l4 4" />
                            </SvgIcon>
                          }
                        </button>
                        <button
                          type="button"
                          className={styles.act}
                          onClick={async () => {
                            try {
                              await updateModel(p.id, {
                                is_active: p.is_active === false,
                              });
                              refreshAll();
                            } catch {}
                          }}
                          title={p.is_active === false ? '启用' : '停用'}
                        >
                          {
                            <SvgIcon width={15} height={15} strokeWidth={1.5}>
                              {p.is_active === false ? (
                                <>
                                  <circle cx="12" cy="12" r="10" />
                                  <path d="M12 8v8M8 12h8" />
                                </>
                              ) : (
                                <>
                                  <circle cx="12" cy="12" r="10" />
                                  <line x1="5" y1="5" x2="19" y2="19" />
                                </>
                              )}
                            </SvgIcon>
                          }
                        </button>
                        <button
                          type="button"
                          className={styles.act}
                          onClick={() => handleDeleteModel(p)}
                          title="删除"
                          style={{ color: C.destructive }}
                        >
                          {
                            <SvgIcon width={15} height={15} strokeWidth={1.5}>
                              <path d="M3 6h18" />
                              <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6" />
                              <path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
                            </SvgIcon>
                          }
                        </button>
                      </div>
                    ) : (
                      <span
                        style={{ color: 'var(--db-muted-fg)', fontSize: 12 }}
                      >
                        内置
                      </span>
                    )}
                  </td>
                </tr>
              );
            })}
            {!listLoading && models.length === 0 && (
              <EmptyRow colSpan={7} label="暂无模型" tdClassName={styles.td} />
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
      {/* ── 路由策略 ── */}
      <div className={styles.sectTitle}>
        <h2 className={styles.sH2}>路由策略</h2>
        <p className={styles.sDesc}>配置模型调度与故障恢复规则</p>
      </div>
      <div className={styles.rGrid}>
        <div className={styles.rCard}>
          <div className={styles.rCardH}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
              <span className={styles.rCardIcon}>
                <SvgIcon width={18} height={18} strokeWidth={1.7}>
                  <circle cx="12" cy="12" r="3" />
                  <path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4M4.93 19.07l2.83-2.83M16.24 7.76l2.83-2.83" />
                </SvgIcon>
              </span>
              <h3 className={styles.rCardTitle}>智能路由</h3>
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={sRoute}
              aria-label="智能路由"
              className={`${styles.toggle}${sRoute ? '' : ' off'}`}
              onClick={() => toggleRoute(!sRoute)}
              title={sRoute ? '点击关闭智能路由' : '点击开启智能路由'}
            />
          </div>
          <p className={styles.rCardDesc}>
            根据任务复杂度、成本和延迟自动选择最优模型。
            {sRoute && '已开启：路由规则见下方配置。'}
          </p>
        </div>
        <div className={styles.rCard}>
          <div className={styles.rCardH}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
              <span className={styles.rCardIcon}>
                <SvgIcon width={18} height={18} strokeWidth={1.7}>
                  <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z" />
                </SvgIcon>
              </span>
              <h3 className={styles.rCardTitle}>故障降级</h3>
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={failover}
              aria-label="故障降级"
              className={`${styles.toggle}${failover ? '' : ' off'}`}
              onClick={() => toggleFailover(!failover)}
              title={failover ? '点击关闭故障降级' : '点击开启故障降级'}
            />
          </div>
          <p className={styles.rCardDesc}>
            当主模型不可用时自动切换至备用模型。
            {failover &&
              '已开启：故障时自动切换至 fallback_chain 中配置的模型。'}
          </p>
        </div>
      </div>

      {/* 降级链配置 */}
      {failover && (
        <div className={styles.sectTitle} style={{ marginTop: 28 }}>
          <div className={styles.panel} style={{ marginBottom: 0 }}>
            <div className={styles.rCard} style={{ padding: '20px 24px' }}>
              <div className={styles.rCardH} style={{ marginBottom: 14 }}>
                <div
                  style={{ display: 'flex', flexDirection: 'column', gap: 2 }}
                >
                  <h3 className={styles.rCardTitle}>降级链</h3>
                  <span className={styles.fbHint}>
                    主模型重试耗尽后，依链切换至备用模型（可增删多条）
                  </span>
                </div>
                <button
                  type="button"
                  className={styles.pBtn}
                  onClick={addFallbackRow}
                >
                  + 添加降级
                </button>
              </div>
              {fallbackRows.length === 0 ? (
                <p className={styles.fbEmpty}>
                  未配置降级链 —— 主模型故障仅重试 3 次后即报错，不会自动切换。
                  点击右上角「+ 添加降级」配置备用模型。
                </p>
              ) : (
                fallbackRows.map((row, i) => (
                  <div key={row.key} className={styles.fbRow}>
                    <select
                      className={styles.fbSel}
                      value={row.from}
                      onChange={(e) =>
                        setFallbackRow(i, { from: e.target.value })
                      }
                    >
                      <option value="">选择主模型</option>
                      {allModels.map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.name}
                        </option>
                      ))}
                    </select>
                    <span className={styles.fbHint}>→ 降级到</span>
                    <select
                      className={styles.fbSel}
                      value={row.to}
                      onChange={(e) =>
                        setFallbackRow(i, { to: e.target.value })
                      }
                    >
                      <option value="">选择备用模型</option>
                      {allModels.map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.name}
                        </option>
                      ))}
                    </select>
                    <button
                      type="button"
                      className={styles.fbDel}
                      onClick={() => removeFallbackRow(i)}
                      title="删除此行"
                    >
                      ✕
                    </button>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}

      {/* 路由规则配置 */}
      {sRoute && (
        <div className={styles.sectTitle} style={{ marginTop: 28 }}>
          <div className={styles.panel} style={{ marginBottom: 0 }}>
            <div className={styles.rCard} style={{ padding: '20px 24px' }}>
              <div className={styles.rCardH} style={{ marginBottom: 16 }}>
                <h3 className={styles.rCardTitle}>路由规则</h3>
                <span style={{ fontSize: 12, color: 'var(--db-muted-fg)' }}>
                  配置不同复杂度级别对应的模型
                </span>
              </div>
              <div className={styles.routeGrid}>
                {[
                  {
                    key: 'simple' as const,
                    label: '简单任务',
                    desc: '短问答、打招呼',
                  },
                  {
                    key: 'default' as const,
                    label: '默认任务',
                    desc: '常规对话',
                  },
                  {
                    key: 'complex' as const,
                    label: '复杂任务',
                    desc: '长文本、推理、代码',
                  },
                ].map(({ key, label, desc }) => (
                  <div
                    key={key}
                    style={{ display: 'flex', flexDirection: 'column', gap: 6 }}
                  >
                    <div style={{ fontSize: 13, fontWeight: 600 }}>{label}</div>
                    <div
                      style={{
                        fontSize: 11,
                        color: 'var(--db-muted-fg)',
                        marginBottom: 4,
                      }}
                    >
                      {desc}
                    </div>
                    <select
                      value={routeRules[key]}
                      onChange={(e) =>
                        saveRouteRules({ ...routeRules, [key]: e.target.value })
                      }
                      className={styles.pgSel}
                    >
                      {allModels.map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.name}
                        </option>
                      ))}
                    </select>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Connection Test Modal */}
      {showTest && (
        <ModalShell
          open
          onClose={() => setShowTest(false)}
          title="连接测试"
          width="min(520px,calc(100vw - 32px))"
          footer={
            <>
              <CancelButton onClick={() => setShowTest(false)}>
                关闭
              </CancelButton>
              <PrimaryButton
                onClick={handleTest}
                disabled={testLoading}
                style={testLoading ? { opacity: 0.6 } : undefined}
              >
                {testLoading ? '测试中...' : '开始测试'}
              </PrimaryButton>
            </>
          }
        >
          <div style={{ marginBottom: 18 }}>
            <label className={styles.modalLabel} htmlFor="test-model">
              选择模型
            </label>
            <select
              id="test-model"
              className={styles.pgSel}
              value={testModelId}
              onChange={(e: any) => setTestModelId(e.target.value)}
            >
              {allModels.map((m: ModelItem) => (
                <option key={m.id} value={m.id}>
                  {m.name || m.id}
                </option>
              ))}
            </select>
          </div>
          {testResult && (
            <div
              style={{
                padding: '14px 18px',
                borderRadius: 10,
                background: testResult.error
                  ? 'color-mix(in srgb, var(--db-destructive) 8%, transparent)'
                  : 'color-mix(in srgb, #22c55e 8%, transparent)',
                marginBottom: 18,
                fontSize: 14,
              }}
            >
              {testResult.error ? (
                <span style={{ color: 'var(--db-destructive)' }}>
                  ❌ {testResult.error}
                </span>
              ) : (
                <div>
                  <span style={{ fontWeight: 600 }}>✅ {testResult.model}</span>
                  <span style={{ marginLeft: 12, color: 'var(--db-muted-fg)' }}>
                    延迟: <b>{testResult.latency_ms}ms</b>
                  </span>
                  <span style={{ marginLeft: 12, color: 'var(--db-muted-fg)' }}>
                    Token: <b>{testResult.tokens}</b>
                  </span>
                  <div
                    style={{
                      marginTop: 8,
                      color: 'var(--db-fg)',
                      wordBreak: 'break-all',
                    }}
                  >
                    {testResult.output}
                  </div>
                </div>
              )}
            </div>
          )}
        </ModalShell>
      )}

      {/* Batch Test Modal */}
      {showBatchTest && (
        <ModalShell
          open
          onClose={() => setShowBatchTest(false)}
          title="批量测试"
          width="min(680px,calc(100vw - 32px))"
        >
          <div
            style={{
              marginBottom: 16,
              display: 'flex',
              gap: 10,
              alignItems: 'center',
            }}
          >
            <input
              value={batchPrompt}
              onChange={(e: any) => setBatchPrompt(e.target.value)}
              placeholder="测试提示词..."
              style={{
                flex: 1,
                height: 38,
                border: '1px solid #e7eaef',
                borderRadius: 10,
                padding: '0 12px',
                font: `13px ${FONT_FAMILY}`,
                color: '#0e1115',
                background: '#fff',
                outline: 'none',
                boxSizing: 'border-box',
              }}
            />
            <button
              type="button"
              onClick={handleBatchTest}
              disabled={batchTesting}
              style={{
                height: 38,
                padding: '0 18px',
                border: 0,
                borderRadius: 999,
                background: 'var(--db-primary)',
                color: 'var(--db-primary-fg)',
                font: `500 13px/1 ${FONT_FAMILY}`,
                cursor: 'pointer',
                opacity: batchTesting ? 0.6 : 1,
                whiteSpace: 'nowrap',
              }}
            >
              {batchTesting ? '测试中...' : '开始批量测试'}
            </button>
          </div>
          {batchResults.length > 0 && (
            <table
              style={{
                width: '100%',
                borderCollapse: 'collapse',
                fontSize: 14,
              }}
            >
              <thead>
                <tr>
                  <th
                    style={{
                      textAlign: 'left',
                      padding: '8px 12px',
                      borderBottom: '1px solid #e7eaef',
                      fontWeight: 600,
                      color: '#7f8d9f',
                      fontSize: 11,
                      textTransform: 'uppercase',
                    }}
                  >
                    模型
                  </th>
                  <th
                    style={{
                      textAlign: 'right',
                      padding: '8px 12px',
                      borderBottom: '1px solid #e7eaef',
                      fontWeight: 600,
                      color: '#7f8d9f',
                      fontSize: 11,
                      textTransform: 'uppercase',
                    }}
                  >
                    延迟
                  </th>
                  <th
                    style={{
                      textAlign: 'right',
                      padding: '8px 12px',
                      borderBottom: '1px solid #e7eaef',
                      fontWeight: 600,
                      color: '#7f8d9f',
                      fontSize: 11,
                      textTransform: 'uppercase',
                    }}
                  >
                    Token
                  </th>
                  <th
                    style={{
                      textAlign: 'left',
                      padding: '8px 12px',
                      borderBottom: '1px solid #e7eaef',
                      fontWeight: 600,
                      color: '#7f8d9f',
                      fontSize: 11,
                      textTransform: 'uppercase',
                    }}
                  >
                    输出
                  </th>
                </tr>
              </thead>
              <tbody>
                {batchResults.map((r) => (
                  <tr
                    key={r.model}
                    style={{
                      borderBottom:
                        '1px solid color-mix(in srgb, #e7eaef 60%, transparent)',
                    }}
                  >
                    <td style={{ padding: '10px 12px', fontWeight: 500 }}>
                      {r.name}
                    </td>
                    <td
                      style={{
                        padding: '10px 12px',
                        textAlign: 'right',
                        color: r.error
                          ? '#ef4444'
                          : r.latency_ms < 500
                            ? '#16a34a'
                            : r.latency_ms < 2000
                              ? '#d97706'
                              : '#ef4444',
                        fontWeight: 600,
                      }}
                    >
                      {r.error ? '-' : `${r.latency_ms}ms`}
                    </td>
                    <td
                      style={{
                        padding: '10px 12px',
                        textAlign: 'right',
                        color: 'var(--db-muted-fg)',
                      }}
                    >
                      {r.tokens || '-'}
                    </td>
                    <td
                      style={{
                        padding: '10px 12px',
                        color: r.error ? '#ef4444' : 'inherit',
                        maxWidth: 200,
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                      }}
                    >
                      {r.error || r.output}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </ModalShell>
      )}

      {/* Add / Edit Model Modal —— 编辑态（editTarget 非空）复用同一表单 */}
      {showForm && (
        <ModalShell
          open
          onClose={() => {
            setShowForm(false);
            setEditTarget(null);
          }}
          title={editTarget ? '编辑模型' : '添加模型'}
          width="min(680px,calc(100vw - 32px))"
          bodyStyle={{ padding: '30px 38px 34px' }}
          footer={
            <>
              <CancelButton
                onClick={() => {
                  setShowForm(false);
                  setEditTarget(null);
                }}
              >
                取消
              </CancelButton>
              <PrimaryButton
                onClick={editTarget ? handleEditSubmit : handleAddSubmit}
                disabled={formSubmitting}
                style={formSubmitting ? { opacity: 0.6 } : undefined}
              >
                {editTarget
                  ? formSubmitting
                    ? '保存中...'
                    : '保存'
                  : formSubmitting
                    ? '添加中...'
                    : '添加'}
              </PrimaryButton>
            </>
          }
        >
          {/* 模型 ID + 显示名称：两列并排；窄屏自动折行 */}
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fit, minmax(250px, 1fr))',
              gap: 20,
            }}
          >
            <div>
              <label className={styles.modalLabel} htmlFor="model-id">
                模型 ID{' '}
                {!editTarget && <span style={{ color: '#ef4444' }}>*</span>}
              </label>
              <input
                id="model-id"
                value={formModelId}
                onChange={(e) => setFormModelId(e.target.value)}
                className={styles.modalInput}
                placeholder={editTarget ? undefined : '例如：gpt-4o-custom'}
                disabled={!!editTarget}
                onKeyDown={
                  editTarget
                    ? undefined
                    : (e: any) => {
                        if (e.key === 'Enter') handleAddSubmit();
                      }
                }
              />
            </div>
            <div>
              <label className={styles.modalLabel} htmlFor="model-name">
                显示名称 <span style={{ color: '#ef4444' }}>*</span>
              </label>
              <input
                id="model-name"
                value={formName}
                onChange={(e) => setFormName(e.target.value)}
                className={styles.modalInput}
                placeholder={editTarget ? undefined : '例如：GPT-4o Custom'}
                required
              />
            </div>
          </div>
          <div style={{ marginBottom: 18 }}>
            <label className={styles.modalLabel} htmlFor="model-provider">
              提供商
            </label>
            <select
              id="model-provider"
              value={formProvider}
              onChange={(e) => setFormProvider(e.target.value)}
              className={styles.modalSelect}
            >
              {PROVIDER_OPTIONS.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </div>
          <div style={{ marginBottom: 18 }}>
            <label className={styles.modalLabel} htmlFor="model-endpoint">
              API Endpoint <span style={{ color: '#ef4444' }}>*</span>
            </label>
            <input
              id="model-endpoint"
              value={formEndpoint}
              onChange={(e) => setFormEndpoint(e.target.value)}
              className={styles.modalInput}
              style={{ fontFamily: 'JetBrains Mono,monospace' }}
              placeholder="https://api.openai.com/v1"
              required
            />
          </div>
          <div style={{ marginBottom: 18 }}>
            <label className={styles.modalLabel} htmlFor="model-key">
              API 密钥 <span style={{ color: '#ef4444' }}>*</span>
            </label>
            <div
              style={{
                position: 'relative',
                display: 'flex',
                alignItems: 'center',
              }}
            >
              <input
                id="model-key"
                type={showApiKey ? 'text' : 'password'}
                value={formApiKey}
                onChange={(e) => setFormApiKey(e.target.value)}
                className={styles.modalInput}
                style={{ paddingRight: 40 }}
                placeholder="sk-..."
              />
              <button
                type="button"
                onClick={() => setShowApiKey(!showApiKey)}
                style={{
                  position: 'absolute',
                  right: 8,
                  top: '50%',
                  transform: 'translateY(-50%)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  width: 28,
                  height: 28,
                  border: 0,
                  borderRadius: 6,
                  background: 'transparent',
                  color: 'var(--db-muted-fg)',
                  cursor: 'pointer',
                }}
                title={showApiKey ? '隐藏' : '查看'}
              >
                {showApiKey ? (
                  <SvgIcon width={16} height={16} strokeWidth={1.6}>
                    <path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24" />
                    <line x1="1" y1="1" x2="23" y2="23" />
                  </SvgIcon>
                ) : (
                  <SvgIcon width={16} height={16} strokeWidth={1.6}>
                    <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8Z" />
                    <circle cx="12" cy="12" r="3" />
                  </SvgIcon>
                )}
              </button>
            </div>
          </div>
          <div style={{ display: 'flex', gap: 16, marginBottom: 18 }}>
            <div style={{ flex: 1 }}>
              <label className={styles.modalLabel} htmlFor="model-priority">
                路由优先级
              </label>
              <input
                id="model-priority"
                type="number"
                value={formPriority}
                onChange={(e) => setFormPriority(Number(e.target.value))}
                className={styles.modalInput}
                min={1}
                max={99}
              />
            </div>
            <div style={{ flex: 1 }}>
              <label className={styles.modalLabel} htmlFor="model-ctx">
                上下文窗口
              </label>
              <input
                id="model-ctx"
                type="number"
                value={formCtx}
                onChange={(e) => setFormCtx(Number(e.target.value))}
                className={styles.modalInput}
                min={0}
              />
            </div>
            <div style={{ flex: 1 }}>
              <label className={styles.modalLabel} htmlFor="model-pricing">
                定价说明
              </label>
              <input
                id="model-pricing"
                value={formPricing}
                onChange={(e) => setFormPricing(e.target.value)}
                className={styles.modalInput}
                placeholder="如 $0.14/$0.28 per 1M tokens"
              />
            </div>
          </div>
          {editTarget && (
            <div style={{ marginBottom: 18 }}>
              {/* 状态是按钮组分区标题，非单个控件标签，用 div 避免误用 label */}
              <div className={styles.modalLabel}>状态</div>
              <div style={{ display: 'flex', gap: 8 }}>
                <button
                  type="button"
                  onClick={() => setFormIsActive(true)}
                  style={{
                    padding: '4px 14px',
                    border: formIsActive
                      ? '2px solid #16a34a'
                      : '2px solid var(--db-border)',
                    borderRadius: 999,
                    background: formIsActive
                      ? 'color-mix(in srgb, #22c55e 10%, transparent)'
                      : 'transparent',
                    color: formIsActive ? '#16a34a' : 'var(--db-muted-fg)',
                    font: '500 13px/1 sans-serif',
                    cursor: 'pointer',
                  }}
                >
                  活跃
                </button>
                <button
                  type="button"
                  onClick={() => setFormIsActive(false)}
                  style={{
                    padding: '4px 14px',
                    border: !formIsActive
                      ? '2px solid var(--db-muted-fg)'
                      : '2px solid var(--db-border)',
                    borderRadius: 999,
                    background: !formIsActive
                      ? 'color-mix(in srgb, var(--db-muted-fg) 10%, transparent)'
                      : 'transparent',
                    color: 'var(--db-muted-fg)',
                    font: '500 13px/1 sans-serif',
                    cursor: 'pointer',
                  }}
                >
                  停用
                </button>
              </div>
            </div>
          )}
        </ModalShell>
      )}
    </>
  );
};

export default ModelsPage;
