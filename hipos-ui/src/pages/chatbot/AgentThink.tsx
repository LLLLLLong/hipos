/**
 * Agent 模式思考展示：@ant-design/x Think 外壳 + 推理文本 + ReAct 工具轨迹。
 * 独立文件（仍为 chatbot 页专用，未抽公共组件）是为了绕开 index.tsx 的重型引入链做 vitest 单测。
 *
 * 视觉设计：
 * - 折叠头状态：流式在途等待（真流式且尚无任何可见产出：思考文本/正文/工具步——任何模型/
 *   任何模式都有，见 index preThinking）→ prefillLabel（reasoner「正在思考…」/纯文本
 *   「正在处理…」，由 index 措辞分流传入）+ 思考骨架容器（Timeline 思考节点先「就位」：
 *   圆点 + 跳动计时 + 占位条，思考文字一到原位替换，见下方骨架注释）；流式有推理文字逐字生成
 *   →「正在思考…」；流式无文字但在跑工具（末步 tool_call）→「正在执行工具 X…」+ 步骤活动
 *   脉冲；无文字仅静态步骤 → 如实反映「工具已执行，继续处理…」；完成 →「思考过程」渐变圆点
 * - Timeline 化内容列：思考文本 / 每条工具步 / 产物各自是左侧语义色圆点节点，一条竖向连接线
 *   贯穿整列（无日期/时间列，耗时由思考节点顶部 thinkSecondsLabel 独立展示）。取代 antd-x
 *   Think content 自带整块左竖边框 + 思考文本旧强调竖条造成的「两条垂直线」；单节点不画悬空线
 * - 工具步骤卡片化：工具名 Tag（语义色）+ 参数摘要/结果预览，产物内联缩略图
 * - 多产物聚合：尾部 ≥2 个 artifact 步合并为缩略网格卡（逐 tile 独立大图预览 + 文件名行），单产物仍逐行整图
 * - 思考文本不做内部定时：逐字节奏由页面串行打字引擎统一驱动（thinkText 喂已截断的
 *   展示串），避免思考与正文两个独立定时器并行、也无「流结束跳全文」问题
 * - 阅读顺序：思考文字仍在逐字时隐藏产物大图（thinkPending），待思考播完再「揭晓」产物，
 *   避免结果图抢先于推理过程出现
 */

import { DownloadOutlined } from '@ant-design/icons';
import { Think } from '@ant-design/x';
import XMarkdown from '@ant-design/x-markdown';
import { Image, Tag } from 'antd';
import type { CSSProperties, ReactNode } from 'react';
import type { AgentStep, ParsedMessage } from './data';

type AgentMessage = Extract<ParsedMessage, { role: 'assistant' }>;

// XMarkdown 渲染开关：MD_TYPING = 思考仍在逐字（页面引擎按拍截断喂入，XMarkdown 对相邻
// 渲染间新增文本做柔和淡入，节奏仍由引擎控制）；MD_IDLE = 播完/历史静止渲染，不叠加动画。
const MD_IDLE = { hasNextChunk: false, enableAnimation: false } as const;
const MD_TYPING = { hasNextChunk: true, enableAnimation: true } as const;

/** 流式无推理文字时的折叠头标题：按最近工具步骤如实描述推进状态（不误导成有思考文字在生成）。 */
function runningTitle(steps: AgentStep[]): string {
  const last = steps[steps.length - 1];
  if (last?.action === 'tool_call') {
    return `正在执行工具 ${last.tool}…`;
  }
  if (steps.length) {
    return '工具已执行，继续处理…';
  }
  return '正在处理…';
}

/** 参数/结果预览：对象转 JSON 文本，超长截断。 */
function preview(value: unknown, maxLen: number): string {
  const raw = typeof value === 'string' ? value : JSON.stringify(value ?? '');
  return raw.length > maxLen ? `${raw.slice(0, maxLen)}…` : raw;
}

/** 类型收窄：filter 后产物步的 artifact 文件名保证为 string（grid tile 的 alt/caption 直接用）。 */
function hasArtifact(s: AgentStep): s is AgentStep & { artifact: string } {
  return Boolean(s.artifact);
}

