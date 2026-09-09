/**
 * 侧边栏图标注册表 —— key 与 menus 表 icon 列一一对应，SVG path 片段原样迁移自旧 NAV。
 * 菜单管理页也复用此注册表做图标下拉预览。
 */

import {
  AimOutlined,
  ApiOutlined,
  AppstoreOutlined,
  BarChartOutlined,
  BellOutlined,
  BookOutlined,
  BugOutlined,
  BuildOutlined,
  BulbOutlined,
  CloudOutlined,
  CloudServerOutlined,
  CodeOutlined,
  DatabaseOutlined,
  DeploymentUnitOutlined,
  DotChartOutlined,
  EditOutlined,
  ExperimentOutlined,
  FileAddOutlined,
  FileSearchOutlined,
  FilterOutlined,
  FireOutlined,
  FlagOutlined,
  FolderOpenOutlined,
  ForkOutlined,
  FundOutlined,
  GlobalOutlined,
  HomeOutlined,
  InboxOutlined,
  KeyOutlined,
  LaptopOutlined,
  LineChartOutlined,
  LinkOutlined,
  LockOutlined,
  MailOutlined,
  MessageOutlined,
  PieChartOutlined,
  ProfileOutlined,
  ProjectOutlined,
  PushpinOutlined,
  RobotOutlined,
  RocketOutlined,
  SafetyCertificateOutlined,
  ScheduleOutlined,
  SearchOutlined,
  SendOutlined,
} from '@ant-design/icons';
import React, { Fragment } from 'react';

export const MENU_ICONS: Record<string, React.ReactElement> = {
  dashboard: (
    <>
      <rect x="3" y="3" width="7" height="7" rx="1" />
      <rect x="14" y="3" width="7" height="7" rx="1" />
      <rect x="3" y="14" width="7" height="7" rx="1" />
      <rect x="14" y="14" width="7" height="7" rx="1" />
    </>
  ),
  usage: (
    <>
      {/* 用量柱状：左短中长右短，与 dashboard 四宫格/审计叹号区分 */}
      <line x1="6" y1="20" x2="6" y2="14" />
      <line x1="12" y1="20" x2="12" y2="6" />
      <line x1="18" y1="20" x2="18" y2="11" />
    </>
  ),
  doctor: <path d="M3 12h4l2-6 4 12 2-6h6" />,
  chat: <path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-5A8 8 0 1 1 21 12Z" />,
  workflow: (
    <>
      {/* 上游节点 → 拐弯连线 → 下游节点，表达流程编排（与 dashboard 四宫格区分） */}
      <rect x="3" y="3" width="8" height="8" rx="1" />
      <path d="M7 11v4a2 2 0 0 0 2 2h4" />
      <rect x="13" y="13" width="8" height="8" rx="1" />
    </>
  ),
  connectors: (
    <>
      <path d="M12 22v-5" />
      <path d="M9 8V2" />
      <path d="M15 8V2" />
      <path d="M18 8v5a4 4 0 0 1-4 4h-4a4 4 0 0 1-4-4V8Z" />
    </>
  ),
  agents: (
    <>
      <circle cx="12" cy="12" r="10" />
      <polygon
        points="10 8 16 12 10 16 10 8"
        fill="currentColor"
        stroke="none"
      />
    </>
  ),
  skills: (
    <>
      <path d="M12 3 4 7v10l8 4 8-4V7l-8-4Z" />
      <path d="M12 3v18" />
      <path d="M4 7l8 4 8-4" />
    </>
  ),
  documents: (
    <>
      <path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z" />
      <path d="M14 2v4a2 2 0 0 0 2 2h4" />
    </>
  ),
  prompts: (
    <>
      <path d="M12 20h9" />
      <path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z" />
    </>
  ),
  models: <path d="M4 5h16l-6 7v5l-4 2v-7L4 5Z" />,
  users: (
    <>
      <path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2" />
      <circle cx="12" cy="7" r="4" />
    </>
  ),
  permissions: <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z" />,
  audit: (
    <>
      <circle cx="12" cy="12" r="10" />
      <line x1="12" y1="8" x2="12" y2="12" />
      <line x1="12" y1="16" x2="12.01" y2="16" />
    </>
  ),
  settings: (
    <>
      <circle cx="12" cy="12" r="3" />
      <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z" />
    </>
  ),
  menus: (
    <>
      <line x1="8" y1="6" x2="21" y2="6" />
      <line x1="8" y1="12" x2="21" y2="12" />
      <line x1="8" y1="18" x2="21" y2="18" />
      <line x1="3" y1="6" x2="3.01" y2="6" />
      <line x1="3" y1="12" x2="3.01" y2="12" />
      <line x1="3" y1="18" x2="3.01" y2="18" />
    </>
  ),
  /* ── antd Outline 扩充（key=去掉 Outlined 的组件名，风格与上方手写线框一致）── */
  Aim: <AimOutlined />,
  Api: <ApiOutlined />,
  Appstore: <AppstoreOutlined />,
  BarChart: <BarChartOutlined />,
  Bell: <BellOutlined />,
  Book: <BookOutlined />,
  Bug: <BugOutlined />,
  Build: <BuildOutlined />,
  Bulb: <BulbOutlined />,
  Cloud: <CloudOutlined />,
  CloudServer: <CloudServerOutlined />,
  Code: <CodeOutlined />,
  Database: <DatabaseOutlined />,
  DeploymentUnit: <DeploymentUnitOutlined />,
  DotChart: <DotChartOutlined />,
  Edit: <EditOutlined />,
  Experiment: <ExperimentOutlined />,
  FileAdd: <FileAddOutlined />,
  FileSearch: <FileSearchOutlined />,
  Filter: <FilterOutlined />,
  Fire: <FireOutlined />,
  Flag: <FlagOutlined />,
  FolderOpen: <FolderOpenOutlined />,
  Fork: <ForkOutlined />,
  Fund: <FundOutlined />,
  Global: <GlobalOutlined />,
  Home: <HomeOutlined />,
  Inbox: <InboxOutlined />,
  Key: <KeyOutlined />,
  Laptop: <LaptopOutlined />,
  LineChart: <LineChartOutlined />,
  Link: <LinkOutlined />,
  Lock: <LockOutlined />,
  Mail: <MailOutlined />,
  Message: <MessageOutlined />,
  PieChart: <PieChartOutlined />,
  Profile: <ProfileOutlined />,
  Project: <ProjectOutlined />,
  Pushpin: <PushpinOutlined />,
  Robot: <RobotOutlined />,
  Rocket: <RocketOutlined />,
  SafetyCertificate: <SafetyCertificateOutlined />,
  Schedule: <ScheduleOutlined />,
  Search: <SearchOutlined />,
  Send: <SendOutlined />,
};

/**
 * 统一渲染菜单图标（Sidebar / 菜单管理共用）。
 * 手写条目是 path/rect 片段（24 viewBox 线框），需包一层 svg 赋予 viewBox/stroke；
 * antd 条目是自含 viewBox(1024) 的完整 svg，不能二次包装（会嵌套 svg 导致图形消失），
 * 其 width/height 为 1em，用 fontSize 控尺寸、currentColor 承色。
 */
export function renderIcon(key: string, size: number): React.ReactNode {
  const el = MENU_ICONS[key] ?? MENU_ICONS.dashboard;
  if (typeof el.type !== 'string' && el.type !== Fragment) {
    return React.createElement(el.type as React.ElementType, {
      style: { fontSize: size, lineHeight: 0, display: 'inline-block' },
    });
  }
  return (
    <svg
      aria-hidden
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.7}
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {el}
    </svg>
  );
}
