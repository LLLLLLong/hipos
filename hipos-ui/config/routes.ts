/**
 * @name umi 的路由配置
 * @description 只支持 path,component,routes,redirect,wrappers,name,icon
 * @doc https://umijs.org/docs/guides/routes
 */
export default [
  {
    path: '/user',
    layout: false,
    routes: [
      { path: '/user/login', name: 'login', component: './user/login' },
      {
        path: '/user/register',
        name: 'register',
        component: './user/register',
      },
      {
        path: '/user/register-result',
        name: 'register-result',
        component: './user/register-result',
      },
      { path: '/user', redirect: '/user/login' },
    ],
  },
  {
    path: '/chatbot',
    name: 'chatbot',
    icon: 'robot',
    layout: false,
    component: './chatbot',
  },
  // 管理页共用壳（Sidebar + TabsBar + 内容区）：父路由渲染 PageShell，
  // 壳只挂载一次，路由切换仅重挂子页面内容，消除每次跳转的整体重渲染。
  // 父路由 + 子路由均 layout:false，避免全局 ProLayout 双重包裹
  {
    path: '/',
    layout: false,
    component: '@/components/PageShell',
    routes: [
      {
        path: '/dashboard',
        name: 'dashboard',
        icon: 'dashboard',
        layout: false,
        component: './dashboard',
      },
      {
        path: '/usage',
        name: 'usage',
        icon: 'barChart',
        layout: false,
        component: './usage',
      },
      {
        path: '/skills',
        name: 'skills',
        icon: 'appstore',
        layout: false,
        component: './skills',
      },
      {
        path: '/connectors',
        name: 'connectors',
        icon: 'api',
        layout: false,
        component: './connectors',
      },
      {
        path: '/models',
        name: 'models',
        icon: 'api',
        layout: false,
        component: './models',
      },
      {
        path: '/documents',
        name: 'documents',
        icon: 'fileText',
        layout: false,
        component: './documents',
      },
      {
        path: '/prompts',
        name: 'prompts',
        icon: 'edit',
        layout: false,
        component: './prompts',
      },
      {
        path: '/agents',
        name: 'agents',
        icon: 'playCircle',
        layout: false,
        component: './agents',
      },
      {
        path: '/workflow',
        name: 'workflow',
        icon: 'apartment',
        layout: false,
        component: './workflow',
      },
      { path: '/workflow/:agentId', layout: false, component: './workflow' },
      {
        path: '/permissions',
        name: 'permissions',
        icon: 'safety',
        layout: false,
        component: './permissions',
      },
      {
        path: '/users',
        name: 'users',
        icon: 'team',
        layout: false,
        component: './users',
      },
      {
        path: '/settings',
        name: 'settings',
        icon: 'setting',
        layout: false,
        component: './settings',
      },
      {
        path: '/doctor',
        name: 'doctor',
        icon: 'doctor',
        layout: false,
        component: './doctor',
      },
      {
        path: '/audit',
        name: 'audit',
        icon: 'exception',
        layout: false,
        component: './audit',
      },
      {
        path: '/menus',
        name: 'menus',
        icon: 'menu',
        layout: false,
        component: './menus',
      },
      {
        path: '/notifications',
        name: 'notifications',
        layout: false,
        component: './notifications',
      },
      { path: '/', redirect: '/dashboard' },
    ],
  },
  { path: '/*', redirect: '/dashboard' },
];
