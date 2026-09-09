/**
 * Dashboard 首页 — 概览 Token 消耗、活跃统计和趋势。路由: /dashboard
 */
import {
  AlertOutlined,
  ApiOutlined,
  LikeOutlined,
  SafetyOutlined,
  TagsOutlined,
  ThunderboltOutlined,
  TrophyOutlined,
} from '@ant-design/icons';
import { Segmented } from 'antd';
import { createStyles } from 'antd-style';
import React, { useCallback, useEffect, useState } from 'react';
import { PageHeader } from '@/components';
import { PAGEC } from '@/styles/form-tokens';
import type { QualityStats, ReliabilityStats } from './service';
import { fetchQuality, fetchReliability } from './service';

const C = PAGEC;

/** 质量卡维度视图：汇总 / 按生成模型 / 按产出通道（agent 子流程） */
type QDim = 'overview' | 'model' | 'agent';
const Q_DIMS: { value: QDim; label: string }[] = [
  { value: 'overview', label: '汇总' },
  { value: 'model', label: '按模型' },
  { value: 'agent', label: '按 Agent' },
];
/* 图表卡片标题图标统一样式：主色、16px，与卡片边框由 pHdr padding 保持 20px 间距 */
const TITLE_ICON: React.CSSProperties = {
  fontSize: 16,
  color: 'var(--db-primary)',
};

const useStyles = createStyles(({ css }) => ({
  kpis: css`display:grid;grid-template-columns:repeat(3,1fr);gap:20px;margin-bottom:28px;@media(max-width:860px){grid-template-columns:repeat(1,1fr);}`,
  kpi: css`border:1px solid var(--db-border);border-radius:14px;padding:20px;background:var(--db-card);`,
  kpiLbl: css`font-size:12px;color:var(--db-muted-fg);margin-bottom:8px;`,
  kpiV: css`font-size:28px;font-weight:700;font-variant-numeric:tabular-nums;line-height:1.2;`,
  kpiSub: css`font-size:12px;color:var(--db-muted-fg);margin-top:4px;`,
  chartsGrid: css`display:grid;grid-template-columns:1fr 1fr;gap:16px;@media(max-width:860px){grid-template-columns:1fr;}`,
  panel: css`border:1px solid var(--db-border);border-radius:14px;overflow:hidden;margin-bottom:24px;`,
  pHdr: css`display:flex;align-items:center;gap:10px;padding:14px 20px;border-bottom:1px solid var(--db-border);`,
  pTitle: css`font-size:15px;font-weight:600;`,
  chart: css`padding:28px 20px;display:flex;align-items:flex-end;gap:6px;height:160px;`,
  barLbl: css`text-align:center;font-size:11px;color:var(--db-muted-fg);margin-top:6px;`,
  infoRow: css`display:flex;justify-content:space-between;padding:12px 20px;border-bottom:1px solid color-mix(in srgb,var(--db-border) 60%,transparent);font-size:13px;&:last-child{border-bottom:none;}`,
  infoLbl: css`color:var(--db-muted-fg);`,
  infoVal: css`font-weight:500;`,
  /* ── 环形图 ── */
  donutWrap: css`display:flex;align-items:center;gap:24px;padding:16px 20px 20px;`,
  donutOuter: css`position:relative;width:130px;height:130px;flex-shrink:0;`,
  donutRing: css`width:100%;height:100%;border-radius:50%;`,
  donutCenter: css`position:absolute;top:50%;left:50%;transform:translate(-50%,-50%);width:76px;height:76px;border-radius:50%;background:var(--db-card);display:flex;flex-direction:column;align-items:center;justify-content:center;`,
  donutTotal: css`font-size:15px;font-weight:700;font-variant-numeric:tabular-nums;line-height:1.2;`,
  donutUnit: css`font-size:11px;color:var(--db-muted-fg);`,
  legendList: css`display:flex;flex-direction:column;gap:6px;min-width:0;flex:1;`,
  legendItem: css`display:flex;align-items:center;gap:6px;font-size:12px;`,
  legendDot: css`width:7px;height:7px;border-radius:50%;flex-shrink:0;`,
  legendName: css`overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--db-muted-fg);`,
  legendVal: css`margin-left:auto;font-weight:500;font-variant-numeric:tabular-nums;flex-shrink:0;`,
  /* ── 热门端点排行 ── */
  endpointRow: css`display:flex;align-items:center;gap:12px;padding:8px 20px;&:first-child{padding-top:20px;}`,
  endpointRank: css`width:24px;height:24px;border-radius:6px;display:flex;align-items:center;justify-content:center;font-size:12px;font-weight:700;flex-shrink:0;background:var(--db-muted);color:var(--db-muted-fg);`,
  endpointName: css`flex:1;font-size:13px;font-family:ui-monospace,SFMono-Regular,Consolas,monospace;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;`,
  endpointCount: css`font-size:13px;font-weight:600;font-variant-numeric:tabular-nums;flex-shrink:0;`,
  endpointBarWrap: css`margin:0 20px 8px;height:3px;border-radius:2px;background:var(--db-muted);overflow:hidden;&:last-child{margin-bottom:22px;}`,
  endpointBar: css`height:100%;border-radius:2px;background:linear-gradient(90deg,var(--db-primary),${C.c1});transition:width .4s;`,
  /* ── 空状态 ── */
  emptyHint: css`padding:40px 20px;text-align:center;font-size:13px;color:var(--db-muted-fg);`,
  /* ── 可靠性：延迟分位三格 ── */
  latBox: css`display:flex;gap:10px;padding:18px 20px;`,
  latCell: css`flex:1;text-align:center;border-radius:10px;padding:10px 4px;background:color-mix(in srgb,var(--db-primary) 6%,transparent);`,
  latL: css`font-size:11px;color:var(--db-muted-fg);`,
  latV: css`font-size:18px;font-weight:700;font-variant-numeric:tabular-nums;margin-top:2px;`,
  /* ── 可靠性：错误分布 chip ── */
  errList: css`display:flex;flex-direction:column;gap:8px;padding:16px 20px;`,
  errRow: css`display:flex;align-items:center;gap:10px;font-size:13px;`,
  chip: css`padding:3px 10px;border-radius:999px;font-size:12px;font-weight:600;`,
  errCount: css`margin-left:auto;font-weight:600;font-variant-numeric:tabular-nums;`,
  errBar: css`height:3px;border-radius:2px;background:var(--db-muted);overflow:hidden;`,
  errFill: css`height:100%;background:linear-gradient(90deg,var(--db-primary),${C.c1});`,
}));

