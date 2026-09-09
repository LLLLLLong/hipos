import { createStyles } from 'antd-style';
import type { ReactNode } from 'react';

const useStyles = createStyles(({ css }) => ({
  hdr: css`display:flex;align-items:center;justify-content:space-between;gap:16px;margin-bottom:24px;@media(max-width:860px){padding-top:34px;}`,
  left: css`min-width:0;`,
  h1: css`margin:0 0 4px;font-size:17px;font-weight:600;line-height:1.3;`,
  desc: css`margin:0;font-size:13px;color:var(--db-muted-fg);line-height:1.4;`,
  actions: css`display:flex;align-items:center;gap:10px;flex-shrink:0;`,
}));

interface PageHeaderProps {
  title: ReactNode;
  desc?: ReactNode;
  actions?: ReactNode;
}

/** 统一页头：左侧标题+描述，右侧操作区。 */
const PageHeader: React.FC<PageHeaderProps> = ({ title, desc, actions }) => {
  const { styles } = useStyles();
  return (
    <div className={styles.hdr}>
      <div className={styles.left}>
        <h1 className={styles.h1}>{title}</h1>
        {desc ? <p className={styles.desc}>{desc}</p> : null}
      </div>
      {actions ? <div className={styles.actions}>{actions}</div> : null}
    </div>
  );
};
export default PageHeader;