/** 动作图标：tool_call 终端 / tool_result 对勾 / 产物图片，语义色区分。 */
function StepIcon({ action }: { action: AgentStep['action'] }) {
  const color = action === 'tool_call' ? 'var(--db-primary)' : '#22a06b';
  const stroke = {
    fill: 'none',
    stroke: color,
    strokeWidth: 2,
    strokeLinecap: 'round',
    strokeLinejoin: 'round',
  } as const;
  const w = 14;
  const h = 14;
  if (action === 'tool_call') {
    return (
      <svg width={w} height={h} viewBox="0 0 24 24" {...stroke}>
        <polyline points="4 17 10 11 4 5" />
        <line x1="12" y1="19" x2="20" y2="19" />
      </svg>
    );
  }
  return (
    <svg width={w} height={h} viewBox="0 0 24 24" {...stroke}>
      <polyline points="20 6 9 17 4 12" />
    </svg>
  );
}

const STEP_CARD: CSSProperties = {
  display: 'flex',
  flexDirection: 'column',
  gap: 6,
  padding: '9px 12px',
  borderRadius: 12,
  background: 'color-mix(in srgb, var(--db-muted) 50%, transparent)',
  border: '1px solid var(--db-border)',
  boxShadow: '0 1px 3px rgba(20,103,227,.04)',
};

// 工具步骤轻量入场动画：仅实时新增的步骤在 mount 时播放一次（key=seq 天然隔离），
// 历史静态载入不重放（index 侧按 live 标记门控 animateSteps）。opacity + 轻微上移。
const STEP_ENTER_ANIMATION = 'stepEnter 150ms ease-out';
const STEP_ENTER_KEYFRAMES = `@keyframes stepEnter {
  from { opacity: 0; transform: translateY(6px); }
  to { opacity: 1; transform: none; }
}`;

// 在途等待（首 token 静默，index 门控 preThinking 后通用）的思考骨架容器：模型尚未吐任何
// 字节（R1 prefill 常达 5-20s、V3 慢首 token、agent 计划前段），无从展示真实内容——先画出
// Timeline 思考节点的「容器」：圆点 + 跳动计时 + 两行呼吸占位条。思考文字一到达（timelineNodes
// 非空）即切主 Timeline，占位条被真实文字原位替换，思考块从「就位的容器」变「填入的内容」；
// 静默期不读成死等，也不伪造多条阶段进展（一个字节未到，无真实进展可切）。占位条呼吸用
// opacity 脉动（不触发 layout），prefers-reduced-motion 用户降级静态半透明（media query 随
// keyframes 经 <style> 注入）。
const SKELETON_LINE_CLASS = 'thinkSkeletonLine';
const SKELETON_LINE_BG = 'color-mix(in srgb, var(--db-muted) 55%, transparent)';
const SKELETON_LINE_ANIMATION =
  'thinkSkeletonBreathe 1.4s ease-in-out infinite';
const SKELETON_LINE_KEYFRAMES = `@keyframes thinkSkeletonBreathe {
  0%, 100% { opacity: 0.3; }
  50% { opacity: 0.85; }
}
@media (prefers-reduced-motion: reduce) {
  .${SKELETON_LINE_CLASS} { animation: none !important; opacity: 0.45; }
}`;

// 工具执行窗活动脉冲：在跑（末步 tool_call、streaming 真流式）的步骤卡左侧竖条 opacity 呼吸，
// 让 3-30s 无 SSE 的工具执行期（python_exec 等）保持「还活着」的活动感。实现手法对齐上方
// 思考骨架占位条的呼吸写法：1.2s ease-in-out infinite，prefers-reduced-motion 降级静态。脉冲挂在卡片
// 内独立子元素（绝对定位左缘竖条）而非卡片根——根已有 stepEnter 一次性入场 animation，同元素
// 再挂 infinite 会互相覆盖（animation 简写互斥）。
const RUNNING_TOOL_CLASS = 'runningToolPulse';
const RUNNING_TOOL_ANIMATION = 'runningToolBreathe 1.2s ease-in-out infinite';
const RUNNING_TOOL_KEYFRAMES = `@keyframes runningToolBreathe {
  0%, 100% { opacity: 0.15; }
  50% { opacity: 0.9; }
}
@media (prefers-reduced-motion: reduce) {
  .${RUNNING_TOOL_CLASS} { animation: none !important; opacity: 0.5; }
}`;

