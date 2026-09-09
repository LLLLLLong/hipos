/**
 * AI 消息本地揭示引擎（纯函数，无 React 依赖，便于 vitest 单测）。
 *
 * 为什么存在：正文打字动画原本只由 SSE 到达节拍被动驱动——XMarkdown 只对相邻两次
 * 渲染间新增的文本做淡入，全文一旦单次到齐（语义缓存回放 / agent 整段 / 快速突发）
 * 就没有中间态可逐字。这里把「逐字」改成由本地节拍推进：无论文本以多快、多整的形式
 * 到达，都从当前进度追平到全文目标。
 *
 * 揭示节奏（对齐 CC 面板逐段观感）：正文(body)是最终答案，保持「到即显」不受本地
 * 限速（按 SSE 到达节拍渲染，正文生成多快显多快，不拖慢回答）；思考(think)是推理
 * 过程，每拍只前进 THINK_MAX_STEP 字（≈400-500 字/秒天花板）——模型自然流的思考
 * 到达（低于上限）不受影响，但整段突发到齐（工具步思考 trace / 快速 burst）时按
 * 打字节奏逐拍展开成逐句逐段观感，不整段蹦出。
 *
 * 展示顺序：SSE <think>…</think> 前缀契约只保证正文文本在思考「到达」之后才被 parser
 * 切出，「到达顺序」≠「展示顺序」——reasoner 正文常在闭合标签后的结尾整段突发到齐，
 * 若思考揭示还在逐拍追平就放行正文，会出现「思考未播完、正文已整段抢先」的倒置观感。
 * 故正文展示进一步门控于「思考揭示追平之后」（chronological 回放）；思考一追平正文即
 * 到即显不限速。无思考的消息 think 目标为 0 恒视为已追平，正文仍随 SSE 到达即时渲染、
 * 行为不变。
 */

export const TYPE_INTERVAL_MS = 16;

/** 每拍（16ms）思考最多推进的字符数：≈400-500 字/秒天花板。 */
export const THINK_MAX_STEP = 7;

export interface RevealState {
  /** 思考文本已显示的字符数 */
  think: number;
  /** 正文已显示的字符数 */
  body: number;
}

export interface RevealTarget {
  think: number;
  body: number;
}

/** 由消息两段全文本长度构造揭示目标。 */
export function revealTarget(thinkLen: number, bodyLen: number): RevealTarget {
  return { think: thinkLen, body: bodyLen };
}

/** 一段是否已显示完整：目标 0（无该段）视作已显示完整。 */
function done(pos: number | undefined, target: number): boolean {
  return target === 0 || (pos ?? 0) >= target;
}

/** 整条消息是否已显示完整（思考完整 且 正文完整）。 */
export function isRevealDone(
  s: RevealState | undefined,
  t: RevealTarget,
): boolean {
  return done(s?.think, t.think) && done(s?.body, t.body);
}

/** 思考是否已完整显示（供正文/标题状态判断）。 */
export function isThinkDone(
  s: RevealState | undefined,
  t: RevealTarget,
): boolean {
  return done(s?.think, t.think);
}

/** 是否存在仍待追平的消息。 */
export function hasPendingReveal(
  states: Record<string, RevealState>,
  targets: Record<string, RevealTarget>,
): boolean {
  return Object.entries(targets).some(
    ([id, t]) => !isRevealDone(states[id], t),
  );
}

/**
 * 推进一个节拍：思考每拍前进 ≤ THINK_MAX_STEP 字（突发整段也逐拍展开，见文件头注释）；
 * 正文门控于「思考揭示追平之后」（chronological 回放，防「思考未完、正文抢先整段出现」），
 * 思考一追平正文即当拍到齐目标（到即显不限速）；无思考的消息 think 目标 0 恒视为已追平 →
 * 正文随到达即时渲染。
 * 返回推进后是否还有消息未追平（目标在节拍间隙继续增长时仍需续拍）。
 */
export function stepReveals(
  states: Record<string, RevealState>,
  targets: Record<string, RevealTarget>,
): boolean {
  let stillPending = false;
  for (const [id, t] of Object.entries(targets)) {
    if (isRevealDone(states[id], t)) continue;
    // 首次推进该消息：补初始进度记录（避免 ??= 赋值表达式被 lint 判混淆）
    const s = states[id] ?? { think: 0, body: 0 };
    // 思考按每拍上限推进（自然流不减速、突发整段按打字节奏展开）；思考未追平则正文冻结在
    // 现进度——reasoner 正文结尾突发到齐，此刻放行会整段抢先仍逐拍的思考；思考追平当拍
    // 正文直接到齐（到即显不限速，回答不拖慢）。
    if (!isThinkDone(s, t)) {
      s.think = Math.min(t.think, s.think + THINK_MAX_STEP);
    } else {
      s.body = t.body;
    }
    states[id] = s;
    if (!isRevealDone(states[id], t)) stillPending = true;
  }
  return stillPending;
}

/** 思考耗时标签（定格/历史）：取整秒，floor 对齐 CC「思考 0s」起步。
 * prefix 为前置词（默认「思考」）：等待态措辞与模型名解耦后由调用侧按需传入
 * （如纯文本模型 prefill 期传「已等待」）；无 think 文本的完成消息用缺省即可。 */
export function thinkSecondsLabel(seconds: number, prefix = '思考'): string {
  return `${prefix} ${Math.floor(seconds)}s`;
}

/** 思考耗时标签（运行中）：1 位小数随帧跳动（now 由 typeTick 触发的重渲染刷新）。 */
export function thinkSecondsLiveLabel(
  seconds: number,
  prefix = '思考',
): string {
  return `${prefix} ${seconds.toFixed(1)}s`;
}
