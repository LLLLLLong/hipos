// src/pages/chatbot/data.d.ts

export interface ConversationItem {
  key: string;
  label: string;
  group?: string;
  isDraft?: boolean;
  isPinned?: boolean;
}

/** Agent 模式下的 ReAct 工具轨迹单步（tool_call / tool_result / artifact 产物）。 */
export interface AgentStep {
  seq: number;
  action: 'think' | 'tool_call' | 'tool_result' | 'answer';
  tool?: string;
  args?: unknown;
  result?: string;
  artifact?: string;
  /** 产物下载 URL（后端持久化后经 /uploads 静态服务暴露） */
  url?: string;
  /** 思考过程文本（think 事件载荷，累积进消息 thinkContent 而非 steps） */
  text?: string;
}

export type ParsedMessage =
  | { role: 'user'; content: string; attachments?: string[]; attachmentIds?: string[] }
  | {
      role: 'assistant';
      content: string;
      thinkContent?: string;
      /** 思考耗时（秒，历史 DB 值；「请求开始→首个可见产出」，含 reasoner 静默 prefill） */
      thinkSeconds?: number;
      steps?: AgentStep[];
    };
