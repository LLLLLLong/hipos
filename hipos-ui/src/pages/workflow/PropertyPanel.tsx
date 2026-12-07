/** 属性面板 —— 工作流设计器右侧栏：按节点类型分发渲染配置表单，编辑选中节点/连线的参数。路由: /workflow/:id（FlowEditor 内嵌） */

import { request } from '@umijs/max';
import type { Edge, Node } from '@xyflow/react';
import React, { useEffect, useState } from 'react';
import { SvgIcon } from '@/components';
import {
  type ConnectorActionItem,
  fetchConnectorActions,
  fetchConnectors,
} from '@/pages/connectors/service';
import { fetchModels } from '@/pages/models/service';
import {
  fetchPrompt,
  fetchPrompts,
  type PromptItem,
} from '@/pages/prompts/service';
import { fetchSkills } from '@/pages/skills/service';

interface Props {
  selectedNode: Node | null;
  selectedEdge: Edge | null;
  nodes: Node[];
  edges: Edge[];
  onChange: (nodeId: string, key: string, value: unknown) => void;
  onDelete: (nodeId: string) => void;
  onNodeClose: () => void;
  onEdgeChange: (edgeId: string, label: string) => void;
  onEdgeClose: () => void;
}

const OP_OPTIONS = [
  { value: '==', label: '等于 (==)' },
  { value: '!=', label: '不等于 (!=)' },
  { value: '>', label: '大于 (>)' },
  { value: '>=', label: '大于等于 (>=)' },
  { value: '<', label: '小于 (<)' },
  { value: '<=', label: '小于等于 (<=)' },
  { value: 'contains', label: '包含 (contains)' },
  { value: 'not_contains', label: '不包含 (not_contains)' },
  { value: 'is_empty', label: '为空 (is_empty)' },
  { value: 'is_not_empty', label: '非空 (is_not_empty)' },
  { value: 'regex', label: '正则匹配 (regex)' },
];

/** 动作危险等级元信息（属性面板展示用，语义色与外部系统页一致）。 */
const ACTION_DANGER: Record<string, { label: string; color: string }> = {
  read: { label: '只读', color: '#2563eb' },
  write: { label: '写', color: '#ea580c' },
  destructive: { label: '破坏性', color: '#dc2626' },
};

/** 危险等级迷你徽标（Chip 无 read/write/destructive 色板，内联语义色 pill）。 */
const DangerPillMini: React.FC<{ danger?: string }> = ({ danger }) => {
  const meta = ACTION_DANGER[danger || ''] || {
    label: danger || '未知',
    color: '#64748b',
  };
  return (
    <span
      style={{
        padding: '1px 8px',
        borderRadius: 999,
        fontSize: 11,
        fontWeight: 600,
        background: `color-mix(in srgb, ${meta.color} 12%, transparent)`,
        color: meta.color,
        whiteSpace: 'nowrap',
      }}
    >
      {meta.label}
    </span>
  );
};

const FIELD_STYLE: React.CSSProperties = {
  height: 36,
  padding: '0 10px',
  border: '1px solid var(--db-border)',
  borderRadius: 8,
  fontSize: 12,
  color: 'var(--db-fg)',
  background: 'var(--db-card)',
  outline: 'none',
  boxSizing: 'border-box',
  width: '100%',
};

/** 输出归一化：outputs 数组直接用；旧 output_key 字符串包装为单元素数组（向后兼容） */
const normalizeOutputs = (
  data: Record<string, any>,
): Array<{ name: string; type: string }> => {
  const raw = data.outputs;
  if (Array.isArray(raw)) {
    return raw.map((o: any) => ({
      name: o?.name || '',
      type: o?.type || 'string',
    }));
  }
  const legacy = (data.output_key as string) || '';
  return legacy ? [{ name: legacy, type: 'string' }] : [];
};

/** 输入归一化：inputs 数组直接用；非数组返回空数组（本阶段仅 4 个模板节点声明 inputs） */
const normalizeInputs = (
  data: Record<string, any>,
): Array<{ name: string; type: string; default: string }> => {
  const raw = data.inputs;
  if (Array.isArray(raw))
    return raw.map((o: any) => ({
      name: o?.name || '',
      type: o?.type || 'string',
      default: o?.default ?? '',
    }));
  return [];
};

/** 收集画布所有节点声明的输出变量名（供 end/output 节点下拉选择，含 _last 系统变量） */
const collectOutputNames = (nodes: Node[]): string[] => {
  const names = new Set<string>(['_last']);
  for (const n of nodes) {
    const outs = n.data?.outputs;
    if (Array.isArray(outs)) {
      for (const o of outs) {
        const name = (o as any)?.name;
        if (name) names.add(name);
      }
    } else if ((n.data?.output_key as string)?.trim()) {
      names.add((n.data.output_key as string).trim());
    }
  }
  return Array.from(names);
};

/** 收集画布所有可用变量名（输出 + 输入 + 系统变量），供 {{变量}} 引用提示 */
const collectAllVarNames = (nodes: Node[]): string[] => {
  const names = new Set<string>(['_last', 'item', 'index']);
  for (const n of nodes) {
    // 输出变量
    const outs = n.data?.outputs;
    if (Array.isArray(outs)) {
      for (const o of outs) {
        const name = (o as any)?.name;
        if (name) names.add(name);
      }
    }
    // 输入变量（input/start 节点声明的入参）
    const ins = n.data?.inputs;
    if (Array.isArray(ins)) {
      for (const i of ins) {
        const name = (i as any)?.name;
        if (name) names.add(name);
      }
    }
  }
  return Array.from(names);
};

