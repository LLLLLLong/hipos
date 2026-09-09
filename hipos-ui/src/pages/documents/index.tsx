/** 知识库 —— 文档 CRUD/分块预览 + 检索测试 + 5 步上传向导（切块预览/索引轮询/验证检索）。路由: /documents */

import { createStyles } from 'antd-style';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Chip,
  type ChipTone,
  CodeCell,
  confirmDelete,
  EmptyRow,
  LoadingRow,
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
  ButtonTokens,
  FONT_FAMILY,
  PAGEC,
  TableTokens,
} from '@/styles/form-tokens';
import type {
  AccessPrincipal,
  ChunkItem,
  ChunkPreviewResponse,
  CollectionItem,
  DocumentItem,
  DocumentStats,
  RagSearchResult,
} from './service';
import {
  createCollection,
  deleteDoc,
  downloadDoc,
  fetchAccessPrincipals,
  fetchCollectionAccess,
  fetchCollections,
  fetchDocChunks,
  fetchDocDetail,
  fetchDocStats,
  fetchDocs,
  previewChunks,
  reindexDoc,
  searchRag,
  updateCollectionAccess,
  updateDoc,
} from './service';

/** 向导步骤5的预设测试问题（与知识库业务相关的通用问题）。 */
const WIZARD_TEST_QUESTIONS = [
  '如何配置模型网关？',
  '如何上传文档到知识库？',
  '系统支持哪些文件格式？',
  '如何接入 DeepSeek 模型？',
];

/** 向导步骤3的切块参数类型预设：size/overlap。 */
const CHUNK_PRESETS = [
  { label: '客服FAQ', size: 400, overlap: 80 },
  { label: '技术文档', size: 512, overlap: 64 },
  { label: '代码', size: 300, overlap: 50 },
  { label: '长文', size: 800, overlap: 100 },
];

/** 可用 FileReader 直接读取文本预览的扩展名（其余按二进制提示不支持）。 */
const TEXT_PREVIEW_EXTENSIONS = [
  '.txt',
  '.md',
  '.html',
  '.htm',
  '.json',
  '.csv',
];

const C = PAGEC;
const ALLOWED_EXTENSIONS = [
  '.txt',
  '.md',
  '.html',
  '.htm',
  '.pdf',
  '.docx',
  '.json',
  '.csv',
];
const MAX_FILE_SIZE = 10 * 1024 * 1024;
const WIZARD_STEPS = ['选集合', '上传文档', '切块配置', '索引', '验证'];

/** 文档状态 → Chip tone 与展示文案（表格行内）。 */
const DOC_STATUS_META: Record<string, { tone: ChipTone; label: string }> = {
  indexed: { tone: 'ok', label: '已索引' },
  processing: { tone: 'run', label: '处理中' },
  error: { tone: 'err', label: '失败' },
};
const DOC_STATUS_FALLBACK = { tone: 'wait', label: '排队中' };

type UploadResult = { status: 'success' | 'error' | 'aborted'; id?: string };

/** 向导步骤5中单个文档的索引结果。 */
type WizardDocResult = {
  id: string;
  name: string;
  ok: boolean;
  timedOut?: boolean;
};

/** 向导步骤5中单个预设问题的测试结果。 */
type WizardTestResult = {
  query: string;
  results: RagSearchResult[];
  loading: boolean;
  error: boolean;
};

/** 通用进度条：按百分比填充的渐变条 */
const ProgressBar = ({ pct }: { pct: number }) => (
  <div
    style={{
      width: '100%',
      height: 8,
      borderRadius: 4,
      background: 'var(--db-muted)',
      overflow: 'hidden',
    }}
  >
    <div
      style={{
        height: '100%',
        borderRadius: 4,
        background:
          'linear-gradient(90deg, var(--db-primary), var(--db-chart1))',
        width: `${pct}%`,
        transition: 'width .2s ease-out',
      }}
    />
  </div>
);

/** 上传云朵图标（顶部直传区与向导步骤2共用）。 */
const UploadCloudIcon = ({ size = 26 }: { size?: number }) => (
  <SvgIcon width={size} height={size} strokeWidth={1.7}>
    <path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z" />
    <line x1="12" y1="11" x2="12" y2="17" />
    <polyline points="9 14 12 11 15 14" />
  </SvgIcon>
);

/** 集合授权勾选面板：候选主体（API Key / Agent SA）列表，新建与存量管理共用。 */
const AccessGrantPanel = ({
  principals,
  loading,
  granted,
  onToggle,
}: {
  principals: AccessPrincipal[];
  loading: boolean;
  granted: Set<string>;
  onToggle: (kind: AccessPrincipal['kind'], id: string) => void;
}) => {
  if (loading && principals.length === 0) {
    return (
      <div
        style={{
          fontSize: 12,
          color: 'var(--db-muted-fg)',
          padding: '8px 2px',
        }}
      >
        加载可授权主体...
      </div>
    );
  }
  if (principals.length === 0) {
    return (
      <div
        style={{
          fontSize: 12,
          color: 'var(--db-muted-fg)',
          padding: '8px 2px',
        }}
      >
        暂无 API Key / Agent SA，可到凭证页创建后再授权。
      </div>
    );
  }
  return (
    <div
      style={{
        display: 'flex',
        flexDirection: 'column',
        gap: 2,
        maxHeight: 220,
        overflowY: 'auto',
        paddingRight: 4,
      }}
    >
      {principals.map((p) => {
        const key = `${p.kind}:${p.id}`;
        const checked = granted.has(key);
        return (
          <label
            key={key}
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 10,
              padding: '7px 8px',
              borderRadius: 8,
              cursor: 'pointer',
              fontSize: 13,
              opacity: p.is_active ? 1 : 0.45,
              background: checked
                ? 'color-mix(in srgb, var(--db-primary) 7%, transparent)'
                : 'transparent',
            }}
          >
            <input
              type="checkbox"
              checked={checked}
              // 停用主体：未勾选则禁新增；已勾选（历史授权）可取消以允许清理
              disabled={!p.is_active && !checked}
              onChange={() => onToggle(p.kind, p.id)}
              style={{
                accentColor: 'var(--db-primary)',
                cursor: 'pointer',
              }}
            />
            <span
              style={{
                color: 'var(--db-fg)',
                flex: 1,
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
              }}
            >
              {p.name}
            </span>
            <span
              style={{
                fontSize: 11,
                color: 'var(--db-muted-fg)',
                flexShrink: 0,
              }}
            >
              {p.kind === 'agent_sa' ? 'Agent SA' : 'API Key'}
              {!p.is_active ? '（停用）' : ''}
            </span>
          </label>
        );
      })}
    </div>
  );
};

/** 切换某主体勾选 key（`${kind}:${id}`）在 Set 中的有无，返回新 Set。 */
const toggleGrantKey = (
  granted: Set<string>,
  kind: AccessPrincipal['kind'],
  id: string,
): Set<string> => {
  const next = new Set(granted);
  const key = `${kind}:${id}`;
  if (next.has(key)) {
    next.delete(key);
  } else {
    next.add(key);
  }
  return next;
};

/** 勾选 key 集合 → 后端授权列表（PUT /collections/{id}/access 的 items）。 */
const grantKeysToItems = (
  granted: Set<string>,
): Array<{ principal_kind: AccessPrincipal['kind']; principal_id: string }> =>
  Array.from(granted).map((key) => {
    const sep = key.indexOf(':');
    return {
      principal_kind: key.slice(0, sep) as AccessPrincipal['kind'],
      principal_id: key.slice(sep + 1),
    };
  });

