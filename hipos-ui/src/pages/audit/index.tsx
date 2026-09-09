/**
 * 审计日志 —— 操作记录检索、统计卡片、CSV 导出与按规则批量清除。
 * 路由: /audit
 */
import { Tooltip } from 'antd';
import { createStyles } from 'antd-style';
import React, { useCallback, useEffect, useState } from 'react';
import {
  CancelButton,
  EmptyRow,
  LoadingRow,
  OutlineButton,
  PageHeader,
  Panel,
  PrimaryButton,
  SvgIcon,
} from '@/components';
import ModalShell from '@/components/ModalShell';
import {
  FONT_FAMILY,
  FormTokens,
  PAGEC,
  TableTokens,
} from '@/styles/form-tokens';
import { triggerDownload } from '@/utils/format';
import type { AuditLogItem, AuditStats } from './service';
import {
  fetchAuditLogs,
  fetchAuditStats,
  fetchPurgePreview,
  postPurge,
} from './service';

const C = PAGEC;

const useStyles = createStyles(({ css }) => ({
  search: css`max-width:500px;display:flex;align-items:center;gap:10px;height:42px;padding:0 14px;border:1px solid var(--db-border);border-radius:12px;background:var(--db-card);color:var(--db-fg);margin-bottom:14px;transition:border-color .18s,box-shadow .18s,background .18s;&:hover{border-color:color-mix(in srgb,var(--db-primary) 40%,var(--db-border));}&:focus-within{border-color:var(--db-primary);box-shadow:0 0 0 3px color-mix(in srgb,var(--db-primary) 15%,transparent);}`,
  sInput: css`flex:1;min-width:0;border:0;outline:0;background:transparent;color:inherit;font:13px ${FONT_FAMILY};&::placeholder{color:var(--db-muted-fg);font-size:13px;}`,
  fBar: css`display:flex;align-items:center;gap:10px;margin-bottom:24px;flex-wrap:wrap;`,
  fSelSelect: css`display:inline-flex;align-items:center;gap:8px;font:13px ${FONT_FAMILY};color:var(--db-muted-fg);white-space:nowrap;`,
  fSelect: css`border:1px solid var(--db-border);border-radius:8px;padding:6px 10px;background:var(--db-bg);color:var(--db-fg);font:500 13px ${FONT_FAMILY};cursor:pointer;&:focus{outline:none;border-color:var(--db-ring);}`,
  stats: css`display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin-bottom:24px;@media(max-width:860px){grid-template-columns:repeat(2,1fr);}`,
  stat: css`border:1px solid var(--db-border);border-radius:14px;background:var(--db-card);padding:20px 18px;display:flex;flex-direction:column;gap:8px;&:hover{border-color:color-mix(in srgb,var(--db-primary) 40%,var(--db-border));background:color-mix(in srgb,var(--db-accent) 22%,var(--db-card));}`,
  stLbl: css`font-size:12px;color:var(--db-muted-fg);font-weight:500;`,
  stVal: css`font-size:28px;font-weight:700;line-height:1.2;font-variant-numeric:tabular-nums;`,
  table: css`width:100%;border-collapse:collapse;table-layout:fixed;@media(max-width:860px){min-width:900px;}`,
  th: css`text-align:left;font:600 ${TableTokens.thFont}/1 ${FONT_FAMILY};color:var(--db-muted-fg);padding:12px 16px;border-bottom:1px solid var(--db-border);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;`,
  td: css`padding:${TableTokens.tdPadding};border-bottom:1px solid color-mix(in srgb,var(--db-border) 60%,transparent);font-size:${TableTokens.tdFont};height:${TableTokens.tdHeight};vertical-align:middle;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;`,
  tdStamp: css`font-family:'JetBrains Mono',monospace;font-size:13px;color:var(--db-muted-fg);`,
  tr: css`transition:background .12s;&:hover{background:${TableTokens.rowHoverBg};}`,
  op: css`display:flex;align-items:center;gap:8px;font-weight:500;`,
  av: css`width:22px;height:22px;flex:none;border-radius:50%;display:grid;place-items:center;font:600 10px/1 ${FONT_FAMILY};color:var(--db-primary-fg);`,
  sysLbl: css`font-size:13px;color:var(--db-muted-fg);font-style:italic;`,
  /* 状态语义收敛到 Chip tone 色板：info 蓝用 sevInf 统一表达，常规动作灰=wait、warning=run 琥珀、拒绝/严重=err 红 */
  atAcc: css`display:inline-flex;align-items:center;padding:3px 10px;border-radius:999px;font-size:12px;font-weight:500;background:color-mix(in srgb,var(--db-muted-fg) 14%,transparent);color:var(--db-muted-fg);`,
  atWarn: css`display:inline-flex;align-items:center;padding:3px 10px;border-radius:999px;font-size:12px;font-weight:500;background:color-mix(in srgb,#d97706 14%,transparent);color:#d97706;`,
  atDanger: css`display:inline-flex;align-items:center;padding:3px 10px;border-radius:999px;font-size:12px;font-weight:500;background:color-mix(in srgb,var(--db-destructive) 14%,transparent);color:var(--db-destructive);`,
  sevInf: css`display:inline-flex;align-items:center;padding:3px 10px;border-radius:999px;font-size:12px;font-weight:500;background:color-mix(in srgb,var(--db-c2) 14%,transparent);color:var(--db-c2);`,
  sevWarn: css`display:inline-flex;align-items:center;padding:3px 10px;border-radius:999px;font-size:12px;font-weight:500;background:color-mix(in srgb,#d97706 14%,transparent);color:#d97706;`,
  sevCrit: css`display:inline-flex;align-items:center;padding:3px 10px;border-radius:999px;font-size:12px;font-weight:500;background:color-mix(in srgb,var(--db-destructive) 18%,transparent);color:var(--db-destructive);`,
  detail: css`color:var(--db-fg);display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;`,
  ip: css`font-family:'JetBrains Mono',monospace;font-size:12px;color:var(--db-muted-fg);`,
  ipDim: css`color:var(--db-muted-fg);`,
  pg: css`display:flex;align-items:center;justify-content:space-between;padding:12px 16px;border-top:1px solid var(--db-border);`,
  pgInfo: css`font-size:12px;color:var(--db-muted-fg);`,
  pgBtns: css`display:flex;align-items:center;gap:4px;`,
  pgBtn: css`display:inline-flex;align-items:center;justify-content:center;min-width:32px;height:32px;padding:0 10px;border:1px solid var(--db-border);border-radius:999px;font:500 13px/1 ${FONT_FAMILY};cursor:pointer;transition:background .14s,color .14s;background:transparent;color:var(--db-muted-fg);&:hover{background:var(--db-muted);color:var(--db-fg);}`,
  pgBtnA: css`background:var(--db-primary);color:var(--db-primary-fg);border-color:var(--db-primary);font-weight:600;&:hover{background:color-mix(in srgb,var(--db-primary) 90%,var(--db-fg));color:var(--db-primary-fg);}`,
  dim: css`color:var(--db-muted-fg);`,
  /* ── 清除弹框表单 ── */
  pgField: css`margin-bottom:16px;&:last-child{margin-bottom:0;}`,
  pgLabel: css`font-size:12px;font-weight:500;display:block;margin-bottom:10px;`,
  pgSelect: css`width:100%;height:38px;border:1px solid var(--db-border);border-radius:10px;padding:0 32px 0 12px;font:13px ${FONT_FAMILY};color:var(--db-fg);background:var(--db-card);outline:none;appearance:none;cursor:pointer;background-image:${FormTokens.selectArrow};background-repeat:no-repeat;background-position:${FormTokens.selectArrowPosition};background-size:${FormTokens.selectArrowSize};transition:border-color .16s,box-shadow .16s;&:hover:not(:focus):not(:disabled){border-color:color-mix(in srgb,var(--db-primary) 40%,var(--db-border));}&:focus{border-color:var(--db-primary);box-shadow:0 0 0 3px color-mix(in srgb,var(--db-primary) 18%,transparent);}`,
}));

