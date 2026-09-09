/** 系统设置页 —— 通用/模型/安全/可观测性/关于 五个 Tab，读写后端配置。路由: /settings */
import { history, useModel } from '@umijs/max';
import { createStyles } from 'antd-style';
import React, { useCallback, useEffect, useState } from 'react';
import {
  Chip,
  FormField,
  PageHeader,
  SelectInput,
  TextInput,
} from '@/components';
import { useAppMessage, useAppModal } from '@/infra/useAppMessage';
import { ButtonTokens, FONT_FAMILY } from '@/styles/form-tokens';
import type { DoctorReport } from '../doctor/service';
import { fetchDoctorReport } from '../doctor/service';
import type { ModelItem } from '../models/service';
import { fetchModels } from '../models/service';
import type { AboutInfo, ObservabilityStatus } from './service';
import {
  fetchAbout,
  fetchObservability,
  fetchSettings,
  updateSettings as saveSettings,
} from './service';

const TABS = ['通用配置', '模型配置', '安全设置', '可观测性', '关于'];

const useStyles = createStyles(({ css }) => ({
  btnO: css`display:inline-flex;align-items:center;justify-content:center;gap:${ButtonTokens.gap};height:${ButtonTokens.height};padding:${ButtonTokens.padding};border:1px solid ${ButtonTokens.secondaryBorder};border-radius:${ButtonTokens.radiusPill};background:${ButtonTokens.secondaryBg};color:${ButtonTokens.secondaryFg};font:${ButtonTokens.font} ${FONT_FAMILY};cursor:pointer;transition:background .14s;&:hover{background:${ButtonTokens.secondaryHoverBg};}`,
  btnP: css`display:inline-flex;align-items:center;justify-content:center;gap:${ButtonTokens.gap};height:${ButtonTokens.height};padding:${ButtonTokens.padding};border:1px solid transparent;border-radius:${ButtonTokens.radiusPill};background:${ButtonTokens.primaryBg};color:${ButtonTokens.primaryFg};font:${ButtonTokens.font} ${FONT_FAMILY};cursor:pointer;transition:opacity .14s;&:hover{opacity:.9;}`,
  tab: css`display:flex;align-items:center;width:100%;padding:10px 16px;border:none;border-left:2px solid transparent;border-radius:0 8px 8px 0;background:transparent;color:var(--db-muted-fg);font:500 13px ${FONT_FAMILY};text-align:left;cursor:pointer;transition:background .14s,color .14s;&:hover{background:color-mix(in srgb,var(--db-bg) 64%,var(--db-muted));}`,
  /* ── 顶部横向 Tab ── */
  topTabBar: css`display:flex;gap:0;margin-bottom:28px;border-bottom:1px solid var(--db-border);@media(max-width:860px){overflow-x:auto;}`,
  topTabItem: css`
    position:relative;padding:13px 24px;border:none;background:transparent;
    color:var(--db-muted-fg);font-size:13px;font-weight:500;font-family:${FONT_FAMILY};
    white-space:nowrap;flex-shrink:0;
    cursor:pointer;transition:color .18s;
    &:hover{color:var(--db-fg);}
    &::after{
      content:'';position:absolute;bottom:-1px;left:50%;transform:translateX(-50%);
      width:0;height:2.5px;border-radius:2px;background:var(--db-primary);
      transition:width .25s ease;
    }
  `,
  topTabActive: css`
    color:var(--db-primary);font-weight:600;
    &::after{width:calc(100% - 32px);}
  `,
  content: css`flex:1;min-width:0;display:flex;flex-direction:column;gap:24px;`,
  section: css`border:1px solid var(--db-border);border-radius:14px;padding:24px;`,
  sH2: css`margin:0 0 20px;font-size:15px;font-weight:600;`,
  toggleRow: css`display:flex;align-items:center;justify-content:space-between;max-width:320px;`,
  toggleLbl: css`font-size:13px;font-weight:600;`,
  toggleBtn: css`width:40px;height:22px;border-radius:11px;border:0;background:var(--db-primary);position:relative;cursor:pointer;transition:background .2s;&.off{background:var(--db-muted-fg);}&::after{content:'';position:absolute;top:2px;left:20px;width:18px;height:18px;border-radius:50%;background:var(--db-bg);transition:left .2s;box-shadow:0 1px 2px color-mix(in srgb,var(--db-fg) 10%,transparent);}&.off::after{left:2px;}`,
  rangeRow: css`display:flex;align-items:center;gap:12px;max-width:320px;`,
  range: css`flex:1;height:4px;appearance:none;background:var(--db-border);border-radius:2px;outline:none;cursor:pointer;&::-webkit-slider-thumb{appearance:none;width:16px;height:16px;border-radius:50%;background:var(--db-primary);border:2px solid var(--db-bg);box-shadow:0 1px 3px color-mix(in srgb,var(--db-fg) 15%,transparent);cursor:pointer;}&::-moz-range-thumb{width:16px;height:16px;border-radius:50%;background:var(--db-primary);border:2px solid var(--db-bg);box-shadow:0 1px 3px color-mix(in srgb,var(--db-fg) 15%,transparent);cursor:pointer;}`,
  rangeVal: css`font-variant-numeric:tabular-nums;font-size:13px;font-weight:500;min-width:32px;text-align:right;`,
  secRow: css`display:flex;align-items:center;justify-content:space-between;padding:12px 0;border-bottom:1px solid color-mix(in srgb,var(--db-border) 60%,transparent);&:last-child{border-bottom:0;}`,
  secLbl: css`font-size:13px;font-weight:500;margin-bottom:2px;`,
  secSub: css`font-size:13px;color:var(--db-muted-fg);`,
  secRight: css`display:flex;align-items:center;gap:8px;flex-shrink:0;`,
  secInput: css`width:80px;height:42px;padding:0 12px;border:1px solid var(--db-border);border-radius:12px;background:var(--db-card);color:var(--db-fg);font:13px ${FONT_FAMILY};outline:none;text-align:right;font-variant-numeric:tabular-nums;transition:border-color .16s,box-shadow .16s;&:focus{border-color:var(--db-primary);box-shadow:0 0 0 3px color-mix(in srgb,var(--db-primary) 18%,transparent);}`,
  secUnit: css`font-size:13px;color:var(--db-muted-fg);white-space:nowrap;`,
}));

