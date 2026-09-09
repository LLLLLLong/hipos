/** 通知中心 —— 通知列表 + 未读计数 + 分类筛选 + 30s 轮询。路由: /notifications */
import { history } from '@umijs/max';
import { createStyles } from 'antd-style';
import React, { useCallback, useEffect, useState } from 'react';
import { SvgIcon } from '@/components';
import { ButtonTokens, FONT_FAMILY, PAGEC } from '@/styles/form-tokens';
import type { NotifItem } from './service';
import { fetchNotifs, markAllRead, markRead } from './service';

const C = PAGEC;

const useStyles = createStyles(({ css }) => ({
  root: css`font-family:${FONT_FAMILY};color:var(--db-fg);font-size:13px;line-height:1.4;height:100vh;overflow:auto;background:var(--db-bg);`,
  topBar: css`height:56px;border-bottom:1px solid var(--db-border);background:var(--db-card);display:flex;align-items:center;justify-content:space-between;padding:0 24px;flex-shrink:0;`,
  topTitle: css`font-size:15px;font-weight:600;`,
  badge: css`font-size:12px;color:var(--db-primary);background:color-mix(in srgb,var(--db-primary) 10%,transparent);padding:2px 10px;border-radius:9999px;font-weight:500;`,
  topBtns: css`display:flex;align-items:center;gap:10px;`,
  btnG: css`display:inline-flex;align-items:center;justify-content:center;height:${ButtonTokens.heightSm};padding:${ButtonTokens.paddingSm};border:1px solid var(--db-border);border-radius:${ButtonTokens.radiusPill};background:transparent;color:var(--db-fg);font:${ButtonTokens.fontSm} ${FONT_FAMILY};cursor:pointer;transition:background .14s;&:hover{background:var(--db-muted);}`,
  btnX: css`display:inline-flex;align-items:center;justify-content:center;width:32px;height:32px;border:none;border-radius:50%;background:transparent;color:var(--db-muted-fg);cursor:pointer;transition:background .14s;&:hover{background:var(--db-muted);}`,
  wrap: css`max-width:640px;margin:0 auto;padding:20px;`,
  tabs: css`display:flex;align-items:center;gap:20px;padding-bottom:12px;border-bottom:1px solid var(--db-border);margin-bottom:10px;`,
  tab: css`font-size:13px;font-weight:500;color:var(--db-muted-fg);border:none;background:transparent;cursor:pointer;padding:0;&:hover{color:var(--db-fg);}`,
  tabA: css`color:var(--db-primary);`,
  card: css`border:1px solid var(--db-border);border-radius:14px;padding:16px;margin-bottom:10px;display:flex;flex-direction:row;gap:14px;background:var(--db-card);transition:background .12s;opacity:.85;&:hover{background:color-mix(in srgb,var(--db-accent) 8%,var(--db-card));}`,
  cardU: css`border-left:3px solid var(--db-primary);opacity:1;&:hover{opacity:1;}`,
  avWrap: css`position:relative;flex-shrink:0;`,
  av: css`width:36px;height:36px;border-radius:50%;display:grid;place-items:center;`,
  dot: css`position:absolute;top:-2px;right:-2px;width:8px;height:8px;border-radius:50%;background:var(--db-primary);`,
  body: css`flex:1;min-width:0;`,
  meta: css`display:flex;align-items:center;`,
  cat: css`font-size:12px;color:var(--db-muted-fg);text-transform:uppercase;font-weight:500;`,
  time: css`font-size:12px;color:var(--db-muted-fg);margin-left:auto;`,
  title: css`font-size:13px;font-weight:600;margin-top:4px;`,
  titleR: css`font-weight:500;`,
  desc: css`font-size:13px;color:var(--db-muted-fg);margin-top:4px;line-height:1.5;`,
  more: css`text-align:center;margin-top:16px;`,
  btnMore: css`display:inline-flex;align-items:center;justify-content:center;height:36px;padding:0 20px;border:1px solid var(--db-border);border-radius:999px;background:transparent;color:var(--db-fg);font:500 13px ${FONT_FAMILY};cursor:pointer;transition:background .14s;&:hover{background:var(--db-muted);}`,
}));

