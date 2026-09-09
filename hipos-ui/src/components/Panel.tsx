import { createStyles } from 'antd-style';
import type { HTMLAttributes, ReactNode } from 'react';

const useStyles = createStyles(({ css }) => ({
  panel: css`
    border: 1px solid var(--db-border);
    border-radius: 14px;
    background: var(--db-card);
    overflow-x: auto;
  `,
  head: css`
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 14px 16px;
    border-bottom: 1px solid var(--db-border);
  `,
  title: css`
    margin: 0;
    font-size: 15px;
    font-weight: 600;
  `,
  sub: css`
    font-size: 12px;
    color: var(--db-muted-fg);
  `,
}));

export interface PanelProps
  extends Omit<HTMLAttributes<HTMLDivElement>, 'title'> {
  /** 标题 */
  title?: ReactNode;
  /** 标题右侧计数等小字 */
  sub?: ReactNode;
  /** 标题行右侧操作区 */
  extra?: ReactNode;
}

/** 列表页容器面板：卡片容器 + 可选标题行 */
export const Panel: React.FC<PanelProps> = ({
  title,
  sub,
  extra,
  children,
  ...rest
}) => {
  const { styles } = useStyles();
  const hasHead = title != null || sub != null || extra != null;
  return (
    <div
      {...rest}
      className={
        rest.className ? `${styles.panel} ${rest.className}` : styles.panel
      }
    >
      {hasHead && (
        <div className={styles.head}>
          {title != null && <h2 className={styles.title}>{title}</h2>}
          {sub != null && <span className={styles.sub}>{sub}</span>}
          {extra != null && <div style={{ marginLeft: 'auto' }}>{extra}</div>}
        </div>
      )}
      {children}
    </div>
  );
};

export default Panel;
