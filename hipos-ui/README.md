# hipos UI 前端(React)

hipos AI 全栈开发脚手架系统的前端 —— 基于 **Ant Design Pro v6.0.2 模板**深度定制的企业级应用,与 `hipos-ai/` 后端(FastAPI)通过 `/api/v1/` 契约对接。


## 启动速查

```bash
cd hipos-ui
npm install
npm start        # 开发模式(mock)，http://localhost:8000，/api/ 代理到 http://localhost:8500
```

登录账号:`admin` / `hipos`(管理员)或 `user` / `hipos`(普通用户)。

## 本目录要点

| 项 | 说明 |
|---|---|
| 技术栈 | React 19 · Umi Max 4.6 · antd v6 · Ant Design Pro v6.0.2(定制 17 业务页) · ProComponents v3 · Tailwind v4 · antd-style v4 |
| 语言/包 | TypeScript strict · npm only(`package-lock.json`),不用 yarn/pnpm |
| 页面 | 17 个业务页面(`src/pages/`)+ login/register 认证页 |
| 自动生成区 | `src/services/ant-design-pro/`(**禁手改**,`npm run openapi` 重新生成)与 `.umi/` |
| 样式 | Token 集中 `src/styles/form-tokens.ts`;`PageShell` 注入 `--db-*` CSS 变量跟随主题 |
| i18n | 单语言固定中文(页面文案硬编码),语言包空桩仅注册用 |
| AI 技能 | `/antd`(写 antd 代码前必查)、`/pro-upgrade`(Pro 模板升级),定义在仓库根 `.claude/skills/` |

## 常用命令

| 命令 | 说明 |
|---|---|
| `npm start` / `npm run dev` | 开发模式(带 / 不带 mock) |
| `npm run build` | 生产构建(utoopack) |
| `npm run lint` | Biome lint + tsc;提交前须与 `npx antd lint ./src` 同绿 |
| `npm run test` / `test:watch` | Vitest |
| `npm run openapi` | 重新生成 `src/services/ant-design-pro/` |