// —— 思考内容 Timeline 视觉（替代 antd-x Think content 自带左竖边框 + 思考文本旧强调竖条
// 造成的「两条垂直线」）：思考文本 / 每条工具步 / 产物各自是左侧圆点节点，一条竖向连接线
// 贯穿整列（无日期/时间列；耗时「思考 Xs」仍由 thinkSecondsLabel 独立展示于思考节点上）。
const TL_DOT = 12;
const TL_LINE = 2;
const TL_LINE_COLOR = 'color-mix(in srgb, var(--db-border) 85%, transparent)';

type TimelineTone = 'think' | 'call' | 'result' | 'product';

/** 时间线节点圆点：实心语义色，盖在连接线上成节点标记（antd Timeline 式，无图标/日期）。 */
function TimelineDot({ tone }: { tone: TimelineTone }) {
  const background =
    tone === 'think'
      ? 'linear-gradient(135deg, var(--db-primary), var(--db-chart4))'
      : tone === 'call'
        ? 'var(--db-primary)'
        : tone === 'product'
          ? '#8b5cf6'
          : '#22a06b';
  return (
    <span
      aria-hidden
      style={{
        marginTop: 5,
        width: TL_DOT,
        height: TL_DOT,
        borderRadius: '50%',
        flexShrink: 0,
        background,
        boxShadow:
          '0 0 5px color-mix(in srgb, var(--db-primary) 22%, transparent)',
      }}
    />
  );
}

// Image preview 悬停遮罩文案，单图大图与多图网格 tile 共用
const ARTIFACT_MASK = '点击查看大图';

// 多图缩略网格 tile 尺寸：小缩略图，flex wrap 间距 8px，圆角/边框对齐 STEP_CARD 语言
const TILE_W = 128;
const TILE_H = 88;

/** 产物步（grid 输入）：artifact 文件名必在；url 可能缺失（测试/用户场景，降级为文件名可读但不可点）。 */
type ArtifactStep = AgentStep & { artifact: string };

/** 下载产物图片：fetch → blob → a[download]，对齐 antd 官方预览工具栏下载示例（跨源同样适用）。 */
function downloadArtifact(url: string): void {
  fetch(url)
    .then((response) => response.blob())
    .then((blob) => {
      const blobUrl = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = blobUrl;
      link.download = url.split('/').pop() || 'artifact';
      document.body.appendChild(link);
      link.click();
      URL.revokeObjectURL(blobUrl);
      link.remove();
    });
}

/** Image preview 工具栏：前置下载按钮，保留 antd 默认缩放/旋转（originalNode）。单图与网格 tile 共用。 */
function artifactToolbar(
  originalNode: ReactNode,
  info: { image: { url: string } },
): ReactNode[] {
  return [
    <DownloadOutlined
      key="download"
      title="下载图片"
      onClick={() => downloadArtifact(info.image.url)}
    />,
    originalNode,
  ];
}

/** 单步工具轨迹条目：工具名 Tag + 参数摘要/结果预览/产物缩略，视觉层级清晰。
 * animate 为实时新增步骤的入场动画开关（mount 播一次，不重放已存在步骤）。
 * active 为「该步正在执行」脉冲标记（仅末步 tool_call 且真流式时由 AgentThink 传入）：
 * 卡片根保留 stepEnter 入场动画，脉冲挂独立子元素避免 animation 属性冲突。 */
