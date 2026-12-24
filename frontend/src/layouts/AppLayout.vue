<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  Bell,
  Calendar,
  CaretBottom,
  DataAnalysis,
  Document,
  Expand,
  Fold,
  InfoFilled,
  Menu as MenuIcon,
  Moon,
  Plus,
  Setting,
  Sunny,
  Timer,
  Tools,
  User as UserIcon,
} from '@element-plus/icons-vue'
import { createDepartment } from '@/api/admin'
import { errorMessage } from '@/api/http'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'
import { useDepartmentStore } from '@/stores/department'
import { useTestModeStore } from '@/stores/testmode'
import { useThemeStore } from '@/stores/theme'

const route = useRoute()
const router = useRouter()
const app = useAppStore()
const auth = useAuthStore()
const deptStore = useDepartmentStore()
const testMode = useTestModeStore()
const theme = useThemeStore()

const menus = computed(() => {
  const items = [
    { path: '/schedule', label: '排班表', icon: Calendar },
    { path: '/people', label: '人员管理', icon: UserIcon },
    { path: '/stats', label: '值班统计', icon: DataAnalysis },
    { path: '/calendar', label: '日历设置', icon: Setting },
    { path: '/notify', label: '通知设置', icon: Bell },
    { path: '/logs', label: '操作台账', icon: Document },
    { path: '/test', label: '测试中心', icon: Timer },
    { path: '/settings', label: '系统设置', icon: Tools },
    { path: '/about', label: '关于', icon: InfoFilled },
  ]
  return auth.isAdmin ? items : items.filter((item) => item.path !== '/test')
})

const ROLE_LABELS: Record<string, string> = {
  admin: '管理员',
  editor: '编辑',
  viewer: '只读',
}

const isMobile = ref(window.matchMedia('(max-width: 767px)').matches)
const drawerVisible = ref(false)
const collapsed = ref(localStorage.getItem('duty.sidebarCollapsed') === '1')
let mediaQuery: MediaQueryList | null = null

/* 新增部门 */
const deptDialogVisible = ref(false)
const deptDialogName = ref('')
const deptSubmitting = ref(false)

function openDeptDialog() {
  deptDialogName.value = ''
  deptDialogVisible.value = true
}

async function submitDepartment() {
  const name = deptDialogName.value.trim()
  if (!name) {
    ElMessage.warning('请填写部门名称')
    return
  }
  deptSubmitting.value = true
  try {
    const created = await createDepartment(name)
    await deptStore.load()
    deptStore.setCurrent(created.id)
    deptDialogVisible.value = false
    ElMessage.success(`已创建部门：${created.name}`)
  } catch (error) {
    ElMessage.error(errorMessage(error, '创建部门失败'))
  } finally {
    deptSubmitting.value = false
  }
}

function handleMediaChange(event: MediaQueryListEvent) {
  isMobile.value = event.matches
  if (!event.matches) drawerVisible.value = false
}

onMounted(async () => {
  mediaQuery = window.matchMedia('(max-width: 767px)')
  mediaQuery.addEventListener('change', handleMediaChange)
  app.load()
  if (auth.isAdmin) {
    testMode.load().catch(() => {})
  }
  try {
    await deptStore.load()
  } catch (error: any) {
    if (!error?.response || error.response.status !== 401) {
      ElMessage.error('部门列表加载失败，请稍后重试')
    }
  }
})

onUnmounted(() => {
  mediaQuery?.removeEventListener('change', handleMediaChange)
})

const pageTitle = computed(() => route.meta.title ?? '排班表')
const deptName = computed(() => deptStore.current?.name ?? '未选择部门')
const roleLabel = computed(() => ROLE_LABELS[auth.role] ?? auth.role)
const avatarText = computed(() => (auth.displayName || '管').slice(0, 1))
const menuCollapsed = computed(() => collapsed.value && !isMobile.value)
const simulatedText = computed(() => (testMode.effective || '').replace('T', ' '))
const showSimBanner = computed(
  () => auth.isAdmin && testMode.active && route.path !== '/test',
)

