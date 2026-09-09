import { createStyles } from 'antd-style';
import type { ButtonHTMLAttributes, ReactNode } from 'react';
import { ButtonTokens, FONT_FAMILY } from '@/styles/form-tokens';

export interface BtnProps
  extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'type'> {
  /** sm 用于紧凑场景，默认 md */
  size?: 'md' | 'sm';
  children: ReactNode;
}

type Variant = 'primary' | 'outline' | 'cancel';

const useStyles = createStyles(({ css }) => ({
  base: css`
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: ${ButtonTokens.gap};
    height: ${ButtonTokens.height};
    padding: ${ButtonTokens.padding};
    border-radius: ${ButtonTokens.radiusPill};
    font: ${ButtonTokens.font} ${FONT_FAMILY};
    cursor: pointer;
  `,
  sm: css`
    height: ${ButtonTokens.heightSm};
    padding: ${ButtonTokens.paddingSm};
    font: ${ButtonTokens.fontSm} ${FONT_FAMILY};
  `,
  primary: css`
    border: 1px solid transparent;
    background: ${ButtonTokens.primaryBg};
    color: ${ButtonTokens.primaryFg};
    transition: opacity 0.14s;
    &:hover {
      opacity: 0.9;
    }
  `,
  outline: css`
    border: 1px solid ${ButtonTokens.secondaryBorder};
    background: ${ButtonTokens.secondaryBg};
    color: ${ButtonTokens.secondaryFg};
    transition: background 0.14s;
    &:hover {
      background: ${ButtonTokens.secondaryHoverBg};
    }
  `,
  cancel: css`
    border: 1px solid var(--db-border);
    background: var(--db-muted);
    color: var(--db-fg);
    transition: background 0.14s;
    &:hover {
      background: color-mix(in srgb, var(--db-muted) 82%, var(--db-fg) 14%);
    }
  `,
}));

const Btn: React.FC<BtnProps & { variant: Variant }> = ({
  variant,
  size = 'md',
  children,
  ...rest
}) => {
  const { styles } = useStyles();
  const variantCls =
    variant === 'primary'
      ? styles.primary
      : variant === 'outline'
        ? styles.outline
        : styles.cancel;
  const cls = [
    styles.base,
    variantCls,
    size === 'sm' ? styles.sm : '',
    rest.className ?? '',
  ]
    .filter(Boolean)
    .join(' ');
  return (
    <button type="button" {...rest} className={cls}>
      {children}
    </button>
  );
};

/** 主按钮（品牌色实底） */
export const PrimaryButton: React.FC<BtnProps> = (p) => (
  <Btn variant="primary" {...p} />
);

/** 次按钮（描边透明底） */
export const OutlineButton: React.FC<BtnProps> = (p) => (
  <Btn variant="outline" {...p} />
);

/** 取消/弹窗脚按钮（灰底） */
export const CancelButton: React.FC<BtnProps> = (p) => (
  <Btn variant="cancel" {...p} />
);