const PropertyPanel: React.FC<Props> = ({
  selectedNode,
  selectedEdge,
  nodes,
  edges,
  onChange,
  onDelete,
  onNodeClose,
  onEdgeChange,
  onEdgeClose,
}) => {
  // ── 下拉选项数据：模型 / 连接器 / 工具 / 技能 / 提示词模板 / 知识库集合，挂载时一次性拉取 ──
  const [models, setModels] = useState<Array<{ id: string; name: string }>>([]);
  const [connectors, setConnectors] = useState<
    Array<{ id: string; name: string; type: string }>
  >([]);
  // 当前选中 connector 节点可用动作目录（随连接器切换重载）
  const [nodeActions, setNodeActions] = useState<ConnectorActionItem[]>([]);
  const [tools, setTools] = useState<
    Array<{ name: string; description: string }>
  >([]);
  const [skills, setSkills] = useState<Array<{ id: string; name: string }>>([]);
  const [promptTemplates, setPromptTemplates] = useState<PromptItem[]>([]);
  const [collections, setCollections] = useState<
    Array<{ id: string; name: string }>
  >([]);

  useEffect(() => {
    fetchModels()
      .then((r) => {
        setModels(r.models.map((m) => ({ id: m.id, name: m.name || m.id })));
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    fetchConnectors({ page: 1, page_size: 100 })
      .then((r) => {
        setConnectors(
          (r.items || []).map((c) => ({
            id: c.id,
            name: c.name,
            type: c.type || 'webhook',
          })),
        );
      })
      .catch(() => {});
  }, []);

  // 选中 connector 节点变化 → 重载其动作目录（无连接器/切走连接器则清空）
  const selConnectorId = (selectedNode?.data as Record<string, any> | undefined)
    ?.connector_id as string | undefined;
  useEffect(() => {
    if (!selConnectorId) {
      setNodeActions([]);
      return;
    }
    fetchConnectorActions(selConnectorId)
      .then((r) => setNodeActions(r.items || []))
      .catch(() => setNodeActions([]));
  }, [selConnectorId]);

  useEffect(() => {
    request('/api/v1/agent/tools')
      .then((r: any) => {
        setTools(
          (r.tools || []).map((t: any) => ({
            name: t.name,
            description: t.description || '',
          })),
        );
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    fetchSkills()
      .then((r) => {
        setSkills(
          (r.skills || [])
            .filter((s) => s.installed)
            .map((s) => ({ id: s.id, name: s.name })),
        );
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    fetchPrompts()
      .then((r) => {
        setPromptTemplates(r.templates || []);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    request('/api/v1/collections')
      .then((r: any) => {
        setCollections(
          (r.items || []).map((c: any) => ({ id: c.id, name: c.name })),
        );
      })
      .catch(() => {});
  }, []);

  // ── 连线模式：编辑选中连线的备注（优先于节点面板） ──
  if (selectedEdge) {
    const sourceLabel =
      (nodes.find((n) => n.id === selectedEdge.source)?.data
        ?.label as string) || selectedEdge.source;
    const targetLabel =
      (nodes.find((n) => n.id === selectedEdge.target)?.data
        ?.label as string) || selectedEdge.target;
    return (
      <div
        style={{
          width: 320,
          minWidth: 320,
          background: 'var(--db-card)',
          borderLeft: '1px solid var(--db-border)',
          overflowY: 'auto',
        }}
      >
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            padding: '14px 16px',
            borderBottom: '1px solid var(--db-border)',
          }}
        >
          <div>
            <div
              style={{ fontSize: 14, fontWeight: 600, color: 'var(--db-fg)' }}
            >
              连线备注
            </div>
            <div
              style={{
                fontSize: 11,
                color: 'var(--db-muted-fg)',
                marginTop: 4,
              }}
            >
              {sourceLabel} → {targetLabel}
            </div>
          </div>
          <button
            type="button"
            onClick={onEdgeClose}
            style={{
              width: 28,
              height: 28,
              display: 'grid',
              placeItems: 'center',
              border: 0,
              borderRadius: 6,
              background: 'transparent',
              color: '#ef4444',
              cursor: 'pointer',
            }}
            title="关闭"
          >
            <SvgIcon width={14} height={14} strokeWidth={2}>
              <line x1="18" y1="6" x2="6" y2="18" />
              <line x1="6" y1="6" x2="18" y2="18" />
            </SvgIcon>
          </button>
        </div>
        <div
          style={{
            padding: '24px',
            display: 'flex',
            flexDirection: 'column',
            gap: 6,
          }}
        >
          <label
            htmlFor="pp-edge-label"
            style={{
              fontSize: 11,
              fontWeight: 600,
              color: 'var(--db-muted-fg)',
            }}
          >
            备注文字
          </label>
          <input
            id="pp-edge-label"
            value={(selectedEdge.label as string) || ''}
            onChange={(e) => onEdgeChange(selectedEdge.id, e.target.value)}
            placeholder="给这条连线加个备注，如「投诉分流」"
            style={FIELD_STYLE}
          />
          <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
            备注会显示在连线中点的标签上。
          </div>
        </div>
      </div>
    );
  }

  if (!selectedNode) return null;

  const data = selectedNode.data as Record<string, any>;
  const nodeType = (data.nodeType as string) || '';
  // 开始/结束节点是流程骨架，禁止删除
  const isProtected = nodeType === 'start' || nodeType === 'end';

  /** 节点表单分发 —— 按 nodeType 渲染对应配置表单；所有修改统一经 onChange 回调写回画布节点数据 */
  const renderFields = () => {
    switch (nodeType) {
      case 'llm':
        return (
          <>
            <Section title="基础信息">
              <Field
                label="节点名称"
                value={data.label as string}
                onChange={(v) => onChange(selectedNode.id, 'label', v)}
                placeholder="LLM 大模型"
              />
            </Section>
            <Section title="输入">
              <VariableListEditor
                items={normalizeInputs(data)}
                onChange={(items) => onChange(selectedNode.id, 'inputs', items)}
                defaultPlaceholder="引用上游变量，如 {{user_input}}"
              />
              <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                声明输入变量，default 填引用上游的值；未声明则回退全局变量
              </div>
            </Section>
            <Section title="节点配置">
              <Field
                label="系统提示词"
                value={data.system_prompt as string}
                onChange={(v) => onChange(selectedNode.id, 'system_prompt', v)}
                textarea
                placeholder={'可选，设定模型角色与行为'}
                action={
                  <PromptTemplatePicker
                    templates={promptTemplates}
                    onApply={(content) =>
                      onChange(selectedNode.id, 'system_prompt', content)
                    }
                  />
                }
              />
              <Field
                label="用户提示词"
                value={data.user_prompt ?? data.prompt ?? ''}
                onChange={(v) => onChange(selectedNode.id, 'user_prompt', v)}
                textarea
                placeholder={'请回答：{{input}}\n支持 {{变量名}} 引用上游输出'}
                action={
                  <PromptTemplatePicker
                    templates={promptTemplates}
                    onApply={(content) =>
                      onChange(selectedNode.id, 'user_prompt', content)
                    }
                  />
                }
              />
              <VarHint nodes={nodes} />
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                <label
                  htmlFor="pp-llm-model"
                  style={{
                    fontSize: 11,
                    fontWeight: 600,
                    color: 'var(--db-muted-fg)',
                  }}
                >
                  模型
                </label>
                <select
                  id="pp-llm-model"
                  value={data.model || 'deepseek-v4-flash'}
                  onChange={(e) =>
                    onChange(selectedNode.id, 'model', e.target.value)
                  }
                  style={{ ...FIELD_STYLE, cursor: 'pointer' }}
                >
                  {models.length === 0 && (
                    <option value="deepseek-v4-flash">deepseek-v4-flash</option>
                  )}
                  {models.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.name}
                    </option>
                  ))}
                </select>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                <div
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                  }}
                >
                  <label
                    htmlFor="pp-llm-temp"
                    style={{
                      fontSize: 11,
                      fontWeight: 600,
                      color: 'var(--db-muted-fg)',
                    }}
                  >
                    温度
                  </label>
                  <span
                    style={{
                      fontSize: 12,
                      color: 'var(--db-primary)',
                      fontWeight: 600,
                    }}
                  >
                    {data.temperature}
                  </span>
                </div>
                <input
                  id="pp-llm-temp"
                  type="range"
                  min={0}
                  max={2}
                  step={0.1}
                  value={data.temperature}
                  onChange={(e) =>
                    onChange(
                      selectedNode.id,
                      'temperature',
                      Number(e.target.value),
                    )
                  }
                  style={{ width: '100%', accentColor: 'var(--db-primary)' }}
                />
                <div
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    fontSize: 10,
                    color: 'var(--db-muted-fg)',
                  }}
                >
                  <span>精确</span>
                  <span>创意</span>
                </div>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                <label
                  htmlFor="pp-llm-format"
                  style={{
                    fontSize: 11,
                    fontWeight: 600,
                    color: 'var(--db-muted-fg)',
                  }}
                >
                  输出格式
                </label>
                <select
                  id="pp-llm-format"
                  value={data.output_format || 'text'}
                  onChange={(e) =>
                    onChange(selectedNode.id, 'output_format', e.target.value)
                  }
                  style={{ ...FIELD_STYLE, cursor: 'pointer' }}
                >
                  <option value="text">文本</option>
                  <option value="json">JSON</option>
                </select>
              </div>
            </Section>
            <Section title="高级设置">
              <NumberField
                label="执行超时（秒）"
                value={data.timeout}
                onChange={(v) => onChange(selectedNode.id, 'timeout', v)}
                min={1}
              />
              <NumberField
                label="重试次数"
                value={data.retry_count}
                onChange={(v) => onChange(selectedNode.id, 'retry_count', v)}
                min={0}
              />
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                <label
                  htmlFor="pp-llm-onerror"
                  style={{
                    fontSize: 11,
                    fontWeight: 600,
                    color: 'var(--db-muted-fg)',
                  }}
                >
                  异常处理方式
                </label>
                <select
                  id="pp-llm-onerror"
                  value={data.on_error || 'interrupt'}
                  onChange={(e) =>
                    onChange(selectedNode.id, 'on_error', e.target.value)
                  }
                  style={{ ...FIELD_STYLE, cursor: 'pointer' }}
                >
                  <option value="interrupt">中断流程</option>
                  <option value="continue">继续执行</option>
                </select>
              </div>
            </Section>
            <Section title="输出">
              <OutputListEditor
                items={normalizeOutputs(data)}
                onChange={(items) =>
                  onChange(selectedNode.id, 'outputs', items)
                }
              />
            </Section>
          </>
        );
      case 'agent':
        return (
          <>
            <Section title="基础信息">
              <Field
                label="节点名称"
                value={data.label as string}
                onChange={(v) => onChange(selectedNode.id, 'label', v)}
                placeholder="Agent 节点"
              />
            </Section>
            <Section title="输入">
              <VariableListEditor
                items={normalizeInputs(data)}
                onChange={(items) => onChange(selectedNode.id, 'inputs', items)}
                defaultPlaceholder="引用上游变量，如 {{user_input}}"
              />
              <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                声明输入变量，default 填引用上游的值；未声明则回退全局变量
              </div>
            </Section>
            <Section title="节点配置">
              <Field
                label="系统提示词"
                value={data.prompt as string}
                onChange={(v) => onChange(selectedNode.id, 'prompt', v)}
                textarea
              />
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                <span
                  style={{
                    fontSize: 11,
                    fontWeight: 600,
                    color: 'var(--db-muted-fg)',
                  }}
                >
                  工具
                </span>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                  {tools.map((t) => {
                    const selected = (data.tools as string[])?.includes(t.name);
                    return (
                      <button
                        key={t.name}
                        type="button"
                        title={t.description}
                        onClick={() => {
                          const cur = (data.tools as string[]) || [];
                          onChange(
                            selectedNode.id,
                            'tools',
                            selected
                              ? cur.filter((x) => x !== t.name)
                              : [...cur, t.name],
                          );
                        }}
                        style={{
                          padding: '4px 12px',
                          border: `1px solid ${selected ? 'var(--db-primary)' : 'var(--db-border)'}`,
                          borderRadius: 999,
                          fontSize: 12,
                          cursor: 'pointer',
                          background: selected
                            ? 'color-mix(in srgb, var(--db-primary) 10%, transparent)'
                            : 'transparent',
                          color: selected
                            ? 'var(--db-primary)'
                            : 'var(--db-muted-fg)',
                        }}
                      >
                        {t.name}
                      </button>
                    );
                  })}
                </div>
                {tools.length === 0 && (
                  <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                    工具列表加载中...
                  </div>
                )}
                <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                  点击选择可用工具，悬停查看描述
                </div>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                <span
                  style={{
                    fontSize: 11,
                    fontWeight: 600,
                    color: 'var(--db-muted-fg)',
                  }}
                >
                  技能
                </span>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                  {skills.map((s) => {
                    const selected = (data.skills as string[])?.includes(s.id);
                    return (
                      <button
                        key={s.id}
                        type="button"
                        onClick={() => {
                          const cur = (data.skills as string[]) || [];
                          onChange(
                            selectedNode.id,
                            'skills',
                            selected
                              ? cur.filter((x) => x !== s.id)
                              : [...cur, s.id],
                          );
                        }}
                        style={{
                          padding: '4px 12px',
                          border: `1px solid ${selected ? 'var(--db-primary)' : 'var(--db-border)'}`,
                          borderRadius: 999,
                          fontSize: 12,
                          cursor: 'pointer',
                          background: selected
                            ? 'color-mix(in srgb, var(--db-primary) 10%, transparent)'
                            : 'transparent',
                          color: selected
                            ? 'var(--db-primary)'
                            : 'var(--db-muted-fg)',
                        }}
                      >
                        {s.name}
                      </button>
                    );
                  })}
                </div>
                {skills.length === 0 && (
                  <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                    技能列表加载中...
                  </div>
                )}
                <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                  点击选择挂载技能，执行时注入技能提示词
                </div>
              </div>
            </Section>
            <Section title="高级设置">
              <NumberField
                label="执行超时（秒）"
                value={data.timeout}
                onChange={(v) => onChange(selectedNode.id, 'timeout', v)}
                min={1}
              />
              <NumberField
                label="重试次数"
                value={data.retry_count}
                onChange={(v) => onChange(selectedNode.id, 'retry_count', v)}
                min={0}
              />
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                <label
                  htmlFor="pp-agent-onerror"
                  style={{
                    fontSize: 11,
                    fontWeight: 600,
                    color: 'var(--db-muted-fg)',
                  }}
                >
                  异常处理方式
                </label>
                <select
                  id="pp-agent-onerror"
                  value={data.on_error || 'interrupt'}
                  onChange={(e) =>
                    onChange(selectedNode.id, 'on_error', e.target.value)
                  }
                  style={{ ...FIELD_STYLE, cursor: 'pointer' }}
                >
                  <option value="interrupt">中断流程</option>
                  <option value="continue">继续执行</option>
                </select>
              </div>
            </Section>
            <Section title="输出">
              <OutputListEditor
                items={normalizeOutputs(data)}
                onChange={(items) =>
                  onChange(selectedNode.id, 'outputs', items)
                }
              />
            </Section>
          </>
        );
      case 'intent': {
        // 意图识别：node.data.intents 映射为本地可编辑结构，增删改后整块写回，避免受控输入引用脱节
        const intentItems: Array<{
          name: string;
          description: string;
          examples: string[];
        }> = (Array.isArray(data.intents) ? data.intents : []).map(
          (it: any) => ({
            name: (it?.name as string) || '',
            description: (it?.description as string) || '',
            examples: (Array.isArray(it?.examples) ? it.examples : []).map(
              (e: any) => String(e),
            ),
          }),
        );
        const updateIntent = (
          idx: number,
          key: 'name' | 'description',
          value: string,
        ) => {
          onChange(
            selectedNode.id,
            'intents',
            intentItems.map((it, i) =>
              i === idx ? { ...it, [key]: value } : it,
            ),
          );
        };
        const updateIntentExamples = (idx: number, value: string) => {
          onChange(
            selectedNode.id,
            'intents',
            intentItems.map((it, i) =>
              i === idx
                ? {
                    ...it,
                    examples: value
                      .split('\n')
                      .map((s) => s.trim())
                      .filter(Boolean),
                  }
                : it,
            ),
          );
        };
        const addIntent = () => {
          onChange(selectedNode.id, 'intents', [
            ...intentItems,
            { name: '', description: '', examples: [] },
          ]);
        };
        const removeIntent = (idx: number) => {
          onChange(
            selectedNode.id,
            'intents',
            intentItems.filter((_, i) => i !== idx),
          );
        };
        return (
          <>
            <Section title="基础信息">
              <Field
                label="节点名称"
                value={data.label as string}
                onChange={(v) => onChange(selectedNode.id, 'label', v)}
                placeholder="意图识别"
              />
            </Section>
            <Section title="输入">
              <VariableListEditor
                items={normalizeInputs(data)}
                onChange={(items) => onChange(selectedNode.id, 'inputs', items)}
                defaultPlaceholder="引用上游变量，如 {{user_input}}"
              />
              <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                声明输入变量，default 填引用上游的值；未声明则回退全局变量
              </div>
            </Section>
            <Section title="节点配置">
              <Field
                label="识别文本"
                value={data.text as string}
                onChange={(v) => onChange(selectedNode.id, 'text', v)}
                textarea
                placeholder={'{{_last}}\n支持 {{变量名}} 引用上游输出'}
              />
              <VarHint nodes={nodes} />
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                <span
                  style={{
                    fontSize: 11,
                    fontWeight: 600,
                    color: 'var(--db-muted-fg)',
                  }}
                >
                  意图类别
                </span>
                {intentItems.map((it, idx) => {
                  // 意图项无稳定唯一字段（name 可为空）；位置 key 保证编辑内容时输入框不失焦
                  const rowKey = `intent-${idx}`;
                  return (
                    <div
                      key={rowKey}
                      style={{
                        display: 'flex',
                        flexDirection: 'column',
                        gap: 6,
                        padding: 10,
                        border: '1px solid var(--db-border)',
                        borderRadius: 8,
                      }}
                    >
                      <div
                        style={{
                          display: 'flex',
                          justifyContent: 'space-between',
                          alignItems: 'center',
                        }}
                      >
                        <span
                          style={{
                            fontSize: 11,
                            fontWeight: 600,
                            color: 'var(--db-muted-fg)',
                          }}
                        >
                          意图 {idx + 1}
                        </span>
                        <button
                          type="button"
                          onClick={() => removeIntent(idx)}
                          style={{
                            width: 24,
                            height: 24,
                            display: 'grid',
                            placeItems: 'center',
                            border: 0,
                            borderRadius: 6,
                            background: 'transparent',
                            color: '#ef4444',
                            cursor: 'pointer',
                          }}
                          title="删除意图"
                        >
                          <SvgIcon width={13} height={13} strokeWidth={2}>
                            <line x1="18" y1="6" x2="6" y2="18" />
                            <line x1="6" y1="6" x2="18" y2="18" />
                          </SvgIcon>
                        </button>
                      </div>
                      <input
                        value={it.name || ''}
                        onChange={(e) =>
                          updateIntent(idx, 'name', e.target.value)
                        }
                        placeholder="意图名，如 投诉"
                        style={FIELD_STYLE}
                      />
                      <input
                        value={it.description || ''}
                        onChange={(e) =>
                          updateIntent(idx, 'description', e.target.value)
                        }
                        placeholder="描述，如 用户对产品或服务表达不满"
                        style={FIELD_STYLE}
                      />
                      <textarea
                        value={(it.examples || []).join('\n')}
                        onChange={(e) =>
                          updateIntentExamples(idx, e.target.value)
                        }
                        placeholder={
                          '示例（每行一个），如：\n你们快递太慢了\n我要投诉你们客服'
                        }
                        rows={3}
                        style={{
                          ...FIELD_STYLE,
                          height: 'auto',
                          padding: '8px 10px',
                          resize: 'vertical',
                          lineHeight: 1.5,
                          fontFamily: 'inherit',
                        }}
                      />
                    </div>
                  );
                })}
                <button
                  type="button"
                  onClick={addIntent}
                  style={{
                    height: 34,
                    border: '1px dashed var(--db-border)',
                    borderRadius: 8,
                    background: 'transparent',
                    color: 'var(--db-primary)',
                    fontSize: 12,
                    cursor: 'pointer',
                  }}
                >
                  + 添加意图
                </button>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                <label
                  htmlFor="pp-intent-model"
                  style={{
                    fontSize: 11,
                    fontWeight: 600,
                    color: 'var(--db-muted-fg)',
                  }}
                >
                  模型
                </label>
                <select
                  id="pp-intent-model"
                  value={data.model || 'deepseek-v4-flash'}
                  onChange={(e) =>
                    onChange(selectedNode.id, 'model', e.target.value)
                  }
                  style={{ ...FIELD_STYLE, cursor: 'pointer' }}
                >
                  {models.length === 0 && (
                    <option value="deepseek-v4-flash">deepseek-v4-flash</option>
                  )}
                  {models.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.name}
                    </option>
                  ))}
                </select>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                <div
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                  }}
                >
                  <label
                    htmlFor="pp-intent-temp"
                    style={{
                      fontSize: 11,
                      fontWeight: 600,
                      color: 'var(--db-muted-fg)',
                    }}
                  >
                    温度
                  </label>
                  <span
                    style={{
                      fontSize: 12,
                      color: 'var(--db-primary)',
                      fontWeight: 600,
                    }}
                  >
                    {data.temperature}
                  </span>
                </div>
                <input
                  id="pp-intent-temp"
                  type="range"
                  min={0}
                  max={2}
                  step={0.1}
                  value={data.temperature}
                  onChange={(e) =>
                    onChange(
                      selectedNode.id,
                      'temperature',
                      Number(e.target.value),
                    )
                  }
                  style={{ width: '100%', accentColor: 'var(--db-primary)' }}
                />
                <div
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    fontSize: 10,
                    color: 'var(--db-muted-fg)',
                  }}
                >
                  <span>精确</span>
                  <span>创意</span>
                </div>
              </div>
              <NumberField
                label="最低置信度"
                value={data.min_confidence}
                onChange={(v) => onChange(selectedNode.id, 'min_confidence', v)}
                min={0}
              />
              <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                置信度低于该值时 intent 置空，可用 switch 的 is_empty 判断转人工
              </div>
            </Section>
            <Section title="输出">
              <OutputListEditor
                items={normalizeOutputs(data)}
                onChange={(items) =>
                  onChange(selectedNode.id, 'outputs', items)
                }
              />
              <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                可用输出名：intent（意图名）、confidence（置信度 0~1）
              </div>
            </Section>
          </>
        );
      }
      case 'knowledge':
        return (
          <>
            <Section title="基础信息">
              <Field
                label="节点名称"
                value={data.label as string}
                onChange={(v) => onChange(selectedNode.id, 'label', v)}
                placeholder="知识库检索"
              />
            </Section>
            <Section title="输入">
              <VariableListEditor
                items={normalizeInputs(data)}
                onChange={(items) => onChange(selectedNode.id, 'inputs', items)}
                defaultPlaceholder="引用上游变量，如 {{user_input}}"
              />
              <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                声明输入变量，default 填引用上游的值；未声明则回退全局变量
              </div>
            </Section>
            <Section title="节点配置">
              <Field
                label="检索问题"
                value={data.query as string}
                onChange={(v) => onChange(selectedNode.id, 'query', v)}
                textarea
                placeholder={'{{_last}}\n支持 {{变量名}} 引用上游输出'}
              />
              <VarHint nodes={nodes} />
              <NumberField
                label="检索条数"
                value={data.top_k}
                onChange={(v) => onChange(selectedNode.id, 'top_k', v)}
                min={1}
              />
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                <label
                  htmlFor="knowledge-collection"
                  style={{
                    fontSize: 11,
                    fontWeight: 600,
                    color: 'var(--db-muted-fg)',
                  }}
                >
                  知识库集合
                </label>
                <select
                  id="knowledge-collection"
                  value={data.collection_id || ''}
                  onChange={(e) =>
                    onChange(selectedNode.id, 'collection_id', e.target.value)
                  }
                  style={{ ...FIELD_STYLE, cursor: 'pointer' }}
                >
                  <option value="">全部文档</option>
                  {collections.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
                <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                  限定检索范围；留空检索全部文档
                </div>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                <label
                  htmlFor="pp-kb-rerank"
                  style={{
                    fontSize: 11,
                    fontWeight: 600,
                    color: 'var(--db-muted-fg)',
                  }}
                >
                  重排序
                </label>
                <select
                  id="pp-kb-rerank"
                  value={String(data.use_rerank)}
                  onChange={(e) =>
                    onChange(
                      selectedNode.id,
                      'use_rerank',
                      e.target.value === 'true',
                    )
                  }
                  style={{ ...FIELD_STYLE, cursor: 'pointer' }}
                >
                  <option value="true">启用</option>
                  <option value="false">禁用</option>
                </select>
              </div>
            </Section>
            <Section title="输出">
              <OutputListEditor
                items={normalizeOutputs(data)}
                onChange={(items) =>
                  onChange(selectedNode.id, 'outputs', items)
                }
              />
              <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                可用输出名：results（检索结果数组）、context（拼接上下文）
              </div>
            </Section>
          </>
        );
      case 'switch': {
        // switch 节点的下游节点列表（跳转目标下拉选项）
        const downstream = edges
          .filter((e) => e.source === selectedNode.id)
          .map((e) => {
            const targetNode = nodes.find((n) => n.id === e.target);
            const label = (targetNode?.data as { label?: string } | undefined)
              ?.label;
            return { id: e.target, label: label || e.target };
          });
        const isEmptyOp = (op: string) =>
          op === 'is_empty' || op === 'is_not_empty';
        // 归一化：旧平铺 {field,op,value,target} → 新 {rules:[{field,op,value}], target}
        const conditions = ((data.conditions as Array<any>) || []).map((c) =>
          c && Array.isArray(c.rules)
            ? { rules: c.rules, target: c.target || '' }
            : {
                rules: [
                  {
                    field: c?.field || '',
                    op: c?.op || '==',
                    value: c?.value || '',
                  },
                ],
                target: c?.target || '',
              },
        );

        const updateRule = (
          bidx: number,
          ridx: number,
          key: string,
          value: string,
        ) => {
          onChange(
            selectedNode.id,
            'conditions',
            conditions.map((c, ci) =>
              ci === bidx
                ? {
                    ...c,
                    rules: c.rules.map((r: any, ri: number) =>
                      ri === ridx ? { ...r, [key]: value } : r,
                    ),
                  }
                : c,
            ),
          );
        };
        const addRule = (bidx: number) => {
          onChange(
            selectedNode.id,
            'conditions',
            conditions.map((c, ci) =>
              ci === bidx
                ? {
                    ...c,
                    rules: [...c.rules, { field: '', op: '==', value: '' }],
                  }
                : c,
            ),
          );
        };
        const removeRule = (bidx: number, ridx: number) => {
          onChange(
            selectedNode.id,
            'conditions',
            conditions.map((c, ci) =>
              ci === bidx
                ? {
                    ...c,
                    rules: c.rules.filter((_: any, ri: number) => ri !== ridx),
                  }
                : c,
            ),
          );
        };
        const updateBranchTarget = (bidx: number, value: string) => {
          onChange(
            selectedNode.id,
            'conditions',
            conditions.map((c, ci) =>
              ci === bidx ? { ...c, target: value } : c,
            ),
          );
        };
        const addBranch = () => {
          onChange(selectedNode.id, 'conditions', [
            ...conditions,
            { rules: [{ field: '', op: '==', value: '' }], target: '' },
          ]);
        };
        const removeBranch = (bidx: number) => {
          onChange(
            selectedNode.id,
            'conditions',
            conditions.filter((_, i) => i !== bidx),
          );
        };

        return (
          <>
            <Section title="基础信息">
              <Field
                label="节点名称"
                value={data.label as string}
                onChange={(v) => onChange(selectedNode.id, 'label', v)}
                placeholder="条件分支"
              />
            </Section>
            <Section title="输入">
              <VariableListEditor
                items={normalizeInputs(data)}
                onChange={(items) => onChange(selectedNode.id, 'inputs', items)}
                defaultPlaceholder="引用上游变量，如 {{user_input}}"
              />
              <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                声明输入变量，default 填引用上游的值；未声明则回退全局变量
              </div>
            </Section>
            <Section title="节点配置">
              <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                分支内规则需全部满足（AND）；分支按顺序判断，命中即跳转；全不命中走默认分支。
              </div>
              {conditions.map((c: any, bidx: number) => {
                // 分支无稳定唯一字段；位置 key 保证编辑规则时输入框不失焦
                const rowKey = `branch-${bidx}`;
                return (
                  <div
                    key={rowKey}
                    style={{
                      display: 'flex',
                      flexDirection: 'column',
                      gap: 6,
                      padding: 10,
                      border: '1px solid var(--db-border)',
                      borderRadius: 8,
                    }}
                  >
                    <div
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                      }}
                    >
                      <span
                        style={{
                          fontSize: 11,
                          fontWeight: 600,
                          color: 'var(--db-muted-fg)',
                        }}
                      >
                        分支 {bidx + 1}
                      </span>
                      <button
                        type="button"
                        onClick={() => removeBranch(bidx)}
                        style={{
                          width: 24,
                          height: 24,
                          display: 'grid',
                          placeItems: 'center',
                          border: 0,
                          borderRadius: 6,
                          background: 'transparent',
                          color: '#ef4444',
                          cursor: 'pointer',
                        }}
                        title="删除分支"
                      >
                        <SvgIcon width={13} height={13} strokeWidth={2}>
                          <line x1="18" y1="6" x2="6" y2="18" />
                          <line x1="6" y1="6" x2="18" y2="18" />
                        </SvgIcon>
                      </button>
                    </div>
                    {c.rules.map((r: any, ridx: number) => {
                      // 规则无稳定唯一字段；位置 key 保证编辑规则时输入框不失焦
                      const rowKey = `rule-${ridx}`;
                      return (
                        <div
                          key={rowKey}
                          style={{
                            display: 'flex',
                            flexDirection: 'column',
                            gap: 4,
                            padding: 6,
                            border: '1px dashed var(--db-border)',
                            borderRadius: 6,
                          }}
                        >
                          <div
                            style={{
                              display: 'flex',
                              justifyContent: 'space-between',
                              alignItems: 'center',
                            }}
                          >
                            <span
                              style={{
                                fontSize: 10,
                                color: 'var(--db-muted-fg)',
                              }}
                            >
                              规则 {ridx + 1}
                            </span>
                            <button
                              type="button"
                              onClick={() => removeRule(bidx, ridx)}
                              style={{
                                width: 20,
                                height: 20,
                                display: 'grid',
                                placeItems: 'center',
                                border: 0,
                                borderRadius: 4,
                                background: 'transparent',
                                color: '#ef4444',
                                cursor: 'pointer',
                              }}
                              title="删除规则"
                            >
                              <SvgIcon width={11} height={11} strokeWidth={2}>
                                <line x1="18" y1="6" x2="6" y2="18" />
                                <line x1="6" y1="6" x2="18" y2="18" />
                              </SvgIcon>
                            </button>
                          </div>
                          <input
                            value={r.field || ''}
                            onChange={(e) =>
                              updateRule(bidx, ridx, 'field', e.target.value)
                            }
                            placeholder="字段，如 intent"
                            style={FIELD_STYLE}
                          />
                          <select
                            value={r.op || '=='}
                            onChange={(e) =>
                              updateRule(bidx, ridx, 'op', e.target.value)
                            }
                            style={{ ...FIELD_STYLE, cursor: 'pointer' }}
                          >
                            {OP_OPTIONS.map((o) => (
                              <option key={o.value} value={o.value}>
                                {o.label}
                              </option>
                            ))}
                          </select>
                          <input
                            value={r.value || ''}
                            onChange={(e) =>
                              updateRule(bidx, ridx, 'value', e.target.value)
                            }
                            placeholder={
                              isEmptyOp(r.op || '==')
                                ? '无需填写'
                                : '比较值，如 0.8'
                            }
                            disabled={isEmptyOp(r.op || '==')}
                            style={{
                              ...FIELD_STYLE,
                              ...(isEmptyOp(r.op || '==')
                                ? { opacity: 0.5, cursor: 'not-allowed' }
                                : {}),
                            }}
                          />
                        </div>
                      );
                    })}
                    <button
                      type="button"
                      onClick={() => addRule(bidx)}
                      style={{
                        height: 28,
                        border: '1px dashed var(--db-border)',
                        borderRadius: 6,
                        background: 'transparent',
                        color: 'var(--db-primary)',
                        fontSize: 11,
                        cursor: 'pointer',
                      }}
                    >
                      + 添加规则
                    </button>
                    <select
                      value={c.target || ''}
                      onChange={(e) => updateBranchTarget(bidx, e.target.value)}
                      style={{ ...FIELD_STYLE, cursor: 'pointer' }}
                    >
                      <option value="">选择跳转目标</option>
                      {downstream.map((d) => (
                        <option key={d.id} value={d.id}>
                          {d.label}
                        </option>
                      ))}
                    </select>
                  </div>
                );
              })}
              <button
                type="button"
                onClick={addBranch}
                style={{
                  height: 34,
                  border: '1px dashed var(--db-border)',
                  borderRadius: 8,
                  background: 'transparent',
                  color: 'var(--db-primary)',
                  fontSize: 12,
                  cursor: 'pointer',
                }}
              >
                + 添加分支
              </button>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                <label
                  htmlFor="pp-switch-default"
                  style={{
                    fontSize: 11,
                    fontWeight: 600,
                    color: 'var(--db-muted-fg)',
                  }}
                >
                  默认分支 (else)
                </label>
                <select
                  id="pp-switch-default"
                  value={data.default_target || ''}
                  onChange={(e) =>
                    onChange(selectedNode.id, 'default_target', e.target.value)
                  }
                  style={{ ...FIELD_STYLE, cursor: 'pointer' }}
                >
                  <option value="">（不填则走第一条出边）</option>
                  {downstream.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.label}
                    </option>
                  ))}
                </select>
              </div>
            </Section>
          </>
        );
      }
      case 'code':
        return (
          <>
            <Section title="基础信息">
              <Field
                label="节点名称"
                value={data.label as string}
                onChange={(v) => onChange(selectedNode.id, 'label', v)}
                placeholder="代码节点"
              />
            </Section>
            <Section title="输入">
              <VariableListEditor
                items={normalizeInputs(data)}
                onChange={(items) => onChange(selectedNode.id, 'inputs', items)}
                defaultPlaceholder="引用上游变量，如 {{user_input}}"
              />
              <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                声明输入变量，default 填引用上游的值；未声明则回退全局变量
              </div>
            </Section>
            <Section title="节点配置">
              <Field
                label="Python 代码"
                value={data.code as string}
                onChange={(v) => onChange(selectedNode.id, 'code', v)}
                textarea
                placeholder={
                  'result = "单值输出"\n# 或多输出：\n# result = {"title": "标题", "content": "正文"}'
                }
              />
            </Section>
            <Section title="输出">
              <OutputListEditor
                items={normalizeOutputs(data)}
                onChange={(items) =>
                  onChange(selectedNode.id, 'outputs', items)
                }
              />
              <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                返回 dict 时，输出名对应 dict 的 key；否则为单一 result。
              </div>
            </Section>
          </>
        );
      case 'http':
        return (
          <>
            <Section title="基础信息">
              <Field
                label="节点名称"
                value={data.label as string}
                onChange={(v) => onChange(selectedNode.id, 'label', v)}
                placeholder="HTTP 请求"
              />
            </Section>
            <Section title="输入">
              <VariableListEditor
                items={normalizeInputs(data)}
                onChange={(items) => onChange(selectedNode.id, 'inputs', items)}
                defaultPlaceholder="引用上游变量，如 {{user_input}}"
              />
              <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                声明输入变量，default 填引用上游的值；未声明则回退全局变量
              </div>
            </Section>
            <Section title="节点配置">
              <Field
                label="URL"
                value={data.url as string}
                onChange={(v) => onChange(selectedNode.id, 'url', v)}
                placeholder="https://api.example.com/data"
              />
              <VarHint nodes={nodes} />
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                <label
                  htmlFor="pp-http-method"
                  style={{
                    fontSize: 11,
                    fontWeight: 600,
                    color: 'var(--db-muted-fg)',
                  }}
                >
                  请求方法
                </label>
                <select
                  id="pp-http-method"
                  value={data.method || 'GET'}
                  onChange={(e) =>
                    onChange(selectedNode.id, 'method', e.target.value)
                  }
                  style={{ ...FIELD_STYLE, cursor: 'pointer' }}
                >
                  {['GET', 'POST', 'PUT', 'PATCH', 'DELETE'].map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
                </select>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                <span
                  style={{
                    fontSize: 11,
                    fontWeight: 600,
                    color: 'var(--db-muted-fg)',
                  }}
                >
                  请求头
                </span>
                <ParamListEditor
                  items={Object.entries(
                    (data.headers as Record<string, string>) || {},
                  ).map(([name, value]) => ({ name, value: String(value) }))}
                  onChange={(items) =>
                    onChange(
                      selectedNode.id,
                      'headers',
                      Object.fromEntries(
                        items.map((it) => [it.name.trim(), it.value]),
                      ),
                    )
                  }
                />
                <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                  键值对形式配置请求头，值支持 {'{{变量}}'} 引用
                </div>
              </div>
              <Field
                label="Body (JSON)"
                value={data.body ? JSON.stringify(data.body, null, 2) : ''}
                onChange={(v) => {
                  try {
                    onChange(
                      selectedNode.id,
                      'body',
                      v.trim() ? JSON.parse(v) : null,
                    );
                  } catch {
                    /* 非法 JSON：忽略本次变更，等待用户修正 */
                  }
                }}
                textarea
                placeholder='{"key": "{{变量}}"}'
              />
            </Section>
            <Section title="高级设置">
              <NumberField
                label="执行超时（秒）"
                value={data.timeout}
                onChange={(v) => onChange(selectedNode.id, 'timeout', v)}
                min={1}
              />
              <NumberField
                label="重试次数"
                value={data.retry_count}
                onChange={(v) => onChange(selectedNode.id, 'retry_count', v)}
                min={0}
              />
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                <label
                  htmlFor="pp-http-onerror"
                  style={{
                    fontSize: 11,
                    fontWeight: 600,
                    color: 'var(--db-muted-fg)',
                  }}
                >
                  异常处理方式
                </label>
                <select
                  id="pp-http-onerror"
                  value={data.on_error || 'interrupt'}
                  onChange={(e) =>
                    onChange(selectedNode.id, 'on_error', e.target.value)
                  }
                  style={{ ...FIELD_STYLE, cursor: 'pointer' }}
                >
                  <option value="interrupt">中断流程</option>
                  <option value="continue">继续执行</option>
                </select>
              </div>
            </Section>
            <Section title="输出">
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                <label
                  htmlFor={`pp-parse-${selectedNode.id}`}
                  style={{
                    fontSize: 11,
                    fontWeight: 600,
                    color: 'var(--db-muted-fg)',
                  }}
                >
                  解析 JSON 输出
                </label>
                <select
                  id={`pp-parse-${selectedNode.id}`}
                  value={String(data.parse_json !== false)}
                  onChange={(e) =>
                    onChange(
                      selectedNode.id,
                      'parse_json',
                      e.target.value === 'true',
                    )
                  }
                  style={{ ...FIELD_STYLE, cursor: 'pointer' }}
                >
                  <option value="true">启用（推荐）</option>
                  <option value="false">禁用</option>
                </select>
                <div
                  style={{
                    fontSize: 11,
                    color: 'var(--db-muted-fg)',
                    lineHeight: 1.6,
                  }}
                >
                  响应为 JSON 时自动把顶层字段并入节点输出（列表/标量包成
                  value）；body 原文与 status_code 始终可用。
                </div>
              </div>
              <OutputListEditor
                items={normalizeOutputs(data)}
                onChange={(items) =>
                  onChange(selectedNode.id, 'outputs', items)
                }
              />
              <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                可用输出名：body（响应文本）、status_code（状态码），以及解析出的
                JSON 顶层字段
              </div>
            </Section>
          </>
        );
      case 'connector': {
        const paramItems: Array<{ name: string; value: string }> = (
          Array.isArray(data.params) ? data.params : []
        ).map((p: any) => ({
          name: (p?.name as string) || '',
          value: (p?.value as string) || '',
        }));
        const selectedConnectorType =
          connectors.find((c) => c.id === data.connector_id)?.type || 'webhook';
        // 当前节点选中的动作（动作列表按连接器异步加载；id 无匹配=动作已被删）
        const curAction =
          nodeActions.find((a) => a.id === data.action_id) || null;
        const invokeMode =
          data.mode === 'sync' ||
          data.mode === 'async' ||
          data.mode === 'async_wait'
            ? data.mode
            : data.wait_for_callback
              ? 'async_wait'
              : data.async_mode
                ? 'async'
                : 'sync';
        const callbackCfg =
          data.callback && typeof data.callback === 'object'
            ? data.callback
            : {
                timeout_seconds: data.callback_timeout ?? 3600,
                output_ref: data.callback_ref || 'callback_payload',
              };
        return (
          <>
            <Section title="基础信息">
              <Field
                label="节点名称"
                value={data.label as string}
                onChange={(v) => onChange(selectedNode.id, 'label', v)}
                placeholder="外部系统"
              />
            </Section>
            <Section title="节点配置">
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                <label
                  htmlFor="pp-connector"
                  style={{
                    fontSize: 11,
                    fontWeight: 600,
                    color: 'var(--db-muted-fg)',
                  }}
                >
                  连接器
                </label>
                <select
                  id="pp-connector"
                  value={data.connector_id || ''}
                  onChange={(e) => {
                    onChange(selectedNode.id, 'connector_id', e.target.value);
                    // 动作归属旧连接器，切换时清空已选动作防跨连接器误用
                    onChange(selectedNode.id, 'action_id', '');
                  }}
                  style={{ ...FIELD_STYLE, cursor: 'pointer' }}
                >
                  <option value="">选择连接器</option>
                  {connectors.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
              </div>
              {data.connector_id && (
                <div
                  style={{ display: 'flex', flexDirection: 'column', gap: 4 }}
                >
                  <label
                    htmlFor="pp-connector-action"
                    style={{
                      fontSize: 11,
                      fontWeight: 600,
                      color: 'var(--db-muted-fg)',
                    }}
                  >
                    动作（可选）
                  </label>
                  <select
                    id="pp-connector-action"
                    value={data.action_id || ''}
                    onChange={(e) =>
                      onChange(selectedNode.id, 'action_id', e.target.value)
                    }
                    style={{ ...FIELD_STYLE, cursor: 'pointer' }}
                  >
                    <option value="">不使用动作（手动配置 method/path）</option>
                    {nodeActions.map((a) => (
                      <option key={a.id} value={a.id} disabled={!a.is_active}>
                        {a.code} · {a.name}
                        {a.is_active ? '' : '（已停用）'}
                      </option>
                    ))}
                  </select>
                  <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                    动作在「外部系统」页维护：选择后按动作定义的
                    method/path/入参契约执行
                  </div>
                </div>
              )}
              {curAction && (
                <div
                  style={{
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 6,
                    border: '1px solid var(--db-border)',
                    borderRadius: 8,
                    padding: '8px 10px',
                    background:
                      'color-mix(in srgb, var(--db-primary) 4%, transparent)',
                  }}
                >
                  <div
                    style={{
                      fontFamily: 'monospace',
                      fontSize: 12,
                      whiteSpace: 'nowrap',
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                    }}
                  >
                    <span
                      style={{
                        color: 'var(--db-primary)',
                        fontWeight: 600,
                        marginRight: 6,
                      }}
                    >
                      {curAction.method}
                    </span>
                    {curAction.path || '—'}
                  </div>
                  <div
                    style={{ display: 'flex', alignItems: 'center', gap: 8 }}
                  >
                    <DangerPillMini danger={curAction.danger} />
                    {curAction.idempotent && (
                      <span
                        style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}
                      >
                        幂等
                      </span>
                    )}
                    <span style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                      {curAction.params_schema?.length
                        ? `${curAction.params_schema.length} 个入参`
                        : '无入参'}
                    </span>
                  </div>
                </div>
              )}
              {data.action_id && !curAction && nodeActions.length > 0 && (
                <div style={{ fontSize: 11, color: '#ef4444' }}>
                  所选动作不存在或已删除，请重新选择或清除动作
                </div>
              )}
              {!data.action_id && (
                <div
                  style={{ display: 'flex', flexDirection: 'column', gap: 4 }}
                >
                  <label
                    htmlFor="pp-connector-method"
                    style={{
                      fontSize: 11,
                      fontWeight: 600,
                      color: 'var(--db-muted-fg)',
                    }}
                  >
                    请求方法
                  </label>
                  <select
                    id="pp-connector-method"
                    value={data.method || 'POST'}
                    onChange={(e) =>
                      onChange(selectedNode.id, 'method', e.target.value)
                    }
                    style={{ ...FIELD_STYLE, cursor: 'pointer' }}
                  >
                    {['POST', 'PUT', 'GET'].map((m) => (
                      <option key={m} value={m}>
                        {m}
                      </option>
                    ))}
                  </select>
                </div>
              )}
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                <label
                  htmlFor="pp-connector-mode"
                  style={{
                    fontSize: 11,
                    fontWeight: 600,
                    color: 'var(--db-muted-fg)',
                  }}
                >
                  调用模式
                </label>
                <select
                  id="pp-connector-mode"
                  value={invokeMode}
                  onChange={(e) =>
                    onChange(selectedNode.id, 'mode', e.target.value)
                  }
                  style={{ ...FIELD_STYLE, cursor: 'pointer' }}
                >
                  <option value="sync">同步等待响应</option>
                  <option value="async">异步通知（不恢复流程）</option>
                  <option value="async_wait">等待远程回调（挂起并恢复）</option>
                </select>
                <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                  {invokeMode === 'sync' && '同步等待远程响应。'}
                  {invokeMode === 'async' &&
                    '返回 call_id 后继续；回调只更新调用记录，不恢复流程。'}
                  {invokeMode === 'async_wait' &&
                    '节点挂起，远程回调后从断点继续。'}
                </div>
              </div>
            </Section>
            {invokeMode === 'async_wait' && (
              <Section title="远程回调">
                <Field
                  label="回调超时（秒）"
                  value={String(callbackCfg.timeout_seconds ?? 3600)}
                  onChange={(v) =>
                    onChange(selectedNode.id, 'callback', {
                      ...callbackCfg,
                      timeout_seconds: Number(v) || 0,
                    })
                  }
                  placeholder="3600"
                />
                <Field
                  label="回调 payload 变量名"
                  value={
                    (callbackCfg.output_ref as string) || 'callback_payload'
                  }
                  onChange={(v) =>
                    onChange(selectedNode.id, 'callback', {
                      ...callbackCfg,
                      output_ref: v,
                    })
                  }
                  placeholder="callback_payload"
                />
                <div
                  style={{
                    fontSize: 11,
                    color: 'var(--db-muted-fg)',
                    lineHeight: 1.6,
                  }}
                >
                  等待回调时可用 {'{{callback_url}}'} /{' '}
                  {'{{callback_token}}'} 作为参数值；远程回调到达后从断点继续。
                </div>
              </Section>
            )}
            <Section title="请求参数">
              {selectedConnectorType === 'rest' && !data.action_id && (
                <Field
                  label="路径"
                  value={data.path as string}
                  onChange={(v) => onChange(selectedNode.id, 'path', v)}
                  placeholder="/tickets"
                />
              )}
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                <span
                  style={{
                    fontSize: 11,
                    fontWeight: 600,
                    color: 'var(--db-muted-fg)',
                  }}
                >
                  业务参数
                </span>
                <ParamListEditor
                  items={paramItems}
                  onChange={(items) =>
                    onChange(selectedNode.id, 'params', items)
                  }
                />
              </div>
            </Section>
            <Section title="输出">
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                <label
                  htmlFor={`pp-parse-${selectedNode.id}`}
                  style={{
                    fontSize: 11,
                    fontWeight: 600,
                    color: 'var(--db-muted-fg)',
                  }}
                >
                  解析 JSON 输出
                </label>
                <select
                  id={`pp-parse-${selectedNode.id}`}
                  value={String(data.parse_json !== false)}
                  onChange={(e) =>
                    onChange(
                      selectedNode.id,
                      'parse_json',
                      e.target.value === 'true',
                    )
                  }
                  style={{ ...FIELD_STYLE, cursor: 'pointer' }}
                >
                  <option value="true">启用（推荐）</option>
                  <option value="false">禁用</option>
                </select>
                <div
                  style={{
                    fontSize: 11,
                    color: 'var(--db-muted-fg)',
                    lineHeight: 1.6,
                  }}
                >
                  响应为 JSON 时自动把顶层字段并入节点输出（列表/标量包成
                  value）；body 原文与 status_code 始终可用。
                </div>
              </div>
              <OutputListEditor
                items={normalizeOutputs(data)}
                onChange={(items) =>
                  onChange(selectedNode.id, 'outputs', items)
                }
              />
              <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                可用输出名：body（响应文本）、status_code（状态码），以及解析出的
                JSON 顶层字段
              </div>
            </Section>
          </>
        );
      }
      case 'parallel':
        return (
          <>
            <Section title="基础信息">
              <Field
                label="节点名称"
                value={data.label as string}
                onChange={(v) => onChange(selectedNode.id, 'label', v)}
                placeholder="并行块"
              />
            </Section>
            <Section title="节点配置">
              <Field
                label="输出变量名"
                value={data.output_key as string}
                onChange={(v) => onChange(selectedNode.id, 'output_key', v)}
                placeholder="parallel_results"
              />
              <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                结构化结果（dict），下游用 {'{{输出变量名.分支输出名}}'}{' '}
                取用各分支结果
              </div>
              <div
                style={{
                  fontSize: 13,
                  color: 'var(--db-muted-fg)',
                  lineHeight: 1.6,
                }}
              >
                并行块是一个容器节点：
                <br />• 往容器内拖入普通节点，它们会自动并行执行
                <br />• 容器有左右连接柄，可连到上游/下游节点
                <br />• 容器内所有子节点完成后，才会触发下游节点
              </div>
            </Section>
          </>
        );
      case 'loop':
        return (
          <>
            <Section title="基础信息">
              <Field
                label="节点名称"
                value={data.label as string}
                onChange={(v) => onChange(selectedNode.id, 'label', v)}
                placeholder="循环"
              />
            </Section>
            <Section title="输入">
              <VariableListEditor
                items={normalizeInputs(data)}
                onChange={(items) => onChange(selectedNode.id, 'inputs', items)}
                defaultPlaceholder="引用上游数组，如 {{items}}"
              />
              <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                声明输入变量（如 items），foreach
                的数组来源从局部取；未声明则回退全局变量
              </div>
            </Section>
            <Section title="节点配置">
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                <label
                  htmlFor="pp-loop-mode"
                  style={{
                    fontSize: 11,
                    fontWeight: 600,
                    color: 'var(--db-muted-fg)',
                  }}
                >
                  循环方式
                </label>
                <select
                  id="pp-loop-mode"
                  value={data.mode || 'foreach'}
                  onChange={(e) =>
                    onChange(selectedNode.id, 'mode', e.target.value)
                  }
                  style={{ ...FIELD_STYLE, cursor: 'pointer' }}
                >
                  <option value="foreach">遍历数组 (foreach)</option>
                  <option value="count">固定次数 (count)</option>
                </select>
              </div>
              {(data.mode || 'foreach') === 'foreach' ? (
                <div
                  style={{ display: 'flex', flexDirection: 'column', gap: 4 }}
                >
                  <label
                    htmlFor="pp-loop-array"
                    style={{
                      fontSize: 11,
                      fontWeight: 600,
                      color: 'var(--db-muted-fg)',
                    }}
                  >
                    数组来源
                  </label>
                  <select
                    id="pp-loop-array"
                    value={data.array_var || ''}
                    onChange={(e) =>
                      onChange(selectedNode.id, 'array_var', e.target.value)
                    }
                    style={{ ...FIELD_STYLE, cursor: 'pointer' }}
                  >
                    <option value="">（选择输入变量作为数组来源）</option>
                    {normalizeInputs(data).map((inp) => (
                      <option key={inp.name} value={inp.name}>
                        {inp.name}
                      </option>
                    ))}
                  </select>
                  <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                    从上方「输入」区声明的变量中选择要遍历的数组
                  </div>
                </div>
              ) : (
                <NumberField
                  label="循环次数"
                  value={data.count}
                  onChange={(v) => onChange(selectedNode.id, 'count', v)}
                  min={1}
                />
              )}
              <NumberField
                label="最大迭代数"
                value={data.max_iterations}
                onChange={(v) => onChange(selectedNode.id, 'max_iterations', v)}
                min={1}
              />
            </Section>
            <Section title="输出">
              <OutputListEditor
                items={normalizeOutputs(data)}
                onChange={(items) =>
                  onChange(selectedNode.id, 'outputs', items)
                }
              />
              <div
                style={{
                  fontSize: 11,
                  color: 'var(--db-muted-fg)',
                  lineHeight: 1.6,
                }}
              >
                循环体内节点按连线拓扑执行，支持条件分支路由。
                <br />
                代码节点写 context["_break"]=True
                终止循环，context["_continue"]=True 跳过本轮。
              </div>
            </Section>
          </>
        );
      case 'input':
      case 'start': {
        // 归一化：旧格式（每行一个变量名的字符串）→ 新格式数组；新格式数组直接用
        const rawInputs = data.inputs;
        const inputItems: Array<{
          name: string;
          type: string;
          default: string;
        }> = Array.isArray(rawInputs)
          ? rawInputs
          : typeof rawInputs === 'string'
            ? rawInputs
                .split('\n')
                .map((l) => l.trim())
                .filter(Boolean)
                .map((name) => ({ name, type: 'string', default: '' }))
            : [];
        return (
          <>
            <Section title="基础信息">
              <Field
                label="节点名称"
                value={data.label as string}
                onChange={(v) => onChange(selectedNode.id, 'label', v)}
                placeholder={nodeType === 'start' ? '开始' : '输入节点'}
              />
            </Section>
            <Section title="节点配置">
              <VariableListEditor
                items={inputItems}
                onChange={(items) => onChange(selectedNode.id, 'inputs', items)}
                defaultPlaceholder="默认值"
              />
              <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                这些变量会作为流程的入参，可用 {'{{变量名}}'}{' '}
                引用；默认值按类型转换后作为初始值
              </div>
            </Section>
            {nodeType === 'start' && (
              <TriggerConfigEditor
                nodeId={selectedNode.id}
                data={data}
                onChange={onChange}
              />
            )}
          </>
        );
      }
      case 'schedule':
        return (
          <>
            <Section title="基础信息">
              <Field
                label="节点名称"
                value={data.label as string}
                onChange={(v) => onChange(selectedNode.id, 'label', v)}
                placeholder="定时任务"
              />
            </Section>
            <Section title="定时配置">
              <Field
                label="Cron 表达式"
                value={(data.cron as string) || '0 9 * * *'}
                onChange={(v) => onChange(selectedNode.id, 'cron', v)}
                placeholder="0 9 * * *"
              />
              <div
                style={{ display: 'flex', flexDirection: 'column', gap: 4 }}
              >
                <label
                  htmlFor="pp-schedule-enabled"
                  style={{
                    fontSize: 11,
                    fontWeight: 600,
                    color: 'var(--db-muted-fg)',
                  }}
                >
                  状态
                </label>
                <select
                  id="pp-schedule-enabled"
                  value={data.enabled === false ? 'false' : 'true'}
                  onChange={(e) =>
                    onChange(
                      selectedNode.id,
                      'enabled',
                      e.target.value === 'true',
                    )
                  }
                  style={{ ...FIELD_STYLE, cursor: 'pointer' }}
                >
                  <option value="true">启用</option>
                  <option value="false">停用</option>
                </select>
              </div>
              <div
                style={{
                  fontSize: 11,
                  color: 'var(--db-muted-fg)',
                  lineHeight: 1.6,
                }}
              >
                按 Cron 表达式定时触发整个流程，例如 0 9 * * * 表示每天
                09:00。调度器每 60 秒扫描一次；该节点本身不参与业务执行。
              </div>
            </Section>
          </>
        );
      case 'end':
        return (
          <>
            <Section title="基础信息">
              <Field
                label="节点名称"
                value={data.label as string}
                onChange={(v) => onChange(selectedNode.id, 'label', v)}
                placeholder="结束"
              />
            </Section>
            <Section title="节点配置">
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                <label
                  htmlFor="pp-end-output"
                  style={{
                    fontSize: 11,
                    fontWeight: 600,
                    color: 'var(--db-muted-fg)',
                  }}
                >
                  输出变量
                </label>
                <select
                  id="pp-end-output"
                  value={data.output_key || ''}
                  onChange={(e) =>
                    onChange(selectedNode.id, 'output_key', e.target.value)
                  }
                  style={{ ...FIELD_STYLE, cursor: 'pointer' }}
                >
                  <option value="">（不填则取最后执行的节点结果）</option>
                  {collectOutputNames(nodes).map((name) => (
                    <option key={name} value={name}>
                      {name === '_last' ? '_last（最后结果）' : name}
                    </option>
                  ))}
                </select>
                <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                  流程执行完成后，该变量的值作为最终结果返回。
                </div>
              </div>
            </Section>
          </>
        );
      case 'output':
        return (
          <>
            <Section title="基础信息">
              <Field
                label="节点名称"
                value={data.label as string}
                onChange={(v) => onChange(selectedNode.id, 'label', v)}
                placeholder="输出节点"
              />
            </Section>
            <Section title="节点配置">
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                <label
                  htmlFor="pp-output-key"
                  style={{
                    fontSize: 11,
                    fontWeight: 600,
                    color: 'var(--db-muted-fg)',
                  }}
                >
                  输出变量
                </label>
                <select
                  id="pp-output-key"
                  value={data.output_key || ''}
                  onChange={(e) =>
                    onChange(selectedNode.id, 'output_key', e.target.value)
                  }
                  style={{ ...FIELD_STYLE, cursor: 'pointer' }}
                >
                  <option value="">（不填则取最后执行的节点结果）</option>
                  {collectOutputNames(nodes).map((name) => (
                    <option key={name} value={name}>
                      {name === '_last' ? '_last（最后结果）' : name}
                    </option>
                  ))}
                </select>
                <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                  流程执行完成后，该变量的值作为最终结果返回。
                </div>
              </div>
            </Section>
          </>
        );
      case 'awaiting':
        return (
          <>
            <Section title="基础信息">
              <Field
                label="节点名称"
                value={data.label as string}
                onChange={(v) => onChange(selectedNode.id, 'label', v)}
                placeholder="人工审批"
              />
            </Section>
            <Section title="节点配置">
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                <label
                  htmlFor="pp-awaiting-mode"
                  style={{
                    fontSize: 11,
                    fontWeight: 600,
                    color: 'var(--db-muted-fg)',
                  }}
                >
                  挂起类型
                </label>
                <select
                  id="pp-awaiting-mode"
                  value={data.mode || 'approval'}
                  onChange={(e) =>
                    onChange(selectedNode.id, 'mode', e.target.value)
                  }
                  style={{ ...FIELD_STYLE, cursor: 'pointer' }}
                >
                  <option value="approval">人工审批（通过/拒绝）</option>
                  <option value="input">人工输入（填写值续跑）</option>
                </select>
              </div>
              <Field
                label={
                  (data.mode || 'approval') === 'input'
                    ? '输入提示（给填写人）'
                    : '审批说明（给审批人）'
                }
                value={data.prompt as string}
                onChange={(v) => onChange(selectedNode.id, 'prompt', v)}
                textarea
                placeholder={
                  (data.mode || 'approval') === 'input'
                    ? '说明需要人工填什么，如：请输入工单处理结果'
                    : '说明这笔操作为何需审批，如：请审批是否同意退款 200 元'
                }
              />
              <Field
                label="写回变量 ref"
                value={data.ref as string}
                onChange={(v) => onChange(selectedNode.id, 'ref', v)}
                placeholder={
                  (data.mode || 'approval') === 'input'
                    ? '续跑后该变量=人工填写的值'
                    : '通过后该变量写入 approved'
                }
              />
              <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
                {'输出的变量写入流程上下文，供后续节点 {{变量}} 引用。'}
              </div>
              <OutputListEditor
                items={normalizeOutputs(data)}
                onChange={(items) =>
                  onChange(selectedNode.id, 'outputs', items)
                }
              />
            </Section>
          </>
        );
      default:
        return (
          <div style={{ fontSize: 13, color: 'var(--db-muted-fg)' }}>
            未知节点类型
          </div>
        );
    }
  };

  // ── 节点面板渲染：头部（名称/类型/关闭）+ 表单区 + 删除按钮 ──
  return (
    <div
      style={{
        width: 320,
        minWidth: 320,
        background: 'var(--db-card)',
        borderLeft: '1px solid var(--db-border)',
        overflowY: 'auto',
      }}
    >
      {/* 面板头部：节点名称 / 类型 / 关闭按钮 */}
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          padding: '14px 16px',
          borderBottom: '1px solid var(--db-border)',
        }}
      >
        <div>
          <div style={{ fontSize: 14, fontWeight: 600, color: 'var(--db-fg)' }}>
            {(data.label as string) || selectedNode.id}
          </div>
          <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
            {nodeType} 节点
          </div>
        </div>
        <button
          type="button"
          onClick={onNodeClose}
          style={{
            width: 28,
            height: 28,
            display: 'grid',
            placeItems: 'center',
            border: 0,
            borderRadius: 6,
            background: 'transparent',
            color: 'var(--db-muted-fg)',
            cursor: 'pointer',
          }}
          title="关闭面板"
        >
          <SvgIcon width={14} height={14} strokeWidth={2}>
            <line x1="18" y1="6" x2="6" y2="18" />
            <line x1="6" y1="6" x2="18" y2="18" />
          </SvgIcon>
        </button>
      </div>

      {/* 表单区：按节点类型分发渲染 */}
      <div
        style={{
          padding: '24px',
          display: 'flex',
          flexDirection: 'column',
          gap: 20,
        }}
      >
        {renderFields()}
      </div>

      {/* Delete 按钮（开始/结束节点不显示） */}
      {!isProtected && (
        <div
          style={{
            padding: '12px 16px',
            borderTop: '1px solid var(--db-border)',
          }}
        >
          <button
            type="button"
            onClick={() => onDelete(selectedNode.id)}
            style={{
              width: '100%',
              height: 38,
              border: '1px solid color-mix(in srgb,#ef4444 40%,transparent)',
              borderRadius: 8,
              background: 'color-mix(in srgb,#ef4444 8%,transparent)',
              color: '#ef4444',
              font: '500 13px/1 sans-serif',
              cursor: 'pointer',
              transition: 'background .14s',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              gap: 6,
            }}
            onMouseEnter={(e) => {
              e.currentTarget.style.background =
                'color-mix(in srgb,#ef4444 16%,transparent)';
            }}
            onMouseLeave={(e) => {
              e.currentTarget.style.background =
                'color-mix(in srgb,#ef4444 8%,transparent)';
            }}
          >
            <SvgIcon width={14} height={14} strokeWidth={2}>
              <line x1="18" y1="6" x2="6" y2="18" />
              <line x1="6" y1="6" x2="18" y2="18" />
            </SvgIcon>
            删除节点
          </button>
          <div
            style={{
              fontSize: 11,
              color: 'var(--db-muted-fg)',
              textAlign: 'center',
              marginTop: 8,
            }}
          >
            也可选中节点后按 Delete 键删除
          </div>
        </div>
      )}
    </div>
  );
};

