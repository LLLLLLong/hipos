# 安全政策

hipos 重视安全性。发现安全问题请按本文档流程报告——**不要在公开 issue 中描述漏洞细节**，也不要提交仅用于演示漏洞的 PR。

## 报告漏洞

- **首选**：使用 GitHub 的[私有漏洞报告](https://github.com/<your-github-username>/hipos/security/advisories/new)（Private Security Advisories）
- 备用邮箱：`599077956@qq.com`

报告时请尽量提供：

- 受影响的版本 / commit（`git log -1`）
- 复现步骤（最小可复现示例，或示例代码）
- 影响范围与潜在危害
- 修复建议（可选）

## 响应承诺

- 3 个工作日内确认收到报告
- 确认有效后 30 天内提供修复或缓解方案
- 修复发布前，漏洞信息仅在报告人与维护者之间保密

## 项目内置的安全能力

| 能力 | 说明 |
|---|---|
| 认证 | JWT Bearer / HttpOnly Cookie / API Key / Service Account 四通道 |
| 授权 | capability `resource:action`（JWT 角色码/凭证声明统一裁决），写端点强制登录 |
| 防御 | 25 个提示词注入模式检测、敏感数据脱敏、输入长度上限、限流 |
| 可观测 | 审计日志 + Token 用量统计（Sentry 可选） |

部署时请务必：生产环境修改 `JWT_SECRET_KEY` 默认值，不要使用默认密钥。

## 依赖安全

发布前建议执行：

```bash
# 后端
pip-audit
# 前端
cd hipos-ui && npm audit
```

## 非安全类问题

一般使用问题、功能建议请走 [GitHub Issues](https://github.com/<your-github-username>/hipos/issues)，使用对应模板。