function fmtK(n: number): string {
  return n >= 1000 ? `${(n / 1000).toFixed(1)}K` : String(n);
}

/** 操作类型 → 徽章样式：拒绝/删除/拦截标红，登录失败与 API 调用标琥珀，其余常规灰。 */
function _actionCls<T extends Record<string, string>>(
  s: T,
  action: string,
): string {
  const map = s as Record<string, string>;
  if (['access_denied', 'delete', 'guardrail_block'].includes(action))
    return map.atDanger || '';
  if (action === 'login_fail' || action === 'api_call') return map.atWarn || '';
  return map.atAcc || '';
}

/** 严重级别 → 徽章样式：critical 红、warning 琥珀、info 蓝。 */
function _sevCls<T extends Record<string, string>>(
  s: T,
  severity: string,
): string {
  const map: Record<string, string> = s as Record<string, string>;
  if (severity === 'critical') return map.sevCrit || '';
  if (severity === 'warning') return map.sevWarn || '';
  return map.sevInf || '';
}

/** 分页页码序列：页数超 7 时首尾固定、中间折叠为省略号，当前页居中开 3 格窗口。 */
function _pageNums(cur: number, total: number): (number | string)[] {
  if (total <= 7) return Array.from({ length: total }, (_, i) => i + 1);
  const pages: (number | string)[] = [1];
  if (cur > 3) pages.push('...');
  for (let i = Math.max(2, cur - 1); i <= Math.min(total - 1, cur + 1); i++)
    pages.push(i);
  if (cur < total - 2) pages.push('...');
  pages.push(total);
  return pages;
}

