/**
 * PaginationBar — 通用分页控件，列表/表格下方使用。所有列表页统一引用。
 */

import { createStyles } from 'antd-style';
import React from 'react';

interface Props {
  page: number;
  totalPages: number;
  totalItems: number;
  onChange: (page: number) => void;
}

const useStyles = createStyles(({ css }) => ({
  wrap: css`
    display:flex;align-items:center;justify-content:space-between;gap:12px;
    padding:10px 16px;border-top:1px solid var(--db-border);
  `,
  info: css`
    font:12px/1 'Segoe UI',system-ui,sans-serif;color:var(--db-muted-fg);user-select:none;white-space:nowrap;
  `,
  group: css`
    display:flex;align-items:center;gap:6px;
  `,
  btn: css`
    display:inline-flex;align-items:center;justify-content:center;
    height:30px;min-width:30px;padding:0 10px;
    border:1px solid var(--db-border);border-radius:8px;
    background:transparent;color:var(--db-fg);
    font:12px/1;cursor:pointer;user-select:none;
    transition:border-color .15s,background .15s,color .15s;
    &:hover:not(:disabled){
      border-color:color-mix(in srgb,var(--db-primary) 45%,var(--db-border));
      background:color-mix(in srgb,var(--db-primary) 6%,transparent);
      color:var(--db-primary);
    }
    &:disabled{color:var(--db-muted-fg);opacity:.45;cursor:not-allowed;}
    &:focus-visible{outline:2px solid color-mix(in srgb,var(--db-primary) 40%,transparent);outline-offset:1px;}
  `,
  num: css`
    display:inline-flex;align-items:center;justify-content:center;
    height:30px;min-width:30px;padding:0 6px;
    border:1px solid transparent;border-radius:8px;
    background:transparent;color:var(--db-fg);
    font:12px/1;cursor:pointer;user-select:none;
    transition:border-color .15s,background .15s,color .15s;
    &:hover{border-color:var(--db-border);background:color-mix(in srgb,var(--db-muted) 10%,transparent);}
    &:focus-visible{outline:2px solid color-mix(in srgb,var(--db-primary) 40%,transparent);outline-offset:1px;}
  `,
  active: css`
    border-color:var(--db-primary);background:var(--db-primary);color:var(--db-primary-fg);font-weight:600;
    box-shadow:0 2px 6px color-mix(in srgb,var(--db-primary) 30%,transparent);
    &:hover{border-color:var(--db-primary);background:var(--db-primary);color:var(--db-primary-fg);}
  `,
}));

const PaginationBar: React.FC<Props> = ({
  page,
  totalPages,
  totalItems,
  onChange,
}) => {
  const { styles } = useStyles();
  if (totalPages <= 1) return null;

  const pages: number[] = [];
  for (let i = Math.max(1, page - 2); i <= Math.min(totalPages, page + 2); i++)
    pages.push(i);

  return (
    <div className={styles.wrap}>
      <span className={styles.info}>
        共 {totalItems} 条 · 第 {page} / {totalPages} 页
      </span>
      <div className={styles.group}>
        <button
          type="button"
          className={styles.btn}
          onClick={() => onChange(1)}
          disabled={page <= 1}
        >
          首页
        </button>
        <button
          type="button"
          className={styles.btn}
          onClick={() => onChange(Math.max(1, page - 1))}
          disabled={page <= 1}
        >
          ‹
        </button>
        {pages.map((p) => (
          <button
            key={p}
            type="button"
            className={`${styles.num}${p === page ? ` ${styles.active}` : ''}`}
            onClick={() => onChange(p)}
          >
            {p}
          </button>
        ))}
        <button
          type="button"
          className={styles.btn}
          onClick={() => onChange(Math.min(totalPages, page + 1))}
          disabled={page >= totalPages}
        >
          ›
        </button>
        <button
          type="button"
          className={styles.btn}
          onClick={() => onChange(totalPages)}
          disabled={page >= totalPages}
        >
          末页
        </button>
      </div>
    </div>
  );
};

export default PaginationBar;