/** 分组区块 —— 标题 + 内容，属性面板统一分区 */
const Section: React.FC<{ title: string; children: React.ReactNode }> = ({
  title,
  children,
}) => (
  <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
    <div
      style={{
        fontSize: 12,
        fontWeight: 600,
        color: 'var(--db-fg)',
        paddingBottom: 6,
        borderBottom: '1px solid var(--db-border)',
      }}
    >
      {title}
    </div>
    {children}
  </div>
);

/** 变量引用提示 —— 统一展示当前画布可用的 {{变量}} */
const VarHint: React.FC<{ nodes: Node[] }> = ({ nodes }) => {
  const names = collectAllVarNames(nodes);
  return (
    <div style={{ fontSize: 11, color: 'var(--db-muted-fg)', lineHeight: 1.5 }}>
      可用变量：{names.map((n) => `{{${n}}}`).join('、') || '（无）'}
    </div>
  );
};

/** 提示词引用模板选择器 —— 选中模板后拉取详情，把 system 内容填充到提示词输入框（选中即填充，填充后仍可编辑） */
const PromptTemplatePicker: React.FC<{
  templates: Array<{ name: string }>;
  onApply: (content: string) => void;
}> = ({ templates, onApply }) => {
  const [applying, setApplying] = useState(false);
  const hasTemplates = templates.length > 0;
  return (
    <select
      value=""
      onChange={(e) => {
        const name = e.target.value;
        if (!name) return;
        setApplying(true);
        fetchPrompt(name)
          .then((detail) => onApply(detail.system))
          .catch(() => {})
          .finally(() => setApplying(false));
      }}
      disabled={applying || !hasTemplates}
      title="从提示词模板库引用模板内容填充到输入框"
      style={{
        ...FIELD_STYLE,
        width: 'auto',
        height: 24,
        padding: '0 6px',
        fontSize: 11,
        cursor: 'pointer',
      }}
    >
      <option value="">
        {!hasTemplates ? '暂无模板' : applying ? '填充中...' : '引用模板'}
      </option>
      {templates.map((t) => (
        <option key={t.name} value={t.name}>
          {t.name}
        </option>
      ))}
    </select>
  );
};

