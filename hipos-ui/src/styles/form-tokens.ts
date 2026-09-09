/** 全局字体族 —— 页面/组件统一字体 */
export const FONT_FAMILY = '"Segoe UI", system-ui, -apple-system, sans-serif';

/** 全局表单设计 Token —— 统一 input/select/textarea 的视觉语言 */
export const FormTokens = {
  inputHeight: '38px',
  inputRadius: '10px',
  selectPadding: '0 32px 0 12px',
  selectArrow: `url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='16' height='16' viewBox='0 0 24 24' fill='none' stroke='%237f8d9f' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M6 9l6 6 6-6'/%3E%3C/svg%3E")`,
  selectArrowPosition: 'right 8px center',
  selectArrowSize: '16px',
  labelSize: '12px',
  labelWeight: '600',
  labelMarginBottom: '10px',
  fieldGap: '16px',
  placeholder: '12px',
  inputFont: '12px',
  hintSize: '12px',
};

/** 表格设计 Token */
export const TableTokens = {
  thFont: '12px',
  thWeight: '600',
  tdHeight: '52px',
  tdFont: '13px',
  tdPadding: '16px 20px',
  rowHoverBg: 'color-mix(in srgb, var(--db-primary) 5%, transparent)',
};

/** 按钮设计 Token */
export const ButtonTokens = {
  height: '36px',
  heightLg: '40px',
  radius: '10px',
  radiusPill: '999px',
  primaryBg: 'var(--db-primary)',
  primaryFg: 'var(--db-primary-fg)',
  secondaryBorder: 'var(--db-border)',
  secondaryBg: 'var(--db-bg)',
  secondaryFg: 'var(--db-fg)',
  secondaryHoverBg: 'var(--db-muted)',
  dangerBg: '#ef4444',
  dangerFg: '#ffffff',
  font: '500 13px/1',
  fontSm: '500 12px/1',
  padding: '0 16px',
  paddingSm: '0 13px',
  heightSm: '32px',
  gap: '7px',
};

/** 语义化颜色 Token（参考对象，后续新页面使用） */
export const ColorTokens = {
  brandPrimary: '#1467e3',
  brandPrimaryHover: '#0052cc',
  brandPrimaryFg: '#ffffff',
  brandRing: '#557fff',
  brandGradient1: '#557fff',
  brandGradient2: '#1467e3',
  brandGradient3: '#0057da',
  brandGradient4: '#0043ad',
  brandGradient5: '#002e7d',
  surfaceBg: '#ffffff',
  surfaceFg: '#0e1115',
  surfaceCard: '#ffffff',
  surfaceMuted: '#eff1f4',
  surfaceMutedFg: '#7f8d9f',
  surfaceSecondaryFg: '#333942',
  surfaceAccent: '#e5e9ff',
  surfaceAccentFg: '#00266b',
  surfaceAccentAlt: '#d4daff',
  surfaceBorder: '#e7eaef',
  surfaceSidebar: '#ffffff',
  surfaceSidebarFg: '#4b5565',
  destructive: '#ef4444',
};

/** 页面统一色板（PAGEC）—— 各页面 `const C = PAGEC` 的单一事实来源 */
export const PAGEC = {
  background: ColorTokens.surfaceBg,
  foreground: ColorTokens.surfaceFg,
  card: ColorTokens.surfaceCard,
  'card-foreground': ColorTokens.surfaceFg,
  primary: ColorTokens.brandPrimary,
  'primary-foreground': ColorTokens.brandPrimaryFg,
  secondary: ColorTokens.surfaceMuted,
  'secondary-foreground': ColorTokens.surfaceSecondaryFg,
  muted: ColorTokens.surfaceMuted,
  'muted-foreground': ColorTokens.surfaceMutedFg,
  accent: ColorTokens.surfaceAccent,
  'accent-foreground': ColorTokens.surfaceAccentFg,
  destructive: ColorTokens.destructive,
  'destructive-foreground': '#ffffff',
  border: ColorTokens.surfaceBorder,
  input: ColorTokens.surfaceBorder,
  ring: ColorTokens.brandRing,
  c1: ColorTokens.brandGradient1,
  c2: ColorTokens.brandGradient2,
  c3: ColorTokens.brandGradient3,
  c4: ColorTokens.brandGradient4,
  c5: ColorTokens.brandGradient5,
  sidebar: ColorTokens.surfaceSidebar,
  'sidebar-foreground': ColorTokens.surfaceSidebarFg,
  'sidebar-primary': ColorTokens.brandPrimary,
  'sidebar-primary-foreground': ColorTokens.brandPrimaryFg,
  'sidebar-accent': ColorTokens.surfaceAccentAlt,
  'sidebar-accent-foreground': ColorTokens.surfaceAccentFg,
  'sidebar-border': ColorTokens.surfaceBorder,
  'sidebar-ring': ColorTokens.brandPrimary,
};

/** 弹框设计 Token */
export const ModalTokens = {
  width: '520px',
  maxHeight: '85vh',
  radius: '16px',
  shadow: '0 4px 24px rgba(0,0,0,0.12), 0 0 0 1px rgba(0,0,0,0.04)',
  backdropBg: 'rgba(14, 17, 21, 0.35)',
  headerPadding: '20px 24px',
  bodyPadding: '20px 24px',
  footerPadding: '16px 24px',
  titleSize: '15px',
  closeSize: '32px',
};
