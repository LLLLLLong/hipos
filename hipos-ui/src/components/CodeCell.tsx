/** 内联代码单元格：统一等宽字体 + 主题色高亮 */
const CodeCell: React.FC<{ value?: string | null }> = ({ value }) => (
  <code
    style={{
      font: "13px 'JetBrains Mono', monospace",
      color: 'var(--db-primary)',
      background: 'color-mix(in srgb, var(--db-primary) 8%, transparent)',
      padding: '2px 8px',
      borderRadius: 6,
    }}
  >
    {value || '—'}
  </code>
);
export default CodeCell;
