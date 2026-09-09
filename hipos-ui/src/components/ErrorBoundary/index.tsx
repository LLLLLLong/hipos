/**
 * ErrorBoundary — 全局错误捕获，防止页面白屏。
 */
import React from 'react';

interface Props { children: React.ReactNode; }
interface State { hasError: boolean; error: Error | null; }

const S: Record<string, React.CSSProperties> = {
  root: { display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', minHeight: '100vh', padding: 40, fontFamily: 'Stack Sans Text,ui-sans-serif,sans-serif', color: '#0e1115', background: '#ffffff' },
  icon: { fontSize: 48, marginBottom: 16 },
  title: { fontSize: 20, fontWeight: 600, marginBottom: 8 },
  desc: { fontSize: 13, color: '#7f8d9f', marginBottom: 24, maxWidth: 400, textAlign: 'center', lineHeight: 1.6 },
  err: { background: '#eff1f4', borderRadius: 10, padding: '12px 16px', font: '14px/1.6 JetBrains Mono,monospace', color: '#ef4444', maxWidth: 600, overflow: 'auto', marginBottom: 24 },
  btn: { height: 38, padding: '0 16px', border: 0, borderRadius: 999, background: '#1467e3', color: '#fff', font: '500 14px/1 sans-serif', cursor: 'pointer' },
};

export default class ErrorBoundary extends React.Component<Props, State> {
  state: State = { hasError: false, error: null };
  static getDerivedStateFromError(e: Error): State { return { hasError: true, error: e }; }
  render() {
    if (this.state.hasError) {
      return (
        <div style={S.root}>
          <div style={S.icon}>⚠</div>
          <div style={S.title}>页面出现异常</div>
          <div style={S.desc}>应用程序遇到了一个意外错误。请刷新页面或返回首页。</div>
          {this.state.error && <pre style={S.err}>{this.state.error.message}</pre>}
          <button type="button" style={S.btn} onClick={() => window.location.reload()}>刷新页面</button>
        </div>
      );
    }
    return this.props.children;
  }
}
