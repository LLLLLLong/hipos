/**
 * umi locale 消息文件（en-US）。
 * 单语言项目（固定中文），页面文案直接硬编码，不使用 formatMessage。
 * 保留 en-US 仅为了让 umi locale 插件同时注册该键（app.tsx getLocale 可能返回
 * 存量的 en-US），否则 localeInfo 缺键时 getIntl 会打「语言不存在」告警。
 */
export default {};
