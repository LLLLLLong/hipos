/** Agent 流程编辑器 —— Coze 风格拖拽式画布。 */

import {
  addEdge,
  Background,
  BackgroundVariant,
  type Connection,
  Controls,
  type Edge,
  Handle,
  MarkerType,
  type Node,
  type NodeProps,
  NodeResizer,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useEdgesState,
  useNodesState,
  useReactFlow,
} from '@xyflow/react';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import '@xyflow/react/dist/style.css';
import NodeLibrary, { NODE_DEFAULTS } from './NodeLibrary';
import PropertyPanel from './PropertyPanel';

/** 自定义节点 —— 图标块 + 标题 + 类型副标题 + 连接柄 */
const DefaultNode: React.FC<NodeProps> = ({ data, selected }) => {
  const d = data as Record<string, unknown>;
  const nodeType = (d.nodeType as string) || 'default';
  const label = (d.label as string) || nodeType;

  // 每种节点类型的主题色 + 功能描述（画布副标题）
  const nodeMeta: Record<string, { color: string; name: string }> = {
    input: { color: '#0ea5e9', name: '流程输入变量' },
    llm: { color: '#1467e3', name: '大模型文本生成' },
    intent: { color: '#6366f1', name: '文本意图分类' },
    knowledge: { color: '#db2777', name: '知识库检索' },
    agent: { color: '#16a34a', name: 'ReAct 智能体' },
    switch: { color: '#d97706', name: '条件分支路由' },
    code: { color: '#9333ea', name: 'Python 代码执行' },
    http: { color: '#0891b2', name: 'HTTP 请求' },
    connector: { color: '#7c3aed', name: '外部系统调用' },
    output: { color: '#f59e0b', name: '流程输出结果' },
    awaiting: { color: '#8b5cf6', name: '人工审批/输入断点' },
  };
  const meta = nodeMeta[nodeType] || { color: '#1467e3', name: '节点' };
  const color = meta.color;
  const isWaitCallback =
    nodeType === 'connector' &&
    ((d.mode as string) === 'async_wait' || d.wait_for_callback === true);
  const subtitle = isWaitCallback ? '等待远程回调' : meta.name;

  return (
    <div
      style={{
        padding: '14px 20px',
        borderRadius: 6,
        border: `1.5px solid ${color}`,
        background: `color-mix(in srgb,${color} 5%,var(--db-card))`,
        boxShadow: selected
          ? `0 0 0 2px color-mix(in srgb,${color} 60%,transparent)`
          : '0 2px 6px color-mix(in srgb,var(--db-fg) 8%,transparent)',
        fontSize: 12,
        width: 200,
        boxSizing: 'border-box',
        cursor: 'pointer',
        transition: 'box-shadow .15s, border-width .15s',
      }}
    >
      <Handle
        type="target"
        position={Position.Left}
        style={{
          background: color,
          width: 10,
          height: 10,
          border: '2px solid var(--db-card)',
        }}
      />
      <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
        <span
          style={{
            width: 30,
            height: 30,
            borderRadius: 8,
            flexShrink: 0,
            display: 'grid',
            placeItems: 'center',
            fontSize: 15,
            background: `color-mix(in srgb,${color} 14%,transparent)`,
          }}
        >
          {(d.icon as string) || '📋'}
        </span>
        <div style={{ minWidth: 0 }}>
          <div
            style={{
              fontSize: 12,
              fontWeight: 600,
              color: 'var(--db-fg)',
              lineHeight: 1.3,
              whiteSpace: 'nowrap',
              overflow: 'hidden',
              textOverflow: 'ellipsis',
            }}
          >
            {label}
          </div>
          <div style={{ fontSize: 10, fontWeight: 400, color, marginTop: 2 }}>
            {subtitle}
          </div>
        </div>
      </div>
      <Handle
        type="source"
        position={Position.Right}
        style={{
          background: color,
          width: 10,
          height: 10,
          border: '2px solid var(--db-card)',
        }}
      />
    </div>
  );
};

