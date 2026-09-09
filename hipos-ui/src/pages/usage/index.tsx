/**
 * 用量统计页 — 嵌入方调用凭证（API Key / Agent SA）用量归集。路由: /usage
 * 默认 owner 自看当前登录用户名下凭证；admin 可经右上用户下拉跨用户审计。
 * 视觉与工作台一致（KPI 卡 + 自绘行），无第三方图表依赖。
 */

import { UserOutlined } from '@ant-design/icons';
import { useModel } from '@umijs/max';
import { Select } from 'antd';
import { createStyles } from 'antd-style';
import React, { useCallback, useEffect, useState } from 'react';
import { PageHeader } from '@/components';
import { fetchUsers } from '@/pages/users/service';
import type { UsagePrincipalItem, UsageResponse } from './service';
import { fetchPrincipalUsage } from './service';

const DAY_OPTIONS = [
  { value: 7, label: '近 7 天' },
  { value: 30, label: '近 30 天' },
  { value: 90, label: '近 90 天' },
];

const KIND_META: Record<string, { label: string; bg: string; fg: string }> = {
  api_key: { label: 'API Key', bg: '#e6f4ff', fg: '#0958d9' },
  agent_sa: { label: 'Agent SA', bg: '#f6ffed', fg: '#389e0d' },
};

const useStyles = createStyles(({ css }) => ({
  /* 页头过滤条：时间分段 + 跨用户下拉 收进同一胶囊容器，与 KPI 卡「白卡描边」语言一致 */
  filter: css`
    display:inline-flex;align-items:center;gap:2px;padding:3px;
    border:1px solid var(--db-border);border-radius:999px;
    background:color-mix(in srgb,var(--db-muted) 38%,transparent);
  `,
  fBtn: css`
    height:26px;padding:0 14px;border:0;border-radius:999px;background:transparent;
    color:var(--db-muted-fg);font-size:13px;cursor:pointer;transition:background .14s,color .14s;
    &:hover{color:var(--db-fg);}
  `,
  fBtnOn: css`background:color-mix(in srgb,var(--db-primary) 12%,transparent);color:var(--db-primary);font-weight:600;`,
  fDiv: css`width:1px;height:18px;margin:0 4px;background:var(--db-border);`,
  fSelect: css`
    .ant-select-selector{background:transparent !important;box-shadow:none !important;}
    .ant-select-selection-placeholder{color:var(--db-muted-fg);}
  `,
  kpis: css`display:grid;grid-template-columns:repeat(4,1fr);gap:20px;margin-bottom:24px;@media(max-width:860px){grid-template-columns:repeat(2,1fr);}`,
  kpi: css`border:1px solid var(--db-border);border-radius:14px;padding:20px;background:var(--db-card);`,
  kpiLbl: css`font-size:12px;color:var(--db-muted-fg);margin-bottom:8px;`,
  kpiV: css`font-size:26px;font-weight:700;font-variant-numeric:tabular-nums;line-height:1.2;`,
  kpiSub: css`font-size:12px;color:var(--db-muted-fg);margin-top:4px;`,
  panel: css`border:1px solid var(--db-border);border-radius:14px;overflow:hidden;background:var(--db-card);`,
  pHdr: css`display:flex;align-items:center;gap:10px;padding:14px 20px;border-bottom:1px solid var(--db-border);`,
  pTitle: css`font-size:15px;font-weight:600;`,
  colHdr: css`display:grid;grid-template-columns:2.2fr 1fr 1fr 1fr 1.2fr 1.4fr;gap:10px;padding:10px 20px;font-size:12px;color:var(--db-muted-fg);background:color-mix(in srgb,var(--db-muted) 30%,transparent);`,
  row: css`display:grid;grid-template-columns:2.2fr 1fr 1fr 1fr 1.2fr 1.4fr;gap:10px;align-items:center;padding:12px 20px;border-bottom:1px solid color-mix(in srgb,var(--db-border) 60%,transparent);&:last-child{border-bottom:none;}`,
  cell: css`font-size:13px;font-variant-numeric:tabular-nums;`,
  chip: css`display:inline-block;padding:2px 8px;border-radius:999px;font-size:12px;font-weight:600;margin-right:8px;`,
  mono: css`font-family:ui-monospace,SFMono-Regular,Consolas,monospace;color:var(--db-muted-fg);font-size:12px;`,
  empty: css`padding:40px 20px;text-align:center;font-size:13px;color:var(--db-muted-fg);`,
}));

