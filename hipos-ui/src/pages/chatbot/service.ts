import { OpenAIChatProvider, XRequest } from '@ant-design/x-sdk';
import { request } from '@umijs/max';
import type { AgentStep } from './data';

/** 会话级成本预算状态（与后端 budget SSE 事件字段逐一对齐）。 */
export interface ChatBudget {
  enabled: boolean;
  /** 本会话已用成本（美元；同后端 cost_estimate 币种） */
  used: number;
  /** 会话预算上限（system_config.chat_budget_per_session） */
  limit: number;
  remaining: number;
  /** 已用 ≥ 上限（后端拒绝新请求并下发超限文案） */
  over_limit: boolean;
  /** 已用 ≥ 上限 80%（警示档，变色提醒） */
  warn: boolean;
}

/**
 * 解析 SSE 工具轨迹 data 行 → AgentStep；非轨迹事件（content chunk / [DONE] 等）返回 undefined。
 * 对齐后端 chat.py `_agent_trace_events` 载荷：tool_call 的参数字段是 `arguments`、
 * artifact 的载荷字段是 `filename`（非任务描述中的 args/artifact）。
 */
export function parseAgentStep(dataLine: string): AgentStep | undefined {
  let data: Record<string, unknown>;
  try {
    data = JSON.parse(dataLine);
  } catch {
    return undefined;
  }
  const seq = Number(data.seq);
  if (!Number.isFinite(seq)) return undefined;
  switch (data.type) {
    case 'tool_call':
      return {
        seq,
        action: 'tool_call',
        tool: String(data.tool ?? ''),
        args: data.arguments,
      };
    case 'tool_result':
      return {
        seq,
        action: 'tool_result',
        tool: String(data.tool ?? ''),
        result: String(data.result ?? ''),
      };
    case 'think':
      return {
        seq,
        action: 'think',
        text: String(data.text ?? ''),
      };
    case 'artifact':
      // artifact 事件载荷为文件名；动作归入 tool_result（产物是工具执行的结果）
      // url 由后端持久化后下发（/uploads/...），供前端 <img> 内联渲染
      return {
        seq,
        action: 'tool_result',
        artifact: String(data.filename ?? ''),
        url: data.url ? String(data.url) : undefined,
      };
    default:
      return undefined;
  }
}

/**
 * 判定 SSE data 行是否为「清空正文区」事件（后端工具轮末补发，type=content_reset）。
 * 工具轮的模型过程旁白已作正文实时下行，轮末判定为工具轮后补发此事件；前端据此撤掉
 * 已渲染的旁白（真实推理/工具轨迹在 thinkContent/steps，不丢信息）。
 */
export function isContentReset(dataLine: string): boolean {
  try {
    return (JSON.parse(dataLine) as { type?: unknown }).type === 'content_reset';
  } catch {
    return false;
  }
}

/**
 * 解析 SSE budget 事件 data 行 → ChatBudget；非 budget 事件返回 undefined。
 * 对齐后端 chat.py `_budget_sse` 载荷：{type:'budget', used, limit, remaining, over_limit, warn}。
 */
export function parseBudget(dataLine: string): ChatBudget | undefined {
  let data: Record<string, unknown>;
  try {
    data = JSON.parse(dataLine);
  } catch {
    return undefined;
  }
  if (data.type !== 'budget') return undefined;
  return {
    enabled: true,
    used: Number(data.used ?? 0),
    limit: Number(data.limit ?? 0),
    remaining: Number(data.remaining ?? 0),
    over_limit: Boolean(data.over_limit),
    warn: Boolean(data.warn),
  };
}

/**
 * Agent 模式 Chat Provider：在 OpenAIChatProvider 之上识别 tool_call / tool_result / artifact
 * 事件，按 seq 累积进当前 assistant 消息的 steps；content 事件仍走父类累积逻辑（不受影响）。
 * budget 事件不改变消息，仅经 onBudget 回调上报（会话成本角标数据源）。
 */
export class AgentChatProvider extends OpenAIChatProvider {
  /** 每次收到后端 budget SSE 事件时触发（页面挂载用于更新会话成本角标）。 */
  onBudget?: (budget: ChatBudget) => void;