const NotificationsPage: React.FC = () => {
  const { styles } = useStyles();
  const [items, setItems] = useState<NotifItem[]>([]);
  const [unread, setUnread] = useState(0);
  const [loading, setLoading] = useState(false);
  const [page, setPage] = useState(1);
  const [hasMore, setHasMore] = useState(false);
  const [tab, setTab] = useState('all');

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const result = await fetchNotifs(page);
      // 首页替换列表，翻页追加（滚动式加载更多）
      if (page === 1) {
        setItems(result.items);
      } else {
        setItems((prev) => [...prev, ...result.items]);
      }
      // 兼容后端新旧版本字段名差异
      setUnread(result.all_unread ?? result.unread);
      setHasMore(page < result.total_pages);
    } catch {}
    setLoading(false);
  }, [page]);

  useEffect(() => {
    load();
  }, [load]);
  // 每 30 秒轮询：未读数变化时刷新列表，保持未读角标实时
  useEffect(() => {
    const poll = () => {
      fetchNotifs(1)
        .then((r) => {
          if (r.all_unread !== unread) {
            setUnread(r.all_unread ?? r.unread);
            setItems(r.items);
          }
        })
        .catch(() => {});
    };
    const timer = setInterval(poll, 30000);
    return () => clearInterval(timer);
  }, []);

  const handleRead = async (id: string) => {
    try {
      await markRead(id);
      setItems((prev) =>
        prev.map((i) => (i.id === id ? { ...i, read: true } : i)),
      );
      setUnread((u) => Math.max(0, u - 1));
    } catch {}
  };

  const handleReadAll = async () => {
    try {
      await markAllRead();
      setItems((prev) => prev.map((i) => ({ ...i, read: true })));
      setUnread(0);
    } catch {}
  };

  // 分类筛选：tab key 对应后端存储的中文 category 值
  const filtered =
    tab === 'all'
      ? items
      : items.filter(
          (i) =>
            i.category ===
            (tab === 'system' ? '系统' : tab === 'security' ? '安全' : '任务'),
        );

  // 分类配色：安全=危险红、任务=主色、其余=中性色
  const catColor = (cat: string) =>
    cat === '安全' ? C.destructive : cat === '任务' ? C.primary : C.c1;

  return (
    <div className={styles.root}>
      <div className={styles.topBar}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <span className={styles.topTitle}>通知中心</span>
          <span className={styles.badge}>{unread} 条未读</span>
        </div>
        <div className={styles.topBtns}>
          <button type="button" className={styles.btnG} onClick={handleReadAll}>
            全部已读
          </button>
          <button
            type="button"
            className={styles.btnX}
            aria-label="关闭"
            onClick={() => history.push('/chatbot')}
          >
            {
              <SvgIcon width={16} height={16} strokeWidth={2}>
                
                  <line x1="18" y1="6" x2="6" y2="18" />
                  <line x1="6" y1="6" x2="18" y2="18" />
                
              </SvgIcon>
            }
          </button>
        </div>
      </div>
      <div className={styles.wrap}>
        <div className={styles.tabs}>
          {[
            ['all', '全部'],
            ['system', '系统'],
            ['security', '安全'],
            ['task', '任务'],
          ].map(([k, l]) => (
            <button
              key={k}
              type="button"
              className={`${styles.tab}${tab === k ? ` ${styles.tabA}` : ''}`}
              onClick={() => setTab(k)}
            >
              {l}
            </button>
          ))}
        </div>
        {loading && items.length === 0 ? (
          <div
            style={{
              padding: 24,
              textAlign: 'center',
              color: 'var(--db-muted-fg)',
              fontSize: 14,
            }}
          >
            加载中...
          </div>
        ) : filtered.length === 0 ? (
          <div
            style={{
              padding: 24,
              textAlign: 'center',
              color: 'var(--db-muted-fg)',
              fontSize: 14,
            }}
          >
            暂无通知
          </div>
        ) : (
          filtered.map((n) => (
            <div
              key={n.id}
              className={`${styles.card}${n.read ? '' : ` ${styles.cardU}`}`}
              onClick={() => {
                // 未读先标记已读，再按资源类型跳转对应页面
                if (!n.read) handleRead(n.id);
                const resource = n.resource;
                if (resource === 'auth') history.push('/audit');
                else if (resource === 'user' || resource === 'system')
                  history.push('/users');
                else history.push('/audit');
              }}
              style={{ cursor: 'pointer' }}
            >
              <div className={styles.avWrap}>
                <div
                  className={styles.av}
                  style={{
                    background: `color-mix(in srgb,${catColor(n.category)} 10%,transparent)`,
                  }}
                >
                  <svg
                    width="18"
                    height="18"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke={catColor(n.category)}
                    strokeWidth="1.8"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  >
                    <path d="M12 22c1.1 0 2-.9 2-2h-4a2 2 0 0 0 2 2z" />
                    <path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9" />
                  </svg>
                </div>
                {!n.read && <div className={styles.dot} />}
              </div>
              <div className={styles.body}>
                <div className={styles.meta}>
                  <span className={styles.cat}>{n.category}</span>
                  <span className={styles.time}>{n.time}</span>
                </div>
                <div
                  className={`${styles.title}${n.read ? ` ${styles.titleR}` : ''}`}
                >
                  {n.action_label} — {n.resource}
                </div>
                <div className={styles.desc}>{n.detail || '—'}</div>
              </div>
            </div>
          ))
        )}
        {hasMore && (
          <div className={styles.more}>
            <button
              type="button"
              className={styles.btnMore}
              onClick={() => setPage((p) => p + 1)}
              disabled={loading}
            >
              {loading ? '加载中...' : '加载更多'}
            </button>
          </div>
        )}
      </div>
    </div>
  );
};
export default NotificationsPage;
