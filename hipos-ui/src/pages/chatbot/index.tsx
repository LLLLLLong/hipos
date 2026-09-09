/**
 * 主聊天页 —— AI 对话核心：SSE 流式对话、历史会话、技能 @提及、附件与知识库上下文注入。
 * 路由: /chat 与 /chat/:conversationId
 */

import { MenuFoldOutlined, MenuUnfoldOutlined } from '@ant-design/icons';
import { Bubble, Sender } from '@ant-design/x';
import type {
  BubbleItemType,
  BubbleListProps,
} from '@ant-design/x/es/bubble/interface';
import XMarkdown from '@ant-design/x-markdown';
import { useXChat } from '@ant-design/x-sdk';
import type { MenuProps, ThemeConfig } from 'antd';
import {
  ConfigProvider,
  Dropdown,
  Form,
  Input,
  Modal,
  Select,
  theme,
} from 'antd';
import { createStyles } from 'antd-style';
import React, {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import { SvgIcon } from '@/components';
import ModalShell from '@/components/ModalShell';
import UserMenu from '@/components/PageShell/UserMenu';
import Sidebar from '@/components/Sidebar';
import { useAppMessage } from '@/infra/useAppMessage';
import { PAGEC } from '@/styles/form-tokens';
import { triggerDownload } from '@/utils/format';
import type { ModelItem } from '../models/service';
import { fetchModels } from '../models/service';
import type { SkillItem } from '../skills/service';
import { fetchSkills } from '../skills/service';
import { AgentThink } from './AgentThink';
import type { AgentStep, ConversationItem, ParsedMessage } from './data';
import type { ChatBudget } from './service';
import {
  createConv as apiCreateConv,
  createChatProvider,
  deleteConv,
  fetchConvs,
  fetchMessages,
  updateConv,
} from './service';
import type { RevealState, RevealTarget } from './typewriter';
import {
  hasPendingReveal,
  revealTarget,
  stepReveals,
  TYPE_INTERVAL_MS,
  thinkSecondsLabel,
  thinkSecondsLiveLabel,
} from './typewriter';

/* ── helpers ───────────────────────────────────────────── */

const C = PAGEC;

/** 会话成本金额格式化（与后端 cost_estimate 同为美元）：≥1 分给 2 位，否则给足 4 位小数。 */
function fmtCost(v: number): string {
  const n = Number(v) || 0;
  return n >= 0.01 ? `$${n.toFixed(2)}` : `$${n.toFixed(4)}`;
}

// ── 模型选择记忆（开箱即思考：V4 两档思考默认开启，v4-flash 为产品默认档）─────
const REASONER_MODEL = 'deepseek-v4-flash'; // V4：思考默认开启（产品默认档）
const MODEL_STORAGE_KEY = 'hipos_chat_model';

/** 桌面侧栏折叠偏好 key：与管理页 PageShell 共用同一 key，折叠状态跨页/刷新一致 */
const SIDEBAR_COLLAPSE_KEY = 'hipos_sidebar_collapsed';

/**
 * 模型下拉弹层主题：原生 <select> 弹层是浏览器白面板（无法吃 antd token 也无法被
 * --db-* 染色，portal 到 body）——换 antd Select 后弹层由 token 驱动。页面深色仅靠
 * root 的 CSS 变量覆盖、无全局暗色算法，故这里用局部 ConfigProvider：浅色跟随全局
 * 主题默认，深色走 darkAlgorithm（否则深色下弹层又变回白底，等于没修）。
 */
const MODEL_SELECT_THEME: ThemeConfig = {
  token: {
    // 34 与发送/停止圆钮 chipRound 同高，视觉大气；弹层 option 行距由 controlHeight
    // 派生（见 Select token.optionPadding），同步增大。
    controlHeight: 34,
    borderRadius: 999, // 触发区圆角胶囊，贴合 chip 语言
    borderRadiusLG: 12, // 弹层面板圆角，与 @技能 选择面板（radius 12）同款
    colorPrimary: '#1467e3',
    fontSize: 13,
  },
  components: {
    Select: {
      optionActiveBg: '#eff1f4', // 悬停高亮，与 chip hover 的 --db-muted 同调
      optionSelectedColor: '#1467e3',
      optionSelectedFontWeight: 600,
      optionFontSize: 13,
    },
  },
};

const MODEL_SELECT_THEME_DARK: ThemeConfig = {
  algorithm: theme.darkAlgorithm,
  token: {
    controlHeight: 34,
    borderRadius: 999,
    borderRadiusLG: 12, // 弹层面板圆角，与 @技能 选择面板（radius 12）同款
    colorPrimary: '#1467e3',
    colorBgBase: '#0e1115', // 弹层面板底色与页面 --db-bg/card 同调
    fontSize: 13,
  },
  components: {
    Select: {
      optionActiveBg: '#161a20', // 与页面 --db-muted 一致
      optionSelectedColor: '#bfdbfe',
      optionSelectedFontWeight: 600,
      optionFontSize: 13,
    },
  },
};

/** 判定模型是否推理档（deepseek-v4 思考默认开 / reasoner / thinking 后缀 / o1 o3 o4）：
 * **仅用于措辞分流**——标题词（正在思考…/正在处理…）与计时前缀（思考/已等待）按模型选词，
 * 绝不参与「是否挂等待面板/是否心跳」的反馈门控（等待反馈对任何模型/模式都成立，
 * 见 preThinking/心跳处）。与后端 chat_service._is_reasoner_model /
 * semantic_cache._is_reasoning_model 同步。 */
function isReasonerModel(model?: string | null): boolean {
  const id = (model ?? '').trim().toLowerCase();
  return (
    id.includes('deepseek-v4') ||
    id.includes('reasoner') ||
    id.includes('thinking') ||
    id.startsWith('o1') ||
    id.startsWith('o3') ||
    id.startsWith('o4')
  );
}

/** 读历史记忆的模型；无记录返回 null（首次按产品默认 = V4，思考开箱可见）。 */
function readChosenModel(): string | null {
  if (typeof window === 'undefined') return null;
  return localStorage.getItem(MODEL_STORAGE_KEY);
}

/** 用户主动选择即记忆（下拉切档均落库，刷新/重开不丢）。 */
function persistChosenModel(model: string): void {
  localStorage.setItem(MODEL_STORAGE_KEY, model);
}

/* ── styles ────────────────────────────────────────────── */
const useStyles = createStyles(({ css }) => ({
  root: css`
    --db-bg:${C.background};--db-fg:${C.foreground};--db-card:${C.card};--db-card-fg:${C['card-foreground']};
    --db-primary:${C.primary};--db-primary-fg:${C['primary-foreground']};
    --db-secondary:${C.secondary};--db-secondary-fg:${C['secondary-foreground']};
    --db-muted:${C.muted};--db-muted-fg:${C['muted-foreground']};
    --db-accent:${C.accent};--db-accent-fg:${C['accent-foreground']};
    --db-border:${C.border};--db-input:${C.input};--db-ring:${C.ring};
    --db-chart1:${C.c1};--db-chart2:${C.c2};--db-chart3:${C.c3};--db-chart4:${C.c4};
    --db-sidebar:${C.sidebar};--db-sidebar-fg:${C['sidebar-foreground']};
    --db-sidebar-primary:${C['sidebar-primary']};--db-sidebar-accent:${C['sidebar-accent']};
    --db-sidebar-border:${C['sidebar-border']};
    --db-radius:1.2rem;--db-font:${'"Segoe UI", system-ui, -apple-system, sans-serif'};
    font-family:var(--db-font);color:var(--db-fg);font-size:13px;line-height:1.4;
  `,

  shell: css`
    display:flex;height:100vh;overflow:hidden;
    @media(max-width:860px){position:relative;}
  `,

  /* main area */
  mainArea: css`
    flex:1;display:flex;flex-direction:column;min-width:0;background:var(--db-bg);
    @media(max-width:860px){width:100%;}
  `,

  /* top bar — 桌面侧栏折叠钮；移动端增加 hamburger（二者媒体查询互斥） */
  topBar: css`
    height:56px;min-height:56px;padding:0 14px;display:flex;align-items:center;gap:10px;
    border-bottom:1px solid var(--db-border);background:var(--db-card);
    @media(min-width:861px){padding:0 24px;}
  `,
  collapser: css`
    display:grid;place-items:center;width:30px;height:30px;flex-shrink:0;
    border:1px solid transparent;border-radius:9px;background:transparent;color:var(--db-muted-fg);
    font-size:15px;cursor:pointer;transition:background .14s,color .14s;
    &:hover{background:color-mix(in srgb,var(--db-muted) 60%,transparent);color:var(--db-fg);}
    @media(max-width:860px){display:none;}
  `,
  hamburger: css`
    display:none;width:22px;height:22px;border:0;background:transparent;color:var(--db-fg);
    cursor:pointer;flex-shrink:0;
    @media(max-width:860px){display:grid;place-items:center;}
  `,
  hamburgerFixed: css`
    position:fixed;top:14px;left:14px;z-index:61;display:none;
    @media(max-width:860px){display:grid;place-items:center;}
  `,
  topBarTitle: css`flex:1;text-align:center;font-size:13px;font-weight:600;`,

  contentArea: css`flex:1;display:flex;overflow:hidden;`,

  /* empty state */
  emptyState: css`
    flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:88px 24px 0;@media(max-width:860px){padding:56px 14px 0;}
  `,
  emptyIcon: css`width:64px;height:64px;opacity:.4;color:var(--db-muted-fg);`,
  emptyTitle: css`font-size:20px;font-weight:600;margin-top:24px;letter-spacing:.2px;`,
  emptyDesc: css`
    font-size:13.5px;color:var(--db-muted-fg);margin-top:10px;max-width:340px;text-align:center;line-height:1.8;
  `,
  emptySpacer: css`flex:1;min-height:40px;`,

  cardGrid: css`
    display:grid;grid-template-columns:repeat(2,1fr);gap:12px;margin-top:28px;max-width:480px;width:100%;
  `,
  suggestCard: css`
    border:1px solid var(--db-border);border-radius:14px;padding:16px;cursor:pointer;
    transition:border-color .16s,background .16s,transform .16s;background:transparent;text-align:left;
    &:hover{
      border-color:color-mix(in srgb,var(--db-primary) 50%,var(--db-border));
      background:color-mix(in srgb,var(--db-accent) 15%,var(--db-card));
      transform:translateY(-1px);
    }
  `,
  cardHeader: css`display:flex;align-items:center;gap:8px;margin-bottom:8px;`,
  cardIconWrap: css`
    width:36px;height:36px;border-radius:50%;display:grid;place-items:center;flex-shrink:0;
    background:linear-gradient(135deg,#1467e3,#557fff);color:#fff;
  `,
  cardTitle: css`font-size:13px;font-weight:500;`,
  cardDesc: css`font-size:12px;color:var(--db-muted-fg);line-height:1.5;`,

  /* conversation panel 260px */
  convPanel: css`
    width:260px;min-width:260px;border-right:1px solid var(--db-border);
    display:flex;flex-direction:column;overflow:hidden;
    transition:width .2s ease,min-width .2s ease,border-color .2s ease;
    @media(max-width:860px){display:none;}
  `,
  convSearchWrap: css`
    display:flex;align-items:center;gap:6px;padding:12px 14px 8px;flex-shrink:0;
  `,
  convSearchBox: css`
    flex:1;min-width:0;display:flex;align-items:center;gap:9px;height:38px;padding:0 12px;border:1px solid transparent;
    border-radius:10px;background:var(--db-muted);color:var(--db-fg);
    &:focus-within{background:var(--db-card);border-color:var(--db-ring);box-shadow:0 0 0 3px color-mix(in srgb,var(--db-ring) 18%,transparent);}
  `,
  convToggle: css`
    width:28px;height:28px;flex-shrink:0;align-self:center;margin:0 4px;display:grid;place-items:center;
    border:1px solid var(--db-border);border-radius:8px;background:var(--db-card);
    color:var(--db-muted-fg);cursor:pointer;transition:background .14s,color .14s;
    &:hover{background:var(--db-muted);color:var(--db-fg);}
  `,
  convSearchInput: css`flex:1;min-width:0;border:0;outline:0;background:transparent;color:inherit;font:13px var(--db-font);&::placeholder{color:var(--db-muted-fg);}`,
  convList: css`flex:1;overflow-y:auto;padding:4px 10px;scrollbar-width:none;-ms-overflow-style:none;&::-webkit-scrollbar{display:none;}`,
  convGroup: css`padding:8px 4px 4px;font-size:11px;color:var(--db-muted-fg);font-weight:500;`,
  convItem: css`
    display:flex;align-items:center;gap:10px;width:100%;padding:8px 11px;border:0;border-radius:10px;
    background:transparent;color:color-mix(in srgb,var(--db-fg) 82%,var(--db-muted-fg));
    font:13px var(--db-font);text-align:left;cursor:pointer;transition:background .14s,color .14s;
    &:hover{background:var(--db-muted);color:var(--db-fg);}
  `,
  convItemRow: css`
    display:flex;align-items:center;gap:10px;width:100%;padding:7px 7px 7px 11px;
    border:0;border-radius:10px;background:transparent;color:color-mix(in srgb,var(--db-fg) 82%,var(--db-muted-fg));
    font:13px var(--db-font);text-align:left;cursor:pointer;transition:background .14s,color .14s;
    &:hover{background:var(--db-muted);color:var(--db-fg);}
  `,
  convItemRowActive: css`background:var(--db-accent);color:var(--db-fg);font-weight:500;`,
  convNewBtn: css`
    display:flex;align-items:center;gap:7px;height:32px;padding:0 13px;border:1px solid transparent;
    border-radius:999px;background:transparent;color:var(--db-muted-fg);font:500 12px var(--db-font);
    cursor:pointer;margin:4px 0 8px 4px;
    &:hover{background:var(--db-muted);color:var(--db-fg);}
  `,

  /* messages */
  chatMessages: css`
    flex:1;overflow-y:auto;padding:28px 28px 16px;display:flex;flex-direction:column;align-items:center;
    >*{width:100%;max-width:960px;}
    @media(max-width:860px){padding:14px 12px;>*{max-width:100%;}}
    .ant-bubble-list-scroll-box{scrollbar-width:none;-ms-overflow-style:none;&::-webkit-scrollbar{display:none;}}
  `,

  /* composer */
  composerWrap: css`
    padding:0 24px 20px;flex-shrink:0;
    @media(max-width:860px){padding:0 10px 16px;}
  `,
  composerInner: css`
    max-width:900px;margin:0 auto;
    @media(max-width:860px){max-width:100%;}
  `,
  composer: css`
    border:1px solid var(--db-border);border-radius:20px;background:var(--db-card);padding:12px 14px;
    box-shadow:0 4px 20px rgba(20,103,227,.05);transition:border-color .16s,box-shadow .16s;
    &:hover{border-color:color-mix(in srgb,var(--db-ring) 45%,var(--db-border));}
    &:focus-within{
      border-color:var(--db-ring);
      box-shadow:0 0 0 3px color-mix(in srgb,var(--db-ring) 18%,transparent),0 4px 20px rgba(20,103,227,.07);
    }
    .ant-sender-content{padding:0!important;}
    .ant-sender-main{border:none!important;border-radius:0!important;box-shadow:none!important;background:transparent!important;}
    textarea{scrollbar-width:none;-ms-overflow-style:none;&::-webkit-scrollbar{display:none;}}
  `,
  composerTools: css`display:flex;align-items:center;gap:6px;margin-top:10px;flex-wrap:wrap;`,
  chipRound: css`
    display:inline-flex;align-items:center;justify-content:center;width:34px;height:34px;padding:0;
    border:1px solid var(--db-border);border-radius:999px;background:transparent;
    color:color-mix(in srgb,var(--db-fg) 78%,var(--db-muted-fg));cursor:pointer;
    transition:background .14s,color .14s;&:hover{background:var(--db-muted);color:var(--db-fg);}
  `,
  chip: css`
    display:inline-flex;align-items:center;gap:6px;border:0;border-radius:999px;background:transparent;
    color:color-mix(in srgb,var(--db-fg) 78%,var(--db-muted-fg));padding:7px 11px;font-size:13px;
    cursor:pointer;transition:background .14s,color .14s;&:hover{background:var(--db-muted);color:var(--db-fg);}
  `,
  /* antd Select 模型下拉触发区：chip 观感（透明无边框胶囊），hover 反馈与 @技能 chip 同源。
     左右内边距覆写 antd 变量（--ant-select-padding-horizontal）至 18px：默认随内容收窄，
     加宽后胶囊饱满大气（controlHeight 34 由主题 token 控制，与发送圆钮同高）。 */
  modelSelect: css`
    border-radius:999px;transition:background .14s;
    --ant-select-padding-horizontal:18px;
    &:hover{background:var(--db-muted);}
  `,
  /* 模型下拉弹层面板：行内纵向留白对齐 @技能 选择面板 item（padding 10px 12px）——
     option 容器自身 padding-block 归零，改由 content 撑 10px，行高完全由自定义内容决定，
     避免 token 派生(controlHeight 34)与手动 padding 叠加导致行高失控。 */
  modelSelectPopup: css`
    .ant-select-item-option{padding-block:0;}
    .ant-select-item-option-content{padding-block:10px;}
  `,
  /* delete confirm modal */
  dmIcon: css`width:48px;height:48px;border-radius:50%;background:color-mix(in srgb,#ef4444 10%,transparent);display:grid;place-items:center;margin:0 auto;`,
  dmDesc: css`margin:8px 0 0;font-size:13px;color:var(--db-muted-fg);line-height:1.6;`,
  dmBtnCancel: css`flex:1;height:36px;border:1px solid var(--db-border);border-radius:10px;background:transparent;color:var(--db-fg);font:500 13px/1 var(--db-font);cursor:pointer;&:hover{background:var(--db-muted);}`,
  dmBtnDel: css`flex:1;height:36px;border:none;border-radius:10px;background:#ef4444;color:#ffffff;font:500 13px/1 var(--db-font);cursor:pointer;&:hover{opacity:.9;}`,
}));

/* ── skill mention helpers ──────────────────────────────── */
// 匹配 @技能名：\p{L}\p{N} 兼容中文等 Unicode，负向后瞻 (?<!\w) 避免误配邮箱等 a@b
const SKILL_MENTION_RE = /(?<!\w)@([\p{L}\p{N}][\p{L}\p{N}_-]*)/giu;

type SkillSegment = { type: 'text' | 'skill'; value: string };

/** 切分文本为 text/skill 交替段：split 捕获组的奇偶下标即区分技能名与普通文本，供 @ 高亮。 */
function splitSkillMentions(text: string): SkillSegment[] {
  const out: SkillSegment[] = [];
  const parts = text.split(SKILL_MENTION_RE);
  parts.forEach((part, i) => {
    if (!part) return;
    out.push(
      i % 2 === 1
        ? { type: 'skill', value: part }
        : { type: 'text', value: part },
    );
  });
  return out;
}

/** 提取文本中所有 @技能名（与后端 inject_skills 的扫描对齐）。 */
function extractMentionedSkills(text: string): string[] {
  const names: string[] = [];
  for (const m of text.matchAll(SKILL_MENTION_RE)) names.push(m[1]);
  return names;
}

const SKILL_BADGE: React.CSSProperties = {
  display: 'inline-block',
  background: '#e8f0fe',
  color: '#1a56db',
  padding: '2px 8px',
  borderRadius: 6,
  fontWeight: 500,
  fontSize: '0.92em',
  whiteSpace: 'nowrap',
};

function skillBadge(name: string, idx: number) {
  return (
    <span key={`sk-${name}-${idx}`} style={SKILL_BADGE}>
      @{name}
    </span>
  );
}

function highlightUserContent(text: string): React.ReactNode {
  if (!text) return text;
  const segs = splitSkillMentions(text);
  if (segs.length === 1) return text;
  return segs.map((s, i) => {
    // 文本/技能片段无稳定唯一字段，用位置 key
    const rowKey = `t-${i}`;
    return s.type === 'skill' ? (
      skillBadge(s.value, i)
    ) : (
      <React.Fragment key={rowKey}>{s.value}</React.Fragment>
    );
  });
}

function highlightAIContent(text: string): React.ReactNode {
  if (!text) return text;
  const segs = splitSkillMentions(text);
  if (segs.length === 1) {
    return <XMarkdown streaming={I}>{text}</XMarkdown>;
  }
  return segs.map((s, i) => {
    // 文本/技能片段无稳定唯一字段，用位置 key
    const rowKey = `md-${i}`;
    return s.type === 'skill' ? (
      skillBadge(s.value, i)
    ) : (
      <XMarkdown key={rowKey} streaming={I}>
        {s.value}
      </XMarkdown>
    );
  });
}

/** 按角色渲染消息内容：AI 走 Markdown（流式时开打字机），用户消息把 @技能名渲染为徽章。 */
function highlightContent(text: string, ai: boolean): React.ReactNode {
  return ai ? highlightAIContent(text) : highlightUserContent(text);
}

/* ── parser & bubble role ───────────────────────────────── */
/** 解析流式消息：把 <think>推理</think> 与正文拆开，兼容未闭合的部分推理块（流式中间态）；steps/attachments 原样透传。 */
const parser = (msg: {
  content: string;
  role: string;
  thinkContent?: string;
  steps?: AgentStep[];
  attachments?: string[];
  attachmentIds?: string[];
}): ParsedMessage => {
  const { content, role, steps, thinkContent, attachments, attachmentIds } =
    msg;
  if (role !== 'assistant')
    return { role: 'user', content, attachments, attachmentIds };
  const text = content.trimStart();
  const full = text.match(/^<think>([\s\S]*?)<\/think>([\s\S]*)$/);
  if (full)
    return {
      role: 'assistant',
      thinkContent: full[1],
      content: full[2].trimStart(),
      steps,
    };
  const partial = text.match(/^<think>([\s\S]*)$/);
  if (partial)
    return {
      role: 'assistant',
      thinkContent: partial[1],
      content: '',
      steps,
    };
  return { role: 'assistant', content, steps, thinkContent };
};

function _groupLabel(dateStr: string, now: Date): string {
  if (!dateStr) return '今天';
  const date = new Date(dateStr);
  const diffMs = now.getTime() - date.getTime();
  const diffDays = Math.floor(diffMs / (1000 * 60 * 60 * 24));

  if (diffDays === 0) return '今天';
  if (diffDays === 1) return '昨天';
  if (diffDays <= 7) return '7天内';
  if (diffDays <= 30) return '30天内';

  // 年月分组
  const y = date.getFullYear();
  const m = date.getMonth() + 1;
  return `${y}年${m}月`;
}

const _GROUP_ORDER = ['置顶', '今天', '昨天', '7天内', '30天内'];

/** 历史消息（DB 加载）：think_content/steps/attachments 映射为可消费形状，兼容旧数据缺失。 */
type HistoryMsg = {
  role: 'user' | 'assistant';
  content: string;
  id: string;
  thinkContent?: string;
  /** 思考耗时（秒，DB 值）；无思考/迁移前为 undefined */
  thinkSeconds?: number;
  steps?: AgentStep[];
  attachments?: string[];
  attachmentIds?: string[];
};

/** 打开附件：跳下载端点（web 登录走 HttpOnly cookie 认证；无 docId 不响应）。 */
function openAttachment(docId?: string) {
  if (!docId) return;
  window.open(`/api/v1/documents/${docId}/download`, '_blank');
}

/** 附件小标签：与发送框一致的文件 chip（📎 + 文件名），有 docId 时点击打开。 */
function AttachmentTags({
  files,
  docIds,
}: {
  files?: string[];
  docIds?: string[];
}) {
  if (!files?.length) return null;
  return (
    <div
      style={{
        display: 'flex',
        flexWrap: 'wrap',
        gap: 6,
      }}
    >
      {files.map((name, i) => (
        <span
          key={name}
          title={name}
          onClick={() => openAttachment(docIds?.[i])}
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: 6,
            padding: '4px 6px 4px 10px',
            borderRadius: 999,
            background:
              'color-mix(in srgb, var(--db-primary) 10%, transparent)',
            border:
              '1px solid color-mix(in srgb, var(--db-primary) 30%, var(--db-border))',
            fontSize: 12,
            color: 'var(--db-fg)',
            lineHeight: '18px',
            maxWidth: 280,
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
            cursor: docIds?.[i] ? 'pointer' : 'default',
          }}
        >
          📎 {name}
        </span>
      ))}
    </div>
  );
}