/** 数字输入组件 */
const NumberField: React.FC<{
  label: string;
  value: number;
  onChange: (v: number) => void;
  min?: number;
}> = ({ label, value, onChange, min }) => {
  const inputId = React.useId();
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
      <label
        htmlFor={inputId}
        style={{ fontSize: 11, fontWeight: 600, color: 'var(--db-muted-fg)' }}
      >
        {label}
      </label>
      <input
        id={inputId}
        type="number"
        min={min}
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        style={FIELD_STYLE}
      />
    </div>
  );
};

/** 单字段输入组件 */
const Field: React.FC<{
  label: string;
  value: string;
  onChange: (v: string) => void;
  placeholder?: string;
  textarea?: boolean;
  action?: React.ReactNode;
}> = ({ label, value, onChange, placeholder, textarea, action }) => {
  const inputId = React.useId();
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
        }}
      >
        <label
          htmlFor={inputId}
          style={{ fontSize: 11, fontWeight: 600, color: 'var(--db-muted-fg)' }}
        >
          {label}
        </label>
        {action}
      </div>
      {textarea ? (
        <textarea
          id={inputId}
          value={value || ''}
          onChange={(e) => onChange(e.target.value)}
          placeholder={placeholder}
          rows={4}
          style={{
            ...FIELD_STYLE,
            height: 'auto',
            padding: '8px 10px',
            resize: 'vertical',
            lineHeight: 1.5,
            fontFamily: 'inherit',
          }}
        />
      ) : (
        <input
          id={inputId}
          value={value || ''}
          onChange={(e) => onChange(e.target.value)}
          placeholder={placeholder}
          style={FIELD_STYLE}
        />
      )}
    </div>
  );
};