const DashboardPage: React.FC = () => {
  const { styles } = useStyles();
  const [loading, setLoading] = useState(true);
  const [stats, setStats] = useState<any>(null);
  const [trends, setTrends] = useState<any[]>([]);
  const [modelNames, setModelNames] = useState<string[]>([]);
  const [userStats, setUserStats] = useState<any>(null);
  const [convCount, setConvCount] = useState(0);
  const [analysis, setAnalysis] = useState<any>(null);
  const [reliability, setReliability] = useState<ReliabilityStats | null>(null);
  const [quality, setQuality] = useState<QualityStats | null>(null);
  const [qDim, setQDim] = useState<QDim>('overview');
  const [qLoading, setQLoading] = useState(false);

  /** 并行拉取统计端点（stats/trends/users/conversations/analysis/reliability），单个失败以 null/空数组兜底 */
  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [sRes, tRes, uRes, cRes, aRes, rRes] = await Promise.all([
        fetch('/api/v1/models/stats', { credentials: 'include' })
          .then((r) => r.json())
          .catch(() => null),
        fetch('/api/v1/models/trends', { credentials: 'include' })
          .then((r) => r.json())
          .catch(() => ({ daily: [] })),
        fetch('/api/v1/users/stats', { credentials: 'include' })
          .then((r) => r.json())
          .catch(() => null),
        fetch('/api/v1/conversations', { credentials: 'include' })
          .then((r) => r.json())
          .catch(() => []),
        fetch('/api/v1/dashboard/analysis', { credentials: 'include' })
          .then((r) => r.json())
          .catch(() => null),
        fetchReliability().catch(() => null),
      ]);
      setStats(sRes);
      setReliability(rRes);
      // 兼容新旧 API 格式：旧格式 {tokens} → 归一化为 {total, models}
      let dailyData = tRes.daily || [];
      let modelNamesList: string[] = tRes.model_names || [];
      if (
        dailyData.length > 0 &&
        dailyData[0].tokens !== undefined &&
        !dailyData[0].models
      ) {
        modelNamesList = ['Token'];
        dailyData = dailyData.map((d: any) => ({
          date: d.date,
          total: d.tokens,
          models: d.tokens > 0 ? { Token: d.tokens } : {},
        }));
      }
      setTrends(dailyData);
      setModelNames(modelNamesList);
      setUserStats(uRes);
      setConvCount(Array.isArray(cRes) ? cRes.length : 0);
      setAnalysis(aRes);
    } catch {}
    setLoading(false);
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  // 质量归属维度：汇总不带 group_by；按模型/按 Agent 带 group_by 重取（切换即刷新）
  useEffect(() => {
    let alive = true;
    setQLoading(true);
    fetchQuality({ group_by: qDim === 'overview' ? undefined : qDim })
      .then((q) => {
        if (alive) setQuality(q);
      })
      .catch(() => {
        if (alive) setQuality(null);
      })
      .finally(() => {
        if (alive) setQLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [qDim]);

  const maxTokens = Math.max(
    ...trends.flatMap((t: any) =>
      t.models ? Object.values(t.models).map((v: any) => Number(v)) : [],
    ),
    1,
  );
  const fmtK = (n: number) =>
    n >= 1000 ? `${(n / 1000).toFixed(1)}K` : String(n);
  const fmtMs = (v: number | null | undefined) => (v == null ? '—' : `${v}`);
  const fmtPct = (v: number | null | undefined) =>
    v == null ? '—' : `${(v * 100).toFixed(1)}%`;
  const lat = reliability?.latency_ms;
  const errMeta: Record<string, { label: string; bg: string; fg: string }> = {
    timeout: { label: '超时', bg: '#fff1e6', fg: '#d46b08' },
    rate_limit: { label: '限流', bg: '#fffbe6', fg: '#d48806' },
    provider_error: { label: '服务端错误', bg: '#fff1f0', fg: '#cf1322' },
    network: { label: '网络错误', bg: '#f4f0ff', fg: '#722ed1' },
    circuit_open: { label: '熔断', bg: '#f5f5f5', fg: '#595959' },
    other: { label: '其他', bg: '#f0f0f0', fg: '#8c8c8c' },
  };
  const errMetaOf = (t: string) =>
    errMeta[t] || { label: t, bg: '#f0f0f0', fg: '#8c8c8c' };
  const srColor = () => {
    const v = reliability?.success_rate;
    if (v == null) return 'var(--db-muted-fg)';
    if (v >= 0.98) return '#3f8600';
    if (v >= 0.9) return '#d46b08';
    return '#cf1322';
  };
  const maxErrCount = Math.max(
    ...(reliability?.error_top || []).map((e) => e.count || 0),
    1,
  );
  const p95Days = reliability?.by_day || [];
  const maxP95 = Math.max(...p95Days.map((d) => d.p95_ms ?? 0), 1);

  // ── 反馈质量派生 ──
  const satColor = () => {
    const v = quality?.satisfaction_rate;
    if (v == null) return 'var(--db-muted-fg)';
    if (v >= 0.75) return '#3f8600';
    if (v >= 0.5) return '#d46b08';
    return '#cf1322';
  };
  // 分类展示元数据：key → 中文徽标（null = 未分类；未知值兜底回显原始 key，taxonomy 扩展免改）
  const catMetaOf = (cat: string | null) => {
    const meta: Record<string, { label: string; bg: string; fg: string }> = {
      hallucination: { label: '幻觉', bg: '#fff1e6', fg: '#d46b08' },
      unhelpful: { label: '无帮助', bg: '#f0f5ff', fg: '#2f54eb' },
      inaccurate: { label: '不准确', bg: '#fff0f6', fg: '#eb2f96' },
      other: { label: '其他', bg: '#f0f0f0', fg: '#8c8c8c' },
    };
    if (cat === null) return { label: '未分类', bg: '#f4f0ff', fg: '#722ed1' };
    return meta[cat] || { label: cat, bg: '#f5f5f5', fg: '#595959' };
  };
  const maxCatCount = Math.max(
    ...(quality?.by_category || []).map((c) => c.count || 0),
    1,
  );
  const maxFbCount = Math.max(
    ...(quality?.by_day || []).map((d) => d.feedback_count || 0),
    1,
  );
  // 维度组：满意度按组色 + 组键中文标签（_unknown 归"未知"；agent 侧 analysis 为内置数据分析子流程）
  const groupColor = (sr: number | null) => {
    if (sr == null) return 'var(--db-muted-fg)';
    if (sr >= 0.75) return '#3f8600';
    if (sr >= 0.5) return '#d46b08';
    return '#cf1322';
  };
  const dimKeyLabel = (key: string) => {
    if (key === '_unknown') return '未知';
    if (qDim === 'agent' && key === 'analysis') return '数据分析';
    return key;
  };
  // 仅采用与当前维度匹配的分组：切换 qDim 后旧响应的 groups 归空，避免闪现上一维度脏数据
  const qualityGroups =
    qDim === 'overview'
      ? []
      : quality?.dimension === qDim
        ? (quality.groups ?? [])
        : [];
  const maxGroupCount = Math.max(
    ...qualityGroups.map((g) => g.feedback_count || 0),
    1,
  );

  // ── 模型消耗占比（环形图）数据 ──
  // 优先从 dashboard/analysis 获取，失败时 fallback 到 models/stats 的 by_model
  const rawModelDist: any[] = analysis?.model_distribution?.length
    ? analysis.model_distribution
    : (stats?.by_model || []).map((m: any) => ({
        name: m.model,
        tokens: m.tokens,
      }));
  const modelDist: any[] = rawModelDist.filter((m: any) => (m.tokens || 0) > 0);
  const totalModelTokens: number = modelDist.reduce(
    (s: number, m: any) => s + (m.tokens || 0),
    0,
  );
  const donutColors = [C.c1, C.c2, C.c3, C.c4, C.c5];
  // 环形图分段：按各模型占比累加生成 conic-gradient 起止百分比；无数据时整环置灰
  let conicSegments: string[] = [];
  if (modelDist.length > 0 && totalModelTokens > 0) {
    let cum = 0;
    modelDist.forEach((m: any, i: number) => {
      const pct = (m.tokens / totalModelTokens) * 100;
      conicSegments.push(
        `${donutColors[i % donutColors.length]} ${cum.toFixed(1)}% ${(cum + pct).toFixed(1)}%`,
      );
      cum += pct;
    });
  } else {
    conicSegments = [`${C.muted} 0% 100%`];
  }
  const conicGradient = `conic-gradient(${conicSegments.join(', ')})`;

  // ── API 调用趋势数据 ──
  const visitData: any[] = analysis?.visit_data || [];
  const maxVisit = Math.max(...visitData.map((d: any) => d.y || 0), 1);

  // ── 热门端点数据 ──
  const topEndpoints: any[] = analysis?.top_endpoints || [];
  const maxEpCount = Math.max(...topEndpoints.map((e: any) => e.count || 0), 1);

  // ── Token 趋势面板内容（复用，避免重复代码） ──
  const tokenTrendInner =
    trends.length > 0 ? (
      <div>
        <div className={styles.chart} style={{ gap: 12, height: 180 }}>
          {trends.map((t: any) => {
            const colors = [C.c1, C.c2, C.c3, C.c4, C.c5];
            return (
              <div
                key={t.date}
                style={{
                  flex: 1,
                  display: 'flex',
                  flexDirection: 'column',
                  alignItems: 'center',
                }}
              >
                <div
                  style={{ display: 'flex', gap: 4, alignItems: 'flex-end' }}
                >
                  {modelNames.map((name: string, mi: number) => {
                    const modelValue = t.models?.[name] || 0;
                    const barHeight =
                      modelValue > 0
                        ? Math.max(4, (modelValue / maxTokens) * 120)
                        : 0;
                    const col = colors[mi % colors.length];
                    if (modelValue <= 0) return null;
                    return (
                      <div
                        key={name}
                        style={{
                          display: 'flex',
                          flexDirection: 'column',
                          alignItems: 'center',
                        }}
                      >
                        <div
                          style={{
                            fontSize: 11,
                            textAlign: 'center',
                            color: 'var(--db-muted-fg)',
                          }}
                        >
                          {fmtK(modelValue)}
                        </div>
                        <div
                          style={{
                            width: 20,
                            height: barHeight,
                            borderRadius: '4px 4px 0 0',
                            background: col,
                            opacity: 0.85,
                          }}
                        />
                      </div>
                    );
                  })}
                </div>
                <div className={styles.barLbl}>{t.date}</div>
              </div>
            );
          })}
        </div>
        {modelNames.length > 0 && (
          <div
            style={{
              display: 'flex',
              justifyContent: 'center',
              gap: 16,
              padding: '0 20px 16px',
            }}
          >
            {modelNames.map((name: string, mi: number) => {
              const colors = [C.c1, C.c2, C.c3, C.c4, C.c5];
              return (
                <div
                  key={name}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 6,
                    fontSize: 12,
                    color: 'var(--db-muted-fg)',
                  }}
                >
                  <div
                    style={{
                      width: 10,
                      height: 10,
                      borderRadius: 2,
                      background: colors[mi % colors.length],
                    }}
                  />
                  {name}
                </div>
              );
            })}
          </div>
        )}
      </div>
    ) : null;

  return (
    <>
      <PageHeader title="工作台" desc="系统运行概览与关键指标" />

      {/* ── KPI 卡片 ── */}
      <div className={styles.kpis}>
        {[
          ['今日 Token', loading ? '—' : fmtK(stats?.today?.tokens || 0), ''],
          [
            '今日调用',
            loading ? '—' : String(stats?.today?.calls || 0),
            'API 请求',
          ],
          [
            '用户数',
            loading ? '—' : String(userStats?.total || '—'),
            `活跃 ${userStats?.active || 0}`,
          ],
          ['对话数', loading ? '—' : String(convCount), '个'],
          [
            '工作流执行',
            loading
              ? '—'
              : String(analysis?.overview?.workflow_executions ?? 0),
            '次',
          ],
          [
            '连接器调用',
            loading ? '—' : String(analysis?.overview?.connector_calls ?? 0),
            '次',
          ],
        ].map(([label, val, sub]) => (
          <div key={label} className={styles.kpi}>
            <div className={styles.kpiLbl}>{label}</div>
            <div className={styles.kpiV}>{val}</div>
            {sub && <div className={styles.kpiSub}>{sub}</div>}
          </div>
        ))}
      </div>

      {/* ── 可靠性区：成功率/延迟分位 + 错误分布 + P95 趋势 ── */}
      <div style={{ marginBottom: 24 }}>
        <div className={styles.chartsGrid} style={{ marginBottom: 16 }}>
          <div className={styles.panel} style={{ marginBottom: 0 }}>
            <div className={styles.pHdr}>
              <SafetyOutlined style={TITLE_ICON} />
              <span className={styles.pTitle}>调用可靠性（近 7 天）</span>
            </div>
            {reliability ? (
              <>
                <div className={styles.infoRow}>
                  <span className={styles.infoLbl}>成功率</span>
                  <span
                    className={styles.infoVal}
                    style={{ fontSize: 18, fontWeight: 700, color: srColor() }}
                  >
                    {fmtPct(reliability.success_rate)}
                  </span>
                </div>
                <div className={styles.infoRow}>
                  <span className={styles.infoLbl}>总调用 / 失败</span>
                  <span className={styles.infoVal}>
                    {reliability.total_calls}
                    {reliability.error_calls > 0 && (
                      <span style={{ color: '#cf1322', marginLeft: 6 }}>
                        · {reliability.error_calls} 失败
                      </span>
                    )}
                  </span>
                </div>
                <div className={styles.latBox}>
                  {[
                    ['P50', fmtMs(lat?.p50)],
                    ['P95', fmtMs(lat?.p95)],
                    ['P99', fmtMs(lat?.p99)],
                  ].map(([k, v]) => (
                    <div key={k} className={styles.latCell}>
                      <div className={styles.latL}>延迟 {k}</div>
                      <div className={styles.latV}>{v}</div>
                      <div className={styles.latL}>ms</div>
                    </div>
                  ))}
                </div>
              </>
            ) : (
              <div className={styles.emptyHint}>
                {loading ? '加载中…' : '暂无调用数据'}
              </div>
            )}
          </div>

          <div className={styles.panel} style={{ marginBottom: 0 }}>
            <div className={styles.pHdr}>
              <AlertOutlined style={TITLE_ICON} />
              <span className={styles.pTitle}>错误类型分布</span>
            </div>
            {reliability && reliability.error_top.length > 0 ? (
              <div className={styles.errList}>
                {reliability.error_top.map((e) => {
                  const meta = errMetaOf(e.error_type);
                  return (
                    <div key={e.error_type}>
                      <div className={styles.errRow}>
                        <span
                          className={styles.chip}
                          style={{ background: meta.bg, color: meta.fg }}
                        >
                          {meta.label}
                        </span>
                        <span
                          style={{ color: 'var(--db-muted-fg)', fontSize: 12 }}
                        >
                          {e.error_type}
                        </span>
                        <span className={styles.errCount}>{e.count}</span>
                      </div>
                      <div className={styles.errBar}>
                        <div
                          className={styles.errFill}
                          style={{
                            width: `${Math.max(4, (e.count / maxErrCount) * 100)}%`,
                          }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            ) : (
              <div className={styles.emptyHint}>
                {loading ? '加载中…' : '近 7 天无调用失败'}
              </div>
            )}
          </div>
        </div>

        {/* P95 延迟趋势：复用 API 调用趋势的纯 CSS 柱形样式 */}
        <div className={styles.panel}>
          <div className={styles.pHdr}>
            <span className={styles.pTitle}>P95 延迟趋势（近 7 天）</span>
            <span
              style={{
                fontSize: 12,
                color: 'var(--db-muted-fg)',
                marginLeft: 8,
              }}
            >
              单位：ms
            </span>
          </div>
          {p95Days.some((d) => d.p95_ms != null) ? (
            <div style={{ position: 'relative', padding: '20px 20px 24px' }}>
              <div
                style={{
                  display: 'flex',
                  alignItems: 'flex-end',
                  gap: 10,
                  height: 140,
                }}
              >
                {p95Days.map((d) => {
                  const v = d.p95_ms;
                  const h = v == null ? 0 : Math.max(4, (v / maxP95) * 120);
                  const active = v != null;
                  return (
                    <div
                      key={d.date}
                      style={{
                        flex: 1,
                        display: 'flex',
                        flexDirection: 'column',
                        alignItems: 'center',
                        position: 'relative',
                      }}
                    >
                      <span
                        style={{
                          fontSize: 11,
                          color: active ? C.primary : 'var(--db-muted-fg)',
                          marginBottom: 4,
                          fontWeight: active ? 600 : 400,
                        }}
                      >
                        {active ? fmtK(v as number) : '—'}
                      </span>
                      <div
                        style={{
                          width: '100%',
                          maxWidth: 44,
                          height: h,
                          borderRadius: '5px 5px 0 0',
                          background: active
                            ? `linear-gradient(180deg, ${C.c3}, ${C.c4})`
                            : 'var(--db-muted)',
                          opacity: active ? 0.9 : 0.3,
                        }}
                      />
                      <span
                        style={{
                          fontSize: 11,
                          color: 'var(--db-muted-fg)',
                          marginTop: 6,
                        }}
                      >
                        {d.date.slice(5)}
                      </span>
                    </div>
                  );
                })}
              </div>
            </div>
          ) : (
            <div className={styles.emptyHint}>暂无延迟数据</div>
          )}
        </div>
      </div>

      {/* ── 图表区：analysis 存在时用 2×2 网格 ── */}
      {analysis ? (
        <>
          {/* 第一行：Token 趋势 + 模型消耗占比 */}
          <div className={styles.chartsGrid} style={{ marginBottom: 16 }}>
            <div className={styles.panel} style={{ marginBottom: 0 }}>
              <div className={styles.pHdr}>
                <ThunderboltOutlined style={TITLE_ICON} />
                <span className={styles.pTitle}>Token 消耗趋势（近 7 天）</span>
                <span
                  style={{
                    fontSize: 12,
                    color: 'var(--db-muted-fg)',
                    marginLeft: 8,
                  }}
                >
                  单位：Token
                </span>
              </div>
              {tokenTrendInner || (
                <div className={styles.emptyHint}>暂无数据</div>
              )}
            </div>

            <div className={styles.panel} style={{ marginBottom: 0 }}>
              <div className={styles.pHdr}>
                <span className={styles.pTitle}>模型消耗占比</span>
              </div>
              {modelDist.length > 0 && totalModelTokens > 0 ? (
                <div className={styles.donutWrap}>
                  <div className={styles.donutOuter}>
                    <div
                      className={styles.donutRing}
                      style={{ background: conicGradient }}
                    />
                    <div className={styles.donutCenter}>
                      <span className={styles.donutTotal}>
                        {fmtK(totalModelTokens)}
                      </span>
                      <span className={styles.donutUnit}>Token</span>
                    </div>
                  </div>
                  <div className={styles.legendList}>
                    {modelDist.map((m: any, i: number) => (
                      <div key={m.name} className={styles.legendItem}>
                        <div
                          className={styles.legendDot}
                          style={{
                            background: donutColors[i % donutColors.length],
                          }}
                        />
                        <span className={styles.legendName}>{m.name}</span>
                        <span className={styles.legendVal}>
                          {fmtK(m.tokens || 0)}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              ) : (
                <div className={styles.emptyHint}>暂无模型消耗数据</div>
              )}
            </div>
          </div>

          {/* 第二行：API 调用趋势 + 热门端点 */}
          <div className={styles.chartsGrid} style={{ marginBottom: 24 }}>
            <div className={styles.panel} style={{ marginBottom: 0 }}>
              <div className={styles.pHdr}>
                <ApiOutlined style={TITLE_ICON} />
                <span className={styles.pTitle}>API 调用趋势（近 7 天）</span>
              </div>
              {visitData.length > 0 ? (
                <div
                  style={{ position: 'relative', padding: '20px 20px 24px' }}
                >
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'flex-end',
                      gap: 10,
                      height: 140,
                    }}
                  >
                    {visitData.map((d: any, _i: number) => {
                      const barHeight = Math.max(
                        4,
                        ((d.y || 0) / maxVisit) * 120,
                      );
                      const active = (d.y || 0) > 0;
                      return (
                        <div
                          key={d.x}
                          style={{
                            flex: 1,
                            display: 'flex',
                            flexDirection: 'column',
                            alignItems: 'center',
                            position: 'relative',
                          }}
                        >
                          <span
                            style={{
                              fontSize: 11,
                              color: active ? C.primary : 'var(--db-muted-fg)',
                              marginBottom: 4,
                              fontWeight: active ? 600 : 400,
                            }}
                          >
                            {d.y}
                          </span>
                          <div
                            style={{
                              width: '100%',
                              maxWidth: 44,
                              height: barHeight,
                              borderRadius: '5px 5px 0 0',
                              background: active
                                ? `linear-gradient(180deg, ${C.primary}, ${C.c2})`
                                : `var(--db-muted)`,
                              opacity: active ? 0.85 : 0.3,
                            }}
                          />
                          <span
                            style={{
                              fontSize: 11,
                              color: 'var(--db-muted-fg)',
                              marginTop: 6,
                            }}
                          >
                            {/* 日期去年份前缀：YYYY-MM-DD → MM-DD，横轴紧凑展示 */}
                            {d.x.slice(5)}
                          </span>
                        </div>
                      );
                    })}
                  </div>
                </div>
              ) : (
                <div className={styles.emptyHint}>暂无调用数据</div>
              )}
            </div>

            <div className={styles.panel} style={{ marginBottom: 0 }}>
              <div className={styles.pHdr}>
                <TrophyOutlined style={TITLE_ICON} />
                <span className={styles.pTitle}>热门端点 Top 5</span>
              </div>
              {topEndpoints.length > 0 ? (
                <div>
                  {topEndpoints.map((ep: any, i: number) => {
                    const medalColors = [
                      { bg: '#fef3c7', fg: '#b45309' },
                      { bg: '#e5e7eb', fg: '#4b5563' },
                      { bg: '#fed7aa', fg: '#9a3412' },
                    ];
                    const rankStyle =
                      i < 3
                        ? {
                            background: medalColors[i].bg,
                            color: medalColors[i].fg,
                          }
                        : undefined;
                    return (
                      <React.Fragment key={ep.name || i}>
                        <div className={styles.endpointRow}>
                          <span
                            className={styles.endpointRank}
                            style={rankStyle}
                          >
                            #{i + 1}
                          </span>
                          <span className={styles.endpointName} title={ep.name}>
                            {ep.name}
                          </span>
                          <span className={styles.endpointCount}>
                            {ep.count}
                          </span>
                        </div>
                        <div className={styles.endpointBarWrap}>
                          <div
                            className={styles.endpointBar}
                            style={{
                              width: `${Math.max(4, ((ep.count || 0) / maxEpCount) * 100)}%`,
                            }}
                          />
                        </div>
                      </React.Fragment>
                    );
                  })}
                </div>
              ) : (
                <div className={styles.emptyHint}>暂无端点数据</div>
              )}
            </div>
          </div>
        </>
      ) : (
        /* ── analysis 不可用时：Token 趋势单独全宽 ── */
        <div className={styles.panel}>
          <div className={styles.pHdr}>
            <ThunderboltOutlined style={TITLE_ICON} />
            <span className={styles.pTitle}>Token 消耗趋势（近 7 天）</span>
            <span
              style={{
                fontSize: 12,
                color: 'var(--db-muted-fg)',
                marginLeft: 8,
              }}
            >
              单位：Token
            </span>
          </div>
          {tokenTrendInner || <div className={styles.emptyHint}>暂无数据</div>}
        </div>
      )}

      {/* ── 质量区：满意度/分类分布 + 逐日 like/dislike 趋势 ── */}
      <div style={{ marginBottom: 24 }}>
        <div className={styles.chartsGrid} style={{ marginBottom: 16 }}>
          <div className={styles.panel} style={{ marginBottom: 0 }}>
            <div className={styles.pHdr}>
              <LikeOutlined style={TITLE_ICON} />
              <span className={styles.pTitle}>反馈质量（近 7 天）</span>
              <Segmented
                size="small"
                value={qDim}
                options={Q_DIMS}
                onChange={(v) => setQDim(v as QDim)}
                style={{ marginLeft: 'auto' }}
              />
            </div>
            {qDim !== 'overview' ? (
              qualityGroups.length > 0 ? (
                <div className={styles.errList}>
                  {qualityGroups.map((g) => (
                    <div key={g.key}>
                      <div className={styles.errRow}>
                        <span
                          className={styles.chip}
                          style={{ background: '#e6f4ff', color: '#0958d9' }}
                        >
                          {dimKeyLabel(g.key)}
                        </span>
                        <span
                          style={{ color: 'var(--db-muted-fg)', fontSize: 12 }}
                        >
                          {g.key === '_unknown' ? '无归属消息' : g.key}
                        </span>
                        <span className={styles.errCount}>
                          {g.feedback_count} 条
                        </span>
                      </div>
                      <div className={styles.errBar}>
                        <div
                          className={styles.errFill}
                          style={{
                            width: `${Math.max(4, (g.feedback_count / maxGroupCount) * 100)}%`,
                          }}
                        />
                      </div>
                      <div
                        style={{
                          display: 'flex',
                          gap: 14,
                          padding: '2px 20px 10px',
                          fontSize: 12,
                          color: 'var(--db-muted-fg)',
                        }}
                      >
                        <span>
                          满意度{' '}
                          <b style={{ color: groupColor(g.satisfaction_rate) }}>
                            {fmtPct(g.satisfaction_rate)}
                          </b>
                        </span>
                        <span>
                          好评 {g.likes} · 差评 {g.dislikes}
                        </span>
                        <span>
                          已处理 {g.resolved_count}/{g.feedback_count}
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <div className={styles.emptyHint}>
                  {qLoading ? '加载中…' : '该维度暂无反馈'}
                </div>
              )
            ) : quality ? (
              <>
                <div className={styles.infoRow}>
                  <span className={styles.infoLbl}>满意度</span>
                  <span
                    className={styles.infoVal}
                    style={{ fontSize: 18, fontWeight: 700, color: satColor() }}
                  >
                    {fmtPct(quality.satisfaction_rate)}
                  </span>
                </div>
                <div className={styles.infoRow}>
                  <span className={styles.infoLbl}>好评 / 差评</span>
                  <span className={styles.infoVal}>
                    {quality.likes}
                    {quality.dislikes > 0 && (
                      <span style={{ color: '#cf1322', marginLeft: 6 }}>
                        · {quality.dislikes} 差评
                      </span>
                    )}
                  </span>
                </div>
                <div className={styles.infoRow}>
                  <span className={styles.infoLbl}>已处理</span>
                  <span className={styles.infoVal}>
                    {quality.resolved_count} / {quality.total}
                    {quality.resolved_rate != null && (
                      <span
                        style={{ color: 'var(--db-muted-fg)', marginLeft: 6 }}
                      >
                        {fmtPct(quality.resolved_rate)}
                      </span>
                    )}
                  </span>
                </div>
              </>
            ) : (
              <div className={styles.emptyHint}>
                {qLoading ? '加载中…' : '暂无反馈'}
              </div>
            )}
          </div>

          <div className={styles.panel} style={{ marginBottom: 0 }}>
            <div className={styles.pHdr}>
              <TagsOutlined style={TITLE_ICON} />
              <span className={styles.pTitle}>反馈分类分布</span>
            </div>
            {quality && quality.total > 0 ? (
              <div className={styles.errList}>
                {quality.by_category.map((c) => {
                  const meta = catMetaOf(c.category);
                  return (
                    <div key={c.category ?? '__uncategorized__'}>
                      <div className={styles.errRow}>
                        <span
                          className={styles.chip}
                          style={{ background: meta.bg, color: meta.fg }}
                        >
                          {meta.label}
                        </span>
                        <span
                          style={{
                            color: 'var(--db-muted-fg)',
                            fontSize: 12,
                          }}
                        >
                          {c.category ?? '未分类'}
                        </span>
                        <span className={styles.errCount}>{c.count}</span>
                      </div>
                      <div className={styles.errBar}>
                        <div
                          className={styles.errFill}
                          style={{
                            width: `${Math.max(4, (c.count / maxCatCount) * 100)}%`,
                          }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            ) : (
              <div className={styles.emptyHint}>
                {qLoading ? '加载中…' : '近 7 天暂无用户反馈'}
              </div>
            )}
          </div>
        </div>

        {/* 逐日 like/dislike 并列柱（复用多系列并列柱写法，仅绿/红两色） */}
        <div className={styles.panel}>
          <div className={styles.pHdr}>
            <LikeOutlined style={TITLE_ICON} />
            <span className={styles.pTitle}>反馈逐日趋势（近 7 天）</span>
          </div>
          {quality && quality.total > 0 ? (
            <div style={{ position: 'relative', padding: '20px 20px 10px' }}>
              <div
                style={{
                  display: 'flex',
                  alignItems: 'flex-end',
                  gap: 10,
                  height: 140,
                }}
              >
                {quality.by_day.map((d) => {
                  const lh =
                    d.like_count > 0
                      ? Math.max(4, (d.like_count / maxFbCount) * 120)
                      : 0;
                  const dh =
                    d.dislike_count > 0
                      ? Math.max(4, (d.dislike_count / maxFbCount) * 120)
                      : 0;
                  return (
                    <div
                      key={d.date}
                      style={{
                        flex: 1,
                        display: 'flex',
                        flexDirection: 'column',
                        alignItems: 'center',
                      }}
                    >
                      <div
                        style={{
                          display: 'flex',
                          gap: 3,
                          alignItems: 'flex-end',
                          height: 124,
                        }}
                      >
                        <div
                          title={`好评 ${d.like_count}`}
                          style={{
                            width: 13,
                            height: lh,
                            borderRadius: '4px 4px 0 0',
                            background:
                              'linear-gradient(180deg,#52c41a,#3f8600)',
                            opacity: d.like_count > 0 ? 0.9 : 0.15,
                          }}
                        />
                        <div
                          title={`差评 ${d.dislike_count}`}
                          style={{
                            width: 13,
                            height: dh,
                            borderRadius: '4px 4px 0 0',
                            background:
                              'linear-gradient(180deg,#ff7875,#cf1322)',
                            opacity: d.dislike_count > 0 ? 0.9 : 0.15,
                          }}
                        />
                      </div>
                      <span
                        style={{
                          fontSize: 11,
                          color: 'var(--db-muted-fg)',
                          marginTop: 6,
                        }}
                      >
                        {d.date.slice(5)}
                      </span>
                    </div>
                  );
                })}
              </div>
              <div
                style={{
                  display: 'flex',
                  justifyContent: 'center',
                  gap: 16,
                  marginTop: 12,
                  paddingBottom: 10,
                }}
              >
                <span style={{ fontSize: 12, color: 'var(--db-muted-fg)' }}>
                  <span
                    style={{
                      display: 'inline-block',
                      width: 10,
                      height: 10,
                      borderRadius: 2,
                      background: '#3f8600',
                      marginRight: 6,
                    }}
                  />
                  好评
                </span>
                <span style={{ fontSize: 12, color: 'var(--db-muted-fg)' }}>
                  <span
                    style={{
                      display: 'inline-block',
                      width: 10,
                      height: 10,
                      borderRadius: 2,
                      background: '#cf1322',
                      marginRight: 6,
                    }}
                  />
                  差评
                </span>
              </div>
            </div>
          ) : (
            <div className={styles.emptyHint}>
              {qLoading ? '加载中…' : '暂无反馈数据'}
            </div>
          )}
        </div>
      </div>
    </>
  );
};

export default DashboardPage;
