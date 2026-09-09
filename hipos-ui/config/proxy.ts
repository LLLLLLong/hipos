/**
 * @name 代理的配置
 * @see 在生产环境 代理是无法生效的，所以这里没有生产环境的配置
 * -------------------------------
 * The agent cannot take effect in the production environment
 * so there is no configuration of the production environment
 * For details, please see
 * https://pro.ant.design/docs/deploy
 *
 * @doc https://umijs.org/docs/guides/proxy
 */
export default {
  dev: {
    '/api/': {
      target: 'http://localhost:8500',
      changeOrigin: true,
    },
    // 产物图片（/uploads/analysis/...）由后端静态服务暴露，dev 一并代理到 8500
    '/uploads/': {
      target: 'http://localhost:8500',
      changeOrigin: true,
    },
  },
};
