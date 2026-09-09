import { createStyles } from 'antd-style';
import type { HTMLAttributes, ReactNode } from 'react';
import { FONT_FAMILY } from '@/styles/form-tokens';

export type ChipTone = 'ok' | 'run' | 'wait' | 'err' | 'off';

/** 形状与语义色全部走 emotion class —— 与 workflow 页状态列(chipActive 等)同构，
 *  避免「形状在 class / 颜色在 inline style」分离导致样式失效时退化为纯彩字。 */
const useStyles = createStyles(({ css }) => ({
  base: css`
    display: inline-flex;
    align-items: center;
    padding: 3px 10px;
    border-radius: 999px;
    font: 500 12px ${FONT_FAMILY};
  `,
  sm: css`
    padding: 2px 9px;
    font-size: 11px;
  `,
  toneOk: css`
    background: color-mix(in srgb, #16a34a 14%, transparent);
    color: #16a34a;
  `,
  toneRun: css`
    background: color-mix(in srgb, #d97706 14%, transparent);
    color: #d97706;
  `,
  toneWait: css`
    background: color-mix(in srgb, #7f8d9f 14%, transparent);
    color: #7f8d9f;
  `,
  toneErr: css`
    background: color-mix(in srgb, #ef4444 14%, transparent);
    color: #ef4444;
  `,
  toneOff: css`
    background: color-mix(in srgb, #7f8d9f 14%, transparent);
    color: #7f8d9f;
  `,
}));

const TONE_KEY: Record<
  ChipTone,
  'toneOk' | 'toneRun' | 'toneWait' | 'toneErr' | 'toneOff'
> = {
  ok: 'toneOk',
  run: 'toneRun',
  wait: 'toneWait',
  err: 'toneErr',
  off: 'toneOff',
};

export interface ChipProps extends HTMLAttributes<HTMLSpanElement> {
  tone: ChipTone;
  /** sm 用于紧凑表格 */
  size?: 'md' | 'sm';
  children: ReactNode;
}

/** 状态徽标：淡底色胶囊 + 彩色文字（不带前置圆点） */
export const Chip: React.FC<ChipProps> = ({
  tone,
  size = 'md',
  children,
  ...rest
}) => {
  const { styles } = useStyles();
  const cls = [
    styles.base,
    styles[TONE_KEY[tone]],
    size === 'sm' ? styles.sm : '',
    rest.className ?? '',
  ]
    .filter(Boolean)
    .join(' ');
  return (
    <span {...rest} className={cls}>
      {children}
    </span>
  );
};

export default Chip;