function toggleCollapse() {
  collapsed.value = !collapsed.value
  localStorage.setItem('duty.sidebarCollapsed', collapsed.value ? '1' : '0')
}

function handleSelect() {
  if (isMobile.value) drawerVisible.value = false
}

function handleDeptChange(id: number) {
  deptStore.setCurrent(id)
}

function handleUserCommand(command: string) {
  if (command === 'logout') {
    handleLogout()
    return
  }
  router.push(`/${command}`)
}

async function handleLogout() {
  await auth.logout()
  deptStore.reset()
  router.replace({ name: 'login' })
}
</script>

<template>
  <div class="shell">
    <aside v-if="!isMobile" class="side" :class="{ collapsed }">
      <div class="brand" :class="{ centered: collapsed }">
        <img class="brand-logo" src="/logo.svg" alt="logo" />
        <div v-if="!collapsed" class="brand-text">
          <div class="brand-name" :title="app.name">{{ app.name }}</div>
          <div class="brand-sub" :title="app.subtitle">{{ app.subtitle }}</div>
        </div>
      </div>
      <el-menu
        :default-active="route.path"
        router
        class="side-menu"
        :collapse="menuCollapsed"
        :collapse-transition="false"
        @select="handleSelect"
      >
        <el-menu-item v-for="item in menus" :key="item.path" :index="item.path">
          <el-icon><component :is="item.icon" /></el-icon>
          <template #title>
            <span>{{ item.label }}</span>
          </template>
        </el-menu-item>
      </el-menu>
      <div v-if="!collapsed" class="side-foot">
        <div class="side-foot-row">当前部门：{{ deptName }}</div>
        <div class="side-foot-row">
          {{ deptStore.current?.office_count ?? '—' }} 个办公室 ·
          {{ deptStore.current?.people_count ?? '—' }} 人
        </div>
        <div v-if="app.version" class="side-foot-row">v{{ app.version }}</div>
      </div>
    </aside>

    <el-drawer
      v-else
      v-model="drawerVisible"
      direction="ltr"
      size="248px"
      :with-header="false"
      class="side-drawer"
    >
      <div class="side side-plain">
        <div class="brand">
          <img class="brand-logo" src="/logo.svg" alt="logo" />
          <div class="brand-text">
            <div class="brand-name">{{ app.name }}</div>
            <div class="brand-sub">{{ app.subtitle }}</div>
          </div>
        </div>
        <el-menu
          :default-active="route.path"
          router
          class="side-menu"
          @select="handleSelect"
        >
          <el-menu-item v-for="item in menus" :key="item.path" :index="item.path">
            <el-icon><component :is="item.icon" /></el-icon>
            <span>{{ item.label }}</span>
          </el-menu-item>
        </el-menu>
        <div class="side-foot">
          <div class="side-foot-row">当前部门：{{ deptName }}</div>
          <div class="side-foot-row">
            {{ deptStore.current?.office_count ?? '—' }} 个办公室 ·
            {{ deptStore.current?.people_count ?? '—' }} 人
          </div>
          <div v-if="app.version" class="side-foot-row">v{{ app.version }}</div>
        </div>
      </div>
    </el-drawer>

    <div class="content">
      <header class="topbar">
        <div class="topbar-left">
          <el-button
            v-if="isMobile"
            class="menu-btn"
            text
            :icon="MenuIcon"
            @click="drawerVisible = true"
          />
          <el-tooltip
            v-else
            :content="collapsed ? '展开侧栏' : '折叠侧栏'"
            placement="bottom"
          >
            <el-button class="collapse-btn" text circle @click="toggleCollapse">
              <el-icon>
                <Expand v-if="collapsed" />
                <Fold v-else />
              </el-icon>
            </el-button>
          </el-tooltip>
          <el-breadcrumb separator="/">
            <el-breadcrumb-item>{{ deptName }}</el-breadcrumb-item>
            <el-breadcrumb-item>{{ pageTitle }}</el-breadcrumb-item>
          </el-breadcrumb>
        </div>
        <div class="topbar-right">
          <el-tooltip
            :content="theme.isDark ? '切换为亮色模式' : '切换为暗色模式'"
            placement="bottom"
          >
            <el-button class="theme-btn" text circle @click="theme.toggleDark()">
              <el-icon>
                <Sunny v-if="theme.isDark" />
                <Moon v-else />
              </el-icon>
            </el-button>
          </el-tooltip>
          <el-select
            :model-value="deptStore.currentId ?? undefined"
            placeholder="选择部门"
            size="small"
            class="dept-select"
            @change="handleDeptChange"
          >
            <el-option
              v-for="dept in deptStore.items"
              :key="dept.id"
              :label="dept.name"
              :value="dept.id"
            />
          </el-select>
          <el-tooltip v-if="auth.isAdmin" content="新增部门" placement="bottom">
            <el-button
              class="dept-add-btn"
              text
              circle
              :icon="Plus"
              @click="openDeptDialog"
            />
          </el-tooltip>
          <el-dropdown trigger="click" @command="handleUserCommand">
            <div class="admin">
              <div class="avatar">{{ avatarText }}</div>
              <div class="admin-meta">
                <span class="admin-name">{{ auth.displayName }}</span>
                <span class="admin-role">{{ roleLabel }}</span>
              </div>
              <el-icon class="admin-caret"><CaretBottom /></el-icon>
            </div>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="settings">系统设置</el-dropdown-item>
                <el-dropdown-item command="about">关于</el-dropdown-item>
                <el-dropdown-item command="logout" divided>退出登录</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </header>

      <main class="main">
        <div v-if="showSimBanner" class="sim-banner">
          <el-icon><Timer /></el-icon>
          <span class="sim-text">
            模拟时间运行中（{{ simulatedText }}），后台自动调度已暂停
          </span>
          <router-link class="sim-link" to="/test">前往测试中心</router-link>
        </div>
        <div v-if="deptStore.loaded && deptStore.items.length === 0" class="dept-empty">
          <el-empty description="还没有部门，先创建一个部门再开始排班">
            <el-button
              v-if="auth.isAdmin"
              type="primary"
              :icon="Plus"
              @click="openDeptDialog"
            >
              创建部门
            </el-button>
            <div v-else class="dept-empty-tip">当前账号无权创建部门，请联系管理员</div>
          </el-empty>
        </div>
        <router-view v-else />
      </main>
    </div>

    <el-dialog
      v-model="deptDialogVisible"
      title="新增部门"
      width="min(380px, calc(100vw - 32px))"
      :close-on-click-modal="false"
    >
      <el-input
        v-model="deptDialogName"
        maxlength="40"
        placeholder="如：综合办公室"
        @keyup.enter="submitDepartment"
      />
      <template #footer>
        <el-button @click="deptDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="deptSubmitting" @click="submitDepartment">
          确定
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.shell {
  display: flex;
  height: 100vh;
  overflow: hidden;
  background: var(--bg);
}

