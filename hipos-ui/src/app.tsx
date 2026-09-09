import type { Settings as LayoutSettings } from '@ant-design/pro-components';
import type { RequestConfig } from '@umijs/max';
import { history } from '@umijs/max';
import { App } from 'antd';
import dayjs from 'dayjs';
import relativeTime from 'dayjs/plugin/relativeTime';
import React, { useEffect, useRef, useState } from 'react';

// Initialize dayjs plugins globally
dayjs.extend(relativeTime);

import { ErrorBoundary, OfflineBanner } from '@/components';
import { currentUser as queryCurrentUser } from '@/services/ant-design-pro/api';
import defaultSettings from '../config/defaultSettings';
import { setMessageApi, setNotificationApi } from './infra/antd-static';
import { getSentryDSN, initSentry } from './infra/sentry';
import { fetchSettings } from './pages/settings/service';
import { errorConfig } from './requestErrorConfig';

const loginPath = '/user/login';

/**
 * @see https://umijs.org/docs/api/runtime-config#getinitialstate
 * */
export async function getInitialState(): Promise<{
  settings?: Partial<LayoutSettings>;
  currentUser?: API.CurrentUser;
  mustChangePassword?: boolean;
  loading?: boolean;
  fetchUserInfo?: () => Promise<API.CurrentUser | undefined>;
  settingDrawerOpen?: boolean;
  appName?: string;
}> {
  const fetchUserInfo = async () => {
    try {
      const msg = await queryCurrentUser({
        skipErrorHandler: true,
      });
      return msg.data;
    } catch (_error) {
      const { pathname, search, hash } = history.location;
      history.replace(
        `${loginPath}?redirect=${encodeURIComponent(pathname + search + hash)}`,
      );
    }
    return undefined;
  };
  // 应用名只读一次，且在确认登录后才拉：GET /settings 是需认证接口，
  // 未登录（过期/无令牌）时发起必然 401（控制台噪声）；各消费方已有
  // `?? 'Hipos AI'` 兜底，未登录一律走默认名即可。
  const loadAppName = async (): Promise<string | undefined> => {
    try {
      const settings = await fetchSettings({ skipErrorHandler: true });
      return settings.app_name || 'Hipos AI';
    } catch {
      // 已认证后仍失败（极少）：不阻塞启动，返回 undefined 走消费方默认名
      return undefined;
    }
  };
  // 如果不是登录页面，执行
  const { location } = history;
  if (
    ![loginPath, '/user/register', '/user/register-result'].includes(
      location.pathname,
    )
  ) {
    const currentUser = await fetchUserInfo();
    // /api/currentUser 返回 must_change_password（交付强制首登改密）；
    // CurrentUser 为 auto-gen 模板类型无此字段，单点断言提取供 UserMenu 引导弹窗
    const mustChangePassword = Boolean(
      (currentUser as { must_change_password?: boolean } | undefined)
        ?.must_change_password,
    );
    return {
      fetchUserInfo,
      currentUser,
      mustChangePassword,
      settings: defaultSettings as Partial<LayoutSettings>,
      settingDrawerOpen: false,
      // 仅认证成功才读真实品牌名；未登录返回 undefined → 消费方兜底 'Hipos AI'
      appName: currentUser ? await loadAppName() : undefined,
    };
  }
  return {
    fetchUserInfo,
    settings: defaultSettings as Partial<LayoutSettings>,
    settingDrawerOpen: false,
  };
}

/**
 * @name request 配置，可以配置错误处理
 * 它基于 axios 提供了一套统一的网络请求和错误处理方案。
 * @doc https://umijs.org/docs/max/request#配置
 */
export const request: RequestConfig = {
  // dev 走 Umi 代理（/api/ → localhost:8500）；生产同域走 Nginx 反代 /api/ → 后端
  baseURL: '',
  ...errorConfig,
};

/**
 * @name locale 运行时配置
 * 消除 Umi 告警：浏览器语言（如 zh/en，无地区后缀）不在 locales 目录（zh-CN/en-US）
 * 时精确匹配失败。手动切换（umi_locale）优先；未切换则把浏览器语言规范化到存在的键。
 */
export const locale = {
  getLocale: () => {
    const stored = localStorage.getItem('umi_locale');
    if (stored === 'zh-CN' || stored === 'en-US') return stored;
    const nav = typeof navigator !== 'undefined' ? navigator.language : '';
    return nav.toLowerCase().startsWith('en') ? 'en-US' : 'zh-CN';
  },
};

function AntdHolder({ children }: { children: React.ReactNode }) {
  // antd v6: 将 message/notification 实例注入全局持有者，
  // 解决 requestErrorConfig 等非组件代码中静态 API 的 context 警告.
  const staticFunc = App.useApp();
  useEffect(() => {
    setMessageApi(staticFunc.message);
    setNotificationApi(staticFunc.notification);
  }, [staticFunc]);
  return <>{children}</>;
}

function SentryErrorFallback() {
  return (
    <ErrorBoundary>
      <div />
    </ErrorBoundary>
  );
}

function SentryWrapper({ children }: { children: React.ReactNode }) {
  const sentryDSN = getSentryDSN();
  const [SentryErrorBoundary, setSentryErrorBoundary] =
    useState<React.ElementType<{
      children: React.ReactNode;
      fallback: React.ReactNode;
    }> | null>(null);
  const initCalled = useRef(false);

  useEffect(() => {
    if (initCalled.current) return;
    initCalled.current = true;
    initSentry();
    if (sentryDSN) {
      import('@sentry/react').then((mod) => {
        setSentryErrorBoundary(() => mod.ErrorBoundary as React.ElementType);
      });
    }
  }, [sentryDSN]);

  if (SentryErrorBoundary && sentryDSN) {
    return (
      <SentryErrorBoundary fallback={<SentryErrorFallback />}>
        {children}
      </SentryErrorBoundary>
    );
  }

  return <>{children}</>;
}

export function rootContainer(container: React.ReactNode) {
  return (
    <AntdHolder>
      <SentryWrapper>
        <OfflineBanner />
        <ErrorBoundary>{container}</ErrorBoundary>
      </SentryWrapper>
    </AntdHolder>
  );
}