/** 变量列表编辑器 —— 变量名/类型/默认值三要素（input/start/各节点输入 共用） */
const VariableListEditor: React.FC<{
  items: Array<{ name: string; type: string; default: string }>;
  onChange: (
    items: Array<{ name: string; type: string; default: string }>,
  ) => void;
  defaultPlaceholder?: string;
}> = ({ items, onChange, defaultPlaceholder }) => {
  const updateItem = (idx: number, key: string, value: string) => {
    onChange(items.map((it, i) => (i === idx ? { ...it, [key]: value } : it)));
  };
  const addItem = () => {
    onChange([...items, { name: '', type: 'string', default: '' }]);
  };
  const removeItem = (idx: number) => {
    onChange(items.filter((_, i) => i !== idx));
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
      {items.map((it, idx) => {
        // 列表项无稳定唯一字段（name 可为空）；位置 key 保证编辑内容时输入框不失焦
        const rowKey = `item-${idx}`;
        return (
          <div
            key={rowKey}
            style={{
              display: 'flex',
              flexDirection: 'column',
              gap: 6,
              padding: 10,
              border: '1px solid var(--db-border)',
              borderRadius: 8,
            }}
          >
            <div
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
              }}
            >
              <span
                style={{
                  fontSize: 11,
                  fontWeight: 600,
                  color: 'var(--db-muted-fg)',
                }}
              >
                变量 {idx + 1}
              </span>
              <button
                type="button"
                onClick={() => removeItem(idx)}
                style={{
                  width: 24,
                  height: 24,
                  display: 'grid',
                  placeItems: 'center',
                  border: 0,
                  borderRadius: 6,
                  background: 'transparent',
                  color: '#ef4444',
                  cursor: 'pointer',
                }}
                title="删除变量"
              >
                <SvgIcon width={13} height={13} strokeWidth={2}>
                  <line x1="18" y1="6" x2="6" y2="18" />
                  <line x1="6" y1="6" x2="18" y2="18" />
                </SvgIcon>
              </button>
            </div>
            <input
              value={it.name || ''}
              onChange={(e) => updateItem(idx, 'name', e.target.value)}
              placeholder="变量名"
              style={FIELD_STYLE}
            />
            <select
              value={it.type || 'string'}
              onChange={(e) => updateItem(idx, 'type', e.target.value)}
              style={{ ...FIELD_STYLE, cursor: 'pointer' }}
            >
              <option value="string">字符串</option>
              <option value="number">数字</option>
              <option value="json">JSON</option>
            </select>
            <input
              value={it.default ?? ''}
              onChange={(e) => updateItem(idx, 'default', e.target.value)}
              placeholder={defaultPlaceholder}
              style={FIELD_STYLE}
            />
          </div>
        );
      })}
      <button
        type="button"
        onClick={addItem}
        style={{
          height: 34,
          border: '1px dashed var(--db-border)',
          borderRadius: 8,
          background: 'transparent',
          color: 'var(--db-primary)',
          fontSize: 12,
          cursor: 'pointer',
        }}
      >
        + 添加变量
      </button>
    </div>
  );
};

