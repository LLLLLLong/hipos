/**
 * Sentry 错误监控 —— 生产环境启用。
 *
 * 开发环境：SENTRY_DSN 未设置时静默降级，不影响本地开发。
 * 生产环境：设置 SENTRY_DSN 环境变量即可启用。
 *
 * 前端通过 Umi define 配置注入 process.env.SENTRY_DSN，
 * 与后端 .env 中的 SENTRY_DSN 保持一致。
 */

import type { BrowserOptions } from '@sentry/react';
import { ENV } from './env';

/** 优先 runtime env，回退 build-time env */
const SENTRY_DSN = ENV.sentryDSN || process.env.SENTRY_DSN;

let sentryReady = false;

export function getSentryDSN(): string | undefined {
  return SENTRY_DSN;
}

export function isSentryReady(): boolean {
  return sentryReady;
}

/**
 * 异步初始化 Sentry —— 仅在 SENTRY_DSN 存在时加载 SDK。
 * 开发环境无 DSN 时零开销，不会打入 sentry bundle。
 */
export async function initSentry(): Promise<void> {
  if (!SENTRY_DSN) {
    return;
  }

  try {
    const { init } = await import('@sentry/react');

    const options: BrowserOptions = {
      dsn: SENTRY_DSN,
      environment: process.env.NODE_ENV || 'production',
      tracesSampleRate: process.env.NODE_ENV === 'production' ? 0.1 : 0,
      replaysSessionSampleRate: 0,
      replaysOnErrorSampleRate: 0,
      // 过滤本地开发环境的错误
      beforeSend(event) {
        if (process.env.NODE_ENV === 'development') {
          return null;
        }
        return event;
      },
    };

    init(options);
    sentryReady = true;
  } catch {
    // sentry SDK 加载失败时静默降级
  }
}

/**
 * 安全上报异常 —— sentry 不可用时静默降级。
 * 用于在 catch 块或全局错误回调中手动上报。
 */
export async function captureException(
  error: Error,
  context?: Record<string, unknown>,
): Promise<void> {
  try {
    const { captureException: sentryCapture } = await import('@sentry/react');
    sentryCapture(error, { extra: context });
  } catch {
    // sentry 不可用时静默降级
  }
}
