/** 提示词 —— 系统提示 / 示例对 / 工具指令模板 CRUD + 类型筛选/搜索 + YAML 导入导出。路由: /prompts */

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
import PaginationBar from '@/components/PaginationBar';
import { useAppMessage, useAppModal } from '@/infra/useAppMessage';
import { ButtonTokens, FONT_FAMILY, TableTokens } from '@/styles/form-tokens';
import { triggerDownload } from '@/utils/format';
import type { PromptItem } from './service';
import {
  createPrompt,
  deletePrompt,
  fetchPrompt,
  fetchPrompts,
  importPrompts,
  togglePrompt,
  updatePrompt,
} from './service';

const useStyles = createStyles(({ css }) => ({
  /* ── 综合搜索框（header 工具条，对齐 agents/skills 页同款胶囊搜索框） ── */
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
  /* ── Tab 栏 ── */
  tabBar: css`display:flex;align-items:center;gap:0;margin-bottom:20px;border-bottom:2px solid var(--db-border);`,
  tabItem: css`padding:10px 18px;font:500 13px/1 ${FONT_FAMILY};color:var(--db-muted-fg);border:0;border-bottom:2px solid transparent;background:transparent;cursor:pointer;transition:color .14s,border-color .14s;margin-bottom:-2px;&:hover{border-bottom-color:color-mix(in srgb,var(--db-primary) 30%,transparent);}`,
  tabActive: css`color:var(--db-primary);border-bottom-color:var(--db-primary);font-weight:600;&:hover{color:var(--db-primary);border-bottom-color:var(--db-primary);}`,
  table: css`width:100%;border-collapse:collapse;@media(max-width:860px){min-width:760px;}`,
  th: css`text-align:left;font:600 ${TableTokens.thFont}/1 ${FONT_FAMILY};color:var(--db-muted-fg);padding:12px 16px;border-bottom:1px solid var(--db-border);`,
  td: css`padding:${TableTokens.tdPadding};border-bottom:1px solid color-mix(in srgb,var(--db-border) 60%,transparent);font-size:${TableTokens.tdFont};height:${TableTokens.tdHeight};`,
  tr: css`transition:background .12s;cursor:pointer;&:hover{background:${TableTokens.rowHoverBg};}`,
  dim: css`color:var(--db-muted-fg);`,
  acts: css`display:flex;gap:4px;`,
  actBtn: css`border:0;background:transparent;color:var(--db-primary);font:500 13px/1 ${FONT_FAMILY};cursor:pointer;padding:4px 8px;border-radius:6px;transition:background .12s;&:hover{background:color-mix(in srgb,var(--db-primary) 10%,transparent);}`,
  actBtnDel: css`border:0;background:transparent;color:#ef4444;font:500 13px/1 ${FONT_FAMILY};cursor:pointer;padding:4px 8px;border-radius:6px;transition:background .12s;&:hover{background:color-mix(in srgb,#ef4444 10%,transparent);}`,
  actBtnDim: css`border:0;background:transparent;color:var(--db-muted-fg);font:500 13px/1 ${FONT_FAMILY};cursor:pointer;padding:4px 8px;border-radius:6px;transition:background .12s,color .12s;&:hover{background:var(--db-muted);color:var(--db-fg);}`,
  bottom: css`display:flex;gap:20px;align-items:flex-start;`,
  pre: css`margin:0;font:14px/1.7 'JetBrains Mono',monospace;white-space:pre-wrap;word-break:break-word;`,
}));

const PAGE_SIZE = 10;