/** 开始节点 —— 绿色胶囊，渐变实心图标，只有输出连接柄 */
const StartNode: React.FC<NodeProps> = ({ data, selected }) => {
  const d = data as Record<string, unknown>;
  const label = (d.label as string) || '开始';
  return (
    <div
      style={{
        padding: '9px 22px 9px 9px',
        borderRadius: 999,
        border: `1.5px solid #16a34a`,
        background: 'var(--db-card)',
        boxShadow: selected
          ? '0 0 0 2px color-mix(in srgb,#16a34a 60%,transparent)'
          : '0 1px 4px color-mix(in srgb,var(--db-fg) 8%,transparent)',
        fontSize: 12,
        fontWeight: 600,
        color: 'var(--db-fg)',
        display: 'flex',
        alignItems: 'center',
        gap: 9,
        cursor: 'pointer',
        transition: 'box-shadow .15s, border-width .15s',
      }}
    >
      <span
        style={{
          width: 28,
          height: 28,
          borderRadius: '50%',
          flexShrink: 0,
          display: 'grid',
          placeItems: 'center',
          background: 'linear-gradient(135deg,#22c55e,#16a34a)',
          color: '#fff',
          fontSize: 12,
        }}
      >
        ▶
      </span>
      <span>{label}</span>
      <Handle
        type="source"
        position={Position.Right}
        style={{
          background: '#16a34a',
          width: 10,
          height: 10,
          border: '2px solid var(--db-card)',
        }}
      />
    </div>
  );
};

/** 结束节点 —— 红色胶囊，渐变实心图标，只有输入连接柄 */
const EndNode: React.FC<NodeProps> = ({ data, selected }) => {
  const d = data as Record<string, unknown>;
  const label = (d.label as string) || '结束';
  return (
    <div
      style={{
        padding: '9px 22px 9px 9px',
        borderRadius: 999,
        border: `1.5px solid #dc2626`,
        background: 'var(--db-card)',
        boxShadow: selected
          ? '0 0 0 2px color-mix(in srgb,#dc2626 60%,transparent)'
          : '0 1px 4px color-mix(in srgb,var(--db-fg) 8%,transparent)',
        fontSize: 12,
        fontWeight: 600,
        color: 'var(--db-fg)',
        display: 'flex',
        alignItems: 'center',
        gap: 9,
        cursor: 'pointer',
        transition: 'box-shadow .15s',
      }}
    >
      <Handle
        type="target"
        position={Position.Left}
        style={{
          background: '#dc2626',
          width: 10,
          height: 10,
          border: '2px solid var(--db-card)',
        }}
      />
      <span
        style={{
          width: 28,
          height: 28,
          borderRadius: '50%',
          flexShrink: 0,
          display: 'grid',
          placeItems: 'center',
          background: 'linear-gradient(135deg,#ef4444,#dc2626)',
          color: '#fff',
          fontSize: 11,
        }}
      >
        ■
      </span>
      <span>{label}</span>
    </div>
  );
};

/** 定时任务节点 —— 触发器样式：只提供输出连接柄，配置由属性面板维护 */
const ScheduleNode: React.FC<NodeProps> = ({ data, selected }) => {
  const d = data as Record<string, unknown>;
  const label = (d.label as string) || '定时任务';
  const cron = (d.cron as string) || '未配置 Cron';
  const enabled = d.enabled !== false;
  const color = enabled ? '#0891b2' : '#94a3b8';
  return (
    <div
      style={{
        padding: '10px 18px 10px 10px',
        borderRadius: 10,
        border: `1.5px solid ${color}`,
        background: 'var(--db-card)',
        boxShadow: selected
          ? `0 0 0 2px color-mix(in srgb,${color} 55%,transparent)`
          : '0 1px 4px color-mix(in srgb,var(--db-fg) 8%,transparent)',
        display: 'flex',
        alignItems: 'center',
        gap: 9,
        minWidth: 190,
        boxSizing: 'border-box',
        cursor: 'pointer',
        transition: 'box-shadow .15s',
      }}
    >
      <span
        style={{
          width: 28,
          height: 28,
          borderRadius: 8,
          flexShrink: 0,
          display: 'grid',
          placeItems: 'center',
          background: `color-mix(in srgb,${color} 14%,transparent)`,
          fontSize: 15,
        }}
      >
        ⏰
      </span>
      <div style={{ minWidth: 0 }}>
        <div
          style={{
            fontSize: 12,
            fontWeight: 600,
            color: 'var(--db-fg)',
            lineHeight: 1.3,
            whiteSpace: 'nowrap',
            overflow: 'hidden',
            textOverflow: 'ellipsis',
          }}
        >
          {label}
        </div>
        <div
          style={{
            fontSize: 10,
            color,
            marginTop: 2,
            whiteSpace: 'nowrap',
            overflow: 'hidden',
            textOverflow: 'ellipsis',
          }}
        >
          {enabled ? `Cron: ${cron}` : '已停用'}
        </div>
      </div>
      <Handle
        type="source"
        position={Position.Right}
        style={{
          background: color,
          width: 10,
          height: 10,
          border: '2px solid var(--db-card)',
        }}
      />
    </div>
  );
};

