import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import AppLayout from '@/layouts/AppLayout.vue'

declare module 'vue-router' {
  interface RouteMeta {
    title?: string
    desc?: string
    public?: boolean
  }
}

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('@/views/LoginView.vue'),
      meta: { public: true, title: '登录' },
    },
    {
      path: '/',
      component: AppLayout,
      redirect: '/schedule',
      children: [
        {
          path: 'schedule',
          name: 'schedule',
          component: () => import('@/views/ScheduleView.vue'),
          meta: { title: '排班表' },
        },
        {
          path: 'people',
          name: 'people',
          component: () => import('@/views/PeopleView.vue'),
          meta: {
            title: '人员管理',
            desc: '维护人员名单、所属办公室与返岗状态，支持批量导入人员。',
          },
        },
        {
          path: 'stats',
          name: 'stats',
          component: () => import('@/views/StatsView.vue'),
          meta: {
            title: '值班统计',
            desc: '按年度与人员统计值班、值日次数，用于核对轮转均衡。',
          },
        },
        {
          path: 'calendar',
          name: 'calendar',
          component: () => import('@/views/CalendarView.vue'),
          meta: {
            title: '日历设置',
            desc: '配置法定节假日、调休与特殊日期的值班、值日规则。',
          },
        },
        {
          path: 'notify',
          name: 'notify',
          component: () => import('@/views/NotifyView.vue'),
          meta: {
            title: '通知设置',
            desc: '设置通知提前量、消息模板与提醒渠道。',
          },
        },
        {
          path: 'logs',
          name: 'logs',
          component: () => import('@/views/LogsView.vue'),
          meta: {
            title: '操作台账',
            desc: '查询排班生成、人员调整与换班履约的操作记录。',
          },
        },
        {
          path: 'settings',
          name: 'settings',
          component: () => import('@/views/SettingsView.vue'),
          meta: {
            title: '系统设置',
            desc: '个性化外观、软件名称与副标题，以及多用户角色权限管理。',
          },
        },
        {
          path: 'test',
          name: 'test',
          component: () => import('@/views/TestView.vue'),
          meta: {
            title: '测试中心',
            desc: '模拟系统时间并手动执行调度，快速验证排班与通知。',
          },
        },
        {
          path: 'about',
          name: 'about',
          component: () => import('@/views/AboutView.vue'),
          meta: {
            title: '关于',
            desc: '版本信息、开发者与更新日志。',
          },
        },
      ],
    },
    { path: '/:pathMatch(.*)*', redirect: '/schedule' },
  ],
})

router.beforeEach(async (to) => {
  const auth = useAuthStore()

  if (to.meta.public) {
    if (to.name === 'login' && (await auth.ensureSession(true))) {
      return { name: 'schedule' }
    }
    return true
  }

  const ok = await auth.ensureSession(true)
  if (!ok) {
    return { name: 'login', query: to.fullPath === '/' ? {} : { redirect: to.fullPath } }
  }
  return true
})

export default router