const PromptsPage: React.FC = () => {
  const { styles } = useStyles();
  const messageApi = useAppMessage();
  const modal = useAppModal();
  /** prompts 为当页 items（服务端分页），total/totalPages 由后端 total/total_pages 回填 */
  const [prompts, setPrompts] = useState<PromptItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [totalPages, setTotalPages] = useState(1);
  const [totalItems, setTotalItems] = useState(0);

  // ── 编辑表单状态 ──
  const [showEditor, setShowEditor] = useState(false);
  const [editName, setEditName] = useState('');
  const [editDesc, setEditDesc] = useState('');
  const [editVer, setEditVer] = useState('1.0');
  const [editSystem, setEditSystem] = useState('');
  const [editVars, setEditVars] = useState<
    Array<{ name: string; type: string }>
  >([]);
  const [editType, setEditType] = useState('system');
  const [isEditing, setIsEditing] = useState(false);
  const [editOrigName, setEditOrigName] = useState('');
  const [editShots, setEditShots] = useState<
    Array<{ user: string; assistant: string }>
  >([]);

  // ── 导入状态 ──
  const [showImport, setShowImport] = useState(false);
  const [typeFilter, setTypeFilter] = useState<string>('all');
  const [keyword, setKeyword] = useState('');
  const [importYaml, setImportYaml] = useState('');

  const [page, setPage] = useState(1);

  // ── 数据加载：服务端过滤 + 分页，tab/搜索/页码变化触发重拉 ──
  const load = useCallback(async () => {
    setLoading(true);
    try {
      const result = await fetchPrompts({
        q: keyword.trim() || undefined,
        type: typeFilter === 'all' ? undefined : typeFilter,
        page,
        page_size: PAGE_SIZE,
      });
      setPrompts(result.templates || []);
      setTotalItems(result.total ?? 0);
      setTotalPages(result.total_pages ?? 1);
    } catch {
      /* ignore */
    }
    setLoading(false);
  }, [typeFilter, keyword, page]);

  useEffect(() => {
    load();
  }, [load]);

  const openCreate = () => {
    setIsEditing(false);
    setEditOrigName('');
    setEditName('');
    setEditDesc('');
    setEditVer('1.0');
    setEditSystem('');
    setEditVars([]);
    setEditShots([]);
    setEditType('system');
    setShowEditor(true);
  };

  /** 编辑：拉取详情回填表单；few_shots 直接透传，variables 兼容旧字符串数组归一化为对象。 */
  const openEdit = async (name: string) => {
    try {
      const detail = await fetchPrompt(name);
      setIsEditing(true);
      setEditOrigName(name);
      setEditName(detail.name || name);
      setEditDesc(detail.description || '');
      setEditVer(detail.version || '1.0');
      setEditType(detail.type || 'system');
      setEditSystem(detail.system || '');
      // 回填 few_shots：避免编辑保存时被写死 [] 清空
      setEditShots(detail.few_shots || []);
      // 归一化变量：兼容旧字符串数组，统一为 {name, type} 对象数组
      setEditVars(
        (detail.variables || []).map((v: any) =>
          typeof v === 'string'
            ? { name: v, type: 'string' }
            : { name: v?.name || '', type: v?.type || 'string' },
        ),
      );
      setShowEditor(true);
    } catch {
      messageApi.error('加载模板失败');
    }
  };

  /** 保存：必填（名称 + 系统提示）校验后按编辑/新建分流提交，成功刷新列表。 */
  const handleSave = async () => {
    if (!editName.trim()) {
      messageApi.warning('请填写模板名称');
      return;
    }
    if (!editSystem.trim()) {
      messageApi.warning('请填写系统提示内容');
      return;
    }
    const vars = editVars
      .filter((v) => v.name.trim())
      .map((v) => ({ name: v.name.trim(), type: v.type || 'string' }));
    try {
      if (isEditing) {
        await updatePrompt(editOrigName, {
          name: editName,
          description: editDesc,
          version: editVer,
          type: editType,
          system: editSystem,
          few_shots: editShots,
          variables: vars,
        });
        messageApi.success('已更新');
      } else {
        await createPrompt({
          name: editName,
          description: editDesc,
          version: editVer,
          type: editType,
          system: editSystem,
          few_shots: editShots,
          variables: vars,
        });
        messageApi.success('模板创建成功');
      }
      setShowEditor(false);
      load();
    } catch {
      messageApi.error('保存失败');
    }
  };

  const handleDelete = async (name: string) => {
    confirmDelete(
      modal,
      {
        noun: `模板「${name}」`,
        onOk: async () => {
          await deletePrompt(name);
          load();
        },
      },
      messageApi,
    );
  };

  /** 启用/停用：取反提交后刷新列表。 */
  const handleToggle = async (p: PromptItem) => {
    try {
      await togglePrompt(p.name, !p.is_active);
      messageApi.success(p.is_active ? '已禁用' : '已启用');
      load();
    } catch {
      messageApi.error('操作失败');
    }
  };

  /** 导入 YAML/Markdown 模板：完成后回显成功/跳过数量。 */
  const handleImport = async () => {
    if (!importYaml.trim()) return;
    try {
      const result = await importPrompts(importYaml);
      messageApi.success(
        `导入完成：成功 ${result.created}，跳过 ${result.skipped}`,
      );
      setShowImport(false);
      setImportYaml('');
      load();
    } catch {
      messageApi.error('导入失败');
    }
  };

  return (
    <>
      <PageHeader
        title="提示词"
        desc="系统提示词模板与少样本示例管理"
        actions={
          <>
            {/* 综合搜索：名称/编号/描述（后端 keyword 三字段 ilike），击键回第一页 */}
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
                placeholder="搜索名称/编号/描述..."
                value={keyword}
                onChange={(e) => {
                  setKeyword(e.target.value);
                  setPage(1); // 搜索条件变化回到第一页，避免停留在旧页码
                }}
              />
            </div>
            <OutlineButton onClick={() => setShowImport(true)}>
              {
                <SvgIcon width={15} height={15} strokeWidth={1.8}>
                  <path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z" />
                  <path d="M14 2v4a2 2 0 0 0 2 2h4" />
                </SvgIcon>
              }
              导入
            </OutlineButton>
            <OutlineButton
              onClick={async () => {
                // 导出全量：prompts state 服务端分页后仅当页，须无参拉全量再 dump
                try {
                  const r = await fetchPrompts();
                  const blob = new Blob(
                    [JSON.stringify(r.templates || [], null, 2)],
                    { type: 'application/json' },
                  );
                  triggerDownload(blob, 'prompts-export.json');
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
              导出
            </OutlineButton>
            <PrimaryButton onClick={openCreate}>
              {
                <SvgIcon width={15} height={15} strokeWidth={1.8}>
                  <path d="M12 5v14M5 12h14" />
                </SvgIcon>
              }
              新建模板
            </PrimaryButton>
          </>
        }
      />
      {/* ── Tab 栏（类型筛选；综合搜索已上移 header 工具条） ── */}
      <div className={styles.tabBar}>
        {[
          { key: 'all', label: '全部' },
          { key: 'system', label: '系统提示' },
          { key: 'fewshot', label: '示例对' },
          { key: 'tool', label: '工具指令' },
        ].map(({ key, label }) => (
          <button
            key={key}
            type="button"
            onClick={() => {
              setTypeFilter(key);
              setPage(1); // tab 过滤变化回到第一页，避免停留在旧页码
            }}
            className={`${styles.tabItem}${typeFilter === key ? ` ${styles.tabActive}` : ''}`}
          >
            {label}
          </button>
        ))}
        <div style={{ flex: 1 }} />
      </div>
      {/* ── 模板列表 ── */}
      <Panel style={{ marginBottom: 24 }}>
        <table className={styles.table}>
          <thead>
            <tr>
              <th className={styles.th}>编号</th>
              <th className={styles.th}>模板名称</th>
              <th className={styles.th}>类型</th>
              <th className={styles.th}>变量数</th>
              <th className={styles.th}>版本</th>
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
            ) : prompts.length === 0 ? (
              <EmptyRow colSpan={7} label="暂无模板" tdClassName={styles.td} />
            ) : (
              prompts.map((p) => (
                <tr key={p.name} className={styles.tr}>
                  <td className={styles.td}>
                    <CodeCell value={p.code} />
                  </td>
                  <td className={styles.td} style={{ fontWeight: 500 }}>
                    {p.name}
                  </td>
                  <td className={styles.td}>
                    {p.type === 'system'
                      ? '系统提示'
                      : p.type === 'fewshot'
                        ? '示例对'
                        : '工具指令'}
                  </td>
                  <td className={styles.td}>
                    {(p.variables || []).length || 0}
                  </td>
                  <td className={styles.td}>{p.version || '1.0'}</td>
                  <td className={styles.td} style={{ whiteSpace: 'nowrap' }}>
                    <Chip tone={p.is_active ? 'ok' : 'off'}>
                      {p.is_active ? '已启用' : '已禁用'}
                    </Chip>
                  </td>
                  <td className={`${styles.td} ${styles.dim}`}>
                    {p.updated || '—'}
                  </td>
                  <td className={styles.td} style={{ whiteSpace: 'nowrap' }}>
                    <div className={styles.acts}>
                      <button
                        type="button"
                        className={styles.actBtn}
                        onClick={(e) => {
                          e.stopPropagation();
                          openEdit(p.name);
                        }}
                      >
                        编辑
                      </button>
                      <button
                        type="button"
                        className={styles.actBtnDim}
                        onClick={(e) => {
                          e.stopPropagation();
                          handleToggle(p);
                        }}
                      >
                        {p.is_active ? '禁用' : '启用'}
                      </button>
                      <button
                        type="button"
                        className={styles.actBtnDel}
                        onClick={(e) => {
                          e.stopPropagation();
                          handleDelete(p.name);
                        }}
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

      {/* ── 新建/编辑弹窗 ── */}
      {showEditor && (
        <ModalShell
          open
          onClose={() => setShowEditor(false)}
          title={isEditing ? '编辑模板' : '新建模板'}
          width="min(680px,calc(100vw - 32px))"
          maxHeight="92vh"
          bodyStyle={{
            display: 'flex',
            flexDirection: 'column',
            gap: 22,
            padding: '30px 38px 34px',
          }}
          footer={
            <>
              <CancelButton onClick={() => setShowEditor(false)}>
                取消
              </CancelButton>
              <PrimaryButton onClick={handleSave}>
                {isEditing ? '保存' : '创建'}
              </PrimaryButton>
            </>
          }
        >
          {/* 名称 + 类型：两列并排；窄屏自动折行 */}
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fit, minmax(250px, 1fr))',
              gap: 20,
            }}
          >
            <FormField label="模板名称" required>
              <TextInput
                required
                placeholder="例如：customer-service"
                value={editName}
                onChange={(e: any) => setEditName(e.target.value)}
                onKeyDown={(e: any) => {
                  if (e.key === 'Enter') handleSave();
                }}
              />
            </FormField>
            <FormField label="类型">
              <SelectInput
                value={editType}
                onChange={(e: any) => setEditType(e.target.value)}
              >
                <option value="system">系统提示</option>
                <option value="fewshot">示例对</option>
                <option value="tool">工具指令</option>
              </SelectInput>
            </FormField>
          </div>
          <div style={{ display: 'flex', gap: 20 }}>
            <FormField label="描述" style={{ flex: 1 }}>
              <TextInput
                placeholder="模板用途描述"
                value={editDesc}
                onChange={(e: any) => setEditDesc(e.target.value)}
              />
            </FormField>
            <FormField label="版本" style={{ width: 120 }}>
              <TextInput
                placeholder="1.0"
                value={editVer}
                onChange={(e: any) => setEditVer(e.target.value)}
              />
            </FormField>
          </div>
          <FormField label="系统提示" required>
            <TextArea
              required
              rows={5}
              placeholder="输入系统提示内容..."
              value={editSystem}
              onChange={(e: any) => setEditSystem(e.target.value)}
            />
          </FormField>
          <FormField label="变量">
            {editVars.map((v, i) => {
              // 变量项无稳定唯一字段（name 可为空）；位置 key 保证编辑时输入框不失焦
              const rowKey = `var-${i}`;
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
                    placeholder="变量名，如 context"
                    value={v.name}
                    onChange={(e) =>
                      setEditVars(
                        editVars.map((x, xi) =>
                          xi === i ? { ...x, name: e.target.value } : x,
                        ),
                      )
                    }
                  />
                  <SelectInput
                    value={v.type || 'string'}
                    onChange={(e) =>
                      setEditVars(
                        editVars.map((x, xi) =>
                          xi === i ? { ...x, type: e.target.value } : x,
                        ),
                      )
                    }
                  >
                    <option value="string">字符串</option>
                    <option value="number">数字</option>
                    <option value="json">JSON</option>
                  </SelectInput>
                  <button
                    type="button"
                    onClick={() =>
                      setEditVars(editVars.filter((_, xi) => xi !== i))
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
                    title="删除变量"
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
                setEditVars([...editVars, { name: '', type: 'string' }])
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
              + 添加变量
            </button>
            <div
              style={{
                fontSize: 11,
                color: 'var(--db-muted-fg)',
                marginTop: 4,
              }}
            >
              这些变量可在系统提示中通过 {'{{变量名}}'} 引用
            </div>
          </FormField>
        </ModalShell>
      )}
      {/* ── 导入弹窗 ── */}
      {showImport && (
        <ModalShell
          open
          onClose={() => setShowImport(false)}
          title="导入提示词"
          width="min(520px,calc(100vw - 32px))"
          footer={
            <>
              <CancelButton onClick={() => setShowImport(false)}>
                取消
              </CancelButton>
              <PrimaryButton onClick={handleImport}>导入</PrimaryButton>
            </>
          }
        >
          <TextArea
            rows={9}
            style={{ height: 200 }}
            placeholder="支持 YAML（--- 分隔）或 Markdown 格式..."
            value={importYaml}
            onChange={(e: any) => setImportYaml(e.target.value)}
          />
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 8,
              marginTop: 8,
            }}
          >
            <label
              style={{
                fontSize: 12,
                color: 'var(--db-muted-fg)',
                cursor: 'pointer',
                display: 'inline-flex',
                alignItems: 'center',
                gap: 4,
              }}
            >
              📁 上传 .md / .yaml
              <input
                type="file"
                accept=".md,.yaml,.yml"
                style={{ display: 'none' }}
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  if (!file) return;
                  const reader = new FileReader();
                  reader.onload = () => setImportYaml(reader.result as string);
                  reader.readAsText(file);
                }}
              />
            </label>
          </div>
        </ModalShell>
      )}
    </>
  );
};
export default PromptsPage;