/** 并行容器节点 —— 一个大的虚线框，内部嵌套子节点并行执行 */
const ParallelGroupNode: React.FC<NodeProps> = ({ data, selected }) => {
  const d = data as Record<string, unknown>;
  const label = (d.label as string) || '并行块';
  const color = '#dc2626';
  return (
    <div
      style={{
        width: '100%',
        height: '100%',
        borderRadius: 12,
        border: `3px dashed ${selected ? color : 'color-mix(in srgb,#dc2626 55%,transparent)'}`,
        background: 'color-mix(in srgb,#dc2626 3%,transparent)',
        boxShadow: selected
          ? `0 0 0 3px color-mix(in srgb,#dc2626 15%,transparent)`
          : 'none',
        display: 'flex',
        flexDirection: 'column',
        transition: 'box-shadow .15s',
      }}
    >
      {/* 容器标题栏 */}
      <NodeResizer
        isVisible={selected}
        minWidth={240}
        minHeight={160}
        color="#dc2626"
      />
      <Handle
        type="target"
        position={Position.Left}
        style={{
          background: color,
          width: 10,
          height: 10,
          border: '2px solid var(--db-card)',
        }}
      />
      <div
        style={{
          padding: '6px 12px',
          display: 'flex',
          flexDirection: 'column',
          gap: 4,
          cursor: 'grab',
        }}
      >
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 6,
            fontSize: 12,
            fontWeight: 600,
            color: '#dc2626',
          }}
        >
          <span style={{ fontSize: 13 }}>⚡</span>
          <span>{label}</span>
        </div>
        <span
          style={{ fontSize: 10, fontWeight: 400, color: 'var(--db-muted-fg)' }}
        >
          拖入节点到此并行执行
        </span>
      </div>
      {/* 子节点渲染区（React Flow 会把 parentId 指向此节点的子节点渲染进来） */}
      <div style={{ flex: 1 }} />
      <Handle
        type="source"
        position={Position.Right}
        style={{
          background: color,
          width: 10,
          height: 10,
          border: '2px solid var(--db-card)',
        }}
      />
    </div>
  );
};

/** 循环容器节点 —— 一个大的虚线框，内部子节点串行迭代执行（foreach/count） */
const LoopGroupNode: React.FC<NodeProps> = ({ data, selected }) => {
  const d = data as Record<string, unknown>;
  const label = (d.label as string) || '循环';
  const color = '#0d9488';
  return (
    <div
      style={{
        width: '100%',
        height: '100%',
        borderRadius: 12,
        border: `3px dashed ${selected ? color : 'color-mix(in srgb,#0d9488 55%,transparent)'}`,
        background: 'color-mix(in srgb,#0d9488 3%,transparent)',
        boxShadow: selected
          ? `0 0 0 3px color-mix(in srgb,#0d9488 15%,transparent)`
          : 'none',
        display: 'flex',
        flexDirection: 'column',
        transition: 'box-shadow .15s',
      }}
    >
      {/* 容器标题栏 */}
      <NodeResizer
        isVisible={selected}
        minWidth={240}
        minHeight={160}
        color="#0d9488"
      />
      <Handle
        type="target"
        position={Position.Left}
        style={{
          background: color,
          width: 10,
          height: 10,
          border: '2px solid var(--db-card)',
        }}
      />
      <div
        style={{
          padding: '6px 12px',
          display: 'flex',
          flexDirection: 'column',
          gap: 4,
          cursor: 'grab',
        }}
      >
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 6,
            fontSize: 12,
            fontWeight: 600,
            color: '#0d9488',
          }}
        >
          <span style={{ fontSize: 13 }}>🔁</span>
          <span>{label}</span>
        </div>
        <span
          style={{ fontSize: 10, fontWeight: 400, color: 'var(--db-muted-fg)' }}
        >
          拖入节点到此循环执行
        </span>
      </div>
      {/* 子节点渲染区 */}
      <div style={{ flex: 1 }} />
      <Handle
        type="source"
        position={Position.Right}
        style={{
          background: color,
          width: 10,
          height: 10,
          border: '2px solid var(--db-card)',
        }}
      />
    </div>
  );
};