const useStyles = createStyles(({ css }) => ({
  statGrid: css`display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-bottom:16px;@media(max-width:860px){grid-template-columns:repeat(2,1fr);}`,
  detailGrid: css`display:grid;grid-template-columns:repeat(2,1fr);gap:12px;font-size:14px;@media(max-width:860px){grid-template-columns:repeat(1,1fr);}`,
  upload: css`border:2px dashed var(--db-border);border-radius:14px;padding:32px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:12px;margin-bottom:24px;cursor:pointer;transition:border-color .16s,background .16s;background:transparent;&:hover{border-color:var(--db-primary);background:color-mix(in srgb,var(--db-primary) 4%,transparent);}`,
  upText: css`font-size:13px;font-weight:500;`,
  upHint: css`font-size:12px;color:var(--db-muted-fg);`,
  fBar: css`display:flex;align-items:center;gap:12px;margin-bottom:16px;flex-wrap:wrap;`,
  fSearch: css`display:flex;align-items:center;gap:10px;height:42px;padding:0 14px;border:1px solid var(--db-border);border-radius:12px;background:var(--db-card);color:var(--db-fg);flex:1;min-width:200px;max-width:340px;transition:border-color .18s,box-shadow .18s,background .18s;&:hover{border-color:color-mix(in srgb,var(--db-primary) 40%,var(--db-border));}&:focus-within{border-color:var(--db-primary);box-shadow:0 0 0 3px color-mix(in srgb,var(--db-primary) 15%,transparent);}`,
  fInput: css`flex:1;min-width:0;border:0;outline:0;background:transparent;color:inherit;font:13px ${FONT_FAMILY};&::placeholder{color:var(--db-muted-fg);}`,
  fChips: css`display:flex;align-items:center;gap:6px;`,
  fChip: css`display:inline-flex;align-items:center;padding:5px 14px;border:1px solid var(--db-border);border-radius:999px;background:var(--db-bg);color:var(--db-fg);font:500 12px ${FONT_FAMILY};cursor:pointer;transition:background .14s,border-color .14s,color .14s;&:hover{border-color:color-mix(in srgb,var(--db-primary) 40%,var(--db-border));background:color-mix(in srgb,var(--db-primary) 6%,transparent);color:var(--db-primary);}`,
  fChipA: css`border-color:var(--db-primary);background:color-mix(in srgb,var(--db-primary) 10%,transparent);color:var(--db-primary);`,
  table: css`width:100%;border-collapse:collapse;@media(max-width:860px){min-width:880px;}`,
  th: css`text-align:left;font:600 ${TableTokens.thFont}/1 ${FONT_FAMILY};color:var(--db-muted-fg);padding:12px 16px;border-bottom:1px solid var(--db-border);`,
  td: css`padding:${TableTokens.tdPadding};border-bottom:1px solid color-mix(in srgb,var(--db-border) 60%,transparent);font-size:${TableTokens.tdFont};height:${TableTokens.tdHeight};`,
  tr: css`transition:background .12s;&:hover{background:${TableTokens.rowHoverBg};}`,
  name: css`display:flex;align-items:center;gap:10px;font-weight:500;`,
  ic: css`width:28px;height:28px;flex:none;border-radius:8px;display:grid;place-items:center;font-size:13px;font-weight:600;color:var(--db-primary-fg);`,
  dim: css`color:var(--db-muted-fg);`,
  /* ── 检索测试区 ── */
  searchPanel: css`border:1px solid var(--db-border);border-radius:14px;background:var(--db-card);padding:16px;margin-bottom:16px;`,
  searchTitle: css`font-size:15px;font-weight:600;margin:0 0 4px;`,
  searchDesc: css`margin:0 0 14px;font-size:12px;color:var(--db-muted-fg);`,
  searchBar: css`display:flex;align-items:center;gap:10px;`,
  searchInput: css`flex:1;min-width:0;height:42px;padding:0 14px;border:1px solid var(--db-border);border-radius:12px;background:var(--db-bg);color:var(--db-fg);font:13px ${FONT_FAMILY};outline:none;transition:border-color .18s,box-shadow .18s;&:focus{border-color:var(--db-primary);box-shadow:0 0 0 3px color-mix(in srgb,var(--db-primary) 15%,transparent);}&::placeholder{color:var(--db-muted-fg);}`,
  searchList: css`display:flex;flex-direction:column;gap:10px;margin-top:14px;`,
  searchItem: css`border:1px solid var(--db-border);border-radius:12px;background:var(--db-bg);padding:12px 14px;`,
  searchItemHead: css`display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:8px;`,
  searchDoc: css`display:flex;align-items:center;gap:6px;min-width:0;`,
  searchDocIcon: css`width:20px;height:20px;flex:none;border-radius:6px;display:grid;place-items:center;font-size:10px;font-weight:600;color:var(--db-primary-fg);`,
  searchDocName: css`font:600 13px/1.3 ${FONT_FAMILY};color:var(--db-primary);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;`,
  searchScore: css`flex:none;font:600 12px/1 ${FONT_FAMILY};color:var(--db-chart2);white-space:nowrap;`,
  searchContent: css`font:13px/1.6 ${FONT_FAMILY};color:var(--db-fg);max-height:120px;overflow-y:auto;white-space:pre-wrap;word-break:break-word;overscroll-behavior:contain;`,
  searchHint: css`padding:24px;text-align:center;font-size:13px;color:var(--db-muted-fg);`,
  searchErr: css`padding:16px;text-align:center;font-size:13px;color:var(--db-destructive);`,
  act: css`display:flex;align-items:center;gap:2px;`,
  actBtn: css`border:0;background:transparent;color:var(--db-primary);font:500 13px/1 ${FONT_FAMILY};cursor:pointer;padding:4px 6px;border-radius:6px;transition:background .12s;&:hover{background:var(--db-muted);}`,
  actBtnDim: css`border:0;background:transparent;color:var(--db-muted-fg);font:500 13px/1 ${FONT_FAMILY};cursor:pointer;padding:4px 6px;border-radius:6px;transition:background .12s,color .12s;&:hover{background:var(--db-muted);color:var(--db-fg);}`,
  actBtnDel: css`border:0;background:transparent;color:#ef4444;font:500 13px/1 ${FONT_FAMILY};cursor:pointer;padding:4px 6px;border-radius:6px;transition:background .12s;&:hover{background:color-mix(in srgb,#ef4444 10%,transparent);}`,
  /* ── 上传向导弹框 ── */
  wizSteps: css`display:flex;align-items:center;margin-bottom:20px;`,
  wizStep: css`display:flex;align-items:center;gap:7px;flex:none;font:13px/1 ${FONT_FAMILY};color:var(--db-muted-fg);`,
  wizStepOn: css`color:var(--db-primary);font-weight:600;`,
  wizStepDot: css`width:22px;height:22px;border-radius:50%;display:grid;place-items:center;font:600 12px/1 ${FONT_FAMILY};border:1px solid var(--db-border);color:var(--db-muted-fg);background:var(--db-bg);`,
  wizStepDotOn: css`background:var(--db-primary);color:var(--db-primary-fg);border-color:var(--db-primary);`,
  wizStepDotDone: css`background:color-mix(in srgb,var(--db-primary) 10%,transparent);color:var(--db-primary);border-color:var(--db-primary);`,
  wizLine: css`flex:1;height:1px;background:var(--db-border);margin:0 8px;min-width:16px;`,
  wizDrop: css`border:2px dashed var(--db-border);border-radius:14px;padding:28px 16px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:10px;cursor:pointer;transition:border-color .16s,background .16s;background:transparent;text-align:center;`,
  wizDropActive: css`border-color:var(--db-primary);background:color-mix(in srgb,var(--db-primary) 4%,transparent);`,
  wizFile: css`display:flex;align-items:center;gap:10px;padding:9px 12px;border:1px solid var(--db-border);border-radius:10px;background:var(--db-bg);`,
  wizFileIcon: css`width:26px;height:26px;flex:none;border-radius:7px;display:grid;place-items:center;font-size:12px;font-weight:600;color:var(--db-primary-fg);`,
  wizFileName: css`flex:1;min-width:0;font:500 13px/1.4 ${FONT_FAMILY};overflow:hidden;text-overflow:ellipsis;white-space:nowrap;`,
  wizFileMeta: css`flex:none;font:12px/1 ${FONT_FAMILY};color:var(--db-muted-fg);white-space:nowrap;`,
  wizFileRemove: css`flex:none;display:inline-flex;align-items:center;justify-content:center;width:24px;height:24px;border:0;border-radius:6px;background:transparent;color:var(--db-muted-fg);cursor:pointer;transition:background .12s,color .12s;&:hover{background:color-mix(in srgb,var(--db-destructive) 10%,transparent);color:var(--db-destructive);}`,
  wizLabel: css`display:block;font:600 12px/1 ${FONT_FAMILY};color:var(--db-muted-fg);margin-bottom:10px;`,
  wizSelect: css`height:38px;min-width:220px;padding:0 12px;border:1px solid var(--db-border);border-radius:10px;background:var(--db-card);color:var(--db-fg);font:13px ${FONT_FAMILY};outline:none;cursor:pointer;`,
  wizInput: css`width:150px;height:38px;padding:0 12px;border:1px solid var(--db-border);border-radius:10px;background:var(--db-card);color:var(--db-fg);font:13px ${FONT_FAMILY};outline:none;transition:border-color .18s,box-shadow .18s;&:focus{border-color:var(--db-primary);box-shadow:0 0 0 3px color-mix(in srgb,var(--db-primary) 15%,transparent);}`,
  wizHint: css`font:12px/1.6 ${FONT_FAMILY};color:var(--db-muted-fg);`,
  wizError: css`font:12px/1.6 ${FONT_FAMILY};color:var(--db-destructive);margin-top:6px;`,
}));

