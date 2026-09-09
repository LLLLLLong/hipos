/**
 * 环境变量运行时读取.
 *
 * 优先级: window.__ENV__ (Nginx 注入) > process.env (构建时) > 默认值.
 */
interface hiposEnv {
  API_BASE: string;
  SENTRY_DSN: string;
  APP_ENV: string;
  COMMIT_HASH: string;
  APP_VERSION: string;
}

declare global {
  interface Window {
    __ENV__?: Partial<hiposEnv>;
  }
}

function read(key: string, fallback: string): string {
  // 1) Nginx 运行时注入
  if (typeof window !== 'undefined' && window.__ENV__) {
    const val = window.__ENV__[key as keyof hiposEnv];
    if (val && val !== `__${key}__`) return val;  // 过滤模板占位符
  }
  // 2) 构建时 define 注入（config.ts define 注入无前缀键）
  if (typeof process !== 'undefined' && (process.env as Record<string, string>)[key]) {
    return (process.env as Record<string, string>)[key] ?? fallback;
  }
  // 3) 默认值
  return fallback;
}

export const ENV = {
  get apiBase() { return read('API_BASE', 'http://localhost:8500'); },
  get sentryDSN() { return read('SENTRY_DSN', ''); },
  get appEnv() { return read('APP_ENV', 'development'); },
  get commitHash() { return read('COMMIT_HASH', ''); },
  get appVersion() { return read('APP_VERSION', ''); },
  get isProduction() { return this.appEnv === 'production'; },
  get isStaging() { return this.appEnv === 'staging'; },
  get isDevelopment() { return this.appEnv === 'development'; },
};