const nodeTypes = {
  default: DefaultNode,
  parallel: ParallelGroupNode,
  loop: LoopGroupNode,
  start: StartNode,
  end: EndNode,
  schedule: ScheduleNode,
};

export interface FlowEditorProps {
  flowDefinition: { nodes: Node[]; edges: Edge[] } | null;
  onChange: (def: { nodes: Node[]; edges: Edge[] }) => void;
}

const initialNodes: Node[] = [];

/** 归一化节点：为缺失 position 的节点补默认位置（网格排列），为缺失 data 字段补默认值。 */
const normalizeNodes = (nodes: Node[]): Node[] =>
  nodes.map((n: Node, i: number) => {
    const t = (n.data?.nodeType as string) || '';
    const defaults =
      NODE_DEFAULTS[t] ||
      (t === 'start' ? { inputs: [] } : t === 'end' ? { output_key: '' } : {});
    const raw = (n.data || {}) as Record<string, any>;
    let data: Record<string, any> = { ...defaults, ...raw };
    if (t === 'connector') {
      // 新结构 mode/callback；旧节点从 async_mode/wait_for_callback 推导
      const mode =
        raw.mode === 'sync' || raw.mode === 'async' || raw.mode === 'async_wait'
          ? raw.mode
          : raw.wait_for_callback
            ? 'async_wait'
            : raw.async_mode
              ? 'async'
              : 'sync';
      const callback =
        raw.callback && typeof raw.callback === 'object'
          ? raw.callback
          : {
              timeout_seconds: raw.callback_timeout ?? 3600,
              output_ref: raw.callback_ref || 'callback_payload',
            };
      data = { ...data, mode, callback };
      // 旧字段只用于迁移，不再回写
      delete data.wait_for_callback;
      delete data.async_mode;
      delete data.callback_timeout;
      delete data.callback_ref;
    }
    return {
      ...n,
      // schedule 使用独立触发器样式；兼容历史数据里被保存为 default 的情况
      type: t === 'schedule' ? 'schedule' : n.type,
      position: n.position || { x: (i % 5) * 220, y: Math.floor(i / 5) * 120 },
      data,
    };
  });

/** 归一化边：为缺失 id 的边补默认 id（e_source-target）。 */
const normalizeEdges = (edges: Edge[]): Edge[] =>
  edges.map((e) => ({ ...e, id: e.id || `e_${e.source}-${e.target}` }));

const FlowEditor: React.FC<FlowEditorProps> = (props) => (
  <ReactFlowProvider>
    <FlowEditorInner {...props} />
  </ReactFlowProvider>
);