/** 业务参数列表编辑器 —— name/value 两列（connector 节点共用） */
const ParamListEditor: React.FC<{
  items: Array<{ name: string; value: string }>;
  onChange: (items: Array<{ name: string; value: string }>) => void;
}> = ({ items, onChange }) => {
  const updateItem = (idx: number, key: string, value: string) => {
    onChange(items.map((it, i) => (i === idx ? { ...it, [key]: value } : it)));
  };
  const addItem = () => onChange([...items, { name: '', value: '' }]);
  const removeItem = (idx: number) =>
    onChange(items.filter((_, i) => i !== idx));

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
      {items.map((it, idx) => {
        // 列表项无稳定唯一字段（name 可为空）；位置 key 保证编辑内容时输入框不失焦
        const rowKey = `item-${idx}`;
        return (
          <div
            key={rowKey}
            style={{
              display: 'flex',
              flexDirection: 'column',
              gap: 6,
              padding: 10,
              border: '1px solid var(--db-border)',
              borderRadius: 8,
            }}
          >
            <div
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
              }}
            >
              <span
                style={{
                  fontSize: 11,
                  fontWeight: 600,
                  color: 'var(--db-muted-fg)',
                }}
              >
                参数 {idx + 1}
              </span>
              <button
                type="button"
                onClick={() => removeItem(idx)}
                style={{
                  width: 24,
                  height: 24,
                  display: 'grid',
                  placeItems: 'center',
                  border: 0,
                  borderRadius: 6,
                  background: 'transparent',
                  color: '#ef4444',
                  cursor: 'pointer',
                }}
                title="删除参数"
              >
                <SvgIcon width={13} height={13} strokeWidth={2}>
                  <line x1="18" y1="6" x2="6" y2="18" />
                  <line x1="6" y1="6" x2="18" y2="18" />
                </SvgIcon>
              </button>
            </div>
            <input
              value={it.name || ''}
              onChange={(e) => updateItem(idx, 'name', e.target.value)}
              placeholder="参数名，如 title"
              style={FIELD_STYLE}
            />
            <input
              value={it.value || ''}
              onChange={(e) => updateItem(idx, 'value', e.target.value)}
              placeholder="值，支持 {{变量}}"
              style={FIELD_STYLE}
            />
          </div>
        );
      })}
      <button
        type="button"
        onClick={addItem}
        style={{
          height: 34,
          border: '1px dashed var(--db-border)',
          borderRadius: 8,
          background: 'transparent',
          color: 'var(--db-primary)',
          fontSize: 12,
          cursor: 'pointer',
        }}
      >
        + 添加参数
      </button>
    </div>
  );
};