const AuditPage: React.FC = () => {
  const { styles } = useStyles();
  const [opType, setOpType] = useState('all');
  const [timeRange, setTimeRange] = useState('7d');
  const [severity, setSeverity] = useState('all');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  // 过滤条件变化时重置页码：避免停留在超出新结果集范围的页
  const onChangeOpType = (v: string) => {
    setOpType(v);
    setPage(1);
  };
  const onChangeSeverity = (v: string) => {
    setSeverity(v);
    setPage(1);
  };
  const onChangeTimeRange = (v: string) => {
    setTimeRange(v);
    setPage(1);
  };
  const [rows, setRows] = useState<AuditLogItem[]>([]);
  const [total, setTotal] = useState(0);
  const [totalPages, setTotalPages] = useState(1);
  const [stats, setStats] = useState<AuditStats | null>(null);
  const [loading, setLoading] = useState(false);
  const [exporting, setExporting] = useState(false);

  // ── 清除规则弹窗 ──
  const [purgeOpen, setPurgeOpen] = useState(false);
  const [purgeRule, setPurgeRule] = useState<'days' | 'severity' | 'action'>(
    'days',
  );
  const [purgeDays, setPurgeDays] = useState(90);
  const [purgeSeverity, setPurgeSeverity] = useState('info');
  const [purgeAction, setPurgeAction] = useState('api_call');
  const [purgePreview, setPurgePreview] = useState<Record<string, number>>({});
  const [purgeLoading, setPurgeLoading] = useState(false);
  const [purgeResult, setPurgeResult] = useState<string | null>(null);

  /** 打开清除弹窗并拉取按时间的删除量预览，让用户执行前估算影响范围。 */
  const openPurgeDialog = async () => {
    setPurgeOpen(true);
    setPurgeResult(null);
    try {
      const pv = await fetchPurgePreview();
      setPurgePreview(pv.by_age || {});
    } catch {}
  };

  /** 执行清除：dry_run 只统计不删，真实执行成功后回到第一页刷新列表。 */
  const execPurge = async (dryRun = false) => {
    setPurgeLoading(true);
    setPurgeResult(null);
    try {
      const body: Record<string, unknown> = { dry_run: dryRun };
      if (purgeRule === 'days') body.older_than_days = purgeDays;
      else if (purgeRule === 'severity') body.severity = purgeSeverity;
      else body.action = purgeAction;
      const resp = await postPurge(body as Parameters<typeof postPurge>[0]);
      setPurgeResult(resp.message);
      if (!dryRun && resp.deleted_count && resp.deleted_count > 0) {
        setPage(1);
        loadData();
      }
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : String(err);
      setPurgeResult(`操作失败: ${msg}`);
    }
    setPurgeLoading(false);
  };

  const pageSize = 10;

  /** 导出 CSV：裸 fetch 走 cookie 认证，从 Content-Disposition 解析后端返回的文件名。 */
  const handleExport = async () => {
    setExporting(true);
    try {
      const resp = await fetch(
        `/api/v1/audit-logs/export?timeRange=${timeRange}&format=csv`,
      );
      if (!resp.ok) throw new Error('Export failed');
      const blob = await resp.blob();
      const cd = resp.headers.get('Content-Disposition');
      const filename =
        cd?.match(/filename=([^;]+)/)?.[1]?.replace(/"/g, '') ||
        'audit-logs.csv';
      triggerDownload(blob, filename);
    } catch {
      /* ignore */
    }
    setExporting(false);
  };

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const result = await fetchAuditLogs({
        page,
        page_size: pageSize,
        action: opType,
        severity,
        timeRange,
        search: search || undefined,
      });
      setRows(result.items);
      setTotal(result.total);
      setTotalPages(result.total_pages);
    } catch {
      /* ignore */
    }
    setLoading(false);
  }, [page, opType, severity, timeRange, search]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  useEffect(() => {
    fetchAuditStats(timeRange)
      .then(setStats)
      .catch(() => {});
  }, [timeRange]);

  return (
    <>
      <PageHeader
        title="审计日志"
        desc="完整操作记录与安全审计追溯"
        actions={
          <>
            <OutlineButton onClick={handleExport} disabled={exporting}>
              <SvgIcon width={15} height={15} strokeWidth={1.8}>
                <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6" />
                <polyline points="15 3 21 3 21 9" />
                <line x1="10" y1="14" x2="21" y2="3" />
              </SvgIcon>
              {exporting ? '导出中...' : '导出日志'}
            </OutlineButton>
            <CancelButton onClick={openPurgeDialog}>
              <SvgIcon width={15} height={15} strokeWidth={1.8}>
                <path d="M5 7h14M9 7V5h6v2M7 7l1 12h8l1-12" />
              </SvgIcon>
              清除规则
            </CancelButton>
          </>
        }
      />
      <div className={styles.search}>
        <SvgIcon width={17} height={17} strokeWidth={1.8}>
          <circle cx="11" cy="11" r="7" />
          <path d="m20 20-3.5-3.5" />
        </SvgIcon>
        <input
          className={styles.sInput}
          type="text"
          placeholder="搜索操作记录..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') {
              setPage(1);
              loadData();
            }
          }}
        />
      </div>
      <div className={styles.fBar}>
        <div className={styles.fSelSelect}>
          <span>操作类型</span>
          <select
            className={styles.fSelect}
            value={opType}
            onChange={(e) => onChangeOpType(e.target.value)}
          >
            <option value="all">全部操作</option>
            <option value="login">登录</option>
            <option value="logout">登出</option>
            <option value="register">注册</option>
            <option value="create">创建</option>
            <option value="update">修改</option>
            <option value="delete">删除</option>
            <option value="upload">上传</option>
            <option value="api_call">API 调用</option>
            <option value="access_denied">拒绝访问</option>
            <option value="guardrail_block">检测</option>
          </select>
        </div>
        <div className={styles.fSelSelect}>
          <span>时间范围</span>
          <select
            className={styles.fSelect}
            value={timeRange}
            onChange={(e) => onChangeTimeRange(e.target.value)}
          >
            <option value="today">今天</option>
            <option value="7d">最近 7 天</option>
            <option value="30d">最近 30 天</option>
            <option value="90d">最近 90 天</option>
            <option value="all">全部时间</option>
          </select>
        </div>
        <div className={styles.fSelSelect}>
          <span>严重级别</span>
          <select
            className={styles.fSelect}
            value={severity}
            onChange={(e) => onChangeSeverity(e.target.value)}
          >
            <option value="all">全部级别</option>
            <option value="info">信息</option>
            <option value="warning">警告</option>
            <option value="critical">严重</option>
          </select>
        </div>
      </div>
      {/* ── 统计卡片 ── */}
      <div className={styles.stats}>
        <div className={styles.stat}>
          <span className={styles.stLbl}>今日操作</span>
          <span className={styles.stVal} style={{ color: C.c1 }}>
            {loading ? '—' : (stats?.today ?? '—')}
          </span>
        </div>
        <div className={styles.stat}>
          <span className={styles.stLbl}>安全事件</span>
          <span className={styles.stVal} style={{ color: C.destructive }}>
            {loading ? '—' : (stats?.security_events ?? '—')}
          </span>
        </div>
        <div className={styles.stat}>
          <span className={styles.stLbl}>API 调用</span>
          <span className={styles.stVal}>
            {loading ? '—' : fmtK(stats?.api_calls ?? 0)}
          </span>
        </div>
        <div className={styles.stat}>
          <span className={styles.stLbl}>异常率</span>
          <span className={styles.stVal} style={{ color: C.c2 }}>
            {loading ? '—' : `${(stats?.anomaly_rate ?? 0).toFixed(1)}%`}
          </span>
        </div>
      </div>
      {/* ── 日志表格 ── */}
      <Panel>
        <table className={styles.table}>
          <colgroup>
            <col style={{ width: 210 }} />
            <col style={{ width: 100 }} />
            <col style={{ width: 110 }} />
            <col />
            <col style={{ width: 120 }} />
            <col style={{ width: 130 }} />
            <col style={{ width: 200 }} />
          </colgroup>
          <thead>
            <tr>
              <th className={styles.th}>操作者</th>
              <th className={styles.th}>操作类型</th>
              <th className={styles.th}>目标资源</th>
              <th className={styles.th}>详情</th>
              <th className={styles.th}>级别</th>
              <th className={styles.th}>IP 地址</th>
              <th className={styles.th}>时间</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <LoadingRow colSpan={7} tdClassName={styles.td} />
            ) : rows.length === 0 ? (
              <EmptyRow colSpan={7} label="暂无记录" tdClassName={styles.td} />
            ) : (
              rows.map((r) => (
                <tr key={r.id} className={styles.tr}>
                  <td className={styles.td}>
                    <div className={styles.op}>
                      {r.is_system ? (
                        <span className={styles.sysLbl}>系统</span>
                      ) : (
                        <>
                          <div
                            className={styles.av}
                            style={{ background: C.c1 }}
                          >
                            {r.user_id
                              ? r.user_id.slice(0, 1).toUpperCase()
                              : '?'}
                          </div>
                          <span>
                            {r.user_id ? r.user_id.slice(0, 12) : '—'}
                          </span>
                        </>
                      )}
                    </div>
                  </td>
                  <td className={styles.td}>
                    <span className={_actionCls(styles, r.action)}>
                      {r.action_label}
                    </span>
                  </td>
                  <td className={styles.td}>{r.resource}</td>
                  <td className={styles.td} style={{ maxWidth: 280 }}>
                    <Tooltip title={r.detail}>
                      <span className={styles.detail}>{r.detail}</span>
                    </Tooltip>
                  </td>
                  <td className={styles.td}>
                    <span className={_sevCls(styles, r.severity)}>
                      {r.severity_label}
                    </span>
                  </td>
                  <td className={styles.td}>
                    <span
                      className={
                        r.ip_address === '—' ? styles.ipDim : styles.ip
                      }
                    >
                      {r.ip_address}
                    </span>
                  </td>
                  <td className={`${styles.td} ${styles.tdStamp}`}>
                    {r.date && r.time ? `${r.date} ${r.time}` : '—'}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
        <div className={styles.pg}>
          <span className={styles.pgInfo}>
            第 {(page - 1) * pageSize + 1}-{Math.min(page * pageSize, total)} /
            共 {total} 条
          </span>
          <div className={styles.pgBtns}>
            <button
              type="button"
              className={styles.pgBtn}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              disabled={page <= 1}
            >
              上一页
            </button>
            {_pageNums(page, totalPages).map((n, i) => {
              // 省略号 '...' 可能重复出现，需位置 key 区分
              const dotKey = `dot-${i}`;
              return n === '...' ? (
                <span
                  key={dotKey}
                  className={styles.dim}
                  style={{ fontSize: 13, padding: '0 2px' }}
                >
                  ...
                </span>
              ) : (
                <button
                  key={n}
                  type="button"
                  className={`${styles.pgBtn}${n === page ? ` ${styles.pgBtnA}` : ''}`}
                  onClick={() => setPage(n as number)}
                >
                  {n}
                </button>
              );
            })}
            <button
              type="button"
              className={styles.pgBtn}
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              disabled={page >= totalPages}
            >
              下一页
            </button>
          </div>
        </div>
      </Panel>

      {/* ── 清除规则弹窗 ── */}
      {purgeOpen && (
        <ModalShell
          open
          onClose={() => setPurgeOpen(false)}
          title="清除审计日志"
          width="min(580px,calc(100vw - 32px))"
          maxHeight="92vh"
          noClose
          bodyStyle={{
            display: 'flex',
            flexDirection: 'column',
            minHeight: 'min(44vh, 400px)',
          }}
        >
          <div style={{ display: 'flex', gap: 8, marginBottom: 20 }}>
            {[
              { k: 'days', label: '按时间' },
              { k: 'severity', label: '按级别' },
              { k: 'action', label: '按类型' },
            ].map((t) => (
              <button
                key={t.k}
                type="button"
                onClick={() => setPurgeRule(t.k as typeof purgeRule)}
                style={{
                  flex: 1,
                  height: 36,
                  border: `1px solid ${purgeRule === t.k ? 'var(--db-primary)' : 'var(--db-border)'}`,
                  borderRadius: 999,
                  background:
                    purgeRule === t.k
                      ? 'color-mix(in srgb, var(--db-primary) 8%, transparent)'
                      : 'transparent',
                  color:
                    purgeRule === t.k
                      ? 'var(--db-primary)'
                      : 'var(--db-muted-fg)',
                  font: '500 13px/1 sans-serif',
                  cursor: 'pointer',
                }}
              >
                {t.label}
              </button>
            ))}
          </div>

          {purgeRule === 'days' && (
            <div className={styles.pgField}>
              <label className={styles.pgLabel} htmlFor="audit-days">
                保留天数
              </label>
              <select
                id="audit-days"
                value={purgeDays}
                onChange={(e) => setPurgeDays(Number(e.target.value))}
                className={styles.pgSelect}
              >
                <option value={7}>最近 7 天</option>
                <option value={30}>最近 30 天</option>
                <option value={60}>最近 60 天</option>
                <option value={90}>最近 90 天</option>
                <option value={180}>最近 180 天</option>
                <option value={365}>最近 365 天</option>
              </select>
              {purgePreview[`${purgeDays}天前`] !== undefined && (
                <div
                  style={{
                    fontSize: 12,
                    color: 'var(--db-muted-fg)',
                    marginTop: 6,
                  }}
                >
                  匹配 <b>{purgePreview[`${purgeDays}天前`]}</b> 条记录
                </div>
              )}
            </div>
          )}

          {purgeRule === 'severity' && (
            <div className={styles.pgField}>
              <label className={styles.pgLabel} htmlFor="audit-severity">
                严重级别
              </label>
              <select
                id="audit-severity"
                value={purgeSeverity}
                onChange={(e) => setPurgeSeverity(e.target.value)}
                className={styles.pgSelect}
              >
                <option value="info">信息</option>
                <option value="warning">警告</option>
                <option value="critical">严重</option>
              </select>
              {purgePreview[purgeSeverity] !== undefined && (
                <div
                  style={{
                    fontSize: 12,
                    color: 'var(--db-muted-fg)',
                    marginTop: 6,
                  }}
                >
                  匹配 <b>{purgePreview[purgeSeverity]}</b> 条记录
                </div>
              )}
            </div>
          )}

          {purgeRule === 'action' && (
            <div className={styles.pgField}>
              <label className={styles.pgLabel} htmlFor="audit-action">
                操作类型
              </label>
              <select
                id="audit-action"
                value={purgeAction}
                onChange={(e) => setPurgeAction(e.target.value)}
                className={styles.pgSelect}
              >
                <option value="api_call">API 调用</option>
                <option value="login">登录</option>
                <option value="logout">登出</option>
                <option value="register">注册</option>
                <option value="create">创建</option>
                <option value="update">修改</option>
                <option value="delete">删除</option>
                <option value="upload">上传</option>
                <option value="access_denied">拒绝访问</option>
              </select>
            </div>
          )}

          {purgeResult && (
            <div
              style={{
                fontSize: 13,
                padding: '10px 14px',
                borderRadius: 8,
                marginBottom: 14,
                background: purgeResult.startsWith('成功')
                  ? 'color-mix(in srgb, #22c55e 10%, transparent)'
                  : 'color-mix(in srgb, var(--db-accent) 50%, transparent)',
                color: 'var(--db-fg)',
              }}
            >
              {purgeResult}
            </div>
          )}

          <div
            style={{
              display: 'flex',
              justifyContent: 'flex-end',
              gap: 10,
              marginTop: 'auto',
            }}
          >
            <OutlineButton onClick={() => setPurgeOpen(false)}>
              关闭
            </OutlineButton>
            <PrimaryButton
              onClick={() => execPurge(false)}
              disabled={purgeLoading}
              style={{ opacity: purgeLoading ? 0.5 : 1 }}
            >
              {purgeLoading ? '处理中...' : '执行清除'}
            </PrimaryButton>
          </div>
        </ModalShell>
      )}
    </>
  );
};
export default AuditPage;
