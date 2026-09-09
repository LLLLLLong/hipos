/** 技能管理 —— 技能 CRUD + 启停/导入导出 + 模板变量与示例对编辑。路由: /skills */
import { createStyles } from 'antd-style';
import React, { useCallback, useEffect, useState } from 'react';
import {
  CancelButton,
  Chip,
  CodeCell,
  confirmDelete,
  FormField,
  OutlineButton,
  PageHeader,
  Panel,
  PrimaryButton,
  SvgIcon,
  TextArea,
  TextInput,
} from '@/components';
import ModalShell from '@/components/ModalShell';
import PaginationBar from '@/components/PaginationBar';
import { useAppMessage, useAppModal } from '@/infra/useAppMessage';
import { ButtonTokens } from '@/styles/form-tokens';
import { triggerDownload } from '@/utils/format';
import type { SkillItem } from './service';
import {
  createSkill,
  deleteSkill,
  fetchSkill,
  fetchSkillExport,
  fetchSkills,
  fetchStats,
  importSkill,
  installSkill,
  updateSkill,
} from './service';

const useStyles = createStyles(({ css }) => ({
  /* filter bar */
  /* 综合搜索框（对齐 agents/workflow 页同款胶囊搜索框） */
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
    font:13px var(--db-font);color:var(--db-fg);&::placeholder{color:var(--db-muted-fg);}
  `,
  /* tab bar */
  tabBar: css`display:flex;align-items:center;gap:0;margin-bottom:20px;border-bottom:2px solid var(--db-border);`,
  tabItem: css`padding:10px 18px;font:500 13px/1 var(--db-font);color:var(--db-muted-fg);border:0;border-bottom:2px solid transparent;background:transparent;cursor:pointer;transition:color .14s,border-color .14s;margin-bottom:-2px;&:hover{border-bottom-color:color-mix(in srgb,var(--db-primary) 30%,transparent);}`,
  tabItemActive: css`color:var(--db-primary);border-bottom-color:var(--db-primary);font-weight:600;&:hover{color:var(--db-primary);border-bottom-color:var(--db-primary);}`,

  /* stats */
  stats: css`display:grid;grid-template-columns:repeat(3,1fr);gap:14px;margin-bottom:24px;@media(max-width:860px){grid-template-columns:repeat(1,1fr);}`,
  statCard: css`border:1px solid var(--db-border);border-radius:14px;background:var(--db-card);padding:16px;`,
  statLabel: css`font-size:13px;color:var(--db-muted-fg);margin-bottom:6px;`,
  statRow: css`display:flex;align-items:baseline;gap:8px;`,
  statValue: css`font-size:28px;font-weight:600;font-variant-numeric:tabular-nums;line-height:1;`,
  statSub: css`font-size:12px;color:var(--db-muted-fg);`,

  /* skills table */
  table: css`width:100%;border-collapse:collapse;@media(max-width:860px){min-width:760px;}`,
  th: css`text-align:left;font:600 12px/1 var(--db-font);color:var(--db-muted-fg);padding:12px 16px;border-bottom:1px solid var(--db-border);white-space:nowrap;`,
  td: css`padding:12px 16px;border-bottom:1px solid color-mix(in srgb,var(--db-border) 60%,transparent);font-size:13px;`,
  tr: css`transition:background .12s;&:hover{background:color-mix(in srgb,var(--db-accent) 8%,transparent);}`,
  dim: css`color:var(--db-muted-fg);`,
  act: css`display:inline-flex;align-items:center;gap:2px;flex-wrap:wrap;`,
  actBtn: css`border:0;background:transparent;color:var(--db-primary);font:500 13px/1 var(--db-font);cursor:pointer;padding:4px 6px;border-radius:6px;transition:background .12s;&:hover{background:var(--db-muted);}`,
  actBtnDim: css`border:0;background:transparent;color:var(--db-muted-fg);font:500 13px/1 var(--db-font);cursor:pointer;padding:4px 6px;border-radius:6px;transition:background .12s,color .12s;&:hover{background:var(--db-muted);color:var(--db-fg);}`,
  actBtnDel: css`border:0;background:transparent;color:#ef4444;font:500 13px/1 var(--db-font);cursor:pointer;padding:4px 6px;border-radius:6px;transition:background .12s;&:hover{background:color-mix(in srgb,#ef4444 10%,transparent);}`,

  /* modal */
  typeCards: css`display:grid;grid-template-columns:repeat(3,1fr);gap:12px;`,
  typeCard: css`position:relative;display:flex;align-items:center;gap:12px;padding:12px 14px;border:1px solid var(--db-border);border-radius:12px;cursor:pointer;background:var(--db-bg);text-align:left;transition:border-color .16s,background .16s,box-shadow .16s;&:hover{border-color:color-mix(in srgb,var(--db-primary) 40%,var(--db-border));}`,
  typeCardSelected: css`border-color:var(--db-primary);background:color-mix(in srgb,var(--db-primary) 6%,transparent);box-shadow:0 1px 8px color-mix(in srgb,var(--db-primary) 14%,transparent);`,
  typeCardIcon: css`width:38px;height:38px;border-radius:10px;background:var(--db-muted);color:var(--db-muted-fg);display:grid;place-items:center;flex-shrink:0;transition:background .16s,color .16s;`,
  typeCardIconActive: css`background:color-mix(in srgb,var(--db-primary) 14%,transparent);color:var(--db-primary);`,
  typeCardText: css`display:flex;flex-direction:column;gap:2px;min-width:0;flex:1;`,
  typeCardName: css`font-size:13px;font-weight:600;line-height:1.2;`,
  typeCardDesc: css`font-size:11px;color:var(--db-muted-fg);line-height:1.2;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;`,
  typeCardCheck: css`position:absolute;top:8px;right:8px;width:16px;height:16px;border-radius:50%;background:var(--db-primary);color:var(--db-primary-fg);display:grid;place-items:center;`,
  varRow: css`display:flex;align-items:center;gap:8px;margin-bottom:8px;`,
  varInput: css`width:120px;height:34px;border:1px solid var(--db-border);border-radius:8px;padding:0 10px;font:13px var(--db-font);color:var(--db-fg);background:var(--db-bg);outline:none;box-sizing:border-box;&:focus{border-color:var(--db-ring);box-shadow:0 0 0 3px color-mix(in srgb,var(--db-ring) 18%,transparent);}@media(max-width:860px){flex:1;min-width:0;width:auto;}`,
  varSelect: css`width:100px;height:34px;border:1px solid var(--db-border);border-radius:8px;padding:0 8px;font:13px var(--db-font);color:var(--db-fg);background:var(--db-bg);outline:none;box-sizing:border-box;appearance:auto;@media(max-width:860px){flex:1;min-width:0;width:auto;}`,
  varToggle: css`width:36px;height:20px;border-radius:999px;background:var(--db-border);position:relative;cursor:pointer;transition:background .16s;flex-shrink:0;&.on{background:var(--db-primary);}&::after{content:'';position:absolute;top:2px;left:2px;width:16px;height:16px;border-radius:50%;background:var(--db-primary-fg);transition:transform .16s;}&.on::after{transform:translateX(16px);}`,
  varDelete: css`width:24px;height:24px;border:0;border-radius:6px;background:transparent;color:var(--db-muted-fg);display:grid;place-items:center;cursor:pointer;flex-shrink:0;&:hover{background:color-mix(in srgb,#ef4444 12%,transparent);color:#ef4444;}`,
  ghostBtn: css`display:inline-flex;align-items:center;gap:6px;height:34px;padding:0 12px;border:1px dashed var(--db-border);border-radius:8px;background:transparent;color:var(--db-muted-fg);font:13px var(--db-font);cursor:pointer;transition:background .14s,color .14s;margin-top:8px;&:hover{background:var(--db-muted);color:var(--db-fg);}`,
}));