const SettingsPage: React.FC = () => {
  const { styles } = useStyles();
  const messageApi = useAppMessage();
  const modal = useAppModal();
  const { initialState } = useModel('@@initialState');
  // doctor 端点仅管理员可用（后端 get_admin_user），非 admin 拉取会 403 → 隐藏角标
  const isAdmin = initialState?.currentUser?.access === 'admin';
  const [tab, setTab] = useState(0);
  const [loading, setLoading] = useState(false);

  // 环境自检摘要角标：进入即拉 doctor 报告，点按跳 /doctor 详情
  const [doctor, setDoctor] = useState<DoctorReport | null>(null);
  const [docLoading, setDocLoading] = useState(false);

  // ── 状态：表单编辑值 + 关于信息 + 可观测性诊断 ──
  // 配置
  const [appName, setAppName] = useState('');
  const [model, setModel] = useState('');
  const [availableModels, setAvailableModels] = useState<ModelItem[]>([]);
  const [ctxLen, setCtxLen] = useState('');
  const [stream, setStream] = useState(true);
  const [temp, setTemp] = useState(0.7);
  const [injection, setInjection] = useState(true);
  const [mask, setMask] = useState(true);
  const [audit, setAudit] = useState(true);
  const [rateLimit, setRateLimit] = useState('');
  // 会话成本预算上限：'' = 不限额；后端契约 0/None 均 = 关（test_session_budget），空串存 0 可清
  const [budget, setBudget] = useState('');
  // 关于
  const [about, setAbout] = useState<AboutInfo | null>(null);

  // 可观测性
  const [observability, setObservability] =
    useState<ObservabilityStatus | null>(null);
  const [obsLoading, setObsLoading] = useState(false);

  // ── 数据加载与保存 ──
  /** 初始加载：并行拉取设置/关于/模型列表；about 与 models 失败时兜底，不影响整体 */
  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [s, abt, modelList] = await Promise.all([
        fetchSettings(),
        fetchAbout().catch(() => null as AboutInfo | null),
        fetchModels().catch(() => ({ models: [] as ModelItem[] }) as any),
      ]);
      setAppName(s.app_name);
      setModel(s.default_model);
      setCtxLen(String(s.max_context_length));
      setStream(s.stream_enabled);
      setTemp(s.temperature);
      setInjection(s.guard_injection);
      setMask(s.guard_mask);
      setAudit(s.audit_enabled);
      setRateLimit(String(s.rate_limit_per_min));
      setBudget(
        s.chat_budget_per_session ? String(s.chat_budget_per_session) : '',
      );
      setAbout(abt);
      setAvailableModels(
        Array.isArray(modelList) ? modelList : (modelList as any)?.models || [],
      );
    } catch {
      /* ignore */
    }
    setLoading(false);
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  // 惰性诊断：进入可观测性 Tab 且未拉取过才请求；「刷新诊断」清空后再次进入触发重拉
  useEffect(() => {
    if (tab === 3 && !observability) {
      setObsLoading(true);
      fetchObservability()
        .then(setObservability)
        .catch(() => {})
        .finally(() => setObsLoading(false));
    }
  }, [tab, observability]);

  // 角标 doctor 摘要：仅 admin 进入即拉一次；失败静默（角标降级隐藏，不影响设置主流程）
  useEffect(() => {
    if (!isAdmin) return;
    let alive = true;
    setDocLoading(true);
    fetchDoctorReport()
      .then((r) => {
        if (alive) setDoctor(r);
      })
      .catch(() => {})
      .finally(() => {
        if (alive) setDocLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [isAdmin]);

  /** 保存：把各独立编辑 state 组装为 SettingsUpdateData 提交；成功后提示，表单值即为最新已存值 */
  const handleSave = async () => {
    try {
      await saveSettings({
        app_name: appName,
        default_model: model,
        max_context_length: Number(ctxLen) || 32768,
        stream_enabled: stream,
        temperature: temp,
        rate_limit_per_min: Number(rateLimit) || 100,
        chat_budget_per_session: budget.trim() === '' ? 0 : Number(budget),
        guard_injection: injection,
        guard_mask: mask,
        audit_enabled: audit,
      });
      messageApi.success('保存成功');
    } catch {
      messageApi.error('保存失败');
    }
  };

  // 环境自检角标：绿=环境就绪 / 红=有失败项 / 检测中→灰 / 拉取失败(doctor 为 null 且非加载中)→隐藏
  const doctorFailed = doctor ? doctor.checks.filter((c) => !c.ok).length : 0;
  const doctorBusy = docLoading && !doctor;
  const doctorDown = !doctor && !docLoading;
  const doctorOk = !!doctor && doctor.healthy;

  return (
    <>
      <PageHeader
        title="系统设置"
        desc="应用配置、安全设置与可观测性管理"
        actions={
          <>
            {isAdmin && !doctorDown && (
              <button
                type="button"
                onClick={() => history.push('/doctor')}
                disabled={doctorBusy}
                title="查看完整环境自检报告"
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: 6,
                  height: 32,
                  padding: '0 14px',
                  border: `1px solid ${
                    doctorBusy
                      ? 'var(--db-border)'
                      : doctorOk
                        ? '#22c55e'
                        : '#ef4444'
                  }`,
                  borderRadius: 999,
                  background: doctorBusy
                    ? 'var(--db-card)'
                    : `color-mix(in srgb, ${doctorOk ? '#22c55e' : '#ef4444'} 8%, transparent)`,
                  color: doctorBusy
                    ? 'var(--db-muted-fg)'
                    : doctorOk
                      ? '#16a34a'
                      : '#dc2626',
                  fontSize: 12,
                  fontWeight: 500,
                  fontFamily: FONT_FAMILY,
                  cursor: doctorBusy ? 'default' : 'pointer',
                }}
              >
                <span
                  style={{
                    width: 8,
                    height: 8,
                    borderRadius: '50%',
                    background: doctorBusy
                      ? 'var(--db-muted-fg)'
                      : doctorOk
                        ? '#22c55e'
                        : '#ef4444',
                  }}
                />
                {doctorBusy
                  ? '检测中…'
                  : doctorOk
                    ? '环境就绪'
                    : `${doctorFailed} 项待处理`}
              </button>
            )}
            <button
              type="button"
              className={styles.btnP}
              onClick={handleSave}
              disabled={loading}
            >
              保存
            </button>
            <button
              type="button"
              className={styles.btnO}
              onClick={() => {
                modal.confirm({
                  title: '重置配置',
                  content: '确定要重置为后端当前保存的配置吗？',
                  okText: '确定',
                  cancelText: '取消',
                  onOk: () => load(),
                });
              }}
              disabled={loading}
            >
              重置
            </button>
          </>
        }
      />
      {/* 顶部标签 */}
      <nav className={styles.topTabBar}>
        {TABS.map((t, i) => (
          <button
            key={t}
            type="button"
            onClick={() => setTab(i)}
            className={
              tab === i
                ? `${styles.topTabItem} ${styles.topTabActive}`
                : styles.topTabItem
            }
          >
            {t}
          </button>
        ))}
      </nav>
      <div className={styles.content}>
        {/* 通用配置 */}
        {tab === 0 && (
          <div className={styles.section}>
            <h2 className={styles.sH2}>通用配置</h2>
            <FormField label="应用名称" style={{ marginBottom: 24 }}>
              <TextInput
                style={{ maxWidth: 320, fontVariantNumeric: 'tabular-nums' }}
                value={appName}
                onChange={(e) => setAppName(e.target.value)}
              />
            </FormField>
            <div className={styles.secRow} style={{ marginTop: 14 }}>
              <div>
                <div className={styles.secLbl}>API 速率限制</div>
                <div className={styles.secSub}>
                  限制单个用户每分钟的 API 调用次数
                </div>
              </div>
              <div className={styles.secRight}>
                <input
                  className={styles.secInput}
                  type="number"
                  value={rateLimit}
                  onChange={(e) => setRateLimit(e.target.value)}
                />
                <span className={styles.secUnit}>次/分钟</span>
              </div>
            </div>
            <div className={styles.secRow} style={{ marginTop: 8 }}>
              <div>
                <div className={styles.secLbl}>会话成本预算上限</div>
                <div className={styles.secSub}>
                  单会话 LLM 成本上限（USD），每轮注入并在超限时中止；留空 =
                  不限额
                </div>
              </div>
              <div className={styles.secRight}>
                <input
                  className={styles.secInput}
                  type="number"
                  min="0"
                  step="0.01"
                  placeholder="不限"
                  value={budget}
                  onChange={(e) => setBudget(e.target.value)}
                />
                <span className={styles.secUnit}>USD</span>
              </div>
            </div>
          </div>
        )}

        {/* 模型配置 */}
        {tab === 1 && (
          <div className={styles.section}>
            <h2 className={styles.sH2}>模型配置</h2>
            <FormField label="默认模型" style={{ marginBottom: 24 }}>
              <SelectInput
                style={{ maxWidth: 320 }}
                value={model}
                onChange={(e) => setModel(e.target.value)}
              >
                {availableModels.length === 0 && (
                  <option value={model}>{model || 'deepseek-v4-flash'}</option>
                )}
                {availableModels.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name}
                  </option>
                ))}
              </SelectInput>
            </FormField>
            <FormField label="最大上下文长度" style={{ marginBottom: 24 }}>
              <TextInput
                type="number"
                style={{ maxWidth: 320, fontVariantNumeric: 'tabular-nums' }}
                value={ctxLen}
                onChange={(e) => setCtxLen(e.target.value)}
              />
            </FormField>
            <div style={{ marginBottom: 24 }}>
              <div className={styles.toggleRow}>
                <label className={styles.toggleLbl} htmlFor="set-stream">
                  流式响应
                </label>
                {/* 开关即时保存：先本地翻转 UI，保存失败回滚 */}
                <button
                  id="set-stream"
                  type="button"
                  className={`${styles.toggleBtn}${stream ? '' : ' off'}`}
                  onClick={async () => {
                    const newStream = !stream;
                    setStream(newStream);
                    try {
                      await saveSettings({ stream_enabled: newStream });
                      messageApi.success('已更新');
                    } catch {
                      setStream(!newStream);
                      messageApi.error('更新失败');
                    }
                  }}
                />
              </div>
            </div>
            <FormField label="温度默认值">
              <div className={styles.rangeRow}>
                <input
                  className={styles.range}
                  type="range"
                  min="0"
                  max="2"
                  step="0.1"
                  value={temp}
                  onChange={(e) => setTemp(parseFloat(e.target.value))}
                  onMouseUp={async () => {
                    try {
                      await saveSettings({ temperature: temp });
                      messageApi.success('温度已保存');
                    } catch {
                      messageApi.error('保存失败');
                    }
                  }}
                />
                <span className={styles.rangeVal}>{temp.toFixed(1)}</span>
              </div>
            </FormField>
          </div>
        )}

        {/* 安全设置 */}
        {tab === 2 && (
          <div className={styles.section}>
            <h2 className={styles.sH2}>安全设置</h2>
            <div className={styles.secRow}>
              <div>
                <div className={styles.secLbl}>提示词注入防御</div>
                <div className={styles.secSub}>
                  自动检测并拦截恶意提示词注入请求
                </div>
              </div>
              <button
                type="button"
                className={`${styles.toggleBtn}${injection ? '' : ' off'}`}
                onClick={async () => {
                  const newInjection = !injection;
                  setInjection(newInjection);
                  try {
                    await saveSettings({ guard_injection: newInjection });
                    messageApi.success('已更新');
                  } catch {
                    setInjection(!newInjection);
                    messageApi.error('更新失败');
                  }
                }}
              />
            </div>
            <div className={styles.secRow}>
              <div>
                <div className={styles.secLbl}>敏感数据脱敏</div>
                <div className={styles.secSub}>
                  自动脱敏日志中的用户隐私和敏感信息
                </div>
              </div>
              <button
                type="button"
                className={`${styles.toggleBtn}${mask ? '' : ' off'}`}
                onClick={async () => {
                  const newMask = !mask;
                  setMask(newMask);
                  try {
                    await saveSettings({ guard_mask: newMask });
                    messageApi.success('已更新');
                  } catch {
                    setMask(!newMask);
                    messageApi.error('更新失败');
                  }
                }}
              />
            </div>
            <div className={styles.secRow}>
              <div>
                <div className={styles.secLbl}>审计日志</div>
                <div className={styles.secSub}>
                  记录所有 API 调用和系统操作日志
                </div>
              </div>
              <button
                type="button"
                className={`${styles.toggleBtn}${audit ? '' : ' off'}`}
                onClick={async () => {
                  const newAudit = !audit;
                  setAudit(newAudit);
                  try {
                    await saveSettings({ audit_enabled: newAudit });
                    messageApi.success('已更新');
                  } catch {
                    setAudit(!newAudit);
                    messageApi.error('更新失败');
                  }
                }}
              />
            </div>
          </div>
        )}

        {/* 可观测性 */}
        {tab === 3 && (
          <>
            {observability && (
              <div className={styles.section} style={{ marginBottom: 16 }}>
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 12,
                    marginBottom: 18,
                  }}
                >
                  <span
                    style={{
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: 6,
                      padding: '4px 14px',
                      borderRadius: 999,
                      fontSize: 12,
                      fontWeight: 500,
                      background:
                        observability.overall_status === 'healthy'
                          ? 'color-mix(in srgb, #22c55e 14%, transparent)'
                          : 'color-mix(in srgb, #f59e0b 14%, transparent)',
                      color:
                        observability.overall_status === 'healthy'
                          ? '#16a34a'
                          : '#b45309',
                    }}
                  >
                    <span
                      style={{
                        width: 8,
                        height: 8,
                        borderRadius: '50%',
                        background:
                          observability.overall_status === 'healthy'
                            ? '#22c55e'
                            : '#f59e0b',
                      }}
                    />
                    {observability.overall_status === 'healthy'
                      ? '全部正常'
                      : '部分异常'}
                  </span>
                  <span style={{ fontSize: 13, color: 'var(--db-muted-fg)' }}>
                    {observability.healthy_count} / {observability.total_count}{' '}
                    组件健康
                  </span>
                  <div style={{ flex: 1 }} />
                  <button
                    type="button"
                    onClick={() => {
                      setObservability(null);
                    }}
                    style={{
                      height: 32,
                      padding: '0 12px',
                      border: '1px solid var(--db-border)',
                      borderRadius: 8,
                      background: 'transparent',
                      color: 'var(--db-muted-fg)',
                      fontSize: 12,
                      cursor: 'pointer',
                    }}
                  >
                    刷新诊断
                  </button>
                </div>
              </div>
            )}

            <div className={styles.section}>
              <h2 className={styles.sH2}>组件诊断</h2>
              {obsLoading ? (
                <div
                  style={{
                    padding: 24,
                    textAlign: 'center',
                    color: 'var(--db-muted-fg)',
                    fontSize: 14,
                  }}
                >
                  正在诊断各组件...
                </div>
              ) : observability ? (
                observability.components.map((comp) => {
                  const statusColors: Record<
                    string,
                    { bg: string; dot: string; text: string; label: string }
                  > = {
                    healthy: {
                      bg: 'color-mix(in srgb, #22c55e 8%, transparent)',
                      dot: '#22c55e',
                      text: '#16a34a',
                      label: '运行中',
                    },
                    warning: {
                      bg: 'color-mix(in srgb, #f59e0b 8%, transparent)',
                      dot: '#f59e0b',
                      text: '#b45309',
                      label: '待配置',
                    },
                    inactive: {
                      bg: 'color-mix(in srgb, var(--db-muted-fg) 8%, transparent)',
                      dot: 'var(--db-muted-fg)',
                      text: 'var(--db-muted-fg)',
                      label: '未启用',
                    },
                  };
                  const sc = statusColors[comp.status] || statusColors.inactive;
                  return (
                    <div
                      key={comp.key}
                      className={styles.secRow}
                      style={{
                        background: sc.bg,
                        borderRadius: 10,
                        padding: '12px 16px',
                        marginBottom: 8,
                      }}
                    >
                      <div style={{ flex: 1 }}>
                        <div
                          style={{
                            display: 'flex',
                            alignItems: 'center',
                            gap: 8,
                          }}
                        >
                          <span
                            style={{
                              width: 6,
                              height: 6,
                              borderRadius: '50%',
                              background: sc.dot,
                              flexShrink: 0,
                            }}
                          />
                          <span style={{ fontSize: 13, fontWeight: 500 }}>
                            {comp.name}
                          </span>
                          <span
                            style={{
                              fontSize: 11,
                              fontWeight: 600,
                              padding: '1px 8px',
                              borderRadius: 999,
                              background: sc.bg,
                              color: sc.text,
                            }}
                          >
                            {sc.label}
                          </span>
                        </div>
                        <div
                          style={{
                            fontSize: 12,
                            color: 'var(--db-muted-fg)',
                            marginTop: 4,
                            marginLeft: 14,
                          }}
                        >
                          {comp.detail}
                        </div>
                      </div>
                      <div style={{ display: 'flex', gap: 8, flexShrink: 0 }}>
                        {comp.installed ? (
                          <Chip size="sm" tone="ok">
                            SDK 已安装
                          </Chip>
                        ) : (
                          <Chip size="sm" tone="off">
                            未安装
                          </Chip>
                        )}
                        {comp.configured ? (
                          <Chip size="sm" tone="ok">
                            已配置
                          </Chip>
                        ) : (
                          <Chip size="sm" tone="off">
                            未配置
                          </Chip>
                        )}
                      </div>
                    </div>
                  );
                })
              ) : (
                <div
                  style={{
                    padding: 24,
                    textAlign: 'center',
                    color: 'var(--db-muted-fg)',
                    fontSize: 14,
                  }}
                >
                  切换到可观测性标签自动诊断
                </div>
              )}
            </div>
          </>
        )}

        {/* 关于 */}
        {tab === 4 && about && (
          <div className={styles.section}>
            <h2 className={styles.sH2}>关于</h2>
            <div
              style={{
                display: 'grid',
                gap: 14,
                gridTemplateColumns: '1fr 1fr',
              }}
            >
              {/* 关于信息：键值对数组渲染为两列网格 */}
              {[
                ['应用名称', about.name],
                ['版本', about.version],
                ['提交哈希', about.commit || '—'],
                ['Python', about.python],
                ['后端框架', about.framework],
                ['前端框架', about.frontend],
                ['描述', about.description],
              ].map(([label, value]) => (
                <div key={label}>
                  <div className={styles.secLbl}>{label}</div>
                  <div
                    style={{
                      fontSize: 13,
                      color: 'var(--db-fg)',
                      marginTop: 2,
                    }}
                  >
                    {value}
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </>
  );
};
export default SettingsPage;
