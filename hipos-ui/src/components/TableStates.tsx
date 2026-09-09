interface StateRowProps {
  colSpan: number;
  /** 透传各页 styles.td，保留单元格内边距/高度 Token */
  tdClassName?: string;
}

/** 表格加载占位行 */
export const LoadingRow: React.FC<StateRowProps> = ({
  colSpan,
  tdClassName,
}) => (
  <tr>
    <td
      colSpan={colSpan}
      className={tdClassName}
      style={{ textAlign: 'center', color: 'var(--db-muted-fg)' }}
    >
      加载中...
    </td>
  </tr>
);

/** 表格空状态占位行 */
export const EmptyRow: React.FC<StateRowProps & { label: string }> = ({
  colSpan,
  label,
  tdClassName,
}) => (
  <tr>
    <td
      colSpan={colSpan}
      className={tdClassName}
      style={{ textAlign: 'center', color: 'var(--db-muted-fg)' }}
    >
      {label}
    </td>
  </tr>
);