/** 输出列表编辑器 —— 变量名/类型（llm/agent/code/http/loop 共用） */
const OutputListEditor: React.FC<{
  items: Array<{ name: string; type: string }>;
  onChange: (items: Array<{ name: string; type: string }>) => void;
}> = ({ items, onChange }) => {
  const updateItem = (idx: number, key: string, value: string) => {
    onChange(items.map((it, i) => (i === idx ? { ...it, [key]: value } : it)));
  };
  const addItem = () => {
    onChange([...items, { name: '', type: 'string' }]);
  };
  const removeItem = (idx: number) => {
    onChange(items.filter((_, i) => i !== idx));
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
      {items.map((it, idx) => {
        // 列表项无稳定唯一字段（name 可为空）；位置 key 保证编辑内容时输入框不失焦
        const rowKey = `item-${idx}`;
        return (
          <div
            key={rowKey}
            style={{
              display: 'flex',
              flexDirection: 'column',
              gap: 6,
              padding: 10,
              border: '1px solid var(--db-border)',
              borderRadius: 8,
            }}
          >
            <div
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
              }}
            >
              <span
                style={{
                  fontSize: 11,
                  fontWeight: 600,
                  color: 'var(--db-muted-fg)',
                }}
              >
                输出 {idx + 1}
              </span>
              <button
                type="button"
                onClick={() => removeItem(idx)}
                style={{
                  width: 24,
                  height: 24,
                  display: 'grid',
                  placeItems: 'center',
                  border: 0,
                  borderRadius: 6,
                  background: 'transparent',
                  color: '#ef4444',
                  cursor: 'pointer',
                }}
                title="删除输出"
              >
                <SvgIcon width={13} height={13} strokeWidth={2}>
                  <line x1="18" y1="6" x2="6" y2="18" />
                  <line x1="6" y1="6" x2="18" y2="18" />
                </SvgIcon>
              </button>
            </div>
            <input
              value={it.name || ''}
              onChange={(e) => updateItem(idx, 'name', e.target.value)}
              placeholder="变量名"
              style={FIELD_STYLE}
            />
            <select
              value={it.type || 'string'}
              onChange={(e) => updateItem(idx, 'type', e.target.value)}
              style={{ ...FIELD_STYLE, cursor: 'pointer' }}
            >
              <option value="string">字符串</option>
              <option value="number">数字</option>
              <option value="json">JSON</option>
            </select>
          </div>
        );
      })}
      <button
        type="button"
        onClick={addItem}
        style={{
          height: 34,
          border: '1px dashed var(--db-border)',
          borderRadius: 8,
          background: 'transparent',
          color: 'var(--db-primary)',
          fontSize: 12,
          cursor: 'pointer',
        }}
      >
        + 添加输出
      </button>
    </div>
  );
};