function StepRow({
  step,
  animate,
  active = false,
}: {
  step: AgentStep;
  animate?: boolean;
  active?: boolean;
}) {
  // 新增步骤轻量入场：opacity + 轻微上移，120-160ms ease-out 对齐「逐条步进」观感。
  // active 时卡片根转 relative，供左缘绝对定位的呼吸竖条占位（不进动画简写，互不干扰）
  const rootStyle: CSSProperties = {
    ...STEP_CARD,
    ...(animate ? { animation: STEP_ENTER_ANIMATION } : {}),
    ...(active ? { position: 'relative' } : {}),
  };
  if (step.artifact) {
    return (
      <div style={rootStyle}>
        {step.url ? (
          <Image
            src={step.url}
            alt={step.artifact}
            width={300}
            styles={{
              image: {
                borderRadius: 8,
                objectFit: 'cover',
                maxHeight: 200,
                border: '1px solid var(--db-border)',
              },
            }}
            preview={{
              mask: ARTIFACT_MASK,
              // 预览工具栏：下载按钮 + 默认缩放/旋转（originalNode），与多图 tile 共用 artifactToolbar
              actionsRender: artifactToolbar,
            }}
          />
        ) : null}
        <span
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: 6,
            fontSize: 12,
            color: 'var(--db-muted-fg)',
          }}
        >
          <Tag color="purple" style={{ marginRight: 0 }}>
            产物
          </Tag>
          {step.artifact}
        </span>
      </div>
    );
  }
  const isCall = step.action === 'tool_call';
  const body = isCall
    ? preview(step.args ?? {}, 140)
    : preview(step.result ?? '', 200);
  return (
    <div style={rootStyle}>
      {/* 在跑 tool_call 的活动脉冲：左缘呼吸竖条（独立子元素，不碰卡片根的入场 animation）。
          tool_result 到达 → lastStep 变化 → AgentThink 不再传 active → 自然熄灭 */}
      {active ? (
        <span
          data-testid="running-tool-pulse"
          className={RUNNING_TOOL_CLASS}
          style={{
            position: 'absolute',
            left: 0,
            top: 9,
            bottom: 9,
            width: 3,
            borderRadius: 2,
            background:
              'color-mix(in srgb, var(--db-primary) 60%, transparent)',
            animation: RUNNING_TOOL_ANIMATION,
          }}
        />
      ) : null}
      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
        <StepIcon action={step.action} />
        <Tag color={isCall ? 'geekblue' : 'green'} style={{ marginRight: 0 }}>
          {isCall ? `调用工具：${step.tool}` : `工具结果（${step.tool}）`}
        </Tag>
      </span>
      {body ? (
        <div
          style={{
            fontSize: 12,
            color: 'var(--db-muted-fg)',
            lineHeight: 1.6,
            wordBreak: 'break-all',
            fontFamily: 'ui-monospace, SFMono-Regular, monospace',
          }}
        >
          {body}
        </div>
      ) : null}
    </div>
  );
}

/** 产物多图网格卡：尾部 ≥2 个连续 artifact 步聚合为缩略图块，替代逐行 300px 整图堆叠。
 * 每 tile 独立 Image preview（不并入 PreviewGroup），保证与单图一致的「下载」按钮语义。 */