const FlowEditorInner: React.FC<FlowEditorProps> = ({
  flowDefinition,
  onChange,
}) => {
  const [nodes, setNodes, onNodesChange] = useNodesState(
    normalizeNodes(flowDefinition?.nodes || initialNodes),
  );
  const [edges, setEdges, onEdgesChange] = useEdgesState(
    normalizeEdges(flowDefinition?.edges || []),
  );
  const canvasRef = React.useRef<HTMLDivElement>(null);
  const [selectedNode, setSelectedNode] = useState<Node | null>(null);
  const [selectedEdge, setSelectedEdge] = useState<Edge | null>(null);
  const { screenToFlowPosition } = useReactFlow();
  const initializedRef = useRef(false);

  // ── 撤销/重做 + 复制/粘贴 ─────────────────────────────
  const cloneNode = (n: Node): Node => ({
    ...n,
    data: { ...n.data },
    position: { ...n.position },
  });
  const cloneEdge = (e: Edge): Edge => ({ ...e, label: e.label });
  const pastRef = useRef<{ nodes: Node[]; edges: Edge[] }[]>([]);
  const futureRef = useRef<{ nodes: Node[]; edges: Edge[] }[]>([]);
  const clipboardRef = useRef<Node[]>([]);

  const snapshotNow = useCallback(
    () => ({
      nodes: nodes.map(cloneNode),
      edges: edges.map(cloneEdge),
    }),
    [nodes, edges],
  );

  // 在离散操作前记录当前快照（撤销点）
  const pushSnapshot = useCallback(() => {
    pastRef.current.push(snapshotNow());
    if (pastRef.current.length > 50) pastRef.current.shift();
    futureRef.current = [];
  }, [snapshotNow]);

  const undo = useCallback(() => {
    const prev = pastRef.current.pop();
    if (!prev) return;
    futureRef.current.push(snapshotNow());
    setNodes(prev.nodes);
    setEdges(prev.edges);
    setSelectedNode(null);
    setSelectedEdge(null);
  }, [snapshotNow, setNodes, setEdges]);

  const redo = useCallback(() => {
    const next = futureRef.current.pop();
    if (!next) return;
    pastRef.current.push(snapshotNow());
    setNodes(next.nodes);
    setEdges(next.edges);
    setSelectedNode(null);
    setSelectedEdge(null);
  }, [snapshotNow, setNodes, setEdges]);

  const copySelection = useCallback(() => {
    const selected = nodes.filter((n) => n.selected);
    clipboardRef.current = selected.map(cloneNode);
  }, [nodes]);

  const pasteSelection = useCallback(() => {
    if (clipboardRef.current.length === 0) return;
    pushSnapshot();
    const pasted = clipboardRef.current.map((n, i) => {
      const id = `${n.data?.nodeType || n.type}-${Date.now()}-${i}`;
      return {
        ...cloneNode(n),
        id,
        selected: true,
        position: { x: n.position.x + 40, y: n.position.y + 40 },
      };
    });
    setNodes((nds) =>
      nds.map((n) => ({ ...n, selected: false })).concat(pasted),
    );
    setSelectedNode(null);
  }, [pushSnapshot, setNodes]);

  // 快捷键监听（焦点在输入框内时不拦截，交给浏览器默认行为）
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      const mod = e.ctrlKey || e.metaKey;
      if (!mod) return;
      const t = e.target as HTMLElement;
      if (
        t &&
        (t.tagName === 'INPUT' ||
          t.tagName === 'TEXTAREA' ||
          t.isContentEditable)
      )
        return;
      const key = e.key.toLowerCase();
      if (key === 'z' && !e.shiftKey) {
        e.preventDefault();
        undo();
      } else if ((key === 'z' && e.shiftKey) || key === 'y') {
        e.preventDefault();
        redo();
      } else if (key === 'c') {
        e.preventDefault();
        copySelection();
      } else if (key === 'v') {
        e.preventDefault();
        pasteSelection();
      }
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [undo, redo, copySelection, pasteSelection]);

  // 仅在首次拿到非空 flowDefinition 时同步一次（异步 fetch 加载完成后）
  // 之后用户操作导致的 flowDefinition 变化不再回写，避免循环
  useEffect(() => {
    if (
      !initializedRef.current &&
      flowDefinition?.nodes &&
      flowDefinition.nodes.length > 0
    ) {
      initializedRef.current = true;
      // 归一化旧数据：为缺失字段补全 NODE_DEFAULTS 默认值（start/end 特殊处理）
      const normalized = normalizeNodes(flowDefinition.nodes);
      setNodes(normalized);
      setEdges(normalizeEdges(flowDefinition.edges || []));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [flowDefinition]);

  // 节点/边变化时通知父组件（用 ref 保存最新回调，避免闭包过期）
  // 仅在初始化完成后才触发，避免初始空数组覆盖后端返回的默认节点
  const onChangeRef = useRef(onChange);
  onChangeRef.current = onChange;
  useEffect(() => {
    if (initializedRef.current) {
      onChangeRef.current({ nodes, edges });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [nodes, edges]);

  const onConnect = useCallback(
    (params: Connection) => {
      pushSnapshot();
      setEdges((eds) =>
        addEdge(
          {
            ...params,
            type: 'smoothstep',
            animated: false,
            style: { stroke: '#94a3b8', strokeWidth: 1.5 },
            markerEnd: {
              type: MarkerType.ArrowClosed,
              width: 14,
              height: 14,
              color: '#94a3b8',
            },
            labelStyle: { fill: '#0e1115', fontSize: 12, fontWeight: 500 },
            labelBgStyle: { fill: '#ffffff', fillOpacity: 0.9 },
            labelBgPadding: [4, 2],
            labelBgBorderRadius: 4,
          },
          eds,
        ),
      );
    },
    [setEdges, pushSnapshot],
  );

  // 边重连：拖动连线一端到新节点（保留原 edge id 和样式）
  const onReconnect = useCallback(
    (oldEdge: Edge, newConnection: Connection) => {
      pushSnapshot();
      setEdges((eds) =>
        eds.map((e) =>
          e.id === oldEdge.id && newConnection.source && newConnection.target
            ? {
                ...e,
                source: newConnection.source,
                sourceHandle: newConnection.sourceHandle ?? null,
                target: newConnection.target,
                targetHandle: newConnection.targetHandle ?? null,
              }
            : e,
        ),
      );
    },
    [setEdges, pushSnapshot],
  );

  const onNodeClick = useCallback((_: React.MouseEvent, node: Node) => {
    setSelectedNode(node);
    setSelectedEdge(null);
  }, []);

  const onEdgeClick = useCallback((_: React.MouseEvent, edge: Edge) => {
    setSelectedEdge(edge);
    setSelectedNode(null);
  }, []);

  const onPaneClick = useCallback(() => {
    setSelectedNode(null);
    setSelectedEdge(null);
  }, []);

  const closeNodePanel = useCallback(() => {
    setSelectedNode(null);
  }, []);

  const closeEdgePanel = useCallback(() => {
    setSelectedEdge(null);
  }, []);

  const updateEdgeLabel = useCallback(
    (edgeId: string, label: string) => {
      setEdges((eds) =>
        eds.map((e) => (e.id === edgeId ? { ...e, label } : e)),
      );
      setSelectedEdge((prev) =>
        prev && prev.id === edgeId ? { ...prev, label } : prev,
      );
    },
    [setEdges],
  );

  // 点击节点库时：在画布中心附近添加节点（带偏移，避免重叠）
  const addNodeAtCenter = useCallback(
    (type: string, label: string, icon: string) => {
      pushSnapshot();
      // 用 ReactFlow 实例的中心坐标（转换为画布坐标）
      const center = screenToFlowPosition({
        x: canvasRef.current ? canvasRef.current.clientWidth / 2 : 400,
        y: canvasRef.current ? canvasRef.current.clientHeight / 2 : 300,
      });
      // 随机小偏移，避免连续点击节点完全重叠
      const offsetX = (nodes.length % 5) * 30;
      const offsetY = (nodes.length % 5) * 20;
      const position = { x: center.x + offsetX, y: center.y + offsetY };

      if (type === 'parallel' || type === 'loop') {
        const container: Node = {
          id: `${type}-${Date.now()}`,
          type,
          position,
          sourcePosition: Position.Right,
          targetPosition: Position.Left,
          data: { label, icon, nodeType: type, ...(NODE_DEFAULTS[type] || {}) },
          style: { width: 420, height: 280 },
        };
        setNodes((nds) => [...nds, container]);
        return;
      }

      const newNode: Node = {
        id: `${type}-${Date.now()}`,
        type: type === 'schedule' ? 'schedule' : 'default',
        position,
        sourcePosition: Position.Right,
        targetPosition: Position.Left,
        data: { label, icon, nodeType: type, ...(NODE_DEFAULTS[type] || {}) },
      };
      setNodes((nds) => [...nds, newNode]);
    },
    [nodes.length, screenToFlowPosition, setNodes, pushSnapshot],
  );

  const onDrop = useCallback(
    (event: React.DragEvent) => {
      event.preventDefault();
      const raw = event.dataTransfer.getData('application/reactflow');
      if (!raw) return;
      const data: { type: string; label: string; icon: string } =
        JSON.parse(raw);

      pushSnapshot();
      // 用 React Flow 的 screenToFlowPosition 精确转换屏幕坐标 → 画布坐标（含缩放和平移）
      const position = screenToFlowPosition({
        x: event.clientX,
        y: event.clientY,
      });

      // 拖入 parallel/loop 节点：创建大容器（group）
      if (data.type === 'parallel' || data.type === 'loop') {
        const container: Node = {
          id: `${data.type}-${Date.now()}`,
          type: data.type,
          position,
          sourcePosition: Position.Right,
          targetPosition: Position.Left,
          data: {
            label: data.label,
            icon: data.icon,
            nodeType: data.type,
            ...(NODE_DEFAULTS[data.type] || {}),
          },
          style: { width: 420, height: 280 },
        };
        setNodes((nds) => [...nds, container]);
        return;
      }

      // 拖入普通节点：检查落点是否在某个 parallel/loop 容器内
      let parentId: string | undefined;
      let relativePos = position;
      setNodes((nds) => {
        for (const n of nds) {
          if (
            (n.data?.nodeType === 'parallel' || n.data?.nodeType === 'loop') &&
            n.style
          ) {
            const w = typeof n.style.width === 'number' ? n.style.width : 420;
            const h = typeof n.style.height === 'number' ? n.style.height : 280;
            const cx = n.position.x;
            const cy = n.position.y;
            if (
              position.x >= cx &&
              position.x <= cx + w &&
              position.y >= cy + 28 &&
              position.y <= cy + h // 28 = 标题栏高度
            ) {
              parentId = n.id;
              relativePos = { x: position.x - cx, y: position.y - cy };
              break;
            }
          }
        }
        const newNode: Node = {
          id: `${data.type}-${Date.now()}`,
          type: data.type === 'schedule' ? 'schedule' : 'default',
          position: relativePos,
          sourcePosition: Position.Right,
          targetPosition: Position.Left,
          data: {
            label: data.label,
            icon: data.icon,
            nodeType: data.type,
            ...(NODE_DEFAULTS[data.type] || {}),
          },
          ...(parentId ? { parentId, extent: 'parent' as const } : {}),
        };
        return [...nds, newNode];
      });
    },
    [screenToFlowPosition, setNodes, pushSnapshot],
  );

  const onDragOver = useCallback((event: React.DragEvent) => {
    event.preventDefault();
    event.dataTransfer.dropEffect = 'move';
  }, []);

  const updateNodeData = useCallback(
    (nodeId: string, key: string, value: unknown) => {
      setNodes((nds) =>
        nds.map((n) =>
          n.id === nodeId ? { ...n, data: { ...n.data, [key]: value } } : n,
        ),
      );
      if (selectedNode?.id === nodeId) {
        setSelectedNode((prev) =>
          prev ? { ...prev, data: { ...prev.data, [key]: value } } : null,
        );
      }
    },
    [setNodes, selectedNode],
  );

  // 受保护的节点类型（开始/结束不允许删除）
  const isProtectedNode = (n: Node) => {
    const t = (n.data as any)?.nodeType;
    return t === 'start' || t === 'end';
  };

  const deleteNode = useCallback(
    (nodeId: string) => {
      // 开始/结束节点不允许删除
      const target = nodes.find((n) => n.id === nodeId);
      if (target && isProtectedNode(target)) return;
      pushSnapshot();
      setNodes((nds) => nds.filter((n) => n.id !== nodeId));
      setEdges((eds) =>
        eds.filter((e) => e.source !== nodeId && e.target !== nodeId),
      );
      if (selectedNode?.id === nodeId) setSelectedNode(null);
    },
    [nodes, setNodes, setEdges, selectedNode, pushSnapshot],
  );

  // 阻止删除受保护节点（开始/结束）—— 返回过滤后的删除集
  const onBeforeDelete = useCallback(
    async ({
      nodes: delNodes,
      edges: delEdges,
    }: {
      nodes: Node[];
      edges: Edge[];
    }) => {
      // 过滤掉受保护节点
      const allowedNodes = delNodes.filter((n) => !isProtectedNode(n));
      const protectedIds = new Set(
        delNodes.filter((n) => isProtectedNode(n)).map((n) => n.id),
      );
      // 过滤掉连接受保护节点的边
      const allowedEdges = delEdges.filter(
        (e) => !(protectedIds.has(e.source) || protectedIds.has(e.target)),
      );
      if (allowedNodes.length > 0 || allowedEdges.length > 0) {
        pushSnapshot();
      }
      return { nodes: allowedNodes, edges: allowedEdges };
    },
    [pushSnapshot],
  );

  return (
    <div
      style={{
        display: 'flex',
        height: '100%',
        border: '1px solid var(--db-border)',
        borderRadius: 14,
        overflow: 'hidden',
      }}
    >
      {/* 覆盖 React Flow 默认的蓝色选中框，改由 DefaultNode 内部的主题色 boxShadow 控制 */}
      <style>{`
        /* 去掉 React Flow 默认的 wrapper 边框和内边距，避免节点出现双层框 */
        .react-flow__node-default,
        .react-flow__node-start,
        .react-flow__node-end {
          border: none !important;
          padding: 0 !important;
          width: auto !important;
          background: transparent !important;
          box-shadow: none !important;
        }
        .react-flow__node-parallel,
        .react-flow__node-loop {
          border: none !important;
          padding: 0 !important;
          background: transparent !important;
          box-shadow: none !important;
        }
        .react-flow__node.selectable.selected,
        .react-flow__node-default.selectable.selected,
        .react-flow__node.selectable:focus,
        .react-flow__node-default.selectable:focus {
          box-shadow: none !important;
        }
        /* 连接点 hover 高亮（不变形，避免视觉偏移） */
        .react-flow__handle {
          transition: box-shadow .15s ease;
        }
        .react-flow__handle:hover {
          box-shadow: 0 0 0 3px color-mix(in srgb, currentColor 30%, transparent);
        }
        .react-flow__handle.connectingfrom,
        .react-flow__handle.connectingto {
          box-shadow: 0 0 0 3px color-mix(in srgb, currentColor 30%, transparent);
        }
        .react-flow__edge-path {
          stroke: #94a3b8;
          transition: stroke .2s ease, stroke-width .2s ease, filter .2s ease;
        }
        .react-flow__edge:hover .react-flow__edge-path {
          stroke: #1467e3;
          stroke-width: 2;
          filter: drop-shadow(0 0 3px rgba(20, 103, 227, 0.45));
        }
        .react-flow__edge.selected .react-flow__edge-path {
          stroke: #1467e3;
          stroke-width: 3;
          filter: drop-shadow(0 0 6px rgba(20, 103, 227, 0.8)) drop-shadow(0 0 12px rgba(20, 103, 227, 0.4));
        }
        .react-flow__edge.selected .react-flow__edge-path {
          stroke-dasharray: none;
        }
        .react-flow__edge-interaction {
          stroke: transparent;
          stroke-width: 20;
        }
        .react-flow__connection-path {
          stroke: #1467e3;
          stroke-width: 2;
          stroke-dasharray: 6 4;
          animation: dashdraw 0.5s linear infinite;
        }
        @keyframes dashdraw {
          to { stroke-dashoffset: -10; }
        }
        .react-flow__arrowhead polyline {
          transition: stroke .2s ease;
        }
        .react-flow__edge.selected .react-flow__arrowhead polyline {
          stroke: #1467e3;
          stroke-width: 3;
        }
      `}</style>

      {/* Left: Node Library */}
      <NodeLibrary onAddNode={addNodeAtCenter} />

      {/* Center: Canvas */}
      <div
        ref={canvasRef}
        style={{ flex: 1, position: 'relative' }}
        onDrop={onDrop}
        onDragOver={onDragOver}
      >
        <ReactFlow
          nodes={nodes}
          edges={edges}
          onNodesChange={onNodesChange}
          onEdgesChange={onEdgesChange}
          onConnect={onConnect}
          onNodeClick={onNodeClick}
          onEdgeClick={onEdgeClick}
          onPaneClick={onPaneClick}
          onNodeDragStart={() => pushSnapshot()}
          onBeforeDelete={onBeforeDelete}
          nodeTypes={nodeTypes}
          edgesFocusable
          edgesReconnectable
          onReconnect={onReconnect}
          defaultEdgeOptions={{
            type: 'smoothstep',
            animated: false,
            style: { stroke: '#94a3b8', strokeWidth: 1.5 },
            markerEnd: {
              type: MarkerType.ArrowClosed,
              width: 14,
              height: 14,
              color: '#94a3b8',
            },
            interactionWidth: 24,
            labelStyle: { fill: '#0e1115', fontSize: 12, fontWeight: 500 },
            labelBgStyle: { fill: '#ffffff', fillOpacity: 0.9 },
            labelBgPadding: [4, 2],
            labelBgBorderRadius: 4,
          }}
          defaultViewport={{ x: 0, y: 0, zoom: 1 }}
          deleteKeyCode={['Backspace', 'Delete']}
        >
          <Controls />
          <Background variant={BackgroundVariant.Dots} gap={20} size={1} />
        </ReactFlow>
      </div>

      {/* Right: Property Panel */}
      <PropertyPanel
        selectedNode={selectedNode}
        selectedEdge={selectedEdge}
        nodes={nodes}
        edges={edges}
        onChange={updateNodeData}
        onDelete={deleteNode}
        onNodeClose={closeNodePanel}
        onEdgeChange={updateEdgeLabel}
        onEdgeClose={closeEdgePanel}
      />
    </div>
  );
};

export default FlowEditor;
