/**
 * 登录页 —— 账号密码登录 + 记住登录。
 * 路由: /login
 */
import { Helmet, history, useModel } from '@umijs/max';
import { Alert, App } from 'antd';
import { createStyles } from 'antd-style';
import React, { startTransition, useState } from 'react';
import { login } from '@/services/ant-design-pro/api';
import { FormTokens } from '@/styles/form-tokens';

/**
 * 校验 redirect 参数防开放重定向：仅允许同源以 '/' 开头的相对路径，否则回退首页。
 */
const getSafeRedirectUrl = (redirect: string | null): string => {
  if (!redirect?.startsWith('/')) return '/';

  if (redirect.startsWith('//')) return '/';

  try {
    const parsed = new URL(redirect, window.location.origin);
    if (parsed.origin !== window.location.origin) return '/';
    return `${parsed.pathname}${parsed.search}${parsed.hash}`;
  } catch {
    return '/';
  }
};

const LoginMessage: React.FC<{
  content: string;
}> = ({ content }) => {
  return (
    <Alert style={{ marginTop: 20 }} title={content} type="error" showIcon />
  );
};

const useStyles = createStyles(({ token, css }) => {
  return {
    /** Sets CSS custom properties derived from antd theme tokens.
     *  All child elements reference these vars so the design adapts to
     *  light/dark mode without per-element token interpolation. */
    root: css`
      --login-bg: ${token.colorBgLayout};
      --login-fg: ${token.colorText};
      --login-card-bg: ${token.colorBgContainer};
      --login-primary: ${token.colorPrimary};
      --login-primary-fg: #ffffff;
      --login-border: ${token.colorBorderSecondary};
      --login-muted-fg: ${token.colorTextTertiary};
      --login-muted: ${token.colorFillSecondary};
      --login-chart-4: #0043ad;
      --login-font-sans: ${token.fontFamily};
    `,

    loginPage: css`
      min-height: 100vh;
      display: grid;
      place-items: center;
      position: relative;
      overflow: hidden;
      background: var(--login-bg);
      margin: 0;
      padding: 0;

      @media(max-width: 860px) {
        padding: 16px;
      }
    `,

    /** Shared base for both decorative background blurs. */
    bgDecor: css`
      position: absolute;
      border-radius: 50%;
      pointer-events: none;
      filter: blur(60px);
    `,

    bgDecorTopRight: css`
      width: 400px;
      height: 400px;
      top: -80px;
      right: -60px;
      background: radial-gradient(
        circle,
        color-mix(in srgb, var(--login-primary) 8%, transparent),
        transparent 70%
      );
    `,

    bgDecorBottomLeft: css`
      width: 300px;
      height: 300px;
      bottom: -60px;
      left: -40px;
      background: radial-gradient(
        circle,
        color-mix(in srgb, var(--login-chart-4) 6%, transparent),
        transparent 70%
      );
    `,

    card: css`
      position: relative;
      width: min(400px, calc(100vw - 32px));
      border: 1px solid var(--login-border);
      border-radius: 19.2px;
      background: var(--login-card-bg);
      padding: 40px 36px 32px;
      box-shadow: 0 1px 3px
        color-mix(in srgb, var(--login-fg) 5%, transparent);
    `,

    logo: css`
      width: 48px;
      height: 48px;
      margin: 0 auto 24px;
      border-radius: 14px;
      background: linear-gradient(
        135deg,
        var(--login-primary),
        var(--login-chart-4)
      );
      display: grid;
      place-items: center;
    `,

    logoLetter: css`
      font-size: 24px;
      font-weight: 700;
      color: var(--login-primary-fg);
      line-height: 1;
    `,

    title: css`
      margin: 0;
      font-size: 22px;
      font-weight: 600;
      text-align: center;
      color: var(--login-fg);
      line-height: 1.3;
    `,

    subtitle: css`
      margin: 6px 0 0;
      font-size: 14px;
      text-align: center;
      color: var(--login-muted-fg);
      line-height: 1.4;
    `,

    form: css`
      margin-top: 28px;
      display: flex;
      flex-direction: column;
      gap: 18px;
    `,

    field: css`
      display: flex;
      flex-direction: column;
    `,

    fieldLabel: css`
      font-size: ${FormTokens.labelSize};
      font-weight: ${FormTokens.labelWeight};
      color: var(--login-fg);
      margin-bottom: ${FormTokens.labelMarginBottom};
      line-height: 1;
    `,

    fieldInput: css`
      width: 100%;
      height: ${FormTokens.inputHeight};
      border: 1px solid var(--login-border);
      border-radius: ${FormTokens.inputRadius};
      padding: 0 16px;
      font-size: ${FormTokens.inputFont};
      font-family: var(--login-font-sans);
      color: var(--login-fg);
      background: var(--login-bg);
      outline: none;
      transition: border-color 0.16s, box-shadow 0.16s;

      &::placeholder {
        color: var(--login-muted-fg);
      }

      &:hover:not(:focus):not(:disabled) {
        border-color: color-mix(in srgb, var(--login-primary) 40%, var(--login-border));
        background: color-mix(in srgb, var(--login-primary) 2%, var(--login-bg));
      }

      &:disabled {
        background: var(--login-muted);
        opacity: 0.5;
        cursor: not-allowed;
      }

      &:focus {
        border-color: var(--login-primary);
        box-shadow: 0 0 0 3px
          color-mix(in srgb, var(--login-primary) 18%, transparent);
      }
    `,

    /** Row containing "remember me" checkbox and "forgot password" link. */
    actionRow: css`
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-top: 4px;
    `,

    /** Custom checkbox: hides native input, renders a styled indicator span.
     *  The [data-checkmark] attribute selector avoids global class conflicts
     *  while staying scoped under the parent hashed class. */
    rememberLabel: css`
      display: flex;
      align-items: center;
      gap: 7px;
      font-size: 14px;
      color: var(--login-muted-fg);
      cursor: pointer;
      user-select: none;

      input[type='checkbox'] {
        position: absolute;
        opacity: 0;
        width: 0;
        height: 0;
      }

      [data-checkmark] {
        width: 16px;
        height: 16px;
        border: 1px solid var(--login-border);
        border-radius: 4px;
        background: var(--login-bg);
        display: grid;
        place-items: center;
        flex-shrink: 0;
        transition: background 0.14s, border-color 0.14s;

        &::after {
          content: '';
          display: none;
          width: 9px;
          height: 9px;
          border-radius: 2px;
          background: var(--login-primary);
        }
      }

      input[type='checkbox']:checked ~ [data-checkmark] {
        border-color: var(--login-primary);
        background: color-mix(
          in srgb,
          var(--login-primary) 10%,
          var(--login-bg)
        );

        &::after {
          display: block;
        }
      }
    `,

    link: css`
      font-size: 14px;
      color: var(--login-primary);
      text-decoration: none;
      cursor: pointer;
      transition: opacity 0.14s;

      &:hover {
        opacity: 0.85;
      }
    `,

    primaryButton: css`
      width: 100%;
      height: 40px;
      border: none;
      border-radius: 10px;
      background: var(--login-primary);
      color: var(--login-primary-fg);
      font-size: 16px;
      font-weight: 500;
      font-family: var(--login-font-sans);
      cursor: pointer;
      margin-top: 24px;
      transition: opacity 0.14s;

      &:hover {
        opacity: 0.9;
      }

      &:active {
        opacity: 0.8;
      }
    `,

    footerText: css`
      margin: 32px 0 0;
      font-size: 14px;
      color: var(--login-muted-fg);
      text-align: center;
      line-height: 1;
    `,
  };
});