function ArtifactGrid({ steps }: { steps: ArtifactStep[] }) {
  return (
    <div style={STEP_CARD}>
      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
        <StepIcon action="tool_result" />
        <Tag color="purple" style={{ marginRight: 0 }}>
          产物
        </Tag>
        <span style={{ fontSize: 12, color: 'var(--db-muted-fg)' }}>
          共 {steps.length} 张
        </span>
      </span>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
        {steps.map((s) => (
          <div key={s.seq} style={{ width: TILE_W }}>
            {s.url ? (
              <Image
                src={s.url}
                alt={s.artifact}
                width={TILE_W}
                height={TILE_H}
                styles={{
                  image: {
                    borderRadius: 8,
                    objectFit: 'cover',
                    border: '1px solid var(--db-border)',
                  },
                }}
                preview={{
                  mask: ARTIFACT_MASK,
                  actionsRender: artifactToolbar,
                }}
              />
            ) : (
              // 缺 url 的产物步：图不可点但文件名仍可读——渲染占位块，保持 tile 数与产物步一一对应
              <div
                style={{
                  width: TILE_W,
                  height: TILE_H,
                  borderRadius: 8,
                  border: '1px dashed var(--db-border)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  fontSize: 12,
                  color: 'var(--db-muted-fg)',
                }}
              >
                无预览图
              </div>
            )}
            <div
              title={s.artifact}
              style={{
                marginTop: 4,
                fontSize: 12,
                color: 'var(--db-muted-fg)',
                whiteSpace: 'nowrap',
                overflow: 'hidden',
                textOverflow: 'ellipsis',
              }}
            >
              {s.artifact}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

/** Agent 模式思考折叠块：标题如实反映当前产出，结束后「思考过程」。
 * thinkText：页面引擎按逐字节拍喂入的思考展示串（截断），缺省直接渲染 msg.thinkContent
 * 全文（历史消息静止还原场景）。
 * thinkSecondsLabel：思考耗时标签（如「思考 3s」），由 index 侧格式化后传入
 * （实时钟 / 历史 DB 值），组件不含计时逻辑。
 * preThinking：通用在途等待（真流式且尚无任何可见产出——思考文本/正文/工具步，任何模型/模式
 * 都有，门控见 index）。标题用 prefillLabel + 呼吸光条 + 跳动计时，静默期不读成死等。仅真流式传入。
 * prefillLabel：等待期标题词（reasoner「正在思考…」/纯文本「正在处理…」，由 index 措辞分流
 * 后传入；缺省「正在思考…」保持 reasoner 语义）——组件不做模型名猜测，只收展示词。
 * animateSteps：工具步骤入场动画开关，仅本会话实时流式的消息开启（历史静态载入不重放）。 */
export function AgentThink({
  msg,
  streaming,
  thinkText,
  thinkSecondsLabel,
  preThinking = false,
  prefillLabel = '正在思考…',
  animateSteps = false,
}: {
  msg: AgentMessage;
  streaming: boolean;
  thinkText?: string;
  thinkSecondsLabel?: string | null;
  preThinking?: boolean;
  prefillLabel?: string;
  animateSteps?: boolean;
}) {
  const steps = msg.steps || [];
  const thinkFull = msg.thinkContent || '';
  const thinkTextShown = thinkText ?? thinkFull;
  // 思考文字仍在逐字（thinkText 短于全文）时，产物不抢跑：它是思考播完后的「揭晓」，
  // 提前出现会打断「先思考、后结果」的阅读顺序；播完即解除（无逐字/历史消息自然为 false）
  const thinkPending =
    thinkFull.length > 0 &&
    thinkText !== undefined &&
    thinkTextShown.length < thinkFull.length;
  const artifactSteps = steps.filter(hasArtifact);
  const multiArtifact = artifactSteps.length > 1;
  // 单产物 → 保留 StepRow 整图卡片（外观字节级不变）；多产物（尾部连续 artifact 步）→ 整体移出
  // 逐行渲染、在列表尾部聚合为缩略网格，避免 N 张 300px 整图纵向堆叠。thinkPending 期间单/多产物
  // 一律不渲染（网格由 gridArtifacts 空集天然保证，与既有揭晓节奏一致）
  const gridArtifacts = !thinkPending && multiArtifact ? artifactSteps : [];
  const rowSteps =
    thinkPending || multiArtifact ? steps.filter((s) => !s.artifact) : steps;
  // 在跑工具 = 真流式且末步是 tool_call（执行前派发 → 该窗即真工具执行期；tool_result 到达后
  // lastStep 变化自然熄灭）。历史（streaming=false）/静止步骤永不脉冲。
  const lastStep = steps[steps.length - 1];
  const runningTool =
    streaming && !!lastStep && lastStep.action === 'tool_call';
  // streaming 折叠头标题：有推理文字（全文存在，含正在逐字）→「正在思考…」；在途等待无文字
  // （preThinking）→ prefillLabel（reasoner/纯文本措辞由 index 传好）；无文字有工具轨迹 →
  // 如实反映推进（在跑末步 tool_call 即 runningTitle「正在执行工具 X…」，与脉冲并行）
  const title = streaming
    ? msg.thinkContent
      ? '正在思考…'
      : preThinking
        ? prefillLabel
        : runningTitle(steps)
    : '思考过程';
  // Timeline 节点序列：思考文本（含耗时标签）→ 逐条工具步 → 产物网格。思考文本仍在逐字
  // 时产物网格不参与（thinkPending 门控），与既有「先思考、后揭晓产物」节奏一致。
  const timelineNodes: {
    key: string;
    tone: TimelineTone;
    content: ReactNode;
  }[] = [];
  if (thinkTextShown) {
    timelineNodes.push({
      key: 'think',
      tone: 'think',
      content: (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
          {thinkSecondsLabel ? (
            <span style={{ fontSize: 12, color: 'var(--db-muted-fg)' }}>
              {thinkSecondsLabel}
            </span>
          ) : null}
          <XMarkdown
            streaming={thinkPending ? MD_TYPING : MD_IDLE}
            style={{
              minWidth: 0,
              fontSize: 12.5,
              lineHeight: 1.7,
              color: 'var(--db-muted-fg)',
            }}
          >
            {thinkTextShown}
          </XMarkdown>
        </div>
      ),
    });
  }
  for (const s of rowSteps) {
    timelineNodes.push({
      key: String(s.seq),
      tone: s.action === 'tool_call' ? 'call' : 'result',
      content: (
        <StepRow
          step={s}
          animate={animateSteps}
          active={runningTool && s === lastStep}
        />
      ),
    });
  }
  if (gridArtifacts.length > 0) {
    timelineNodes.push({
      key: 'grid',
      tone: 'product',
      content: <ArtifactGrid steps={gridArtifacts} />,
    });
  }
  return (
    <Think
      title={
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 7 }}>
          {/* 完成态渐变圆点区分状态；流式态由 Think loading 加载图标标识，标题只留文字 */}
          {!streaming && (
            <span
              style={{
                width: 8,
                height: 8,
                borderRadius: '50%',
                background:
                  'linear-gradient(135deg, var(--db-primary), var(--db-chart4))',
                boxShadow:
                  '0 0 6px color-mix(in srgb, var(--db-primary) 50%, transparent)',
              }}
            />
          )}
          <span
            style={{ fontSize: 12.5, fontWeight: 500, color: 'var(--db-fg)' }}
          >
            {title}
          </span>
        </span>
      }
      loading={streaming}
      styles={{
        root: { marginBottom: 4 },
        // 移除 antd-x Think content 自带的整块左竖边框（时间线连接线取代，避免双竖线）；
        // paddingInlineStart 清 0 让时间线从内容区左缘起画
        content: { borderInlineStart: 'none', paddingInlineStart: 0 },
      }}
    >
      {timelineNodes.length > 0 ? (
        <div
          style={{
            position: 'relative',
            marginTop: 8,
            display: 'flex',
            flexDirection: 'column',
            gap: 8,
          }}
        >
          {animateSteps ? <style>{STEP_ENTER_KEYFRAMES}</style> : null}
          {runningTool ? <style>{RUNNING_TOOL_KEYFRAMES}</style> : null}
          {/* Timeline 连接线：圆点列居左、线走圆点圆心纵贯整列。仅 ≥2 节点时画线
              （单节点如纯思考文本不画悬空垂线）；不显示日期/时间列（耗时由思考节点
              顶部 thinkSecondsLabel 独立展示） */}
          {timelineNodes.length > 1 ? (
            <span
              aria-hidden
              style={{
                position: 'absolute',
                left: TL_DOT / 2 - TL_LINE / 2,
                top: 0,
                bottom: 0,
                width: TL_LINE,
                borderRadius: TL_LINE / 2,
                background: TL_LINE_COLOR,
              }}
            />
          ) : null}
          {timelineNodes.map((node) => (
            <div key={node.key} style={{ display: 'flex', gap: 10 }}>
              <TimelineDot tone={node.tone} />
              <div style={{ flex: 1, minWidth: 0 }}>{node.content}</div>
            </div>
          ))}
        </div>
      ) : preThinking && thinkSecondsLabel ? (
        // 在途等待骨架容器（无思考文本可揭示）：Timeline 思考节点先「就位」——圆点 + 跳动计时
        // + 两行呼吸占位条（动画及降级见 SKELETON_LINE_*）。思考文字一到达（上方 timelineNodes
        // 非空）即切主 Timeline 渲染，占位条被真实文字原位替换，圆点/计时位置不跳变。
        // 无 thinkSecondsLabel（如 index 未起拍）时不画骨架，标题仍用 prefillLabel
        // （正在思考… / 正在处理…，前缀已由 index 定在标签串里）
        <div
          style={{
            position: 'relative',
            marginTop: 8,
            display: 'flex',
            gap: 10,
          }}
        >
          <TimelineDot tone="think" />
          <div
            style={{
              flex: 1,
              minWidth: 0,
              display: 'flex',
              flexDirection: 'column',
              gap: 5,
            }}
          >
            <span style={{ fontSize: 12, color: 'var(--db-muted-fg)' }}>
              {thinkSecondsLabel}
            </span>
            <span
              data-testid="think-skeleton-line"
              className={SKELETON_LINE_CLASS}
              style={{
                width: '78%',
                height: 12,
                borderRadius: 6,
                background: SKELETON_LINE_BG,
                animation: SKELETON_LINE_ANIMATION,
              }}
            />
            <span
              data-testid="think-skeleton-line"
              className={SKELETON_LINE_CLASS}
              style={{
                width: '46%',
                height: 12,
                borderRadius: 6,
                background: SKELETON_LINE_BG,
                animation: SKELETON_LINE_ANIMATION,
              }}
            />
            <style>{SKELETON_LINE_KEYFRAMES}</style>
          </div>
        </div>
      ) : null}
    </Think>
  );
}
