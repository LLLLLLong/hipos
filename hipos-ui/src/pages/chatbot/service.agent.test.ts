import { describe, expect, it, vi } from 'vitest';
import { OpenAIChatProvider } from '@ant-design/x-sdk';
import { AgentChatProvider, isContentReset, parseAgentStep } from './service';
import type { AgentStep } from './data';

describe('parseAgentStep（Agent 模式 SSE 轨迹解析）', () => {
  it('解析 tool_call / tool_result / artifact 事件并按 seq 累积排序', () => {
    const events = [
      '{"type":"tool_call","seq":1,"tool":"python_exec","arguments":{"code":"import pandas"}}',
      '{"type":"tool_result","seq":2,"tool":"python_exec","result":"sum=42"}',
      '{"type":"artifact","seq":3,"filename":"chart.png"}',
    ];
    const steps: AgentStep[] = [];
    for (const ev of events) {
      const step = parseAgentStep(ev);
      if (step) steps.push(step);
    }
    expect(steps).toEqual([
      {
        seq: 1,
        action: 'tool_call',
        tool: 'python_exec',
        args: { code: 'import pandas' },
      },
      { seq: 2, action: 'tool_result', tool: 'python_exec', result: 'sum=42' },
      { seq: 3, action: 'tool_result', artifact: 'chart.png' },
    ]);
  });

  it('artifact 事件解析出持久化 url（后端下发的 /uploads/... 地址）', () => {
    const step = parseAgentStep(
      '{"type":"artifact","seq":1,"filename":"chart.png","url":"/uploads/analysis/u1/abc/chart.png"}',
    );
    expect(step).toEqual({
      seq: 1,
      action: 'tool_result',
      artifact: 'chart.png',
      url: '/uploads/analysis/u1/abc/chart.png',
    });
  });

  it('非轨迹事件（content chunk / [DONE] / 非法 JSON）返回 undefined', () => {
    expect(
      parseAgentStep(
        '{"id":"x","object":"chat.completion.chunk","choices":[{"delta":{"content":"hi"}}]}',
      ),
    ).toBeUndefined();
    expect(parseAgentStep('[DONE]')).toBeUndefined();
    expect(parseAgentStep('not-json')).toBeUndefined();
  });
});

describe('content_reset（工具轮末清空正文区）', () => {
  it('isContentReset 仅识别 content_reset 事件', () => {
    expect(isContentReset('{"type":"content_reset","seq":2}')).toBe(true);
    expect(isContentReset('{"type":"tool_call","seq":1,"tool":"x"}')).toBe(false);
    expect(isContentReset('[DONE]')).toBe(false);
    expect(isContentReset('not-json')).toBe(false);
  });

  it('transformMessage 收到 content_reset 清空正文，保留 thinkContent/steps', () => {
    const provider = new AgentChatProvider({ request: { manual: true } } as never);
    let msg: Record<string, unknown> = {};
    const feed = (data: string) => {
      msg = provider.transformMessage({ originMessage: msg, chunk: { data } });
      return msg;
    };
    feed('{"type":"think","seq":1,"text":"先读数据"}');
    feed('{"type":"tool_call","seq":2,"tool":"python_exec","arguments":{}}');
    // 模拟工具轮旁白已流入正文
    msg = { ...msg, content: "I'll read the file." };
    // content_reset → 正文撤掉，思考/工具轨迹保留
    feed('{"type":"content_reset","seq":3}');
    expect(msg.content).toBe('');
    expect(msg.thinkContent).toBe('先读数据');
    expect(msg.steps).toHaveLength(1);
  });
});

describe('AgentChatProvider.transformMessage（thinkContent 跨事件透传）', () => {
  it('方案推理 think 事件后，tool_call / content 事件不冲掉 thinkContent', () => {
    const provider = new AgentChatProvider({ request: { manual: true } } as never);
    // content 事件走父类累积，这里 mock 固定返回，聚焦 thinkContent 透传
    const spy = vi
      .spyOn(OpenAIChatProvider.prototype, 'transformMessage')
      .mockReturnValue({ content: '最终回答', role: 'assistant' });

    let msg: Record<string, unknown> = {};
    const feed = (data: string) => {
      msg = provider.transformMessage({ originMessage: msg, chunk: { data } });
      return msg;
    };

    // 1) 方案推理 think 事件 → 累积 thinkContent
    feed('{"type":"think","seq":1,"text":"先读数据再统计"}');
    expect(msg.thinkContent).toBe('先读数据再统计');
    // 2) tool_call 事件 → 追加 steps，但 thinkContent 必须保留
    feed('{"type":"tool_call","seq":2,"tool":"python_exec","arguments":{}}');
    expect(msg.thinkContent).toBe('先读数据再统计');
    expect(msg.steps).toHaveLength(1);
    // 3) content 事件（父类）→ thinkContent / steps 同样保留，不被流片冲掉
    feed('{"type":"content","seq":3,"text":"回答"}');
    expect(msg.thinkContent).toBe('先读数据再统计');
    expect(msg.steps).toHaveLength(1);
    expect(msg.content).toBe('最终回答');

    spy.mockRestore();
  });
});
