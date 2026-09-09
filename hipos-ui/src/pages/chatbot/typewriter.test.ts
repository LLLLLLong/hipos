import { describe, expect, it } from 'vitest';
import type { RevealState, RevealTarget } from './typewriter';
import {
  hasPendingReveal,
  isRevealDone,
  revealTarget,
  stepReveals,
  THINK_MAX_STEP,
  thinkSecondsLabel,
  thinkSecondsLiveLabel,
} from './typewriter';

/** 循环推进直到无待追平（模拟真实逐拍），断言有界结束。 */
function runUntil(
  states: Record<string, RevealState>,
  targets: Record<string, RevealTarget>,
): void {
  let still = true;
  let guard = 0;
  while (still && guard < 10000) {
    still = stepReveals(states, targets);
    guard += 1;
  }
  expect(guard).toBeLessThan(10000);
}

describe('typewriter 揭示引擎（思考按拍限速、正文门控思考追平后到即显）', () => {
  it('两段都为空：无待追平，播完即 true', () => {
    const t = { a: revealTarget(0, 0) };
    expect(hasPendingReveal({}, t)).toBe(false);
    expect(isRevealDone(undefined, t.a)).toBe(true);
  });

  it('有正文目标：进度缺失视为未追平，落后即有待追平', () => {
    const t = { a: revealTarget(0, 120) };
    expect(isRevealDone(undefined, t.a)).toBe(false);
    expect(hasPendingReveal({}, t)).toBe(true);
    expect(isRevealDone({ think: 0, body: 120 }, t.a)).toBe(true);
  });

  it('无思考：一个节拍把正文一次追平到目标（正文不按字数分拍限速）', () => {
    const states: Record<string, RevealState> = {};
    const t = { a: revealTarget(0, 4000) };
    const last = stepReveals(states, t);
    expect(states.a.body).toBe(4000); // 整段（含长文本）当拍全显
    expect(states.a.think).toBe(0);
    expect(last).toBe(false);
  });

  it('正文门控：思考未追平正文冻结不抢先；思考追平后正文当拍到齐（仍不限速）', () => {
    const states: Record<string, RevealState> = {};
    const t = { a: revealTarget(4000, 3000) };
    const first = stepReveals(states, t);
    // 思考首拍只前进上限；正文因思考未追平而冻结在 0（不整段抢先出现在未播完的思考上）
    expect(states.a.think).toBe(THINK_MAX_STEP);
    expect(states.a.body).toBe(0);
    expect(first).toBe(true);
    // 突发长思考需多拍才显完；正文全程冻结直到思考追平，才当拍到齐
    let still = first;
    let guard = 0;
    while (still && guard < 10000) {
      if (states.a.think < 4000) expect(states.a.body).toBe(0);
      still = stepReveals(states, t);
      guard += 1;
    }
    expect(guard).toBeLessThan(10000);
    expect(states.a.think).toBe(4000);
    expect(states.a.body).toBe(3000);
    expect(still).toBe(false);
  });

  it('思考已追平：正文解锁当拍到齐（长思考播完、正文不抢跑）', () => {
    const states: Record<string, RevealState> = { a: { think: 4000, body: 0 } };
    const t = { a: revealTarget(4000, 800) };
    const last = stepReveals(states, t);
    expect(states.a.body).toBe(800);
    expect(last).toBe(false);
  });

  it('思考每拍增量 ≤ THINK_MAX_STEP 且不过冲目标（末拍精确落在目标）', () => {
    const states: Record<string, RevealState> = {};
    const targetThink = THINK_MAX_STEP * 2 + 3; // 非上限整倍 → 末拍不足一格
    const t = { a: revealTarget(targetThink, 0) };
    const increments: number[] = [];
    let prev = 0;
    let still = true;
    let guard = 0;
    while (still && guard < 100) {
      still = stepReveals(states, t);
      increments.push(states.a.think - prev);
      prev = states.a.think;
      guard += 1;
    }
    expect(states.a.think).toBe(targetThink); // 不过冲
    for (const inc of increments) {
      expect(inc).toBeGreaterThan(0);
      expect(inc).toBeLessThanOrEqual(THINK_MAX_STEP);
    }
  });

  it('live 追加（目标增长）：正文到即显持续追平，思考逐拍续推不残留旧进度', () => {
    const states: Record<string, RevealState> = {};
    const t1 = { a: revealTarget(500, 100) };
    runUntil(states, t1);
    expect(states.a.think).toBe(500);
    expect(states.a.body).toBe(100);
    // 思考/正文继续到达 → 目标变长（agent 多轮自我叙述追加思考、正文续写）
    const t2 = { a: revealTarget(900, 600) };
    runUntil(states, t2);
    expect(states.a.think).toBe(900);
    expect(states.a.body).toBe(600);
  });

  it('多条消息独立推进：已追平的不再推进，待追平正文当拍对齐', () => {
    const states: Record<string, RevealState> = {
      done: { think: 0, body: 800 },
    };
    const t = {
      done: revealTarget(0, 800),
      todo: revealTarget(0, 300),
    };
    const last = stepReveals(states, t);
    expect(states.done).toEqual({ think: 0, body: 800 });
    expect(states.todo.body).toBe(300);
    expect(last).toBe(false); // 两条都对齐目标
  });
});

describe('思考耗时标签格式化', () => {
  it('定格/历史取整：floor 对齐 CC「思考 0s」起步', () => {
    expect(thinkSecondsLabel(3.7)).toBe('思考 3s');
    expect(thinkSecondsLabel(0.9)).toBe('思考 0s');
    expect(thinkSecondsLabel(0)).toBe('思考 0s');
  });

  it('运行中 1 位小数跳动', () => {
    expect(thinkSecondsLiveLabel(2.43)).toBe('思考 2.4s');
    expect(thinkSecondsLiveLabel(0.05)).toBe('思考 0.1s');
  });

  it('支持自定义前缀：纯文本模型 prefill 用「已等待」不冒充思考', () => {
    expect(thinkSecondsLabel(1.2, '已等待')).toBe('已等待 1s');
    expect(thinkSecondsLiveLabel(1.23, '已等待')).toBe('已等待 1.2s');
  });

  it('显式传「思考」前缀与缺省一致（reasoner/think 已出现场景）', () => {
    expect(thinkSecondsLabel(2.6, '思考')).toBe('思考 2s');
    expect(thinkSecondsLiveLabel(2.6, '思考')).toBe('思考 2.6s');
  });
});