const DocumentsPage: React.FC = () => {
  const [drawer, setDrawer] = useState<string | null>(null);
  const [docs, setDocs] = useState<DocumentItem[]>([]);
  const [detail, setDetail] = useState<DocumentItem | null>(null);
  const [chunks, setChunks] = useState<ChunkItem[]>([]);
  const [chunksLoading, setChunksLoading] = useState(false);
  const [chunksError, setChunksError] = useState('');
  const [loading, setLoading] = useState(false);
  const [search, setSearch] = useState('');
  const [typeFilter, setTypeFilter] = useState<string>('all');
  const [sortBy, setSortBy] = useState('created_at');
  const [sortOrder, setSortOrder] = useState('desc');
  const [stats, setStats] = useState<DocumentStats | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const { styles } = useStyles();
  const messageApi = useAppMessage();
  const modal = useAppModal();

  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [uploadFileName, setUploadFileName] = useState('');
  const [uploadCollection, setUploadCollection] = useState('');

  const [collections, setCollections] = useState<CollectionItem[]>([]);
  const [collectionFilter, setCollectionFilter] = useState('all');

  // ── 新建集合 + 授权外部主体面板 ──
  const [showCreateCol, setShowCreateCol] = useState(false);
  const [newColName, setNewColName] = useState('');
  const [newColDesc, setNewColDesc] = useState('');
  const [accessPrincipals, setAccessPrincipals] = useState<AccessPrincipal[]>(
    [],
  );
  const [accessPrincipalsLoading, setAccessPrincipalsLoading] = useState(false);
  const [accessGranted, setAccessGranted] = useState<Set<string>>(new Set());
  const [creatingCol, setCreatingCol] = useState(false);

  // ── 存量集合授权管理 ──
  const [showManageAccess, setShowManageAccess] = useState(false);
  const [manageCol, setManageCol] = useState<CollectionItem | null>(null);
  const [manageGranted, setManageGranted] = useState<Set<string>>(new Set());
  const [manageAccessLoading, setManageAccessLoading] = useState(false);
  const [manageSaving, setManageSaving] = useState(false);
  /** 授权载入请求序号，丢弃过期响应防止快速切换集合时旧授权覆盖新选择。 */
  const manageAccessSeqRef = useRef(0);

  // ── 上传向导状态 ──
  const [showWizard, setShowWizard] = useState(false);
  const [wizardStep, setWizardStep] = useState(1);
  const [wizardFiles, setWizardFiles] = useState<File[]>([]);
  const [wizardChunkSize, setWizardChunkSize] = useState(512);
  const [wizardChunkOverlap, setWizardChunkOverlap] = useState(64);
  const [wizardUploading, setWizardUploading] = useState(false);
  const [wizardCurrentIndex, setWizardCurrentIndex] = useState(0);
  const [wizardProgress, setWizardProgress] = useState(0);
  const [wizardSuccess, setWizardSuccess] = useState(0);
  const [wizardFail, setWizardFail] = useState(0);
  const [wizardDropActive, setWizardDropActive] = useState(false);
  const [wizardDocIds, setWizardDocIds] = useState<string[]>([]);
  const [wizardReindex, setWizardReindex] = useState(false);
  const [wizardPhase, setWizardPhase] = useState<
    'uploading' | 'indexing' | 'idle'
  >('idle');
  const [wizardChunksTotal, setWizardChunksTotal] = useState(0);
  const [wizardChunksIndexed, setWizardChunksIndexed] = useState(0);
  const [wizardDocResults, setWizardDocResults] = useState<WizardDocResult[]>(
    [],
  );
  const [wizardRetryingId, setWizardRetryingId] = useState<string | null>(null);
  const [wizardPreview, setWizardPreview] =
    useState<ChunkPreviewResponse | null>(null);
  const [wizardPreviewLoading, setWizardPreviewLoading] = useState(false);
  const [wizardPreviewError, setWizardPreviewError] = useState('');
  const [wizardTestResults, setWizardTestResults] = useState<
    WizardTestResult[]
  >([]);
  const [wizardTesting, setWizardTesting] = useState(false);
  const [expandedPreviewIndex, setExpandedPreviewIndex] = useState<
    number | null
  >(null);
  const [filePreviews, setFilePreviews] = useState<Record<string, string>>({});
  const [filePreviewLoading, setFilePreviewLoading] = useState<string | null>(
    null,
  );
  const wizardFileInputRef = useRef<HTMLInputElement>(null);
  /** 索引进度轮询 timer，组件卸载时清理防泄漏。 */
  const pollTimerRef = useRef<number | null>(null);
  /** 重索引在途标记 —— 防止重试期间并发触发多个 reindex（后端索引任务串行化）。 */
  const reindexInFlightRef = useRef(false);
  /** 分块预览请求序号，丢弃过期响应防止慢请求覆盖新预览。 */
  const previewSeqRef = useRef(0);

  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const pageSize = 15;
  const [totalItems, setTotalItems] = useState(0);

  // ── 数据加载：集合 / 文档列表 / 统计 ──
  const loadCollections = useCallback(async () => {
    try {
      const result = await fetchCollections();
      setCollections(result.items || []);
    } catch {}
  }, []);

  useEffect(() => {
    loadCollections();
  }, [loadCollections]);

  /** 加载文档列表：携带搜索/类型/集合筛选与分页排序参数，失败静默（保留旧数据）。 */
  const load = useCallback(async () => {
    setLoading(true);
    try {
      const result = await fetchDocs({
        search: search || undefined,
        file_type: typeFilter !== 'all' ? typeFilter : undefined,
        collection_id:
          collectionFilter !== 'all' ? collectionFilter : undefined,
        sortBy,
        sortOrder,
        page,
        page_size: pageSize,
      } as any);
      setDocs(result.items || []);
      setTotalPages(result.total_pages || 1);
      setTotalItems(result.total || 0);
    } catch {}
    setLoading(false);
  }, [search, typeFilter, collectionFilter, sortBy, sortOrder, page]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    // 文档数量变化时刷新统计卡（增删后无需整页重载）
    fetchDocStats()
      .then(setStats)
      .catch(() => {});
  }, [docs.length]);

  /** 打开预览抽屉：并行拉取文档详情与分块列表，任一方失败不影响另一方展示。 */
  const openDrawer = async (id: string) => {
    setDrawer(id);
    setChunks([]);
    setChunksError('');
    setChunksLoading(true);
    try {
      const detail = await fetchDocDetail(id);
      setDetail(detail);
    } catch {
      setDetail(null);
    }
    try {
      const resp = await fetchDocChunks(id);
      setChunks(resp.chunks || []);
    } catch {
      setChunksError('分块预览加载失败');
    }
    setChunksLoading(false);
  };

  // ── 单文件上传（XHR 直传 + 进度上报） ──
  const xhrRef = useRef<XMLHttpRequest | null>(null);

  /** 核心上传：单个文件 XHR POST，onProgress 上报文件级进度。无 UI 副作用，供单文件与向导批量复用。 */
  const uploadFile = (
    file: File,
    onProgress: (pct: number) => void,
    chunkSize?: number,
    chunkOverlap?: number,
  ): Promise<UploadResult> =>
    new Promise((resolve) => {
      const xhr = new XMLHttpRequest();
      xhrRef.current = xhr;
      xhr.open('POST', '/api/v1/documents');
      const token = localStorage.getItem('hipos-token') || '';
      if (token) xhr.setRequestHeader('Authorization', `Bearer ${token}`);
      xhr.upload.addEventListener('progress', (ev) => {
        if (ev.lengthComputable)
          onProgress(Math.round((ev.loaded / ev.total) * 100));
      });
      xhr.addEventListener('load', () => {
        if (xhr.status >= 200 && xhr.status < 300) {
          // 后端立即返回 doc_to_dict（status=processing），解析 id 供后续轮询索引进度
          let id: string | undefined;
          try {
            id = JSON.parse(xhr.responseText)?.id;
          } catch {}
          resolve({ status: 'success', id });
        } else {
          resolve({ status: 'error' });
        }
      });
      xhr.addEventListener('error', () => resolve({ status: 'error' }));
      xhr.addEventListener('abort', () => resolve({ status: 'aborted' }));
      const form = new FormData();
      form.append('file', file);
      if (uploadCollection) form.append('collection_id', uploadCollection);
      if (chunkSize) form.append('chunk_size', String(chunkSize));
      if (chunkOverlap) form.append('chunk_overlap', String(chunkOverlap));
      xhr.send(form);
    });

  /** 顶部直传：先校验 10MB 上限，成功则刷新列表（进度由 uploadFile 的 onProgress 回调驱动）。 */
  const handleUpload = async (
    file: File,
    chunkSize?: number,
    chunkOverlap?: number,
  ) => {
    if (file.size > MAX_FILE_SIZE) {
      messageApi.error('文件超过 10MB 限制');
      return;
    }
    setUploading(true);
    setUploadFileName(file.name);
    setUploadProgress(0);
    const result = await uploadFile(
      file,
      setUploadProgress,
      chunkSize,
      chunkOverlap,
    );
    setUploading(false);
    setUploadProgress(0);
    xhrRef.current = null;
    if (result.status === 'success') {
      messageApi.success('上传成功，已开始索引');
      load();
    } else if (result.status === 'error') {
      messageApi.error('上传失败');
    }
  };

  const handleFileInput = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) handleUpload(file);
    if (e.target) e.target.value = '';
  };

  const handleCancelUpload = () => {
    if (xhrRef.current) {
      xhrRef.current.abort();
      xhrRef.current = null;
    }
    setUploading(false);
    setUploadProgress(0);
  };

  const handleDelete = (id: string) => {
    confirmDelete(
      modal,
      {
        noun: '该文档',
        content: '确定要删除该文档吗？此操作不可撤销。',
        okText: '确认删除',
        onOk: async () => {
          await deleteDoc(id);
          setDrawer(null);
          load();
        },
      },
      messageApi,
    );
  };

  const handleReindex = async (id: string) => {
    try {
      await reindexDoc(id);
      messageApi.success('已重新索引');
      load();
    } catch {
      messageApi.error('重新索引失败');
    }
  };

  const handleDownload = async (id: string, filename: string) => {
    try {
      await downloadDoc(id, filename);
    } catch {
      messageApi.error('下载失败');
    }
  };

  // ── 检索测试（页面搜索框与向导步骤5共用 runRagSearch） ──
  const [ragQuery, setRagQuery] = useState('');
  const [ragResults, setRagResults] = useState<RagSearchResult[]>([]);
  const [ragLoading, setRagLoading] = useState(false);
  const [ragError, setRagError] = useState('');

  /** 检索知识库并写入 ragResults/ragLoading/ragError，供页面与向导验证步骤共用。 */
  const runRagSearch = async (collectionId?: string) => {
    const q = ragQuery.trim();
    if (!q) {
      messageApi.warning('请输入检索问题');
      return;
    }
    setRagLoading(true);
    setRagError('');
    try {
      const resp = await searchRag(q, 5, collectionId || undefined);
      setRagResults(resp.results || []);
    } catch {
      setRagError('检索失败，请检查后端服务后重试');
      setRagResults([]);
    }
    setRagLoading(false);
  };

  const handleRagSearch = () =>
    runRagSearch(collectionFilter !== 'all' ? collectionFilter : undefined);

  /** 检索结果列表渲染（加载中/错误/命中），页面自定义问题与向导多问题测试共用。 */
  const renderSearchResultList = (
    results: RagSearchResult[],
    loading: boolean,
    error: string,
  ) => {
    if (loading)
      return <div className={styles.searchHint}>正在检索，请稍候...</div>;
    if (error) return <div className={styles.searchErr}>{error}</div>;
    if (results.length === 0) return null;
    return (
      <div className={styles.searchList}>
        {results.map((r, i) => (
          <div
            key={
              r.doc_id
                ? `${r.doc_id}-${r.chunk_index}`
                : `${r.source}-${r.chunk_index}-${i}`
            }
            className={styles.searchItem}
          >
            <div className={styles.searchItemHead}>
              <span className={styles.searchDoc}>
                <span
                  className={styles.searchDocIcon}
                  style={{
                    background: `linear-gradient(135deg,${C.c1},${C.c4})`,
                  }}
                >
                  {r.source?.[0]?.toUpperCase() || 'D'}
                </span>
                <span className={styles.searchDocName}>
                  {r.source || '未知文档'}
                </span>
              </span>
              <span className={styles.searchScore}>
                相似度 {typeof r.score === 'number' ? r.score.toFixed(4) : '—'}
              </span>
            </div>
            <div className={styles.searchContent}>{r.content}</div>
          </div>
        ))}
      </div>
    );
  };

  const renderSearchResults = () => {
    if (!ragLoading && !ragError && ragResults.length === 0 && ragQuery.trim())
      return <div className={styles.searchHint}>未命中相关文档</div>;
    return renderSearchResultList(ragResults, ragLoading, ragError);
  };

  /** 授权候选（当前用户 API Key / Agent SA）加载，失败保留旧列表并提示。 */
  const loadAccessPrincipals = useCallback(async () => {
    setAccessPrincipalsLoading(true);
    try {
      setAccessPrincipals(await fetchAccessPrincipals());
    } catch {
      setAccessPrincipals([]);
      messageApi.warning('授权主体列表加载失败');
    }
    setAccessPrincipalsLoading(false);
  }, [messageApi]);

  /** 打开新建集合弹层：重置表单与勾选，异步拉取可授权主体。 */
  const handleCreateCollection = () => {
    setNewColName('');
    setNewColDesc('');
    setAccessGranted(new Set());
    setShowCreateCol(true);
    loadAccessPrincipals();
  };

  /** 切换某外部主体对集合的可访问勾选。 */
  const toggleAccessGrant = (kind: AccessPrincipal['kind'], id: string) => {
    setAccessGranted((prev) => toggleGrantKey(prev, kind, id));
  };

  /** 创建集合：名称必填；成功后再按勾选覆盖式授权（授权失败仅提示，集合已建）。 */
  const handleCreateColSubmit = async () => {
    const name = newColName.trim();
    if (!name) {
      messageApi.warning('请输入集合名称');
      return;
    }
    if (creatingCol) return;
    setCreatingCol(true);
    try {
      const created = await createCollection({
        name,
        description: newColDesc.trim(),
      });
      const grants = grantKeysToItems(accessGranted);
      if (grants.length > 0) {
        try {
          await updateCollectionAccess(created.id, grants);
        } catch {
          messageApi.warning('集合已创建，但授权保存失败，可在创建后重试');
        }
      }
      messageApi.success('集合创建成功');
      setShowCreateCol(false);
      loadCollections();
    } catch {
      messageApi.error('创建失败，集合名称可能已存在');
    } finally {
      setCreatingCol(false);
    }
  };

  /** 打开存量集合授权管理弹层：重置选择并拉取候选主体。 */
  const handleOpenManageAccess = () => {
    manageAccessSeqRef.current += 1; // 使残留载入响应失效
    setManageCol(null);
    setManageGranted(new Set());
    setShowManageAccess(true);
    loadAccessPrincipals();
  };

  /** 选择某集合 → 拉取该集合现有授权（外部主体）预填勾选。 */
  const handleSelectManageCol = async (col: CollectionItem) => {
    const seq = ++manageAccessSeqRef.current;
    setManageCol(col);
    setManageAccessLoading(true);
    try {
      const resp = await fetchCollectionAccess(col.id);
      if (seq !== manageAccessSeqRef.current) return; // 过期响应（已切集合）
      setManageGranted(
        new Set(
          resp.items.map((it) => `${it.principal_kind}:${it.principal_id}`),
        ),
      );
    } catch {
      if (seq !== manageAccessSeqRef.current) return;
      setManageGranted(new Set());
      messageApi.warning('读取该集合现有授权失败');
    }
    if (seq === manageAccessSeqRef.current) setManageAccessLoading(false);
  };

  /** 切换管理弹层中某主体勾选。 */
  const toggleManageGrant = (kind: AccessPrincipal['kind'], id: string) => {
    setManageGranted((prev) => toggleGrantKey(prev, kind, id));
  };

  /** 保存所选集合的授权（覆盖式 PUT）。 */
  const handleSaveManageAccess = async () => {
    if (!manageCol || manageSaving) return;
    setManageSaving(true);
    try {
      await updateCollectionAccess(
        manageCol.id,
        grantKeysToItems(manageGranted),
      );
      messageApi.success('集合授权已更新');
      setShowManageAccess(false);
    } catch {
      messageApi.error('授权保存失败');
    } finally {
      setManageSaving(false);
    }
  };

  // ── 上传向导：选集合 → 选文件 → 切块配置 → 索引 → 验证 ──
  const uploadCollectionName = collections.find(
    (c) => c.id === uploadCollection,
  )?.name;

  /** 重置向导全部状态：打开/完成/调优返回时都需恢复初始值。 */
  const resetWizard = () => {
    setWizardStep(1);
    setWizardFiles([]);
    setWizardChunkSize(512);
    setWizardChunkOverlap(64);
    setWizardUploading(false);
    setWizardCurrentIndex(0);
    setWizardProgress(0);
    setWizardSuccess(0);
    setWizardFail(0);
    setWizardDropActive(false);
    setWizardDocIds([]);
    setWizardReindex(false);
    setWizardPhase('idle');
    setWizardChunksTotal(0);
    setWizardChunksIndexed(0);
    setWizardDocResults([]);
    setWizardRetryingId(null);
    setWizardPreview(null);
    setWizardPreviewLoading(false);
    setWizardPreviewError('');
    setWizardTestResults([]);
    setWizardTesting(false);
    setExpandedPreviewIndex(null);
    setFilePreviews({});
    setFilePreviewLoading(null);
  };

  const openWizard = () => {
    resetWizard();
    setShowWizard(true);
  };

  const closeWizard = () => {
    if (wizardUploading) {
      messageApi.warning('正在索引，请等待完成');
      return;
    }
    setShowWizard(false);
  };

  const finishWizard = () => {
    const failed = wizardFail;
    resetWizard();
    setShowWizard(false);
    load();
    if (failed > 0) messageApi.warning(`${failed} 个文件索引失败`);
  };

  /** 文件校验：扩展名白名单 + 10MB 上限，返回错误文案或 null（供 addWizardFiles 逐个提示）。 */
  const isAcceptableFile = (file: File): string | null => {
    const ext = `.${(file.name.split('.').pop() || '').toLowerCase()}`;
    if (!ALLOWED_EXTENSIONS.includes(ext)) return `不支持的文件类型: ${ext}`;
    if (file.size > MAX_FILE_SIZE) return `${file.name} 超过 10MB 限制`;
    return null;
  };

  const addWizardFiles = (files: File[]) => {
    const accepted: File[] = [];
    files.forEach((file) => {
      const reason = isAcceptableFile(file);
      if (reason) {
        messageApi.warning(reason);
        return;
      }
      // 完全相同的文件（name+size+lastModified）视为重复，静默跳过
      const exactDuplicate = wizardFiles.some(
        (w) =>
          w.name === file.name &&
          w.size === file.size &&
          w.lastModified === file.lastModified,
      );
      if (exactDuplicate) return;
      // 仅同名（来自不同目录）不阻止，仅提示区分
      const sameName = [...wizardFiles, ...accepted].some(
        (w) => w.name === file.name,
      );
      if (sameName)
        messageApi.warning(`存在同名文件「${file.name}」，请注意区分`);
      accepted.push(file);
    });
    if (accepted.length > 0) setWizardFiles((prev) => [...prev, ...accepted]);
  };

  const removeWizardFile = (index: number) => {
    setWizardFiles((prev) => prev.filter((_, i) => i !== index));
    // 移除文件后行内预览索引可能错位，直接收起
    setExpandedPreviewIndex(null);
  };

  /** 用 FileReader 读取文本型文件前 600 字符，预览取前 500；结果缓存于 filePreviews。 */
  const loadFilePreview = (index: number) => {
    const file = wizardFiles[index];
    if (!file) return;
    const key = `${file.name}-${file.size}-${file.lastModified}`;
    if (filePreviews[key] !== undefined || filePreviewLoading === key) return;
    setFilePreviewLoading(key);
    const reader = new FileReader();
    reader.onload = () => {
      const text = String(reader.result || '').slice(0, 500);
      setFilePreviews((prev) => ({ ...prev, [key]: text }));
      setFilePreviewLoading((current) => (current === key ? null : current));
    };
    reader.onerror = () => {
      setFilePreviews((prev) => ({ ...prev, [key]: '__READ_ERROR__' }));
      setFilePreviewLoading((current) => (current === key ? null : current));
    };
    reader.readAsText(file.slice(0, 600));
  };

  const toggleFilePreview = (index: number) => {
    if (expandedPreviewIndex === index) {
      setExpandedPreviewIndex(null);
      return;
    }
    setExpandedPreviewIndex(index);
    loadFilePreview(index);
  };

  /** 文件行内预览渲染：二进制类型提示不支持，文本类型展示读取结果。 */
  const renderInlineFilePreview = (file: File) => {
    const ext = `.${(file.name.split('.').pop() || '').toLowerCase()}`;
    const key = `${file.name}-${file.size}-${file.lastModified}`;
    if (!TEXT_PREVIEW_EXTENSIONS.includes(ext))
      return <div className={styles.wizHint}>该格式暂不支持内容预览</div>;
    if (filePreviewLoading === key)
      return <div className={styles.wizHint}>正在读取文件内容...</div>;
    const text = filePreviews[key];
    if (text === undefined)
      return <div className={styles.wizHint}>点击「预览」加载文件内容</div>;
    if (text === '__READ_ERROR__')
      return (
        <div className={styles.wizError}>文件读取失败，请尝试其他文件</div>
      );
    return (
      <div className={styles.searchContent} style={{ maxHeight: 140 }}>
        {text}
        {text.length >= 500 && '…'}
      </div>
    );
  };

  /** 调用后端 preview-chunks 实时计算分块；用序号丢弃过期响应，防止慢请求覆盖新预览。 */
  const runPreview = useCallback(
    async (size: number, overlap: number) => {
      const file = wizardFiles[0];
      if (!file) {
        // 无文件时递增序号，丢弃可能还在途的旧预览响应
        previewSeqRef.current += 1;
        setWizardPreview(null);
        setWizardPreviewLoading(false);
        setWizardPreviewError('请先在步骤2选择文件');
        return;
      }
      // 客户端已校验的参数组合不触发请求，避免后端 400（重叠必须小于块大小）
      if (
        size < 64 ||
        size > 8192 ||
        overlap < 0 ||
        overlap > 4096 ||
        overlap >= size
      )
        return;
      const seq = ++previewSeqRef.current;
      setWizardPreviewLoading(true);
      setWizardPreviewError('');
      try {
        const resp = await previewChunks(file, size, overlap);
        if (seq !== previewSeqRef.current) return;
        setWizardPreview(resp);
      } catch (err) {
        if (seq !== previewSeqRef.current) return;
        setWizardPreview(null);
        setWizardPreviewError((err as Error).message || '分块预览失败');
      }
      if (seq === previewSeqRef.current) setWizardPreviewLoading(false);
    },
    [wizardFiles],
  );

  // 步骤3 实时分块预览：切块参数/进入步骤3时防抖 400ms 触发一次
  useEffect(() => {
    if (wizardStep !== 3) return;
    if (wizardFiles.length === 0) {
      // 文件被清空时递增序号，使在途预览请求失效，避免过期结果覆盖提示
      previewSeqRef.current += 1;
      setWizardPreview(null);
      setWizardPreviewLoading(false);
      setWizardPreviewError('请先在步骤2选择文件');
      return;
    }
    const timer = window.setTimeout(() => {
      runPreview(wizardChunkSize, wizardChunkOverlap);
    }, 400);
    return () => window.clearTimeout(timer);
  }, [
    wizardStep,
    wizardChunkSize,
    wizardChunkOverlap,
    wizardFiles.length,
    runPreview,
  ]);

  /** 轮询单文档索引进度（每 600ms 一次，上限约 30 秒），onProgress 回调上报已切/已嵌入块数。 */
  const pollDoc = (
    id: string,
    onProgress?: (doc: DocumentItem) => void,
  ): Promise<{ ok: boolean; timedOut?: boolean }> =>
    new Promise((resolve) => {
      let attempts = 0;
      const maxAttempts = 50;
      let timer = 0;
      const tick = async () => {
        attempts += 1;
        try {
          const doc = await fetchDocDetail(id);
          onProgress?.(doc);
          if (doc.status === 'indexed' || doc.status === 'error') {
            window.clearInterval(timer);
            if (pollTimerRef.current === timer) pollTimerRef.current = null;
            resolve({ ok: doc.status === 'indexed' });
          } else if (attempts >= maxAttempts) {
            // 30 秒仍未结束但不在失败态：后台任务可能仍在跑，提示"仍在处理中"而非"索引失败"
            window.clearInterval(timer);
            if (pollTimerRef.current === timer) pollTimerRef.current = null;
            resolve({ ok: false, timedOut: true });
          }
        } catch {
          // 单次轮询失败继续重试；超上限视为失败结束
          if (attempts >= maxAttempts) {
            window.clearInterval(timer);
            if (pollTimerRef.current === timer) pollTimerRef.current = null;
            resolve({ ok: false });
          }
        }
      };
      timer = window.setInterval(tick, 600);
      pollTimerRef.current = timer;
      tick();
    });

  // 组件卸载时清理轮询 timer，防止泄漏
  useEffect(
    () => () => {
      if (pollTimerRef.current) window.clearInterval(pollTimerRef.current);
    },
    [],
  );

  /** 轮询到的新进度写入向导步骤4展示状态。 */
  const onIndexProgress = (doc: DocumentItem) => {
    setWizardChunksTotal(doc.chunks_total || 0);
    setWizardChunksIndexed(doc.chunks_indexed || 0);
  };

  const chunkSizeOk = wizardChunkSize >= 64 && wizardChunkSize <= 8192;
  const chunkOverlapOk = wizardChunkOverlap >= 0 && wizardChunkOverlap <= 4096;
  const chunkConfigOk =
    chunkSizeOk && chunkOverlapOk && wizardChunkOverlap < wizardChunkSize;
  /** 步骤5索引结果中已索引文档数（失败项重试成功后随之更新）。 */
  const wizardOkCount = wizardDocResults.filter((r) => r.ok).length;

  const handleWizardNext = () => {
    if (wizardStep === 2 && wizardFiles.length === 0) {
      messageApi.warning('请先选择要上传的文件');
      return;
    }
    if (wizardStep === 3 && !chunkConfigOk) {
      messageApi.warning('切块配置有误，请先修正');
      return;
    }
    setWizardStep((step) => Math.min(step + 1, 5));
  };

  const handleWizardPrev = () => {
    if (wizardUploading) return;
    setWizardStep((step) => Math.max(step - 1, 1));
  };

  /** 批量上传：逐个文件 XHR 上传 + pollDoc 轮询索引进度，结果/成功数写入向导状态。 */
  const runWizardUpload = async () => {
    setWizardUploading(true);
    setWizardPhase('uploading');
    setWizardCurrentIndex(0);
    setWizardProgress(0);
    setWizardSuccess(0);
    setWizardFail(0);
    // 用局部数组记录本轮结果，避免循环内闭包读到旧的 wizardDocResults
    const results: WizardDocResult[] = [];
    let success = 0;
    let fail = 0;
    for (let i = 0; i < wizardFiles.length; i++) {
      const file = wizardFiles[i];
      setWizardCurrentIndex(i);
      setWizardProgress(0);
      setWizardChunksTotal(0);
      setWizardChunksIndexed(0);
      setWizardPhase('uploading');
      const result = await uploadFile(
        file,
        setWizardProgress,
        wizardChunkSize,
        wizardChunkOverlap,
      );
      if (result.status !== 'success' || !result.id) {
        // 上传失败（无 doc id），无法用 reindex 重试，仅记录失败
        fail += 1;
        results.push({ id: '', name: file.name, ok: false });
        setWizardFail(fail);
        continue;
      }
      setWizardPhase('indexing');
      const res = await pollDoc(result.id, onIndexProgress);
      if (res.ok) success += 1;
      else fail += 1;
      results.push({
        id: result.id,
        name: file.name,
        ok: res.ok,
        timedOut: res.timedOut,
      });
      setWizardSuccess(success);
      setWizardFail(fail);
    }
    xhrRef.current = null;
    setWizardUploading(false);
    setWizardPhase('idle');
    setWizardDocResults(results);
    // 记录已上传（有 id）的文档，供调优重索引使用；上传失败的无法重索引
    setWizardDocIds(results.filter((r) => r.id).map((r) => r.id));
    setWizardStep(5);
  };

  /** 调优后重新索引：以新切块参数 PUT 更新已上传文档，再逐个轮询索引结果。 */
  const runWizardReindex = async () => {
    setWizardUploading(true);
    setWizardPhase('indexing');
    setWizardCurrentIndex(0);
    setWizardProgress(0);
    setWizardSuccess(0);
    setWizardFail(0);
    let success = 0;
    let fail = 0;
    for (let i = 0; i < wizardDocIds.length; i++) {
      const id = wizardDocIds[i];
      setWizardCurrentIndex(i);
      setWizardChunksTotal(0);
      setWizardChunksIndexed(0);
      try {
        await updateDoc(id, {
          chunk_size: wizardChunkSize,
          chunk_overlap: wizardChunkOverlap,
        });
      } catch {
        // PUT 失败则本次重索引失败，保留原状态，可后续单独重试
        fail += 1;
        setWizardFail(fail);
        setWizardDocResults((prev) =>
          prev.map((d) => (d.id === id ? { ...d, ok: false } : d)),
        );
        continue;
      }
      const res = await pollDoc(id, onIndexProgress);
      if (res.ok) success += 1;
      else fail += 1;
      setWizardSuccess(success);
      setWizardFail(fail);
      setWizardDocResults((prev) =>
        prev.map((d) =>
          d.id === id ? { ...d, ok: res.ok, timedOut: res.timedOut } : d,
        ),
      );
    }
    setWizardUploading(false);
    setWizardPhase('idle');
    setWizardStep(5);
  };

  /** 步骤5失败项单独重试：reindexDoc 触发异步重索引，轮询到 indexed/error 后更新结果。 */
  const handleWizardRetry = async (id: string) => {
    if (reindexInFlightRef.current || wizardRetryingId) return;
    reindexInFlightRef.current = true;
    setWizardRetryingId(id);
    try {
      await reindexDoc(id);
    } catch {
      reindexInFlightRef.current = false;
      setWizardRetryingId(null);
      messageApi.error('重试失败');
      return;
    }
    const res = await pollDoc(id, onIndexProgress);
    reindexInFlightRef.current = false;
    setWizardRetryingId(null);
    setWizardDocResults((prev) =>
      prev.map((d) =>
        d.id === id ? { ...d, ok: res.ok, timedOut: res.timedOut } : d,
      ),
    );
    if (res.ok) messageApi.success('重试成功');
    else if (res.timedOut) messageApi.info('仍在处理中，可稍后刷新查看');
    else messageApi.error('重试后仍索引失败');
  };

  /** 步骤5调优闭环入口：返回步骤3改参数，保留已上传文档与文件。 */
  const handleWizardTune = () => {
    setWizardReindex(true);
    setWizardStep(3);
  };

  /** 单问题检索测试：更新对应问题结果条目（存在则覆盖，否则追加）。 */
  const runWizardTestOnce = async (query: string) => {
    setWizardTestResults((prev) => {
      const idx = prev.findIndex((t) => t.query === query);
      if (idx >= 0) {
        const next = [...prev];
        next[idx] = { query, results: [], loading: true, error: false };
        return next;
      }
      return [...prev, { query, results: [], loading: true, error: false }];
    });
    try {
      const resp = await searchRag(query, 5, uploadCollection || undefined);
      setWizardTestResults((prev) =>
        prev.map((t) =>
          t.query === query
            ? {
                query,
                results: resp.results || [],
                loading: false,
                error: false,
              }
            : t,
        ),
      );
    } catch {
      setWizardTestResults((prev) =>
        prev.map((t) =>
          t.query === query
            ? { query, results: [], loading: false, error: true }
            : t,
        ),
      );
    }
  };

  const runWizardTest = async (query: string) => {
    setWizardTesting(true);
    await runWizardTestOnce(query);
    setWizardTesting(false);
  };

  /** 批量跑全部预设问题（逐个执行，避免并发压垮后端）。 */
  const runAllWizardTests = async () => {
    setWizardTesting(true);
    for (const query of WIZARD_TEST_QUESTIONS) {
      await runWizardTestOnce(query);
    }
    setWizardTesting(false);
  };

  return (
    <>
      <PageHeader
        title="知识库"
        desc="管理 RAG 管道的文档知识库"
        actions={
          <>
            <select
              value={uploadCollection}
              onChange={(e) => setUploadCollection(e.target.value)}
              title="上传文档归属的集合"
              style={{
                height: 32,
                border: '1px solid var(--db-border)',
                borderRadius: 8,
                padding: '0 8px',
                font: '12px sans-serif',
                background: 'var(--db-card)',
                color: 'var(--db-fg)',
                outline: 'none',
                cursor: 'pointer',
              }}
            >
              <option value="">上传至：未分组</option>
              {collections.map((c) => (
                <option key={c.id} value={c.id}>
                  上传至：{c.name}
                  {typeof c.doc_count === 'number' ? ` (${c.doc_count})` : ''}
                </option>
              ))}
            </select>
            <OutlineButton onClick={handleCreateCollection}>
              新建集合
            </OutlineButton>
            <OutlineButton
              disabled={collections.length === 0}
              title={
                collections.length === 0
                  ? '暂无集合可管理授权'
                  : '管理集合对外部主体的检索授权'
              }
              onClick={handleOpenManageAccess}
            >
              集合授权
            </OutlineButton>
            <input
              ref={fileRef}
              type="file"
              accept={ALLOWED_EXTENSIONS.join(',')}
              style={{ display: 'none' }}
              onChange={handleFileInput}
            />
            <PrimaryButton onClick={openWizard}>
              {
                <SvgIcon width={15} height={15} strokeWidth={1.8}>
                  <path d="M12 5v14M5 12h14" />
                </SvgIcon>
              }
              上传文档
            </PrimaryButton>
          </>
        }
      />
      {/* ── 顶部直传区：点击或拖拽上传，拖放不信任 accept、单独校验扩展名 ── */}
      <div
        className={styles.upload}
        onClick={() => fileRef.current?.click()}
        style={{
          cursor: 'pointer',
          borderColor: uploading ? 'var(--db-primary)' : undefined,
        }}
        onDragOver={(e) => {
          e.preventDefault();
          e.stopPropagation();
          e.currentTarget.style.borderColor = 'var(--db-primary)';
          e.currentTarget.style.background =
            'color-mix(in srgb, var(--db-primary) 4%, transparent)';
        }}
        onDragLeave={(e) => {
          e.preventDefault();
          e.currentTarget.style.borderColor = '';
          e.currentTarget.style.background = '';
        }}
        onDrop={(e) => {
          e.preventDefault();
          e.stopPropagation();
          e.currentTarget.style.borderColor = '';
          e.currentTarget.style.background = '';
          const files = e.dataTransfer.files;
          if (files.length > 0) {
            // 拖放文件不信任 accept 属性，单独校验扩展名与大小
            const ext = `.${(files[0].name.split('.').pop() || '').toLowerCase()}`;
            if (!ALLOWED_EXTENSIONS.includes(ext)) {
              messageApi.error(`不支持的文件类型: ${ext}`);
              return;
            }
            handleUpload(files[0]);
          }
        }}
      >
        <UploadCloudIcon size={32} />
        <span className={styles.upText}>
          {uploading ? '正在上传...' : '点击或拖拽文件到此处上传'}
        </span>
        <span className={styles.upHint}>
          支持 PDF、Word、Markdown、HTML 格式，单文件最大 10MB
        </span>
      </div>
      {uploading && (
        <div style={{ marginTop: 12, marginBottom: 12 }}>
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              marginBottom: 8,
            }}
          >
            <span style={{ fontSize: 13, fontWeight: 500 }}>
              正在上传：{uploadFileName}
            </span>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
              <span
                style={{
                  fontSize: 13,
                  color: 'var(--db-primary)',
                  fontWeight: 600,
                }}
              >
                {uploadProgress}%
              </span>
              <button
                type="button"
                onClick={handleCancelUpload}
                style={{
                  height: 24,
                  padding: '0 10px',
                  border: '1px solid #ef4444',
                  borderRadius: 999,
                  background: 'transparent',
                  color: '#ef4444',
                  font: '500 11px/1 sans-serif',
                  cursor: 'pointer',
                }}
              >
                取消
              </button>
            </div>
          </div>
          <ProgressBar pct={uploadProgress} />
        </div>
      )}
      {/* ── 统计区 ── */}
      {stats && (
        <div className={styles.statGrid}>
          {[
            ['文档总数', stats.total],
            ['已索引', stats.indexed],
            ['总大小', stats.total_size_label],
            ['文件类型', stats.by_type.length],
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
      {/* ── 检索测试区 ── */}
      <div className={styles.searchPanel}>
        <h3 className={styles.searchTitle}>检索测试</h3>
        <p className={styles.searchDesc}>
          输入问题，检索知识库中最相关的文档片段
        </p>
        <div className={styles.searchBar}>
          <input
            className={styles.searchInput}
            type="text"
            placeholder="输入问题，如：如何配置模型网关？"
            value={ragQuery}
            onChange={(e) => setRagQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') handleRagSearch();
            }}
          />
          <PrimaryButton onClick={handleRagSearch} disabled={ragLoading}>
            {ragLoading ? '检索中...' : '测试检索'}
          </PrimaryButton>
        </div>
        {renderSearchResults()}
      </div>
      {/* ── 筛选/搜索/排序栏 ── */}
      <div className={styles.fBar}>
        <div className={styles.fSearch}>
          {
            <SvgIcon width={15} height={15} strokeWidth={1.8}>
              <circle cx="11" cy="11" r="7" />
              <path d="m20 20-3.5-3.5" />
            </SvgIcon>
          }
          <input
            className={styles.fInput}
            type="text"
            placeholder="搜索文档..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <select
          value={collectionFilter}
          onChange={(e) => {
            setCollectionFilter(e.target.value);
            setPage(1);
          }}
          title="按集合筛选文档"
          style={{
            height: 30,
            border: '1px solid var(--db-border)',
            borderRadius: 8,
            padding: '0 8px',
            font: '12px sans-serif',
            background: 'var(--db-card)',
            color: 'var(--db-fg)',
            outline: 'none',
            cursor: 'pointer',
          }}
        >
          <option value="all">全部集合</option>
          {collections.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
        <div className={styles.fChips}>
          {[
            ['all', '全部'],
            ['pdf', 'PDF'],
            ['docx', 'Word'],
            ['md', 'Markdown'],
            ['html', 'HTML'],
          ].map(([k, l]) => (
            <button
              key={k as string}
              type="button"
              className={`${styles.fChip}${typeFilter === (k as string) ? ` ${styles.fChipA}` : ''}`}
              onClick={() => setTypeFilter(k as string)}
            >
              {l}
            </button>
          ))}
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <span style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
            排序
          </span>
          <select
            style={{
              height: 30,
              border: '1px solid var(--db-border)',
              borderRadius: 8,
              padding: '0 8px',
              font: '12px sans-serif',
              background: 'var(--db-card)',
              color: 'var(--db-fg)',
              outline: 'none',
            }}
            value={`${sortBy}:${sortOrder}`}
            onChange={(e) => {
              const [sb, so] = e.target.value.split(':');
              setSortBy(sb);
              setSortOrder(so);
            }}
          >
            <option value="created_at:desc">最新优先</option>
            <option value="created_at:asc">最早优先</option>
            <option value="filename:asc">名称 A-Z</option>
            <option value="filename:desc">名称 Z-A</option>
            <option value="file_size:desc">大小降序</option>
          </select>
        </div>
      </div>
      {/* ── 文档列表 ── */}
      <Panel>
        <table className={styles.table}>
          <thead>
            <tr>
              <th className={styles.th}>编号</th>
              <th className={styles.th}>文件名</th>
              <th className={styles.th}>类型</th>
              <th className={styles.th}>大小</th>
              <th className={styles.th}>分块数</th>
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
              <LoadingRow colSpan={8} tdClassName={styles.td} />
            ) : docs.length === 0 ? (
              <EmptyRow
                colSpan={8}
                label="暂无文档，请上传"
                tdClassName={styles.td}
              />
            ) : (
              docs.map((d) => {
                const color = C.c1;
                const statusMeta =
                  DOC_STATUS_META[d.status] || DOC_STATUS_FALLBACK;
                return (
                  <tr key={d.id} className={styles.tr}>
                    <td className={styles.td}>
                      <CodeCell value={d.code} />
                    </td>
                    <td className={styles.td}>
                      <span className={styles.name}>
                        <span
                          className={styles.ic}
                          style={{
                            background: `linear-gradient(135deg,${color},${C.c4})`,
                          }}
                        >
                          {d.filename?.[0]?.toUpperCase() || 'D'}
                        </span>
                        {d.filename}
                      </span>
                    </td>
                    <td className={`${styles.td} ${styles.dim}`}>
                      {d.file_type || '—'}
                    </td>
                    <td className={styles.td}>
                      {d.file_size
                        ? `${(d.file_size / 1024).toFixed(1)} KB`
                        : '—'}
                    </td>
                    <td className={styles.td}>{d.chunks_total ?? '—'}</td>
                    <td className={styles.td} style={{ whiteSpace: 'nowrap' }}>
                      <Chip
                        tone={statusMeta.tone}
                        title={d.error_message || undefined}
                      >
                        {statusMeta.label}
                      </Chip>
                    </td>
                    <td className={`${styles.td} ${styles.dim}`}>
                      {d.updated_at?.slice(0, 10) ||
                        d.created_at?.slice(0, 10) ||
                        '—'}
                    </td>
                    <td className={styles.td} style={{ whiteSpace: 'nowrap' }}>
                      <div className={styles.act}>
                        <button
                          type="button"
                          className={styles.actBtn}
                          onClick={() => openDrawer(d.id)}
                        >
                          预览
                        </button>
                        <button
                          type="button"
                          className={styles.actBtnDim}
                          onClick={() => handleReindex(d.id)}
                        >
                          重新索引
                        </button>
                        <button
                          type="button"
                          className={styles.actBtnDim}
                          onClick={() => handleDownload(d.id, d.filename)}
                        >
                          下载
                        </button>
                        <button
                          type="button"
                          className={styles.actBtnDel}
                          onClick={() => handleDelete(d.id)}
                        >
                          删除
                        </button>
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

      {/* ── 文档预览弹窗 ── */}
      {drawer && (
        <ModalShell
          open
          onClose={() => setDrawer(null)}
          title="文档预览"
          width="min(520px,calc(100vw - 32px))"
          footer={
            <>
              <button
                type="button"
                style={{
                  flex: 1,
                  height: 36,
                  border: '1px solid var(--db-border)',
                  borderRadius: 999,
                  background: 'var(--db-card)',
                  color: 'var(--db-fg)',
                  font: `${ButtonTokens.font} ${FONT_FAMILY}`,
                  cursor: 'pointer',
                }}
                onClick={() => handleReindex(drawer)}
              >
                重新索引
              </button>
              <button
                type="button"
                onClick={() => handleDelete(drawer)}
                style={{
                  flex: 1,
                  height: 36,
                  border: 'none',
                  borderRadius: 999,
                  background: '#ef4444',
                  color: '#fff',
                  font: `${ButtonTokens.font} ${FONT_FAMILY}`,
                  cursor: 'pointer',
                }}
              >
                删除文档
              </button>
            </>
          }
        >
          <div style={{ marginBottom: 24 }}>
            <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 14 }}>
              文件信息
            </div>
            <div className={styles.detailGrid}>
              {detail ? (
                [
                  ['文件名', detail.filename],
                  ['类型', detail.file_type],
                  [
                    '大小',
                    detail.file_size
                      ? `${(detail.file_size / 1024).toFixed(1)} KB`
                      : '—',
                  ],
                  ['状态', detail.status],
                  ['更新时间', detail.updated_at?.slice(0, 10) || '—'],
                ].map(([k, v]: string[]) => (
                  <div key={k}>
                    <div style={{ fontSize: 12, color: '#7f8d9f' }}>{k}</div>
                    <div
                      style={{
                        fontSize: 13,
                        fontWeight: 500,
                        marginTop: 4,
                      }}
                    >
                      {v}
                    </div>
                  </div>
                ))
              ) : (
                <div style={{ gridColumn: '1 / -1', color: '#7f8d9f' }}>
                  加载中...
                </div>
              )}
            </div>
          </div>
          <div style={{ marginBottom: 24 }}>
            <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 14 }}>
              内容预览
            </div>
            <div
              style={{
                background: '#eff1f4',
                borderRadius: 10,
                padding: 16,
                font: '14px/1.7 JetBrains Mono,monospace',
                whiteSpace: 'pre-wrap',
                maxHeight: 300,
                overflowY: 'auto',
                color: '#0e1115',
              }}
            >
              {detail?.content || '暂无内容预览'}
            </div>
          </div>
          <div>
            <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 14 }}>
              分块预览
              {!chunksLoading && !chunksError && chunks.length > 0 && (
                <span
                  style={{
                    fontSize: 12,
                    fontWeight: 400,
                    color: '#7f8d9f',
                    marginLeft: 8,
                  }}
                >
                  共 {chunks.length} 块，每块最大 512 字符
                </span>
              )}
            </div>
            {chunksLoading ? (
              <div
                style={{
                  fontSize: 13,
                  color: '#7f8d9f',
                  padding: 16,
                  background: '#eff1f4',
                  borderRadius: 10,
                }}
              >
                加载中...
              </div>
            ) : chunksError ? (
              <div style={{ fontSize: 13, color: '#ef4444', padding: 16 }}>
                {chunksError}
              </div>
            ) : chunks.length === 0 ? (
              <div
                style={{
                  fontSize: 13,
                  color: '#7f8d9f',
                  padding: 16,
                  background: '#eff1f4',
                  borderRadius: 10,
                }}
              >
                文档无内容可分块
              </div>
            ) : (
              <div
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 10,
                }}
              >
                {chunks.map((c) => (
                  <div
                    key={c.index}
                    style={{
                      border: '1px solid var(--db-border)',
                      borderRadius: 10,
                      overflow: 'hidden',
                    }}
                  >
                    <div
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        padding: '8px 12px',
                        background: 'var(--db-muted)',
                        fontSize: 12,
                        color: 'var(--db-muted-fg)',
                      }}
                    >
                      <span>块 #{c.index + 1}</span>
                      <span>{c.char_count} 字符</span>
                    </div>
                    <div
                      style={{
                        padding: 12,
                        font: '13px/1.7 JetBrains Mono,monospace',
                        whiteSpace: 'pre-wrap',
                        wordBreak: 'break-word',
                        maxHeight: 160,
                        overflowY: 'auto',
                        color: '#0e1115',
                      }}
                    >
                      {c.text}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </ModalShell>
      )}
      {/* ── 上传向导弹窗（5 步流程 + 结果/验证） ── */}
      {showWizard && (
        <ModalShell
          open
          onClose={closeWizard}
          title="上传文档向导"
          width="min(640px,calc(100vw - 32px))"
          maxHeight="92vh"
          bodyStyle={{ minHeight: 'min(52vh, 460px)' }}
          footer={
            <>
              {wizardStep < 5 && (
                <OutlineButton
                  onClick={handleWizardPrev}
                  disabled={wizardStep === 1 || wizardUploading}
                  style={{
                    opacity: wizardStep === 1 || wizardUploading ? 0.5 : 1,
                    cursor:
                      wizardStep === 1 || wizardUploading
                        ? 'not-allowed'
                        : 'pointer',
                  }}
                >
                  上一步
                </OutlineButton>
              )}
              <div style={{ flex: 1 }} />
              {wizardStep < 4 && (
                <PrimaryButton onClick={handleWizardNext}>下一步</PrimaryButton>
              )}
              {wizardStep === 4 && !wizardUploading && (
                <PrimaryButton
                  onClick={wizardReindex ? runWizardReindex : runWizardUpload}
                >
                  {wizardReindex ? '重新索引' : '开始索引'}
                </PrimaryButton>
              )}
              {wizardStep === 4 && wizardUploading && (
                <PrimaryButton
                  disabled
                  style={{ opacity: 0.6, cursor: 'not-allowed' }}
                >
                  正在索引...
                </PrimaryButton>
              )}
              {wizardStep === 5 && (
                <PrimaryButton onClick={finishWizard}>完成</PrimaryButton>
              )}
            </>
          }
        >
          <div className={styles.wizSteps}>
            {WIZARD_STEPS.map((label, i) => {
              const stepNo = i + 1;
              const active = stepNo === wizardStep;
              const done = stepNo < wizardStep;
              return (
                <React.Fragment key={label}>
                  {i > 0 && <span className={styles.wizLine} />}
                  <div
                    className={`${styles.wizStep}${active ? ` ${styles.wizStepOn}` : ''}`}
                  >
                    <span
                      className={`${styles.wizStepDot}${
                        active
                          ? ` ${styles.wizStepDotOn}`
                          : done
                            ? ` ${styles.wizStepDotDone}`
                            : ''
                      }`}
                    >
                      {done ? '✓' : stepNo}
                    </span>
                    {label}
                  </div>
                </React.Fragment>
              );
            })}
          </div>

          {wizardStep === 1 && (
            <div>
              <label className={styles.wizLabel} htmlFor="wizardCollection">
                选择上传集合
              </label>
              <select
                id="wizardCollection"
                className={styles.wizSelect}
                value={uploadCollection}
                onChange={(e) => setUploadCollection(e.target.value)}
              >
                <option value="">未分组</option>
                {collections.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                    {typeof c.doc_count === 'number' ? ` (${c.doc_count})` : ''}
                  </option>
                ))}
              </select>
              <p className={styles.wizHint} style={{ marginTop: 12 }}>
                未选择集合时，文档归入「未分组」；检索时可按集合限定范围。
              </p>
            </div>
          )}

          {wizardStep === 2 && (
            <div>
              <div
                className={`${styles.wizDrop}${wizardDropActive ? ` ${styles.wizDropActive}` : ''}`}
                onClick={() => wizardFileInputRef.current?.click()}
                onDragOver={(e) => {
                  e.preventDefault();
                  setWizardDropActive(true);
                }}
                onDragLeave={(e) => {
                  e.preventDefault();
                  setWizardDropActive(false);
                }}
                onDrop={(e) => {
                  e.preventDefault();
                  setWizardDropActive(false);
                  addWizardFiles(Array.from(e.dataTransfer.files));
                }}
              >
                <UploadCloudIcon />
                <span style={{ fontSize: 13, fontWeight: 500 }}>
                  点击选择或拖拽多个文件到此处
                </span>
                <span className={styles.wizHint}>
                  支持 PDF / Word / Markdown / HTML / JSON / CSV，单文件最大
                  10MB
                </span>
              </div>
              <input
                ref={wizardFileInputRef}
                type="file"
                multiple
                accept={ALLOWED_EXTENSIONS.join(',')}
                style={{ display: 'none' }}
                onChange={(e) => {
                  addWizardFiles(Array.from(e.target.files || []));
                  e.target.value = '';
                }}
              />
              {wizardFiles.length === 0 ? (
                <p className={styles.wizHint} style={{ marginTop: 14 }}>
                  尚未选择文件
                </p>
              ) : (
                <div
                  style={{
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 8,
                    marginTop: 14,
                  }}
                >
                  {wizardFiles.map((file, i) => (
                    <div key={`${file.name}-${file.size}-${file.lastModified}`}>
                      <div className={styles.wizFile}>
                        <span
                          className={styles.wizFileIcon}
                          style={{
                            background: `linear-gradient(135deg,${C.c1},${C.c4})`,
                          }}
                        >
                          {file.name[0]?.toUpperCase() || 'F'}
                        </span>
                        <span className={styles.wizFileName}>{file.name}</span>
                        <span className={styles.wizFileMeta}>
                          {(file.size / 1024).toFixed(1)} KB
                        </span>
                        <button
                          type="button"
                          className={styles.actBtnDim}
                          onClick={() => toggleFilePreview(i)}
                        >
                          {expandedPreviewIndex === i ? '收起' : '预览'}
                        </button>
                        <button
                          type="button"
                          className={styles.wizFileRemove}
                          title="移除"
                          onClick={() => removeWizardFile(i)}
                        >
                          <SvgIcon width={13} height={13} strokeWidth={2}>
                            <line x1="18" y1="6" x2="6" y2="18" />
                            <line x1="6" y1="6" x2="18" y2="18" />
                          </SvgIcon>
                        </button>
                      </div>
                      {expandedPreviewIndex === i && (
                        <div
                          style={{
                            border: '1px solid var(--db-border)',
                            borderRadius: 10,
                            padding: 10,
                            marginTop: 6,
                            background: 'var(--db-bg)',
                          }}
                        >
                          {renderInlineFilePreview(file)}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {wizardStep === 3 && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
              <div>
                <div className={styles.wizLabel}>类型预设</div>
                <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                  {CHUNK_PRESETS.map((preset) => {
                    const active =
                      wizardChunkSize === preset.size &&
                      wizardChunkOverlap === preset.overlap;
                    return (
                      <button
                        key={preset.label}
                        type="button"
                        className={`${styles.fChip}${active ? ` ${styles.fChipA}` : ''}`}
                        onClick={() => {
                          setWizardChunkSize(preset.size);
                          setWizardChunkOverlap(preset.overlap);
                        }}
                      >
                        {preset.label} {preset.size}/{preset.overlap}
                      </button>
                    );
                  })}
                </div>
              </div>
              <div>
                <label className={styles.wizLabel} htmlFor="wizardChunkSize">
                  切块大小（字符，64-8192）
                </label>
                <input
                  id="wizardChunkSize"
                  type="number"
                  min={64}
                  max={8192}
                  className={styles.wizInput}
                  value={wizardChunkSize}
                  onChange={(e) => setWizardChunkSize(Number(e.target.value))}
                />
                {!chunkSizeOk && (
                  <div className={styles.wizError}>
                    切块大小需在 64-8192 之间
                  </div>
                )}
              </div>
              <div>
                <label className={styles.wizLabel} htmlFor="wizardChunkOverlap">
                  重叠大小（字符，0-4096）
                </label>
                <input
                  id="wizardChunkOverlap"
                  type="number"
                  min={0}
                  max={4096}
                  className={styles.wizInput}
                  value={wizardChunkOverlap}
                  onChange={(e) =>
                    setWizardChunkOverlap(Number(e.target.value))
                  }
                />
                {!chunkOverlapOk && (
                  <div className={styles.wizError}>
                    重叠大小需在 0-4096 之间
                  </div>
                )}
                {chunkSizeOk &&
                  chunkOverlapOk &&
                  wizardChunkOverlap >= wizardChunkSize && (
                    <div className={styles.wizError}>
                      重叠大小必须小于切块大小
                    </div>
                  )}
              </div>
              <div className={styles.wizHint}>
                切块大小 = 每个分块的字符数；重叠 =
                相邻分块间重复的字符，用于保持上下文连续。重叠必须小于块大小。
              </div>
              <div>
                <div className={styles.wizLabel}>分块预览</div>
                {wizardPreviewLoading ? (
                  <div className={styles.wizHint}>正在预览...</div>
                ) : wizardPreviewError ? (
                  <div className={styles.wizError}>{wizardPreviewError}</div>
                ) : wizardPreview ? (
                  <div
                    style={{
                      display: 'flex',
                      flexDirection: 'column',
                      gap: 8,
                    }}
                  >
                    <div className={styles.wizHint}>
                      将切成 <b>{wizardPreview.total}</b> 块
                      {wizardFiles.length > 1 && '（预览基于第 1 个文件）'}
                    </div>
                    {wizardPreview.chunks.slice(0, 3).map((chunk) => (
                      <div key={chunk.index} className={styles.searchItem}>
                        <div className={styles.searchItemHead}>
                          <span className={styles.searchDocName}>
                            块 #{chunk.index + 1}
                          </span>
                          <span className={styles.searchScore}>
                            {chunk.char_count} 字符
                          </span>
                        </div>
                        <div className={styles.searchContent}>
                          {chunk.text.slice(0, 120)}
                        </div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className={styles.wizHint}>
                    请先在步骤2选择文件后预览切块效果
                  </div>
                )}
              </div>
            </div>
          )}

          {wizardStep === 4 &&
            (wizardUploading ? (
              <div
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 14,
                }}
              >
                <div className={styles.wizHint}>
                  {wizardReindex
                    ? `正在重新索引第 ${wizardCurrentIndex + 1}/${wizardDocIds.length} 个文档`
                    : `正在上传第 ${wizardCurrentIndex + 1}/${wizardFiles.length} 个文件：${wizardFiles[wizardCurrentIndex]?.name || ''}`}
                </div>
                {wizardPhase === 'uploading' ? (
                  <ProgressBar pct={wizardProgress} />
                ) : (
                  <div className={styles.wizHint}>
                    正在索引：已切 {wizardChunksTotal} 块 · 已嵌入{' '}
                    {wizardChunksIndexed} 块
                  </div>
                )}
                <div className={styles.wizHint}>
                  成功 {wizardSuccess} · 失败 {wizardFail}
                </div>
              </div>
            ) : (
              <div
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 12,
                }}
              >
                {wizardReindex ? (
                  <div className={styles.wizHint}>
                    将以新参数重新索引 {wizardDocIds.length}{' '}
                    个已上传文档，点击下方「重新索引」启动。
                  </div>
                ) : (
                  <div className={styles.wizHint}>
                    将上传 {wizardFiles.length} 个文件到「
                    {uploadCollectionName || '未分组'}
                    」，点击下方「开始索引」启动。
                  </div>
                )}
                <div className={styles.wizHint}>
                  切块大小：{wizardChunkSize} 字符 · 重叠：
                  {wizardChunkOverlap} 字符
                </div>
              </div>
            ))}

          {wizardStep === 5 && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
              <div className={styles.searchPanel} style={{ padding: 14 }}>
                <h4 className={styles.searchTitle}>索引结果</h4>
                <div className={styles.wizHint} style={{ marginBottom: 10 }}>
                  成功 {wizardOkCount} · 处理中{' '}
                  {wizardDocResults.filter((r) => r.timedOut).length} · 失败{' '}
                  {wizardDocResults.filter((r) => !r.ok && !r.timedOut).length}
                </div>
                <div
                  style={{
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 8,
                  }}
                >
                  {wizardDocResults.map((r) => (
                    <div key={r.id || r.name} className={styles.wizFile}>
                      <span
                        className={styles.wizFileIcon}
                        style={{
                          background: r.ok
                            ? 'var(--db-chart2)'
                            : r.timedOut
                              ? 'var(--db-chart1)'
                              : 'var(--db-destructive)',
                        }}
                      >
                        {r.name[0]?.toUpperCase() || 'D'}
                      </span>
                      <span className={styles.wizFileName}>{r.name}</span>
                      <span className={styles.wizFileMeta}>
                        {r.ok
                          ? '已索引'
                          : r.timedOut
                            ? '仍在处理中'
                            : r.id
                              ? '索引失败'
                              : '上传失败'}
                      </span>
                      {!r.ok && r.id && (
                        <button
                          type="button"
                          className={styles.actBtn}
                          disabled={wizardRetryingId !== null}
                          onClick={() => handleWizardRetry(r.id)}
                        >
                          {wizardRetryingId === r.id ? '重试中...' : '重试'}
                        </button>
                      )}
                    </div>
                  ))}
                </div>
                <OutlineButton
                  style={{ marginTop: 12 }}
                  onClick={handleWizardTune}
                >
                  调整切块参数
                </OutlineButton>
              </div>
              <div className={styles.searchPanel} style={{ padding: 14 }}>
                <h4 className={styles.searchTitle}>验证检索</h4>
                <p className={styles.searchDesc}>
                  输入问题验证刚上传的文档能否被检索到，或批量测试预设问题。
                </p>
                <div className={styles.searchBar}>
                  <input
                    className={styles.searchInput}
                    type="text"
                    placeholder="输入问题，如：如何配置模型网关？"
                    value={ragQuery}
                    onChange={(e) => setRagQuery(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter')
                        runRagSearch(uploadCollection || undefined);
                    }}
                  />
                  <PrimaryButton
                    onClick={() => runRagSearch(uploadCollection || undefined)}
                    disabled={ragLoading || wizardTesting}
                  >
                    {ragLoading ? '检索中...' : '验证检索'}
                  </PrimaryButton>
                </div>
                {renderSearchResults()}
                <div
                  style={{
                    marginTop: 14,
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 10,
                  }}
                >
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: 8,
                      flexWrap: 'wrap',
                    }}
                  >
                    <span className={styles.wizHint}>预设问题：</span>
                    {WIZARD_TEST_QUESTIONS.map((query) => (
                      <button
                        key={query}
                        type="button"
                        className={styles.fChip}
                        disabled={wizardTesting}
                        onClick={() => runWizardTest(query)}
                      >
                        {query}
                      </button>
                    ))}
                    <OutlineButton
                      disabled={wizardTesting}
                      onClick={runAllWizardTests}
                    >
                      {wizardTesting ? '测试中...' : '全部测试'}
                    </OutlineButton>
                  </div>
                  {wizardTestResults.map((test) => (
                    <div
                      key={test.query}
                      style={{
                        display: 'flex',
                        flexDirection: 'column',
                        gap: 6,
                      }}
                    >
                      <div className={styles.wizHint}>问题：{test.query}</div>
                      {renderSearchResultList(
                        test.results,
                        test.loading,
                        test.error ? '检索失败，请检查后端服务' : '',
                      )}
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}
        </ModalShell>
      )}

      {/* ── 新建集合 + 授权外部主体 ── */}
      <ModalShell
        open={showCreateCol}
        onClose={() => {
          if (!creatingCol) setShowCreateCol(false);
        }}
        title="新建知识库集合"
        width="min(640px,calc(100vw - 32px))"
        bodyStyle={{ padding: '30px 38px 34px' }}
        footer={
          <>
            <OutlineButton
              disabled={creatingCol}
              onClick={() => setShowCreateCol(false)}
            >
              取消
            </OutlineButton>
            <PrimaryButton
              disabled={creatingCol}
              onClick={handleCreateColSubmit}
            >
              {creatingCol ? '创建中...' : '创建'}
            </PrimaryButton>
          </>
        }
      >
        <div
          style={{
            display: 'flex',
            flexDirection: 'column',
            gap: 16,
            paddingBottom: 6,
          }}
        >
          <div
            style={{
              fontSize: 13,
              color: 'var(--db-muted-fg)',
              lineHeight: 1.6,
            }}
          >
            集合用于给文档分组，检索时可限定范围。
          </div>
          <input
            value={newColName}
            onChange={(e) => setNewColName(e.target.value)}
            placeholder="集合名称（必填）"
            style={{
              height: 42,
              padding: '0 14px',
              border: '1px solid var(--db-border)',
              borderRadius: 10,
              fontSize: 14,
              color: 'var(--db-fg)',
              background: 'var(--db-card)',
              outline: 'none',
              boxSizing: 'border-box',
            }}
          />
          <textarea
            value={newColDesc}
            onChange={(e) => setNewColDesc(e.target.value)}
            placeholder="描述（可选）"
            rows={3}
            style={{
              padding: '10px 14px',
              border: '1px solid var(--db-border)',
              borderRadius: 10,
              fontSize: 14,
              color: 'var(--db-fg)',
              background: 'var(--db-card)',
              outline: 'none',
              boxSizing: 'border-box',
              resize: 'vertical',
              lineHeight: 1.6,
              fontFamily: 'inherit',
            }}
          />
        </div>
        <div
          style={{
            margin: '20px 0 12px',
            paddingTop: 16,
            borderTop: '1px solid var(--db-border)',
          }}
        >
          <div style={{ fontSize: 13, fontWeight: 600 }}>授权外部主体</div>
          <div
            style={{ fontSize: 13, color: 'var(--db-muted-fg)', marginTop: 6 }}
          >
            勾选后，对应 API Key / Agent SA 仅可检索该集合内文档。
          </div>
        </div>
        <AccessGrantPanel
          principals={accessPrincipals}
          loading={accessPrincipalsLoading}
          granted={accessGranted}
          onToggle={toggleAccessGrant}
        />
      </ModalShell>

      {/* ── 集合授权管理：存量集合逐行操作，授权可检索的 API Key / Agent SA ── */}
      <ModalShell
        open={showManageAccess}
        onClose={() => {
          if (!manageSaving) setShowManageAccess(false);
        }}
        title="集合授权管理"
        width="min(560px,calc(100vw - 32px))"
        footer={
          <>
            <OutlineButton
              disabled={manageSaving}
              onClick={() => setShowManageAccess(false)}
            >
              关闭
            </OutlineButton>
            <PrimaryButton
              disabled={!manageCol || manageSaving}
              onClick={handleSaveManageAccess}
            >
              {manageSaving ? '保存中...' : '保存授权'}
            </PrimaryButton>
          </>
        }
      >
        <div
          style={{
            fontSize: 12,
            color: 'var(--db-muted-fg)',
            marginBottom: 10,
          }}
        >
          选择集合后管理其对外部主体的检索授权。
        </div>
        <div
          style={{
            display: 'flex',
            flexDirection: 'column',
            gap: 4,
            maxHeight: 180,
            overflowY: 'auto',
            paddingRight: 4,
            marginBottom: manageCol ? 14 : 0,
          }}
        >
          {collections.length === 0 ? (
            <div
              style={{
                fontSize: 12,
                color: 'var(--db-muted-fg)',
                padding: '8px 2px',
              }}
            >
              暂无集合，请先新建。
            </div>
          ) : (
            collections.map((col) => {
              const selected = manageCol?.id === col.id;
              return (
                <button
                  key={col.id}
                  type="button"
                  onClick={() => handleSelectManageCol(col)}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 10,
                    width: '100%',
                    padding: '8px 10px',
                    border: '1px solid',
                    borderColor: selected
                      ? 'var(--db-primary)'
                      : 'var(--db-border)',
                    borderRadius: 8,
                    background: selected
                      ? 'color-mix(in srgb, var(--db-primary) 8%, transparent)'
                      : 'var(--db-card)',
                    color: 'var(--db-fg)',
                    fontSize: 13,
                    cursor: 'pointer',
                    textAlign: 'left',
                  }}
                >
                  <span
                    style={{
                      flex: 1,
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                      whiteSpace: 'nowrap',
                    }}
                  >
                    {col.name}
                  </span>
                  <span
                    style={{
                      fontSize: 11,
                      color: 'var(--db-muted-fg)',
                      flexShrink: 0,
                    }}
                  >
                    {typeof col.doc_count === 'number'
                      ? `${col.doc_count} 篇 · `
                      : ''}
                    {selected ? '编辑授权中' : '点击管理授权'}
                  </span>
                </button>
              );
            })
          )}
        </div>
        {manageCol && (
          <div
            style={{
              paddingTop: 12,
              borderTop: '1px solid var(--db-border)',
            }}
          >
            <div style={{ fontSize: 13, fontWeight: 600 }}>
              「{manageCol.name}」的检索授权
            </div>
            <div
              style={{
                fontSize: 12,
                color: 'var(--db-muted-fg)',
                marginTop: 4,
                marginBottom: 10,
              }}
            >
              勾选后，对应 API Key / Agent SA 仅可检索该集合内文档。
            </div>
            {manageAccessLoading ? (
              <div
                style={{
                  fontSize: 12,
                  color: 'var(--db-muted-fg)',
                  padding: '8px 2px',
                }}
              >
                读取现有授权...
              </div>
            ) : (
              <AccessGrantPanel
                principals={accessPrincipals}
                loading={accessPrincipalsLoading}
                granted={manageGranted}
                onToggle={toggleManageGrant}
              />
            )}
          </div>
        )}
      </ModalShell>
    </>
  );
};
export default DocumentsPage;
