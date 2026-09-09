/**
 * 环境自检报告页（doctor〔F〕）— 后端健康体检可视化。路由: /doctor，仅管理员可见。
 * 数据源 GET /api/v1/settings/doctor（复用 hipos doctor CLI 结果面）。
 * 视觉沿用 usage/settings 白卡描边语言：彩色健康横幅 + 按 group 分组检查卡。
 */

import { ReloadOutlined } from '@ant-design/icons';
import { createStyles } from 'antd-style';
import React, { useCallback, useEffect, useState } from 'react';
import { PageHeader } from '@/components';
import { useAppModal } from '@/infra/useAppMessage';
import { ButtonTokens, FONT_FAMILY } from '@/styles/form-tokens';
import type { DoctorCheck, DoctorReport } from './service';
import { fetchDoctorReport } from './service';

const GREEN = '#16a34a';
const RED = '#ef4444';

/** 失败项修复提示：按检查名给出可执行指引（detail 之外补充"怎么做"） */
const fixHint = (name: string): string | null => {
  if (name === '核心依赖导入')
    return '缺失依赖会阻断启动：进入 hipos-ai 执行 pip install -e . 重装依赖后重测';
  if (name === '配置加载（JWT 安全）')
    return '在 hipos-ai/.env 配置 ≥32 字符随机 JWT_SECRET_KEY，重启后端后重测';
  if (name.startsWith('API key'))
    return '在 hipos-ai/.env 设置 DEEPSEEK_API_KEY 并重启；已配其他厂商 key 可把 LLM_DEFAULT_MODEL 切到其模型';
  if (name === 'DeepSeek /models 可达')
    return '检查网络与 DEEPSEEK_BASE_URL；若返回 401/403 说明 key 无效或额度受限，请更新 DEEPSEEK_API_KEY';
  if (name === '迁移对齐')
    return '在 hipos-ai 目录运行 alembic upgrade head 对齐迁移后再重新检测';
  return null;
};

const useStyles = createStyles(({ css }) => ({
  /* 健康横幅：全宽圆角白卡 + 语义底色，同 kpi 卡描边 */
  banner: css`
    display:flex;align-items:center;gap:14px;border:1px solid var(--db-border);
    border-radius:14px;padding:18px 22px;margin-bottom:24px;background:var(--db-card);
  `,
  bIcon: css`
    width:40px;height:40px;flex-shrink:0;border-radius:50%;display:grid;place-items:center;
    font-size:20px;font-weight:700;color:#fff;
  `,
  bTitle: css`font-size:16px;font-weight:700;margin-bottom:4px;`,
  bSub: css`font-size:13px;color:var(--db-muted-fg);`,
  groups: css`display:flex;flex-direction:column;gap:20px;`,
  card: css`border:1px solid var(--db-border);border-radius:14px;overflow:hidden;background:var(--db-card);`,
  gHdr: css`
    display:flex;align-items:center;gap:8px;padding:13px 20px;border-bottom:1px solid var(--db-border);
    background:color-mix(in srgb,var(--db-muted) 22%,transparent);
  `,
  gTitle: css`font-size:14px;font-weight:600;`,
  gCount: css`font-size:12px;color:var(--db-muted-fg);margin-left:auto;`,
  row: css`
    display:flex;align-items:flex-start;gap:12px;padding:14px 20px;
    border-bottom:1px solid color-mix(in srgb,var(--db-border) 60%,transparent);
    &:last-child{border-bottom:none;}
  `,
  mark: css`
    width:20px;height:20px;flex-shrink:0;margin-top:1px;border-radius:50%;
    display:grid;place-items:center;color:#fff;font-size:12px;font-weight:700;line-height:1;
  `,
  body: css`flex:1;min-width:0;`,
  nameLine: css`display:flex;align-items:center;gap:8px;font-size:13px;font-weight:600;`,
  name: css`font-size:13px;font-weight:600;`,
  status: css`font-size:11px;font-weight:600;padding:1px 8px;border-radius:999px;`,
  detail: css`font-size:12px;color:var(--db-muted-fg);margin-top:3px;line-height:1.5;word-break:break-all;`,
  hint: css`
    margin-top:8px;padding:7px 11px;border-radius:8px;font:500 12px/1.5 ${FONT_FAMILY};
    background:color-mix(in srgb,var(--db-primary) 8%,transparent);
  `,
  meta: css`
    display:flex;align-items:center;gap:6px;margin-top:18px;font-size:12px;
    color:var(--db-muted-fg);flex-wrap:wrap;
  `,
  mono: css`font-family:ui-monospace,SFMono-Regular,Consolas,monospace;`,
  empty: css`padding:44px 20px;text-align:center;font-size:13px;color:var(--db-muted-fg);`,
}));

const fmtTime = (iso: string): string => {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const p = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
};