  transformMessage(info: any) {
    const origin = info?.originMessage as
      | {
          content: string;
          role: string;
          thinkContent?: string;
          steps?: AgentStep[];
        }
      | undefined;
    const dataLine =
      typeof info?.chunk?.data === 'string' ? info.chunk.data : '';
    const budget = parseBudget(dataLine);
    if (budget) {
      // 预算事件不参与消息累积：回调上报后按父类透传（父类对该行无 choices → 消息不变）
      this.onBudget?.(budget);
    }
    if (isContentReset(dataLine)) {
      // 清空正文区：撤掉工具轮已流入的过程旁白，保留已累积的思考/工具轨迹
      return {
        content: '',
        role: origin?.role || 'assistant',
        steps: origin?.steps || [],
        thinkContent: origin?.thinkContent,
      };
    }
    const step = parseAgentStep(dataLine);
    if (step) {
      // think 事件不进入 steps，累积为消息 thinkContent（AgentThink 折叠块逐字显示）
      // tool 事件与 think 事件都须透传 origin.thinkContent，否则后续事件会冲掉方案推理段
      return {
        content: origin?.content || '',
        role: origin?.role || 'assistant',
        thinkContent:
          step.action === 'think'
            ? (origin?.thinkContent || '') + (step.text || '')
            : origin?.thinkContent,
        steps:
          step.action === 'think'
            ? origin?.steps || []
            : [...(origin?.steps || []), step],
      };
    }
    const result = super.transformMessage(info) as {
      content: string;
      role: string;
    };
    // content 事件同样保留已累积的 thinkContent/steps，避免思考过程被后续流片冲掉
    return origin
      ? {
          ...result,
          steps: origin.steps || [],
          thinkContent: origin.thinkContent,
        }
      : result;
  }
}

/**
 * Chat provider — 指向本地后端 /api/v1/chat。
 * AgentChatProvider 发送 OpenAI 兼容的流式请求，并额外解析工具轨迹事件。
 */
export function createChatProvider() {
  return new AgentChatProvider({
    request: XRequest('/api/v1/chat', {
      manual: true,
      params: { model: 'deepseek-v4-flash', stream: true },
      // 后端 SSE 使用 \r\n\r\n 分隔事件（W3C 标准），XStream 默认 \n\n
      streamSeparator: '\r\n\r\n',
      partSeparator: '\r\n',
      // SSE 断线自动重连：间隔 3s，最多 3 次
      retryInterval: 3000,
      retryTimes: 3,
    }),
  });
}

export interface ConvItem {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

const API = '/api/v1/conversations';

/**
 * Fetch all conversations for the current user.
 * @returns List of conversations with title and timestamps
 */
export async function fetchConvs(): Promise<ConvItem[]> {
  return request(API);
}

/**
 * Create a new conversation.
 * @param title - Conversation title (default: '新对话')
 * @returns Created conversation record
 */
export async function createConv(title = '新对话'): Promise<ConvItem> {
  return request(API, { method: 'POST', data: { title } });
}

/**
 * Delete a conversation and its messages.
 * @param id - Conversation ID
 */
export async function deleteConv(id: string): Promise<void> {
  return request(`${API}/${id}`, { method: 'DELETE' });
}

export interface MsgItem {
  id: string;
  role: string;
  content: string;
  /** agent 模式思考过程文本（纯 LLM 路径与迁移前历史为空） */
  think_content?: string;
  /** 思考耗时（秒，reasoner/agent 模式落库，含静默 prefill：请求开始→首个可见产出；无思考与迁移前为 null） */
  think_seconds?: number;
  /** agent 模式工具轨迹（前端 AgentStep 形状，迁移前历史为空） */
  steps?: AgentStep[];
  /** 附件文件名列表（随用户消息持久化，气泡底部小标签展示） */
  attachments?: string[];
  /** 附件文档 ID（chip 点击打开用；迁移前历史为空） */
  attachment_ids?: string[];
  created_at: string;
}

/**
 * Fetch all messages for a specific conversation.
 * @param convId - Conversation ID
 * @returns List of messages with role, content, and timestamp
 */
export async function fetchMessages(convId: string): Promise<MsgItem[]> {
  return request(`${API}/${convId}/messages`);
}

/**
 * Update conversation metadata (rename / pin / unpin).
 * @param id - Conversation ID
 * @param data - Fields to update (title, is_pinned)
 */
export async function updateConv(
  id: string,
  data: Record<string, unknown>,
): Promise<void> {
  return request(`${API}/${id}`, { method: 'PUT', data });
}