const Login: React.FC = () => {
  const [userLoginState, setUserLoginState] = useState<API.LoginResult>({});
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [rememberMe, setRememberMe] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [loginDark, setLoginDark] = useState(
    () => localStorage.getItem('hipos-theme') === 'dark',
  );
  const toggleLoginTheme = () => {
    const newDark = !loginDark;
    setLoginDark(newDark);
    localStorage.setItem('hipos-theme', newDark ? 'dark' : 'light');
  };

  const { initialState, setInitialState } = useModel('@@initialState');
  const { styles } = useStyles();
  const { message } = App.useApp();

  /** 登录成功后拉取当前用户信息写入全局 initialState；startTransition 避免阻塞首帧渲染。 */
  const fetchUserInfo = async () => {
    const userInfo = await initialState?.fetchUserInfo?.();
    if (userInfo) {
      startTransition(() => {
        setInitialState((prevState) => ({
          ...prevState,
          currentUser: userInfo,
        }));
      });
    }
  };

  /** 提交登录：成功后拉取用户信息并按 redirect 参数跳转（防开放重定向），失败展示对应错误。 */
  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setSubmitting(true);
    try {
      const loginPayload: API.LoginParams & { remember: boolean } = {
        username: email,
        password,
        type: 'account',
        remember: rememberMe,
      };
      const loginResult = await login(loginPayload);

      if (loginResult.status === 'ok') {
        const successMessage = '登录成功！';
        message.success(successMessage);
        await fetchUserInfo();
        const urlParams = new URL(window.location.href).searchParams;
        const redirectUrl = getSafeRedirectUrl(urlParams.get('redirect'));
        window.location.href = redirectUrl;
        return;
      }

      setUserLoginState(loginResult);
    } catch {
      const failureMessage = '登录失败，请重试！';
      message.error(failureMessage);
    } finally {
      setSubmitting(false);
    }
  };

  const { status, type: loginType } = userLoginState;

  return (
    <div
      className={styles.root}
      style={
        loginDark
          ? ({
              '--login-bg': '#0e1115',
              '--login-fg': '#eff1f4',
              '--login-card-bg': '#0e1115',
              '--login-primary': '#1467e3',
              '--login-primary-fg': '#fff',
              '--login-border': '#333942',
              '--login-muted-fg': '#afbbcb',
              '--login-muted': '#161a20',
              '--login-chart-4': '#1d4ed8',
            } as React.CSSProperties)
          : {}
      }
    >
      <Helmet>
        <title>
          {'登录页'}
          {' - '}
          {initialState?.appName ?? 'Hipos AI'}
        </title>
      </Helmet>

      <div className={styles.loginPage}>
        {/* ── 背景装饰光斑 ── */}
        <div className={`${styles.bgDecor} ${styles.bgDecorTopRight}`} />
        <div className={`${styles.bgDecor} ${styles.bgDecorBottomLeft}`} />
        <button
          type="button"
          onClick={toggleLoginTheme}
          style={{
            position: 'absolute',
            top: 16,
            right: 16,
            width: 32,
            height: 32,
            border: 0,
            borderRadius: 8,
            background: 'transparent',
            color: loginDark ? '#afbbcb' : '#7f8d9f',
            cursor: 'pointer',
            display: 'grid',
            placeItems: 'center',
            zIndex: 10,
          }}
          title={loginDark ? '切换浅色' : '切换暗色'}
        >
          {loginDark ? (
            <svg
              width="16"
              height="16"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.7"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <circle cx="12" cy="12" r="4" />
              <path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41" />
            </svg>
          ) : (
            <svg
              width="16"
              height="16"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.7"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z" />
            </svg>
          )}
        </button>
        <div className={styles.card}>
          {/* ── 品牌 Logo ── */}
          <div className={styles.logo}>
            <span className={styles.logoLetter}>H</span>
          </div>

          {/* ── 标题区 ── */}
          <h1 className={styles.title}>
             {initialState?.appName ?? 'Hipos AI'}
          </h1>
          <p className={styles.subtitle}>欢迎登录 AI 开发平台</p>

          {/* ── 服务端错误提示 ── */}
          {status === 'error' && loginType === 'account' && (
            <LoginMessage content="账户或密码错误" />
          )}

          <form className={styles.form} onSubmit={handleSubmit}>
            {/* ── 用户名输入 ── */}
            <div className={styles.field}>
              <label className={styles.fieldLabel} htmlFor="login-username">
                用户名
              </label>
              <input
                id="login-username"
                className={styles.fieldInput}
                type="text"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                placeholder="admin"
                autoComplete="username"
                required
              />
            </div>

            {/* ── 密码输入（可见性切换） ── */}
            <div className={styles.field}>
              <label className={styles.fieldLabel} htmlFor="login-password">
                密码
              </label>
              <div
                style={{
                  position: 'relative',
                  display: 'flex',
                  alignItems: 'center',
                }}
              >
                <input
                  id="login-password"
                  className={styles.fieldInput}
                  type={showPassword ? 'text' : 'password'}
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  placeholder="输入密码"
                  autoComplete="current-password"
                  required
                  style={{ paddingRight: 40 }}
                />
                <button
                  type="button"
                  onClick={() => setShowPassword(!showPassword)}
                  style={{
                    position: 'absolute',
                    right: 10,
                    width: 28,
                    height: 28,
                    border: 0,
                    borderRadius: 6,
                    background: 'transparent',
                    color: 'var(--login-muted-fg)',
                    cursor: 'pointer',
                    display: 'grid',
                    placeItems: 'center',
                  }}
                  title={showPassword ? '隐藏' : '查看'}
                >
                  {showPassword ? (
                    <svg
                      width="16"
                      height="16"
                      viewBox="0 0 24 24"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="1.6"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    >
                      <path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24" />
                      <line x1="1" y1="1" x2="23" y2="23" />
                    </svg>
                  ) : (
                    <svg
                      width="16"
                      height="16"
                      viewBox="0 0 24 24"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="1.6"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    >
                      <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8Z" />
                      <circle cx="12" cy="12" r="3" />
                    </svg>
                  )}
                </button>
              </div>
            </div>

            {/* ── 记住登录 + 忘记密码 ── */}
            <div className={styles.actionRow}>
              <label className={styles.rememberLabel}>
                <input
                  type="checkbox"
                  checked={rememberMe}
                  onChange={(event) => setRememberMe(event.target.checked)}
                />
                <span data-checkmark />
                <span>记住登录</span>
              </label>
              <a className={styles.link} href="#">
                忘记密码?
              </a>
            </div>

            {/* ── 登录按钮 ── */}
            <button
              className={styles.primaryButton}
              type="submit"
              disabled={submitting}
            >
              {submitting ? '登录中...' : '登 录'}
            </button>
          </form>

          {/* ── 页脚：注册入口 ── */}
          <p className={styles.footerText}>
            没有账号？
            <a
              className={styles.link}
              onClick={(e) => {
                e.preventDefault();
                history.push('/user/register');
              }}
            >
              立即注册
            </a>
          </p>
        </div>
      </div>
    </div>
  );
};

export default Login;