.side {
  width: 216px;
  flex: 0 0 216px;
  background: var(--card);
  border-right: 1px solid var(--line);
  display: flex;
  flex-direction: column;
  transition:
    width 0.2s ease,
    flex-basis 0.2s ease;
}

.side.collapsed {
  width: 64px;
  flex-basis: 64px;
}

.side-plain {
  width: 100%;
  height: 100%;
  border-right: 0;
}

.brand {
  height: 56px;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0 16px;
  border-bottom: 1px solid var(--line-soft);
  flex-shrink: 0;
  overflow: hidden;
}

.brand.centered {
  justify-content: center;
  padding: 0;
}

.brand-logo {
  width: 30px;
  height: 30px;
  border-radius: 9px;
  flex-shrink: 0;
  display: block;
}

.brand-text {
  min-width: 0;
  line-height: 1.25;
}

.brand-name {
  font-size: 14px;
  font-weight: 600;
  letter-spacing: 0.2px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.brand-sub {
  font-size: 10.5px;
  color: var(--text-faint);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  margin-top: 2px;
}

.side-menu {
  border-right: 0;
  padding: 10px;
  background: transparent;
  flex: 1;
  overflow-y: auto;
  overflow-x: hidden;
}

.side-menu.el-menu--collapse {
  width: 64px;
}

.side-menu :deep(.el-menu-item) {
  height: 38px;
  line-height: 38px;
  border-radius: 8px;
  margin-bottom: 2px;
  font-size: 13.5px;
  color: var(--text-muted);
  gap: 2px;
}

.side-menu :deep(.el-menu-item:hover) {
  background: var(--hover-bg);
}

.side-menu :deep(.el-menu-item.is-active) {
  background: var(--brand-soft);
  color: var(--brand);
  font-weight: 600;
}

.side-menu :deep(.el-menu-item .el-icon) {
  font-size: 16px;
  margin-right: 8px;
}

.side.collapsed .side-menu {
  padding: 10px 8px;
}

.side.collapsed .side-menu :deep(.el-menu-item) {
  padding: 0 !important;
  justify-content: center;
  gap: 0;
}

/* 折叠时 Element 会把内容包进 tooltip 触发器，需要让它在菜单项内居中 */
.side.collapsed .side-menu :deep(.el-menu-tooltip__trigger) {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 100%;
}

.side.collapsed .side-menu :deep(.el-menu-item .el-icon) {
  margin-right: 0;
}

.side-foot {
  margin-top: auto;
  padding: 14px 16px;
  border-top: 1px solid var(--line-soft);
  font-size: 11.5px;
  color: var(--text-faint);
  line-height: 1.7;
}

.side-foot-row {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.content {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  height: 100vh;
}

.topbar {
  height: 56px;
  flex: 0 0 56px;
  background: var(--card);
  border-bottom: 1px solid var(--line);
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 20px;
  gap: 12px;
}

.topbar-left {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.topbar-left :deep(.el-breadcrumb) {
  font-size: 13px;
}

.topbar-right {
  display: flex;
  align-items: center;
  gap: 10px;
}

.collapse-btn,
.theme-btn,
.dept-add-btn {
  color: var(--text-muted);
}

.dept-empty {
  min-height: calc(100vh - 140px);
  display: flex;
  align-items: center;
  justify-content: center;
}

.dept-empty-tip {
  margin-top: 8px;
  font-size: 12.5px;
  color: var(--text-faint);
}

.dept-select {
  width: 120px;
}

.admin {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: var(--text);
  cursor: pointer;
  outline: none;
  padding: 3px 6px 3px 3px;
  border-radius: 8px;
  transition: background-color 0.15s ease;
}

.admin:hover {
  background: var(--hover-bg);
}

.admin .avatar {
  width: 28px;
  height: 28px;
  border-radius: 50%;
  background: var(--brand-soft);
  color: var(--brand);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  font-weight: 600;
}

.admin-meta {
  display: flex;
  flex-direction: column;
  line-height: 1.2;
}

.admin-name {
  font-size: 12.5px;
  font-weight: 500;
  white-space: nowrap;
}

.admin-role {
  font-size: 10.5px;
  color: var(--text-faint);
}

.admin-caret {
  font-size: 11px;
  color: var(--text-faint);
}

.main {
  flex: 1;
  overflow-y: auto;
  padding: 20px;
  background: var(--bg);
}

.sim-banner {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 12px;
  padding: 9px 12px;
  border-radius: 10px;
  background: var(--el-color-warning-light-9);
  border: 1px solid var(--el-color-warning-light-7);
  color: var(--el-color-warning-dark-2);
  font-size: 13px;
}

.sim-text {
  flex: 1;
  min-width: 0;
}

.sim-link {
  color: inherit;
  font-weight: 600;
  text-decoration: underline;
}

.menu-btn {
  margin-left: -6px;
}

@media (max-width: 767px) {
  .main {
    padding: 14px;
  }

  .topbar {
    padding: 0 12px;
  }

  .topbar-left :deep(.el-breadcrumb__item:first-child) {
    display: none;
  }

  .topbar-left :deep(.el-breadcrumb) {
    white-space: nowrap;
  }

  .dept-select {
    width: 96px;
  }

  .admin-meta,
  .admin-caret {
    display: none;
  }
}
</style>
