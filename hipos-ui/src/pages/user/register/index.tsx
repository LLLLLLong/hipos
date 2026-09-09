/**
 * 用户注册页面 — 自助创建账号。
 */
import { Helmet, history, Link, useModel } from '@umijs/max';
import { App } from 'antd';
import { createStyles } from 'antd-style';
import React, { useState } from 'react';
import { register } from './service';

const useStyles = createStyles(({ token, css }) => ({
  root: css`
    --reg-bg: ${token.colorBgLayout};
    --reg-fg: ${token.colorText};
    --reg-card-bg: ${token.colorBgContainer};
    --reg-primary: ${token.colorPrimary};
    --reg-primary-fg: #ffffff;
    --reg-border: ${token.colorBorderSecondary};
    --reg-muted-fg: ${token.colorTextTertiary};
    --reg-muted: ${token.colorFillSecondary};
    --reg-font: ${token.fontFamily};
  `,
  page: css`min-height:100vh;display:grid;place-items:center;background:var(--reg-bg);position:relative;overflow:hidden;@media(max-width:860px){padding:16px;}`,
  bgTop: css`position:absolute;width:400px;height:400px;top:-80px;right:-60px;border-radius:50%;background:radial-gradient(circle,color-mix(in srgb,var(--reg-primary) 8%,transparent),transparent 70%);pointer-events:none;filter:blur(60px);`,
  bgBottom: css`position:absolute;width:300px;height:300px;bottom:-60px;left:-40px;border-radius:50%;background:radial-gradient(circle,color-mix(in srgb,#0043ad 6%,transparent),transparent 70%);pointer-events:none;filter:blur(60px);`,
  card: css`position:relative;width:min(420px,calc(100vw - 32px));border:1px solid var(--reg-border);border-radius:19.2px;background:var(--reg-card-bg);padding:40px 36px 32px;box-shadow:0 1px 3px color-mix(in srgb,var(--reg-fg) 5%,transparent);`,
  logo: css`width:48px;height:48px;margin:0 auto 24px;border-radius:14px;background:linear-gradient(135deg,var(--reg-primary),#0043ad);display:grid;place-items:center;`,
  logoLetter: css`font-size:22px;font-weight:700;color:var(--reg-primary-fg);line-height:1;`,
  title: css`margin:0;font-size:22px;font-weight:600;text-align:center;color:var(--reg-fg);line-height:1.3;`,
  subtitle: css`margin:6px 0 0;font-size:13px;text-align:center;color:var(--reg-muted-fg);line-height:1.4;`,
  form: css`margin-top:28px;display:flex;flex-direction:column;gap:16px;`,
  field: css`display:flex;flex-direction:column;`,
  label: css`font-size:12px;font-weight:500;color:var(--reg-fg);margin-bottom:6px;line-height:1;`,
  input: css`width:100%;height:38px;border:1px solid var(--reg-border);border-radius:10px;padding:0 14px;font-size:13px;font-family:var(--reg-font);color:var(--reg-fg);background:var(--reg-bg);outline:none;transition:border-color .16s,box-shadow .16s;box-sizing:border-box;&::placeholder{color:var(--reg-muted-fg);}&:focus{border-color:var(--reg-primary);box-shadow:0 0 0 3px color-mix(in srgb,var(--reg-primary) 18%,transparent);}`,
  btn: css`width:100%;height:40px;border:none;border-radius:10px;background:var(--reg-primary);color:var(--reg-primary-fg);font-size:15px;font-weight:500;font-family:var(--reg-font);cursor:pointer;margin-top:28px;transition:opacity .14s;&:hover{opacity:.9;}&:active{opacity:.8;}`,
  footer: css`margin:24px 0 0;font-size:13px;color:var(--reg-muted-fg);text-align:center;`,
  link: css`font-size:13px;color:var(--reg-primary);text-decoration:none;cursor:pointer;&:hover{opacity:.85;}`,
  error: css`margin-top:16px;`,
}));

const RegisterPage: React.FC = () => {
  const { styles } = useStyles();
  const { initialState } = useModel('@@initialState');
  const { message } = App.useApp();

  const [username, setUsername] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [fullName, setFullName] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!username || !email || !password) {
      setError('请填写必填字段');
      return;
    }
    if (password !== confirm) {
      setError('两次密码不一致');
      return;
    }
    if (password.length < 8) {
      setError('密码至少 8 位');
      return;
    }

    setSubmitting(true);
    setError('');
    try {
      await register({
        username,
        email,
        password,
        full_name: fullName || undefined,
      });
      message.success('注册成功');
      history.push(
        `/user/register-result?account=${encodeURIComponent(username)}`,
      );
    } catch (err: any) {
      setError(err?.message || err?.detail || '注册失败，请重试');
    }
    setSubmitting(false);
  };

  return (
    <div className={styles.root}>
      <Helmet>
        <title>注册 - {initialState?.appName ?? 'Hipos AI'}</title>
      </Helmet>
      <div className={styles.page}>
        <div className={styles.bgTop} />
        <div className={styles.bgBottom} />
        <div className={styles.card}>
          <div className={styles.logo}>
            <span className={styles.logoLetter}>H</span>
          </div>
          <h1 className={styles.title}>创建账号</h1>
          <p className={styles.subtitle}>
            注册 {initialState?.appName ?? 'Hipos AI'}
          </p>

          {error && (
            <div
              style={{
                marginTop: 16,
                padding: '10px 14px',
                borderRadius: 8,
                background: 'color-mix(in srgb, #ef4444 8%, transparent)',
                color: '#ef4444',
                fontSize: 14,
              }}
            >
              {error}
            </div>
          )}

          <form className={styles.form} onSubmit={handleSubmit}>
            <div className={styles.field}>
              <label className={styles.label} htmlFor="register-username">用户名</label>
              <input
                id="register-username"
                className={styles.input}
                type="text"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="至少 3 个字符"
                autoComplete="username"
                required
              />
            </div>
            <div className={styles.field}>
              <label className={styles.label} htmlFor="register-email">邮箱</label>
              <input
                id="register-email"
                className={styles.input}
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
                autoComplete="email"
                required
              />
            </div>
            <div className={styles.field}>
              <label className={styles.label} htmlFor="register-fullname">昵称（可选）</label>
              <input
                id="register-fullname"
                className={styles.input}
                type="text"
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="显示名称"
              />
            </div>
            <div className={styles.field}>
              <label className={styles.label} htmlFor="register-password">密码</label>
              <input
                id="register-password"
                className={styles.input}
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="至少 8 位"
                autoComplete="new-password"
                required
              />
            </div>
            <div className={styles.field}>
              <label className={styles.label} htmlFor="register-confirm">确认密码</label>
              <input
                id="register-confirm"
                className={styles.input}
                type="password"
                value={confirm}
                onChange={(e) => setConfirm(e.target.value)}
                placeholder="再次输入密码"
                autoComplete="new-password"
                required
              />
            </div>
            <button
              className={styles.btn}
              type="submit"
              disabled={submitting}
              style={{ opacity: submitting ? 0.6 : 1 }}
            >
              {submitting ? '注册中...' : '注 册'}
            </button>
          </form>

          <p className={styles.footer}>
            已有账号？
            <Link className={styles.link} to="/user/login">
              立即登录
            </Link>
          </p>
        </div>
      </div>
    </div>
  );
};

export default RegisterPage;