// XMarkdown 流式动画开关：A = 后续还有 chunk（打字机效果），I = 已完成（静止渲染）
const A = { hasNextChunk: true, enableAnimation: true } as const;
const I = { hasNextChunk: false, enableAnimation: false } as const;

/* ── page ──────────────────────────────────────────────── */
// 逐字揭示滚动跟随容差：距底超过该像素即视为用户主动上滑阅读，停止自动跟滚。
const SCROLL_STICK_PX = 40;

const ChatbotPage: React.FC = () => {
  const { styles } = useStyles();
  // 全局隐藏滚动条（JS 注入，绕过 antd-style/Less 对 ::-webkit-scrollbar 的编译问题）
  useEffect(() => {
    const style = document.createElement('style');
    style.textContent =
      '*{scrollbar-width:none;-ms-overflow-style:none}*::-webkit-scrollbar{display:none}';
    document.head.appendChild(style);
    return () => style.remove();
  }, []);
  const messageApi = useAppMessage();
  const idGen = useRef(0);
  const nextId = useCallback(() => `k-${++idGen.current}`, []);
  const [isDark, _setIsDark] = useState(
    () =>
      typeof window !== 'undefined' &&
      localStorage.getItem('hipos-theme') === 'dark',
  );

  const [delTarget, setDelTarget] = useState<{
    key: string;
    label: string;
  } | null>(null);
  const [chatError, setChatError] = useState(false);
  const [sidebarVisible, setSidebarVisible] = useState(false);
  // 桌面侧栏折叠（260⇄68）：与管理页 PageShell 同 key 持久化，偏好跨页/刷新一致
  const [sidebarCollapsed, setSidebarCollapsed] = useState<boolean>(() => {
    try {
      return localStorage.getItem(SIDEBAR_COLLAPSE_KEY) === '1';
    } catch {
      return false;
    }
  });
  const toggleSidebarCollapsed = () => {
    setSidebarCollapsed((prev) => {
      const next = !prev;
      try {
        localStorage.setItem(SIDEBAR_COLLAPSE_KEY, next ? '1' : '0');
      } catch {
        /* ignore */
      }
      return next;
    });
  };
  const [convCollapsed, setConvCollapsed] = useState(false);
  const convRealIdRef = useRef<Map<string, string>>(new Map());
  const convPendingRef = useRef<Map<string, Promise<string | null>>>(new Map());

  const [convs, setConvs] = useState<ConversationItem[]>(() => [
    { key: 'default', label: '💬 新对话', group: '今天', isDraft: true },
  ]);
  const [activeKey, setActiveKey] = useState('default');
  const [historyMsgs, setHistoryMsgs] = useState<Map<string, HistoryMsg[]>>(
    new Map(),
  );

  // 切换对话时加载历史消息
  useEffect(() => {
    if (
      activeKey !== 'default' &&
      !activeKey.startsWith('k-') &&
      !convs.find((c) => c.key === activeKey && c.isDraft)
    ) {
      fetchMessages(activeKey)
        .then((msgs) => {
          setHistoryMsgs((prev) => {
            const next = new Map(prev);
            next.set(
              activeKey,
              msgs.map((m) => ({
                role: m.role as 'user' | 'assistant',
                content: m.content,
                id: m.id,
                thinkContent: m.think_content,
                thinkSeconds: m.think_seconds,
                steps: m.steps,
                attachments: m.attachments,
                attachmentIds: m.attachment_ids,
              })),
            );
            return next;
          });
        })
        .catch(() => {});
    }
  }, [activeKey, convs]);

  // 从后端加载对话列表
  useEffect(() => {
    fetchConvs()
      .then((list) => {
        if (list.length > 0) {
          const now = new Date();
          const items: ConversationItem[] = list.map((c) => ({
            key: c.id,
            label: c.title || '新对话',
            group: _groupLabel(c.created_at, now),
            isDraft: false,
            isPinned: (c as any).is_pinned || false,
          }));
          setConvs((prev) => {
            const draft = prev.find((c) => c.isDraft);
            return draft ? [draft, ...items] : items;
          });
        }
      })
      .catch(() => {});
  }, []);
  const [inputValue, setInputValue] = useState('');
  // 开箱即思考：无历史记录的新用户默认 V4（思考逐步可见），记忆过的选择优先
  const [selectedModel, setSelectedModel] = useState(
    () => readChosenModel() ?? REASONER_MODEL,
  );
  /** 切换模型并记忆选择（下拉入口）。 */
  const chooseModel = (model: string) => {
    persistChosenModel(model);
    setSelectedModel(model);
  };
  const [availableModels, setAvailableModels] = useState<ModelItem[]>([]);
  // 模型下拉选项：头部固定 v4-flash 默认档（接口有该模型则补 provider/上下文，缺项兜底
  // deepseek）；其余模型追加。元数据供 optionRender 渲染图标/副标题，label 保持纯文本喂触发器。
  const reasonerModel = availableModels.find((m) => m.id === REASONER_MODEL);
  const modelOptions: Array<{
    value: string;
    label: string;
    provider?: string;
    ctx?: number;
  }> = [
    {
      value: REASONER_MODEL,
      label: 'DeepSeek V4',
      provider: reasonerModel?.provider ?? 'deepseek',
      ctx: reasonerModel?.context_window,
    },
    ...availableModels
      .filter((m) => m.id !== REASONER_MODEL)
      .map((m) => ({
        value: m.id,
        label: m.name,
        provider: m.provider,
        ctx: m.context_window,
      })),
  ];
  const [uploading, setUploading] = useState(false);
  const [uploadedFiles, setUploadedFiles] = useState<
    Array<{ name: string; docId: string }>
  >([]);
  /** 折叠的附件按钮：记录当前展开附件列表的消息 key（null = 全部收起） */
  const [expandedAttach, setExpandedAttach] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const uploadedRef = useRef<Array<{ name: string; docId: string }>>([]);

  /** 上传附件到知识库：成功后拿 docId 供发送时拉取内容注入上下文；失败也保留条目提示用户。 */
  const handleUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    try {
      const formData = new FormData();
      formData.append('file', file);
      const resp = await fetch('/api/v1/documents', {
        method: 'POST',
        body: formData,
      });
      if (!resp.ok) throw new Error('上传失败');
      const doc = await resp.json();
      const name = doc.filename || file.name;
      setUploadedFiles((prev) => {
        const next = [...prev, { name, docId: doc.id }];
        uploadedRef.current = next;
        return next;
      });
    } catch {
      setUploadedFiles((prev) => {
        const next = [...prev, { name: '上传失败', docId: '' }];
        uploadedRef.current = next;
        return next;
      });
    }
    setUploading(false);
    if (fileInputRef.current) fileInputRef.current.value = '';
  };

  const handleInputChange = (val: string) => {
    setInputValue(val);
    // 检测 @ 指令
    const atIdx = val.lastIndexOf('@');
    if (
      atIdx >= 0 &&
      (atIdx === 0 || val[atIdx - 1] === ' ' || val[atIdx - 1] === '\n')
    ) {
      const query = val.slice(atIdx + 1);
      if (!query.includes(' ')) {
        setMentionFilter(query);
        setShowMentions(true);
        return;
      }
    }
    setShowMentions(false);
  };

  const [mentionedSkills, setMentionedSkills] = useState<string[]>([]);
  // 技能变量填写弹窗：发送前校验 @ 技能是否含启用变量
  const [varForm] = Form.useForm();
  const [varModal, setVarModal] = useState<{
    content: string;
    skillNames: string[];
  } | null>(null);

  useEffect(() => {
    if (varModal) varForm.resetFields();
  }, [varModal, varForm]);

  const insertMention = (skillName: string) => {
    const atIdx = inputValue.lastIndexOf('@');
    const before = inputValue.slice(0, atIdx);
    if (!mentionedSkills.includes(skillName)) {
      setMentionedSkills((prev) => [...prev, skillName]);
    }
    setInputValue(`${before}@${skillName} `);
    setShowMentions(false);
  };

  const removeMentionedSkill = (name: string) => {
    setMentionedSkills((prev) => prev.filter((n) => n !== name));
  };

  const removeUploadedFile = (idx: number) => {
    setUploadedFiles((prev) => {
      const next = prev.filter((_, i) => i !== idx);
      uploadedRef.current = next;
      return next;
    });
  };

  const [skillList, setSkillList] = useState<SkillItem[]>([]);
  const [mentionFilter, setMentionFilter] = useState('');
  const [showMentions, setShowMentions] = useState(false);
  // @技能补全弹层：点击弹层/触发钮之外的任意处关闭。用 mousedown 而非 click——
  // 早于选项选中 onClick，不会误吞；触发钮自身由 toggle 关闭，须排除，否则同一次
  // click 会「先关后开」（mousedown 已 set false，click 再按 prev 反翻回 true）。
  const mentionPanelRef = useRef<HTMLDivElement>(null);
  const mentionTriggerRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!showMentions) return;
    const onOutsideDown = (e: MouseEvent) => {
      const t = e.target as Node;
      if (mentionPanelRef.current?.contains(t)) return;
      if (mentionTriggerRef.current?.contains(t)) return;
      setShowMentions(false);
    };
    document.addEventListener('mousedown', onOutsideDown);
    return () => document.removeEventListener('mousedown', onOutsideDown);
  }, [showMentions]);
  // 会话成本角标数据：每轮响应末后端 budget 事件累计（预算关不触发，保持 null 隐藏）
  const [sessionBudget, setSessionBudget] = useState<ChatBudget | null>(null);

  useEffect(() => {
    fetchModels()
      .then((r) => {
        const list = Array.isArray(r) ? r : (r as any)?.models || [];
        setAvailableModels(list);
        // 页面默认遵循「开箱即思考」产品策略（初始化 v4-flash，与后端
        // settings.llm_default_model 一致）；记忆过的选择优先（见 readChosenModel）。
        // 获取可用技能列表
        fetchSkills()
          .then((sr) => {
            setSkillList(sr.skills || []);
          })
          .catch(() => {});
      })
      .catch(() => {});
  }, []);

  // SSE 流式对话核心：provider 见 service.ts（OpenAIChatProvider 指向 /api/v1/chat，
  // \r\n\r\n 分隔事件 + 断线重连）；parsedMessages 随流式增量更新，onRequest 触发请求
  const provider = useMemo(() => createChatProvider() as any, []);
  // budget SSE 事件经 provider 捕获后回填角标状态（provider 单例常驻，挂载一次）
  useEffect(() => {
    const p = provider as { onBudget?: (b: ChatBudget) => void } | undefined;
    if (p) p.onBudget = (b) => setSessionBudget(b);
    return () => {
      if (p) p.onBudget = undefined;
    };
  }, [provider]);
  const { onRequest, abort, isRequesting, parsedMessages } = useXChat<
    any,
    ParsedMessage
  >({
    provider,
    conversationKey: activeKey,
    parser,
    requestPlaceholder: { role: 'assistant', content: '' },
  });

  // AI 消息本地揭示引擎：正文到即显（不拖慢回答），思考按每拍上限推进——内容突发整段
  // 到齐也逐拍展开成逐段观感（见 typewriter 头注释）；思考先于正文由 <think> 前缀契约保证。
  // 进度按消息 id 存 ref，typeTick 每拍 +1 触发 items 重算；展示串按进度截断，
  // 完整文本仍存 msg.thinkContent / msg.content（历史去重、footer、持久化不受影响）。
  const revealRef = useRef<Record<string, RevealState>>({});
  // 本会话曾以 loading/updating 出现过的消息 id（真正实时生成）：缓存恢复的已完成旧消息
  // 不在其中，渲染时直接完整显示、不重放打字动画（见 ai 分支的补种子逻辑）。
  const liveTypeRef = useRef<Set<string>>(new Set());
  // 思考耗时实时钟：按消息 id 记「起拍 / 止拍(首个可见产出)」的墙钟时刻。
  // 在 items useMemo 内幂等派生（started=请求开始、frozen=有正文/工具步/流结束），跨会话保留不复位。
  const thinkClockRef = useRef<
    Record<string, { startedAt: number | null; frozenAt: number | null }>
  >({});
  // 发送瞬间快照：本次请求实际用到的模型（渲染期 selectedModel 可能已被用户切换，此处锁定
  // 供措辞分流用——是 reasoner 系则「正在思考…/思考」，否则「正在处理…/已等待」，与起拍
  // 墙钟 seed（performance.now）。x-sdk 的 requestPlaceholder 在首 chunk 到达时会
  // 把 loading 占位(id X) 换成新 id 消息(id Y)——起拍不锚到单个占位消息，而让 X/Y 读同一
  // seed 延续，计时跨 id 连续不归零；startedAt 落 thinkClockRef 后 seed 清空也不影响。
  const lastModelRef = useRef<string>(REASONER_MODEL);
  const pendingSendAtRef = useRef<number | null>(null);
  // 消息区滚动容器引用：打字机逐字增长时由它做贴底跟随（Bubble.List 的 autoScroll
  // 只作用于其内层 scroll-box，本页布局下真实滚动的是外层 .chatMessages）。
  const chatScrollRef = useRef<HTMLDivElement>(null);
  const [typeTick, setTypeTick] = useState(0);
  // 常驻解析消息引用：揭示 interval 每拍自读最新 parsedMessages。为什么不用
  // 「parsedMessages 变化 → 效果重建 → 新 interval」驱动：reasoner 思考是高频小 chunk
  // 流（curl 实测大量 chunk 间隔 < TYPE_INTERVAL_MS 16ms），效果在 interval 第一次 tick
  // 前就被下个 chunk 的 cleanup 清掉 → reveal 永不推进，思考文字整段滞后到流结束才追平
  // （表现为「思考区全程省略号、内容到齐后一次性渲染」）。常驻 interval 不受到达节奏影响：
  // 每拍自读目标，无待揭示消息时空转（不 setState），新文本到达后下一拍自动续拍。
  const parsedRef = useRef(parsedMessages);
  useEffect(() => {
    parsedRef.current = parsedMessages;
  });
  useEffect(() => {
    const timer = setInterval(() => {
      const targets: Record<string, RevealTarget> = {};
      for (const m of parsedRef.current) {
        const msg = m.message as ParsedMessage;
        if (msg.role !== 'assistant') continue;
        targets[String(m.id)] = revealTarget(
          (msg.thinkContent || '').length,
          (msg.content || '').length,
        );
      }
      if (!hasPendingReveal(revealRef.current, targets)) return;
      stepReveals(revealRef.current, targets);
      setTypeTick((t) => t + 1);
    }, TYPE_INTERVAL_MS);
    return () => clearInterval(timer);
  }, []);

  // 思考耗时「运行中」跳动：上述揭示 interval 常驻但只在有文本待揭示时推进——任一「真流式且
  // 尚无可见产出」的在途等待段（重型推理档静默 prefill、慢首 token、agent 计划前段、
  // think 已追平正文未到）都需独立心跳续拍刷新计时标签，门控与模型名彻底解耦。
  // 条件：rawStream && 无正文 && 无工具步，且（thinkContent 非空，或本次发送仍在途
  // pendingSendAtRef 非空）。pendingSendAtRef 兜底 prefill 期——thinkContent 还是空时消息无
  // 可匹配的文本，只有「请求在途」信号能续拍；无消息可匹配时 .some 为 false 不空转。完成态
  // 「仅思考无正文/工具步」的异常消息（中断/无产出）rawStream=false 天然排除，不会令 interval
  // 永不清理空转；该完成消息的定格由 items 分支「流已结束即 frozen」负责。
  useEffect(() => {
    const anyRunningThink = parsedMessages.some((m) => {
      const msg = m.message as ParsedMessage;
      if (msg.role !== 'assistant') return false;
      const rawStream = m.status === 'loading' || m.status === 'updating';
      if (!rawStream || msg.content || (msg.steps?.length ?? 0)) return false;
      return Boolean(msg.thinkContent) || pendingSendAtRef.current !== null;
    });
    if (!anyRunningThink) return;
    const timer = setInterval(() => setTypeTick((t) => t + 1), 100);
    return () => clearInterval(timer);
  }, [parsedMessages]);

  // 发送 seed 生命周期：请求结束（成功/失败/中断）即清空，防残留 seed 把后续渲染/历史恢复
  // 消息误认成 prefill（真流式消息的 startedAt 已落 thinkClockRef，清 seed 不影响已有计时）。
  useEffect(() => {
    if (!isRequesting) pendingSendAtRef.current = null;
  }, [isRequesting]);

  // 揭示追平/新内容到达后，贴底时把最新字符滚进视野：仅当用户本就贴底才跟随
  // （距最新超过容差视为主动上滑阅读，自动让位不抢滚）。真实滚动容器是内层
  // column-reverse 的 autoScroll scroll-box（外层 .chatMessages 因内层 max-height:100%
  // 封顶从不溢出，仅作防御保留）。column-reverse 下 scrollTop 0 = 最新在底、上滑看旧内容
  // = scrollTop 变负，故距最新距离 = -scrollTop；普通列（scrollTop 大 = 越靠底）距底 =
  // maxScroll - scrollTop。两取向都只在距最新 ≤ 容差时贴底，未溢出的容器自然 no-op。
  useEffect(() => {
    const box = chatScrollRef.current;
    if (!box) return;
    const stickToNewest = (el: HTMLElement) => {
      const maxScroll = el.scrollHeight - el.clientHeight;
      if (maxScroll <= 1) return;
      const reversed = getComputedStyle(el).flexDirection === 'column-reverse';
      const gap = reversed ? -el.scrollTop : maxScroll - el.scrollTop;
      if (gap <= SCROLL_STICK_PX) {
        el.scrollTop = reversed ? 0 : maxScroll;
      }
    };
    stickToNewest(box);
    const inner = box.querySelector<HTMLElement>('.ant-bubble-list-scroll-box');
    if (inner) stickToNewest(inner);
  }, [typeTick, parsedMessages]);

  useEffect(() => {
    setUploadedFiles([]);
    setMentionedSkills([]);
    setChatError(false);
    setSessionBudget(null); // 切换会话：旧会话成本不跨会话显示，等新会话响应 budget 事件刷新
    uploadedRef.current = [];
    // 注意：不清 revealRef / liveTypeRef——消息 id 全局唯一，进度按 id 留存，
    // 已播完消息切走再切回直接完整显示（不重放）；清除会导致旧消息从头逐字重放。
  }, [activeKey]);

  // 气泡角色：ai 消息 status='updating' 时正文走流式渲染（真实流式），完成/历史静止渲染
  const ROLE: BubbleListProps['role'] = {
    user: {
      placement: 'end',
      styles: {
        root: { alignItems: 'flex-start', marginBlock: 6 },
        content: {
          background: 'linear-gradient(135deg, #1467e3, #557fff)',
          color: '#fff',
          borderRadius: 16,
          padding: '10px 14px',
          maxWidth: 820,
          boxShadow: '0 2px 10px rgba(20,103,227,.16)',
        },
      },
      avatar: (
        <div
          style={{
            width: 30,
            height: 30,
            borderRadius: '50%',
            background: 'linear-gradient(135deg,#1467e3,#557fff)',
            display: 'grid',
            placeItems: 'center',
            color: '#fff',
            flexShrink: 0,
          }}
        >
          <svg
            width="14"
            height="14"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.8"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2" />
            <circle cx="12" cy="7" r="4" />
          </svg>
        </div>
      ),
    },
    ai: {
      placement: 'start',
      styles: {
        root: { alignItems: 'flex-start', marginBlock: 6 },
        content: {
          background:
            'color-mix(in srgb, var(--db-primary) 3%, var(--db-card))',
          borderRadius: 16,
          padding: '12px 20px',
          maxWidth: 940,
        },
      },
      avatar: (
        <div
          style={{
            width: 30,
            height: 30,
            borderRadius: '50%',
            background: 'linear-gradient(135deg,#1467e3,#557fff)',
            display: 'grid',
            placeItems: 'center',
            color: '#fff',
            flexShrink: 0,
          }}
        >
          <svg
            width="15"
            height="15"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.8"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <rect x="3" y="7" width="18" height="13" rx="2" />
            <path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
            <circle cx="9" cy="14" r="1.5" fill="currentColor" stroke="none" />
            <circle cx="15" cy="14" r="1.5" fill="currentColor" stroke="none" />
          </svg>
        </div>
      ),
      contentRender: (c: any, info: { status?: string; loading?: boolean }) => {
        if (!c) return undefined;
        if (typeof c === 'string') {
          // updating 期间开流式渲染：正文按当前完整文本喂入（XMarkdown 对每帧新增段做淡入，即真实流式），完成/历史静止渲染
          const streaming = info?.loading || info?.status === 'updating';
          return <XMarkdown streaming={streaming ? A : I}>{c}</XMarkdown>;
        }
        return c;
      },
    },
  };

  /** 发送消息主流程：技能变量校验 → 建会话 → 注入附件/知识库上下文 → SSE 流式请求。 */
  const sendMsg = useCallback(
    async (
      content: string,
      skillVars?: Record<string, Record<string, string>>,
    ) => {
      // 技能变量拦截：@ 技能含启用变量且尚未填值 → 先弹表单，不发送
      if (!skillVars) {
        const needVars = extractMentionedSkills(content).filter((n) =>
          skillList
            .find((s) => s.name === n)
            ?.variables?.some((v) => v.enabled),
        );
        if (needVars.length > 0) {
          setVarModal({ content, skillNames: needVars });
          return;
        }
      }
      setChatError(false);
      setInputValue('');
      setConvs((p) =>
        p.map((c) =>
          c.key === activeKey && c.isDraft
            ? { ...c, label: content.slice(0, 20), isDraft: false }
            : c,
        ),
      );

      // 拿到真实 conversation_id，避免与 newChat 后台创建竞态
      let convId = convRealIdRef.current.get(activeKey) || activeKey;
      if (convId === 'default' || convId.startsWith('k-')) {
        try {
          const pendingMap = convPendingRef.current;
          if (!pendingMap.has(activeKey)) {
            pendingMap.set(
              activeKey,
              apiCreateConv(content.slice(0, 30)).then((c) => c.id),
            );
          }
          const realId = (await pendingMap.get(activeKey)) || '';
          pendingMap.delete(activeKey);
          convId = realId;
          convRealIdRef.current.set(activeKey, realId);
          setConvs((p) =>
            p.reduce((acc, x) => {
              if (x.key === activeKey) {
                acc.push({
                  ...x,
                  key: realId,
                  label: content.slice(0, 20),
                  isDraft: false,
                });
              } else if (x.key !== realId) {
                acc.push(x);
              }
              return acc;
            }, [] as ConversationItem[]),
          );
        } catch {
          convId = '';
        }
      }

      const attachments = uploadedRef.current;
      // Agent 模式：有附件（docId 非空）时启用 ReAct 工具循环，并把 docId 列表传给后端沙箱挂载
      const docIds = attachments.filter((a) => a.docId).map((a) => a.docId);
      let fullContent = content;
      // 附件不拼入正文（agent 模式全文由沙箱读取）；文件名随消息透传，气泡底部渲染小标签
      const fileNames = attachments
        .filter((a) => a.docId && a.name)
        .map((a) => a.name);
      // 附件：获取文档内容注入上下文。
      // agent 模式（docIds 非空）后端已把附件挂载进沙箱，跳过全文注入避免双重注入与消息污染
      if (attachments.length > 0 && docIds.length === 0) {
        const fileRefs: string[] = [];
        for (const attachment of attachments) {
          try {
            const resp = await fetch(`/api/v1/documents/${attachment.docId}`);
            if (resp.ok) {
              const doc = await resp.json();
              const text = (doc.content || doc.description || '').slice(
                0,
                3000,
              );
              fileRefs.push(`\n\n--- 文件：${attachment.name} ---\n${text}`);
            } else {
              fileRefs.push(`\n[已上传文档：${attachment.name}]`);
            }
          } catch {
            fileRefs.push(`\n[已上传文档：${attachment.name}]`);
          }
        }
        fullContent = content + fileRefs.join('');
      }
      // RAG：搜索知识库注入相关上下文。
      // agent 模式（docIds 非空）数据访问由沙箱工具负责，跳过注入避免把原始数据块拼进用户消息
      if (docIds.length === 0) {
        try {
          const ragResp = await fetch('/api/v1/rag/search', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ query: content, top_k: 3 }),
          });
          if (ragResp.ok) {
            const ragData = await ragResp.json();
            const chunks = Array.isArray(ragData)
              ? ragData
              : (ragData as any)?.results || [];
            if (chunks.length > 0) {
              const ragContext = chunks
                .map(
                  (c: any, i: number) =>
                    `\n[知识库 ${i + 1}：${c.source || '文档'} (相关度 ${((c.score || 0) * 100).toFixed(0)}%)]\n${c.content}`,
                )
                .join('');
              fullContent += `\n\n--- 知识库参考 ---${ragContext}`;
            }
          }
        } catch {}
      }
      const params: Record<string, unknown> = {
        messages: [
          {
            role: 'user',
            content: fullContent,
            attachments: fileNames,
            attachmentIds: docIds,
          },
        ],
        model: selectedModel,
        attachments: docIds,
        agent_mode: docIds.length > 0,
      };
      if (skillVars) params.skill_variables = skillVars;
      setUploadedFiles([]);
      setMentionedSkills([]);
      uploadedRef.current = [];
      if (convId && convId !== 'default' && !convId.startsWith('k-')) {
        params.conversation_id = convId;
      }

      try {
        // 发送瞬间快照：模型（仅措辞分流：reasoner 系「正在思考…」/纯文本「正在处理…」）与
        // 起拍 seed——loading 占位消息在首 chunk 到达时即挂上等待面板（见 items 的 preThinking，
        // 任何模型都挂，不判 reasoner），等待期计时从此刻起跳
        lastModelRef.current = selectedModel;
        pendingSendAtRef.current = performance.now();
        onRequest(params);
      } catch {
        setChatError(true);
      }
    },
    [activeKey, onRequest, selectedModel, skillList],
  );

  const newChat = () => {
    const newKey = nextId();
    setConvs((p) => [
      { key: newKey, label: '💬 新对话', group: '今天', isDraft: true },
      ...p,
    ]);
    setActiveKey(newKey);
    setHistoryMsgs((prev) => {
      const next = new Map(prev);
      next.delete(newKey);
      return next;
    });
    // DB 记录延迟到 sendMsg 首次发送时创建，避免与 sendMsg 中的 apiCreateConv 竞态
  };

  const CARDS = [
    {
      id: 'a',
      title: '分析文档',
      desc: '上传文档，AI 自动提取关键信息',
      prompt: '请帮我分析文档内容，提取关键信息和摘要',
      svg: (
        <>
          <path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z" />
          <path d="M14 2v4a2 2 0 0 0 2 2h4" />
        </>
      ),
    },
    {
      id: 'b',
      title: '编写代码',
      desc: '描述需求，AI 辅助生成代码',
      prompt: '请帮我编写代码实现以下功能：',
      svg: (
        <>
          <path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z" />
          <path d="m3.3 7 8.7 5 8.7-5" />
          <path d="M12 22V12" />
        </>
      ),
    },
    {
      id: 'c',
      title: '整理数据',
      desc: '粘贴数据，AI 帮你清洗和可视化',
      prompt: '请帮我清洗和整理以下数据：',
      svg: (
        <>
          <path d="M12 2 2 7l10 5 10-5-10-5Z" />
          <path d="M2 17l10 5 10-5" />
          <path d="M2 12l10 5 10-5" />
        </>
      ),
    },
    {
      id: 'd',
      title: '创意写作',
      desc: '给一个主题，AI 帮你发散思路',
      prompt: '请帮我以「',
      svg: (
        <polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2" />
      ),
    },
  ];

  const cardClick = (prompt: string) => {
    setInputValue(prompt);
  };

  const [convSearch, setConvSearch] = useState('');
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameValue, setRenameValue] = useState('');

  const startRename = (e: React.MouseEvent, key: string, label: string) => {
    e.stopPropagation();
    setRenamingId(key);
    setRenameValue(label);
  };

  const confirmRename = (key: string) => {
    if (renameValue.trim()) {
      setConvs((p) =>
        p.map((c) => (c.key === key ? { ...c, label: renameValue.trim() } : c)),
      );
      updateConv(key, { title: renameValue.trim() }).catch(() => {});
    }
    setRenamingId(null);
  };

  const delConv = async (key: string) => {
    if (!key.startsWith('k-') && key !== 'default') {
      deleteConv(key).catch(() => {});
    }
    // 清理内存中的残留引用
    const realId = convRealIdRef.current.get(key);
    convRealIdRef.current.delete(key);
    convPendingRef.current.delete(key);
    setHistoryMsgs((prev) => {
      const next = new Map(prev);
      next.delete(key);
      if (realId) next.delete(realId);
      return next;
    });
    setConvs((p) => {
      const filtered = p.filter((c) => c.key !== key);
      if (filtered.length === 0) {
        const id = nextId();
        filtered.push({
          key: id,
          label: '💬 新对话',
          group: '今天',
          isDraft: true,
        });
        setActiveKey(id);
      } else if (activeKey === key) setActiveKey(filtered[0]?.key ?? '');
      return filtered;
    });
  };

  const exportConv = async (key: string, label: string) => {
    const realId = convRealIdRef.current.get(key) || key;
    if (realId.startsWith('k-') || realId === 'default') return;
    try {
      const msgs = await fetchMessages(realId);
      const lines = [
        `# ${label}`,
        '',
        `> 导出时间：${new Date().toLocaleString()}`,
        '',
      ];
      for (const msg of msgs) {
        const roleLabel = msg.role === 'user' ? '**👤 用户**' : '**🤖 助手**';
        lines.push(roleLabel, '', msg.content, '', '---', '');
      }
      const blob = new Blob([lines.join('\n')], { type: 'text/markdown' });
      triggerDownload(blob, `${label.slice(0, 20)}.md`);
    } catch {}
  };

  // 对话置顶
  // 置顶优先，其余按原始顺序（后端已按时间倒序）
  const sortedConvs = [...convs].sort((a, b) => {
    if (a.isPinned && !b.isPinned) return -1;
    if (!a.isPinned && b.isPinned) return 1;
    return 0;
  });

  const copyMessage = useCallback((text: string) => {
    if (!text) return;
    navigator.clipboard
      .writeText(text)
      .then(() => messageApi.success('已复制'))
      .catch(() => {});
  }, []);

  const actionFooter = (
    text: string,
    attachKey?: string,
    files?: string[],
    docIds?: string[],
  ) => (
    <div
      style={{
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'flex-start',
        gap: 6,
        marginTop: 6,
      }}
    >
      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
        <span
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: 3,
            height: 26,
            padding: '0 10px',
            border: '1px solid var(--db-border)',
            borderRadius: 5,
            background: 'var(--db-card)',
            color: 'var(--db-muted-fg)',
            fontSize: 11,
            cursor: 'pointer',
            userSelect: 'none',
            transition: 'color .15s, border-color .15s',
          }}
          onMouseEnter={(e: any) => {
            e.currentTarget.style.color = C.primary;
            e.currentTarget.style.borderColor = C.primary;
          }}
          onMouseLeave={(e: any) => {
            e.currentTarget.style.color = 'var(--db-muted-fg)';
            e.currentTarget.style.borderColor = 'var(--db-border)';
          }}
          onClick={(e: React.MouseEvent) => {
            e.stopPropagation();
            copyMessage(text);
          }}
        >
          <svg
            width="12"
            height="12"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.8"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <rect x="9" y="9" width="13" height="13" rx="2" />
            <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
          </svg>
          复制
        </span>
        {files?.length ? (
          <span
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: 3,
              height: 26,
              padding: '0 10px',
              border: '1px solid var(--db-border)',
              borderRadius: 5,
              background: 'var(--db-card)',
              color: 'var(--db-muted-fg)',
              fontSize: 11,
              cursor: 'pointer',
              userSelect: 'none',
              transition: 'color .15s, border-color .15s',
            }}
            onMouseEnter={(e: any) => {
              e.currentTarget.style.color = C.primary;
              e.currentTarget.style.borderColor = C.primary;
            }}
            onMouseLeave={(e: any) => {
              e.currentTarget.style.color = 'var(--db-muted-fg)';
              e.currentTarget.style.borderColor = 'var(--db-border)';
            }}
            onClick={(e: React.MouseEvent) => {
              e.stopPropagation();
              setExpandedAttach(
                expandedAttach === attachKey ? null : (attachKey ?? null),
              );
            }}
          >
            <svg
              width="12"
              height="12"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <path d="M21.44 11.05l-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48" />
            </svg>
            {expandedAttach === attachKey
              ? '收起附件'
              : `附件（${files.length}）`}
          </span>
        ) : null}
      </div>
      {attachKey && expandedAttach === attachKey ? (
        <AttachmentTags files={files} docIds={docIds} />
      ) : null}
    </div>
  );

  // 消息列表 = 历史缓存(historyMsgs) + 实时 SSE(parsedMessages)。
  // 历史消息按「角色+内容」与 live 去重，避免切换会话/重连后同一条消息重复渲染
  const items = useMemo<BubbleItemType[]>(() => {
    const hist = historyMsgs.get(activeKey) || [];
    const live = parsedMessages.map((m) => {
      const msg = m.message as ParsedMessage;
      const ai = msg.role === 'assistant';
      const id = String(m.id);
      if (!ai) {
        const userIt: BubbleItemType = {
          key: id,
          role: 'user',
          content: highlightContent(msg.content, false),
          status: m.status,
          footer:
            m.status !== 'loading' && m.status !== 'updating'
              ? actionFooter(
                  msg.content,
                  id,
                  msg.attachments,
                  msg.attachmentIds,
                )
              : undefined,
        };
        return userIt;
      }
      // 揭示进度由引擎推进：思考每拍限速逐段展开、正文门控于思考追平后到即显（见 typewriter
      // 头注释，chronological 回放防「思考未完、正文整段抢先」）；msg.thinkContent / msg.content
      // 仍是全文本（历史去重、footer、持久化取用）。
      const thinkFull = msg.thinkContent || '';
      const bodyFull = msg.content || '';
      // 只对本会话实时生成的消息走打字引擎：曾以 loading/updating 出现过 → liveTypeRef 收录；
      // 否则是切换会话后缓存恢复的已完成消息 → 进度补满（完整显示），不重放逐字动画。
      if (m.status === 'loading' || m.status === 'updating') {
        liveTypeRef.current.add(id);
      } else if (!liveTypeRef.current.has(id)) {
        revealRef.current[id] = {
          think: thinkFull.length,
          body: bodyFull.length,
        };
      }
      const reveal = revealRef.current[id] ?? { think: 0, body: 0 };
      const thinkShown = reveal.think;
      const bodyShown = reveal.body;
      const typedThink = thinkShown > 0 ? thinkFull.slice(0, thinkShown) : '';
      const shownBody =
        bodyFull.length > 0
          ? bodyShown < bodyFull.length
            ? bodyFull.slice(0, bodyShown)
            : bodyFull
          : bodyFull;
      const thinkRevealing =
        thinkFull.length > 0 && thinkShown < thinkFull.length;
      const bodyRevealing = bodyFull.length > 0 && bodyShown < bodyFull.length;
      const rawStream = m.status === 'loading' || m.status === 'updating';
      // 折叠头忙态：思考揭示未追平，或真实流尚未产出正文（思考/工具执行/纯生成期）
      const headerBusy = thinkRevealing || (rawStream && bodyFull.length === 0);
      // 通用在途等待：任何模型/模式（重型推理档静默 prefill、慢首 token、agent 计划前段、
      // 自定义慢模型），只要真流式且尚无任何可见产出（思考文本/正文/工具步）就命中——挂
      // AgentThink 等待面板（呼吸光条 + 跳动计时），静默期不读成死等。慢模型/agent 开场即命中；
      // 已完成消息 rawStream=false 恒 false。措辞（正在思考…/正在处理…）按模型在下方分流。
      const preThinking =
        rawStream && !thinkFull && !bodyFull && !(msg.steps?.length ?? 0);
      // 措辞分流（纯文案，模型名不进反馈门控）：标题词与计时前缀按模型选词——reasoner →
      // 「正在思考…/思考」（贴合既有定格）；非 reasoner prefill →「正在处理…/已等待」
      // （如实陈述在等待，不冒充「在思考」）。think 文本一出现前缀恒「思考」与其对齐。
      const reasoner = isReasonerModel(lastModelRef.current);
      const thinkPrefix = thinkFull.length > 0 || reasoner ? '思考' : '已等待';
      // 气泡态：思考或正文揭示未追平 → 维持 updating（正文流式渲染、footer 完成后出现）
      const liveStatus =
        thinkRevealing || bodyRevealing ? 'updating' : m.status;
      // 思考耗时实时钟（幂等派生，跨渲染同 ref 累计）：仅本会话真流式消息打点——缓存恢复的
      // 已完成消息（非 liveTypeRef）不误计时。started=发送时刻 seed（任何模型/模式的在途等待
      // 都从发送瞬间起拍，不等首个可见产出）；frozen=首个可见产出（首个正文增量/首条工具步）
      // 或流已结束。
      // loading 占位(id X) 在首 chunk 到达被换成新 id(id Y)：X/Y 读同一 pendingSendAtRef seed，
      // 计时跨 id 连续不归零（startedAt 已落 ref，seed 清空后不影响定格后的标签）。
      const liveGenerated = rawStream || liveTypeRef.current.has(id);
      const clock = thinkClockRef.current[id] ?? {
        startedAt: null,
        frozenAt: null,
      };
      if (liveGenerated) {
        if (
          clock.startedAt === null &&
          (thinkFull.length > 0 || pendingSendAtRef.current !== null)
        ) {
          clock.startedAt = pendingSendAtRef.current ?? performance.now();
        }
        const firstOutput =
          (msg.steps?.length ?? 0) > 0 || bodyFull.length > 0 || !rawStream;
        if (
          clock.startedAt !== null &&
          clock.frozenAt === null &&
          firstOutput
        ) {
          clock.frozenAt = performance.now();
        }
      }
      thinkClockRef.current[id] = clock;
      // 标签：定格/完成取整（思考 3s）；运行中 1 位小数跳动（now 由 typeTick/心跳重渲染刷新）
      const thinkSecondsLabelValue =
        clock.startedAt === null
          ? undefined
          : clock.frozenAt !== null
            ? thinkSecondsLabel(
                (clock.frozenAt - clock.startedAt) / 1000,
                thinkPrefix,
              )
            : thinkSecondsLiveLabel(
                (performance.now() - clock.startedAt) / 1000,
                thinkPrefix,
              );
      // 「仅思考无正文」完成态：reasoner 重推理可能耗尽输出预算致正文 0 token（流正常 [DONE]
      // 收尾、无报错）。揭示播完、有思考无正文无工具步时在正文区给一行说明，不把异常留成
      // 静默空尾误导成「模型没回答」。仅渲染期提示，不落 msg.content（持久化/footer 不受影响）。
      const bodyNote =
        liveStatus !== 'loading' &&
        liveStatus !== 'updating' &&
        thinkFull.length > 0 &&
        bodyFull.length === 0 &&
        !(msg.steps?.length ?? 0);
      const it: BubbleItemType = {
        key: id,
        role: 'ai',
        content: bodyNote ? (
          <span style={{ fontSize: 12.5, color: 'var(--db-muted-fg)' }}>
            本次仅生成思考、未输出正文（推理可能耗尽输出预算）
          </span>
        ) : (
          shownBody
        ),
        // 在途等待消息（任何模型）关闭 Bubble 自带 loading 圆点：loading=true 时 Bubble 只渲染
        // 圆点、不渲染 header，会遮蔽上方 AgentThink 等待折叠块（正在思考…/正在处理… 由模型
        // 措辞分流）——等待反馈由 AgentThink 呼吸光条 + 跳动计时承担，圆点会让同一等待双份反馈
        loading: m.status === 'loading' && !preThinking,
        status: liveStatus,
        footer:
          liveStatus !== 'loading' && liveStatus !== 'updating'
            ? actionFooter(msg.content, id)
            : undefined,
      };
      if (msg.thinkContent || msg.steps?.length || preThinking) {
        it.header = (
          <AgentThink
            msg={msg}
            streaming={headerBusy}
            preThinking={preThinking}
            prefillLabel={reasoner ? '正在思考…' : '正在处理…'}
            thinkText={thinkFull.length > 0 ? typedThink : undefined}
            thinkSecondsLabel={thinkSecondsLabelValue}
            animateSteps={liveGenerated}
          />
        );
      }
      return it;
    });
    const histItems: BubbleItemType[] = hist
      .filter((h) => {
        const histContent = h.content?.toString() || '';
        const histRole = h.role as string;
        return !live.some((l: BubbleItemType) => {
          const liveContent = typeof l.content === 'string' ? l.content : '';
          return l.role === histRole && liveContent === histContent;
        });
      })
      .map((h) => {
        const ai = h.role === 'assistant';
        const item: BubbleItemType = {
          key: h.id,
          role: ai ? 'ai' : 'user',
          content: ai
            ? highlightContent(h.content, true)
            : highlightContent(h.content, false),
          footer: actionFooter(h.content, h.id, h.attachments, h.attachmentIds),
        };
        // 历史 AI 消息还原思考折叠块（think_content/think_seconds/steps 从 DB 持久化读取）
        if (ai && (h.thinkContent || h.steps?.length)) {
          item.header = (
            <AgentThink
              msg={{
                role: 'assistant',
                content: h.content,
                thinkContent: h.thinkContent,
                steps: h.steps,
              }}
              streaming={false}
              thinkSecondsLabel={
                h.thinkSeconds != null
                  ? thinkSecondsLabel(h.thinkSeconds)
                  : undefined
              }
            />
          );
        }
        return item;
      });
    return [...histItems, ...live];
  }, [parsedMessages, historyMsgs, activeKey, expandedAttach, typeTick]);

  const histCount = historyMsgs.get(activeKey)?.length || 0;
  const hasMsgs = parsedMessages.length > 0 || histCount > 0;
  // 会话成本角标：仅在预算启用且有事件数据时渲染（关闭/未收到保持隐藏）
  const budgetBar = sessionBudget?.enabled ? sessionBudget : null;

  return (
    <div
      className={styles.root}
      style={
        isDark
          ? ({
              '--db-bg': '#0e1115',
              '--db-fg': '#eff1f4',
              '--db-card': '#0e1115',
              '--db-card-fg': '#eff1f4',
              '--db-primary': '#1467e3',
              '--db-primary-fg': '#ffffff',
              '--db-muted': '#161a20',
              '--db-muted-fg': '#afbbcb',
              '--db-accent': '#00266b',
              '--db-accent-fg': '#bfdbfe',
              '--db-border': '#333942',
              '--db-ring': '#00266b',
              '--db-sidebar': '#171717',
              '--db-sidebar-fg': '#e5e5e5',
              '--db-sidebar-border': '#404040',
              '--db-chart1': '#60a5fa',
              '--db-chart2': '#3b82f6',
              '--db-chart3': '#2563eb',
              '--db-chart4': '#1d4ed8',
            } as React.CSSProperties)
          : {}
      }
    >
      <div className={styles.shell}>
        <Sidebar activeKey="chat" collapsed={sidebarCollapsed} />

        {/* ── 移动端悬浮关闭按钮 ── */}
        {sidebarVisible && (
          <button
            type="button"
            className={styles.hamburgerFixed}
            onClick={() => setSidebarVisible(false)}
            aria-label="关闭菜单"
          >
            <svg
              width="22"
              height="22"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
            >
              <line x1="18" y1="6" x2="6" y2="18" />
              <line x1="6" y1="6" x2="18" y2="18" />
            </svg>
          </button>
        )}

        {/* ── 主内容区 ── */}
        <div className={styles.mainArea}>
          <div className={styles.topBar}>
            {/* 桌面侧栏折叠钮：展开态显「收窄」，折叠态显「展开」；≤860px 走 hamburger 抽屉故隐藏 */}
            <button
              type="button"
              className={styles.collapser}
              onClick={toggleSidebarCollapsed}
              aria-label={sidebarCollapsed ? '展开侧边栏' : '折叠侧边栏'}
              title={sidebarCollapsed ? '展开侧边栏' : '折叠侧边栏'}
            >
              {sidebarCollapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
            </button>
            {sidebarVisible ? null : (
              <button
                type="button"
                className={styles.hamburger}
                onClick={() => setSidebarVisible(true)}
                aria-label="菜单"
              >
                <svg
                  width="22"
                  height="22"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                >
                  <line x1="3" y1="6" x2="21" y2="6" />
                  <line x1="3" y1="12" x2="21" y2="12" />
                  <line x1="3" y1="18" x2="21" y2="18" />
                </svg>
              </button>
            )}
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                paddingLeft: 14,
                fontSize: 11,
                color: 'var(--db-muted-fg)',
                whiteSpace: 'nowrap',
                flexShrink: 0,
              }}
            >
              Hipos AI · 随时为你提供帮助
            </div>
            <div className={styles.topBarTitle}>
              <span
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  width: 22,
                  height: 22,
                  borderRadius: 6,
                  background: 'linear-gradient(135deg,#1467e3,#557fff)',
                  color: '#fff',
                  marginRight: 8,
                  flexShrink: 0,
                  verticalAlign: 'middle',
                }}
              >
                <svg
                  width="13"
                  height="13"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                >
                  <rect x="3" y="7" width="18" height="13" rx="2" />
                  <path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
                  <circle
                    cx="9"
                    cy="14"
                    r="1.5"
                    fill="currentColor"
                    stroke="none"
                  />
                  <circle
                    cx="15"
                    cy="14"
                    r="1.5"
                    fill="currentColor"
                    stroke="none"
                  />
                </svg>
              </span>
              AI 助手
            </div>
            {/* 用户菜单：Sidebar 已移除用户区，顶部条右侧补入口 */}
            <UserMenu />
          </div>
          {sidebarVisible && (
            <button
              type="button"
              className={styles.hamburgerFixed}
              onClick={() => setSidebarVisible(false)}
              aria-label="关闭菜单"
            >
              <svg
                width="22"
                height="22"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
              >
                <line x1="18" y1="6" x2="6" y2="18" />
                <line x1="6" y1="6" x2="18" y2="18" />
              </svg>
            </button>
          )}

          <div className={styles.contentArea}>
            {/* ── 会话列表面板 260px（可折叠）── */}
            <div
              className={styles.convPanel}
              style={
                convCollapsed
                  ? { width: 0, minWidth: 0, borderRight: 'none' }
                  : undefined
              }
            >
              <div className={styles.convSearchWrap}>
                <div className={styles.convSearchBox}>
                  <SvgIcon width={17} height={17} strokeWidth={1.8}>
                    <circle cx="11" cy="11" r="7" />
                    <path d="m20 20-3.5-3.5" />
                  </SvgIcon>
                  <input
                    className={styles.convSearchInput}
                    type="text"
                    placeholder="搜索对话..."
                    value={convSearch}
                    onChange={(e) => setConvSearch(e.target.value)}
                  />
                </div>
              </div>
              <div className={styles.convList}>
                <button
                  type="button"
                  className={styles.convNewBtn}
                  onClick={newChat}
                >
                  {
                    <SvgIcon width={15} height={15} strokeWidth={1.8}>
                      <path d="M12 5v14M5 12h14" />
                    </SvgIcon>
                  }
                  新建对话
                </button>
                {(() => {
                  const groups = new Map<string, ConversationItem[]>();
                  for (const conv of sortedConvs) {
                    if (conv.isDraft) continue;
                    if (convSearch && !conv.label.includes(convSearch))
                      continue;
                    const group = conv.isPinned ? '置顶' : conv.group || '更早';
                    const list = groups.get(group) || [];
                    list.push(conv);
                    groups.set(group, list);
                  }
                  // 动态构建分组顺序：置顶 → 今天 → 昨天 → 7天内 → 30天内 → 其余按年月倒序
                  const staticOrder = _GROUP_ORDER.filter((g) => groups.has(g));
                  const yearMonths = [...groups.keys()]
                    .filter((k) => !_GROUP_ORDER.includes(k))
                    .sort((a, b) => b.localeCompare(a)); // 年月倒序（最新的在前）
                  const order = [...staticOrder, ...yearMonths];
                  return order.map((g) => (
                    <React.Fragment key={g}>
                      <div className={styles.convGroup}>{g}</div>
                      {groups.get(g)?.map((c) => {
                        const isAct =
                          c.key === activeKey ||
                          convRealIdRef.current.get(activeKey) === c.key;
                        const menuItems: MenuProps['items'] = [
                          {
                            key: 'pin',
                            label: c.isPinned ? '取消置顶' : '置顶',
                          },
                          { key: 'view', label: '查看' },
                          { key: 'export', label: '导出' },
                          { type: 'divider' },
                          { key: 'delete', label: '删除', danger: true },
                        ];
                        const onMenuClick: MenuProps['onClick'] = (e) => {
                          e.domEvent.stopPropagation();
                          if (e.key === 'pin') {
                            const newPinned = !c.isPinned;
                            setConvs((p) =>
                              p.map((x) =>
                                x.key === c.key
                                  ? { ...x, isPinned: newPinned }
                                  : x,
                              ),
                            );
                            updateConv(c.key, {
                              title: c.label,
                              is_pinned: newPinned,
                            }).catch(() => {});
                          } else if (e.key === 'view') {
                            setActiveKey(c.key);
                          } else if (e.key === 'export') {
                            exportConv(c.key, c.label);
                          } else if (e.key === 'delete') {
                            setDelTarget({ key: c.key, label: c.label });
                          }
                        };
                        return (
                          <div
                            key={c.key}
                            className={`${styles.convItemRow}${isAct ? ` ${styles.convItemRowActive}` : ''}`}
                          >
                            <button
                              type="button"
                              className={styles.convItem}
                              style={{ flex: 1, minWidth: 0 }}
                              onClick={() => setActiveKey(c.key)}
                            >
                              {renamingId === c.key ? (
                                <input
                                  value={renameValue}
                                  onChange={(e) =>
                                    setRenameValue(e.target.value)
                                  }
                                  onBlur={() => confirmRename(c.key)}
                                  onKeyDown={(e) => {
                                    if (e.key === 'Enter') confirmRename(c.key);
                                  }}
                                  onClick={(e) => e.stopPropagation()}
                                  style={{
                                    flex: 1,
                                    minWidth: 0,
                                    border: 'none',
                                    outline: 'none',
                                    background:
                                      'color-mix(in srgb, var(--db-primary) 6%, transparent)',
                                    color: 'var(--db-fg)',
                                    font: '14px inherit',
                                    padding: '2px 6px',
                                    borderRadius: 6,
                                  }}
                                />
                              ) : (
                                <span
                                  className={styles.convItem}
                                  onDoubleClick={(e) =>
                                    startRename(e as any, c.key, c.label)
                                  }
                                >
                                  {c.label}
                                </span>
                              )}
                            </button>
                            <Dropdown
                              menu={{ items: menuItems, onClick: onMenuClick }}
                              trigger={['click']}
                              placement="bottomRight"
                            >
                              <button
                                type="button"
                                onClick={(e) => e.stopPropagation()}
                                title="更多操作"
                              >
                                ⋯
                              </button>
                            </Dropdown>
                          </div>
                        );
                      })}
                    </React.Fragment>
                  ));
                })()}
              </div>
            </div>

            {/* ── 会话面板折叠把手：右缘居中，收起时面板归零、聊天区占满 ── */}
            <button
              type="button"
              className={styles.convToggle}
              onClick={() => setConvCollapsed((v) => !v)}
              aria-label={convCollapsed ? '展开会话列表' : '折叠会话列表'}
              title={convCollapsed ? '展开会话列表' : '折叠会话列表'}
            >
              <SvgIcon width={15} height={15} strokeWidth={1.8}>
                {convCollapsed ? (
                  <path d="m9 18 6-6-6-6" />
                ) : (
                  <path d="m15 18-6-6 6-6" />
                )}
              </SvgIcon>
            </button>

            <div
              style={{
                flex: 1,
                display: 'flex',
                flexDirection: 'column',
                minWidth: 0,
              }}
            >
              {/* ── 错误 / 消息 / 空状态 三态切换 ── */}
              {chatError ? (
                <div className={styles.emptyState}>
                  <svg
                    aria-hidden
                    className={styles.emptyIcon}
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  >
                    <path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" />
                    <line x1="12" y1="9" x2="12" y2="13" />
                    <line x1="12" y1="17" x2="12.01" y2="17" />
                  </svg>
                  <div className={styles.emptyTitle}>发送失败</div>
                  <div className={styles.emptyDesc}>
                    网络异常或服务暂不可用，请检查后端服务是否正常运行
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setChatError(false);
                      sendMsg(inputValue || '重试');
                    }}
                    style={{
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: 7,
                      height: 38,
                      padding: '0 16px',
                      border: '1px solid transparent',
                      borderRadius: 999,
                      background: 'var(--db-primary)',
                      color: 'var(--db-primary-fg)',
                      font: '500 13px/1 sans-serif',
                      cursor: 'pointer',
                      marginTop: 20,
                    }}
                  >
                    重新发送
                  </button>
                  <div className={styles.emptySpacer} />
                </div>
              ) : hasMsgs ? (
                <div className={styles.chatMessages} ref={chatScrollRef}>
                  {/* ── 消息列表：贴底跟随由外层滚动容器显式驱动（见上方 effect） ── */}
                  <Bubble.List items={items} role={ROLE} autoScroll />
                </div>
              ) : (
                <div className={styles.emptyState}>
                  <div
                    style={{
                      width: 72,
                      height: 72,
                      borderRadius: '50%',
                      background: 'linear-gradient(135deg,#1467e3,#557fff)',
                      display: 'grid',
                      placeItems: 'center',
                      color: '#fff',
                      marginBottom: 16,
                      boxShadow: '0 4px 20px rgba(20,103,227,.3)',
                    }}
                  >
                    <svg
                      width="38"
                      height="38"
                      viewBox="0 0 24 24"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="1.4"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    >
                      <rect x="3" y="7" width="18" height="13" rx="2" />
                      <path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
                      <circle
                        cx="9"
                        cy="13.5"
                        r="1.8"
                        fill="currentColor"
                        stroke="none"
                      />
                      <circle
                        cx="15"
                        cy="13.5"
                        r="1.8"
                        fill="currentColor"
                        stroke="none"
                      />
                    </svg>
                  </div>
                  <div
                    style={{
                      fontSize: 18,
                      fontWeight: 600,
                      color: 'var(--db-fg)',
                      marginBottom: 6,
                    }}
                  >
                    AI 助手
                  </div>
                  <div className={styles.emptyDesc}>
                    选择一个已有对话或创建新对话，开始与 AI 助手交流
                  </div>
                  <div className={styles.cardGrid}>
                    {CARDS.map((c) => (
                      <button
                        key={c.id}
                        type="button"
                        className={styles.suggestCard}
                        onClick={() => cardClick(c.prompt)}
                      >
                        <div className={styles.cardHeader}>
                          <div className={styles.cardIconWrap}>
                            {
                              <SvgIcon width={20} height={20} strokeWidth={1.8}>
                                {c.svg}
                              </SvgIcon>
                            }
                          </div>
                          <span className={styles.cardTitle}>{c.title}</span>
                        </div>
                        <div className={styles.cardDesc}>{c.desc}</div>
                      </button>
                    ))}
                  </div>
                  <div className={styles.emptySpacer} />
                </div>
              )}
              {/* ── 输入区：附件/技能/模型/发送 ── */}
              <div className={styles.composerWrap}>
                <div className={styles.composerInner}>
                  {/* ── 会话成本细条：预算启用（后端 budget 事件）才显示，每轮更新累计；
                       ≥80% 变色警示，超限禁止发送并提示 ── */}
                  {budgetBar && (
                    <div
                      style={{
                        display: 'flex',
                        justifyContent: 'flex-end',
                        alignItems: 'center',
                        gap: 6,
                        padding: '0 6px 6px',
                        fontSize: 12,
                        lineHeight: '18px',
                        color: budgetBar.over_limit
                          ? '#dc2626'
                          : budgetBar.warn
                            ? '#d97706'
                            : 'var(--db-muted-fg)',
                      }}
                    >
                      <span title="会话成本预算">
                        本会话 {fmtCost(budgetBar.used)} /{' '}
                        {fmtCost(budgetBar.limit)}
                      </span>
                      {budgetBar.over_limit ? (
                        <span title="本会话成本已达上限，发送将被拦截">
                          · 已超限
                        </span>
                      ) : budgetBar.warn ? (
                        <span title="本会话成本已用 ≥80%，请尽快收尾">
                          · 预算将尽
                        </span>
                      ) : null}
                    </div>
                  )}
                  <div className={styles.composer}>
                    {/* ── 已上传附件 chips ── */}
                    {uploadedFiles.length > 0 && (
                      <div
                        style={{
                          display: 'flex',
                          flexWrap: 'wrap',
                          gap: 6,
                          marginBottom: 8,
                        }}
                      >
                        {uploadedFiles.map((f, i) => (
                          <span
                            key={f.docId}
                            title={f.name}
                            onClick={() => openAttachment(f.docId)}
                            style={{
                              display: 'inline-flex',
                              alignItems: 'center',
                              gap: 6,
                              padding: '4px 6px 4px 10px',
                              borderRadius: 999,
                              background:
                                'color-mix(in srgb, var(--db-primary) 10%, transparent)',
                              border:
                                '1px solid color-mix(in srgb, var(--db-primary) 30%, var(--db-border))',
                              fontSize: 12,
                              color: 'var(--db-fg)',
                              lineHeight: '18px',
                              maxWidth: 280,
                              overflow: 'hidden',
                              textOverflow: 'ellipsis',
                              whiteSpace: 'nowrap',
                              cursor: f.docId ? 'pointer' : 'default',
                            }}
                          >
                            📎 {f.name}
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                removeUploadedFile(i);
                              }}
                              style={{
                                width: 18,
                                height: 18,
                                border: 0,
                                borderRadius: '50%',
                                background: 'var(--db-muted)',
                                color: 'var(--db-muted-fg)',
                                cursor: 'pointer',
                                display: 'grid',
                                placeItems: 'center',
                                fontSize: 12,
                                lineHeight: 1,
                                padding: 0,
                              }}
                              onMouseEnter={(e) => {
                                e.currentTarget.style.background = '#ef4444';
                                e.currentTarget.style.color = '#fff';
                              }}
                              onMouseLeave={(e) => {
                                e.currentTarget.style.background =
                                  'var(--db-muted)';
                                e.currentTarget.style.color =
                                  'var(--db-muted-fg)';
                              }}
                            >
                              ×
                            </button>
                          </span>
                        ))}
                      </div>
                    )}
                    {/* @技能名 补全 */}
                    {showMentions && skillList.length > 0 && (
                      <div
                        ref={mentionPanelRef}
                        style={{ position: 'relative', marginBottom: 8 }}
                      >
                        <div
                          style={{
                            position: 'absolute',
                            bottom: '100%',
                            left: 0,
                            background: '#fff',
                            border: '1px solid var(--db-border)',
                            borderRadius: 12,
                            boxShadow: '0 8px 24px rgba(14,17,21,0.12)',
                            zIndex: 50,
                            width: 340,
                            maxWidth: '100%',
                            maxHeight: 320,
                            overflowY: 'auto',
                            padding: 8,
                          }}
                        >
                          {skillList
                            .filter((s) => s.installed)
                            .filter(
                              (s) =>
                                !mentionFilter ||
                                s.name
                                  .toLowerCase()
                                  .includes(mentionFilter.toLowerCase()) ||
                                (s.description || '')
                                  .toLowerCase()
                                  .includes(mentionFilter.toLowerCase()),
                            )
                            .slice(0, 8)
                            .map((s) => (
                              <button
                                key={s.name}
                                type="button"
                                onClick={() => insertMention(s.name)}
                                style={{
                                  display: 'flex',
                                  alignItems: 'center',
                                  gap: 12,
                                  width: '100%',
                                  padding: '10px 12px',
                                  border: 0,
                                  borderRadius: 10,
                                  background: 'transparent',
                                  color: '#0e1115',
                                  font: '13px sans-serif',
                                  textAlign: 'left',
                                  cursor: 'pointer',
                                  transition: 'background .12s',
                                }}
                                onMouseEnter={(e) => {
                                  e.currentTarget.style.background = '#eff1f4';
                                }}
                                onMouseLeave={(e) => {
                                  e.currentTarget.style.background =
                                    'transparent';
                                }}
                              >
                                <span
                                  style={{
                                    width: 30,
                                    height: 30,
                                    borderRadius: 10,
                                    display: 'grid',
                                    placeItems: 'center',
                                    background:
                                      'linear-gradient(135deg, #557fff, #0043ad)',
                                    color: '#fff',
                                    fontSize: 14,
                                    fontWeight: 600,
                                    flexShrink: 0,
                                  }}
                                >
                                  {s.name[0]?.toUpperCase() || '?'}
                                </span>
                                <div style={{ flex: 1, minWidth: 0 }}>
                                  <div
                                    style={{
                                      fontWeight: 500,
                                      lineHeight: '20px',
                                    }}
                                  >
                                    @{s.name}
                                  </div>
                                  <div
                                    style={{
                                      fontSize: 11,
                                      lineHeight: '16px',
                                      color: '#7f8d9f',
                                      overflow: 'hidden',
                                      textOverflow: 'ellipsis',
                                      whiteSpace: 'nowrap',
                                    }}
                                  >
                                    {s.description || ''}
                                  </div>
                                </div>
                              </button>
                            ))}
                        </div>
                      </div>
                    )}
                    {mentionedSkills.length > 0 && (
                      <div
                        style={{
                          display: 'flex',
                          flexWrap: 'wrap',
                          gap: 6,
                          marginBottom: 8,
                        }}
                      >
                        {mentionedSkills.map((name) => (
                          <span
                            key={name}
                            style={{
                              display: 'inline-flex',
                              alignItems: 'center',
                              gap: 6,
                              padding: '4px 6px 4px 10px',
                              borderRadius: 999,
                              background:
                                'color-mix(in srgb, var(--db-primary) 12%, transparent)',
                              border:
                                '1px solid color-mix(in srgb, var(--db-primary) 30%, var(--db-border))',
                              fontSize: 12,
                              color: 'var(--db-fg)',
                              lineHeight: '18px',
                            }}
                          >
                            ⚡ @{name}
                            <button
                              type="button"
                              onClick={() => removeMentionedSkill(name)}
                              style={{
                                width: 18,
                                height: 18,
                                border: 0,
                                borderRadius: '50%',
                                background: 'var(--db-muted)',
                                color: 'var(--db-muted-fg)',
                                cursor: 'pointer',
                                display: 'grid',
                                placeItems: 'center',
                                fontSize: 12,
                                lineHeight: 1,
                                padding: 0,
                              }}
                              onMouseEnter={(e) => {
                                e.currentTarget.style.background = '#ef4444';
                                e.currentTarget.style.color = '#fff';
                              }}
                              onMouseLeave={(e) => {
                                e.currentTarget.style.background =
                                  'var(--db-muted)';
                                e.currentTarget.style.color =
                                  'var(--db-muted-fg)';
                              }}
                            >
                              ×
                            </button>
                          </span>
                        ))}
                      </div>
                    )}
                    <Sender
                      value={inputValue}
                      onChange={handleInputChange}
                      loading={isRequesting}
                      onSubmit={(c: string) => sendMsg(c)}
                      onCancel={abort}
                      placeholder="发消息给 AI 助手..."
                      autoSize={{ minRows: 2, maxRows: 8 }}
                      style={{ maxWidth: 940, width: '100%' }}
                      styles={{
                        root: {
                          border: 'none',
                          borderRadius: 0,
                          boxShadow: 'none',
                          background: 'transparent',
                        },
                        content: { paddingBlock: 0, paddingInline: 0 },
                        input: {
                          fontSize: 'inherit',
                          lineHeight: 'inherit',
                          border: 'none',
                          boxShadow: 'none',
                          padding: 0,
                          outline: 'none',
                        },
                        suffix: { display: 'none' },
                      }}
                    />
                    <div className={styles.composerTools}>
                      <input
                        type="file"
                        ref={fileInputRef}
                        onChange={handleUpload}
                        style={{ display: 'none' }}
                        accept=".pdf,.txt,.md,.doc,.docx,.csv,.xls,.xlsx,.json,.py,.js,.ts,.tsx,.yaml,.yml"
                      />
                      <button
                        type="button"
                        className={styles.chipRound}
                        onClick={() => fileInputRef.current?.click()}
                        title="上传附件"
                        disabled={uploading}
                      >
                        {uploading ? (
                          '...'
                        ) : (
                          <SvgIcon width={16} height={16} strokeWidth={1.8}>
                            <path d="M12 5v14M5 12h14" />
                          </SvgIcon>
                        )}
                      </button>
                      <button
                        type="button"
                        ref={mentionTriggerRef}
                        className={styles.chip}
                        onClick={() => {
                          setMentionFilter('');
                          setShowMentions((prev) => !prev);
                        }}
                        title="@调用技能"
                        style={{
                          cursor: 'pointer',
                          display: 'inline-flex',
                          alignItems: 'center',
                          gap: 4,
                        }}
                      >
                        @技能
                      </button>
                      <div style={{ flex: 1 }} />
                      {/* v4-flash 默认档常驻：列表接口缺项/延迟时 value 始终有对应 option；
                          其余模型（含 v4-pro）从 API 返回去重后追加。弹层走局部主题：
                          深色下 darkAlgorithm（页面无全局暗色算法，--db-* 染不到 portal 弹层）。 */}
                      <ConfigProvider
                        theme={
                          isDark ? MODEL_SELECT_THEME_DARK : MODEL_SELECT_THEME
                        }
                      >
                        <Select
                          className={styles.modelSelect}
                          variant="borderless"
                          value={selectedModel}
                          onChange={(v) => chooseModel(String(v))}
                          title="切换模型"
                          popupMatchSelectWidth={340}
                          listHeight={320}
                          classNames={{
                            popup: { root: styles.modelSelectPopup },
                          }}
                          options={modelOptions}
                          optionRender={(option) => {
                            // 富化下拉行：渐变徽标（provider 首字母）+ 模型名 + provider·上下文副标题；
                            // 触发器显示的是纯文本 label，不受这里影响。
                            const d = option.data as {
                              label?: string;
                              provider?: string;
                              ctx?: number;
                            };
                            const provider = d?.provider ?? 'deepseek';
                            const ctx =
                              typeof d?.ctx === 'number' && d.ctx > 0
                                ? d.ctx >= 1024
                                  ? `${Math.round(d.ctx / 1024)}K`
                                  : `${d.ctx}`
                                : '';
                            const subtitle = ctx
                              ? `${provider} · ${ctx} 上下文`
                              : provider;
                            return (
                              <span
                                style={{
                                  display: 'inline-flex',
                                  alignItems: 'center',
                                  gap: 10,
                                }}
                              >
                                <span
                                  style={{
                                    width: 30,
                                    height: 30,
                                    flexShrink: 0,
                                    borderRadius: 10,
                                    display: 'inline-flex',
                                    alignItems: 'center',
                                    justifyContent: 'center',
                                    background:
                                      'linear-gradient(135deg,#557fff,#0043ad)',
                                    color: '#fff',
                                    fontSize: 14,
                                    fontWeight: 600,
                                  }}
                                >
                                  {provider[0].toUpperCase()}
                                </span>
                                <span
                                  style={{
                                    display: 'flex',
                                    flexDirection: 'column',
                                  }}
                                >
                                  <span
                                    style={{
                                      fontSize: 13,
                                      fontWeight: 500,
                                      lineHeight: '20px',
                                      color: isDark ? '#eff1f4' : '#0e1115',
                                    }}
                                  >
                                    {d?.label ?? ''}
                                  </span>
                                  <span
                                    style={{
                                      fontSize: 11,
                                      lineHeight: '16px',
                                      color: isDark ? '#9aa7b8' : '#7f8d9f',
                                    }}
                                  >
                                    {subtitle}
                                  </span>
                                </span>
                              </span>
                            );
                          }}
                        />
                      </ConfigProvider>
                      {isRequesting ? (
                        <button
                          type="button"
                          className={styles.chipRound}
                          onClick={abort}
                          title="停止"
                        >
                          {
                            <SvgIcon width={16} height={16} strokeWidth={1.8}>
                              <rect
                                x="6"
                                y="6"
                                width="12"
                                height="12"
                                rx="2"
                                fill="currentColor"
                                stroke="none"
                              />
                            </SvgIcon>
                          }
                        </button>
                      ) : (
                        <button
                          type="button"
                          onClick={() => {
                            if (inputValue.trim()) sendMsg(inputValue);
                          }}
                          disabled={!inputValue.trim()}
                          className={styles.chipRound}
                          style={{
                            background: inputValue.trim()
                              ? 'var(--db-primary)'
                              : 'var(--db-muted)',
                            color: inputValue.trim()
                              ? 'var(--db-primary-fg)'
                              : 'var(--db-muted-fg)',
                            borderColor: inputValue.trim()
                              ? 'var(--db-primary)'
                              : 'var(--db-border)',
                          }}
                        >
                          {
                            <SvgIcon width={16} height={16} strokeWidth={1.8}>
                              <line x1="22" y1="2" x2="11" y2="13" />
                              <polygon points="22 2 15 22 11 13 2 9 22 2" />
                            </SvgIcon>
                          }
                        </button>
                      )}
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
      {/* ── 删除确认弹窗 ── */}
      {delTarget && (
        <ModalShell
          open
          onClose={() => setDelTarget(null)}
          title="确认删除"
          width={400}
          noClose
          footer={
            <div
              style={{
                display: 'flex',
                justifyContent: 'center',
                gap: 10,
                width: '100%',
              }}
            >
              <button
                type="button"
                className={styles.dmBtnCancel}
                onClick={() => setDelTarget(null)}
              >
                取消
              </button>
              <button
                type="button"
                className={styles.dmBtnDel}
                onClick={() => {
                  delConv(delTarget.key);
                  setDelTarget(null);
                }}
              >
                确认删除
              </button>
            </div>
          }
        >
          <div
            style={{
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
            }}
          >
            <div className={styles.dmIcon}>
              <svg
                width="24"
                height="24"
                viewBox="0 0 24 24"
                fill="none"
                stroke="#ef4444"
                strokeWidth="1.5"
                strokeLinecap="round"
                strokeLinejoin="round"
              >
                <path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z" />
                <line x1="12" y1="9" x2="12" y2="13" />
                <line x1="12" y1="17" x2="12.01" y2="17" />
              </svg>
            </div>
            <p
              className={styles.dmDesc}
              style={{ margin: '16px 0 0', textAlign: 'center' }}
            >
              确定要删除「{delTarget.label}」吗？此操作不可撤销。
            </p>
          </div>
        </ModalShell>
      )}
      {/* 技能变量填写 Modal：@ 技能含启用变量时发送前弹出 */}
      {varModal && (
        <Modal
          open
          title="填写技能变量"
          okText="确定发送"
          cancelText="取消"
          onCancel={() => setVarModal(null)}
          onOk={async () => {
            const values = (await varForm.validateFields()) as Record<
              string,
              Record<string, string>
            >;
            const skillVars: Record<string, Record<string, string>> = {};
            for (const n of varModal.skillNames) {
              skillVars[n] = values[`vars_${n}`] || {};
            }
            const content = varModal.content;
            setVarModal(null);
            sendMsg(content, skillVars);
          }}
        >
          <Form form={varForm} layout="vertical">
            {varModal.skillNames.map((n) => {
              const skill = skillList.find((s) => s.name === n);
              const vars = (skill?.variables || []).filter((v) => v.enabled);
              return (
                <React.Fragment key={n}>
                  <div style={{ fontWeight: 600, margin: '8px 0 4px' }}>
                    @{n}
                  </div>
                  {vars.map((v) => (
                    <Form.Item
                      key={v.name}
                      name={[`vars_${n}`, v.name]}
                      label={v.name}
                      rules={[
                        { required: true, message: `请填写「${v.name}」` },
                      ]}
                    >
                      <Input placeholder={`请输入${v.name}`} />
                    </Form.Item>
                  ))}
                </React.Fragment>
              );
            })}
          </Form>
        </Modal>
      )}
    </div>
  );
};
export default ChatbotPage;
