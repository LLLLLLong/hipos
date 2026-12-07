/** 节点库 —— 左侧节点类型列表，点击或拖拽添加到画布。 */

import { createStyles } from 'antd-style';
import React from 'react';

/** 各节点类型的业务字段默认值 —— 创建节点时显式写入 data，与后端执行器默认值对齐 */
export const NODE_DEFAULTS: Record<string, Record<string, unknown>> = {
  schedule: { cron: '0 9 * * *', enabled: true },
  llm: {
    model: 'deepseek-v4-flash',
    temperature: 0.7,
    output_format: 'text',
    timeout: 180,
    retry_count: 0,
    on_error: 'interrupt',
  },
  agent: {
    model: 'deepseek-v4-flash',
    timeout: 180,
    retry_count: 0,
    on_error: 'interrupt',
    tools: [],
  },
  intent: {
    model: 'deepseek-v4-flash',
    temperature: 0.1,
    min_confidence: 0,
    intents: [],
  },
  knowledge: { top_k: 5, use_rerank: true },
  switch: { conditions: [] },
  code: { code: '' },
  http: {
    method: 'GET',
    timeout: 15,
    retry_count: 0,
    on_error: 'interrupt',
    parse_json: true,
  },
  connector: {
    method: 'POST',
    mode: 'sync',
    callback: { timeout_seconds: 3600, output_ref: 'callback_payload' },
    params: [],
    parse_json: true,
  },
  loop: { mode: 'foreach', count: 5, max_iterations: 100 },
  input: { inputs: [] },
  output: { output_key: '' },
  parallel: { output_key: '' },
  awaiting: { mode: 'approval', prompt: '', ref: '', outputs: [] },
};

const NODE_TYPES = [
  {
    type: 'schedule',
    category: '触发器',
    label: '定时任务',
    icon: '⏰',
    color: '#0891b2',
    desc: '按 Cron 定时触发流程',
  },
  {
    type: 'input',
    category: '流程控制',
    label: '输入节点',
    icon: '📥',
    color: '#0ea5e9',
    desc: '定义流程输入变量',
  },
  {
    type: 'output',
    category: '流程控制',
    label: '输出节点',
    icon: '📤',
    color: '#f59e0b',
    desc: '输出流程结果变量',
  },
  {
    type: 'loop',
    category: '流程控制',
    label: '循环节点',
    icon: '🔁',
    color: '#0d9488',
    desc: '遍历数组/固定次数重复执行',
  },
  {
    type: 'llm',
    category: 'AI 能力',
    label: 'LLM 大模型',
    icon: '🧠',
    color: '#1467e3',
    desc: '调大模型生成文本',
  },
  {
    type: 'intent',
    category: 'AI 能力',
    label: '意图识别',
    icon: '🎯',
    color: '#6366f1',
    desc: '识别文本意图并输出置信度',
  },
  {
    type: 'knowledge',
    category: 'AI 能力',
    label: '知识库检索',
    icon: '📚',
    color: '#db2777',
    desc: '检索知识库文档片段',
  },
  {
    type: 'agent',
    category: 'AI 能力',
    label: 'Agent 节点',
    icon: '🤖',
    color: '#16a34a',
    desc: 'ReAct Agent 带工具',
  },
  {
    type: 'switch',
    category: '流程控制',
    label: '条件分支',
    icon: '🔀',
    color: '#d97706',
    desc: '按条件多分支路由',
  },
  {
    type: 'code',
    category: '工具',
    label: '代码节点',
    icon: '</>',
    color: '#9333ea',
    desc: '执行 Python 逻辑',
  },
  {
    type: 'http',
    category: '工具',
    label: 'HTTP 请求',
    icon: '🌐',
    color: '#0891b2',
    desc: '调用外部 API',
  },
  {
    type: 'connector',
    category: '工具',
    label: '外部系统',
    icon: '🔌',
    color: '#7c3aed',
    desc: '调用外部系统/工单接口',
  },
  {
    type: 'parallel',
    category: '流程控制',
    label: '并行执行',
    icon: '⚡',
    color: '#dc2626',
    desc: '并发多节点',
  },
  {
    type: 'awaiting',
    category: '流程控制',
    label: '人工审批',
    icon: '⏸️',
    color: '#8b5cf6',
    desc: '挂起流程等待人工审批/输入',
  },
];

const CATEGORIES = [
  { name: '触发器', icon: '⏰' },
  { name: '流程控制', icon: '🔗' },
  { name: 'AI 能力', icon: '🧠' },
  { name: '工具', icon: '🔧' },
];

interface Props {
  onAddNode: (type: string, label: string, icon: string) => void;
}

const useStyles = createStyles(({ css }) => ({
  root: css`
    width: 260px; min-width: 260px;
    background: var(--db-card);
    border-right: 1px solid var(--db-border);
    padding: 14px 12px;
    display: flex; flex-direction: column; gap: 8px;
    overflow-y: auto;
  `,
}));

const NodeLibrary: React.FC<Props> = ({ onAddNode }) => {
  const { styles } = useStyles();
  const onDragStart = (
    event: React.DragEvent,
    type: string,
    label: string,
    icon: string,
  ) => {
    event.dataTransfer.setData(
      'application/reactflow',
      JSON.stringify({ type, label, icon }),
    );
    event.dataTransfer.effectAllowed = 'move';
  };

  const renderNode = (n: (typeof NODE_TYPES)[number]) => (
    <div
      key={n.type}
      draggable
      onDragStart={(e) => onDragStart(e, n.type, n.label, n.icon)}
      onClick={() => onAddNode(n.type, n.label, n.icon)}
      style={{
        display: 'flex',
        alignItems: 'center',
        gap: 10,
        padding: '10px 12px',
        border: `1px solid color-mix(in srgb, ${n.color} 30%, transparent)`,
        borderRadius: 10,
        background: `color-mix(in srgb, ${n.color} 6%, transparent)`,
        cursor: 'pointer',
        userSelect: 'none',
        transition: 'box-shadow .14s, transform .14s',
      }}
      onMouseEnter={(e) => {
        e.currentTarget.style.boxShadow = `0 0 0 2px ${n.color}40`;
        e.currentTarget.style.transform = 'translateY(-1px)';
      }}
      onMouseLeave={(e) => {
        e.currentTarget.style.boxShadow = 'none';
        e.currentTarget.style.transform = 'none';
      }}
    >
      <span style={{ fontSize: 22, lineHeight: 1 }}>{n.icon}</span>
      <div>
        <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--db-fg)' }}>
          {n.label}
        </div>
        <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
          {n.desc}
        </div>
      </div>
    </div>
  );

  return (
    <div className={styles.root}>
      <div
        style={{
          fontSize: 13,
          fontWeight: 600,
          color: 'var(--db-muted-fg)',
          marginBottom: 4,
        }}
      >
        节点类型
      </div>
      {CATEGORIES.map((cat) => (
        <React.Fragment key={cat.name}>
          <div
            style={{
              fontSize: 11,
              fontWeight: 600,
              color: 'var(--db-muted-fg)',
              marginTop: 4,
            }}
          >
            {cat.icon} {cat.name}
          </div>
          {NODE_TYPES.filter((n) => n.category === cat.name).map(renderNode)}
        </React.Fragment>
      ))}
    </div>
  );
};

export default NodeLibrary;
