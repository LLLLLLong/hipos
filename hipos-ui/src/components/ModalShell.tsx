import { createStyles } from 'antd-style';
import React, { type CSSProperties, type ReactNode } from 'react';
import { SvgIcon } from '@/components';
import { ModalTokens } from '@/styles/form-tokens';

/** 公共弹窗外壳：backdrop + panel + header(标题/关闭) + body + 可选 footer。样式全部取 ModalTokens。 */
interface ModalShellProps {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  width?: string | number;
  maxHeight?: string;
  footer?: ReactNode;
  noClose?: boolean;
  bodyStyle?: CSSProperties;
  children: ReactNode;
}

const useStyles = createStyles(({ css }) => ({
  backdrop: css`position:fixed;inset:0;background:${ModalTokens.backdropBg};z-index:50;`,
  panel: css`position:fixed;top:50%;left:50%;transform:translate(-50%,-50%);background:var(--db-card);border:1px solid var(--db-border);border-radius:${ModalTokens.radius};box-shadow:${ModalTokens.shadow};z-index:51;display:flex;flex-direction:column;overflow:hidden;`,
  header: css`display:flex;align-items:center;justify-content:space-between;padding:${ModalTokens.headerPadding};border-bottom:1px solid var(--db-border);flex-shrink:0;`,
  title: css`font-size:${ModalTokens.titleSize};font-weight:600;`,
  close: css`display:inline-flex;align-items:center;justify-content:center;width:${ModalTokens.closeSize};height:${ModalTokens.closeSize};border:0;border-radius:8px;background:transparent;color:var(--db-muted-fg);cursor:pointer;transition:background .14s,color .14s;&:hover{background:var(--db-muted);color:var(--db-fg);}`,
  body: css`padding:${ModalTokens.bodyPadding};flex:1;overflow-y:auto;overscroll-behavior:contain;&::-webkit-scrollbar{width:0;}`,
  footer: css`display:flex;align-items:center;justify-content:flex-end;gap:10px;padding:${ModalTokens.footerPadding};border-top:1px solid var(--db-border);flex-shrink:0;`,
}));

const ModalShell: React.FC<ModalShellProps> = ({
  open,
  onClose,
  title,
  width = ModalTokens.width,
  maxHeight = ModalTokens.maxHeight,
  footer,
  noClose,
  bodyStyle,
  children,
}) => {
  const { styles } = useStyles();
  if (!open) return null;
  return (
    <>
      <div onClick={onClose} className={styles.backdrop} />
      <div className={styles.panel} style={{ width, maxHeight }}>
        <div className={styles.header}>
          <span className={styles.title}>{title}</span>
          {!noClose && (
            <button onClick={onClose} type="button" className={styles.close}>
              <SvgIcon width={16} height={16} strokeWidth={2}>
                <line x1="18" y1="6" x2="6" y2="18" />
                <line x1="6" y1="6" x2="18" y2="18" />
              </SvgIcon>
            </button>
          )}
        </div>
        <div className={styles.body} style={bodyStyle}>
          {children}
        </div>
        {footer && <div className={styles.footer}>{footer}</div>}
      </div>
    </>
  );
};

export default ModalShell;