const PAGE_SIZE = 10;

const SkillsPage: React.FC = () => {
  const { styles } = useStyles();
  const idBase = React.useId();
  const messageApi = useAppMessage();
  const modal = useAppModal();
  /** 当页技能（服务端分页后仅当前页条目，非全量） */
  const [skills, setSkills] = useState<SkillItem[]>([]);
  const [loading, setLoading] = useState(false);
  /** 列表加载态（与 KPI 的 loading 分离）：搜索击键只闪列表、不惊动统计卡 */
  const [listLoading, setListLoading] = useState(false);
  const [search, setSearch] = useState('');
  const [stats, setStats] = useState({
    installed: 0,
    total: 0,
    official: 0,
    community: 0,
    today_executions: 0,
  });
  const [modalOpen, setModalOpen] = useState(false);
  const [isEditing, setIsEditing] = useState(false);
  const [readOnly, setReadOnly] = useState(false);
  const [editOrigName, setEditOrigName] = useState('');
  const [skillName, setSkillName] = useState('');
  const [skillDesc, setSkillDesc] = useState('');
  const [whenToUse, setWhenToUse] = useState('');
  const [skillType, setSkillType] = useState('system');
  const [promptContent, setPromptContent] = useState('');
  const [variables, setVariables] = useState<
    Array<{ name: string; type: string; enabled: boolean }>
  >([]);
  const [fewShots, setFewShots] = useState<
    Array<{ user: string; assistant: string }>
  >([]);
  const [activeFilter, setActiveFilter] = useState('all');
  const [showInstall, setShowInstall] = useState(false);
  const [installSkillName, setInstallSkillName] = useState('');
  const [uploading, setUploading] = useState(false);
  /** 服务端分页态：page 为请求页码，totalItems/totalPages 由后端 total/total_pages 回填 */
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [totalItems, setTotalItems] = useState(0);

  // ── 技能详情与编辑回填 ──
  /** 查看技能详情：只读模式回填表单；few_shots 兼容 user/input、assistant/output 旧键名 */
  const handleViewSkill = async (name: string) => {
    try {
      const detail = await fetchSkill(name);
      setEditOrigName(name); // editOrigName 存的是目录名（技能 ID），更新时用作定位 key
      setSkillName(detail.name || name);
      setSkillDesc(detail.description || '');
      setWhenToUse(detail.when_to_use || '');
      setSkillType(detail.type || 'system');
      setPromptContent(detail.system || '');
      setVariables(
        (detail.variables || []).map((v: any) => ({
          name: typeof v === 'string' ? v : v.name || '',
          type: v.type || 'string',
          enabled: true,
        })),
      );
      setFewShots(
        (detail.few_shots || []).map((s: any) => ({
          user: s.user || s.input || '',
          assistant: s.assistant || s.output || '',
        })),
      );
      setReadOnly(true);
      setModalOpen(true);
    } catch {
      messageApi.error('加载技能详情失败');
    }
  };

  // ── 启停 / 删除 ──
  const handleToggleInstall = async (
    name: string,
    installed: boolean,
    e: React.MouseEvent,
  ) => {
    e.stopPropagation();
    try {
      await installSkill(name);
      messageApi.success(installed ? '已停用' : '已启动');
      refreshAll();
    } catch {
      messageApi.error('操作失败');
    }
  };
  const handleDeleteSkill = (name: string, e: React.MouseEvent) => {
    e.stopPropagation();
    confirmDelete(
      modal,
      {
        noun: `技能「${name}」`,
        onOk: async () => {
          await deleteSkill(name);
          refreshAll();
        },
      },
      messageApi,
    );
  };
  /** 导出单技能为 SKILL.md：调 export API 后用返回文本触发浏览器下载（可再导入回流） */
  const handleExportSkill = async (id: string) => {
    try {
      const { filename, content } = await fetchSkillExport(id);
      triggerDownload(
        new Blob([content], { type: 'text/markdown;charset=utf-8' }),
        filename,
      );
    } catch {
      messageApi.error('导出失败');
    }
  };
  /** 编辑技能：与查看共用详情加载，仅切换为可编辑模式 */
  const handleEditSkill = async (name: string, e: React.MouseEvent) => {
    e.stopPropagation();
    try {
      const detail = await fetchSkill(name);
      setIsEditing(true);
      setEditOrigName(name); // editOrigName 存的是目录名（技能 ID），更新时用作定位 key
      setSkillName(detail.name || name);
      setSkillDesc(detail.description || '');
      setWhenToUse(detail.when_to_use || '');
      setSkillType(detail.type || 'system');
      setPromptContent(detail.system || '');
      setVariables(
        (detail.variables || []).map((v: any) => ({
          name: typeof v === 'string' ? v : v.name || '',
          type: v.type || 'string',
          enabled: true,
        })),
      );
      setFewShots(
        (detail.few_shots || []).map((s: any) => ({
          user: s.user || s.input || '',
          assistant: s.assistant || s.output || '',
        })),
      );
      setReadOnly(false);
      setModalOpen(true);
    } catch {
      messageApi.error('加载技能详情失败');
    }
  };

  // ── 模板变量与示例对编辑 ──
  const addVar = () =>
    setVariables([...variables, { name: '', type: 'string', enabled: true }]);
  const removeVar = (i: number) =>
    setVariables(variables.filter((_, idx) => idx !== i));
  const updateVar = (i: number, f: string, v: string | boolean) =>
    setVariables(
      variables.map((vr, idx) => (idx === i ? { ...vr, [f]: v } : vr)),
    );
  const addShot = () => setFewShots([...fewShots, { user: '', assistant: '' }]);
  const removeShot = (i: number) =>
    setFewShots(fewShots.filter((_, idx) => idx !== i));
  const updateShot = (i: number, f: 'user' | 'assistant', v: string) =>
    setFewShots(fewShots.map((s, idx) => (idx === i ? { ...s, [f]: v } : s)));

  // ── 数据加载 ──
  /** 拉取当页技能：依赖搜索词 + tab 启停过滤 + 页码，击键/切 tab/翻页只重拉列表，不惊动 KPI 统计 */
  const loadList = useCallback(async () => {
    setListLoading(true);
    try {
      const q = search.trim();
      const params: {
        q?: string;
        installed?: boolean;
        page: number;
        page_size: number;
      } = {
        page,
        page_size: PAGE_SIZE,
      };
      if (q) params.q = q;
      if (activeFilter !== 'all')
        params.installed = activeFilter === 'installed';
      const result = await fetchSkills(params);
      setSkills(result.skills || []);
      setTotalItems(result.total ?? 0);
      setTotalPages(result.total_pages ?? 1);
    } catch {
      messageApi.error('技能列表加载失败');
    }
    setListLoading(false);
  }, [search, activeFilter, page]);

  /** 拉取 KPI 统计：与搜索词无关，仅挂载与增删/启停/导入后刷新 */
  const loadStats = useCallback(async () => {
    setLoading(true);
    try {
      const stats = await fetchStats();
      setStats(stats);
    } catch {
      messageApi.error('加载统计失败');
    }
    setLoading(false);
  }, []);

  // 挂载两路并行；search 变化时 loadList 因依赖重跑、loadStats 不重跑
  useEffect(() => {
    loadList();
  }, [loadList]);

  useEffect(() => {
    loadStats();
  }, [loadStats]);

  /** 增删/启停/保存/导入成功后刷新：原地重拉当前页（搜索词/tab/页码不变） + KPI 统计。
      与 agents 页 refreshAll 同语义，行级启停/删除不跳回第一页 */
  const refreshAll = useCallback(() => {
    loadStats();
    loadList();
  }, [loadList, loadStats]);

  // ── 创建 / 更新保存 ──
  /** 创建/更新共用：先过滤空变量与空示例对，再按 isEditing 分流提交 */
  const handleSave = async () => {
    if (!skillName.trim()) {
      messageApi.warning('请填写技能名称');
      return;
    }
    if (!promptContent.trim()) {
      messageApi.warning('请填写指令内容');
      return;
    }
    const vars = variables
      .filter((v) => v.name)
      .map((v) => ({ name: v.name, type: v.type, enabled: v.enabled }));
    const shots = fewShots
      .filter((s) => s.user.trim())
      .map((s) => ({ user: s.user.trim(), assistant: s.assistant }));
    try {
      if (isEditing) {
        await updateSkill(editOrigName, {
          name: skillName,
          description: skillDesc,
          when_to_use: whenToUse,
          type: skillType,
          system_prompt: promptContent,
          variables: vars,
          few_shots: shots,
        });
        messageApi.success('技能已更新');
      } else {
        await createSkill({
          name: skillName,
          description: skillDesc,
          when_to_use: whenToUse,
          type: skillType,
          system_prompt: promptContent,
          variables: vars,
          few_shots: shots,
        });
        messageApi.success('技能创建成功');
      }
      setModalOpen(false);
      setIsEditing(false);
      setSkillName('');
      setSkillDesc('');
      setWhenToUse('');
      setPromptContent('');
      refreshAll();
    } catch {
      messageApi.error(isEditing ? '更新失败' : '创建失败');
    }
  };

  /** 列表空态文案：listLoading 优先，其次搜索命中提示，兜底按当前 tab 给语境（不误导去「创建」） */
  const listEmptyText = listLoading
    ? '加载中...'
    : search.trim()
      ? `未找到匹配「${search.trim()}」的技能`
      : activeFilter === 'installed'
        ? '暂无可用的已启动技能'
        : activeFilter === 'stopped'
          ? '暂无已关闭技能'
          : '暂无技能，点击右上角创建';

  return (
    <>
      <PageHeader
        title="技能管理"
        desc="发现、安装和管理 AI 技能"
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
                placeholder="搜索名称/编号/描述/类型/作者..."
                value={search}
                onChange={(e) => {
                  setSearch(e.target.value);
                  setPage(1); // 搜索条件变化回到第一页，避免停留在旧页码
                }}
              />
            </div>
            <OutlineButton onClick={() => setShowInstall(true)}>
              <SvgIcon width={15} height={15} strokeWidth={1.8}>
                <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                <polyline points="7 10 12 15 17 10" />
                <line x1="12" y1="15" x2="12" y2="3" />
              </SvgIcon>
              安装技能
            </OutlineButton>
            <OutlineButton
              onClick={async () => {
                // 导出全量：skills state 服务端分页后仅当页，须无参拉全量再 dump
                try {
                  const r = await fetchSkills();
                  const blob = new Blob([JSON.stringify(r.skills, null, 2)], {
                    type: 'application/json',
                  });
                  triggerDownload(blob, 'skills-export.json');
                } catch {
                  messageApi.error('导出失败');
                }
              }}
            >
              {
                <SvgIcon width={15} height={15} strokeWidth={1.8}>
                  <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                  <polyline points="7 10 12 15 17 10" />
                  <line x1="12" y1="15" x2="12" y2="3" />
                </SvgIcon>
              }
              导出全部
            </OutlineButton>
            <PrimaryButton
              onClick={() => {
                setIsEditing(false);
                setReadOnly(false); // 复位前次「查看」残留的只读态，否则新建弹窗误显「查看技能」
                setEditOrigName('');
                setSkillName('');
                setSkillDesc('');
                setWhenToUse('');
                setPromptContent('');
                setVariables([]);
                setFewShots([]);
                setModalOpen(true);
              }}
            >
              <SvgIcon width={15} height={15} strokeWidth={1.8}>
                <line x1="12" y1="5" x2="12" y2="19" />
                <line x1="5" y1="12" x2="19" y2="12" />
              </SvgIcon>
              创建技能
            </PrimaryButton>
          </>
        }
      />

      {/* ── 筛选 Tab ── */}
      <div className={styles.tabBar}>
        {[
          { key: 'all', label: '全部' },
          { key: 'installed', label: '已启动' },
          { key: 'stopped', label: '已关闭' },
        ].map((t) => (
          <button
            key={t.key}
            type="button"
            className={`${styles.tabItem}${activeFilter === t.key ? ` ${styles.tabItemActive}` : ''}`}
            onClick={() => {
              setActiveFilter(t.key);
              setPage(1);
            }}
          >
            {t.label}
          </button>
        ))}
      </div>

      {/* ── 统计区 ── */}
      <div className={styles.stats}>
        <div className={styles.statCard}>
          <div className={styles.statLabel}>已启动技能</div>
          <div className={styles.statRow}>
            <span className={styles.statValue}>
              {loading ? '—' : stats.installed}
            </span>
            <span className={styles.statSub}>共 {stats.total || 0} 个</span>
          </div>
        </div>
        <div className={styles.statCard}>
          <div className={styles.statLabel}>可用技能</div>
          <div className={styles.statRow}>
            <span className={styles.statValue}>
              {loading ? '—' : stats.total}
            </span>
            <span className={styles.statSub}>安装技能</span>
          </div>
        </div>
        <div className={styles.statCard}>
          <div className={styles.statLabel}>技能执行</div>
          <div className={styles.statRow}>
            <span className={styles.statValue}>
              {loading ? '—' : stats.today_executions}
            </span>
            <span className={styles.statSub}>
              今日 {stats.today_executions || 0} 次
            </span>
          </div>
        </div>
      </div>

      {/* ── 技能列表 ── */}
      <Panel title="技能列表" sub={`· ${totalItems} 个`}>
        <table className={styles.table}>
          <thead>
            <tr>
              <th className={styles.th}>编号</th>
              <th className={styles.th}>名称</th>
              <th className={styles.th}>类型</th>
              <th className={styles.th}>描述</th>
              <th className={styles.th}>状态</th>
              <th className={styles.th} style={{ whiteSpace: 'nowrap' }}>
                操作
              </th>
            </tr>
          </thead>
          <tbody>
            {skills.length === 0 ? (
              <tr>
                <td
                  colSpan={6}
                  style={{
                    padding: 28,
                    textAlign: 'center',
                    color: 'var(--db-muted-fg)',
                    fontSize: 13,
                  }}
                >
                  {listEmptyText}
                </td>
              </tr>
            ) : (
              skills.map((s: SkillItem) => (
                <tr key={s.id} className={styles.tr}>
                  <td className={styles.td}>
                    <CodeCell value={s.code} />
                  </td>
                  <td className={styles.td}>
                    <div style={{ fontWeight: 500 }}>{s.name}</div>
                    <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                      v{s.version}
                    </div>
                  </td>
                  <td className={`${styles.td} ${styles.dim}`}>
                    {s.type || 'system'}
                  </td>
                  <td className={`${styles.td} ${styles.dim}`}>
                    <div
                      style={{
                        display: 'flex',
                        flexDirection: 'column',
                        gap: 2,
                      }}
                    >
                      <div
                        style={{
                          maxWidth: 200,
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                          whiteSpace: 'nowrap',
                        }}
                      >
                        {s.description || '—'}
                      </div>
                      {s.when_to_use ? (
                        <div
                          style={{
                            maxWidth: 200,
                            overflow: 'hidden',
                            textOverflow: 'ellipsis',
                            whiteSpace: 'nowrap',
                            fontSize: 11,
                          }}
                        >
                          适用场景：{s.when_to_use}
                        </div>
                      ) : null}
                    </div>
                  </td>
                  <td className={styles.td}>
                    <Chip tone={s.installed ? 'ok' : 'off'}>
                      {s.installed ? '已启动' : '未启动'}
                    </Chip>
                  </td>
                  <td className={styles.td} style={{ whiteSpace: 'nowrap' }}>
                    <div className={styles.act}>
                      <button
                        type="button"
                        className={styles.actBtn}
                        onClick={() => handleViewSkill(s.id)}
                      >
                        查看
                      </button>
                      <button
                        type="button"
                        className={styles.actBtnDim}
                        onClick={(e) => handleEditSkill(s.id, e)}
                      >
                        编辑
                      </button>
                      <button
                        type="button"
                        className={styles.actBtnDim}
                        onClick={async () => {
                          try {
                            const detail = await fetchSkill(s.id);
                            await navigator.clipboard.writeText(
                              detail.system || '',
                            );
                            messageApi.success('已复制');
                          } catch {
                            messageApi.error('复制失败');
                          }
                        }}
                      >
                        复制
                      </button>
                      <button
                        type="button"
                        className={styles.actBtnDim}
                        onClick={() => handleExportSkill(s.id)}
                      >
                        导出
                      </button>
                      <button
                        type="button"
                        className={styles.actBtnDim}
                        onClick={(e) =>
                          handleToggleInstall(s.id, s.installed, e)
                        }
                      >
                        {s.installed ? '关闭' : '启动'}
                      </button>
                      <button
                        type="button"
                        className={styles.actBtnDel}
                        onClick={(e) => handleDeleteSkill(s.id, e)}
                      >
                        删除
                      </button>
                    </div>
                  </td>
                </tr>
              ))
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

      {/* ── 技能编辑弹窗 ── */}
      {modalOpen && (
        <ModalShell
          open
          onClose={() => setModalOpen(false)}
          title={readOnly ? '查看技能' : isEditing ? '编辑技能' : '新建技能'}
          width="min(680px,calc(100vw - 32px))"
          maxHeight="92vh"
          bodyStyle={{
            display: 'flex',
            flexDirection: 'column',
            gap: 22,
            padding: '30px 38px 34px',
          }}
          footer={
            readOnly ? (
              <CancelButton onClick={() => setModalOpen(false)}>
                关闭
              </CancelButton>
            ) : (
              <>
                <CancelButton onClick={() => setModalOpen(false)}>
                  取消
                </CancelButton>
                <PrimaryButton onClick={handleSave}>
                  {isEditing ? '保存' : '创建'}
                </PrimaryButton>
              </>
            )
          }
        >
          <FormField label="技能名称" required>
            <TextInput
              placeholder="例如：自定义翻译技能"
              required
              value={skillName}
              onChange={(e) => setSkillName(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !readOnly) handleSave();
              }}
              disabled={readOnly}
              style={
                readOnly
                  ? {
                      color: 'var(--db-muted-fg)',
                      background: 'var(--db-muted)',
                    }
                  : undefined
              }
            />
          </FormField>
          <FormField label="描述">
            <TextArea
              rows={3}
              placeholder="简要描述技能功能..."
              value={skillDesc}
              onChange={(e) => setSkillDesc(e.target.value)}
              disabled={readOnly}
              style={
                readOnly
                  ? {
                      color: 'var(--db-muted-fg)',
                      background: 'var(--db-muted)',
                    }
                  : undefined
              }
            />
          </FormField>
          <FormField label="适用场景">
            <TextArea
              rows={2}
              placeholder="何时适用该技能，进入系统提示供模型自决..."
              value={whenToUse}
              onChange={(e) => setWhenToUse(e.target.value)}
              disabled={readOnly}
              style={
                readOnly
                  ? {
                      color: 'var(--db-muted-fg)',
                      background: 'var(--db-muted)',
                    }
                  : undefined
              }
            />
          </FormField>
          <FormField label="技能类型">
            <div
              className={styles.typeCards}
              style={
                readOnly ? { pointerEvents: 'none', opacity: 0.6 } : undefined
              }
            >
              {[
                {
                  k: 'system',
                  n: '系统提示',
                  d: '系统级提示词模板',
                  icon: (
                    <>
                      <path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z" />
                      <path d="M14 2v4a2 2 0 0 0 2 2h4" />
                    </>
                  ),
                },
                {
                  k: 'fewshot',
                  n: '示例对',
                  d: '少样本输入输出对',
                  icon: (
                    <>
                      <path d="M12 3 4 7v10l8 4 8-4V7l-8-4Z" />
                      <path d="M12 3v18" />
                      <path d="M4 7l8 4 8-4" />
                    </>
                  ),
                },
                {
                  k: 'tool',
                  n: '工具指令',
                  d: '可调用外部工具',
                  icon: (
                    <path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z" />
                  ),
                },
              ].map((t) => {
                const sel = skillType === t.k;
                return (
                  <div
                    key={t.k}
                    className={`${styles.typeCard}${sel ? ` ${styles.typeCardSelected}` : ''}`}
                    onClick={() => setSkillType(t.k)}
                  >
                    <div
                      className={`${styles.typeCardIcon}${sel ? ` ${styles.typeCardIconActive}` : ''}`}
                    >
                      <SvgIcon width={20} height={20} strokeWidth={1.7}>
                        {t.icon}
                      </SvgIcon>
                    </div>
                    <div className={styles.typeCardText}>
                      <div className={styles.typeCardName}>{t.n}</div>
                      <div className={styles.typeCardDesc}>{t.d}</div>
                    </div>
                    {sel && (
                      <span className={styles.typeCardCheck}>
                        <svg
                          width="10"
                          height="10"
                          viewBox="0 0 24 24"
                          fill="none"
                          stroke="currentColor"
                          strokeWidth="3"
                          strokeLinecap="round"
                          strokeLinejoin="round"
                        >
                          <path d="M20 6 9 17l-5-5" />
                        </svg>
                      </span>
                    )}
                  </div>
                );
              })}
            </div>
          </FormField>
          <FormField label="Prompt 内容" required>
            <TextArea
              mono
              rows={6}
              placeholder="输入 Prompt 模板内容..."
              value={promptContent}
              onChange={(e) => setPromptContent(e.target.value)}
              disabled={readOnly}
              style={
                readOnly
                  ? {
                      color: 'var(--db-muted-fg)',
                      background: 'var(--db-muted)',
                    }
                  : undefined
              }
            />
          </FormField>
          <FormField label="变量">
            {variables.map((v, i) => {
              // 变量项可编辑无稳定 id，用位置 key 保输入不失焦
              const rowKey = `var-${i}`;
              return (
                <div key={rowKey} className={styles.varRow}>
                  <input
                    className={styles.varInput}
                    value={v.name}
                    onChange={(e) => updateVar(i, 'name', e.target.value)}
                  />
                  <select
                    className={styles.varSelect}
                    value={v.type}
                    onChange={(e) => updateVar(i, 'type', e.target.value)}
                  >
                    <option>string</option>
                  </select>
                  <div
                    className={`${styles.varToggle}${v.enabled ? ' on' : ''}`}
                    onClick={() => updateVar(i, 'enabled', !v.enabled)}
                  />
                  <button
                    type="button"
                    className={styles.varDelete}
                    onClick={() => removeVar(i)}
                  >
                    <SvgIcon width={14} height={14} strokeWidth={2}>
                      <path d="M18 6 6 18" />
                      <path d="m6 6 12 12" />
                    </SvgIcon>
                  </button>
                </div>
              );
            })}
            <button type="button" className={styles.ghostBtn} onClick={addVar}>
              <SvgIcon width={14} height={14} strokeWidth={2}>
                <path d="M12 5v14" />
                <path d="M5 12h14" />
              </SvgIcon>
              添加变量
            </button>
          </FormField>
          <FormField label="示例对">
            {fewShots.map((s, i) => {
              // 示例对项可编辑无稳定 id，用位置 key 保输入不失焦
              const rowKey = `shot-${i}`;
              return (
                <div
                  key={rowKey}
                  style={{
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 6,
                    padding: 8,
                    border: '1px solid var(--db-border)',
                    borderRadius: 8,
                    marginBottom: 8,
                  }}
                >
                  <div
                    style={{
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'center',
                    }}
                  >
                    <span
                      style={{
                        fontSize: 11,
                        fontWeight: 600,
                        color: 'var(--db-muted-fg)',
                      }}
                    >
                      示例 {i + 1}
                    </span>
                    <button
                      type="button"
                      onClick={() => removeShot(i)}
                      style={{
                        width: 24,
                        height: 24,
                        display: 'grid',
                        placeItems: 'center',
                        border: 0,
                        borderRadius: 6,
                        background: 'transparent',
                        color: '#ef4444',
                        cursor: 'pointer',
                      }}
                      title="删除示例"
                    >
                      <SvgIcon width={12} height={12} strokeWidth={2}>
                        <line x1="18" y1="6" x2="6" y2="18" />
                        <line x1="6" y1="6" x2="18" y2="18" />
                      </SvgIcon>
                    </button>
                  </div>
                  <label
                    htmlFor={`${idBase}-shot-user-${i}`}
                    style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}
                  >
                    用户输入
                  </label>
                  <textarea
                    id={`${idBase}-shot-user-${i}`}
                    value={s.user}
                    onChange={(e) => updateShot(i, 'user', e.target.value)}
                    rows={2}
                    disabled={readOnly}
                    style={{
                      width: '100%',
                      border: '1px solid var(--db-border)',
                      borderRadius: 8,
                      padding: '8px 10px',
                      fontSize: 13,
                      fontFamily: 'inherit',
                      boxSizing: 'border-box',
                      resize: 'vertical',
                    }}
                  />
                  <label
                    htmlFor={`${idBase}-shot-assistant-${i}`}
                    style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}
                  >
                    助手回复
                  </label>
                  <textarea
                    id={`${idBase}-shot-assistant-${i}`}
                    value={s.assistant}
                    onChange={(e) => updateShot(i, 'assistant', e.target.value)}
                    rows={3}
                    disabled={readOnly}
                    style={{
                      width: '100%',
                      border: '1px solid var(--db-border)',
                      borderRadius: 8,
                      padding: '8px 10px',
                      fontSize: 13,
                      fontFamily: 'inherit',
                      boxSizing: 'border-box',
                      resize: 'vertical',
                    }}
                  />
                </div>
              );
            })}
            <button type="button" className={styles.ghostBtn} onClick={addShot}>
              <SvgIcon width={14} height={14} strokeWidth={2}>
                <path d="M12 5v14" />
                <path d="M5 12h14" />
              </SvgIcon>
              添加示例
            </button>
          </FormField>
        </ModalShell>
      )}
      {/* 安装技能弹窗 */}
      {showInstall && (
        <ModalShell
          open
          onClose={() => {
            setShowInstall(false);
            setInstallSkillName('');
          }}
          title="安装技能"
          width="min(520px,calc(100vw - 32px))"
          footer={
            <CancelButton
              onClick={() => {
                setShowInstall(false);
                setInstallSkillName('');
                setUploading(false);
              }}
            >
              取消
            </CancelButton>
          }
        >
          <p
            style={{
              margin: '0 0 16px',
              fontSize: 13,
              color: 'var(--db-muted-fg)',
              lineHeight: 1.6,
            }}
          >
            上传一个 SKILL.md 或 YAML 文件，文件需包含 name、description、system
            等字段。
          </p>
          <div
            style={{
              border: '2px dashed var(--db-border)',
              borderRadius: 12,
              padding: '32px 20px',
              textAlign: 'center',
              cursor: 'pointer',
              transition: 'border-color .14s',
              background: installSkillName
                ? 'color-mix(in srgb, var(--db-primary) 4%, transparent)'
                : undefined,
              borderColor: installSkillName ? 'var(--db-primary)' : undefined,
            }}
            onClick={() => document.getElementById('skill-file-input')?.click()}
            onDragOver={(e) => {
              e.preventDefault();
              e.currentTarget.style.borderColor = 'var(--db-primary)';
            }}
            onDragLeave={(e) => {
              e.currentTarget.style.borderColor = 'var(--db-border)';
            }}
            onDrop={async (e) => {
              e.preventDefault();
              e.currentTarget.style.borderColor = 'var(--db-border)';
              const file = e.dataTransfer.files[0];
              if (!file) return;
              setInstallSkillName(file.name);
              setUploading(true);
              try {
                await importSkill(file);
                messageApi.success(
                  `技能「${file.name.replace(/\.(md|ya?ml)$/, '')}」已安装`,
                );
                setShowInstall(false);
                setInstallSkillName('');
                refreshAll();
              } catch {
                messageApi.error('导入失败，请检查文件格式');
              }
              setUploading(false);
            }}
          >
            <input
              id="skill-file-input"
              type="file"
              accept=".md,.yaml,.yml"
              style={{ display: 'none' }}
              onChange={async (e) => {
                const file = e.target.files?.[0];
                if (!file) return;
                setInstallSkillName(file.name);
                setUploading(true);
                try {
                  const fd = new FormData();
                  fd.append('file', file);
                  const response = await fetch('/api/v1/skills/import', {
                    method: 'POST',
                    body: fd,
                  });
                  if (!response.ok) throw new Error();
                  messageApi.success(
                    `技能「${file.name.replace(/\.(md|ya?ml)$/, '')}」已安装`,
                  );
                  setShowInstall(false);
                  setInstallSkillName('');
                  refreshAll();
                } catch {
                  messageApi.error('导入失败，请检查文件格式');
                }
                setUploading(false);
              }}
            />
            {uploading ? (
              <div style={{ fontSize: 13, color: 'var(--db-muted-fg)' }}>
                安装中...
              </div>
            ) : (
              <>
                <div style={{ fontSize: 36, marginBottom: 8 }}>📄</div>
                <div
                  style={{
                    fontSize: 13,
                    fontWeight: 500,
                    color: 'var(--db-fg)',
                    marginBottom: 4,
                  }}
                >
                  点击选择文件或拖拽到此处
                </div>
                <div style={{ fontSize: 12, color: 'var(--db-muted-fg)' }}>
                  支持 .md / .yaml / .yml
                </div>
              </>
            )}
          </div>
          {installSkillName && !uploading && (
            <div
              style={{
                marginTop: 12,
                padding: '8px 12px',
                borderRadius: 8,
                background: 'var(--db-muted)',
                fontSize: 13,
                color: 'var(--db-fg)',
                display: 'flex',
                alignItems: 'center',
                gap: 8,
              }}
            >
              📎 {installSkillName}
            </div>
          )}
        </ModalShell>
      )}
    </>
  );
};

export default SkillsPage;