/** 触发方式编辑器 —— 开始节点专属：手动 / 定时(cron) / webhook(Service Account Bearer 认证) */
const TriggerConfigEditor: React.FC<{
  nodeId: string;
  data: Record<string, any>;
  onChange: (nodeId: string, key: string, value: unknown) => void;
}> = ({ nodeId, data, onChange }) => {
  const trigger = (data.trigger as Record<string, any>) || {};
  const type = (trigger.type as string) || 'manual';
  const update = (patch: Record<string, any>) =>
    onChange(nodeId, 'trigger', { ...trigger, ...patch });
  const path = (trigger.path as string) || '{path}';

  return (
    <Section title="触发方式">
      <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
        <label
          htmlFor="pp-trigger-type"
          style={{ fontSize: 11, fontWeight: 600, color: 'var(--db-muted-fg)' }}
        >
          触发方式
        </label>
        <select
          id="pp-trigger-type"
          value={type}
          onChange={(e) => update({ type: e.target.value })}
          style={{ ...FIELD_STYLE, cursor: 'pointer' }}
        >
          <option value="manual">手动</option>
          <option value="schedule">定时</option>
          <option value="webhook">Webhook 回调</option>
        </select>
      </div>
      {type === 'schedule' && (
        <Field
          label="Cron 表达式"
          value={(trigger.cron as string) || '0 9 * * *'}
          onChange={(v) => update({ cron: v })}
          placeholder="0 9 * * *"
        />
      )}
      {type === 'webhook' && (
        <>
          <Field
            label="回调路径"
            value={(trigger.path as string) || ''}
            onChange={(v) => update({ path: v })}
            placeholder="logistics/signed"
          />
          <div
            style={{
              fontSize: 11,
              color: 'var(--db-muted-fg)',
              lineHeight: 1.6,
              wordBreak: 'break-all',
            }}
          >
            回调地址：<code>POST /api/v1/webhook-trigger/{path}</code>
            <br />
            认证方式：外部系统持 Service Account 的 Bearer token，请求头{' '}
            <code>Authorization: Bearer &lt;SA key&gt;</code>
          </div>
        </>
      )}
      <div style={{ fontSize: 11, color: 'var(--db-muted-fg)' }}>
        {type === 'manual' && '流程仅可手动触发（设计器/列表「执行」）。'}
        {type === 'schedule' &&
          '按 Cron 表达式定时触发，例如 0 9 * * * 为每天 09:00。'}
        {type === 'webhook' &&
          '外部系统持 Service Account Bearer token 回调触发，未认证返回 401。'}
      </div>
    </Section>
  );
};

export default PropertyPanel;