const DoctorPage: React.FC = () => {
  const { styles } = useStyles();
  const modal = useAppModal();
  const [report, setReport] = useState<DoctorReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(false);
    try {
      setReport(await fetchDoctorReport());
    } catch {
      setError(true);
      setReport(null);
    }
    setLoading(false);
  }, []);

  /** 重新检测：先确认再执行（重新跑一次全量后端体检）。 */
  const handleRecheck = () => {
    modal.confirm({
      title: '确认重新检测？',
      content:
        '将重新执行后端依赖 / 配置 / API key / 迁移对齐 自检，过程需数秒。',
      okText: '重新检测',
      cancelText: '取消',
      onOk: () => {
        void load();
      },
    });
  };

  useEffect(() => {
    load();
  }, [load]);

  const failed = report ? report.checks.filter((c) => !c.ok).length : 0;
  const groups = report
    ? [
        ...report.checks
          .reduce((acc, c) => {
            const list = acc.get(c.group) ?? [];
            list.push(c);
            acc.set(c.group, list);
            return acc;
          }, new Map<string, DoctorCheck[]>())
          .entries(),
      ]
    : [];

  const btnP: React.CSSProperties = {
    display: 'inline-flex',
    alignItems: 'center',
    gap: ButtonTokens.gap,
    height: ButtonTokens.height,
    padding: ButtonTokens.padding,
    border: '1px solid transparent',
    borderRadius: ButtonTokens.radiusPill,
    background: ButtonTokens.primaryBg,
    color: ButtonTokens.primaryFg,
    font: ButtonTokens.font,
    fontFamily: FONT_FAMILY,
    cursor: 'pointer',
  };

  return (
    <>
      <PageHeader
        title="环境自检"
        desc="后端依赖 / 配置 / API key / 迁移对齐 体检报告（等价于 hipos doctor，仅管理员）"
        actions={
          <button
            type="button"
            style={btnP}
            onClick={handleRecheck}
            disabled={loading}
          >
            <ReloadOutlined style={{ fontSize: 13 }} />
            {loading ? '检测中…' : '重新检测'}
          </button>
        }
      />

      {loading && report === null ? (
        <div className={styles.empty}>正在检测后端环境…</div>
      ) : error ? (
        <div className={styles.banner}>
          <span className={styles.bIcon} style={{ background: RED }}>
            ✗
          </span>
          <div>
            <div className={styles.bTitle}>无法获取自检报告</div>
            <div className={styles.bSub}>
              后端接口不可达或当前账号无权限，请确认已登录管理员后重试
            </div>
          </div>
        </div>
      ) : report ? (
        <>
          {/* 健康横幅 */}
          <div className={styles.banner}>
            <span
              className={styles.bIcon}
              style={{ background: report.healthy ? GREEN : RED }}
            >
              {report.healthy ? '✓' : '✗'}
            </span>
            <div>
              <div
                className={styles.bTitle}
                style={{ color: report.healthy ? GREEN : RED }}
              >
                {report.healthy ? '环境就绪' : `发现 ${failed} 项待处理`}
              </div>
              <div className={styles.bSub}>
                {report.healthy
                  ? '依赖 / 配置 / API key / 迁移全部通过'
                  : '按下方检查卡逐项修复，处理完成后点右上「重新检测」'}{' '}
                · 共 {report.checks.length} 项
              </div>
            </div>
          </div>

          {/* 按 group 分组的检查卡 */}
          <div className={styles.groups}>
            {groups.map(([group, items]) => {
              const okCount = items.filter((c) => c.ok).length;
              return (
                <div key={group} className={styles.card}>
                  <div className={styles.gHdr}>
                    <span className={styles.gTitle}>{group}</span>
                    <span className={styles.gCount}>
                      {okCount}/{items.length} 通过
                    </span>
                  </div>
                  {items.map((c) => {
                    const ok = c.ok;
                    const hint = ok ? null : fixHint(c.name);
                    return (
                      <div key={c.name} className={styles.row}>
                        <span
                          className={styles.mark}
                          style={{ background: ok ? GREEN : RED }}
                        >
                          {ok ? '✓' : '✗'}
                        </span>
                        <div className={styles.body}>
                          <div className={styles.nameLine}>
                            <span className={styles.name}>{c.name}</span>
                            <span
                              className={styles.status}
                              style={{
                                color: ok ? GREEN : RED,
                                background: `color-mix(in srgb, ${ok ? GREEN : RED} 12%, transparent)`,
                              }}
                            >
                              {ok ? '通过' : '待处理'}
                            </span>
                          </div>
                          <div className={styles.detail}>{c.detail}</div>
                          {hint && (
                            <div className={styles.hint}>修复：{hint}</div>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              );
            })}
          </div>

          {/* 环境元信息 */}
          <div className={styles.meta}>
            <span>后端目录</span>
            <span className={styles.mono}>{report.backend_dir}</span>
            <span style={{ margin: '0 4px' }}>·</span>
            <span>检测时间</span>
            <span className={styles.mono}>{fmtTime(report.generated_at)}</span>
          </div>
        </>
      ) : null}
    </>
  );
};

export default DoctorPage;
