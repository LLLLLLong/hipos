import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { AgentThink } from './AgentThink';
import type { ParsedMessage } from './data';

describe('AgentThink', () => {
  it('thinkContent 的 markdown 加粗渲染为 <strong>（非字面星号）', () => {
    const msg: ParsedMessage = {
      role: 'assistant',
      content: '',
      thinkContent: '**任务理解**：分析订单',
      steps: [],
    };
    render(<AgentThink msg={msg} streaming={false} />);
    const strong = document.querySelector('strong');
    expect(strong?.textContent).toBe('任务理解');
    expect(screen.queryByText(/\*\*任务理解\*\*/)).not.toBeInTheDocument();
  });

  it('渲染推理文本 + 工具轨迹行，artifact 渲染为文件名文本', () => {
    const msg: ParsedMessage = {
      role: 'assistant',
      content: '分析完成',
      thinkContent: '先读取 CSV',
      steps: [
        {
          seq: 1,
          action: 'tool_call',
          tool: 'python_exec',
          args: { code: 'df.head()' },
        },
        {
          seq: 2,
          action: 'tool_result',
          tool: 'python_exec',
          result: '5 行 × 3 列',
        },
        { seq: 3, action: 'tool_result', artifact: 'chart.png' },
      ],
    };
    render(<AgentThink msg={msg} streaming={false} />);
    expect(screen.getByText('先读取 CSV')).toBeInTheDocument();
    expect(screen.getByText(/调用工具：python_exec/)).toBeInTheDocument();
    expect(screen.getByText(/工具结果（python_exec）/)).toBeInTheDocument();
    expect(screen.getByText(/chart\.png/)).toBeInTheDocument();
    expect(screen.getByText('思考过程')).toBeInTheDocument();
  });

  it('thinkSecondsLabel 渲染思考 Xs 元信息（历史静态，正文型消息）', () => {
    const msg: ParsedMessage = {
      role: 'assistant',
      content: '',
      thinkContent: '逐步分析',
      steps: [],
    };
    render(
      <AgentThink msg={msg} streaming={false} thinkSecondsLabel="思考 3s" />,
    );
    expect(screen.getByText('思考 3s')).toBeInTheDocument();
    // 标题三态与思考文本不受影响
    expect(screen.getByText('思考过程')).toBeInTheDocument();
    expect(screen.getByText('逐步分析')).toBeInTheDocument();
  });

  it('历史持久化产物步骤（带 url）渲染缩略图 + 文件名', () => {
    const msg: ParsedMessage = {
      role: 'assistant',
      content: '分析完成',
      steps: [
        {
          seq: 1,
          action: 'tool_result',
          artifact: 'chart.png',
          url: '/uploads/analysis/u1/abc/chart.png',
        },
      ],
    };
    render(<AgentThink msg={msg} streaming={false} />);
    expect(screen.getByText('思考过程')).toBeInTheDocument();
    expect(screen.getByText('chart.png')).toBeInTheDocument();
    expect(screen.getByAltText('chart.png')).toBeInTheDocument();
  });

  it('流式无推理文字但有工具步骤时，标题如实反映执行中的工具（避免无字空转误导）', () => {
    const msg: ParsedMessage = {
      role: 'assistant',
      content: '',
      steps: [{ seq: 1, action: 'tool_call', tool: 'python_exec', args: {} }],
    };
    render(<AgentThink msg={msg} streaming />);
    expect(screen.getByText('正在执行工具 python_exec…')).toBeInTheDocument();
  });

  it('逐字引擎喂入 thinkText：只显示已截断的思考片段，忙态标题「正在思考…」', () => {
    const msg: ParsedMessage = {
      role: 'assistant',
      content: '',
      thinkContent: '逐步分析',
      steps: [],
    };
    const { rerender } = render(
      <AgentThink msg={msg} streaming thinkText="逐步分" />,
    );
    expect(screen.getByText('正在思考…')).toBeInTheDocument();
    expect(screen.getByText('逐步分')).toBeInTheDocument();
    expect(screen.queryByText('逐步分析')).not.toBeInTheDocument();
    rerender(<AgentThink msg={msg} streaming thinkText="逐步分析" />);
    expect(screen.getByText('逐步分析')).toBeInTheDocument();
  });

  it('思考仍在逐字时产物图不抢跑：thinkText 未满则隐藏，播完才出现', () => {
    const msg: ParsedMessage = {
      role: 'assistant',
      content: '分析完成',
      thinkContent: '逐步分析',
      steps: [
        {
          seq: 1,
          action: 'tool_result',
          artifact: 'chart.png',
          url: '/uploads/analysis/u1/abc/chart.png',
        },
      ],
    };
    const { rerender } = render(
      <AgentThink msg={msg} streaming thinkText="逐步分" />,
    );
    // 思考文字未逐字播完：产物名与缩略图都不可见
    expect(screen.queryByText('chart.png')).not.toBeInTheDocument();
    expect(screen.queryByAltText('chart.png')).not.toBeInTheDocument();
    // 思考文字播完：产物图随之出现
    rerender(<AgentThink msg={msg} streaming thinkText="逐步分析" />);
    expect(screen.getByText('chart.png')).toBeInTheDocument();
    expect(screen.getByAltText('chart.png')).toBeInTheDocument();
  });

  it('无 thinkText（历史/引擎已播完）直接渲染全文，不重复打字', () => {
    const msg: ParsedMessage = {
      role: 'assistant',
      content: '',
      thinkContent: '逐步分析',
      steps: [],
    };
    render(<AgentThink msg={msg} streaming={false} />);
    expect(screen.getByText('逐步分析')).toBeInTheDocument();
    expect(screen.getByText('思考过程')).toBeInTheDocument();
  });

  it('多产物步（≥2 带 url）聚合为缩略网格：逐 tile 渲染文件名 + alt，不再逐行整图', () => {
    const msg: ParsedMessage = {
      role: 'assistant',
      content: '',
      thinkContent: '生成两张图',
      steps: [
        { seq: 1, action: 'tool_call', tool: 'plot_tool', args: {} },
        {
          seq: 2,
          action: 'tool_result',
          artifact: 'chart_a.png',
          url: '/uploads/analysis/u1/abc/chart_a.png',
        },
        {
          seq: 3,
          action: 'tool_result',
          artifact: 'chart_b.png',
          url: '/uploads/analysis/u1/abc/chart_b.png',
        },
      ],
    };
    render(<AgentThink msg={msg} streaming={false} />);
    expect(screen.getByText('思考过程')).toBeInTheDocument();
    // 非产物步仍逐行渲染（工具轨迹不被网格吞掉）
    expect(screen.getByText(/调用工具：plot_tool/)).toBeInTheDocument();
    // 两张产物聚合进网格：文件名文本 + 图片 alt 各自可见
    expect(screen.getByText('chart_a.png')).toBeInTheDocument();
    expect(screen.getByAltText('chart_a.png')).toBeInTheDocument();
    expect(screen.getByText('chart_b.png')).toBeInTheDocument();
    expect(screen.getByAltText('chart_b.png')).toBeInTheDocument();
  });

  it('多产物揭晓节奏：thinkText 未播完隐藏网格，播完网格同现', () => {
    const msg: ParsedMessage = {
      role: 'assistant',
      content: '',
      thinkContent: '逐步分析',
      steps: [
        {
          seq: 1,
          action: 'tool_result',
          artifact: 'chart_a.png',
          url: '/uploads/analysis/u1/abc/chart_a.png',
        },
        {
          seq: 2,
          action: 'tool_result',
          artifact: 'chart_b.png',
          url: '/uploads/analysis/u1/abc/chart_b.png',
        },
      ],
    };
    const { rerender } = render(
      <AgentThink msg={msg} streaming thinkText="逐步分" />,
    );
    // 思考文字未逐字播完：多产物网格整体不可见
    expect(screen.queryByText('chart_a.png')).not.toBeInTheDocument();
    expect(screen.queryByAltText('chart_a.png')).not.toBeInTheDocument();
    expect(screen.queryByText('chart_b.png')).not.toBeInTheDocument();
    expect(screen.queryByAltText('chart_b.png')).not.toBeInTheDocument();
    // 思考文字播完：网格随「揭晓」同现
    rerender(<AgentThink msg={msg} streaming thinkText="逐步分析" />);
    expect(screen.getByText('chart_a.png')).toBeInTheDocument();
    expect(screen.getByAltText('chart_a.png')).toBeInTheDocument();
    expect(screen.getByText('chart_b.png')).toBeInTheDocument();
    expect(screen.getByAltText('chart_b.png')).toBeInTheDocument();
  });

  it('prefill：streaming + preThinking + 计时标签（无思考文本/步骤）→「正在思考…」+ 标签 + 骨架占位', () => {
    const msg: ParsedMessage = {
      role: 'assistant',
      content: '',
      steps: [],
    };
    render(
      <AgentThink
        msg={msg}
        streaming
        preThinking
        thinkSecondsLabel="思考 1.2s"
      />,
    );
    // 标题进入「正在思考…」（静默 prefill 也算思考等待），不再回落「正在处理…」
    expect(screen.getByText('正在思考…')).toBeInTheDocument();
    expect(screen.getByText('思考 1.2s')).toBeInTheDocument();
    // 思考骨架容器先「就位」：两行呼吸占位条标识「首个思考文本将至」（思考文字一到原位替换）
    expect(screen.getAllByTestId('think-skeleton-line')).toHaveLength(2);
    expect(screen.queryByText(/正在处理|工具已执行/)).not.toBeInTheDocument();
    expect(screen.queryByText('思考过程')).not.toBeInTheDocument();
  });

  it('prefill：preThinking 但无 thinkSecondsLabel → 不渲染骨架占位，标题仍「正在思考…」', () => {
    const msg: ParsedMessage = {
      role: 'assistant',
      content: '',
      steps: [],
    };
    render(<AgentThink msg={msg} streaming preThinking />);
    expect(screen.getByText('正在思考…')).toBeInTheDocument();
    expect(screen.queryByTestId('think-skeleton-line')).not.toBeInTheDocument();
  });

  it('非 reasoner 在途等待：prefillLabel=「正在处理…」→ 标题正在处理… + 骨架仍在，不冒充思考', () => {
    const msg: ParsedMessage = {
      role: 'assistant',
      content: '',
      steps: [],
    };
    render(
      <AgentThink
        msg={msg}
        streaming
        preThinking
        prefillLabel="正在处理…"
        thinkSecondsLabel="已等待 1.2s"
      />,
    );
    expect(screen.getByText('正在处理…')).toBeInTheDocument();
    expect(screen.getByText('已等待 1.2s')).toBeInTheDocument();
    expect(screen.getAllByTestId('think-skeleton-line')).toHaveLength(2);
    expect(screen.queryByText('正在思考…')).not.toBeInTheDocument();
    expect(screen.queryByText('思考过程')).not.toBeInTheDocument();
  });

  it('工具执行窗活动脉冲：末步 tool_call 在跑（有前置步骤）→ 唯一脉冲 + 标题仍在执行；流结束 → 熄灭', () => {
    const msg: ParsedMessage = {
      role: 'assistant',
      content: '',
      steps: [
        {
          seq: 1,
          action: 'tool_call',
          tool: 'python_exec',
          args: { code: 'df.head()' },
        },
        { seq: 2, action: 'tool_result', tool: 'python_exec', result: 'ok' },
        { seq: 3, action: 'tool_call', tool: 'plot_tool', args: { x: 'a' } },
      ],
    };
    const { rerender } = render(<AgentThink msg={msg} streaming />);
    // 仅末步（在跑 tool_call）脉冲，前置已完成步骤不脉冲
    expect(screen.getAllByTestId('running-tool-pulse')).toHaveLength(1);
    // header 仍走既有「正在执行工具 plot_tool…」（runningTitle 不因脉冲改动；无 think 文字时）
    expect(screen.getByText(/正在执行工具 plot_tool…/)).toBeInTheDocument();
    // 工具完成 / 流结束（末步仍在但 streaming=false）→ 脉冲熄灭
    rerender(<AgentThink msg={msg} streaming={false} />);
    expect(screen.queryByTestId('running-tool-pulse')).not.toBeInTheDocument();
  });

  it('工具完成：末步变为 tool_result（仍在流）→ 脉冲自然熄灭', () => {
    const running: ParsedMessage = {
      role: 'assistant',
      content: '',
      steps: [{ seq: 1, action: 'tool_call', tool: 'python_exec', args: {} }],
    };
    const done: ParsedMessage = {
      role: 'assistant',
      content: '',
      steps: [
        { seq: 1, action: 'tool_call', tool: 'python_exec', args: {} },
        { seq: 2, action: 'tool_result', tool: 'python_exec', result: 'ok' },
      ],
    };
    const { rerender } = render(<AgentThink msg={running} streaming />);
    expect(screen.getAllByTestId('running-tool-pulse')).toHaveLength(1);
    rerender(<AgentThink msg={done} streaming />);
    expect(screen.queryByTestId('running-tool-pulse')).not.toBeInTheDocument();
  });
});
