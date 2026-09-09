/**
 * SidebarToggle — 小屏（≤860px）汉堡按钮，点击打开侧边栏抽屉。桌面端隐藏。
 */
import { createStyles } from 'antd-style';
import React from 'react';

const useStyles = createStyles(({ css }) => ({
  toggle: css`
    position:fixed;top:14px;left:14px;z-index:20;display:none;
    align-items:center;justify-content:center;width:34px;height:34px;
    border:1px solid var(--db-border);border-radius:10px;background:var(--db-bg);color:var(--db-fg);
    cursor:pointer;box-shadow:0 1px 6px color-mix(in srgb,var(--db-fg) 10%,transparent);
    @media(max-width:860px){display:flex;}
  `,
}));

const SidebarToggle: React.FC<{ onClick: () => void }> = ({ onClick }) => {
  const { styles } = useStyles();
  return (
    <button
      type="button"
      className={styles.toggle}
      onClick={onClick}
      aria-label="打开菜单"
    >
      <svg
        width="18"
        height="18"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
      >
        <line x1="3" y1="6" x2="21" y2="6" />
        <line x1="3" y1="12" x2="21" y2="12" />
        <line x1="3" y1="18" x2="21" y2="18" />
      </svg>
    </button>
  );
};

export default SidebarToggle;