const UsagePage: React.FC = () => {
  const { styles } = useStyles();
  const { initialState } = useModel('@@initialState');
  const isAdmin = initialState?.currentUser?.access === 'admin';

  const [days, setDays] = useState(30);
  const [userId, setUserId] = useState<string | undefined>(undefined);
  const [data, setData] = useState<UsageResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [users, setUsers] = useState<{ id: string; username: string }[]>([]);

  // admin 跨用户下拉数据源：拉一次用户列表（page_size 取全量）
  useEffect(() => {
    if (!isAdmin) return;
    let alive = true;
    fetchUsers(undefined, 1, 100)
      .then((r) => {
        if (alive)
          setUsers(r.items.map((i) => ({ id: i.id, username: i.username })));
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [isAdmin]);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetchPrincipalUsage({ days, userId });
      setData(res);
    } catch {
      setData(null);
    }
    setLoading(false);
  }, [days, userId]);

  useEffect(() => {
    load();
  }, [load]);

  const total = data?.total;
  const fmtK = (n: number) =>
    n >= 1_000_000
      ? `${(n / 1_000_000).toFixed(1)}M`
      : n >= 1000
        ? `${(n / 1000).toFixed(1)}K`
        : String(n);
  const fmtCost = (v: number) => `$${v < 0.01 ? v.toFixed(4) : v.toFixed(3)}`;
  const fmtTime = (v: string | null) =>
    v ? `${v.slice(0, 10)} ${v.slice(11, 16)}` : '—';

  return (
    <>
      <PageHeader
        title="用量统计"
        desc="嵌入方调用凭证（API Key / Agent 服务账号）的调用、Token 与成本归集"
        actions={
          <div className={styles.filter}>
            {DAY_OPTIONS.map((o) => (
              <button
                key={o.value}
                type="button"
                className={`${styles.fBtn}${days === o.value ? ` ${styles.fBtnOn}` : ''}`}
                onClick={() => setDays(o.value)}
              >
                {o.label}
              </button>
            ))}
            {isAdmin && (
              <>
                <span className={styles.fDiv} />
                <Select
                  allowClear
                  variant="borderless"
                  className={styles.fSelect}
                  style={{ width: 220 }}
                  prefix={<UserOutlined />}
                  placeholder="跨用户查看（默认仅看自己）"
                  value={userId}
                  options={users.map((u) => ({
                    value: u.id,
                    label: u.username,
                  }))}
                  onChange={(v) => setUserId(v ?? undefined)}
                />
              </>
            )}
          </div>
        }
      />

      {/* ── 汇总 KPI ── */}
      <div className={styles.kpis}>
        {[
          ['调用', loading ? '—' : String(total?.calls ?? 0), '次'],
          ['失败', loading ? '—' : String(total?.error_calls ?? 0), '次'],
          ['Token', loading ? '—' : fmtK(total?.tokens ?? 0), '总消耗'],
          ['成本', loading ? '—' : fmtCost(total?.cost ?? 0), '估算（USD）'],
        ].map(([label, val, sub]) => (
          <div key={label} className={styles.kpi}>
            <div className={styles.kpiLbl}>{label}</div>
            <div className={styles.kpiV}>{val}</div>
            <div className={styles.kpiSub}>{sub}</div>
          </div>
        ))}
      </div>

      {/* ── 凭证用量明细 ── */}
      <div className={styles.panel}>
        <div className={styles.pHdr}>
          <span className={styles.pTitle}>凭证用量明细</span>
          <span style={{ fontSize: 12, color: 'var(--db-muted-fg)' }}>
            {data?.days ?? days} 天窗口
          </span>
        </div>
        <div className={styles.colHdr}>
          <span>凭证</span>
          <span>调用</span>
          <span>失败</span>
          <span>Token</span>
          <span>成本</span>
          <span>最近使用</span>
        </div>
        {loading ? (
          <div className={styles.empty}>加载中…</div>
        ) : data && data.items.length > 0 ? (
          data.items.map((it: UsagePrincipalItem) => {
            const meta = KIND_META[it.principal_kind] ?? {
              label: it.principal_kind,
              bg: '#f0f0f0',
              fg: '#595959',
            };
            return (
              <div
                key={`${it.principal_kind}:${it.principal_id}`}
                className={styles.row}
              >
                <div>
                  <span className={styles.cell}>
                    <span
                      className={styles.chip}
                      style={{ background: meta.bg, color: meta.fg }}
                    >
                      {meta.label}
                    </span>
                    {it.name}
                  </span>
                  <div className={styles.mono}>{it.key_prefix}</div>
                </div>
                <span className={styles.cell}>{it.calls}</span>
                <span
                  className={styles.cell}
                  style={{ color: it.error_calls > 0 ? '#cf1322' : undefined }}
                >
                  {it.error_calls}
                </span>
                <span className={styles.cell}>{fmtK(it.tokens)}</span>
                <span className={styles.cell}>{fmtCost(it.cost)}</span>
                <span
                  className={styles.cell}
                  style={{ color: 'var(--db-muted-fg)' }}
                >
                  {fmtTime(it.last_used_at)}
                </span>
              </div>
            );
          })
        ) : (
          <div className={styles.empty}>
            暂无用量数据 —— 通过 SDK / API Key / Agent SA
            发起的调用将按凭证归集于此
          </div>
        )}
      </div>
    </>
  );
};

export default UsagePage;
