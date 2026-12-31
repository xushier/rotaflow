<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Check, Delete, Edit, Monitor, Moon, Plus, Refresh, Sunny } from '@element-plus/icons-vue'
import {
  createUser,
  deleteDepartment,
  deleteUser,
  fetchUsers,
  updateUser,
  type Department,
  type SelectOption,
  type UserRow,
} from '@/api/admin'
import { errorMessage } from '@/api/http'
import HelpTip from '@/components/HelpTip.vue'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'
import { useDepartmentStore } from '@/stores/department'
import { THEME_COLORS, useThemeStore, type ThemeMode } from '@/stores/theme'

const app = useAppStore()
const auth = useAuthStore()
const deptStore = useDepartmentStore()
const theme = useThemeStore()

const activeTab = ref('appearance')

const modeOptions = [
  { value: 'light' as ThemeMode, label: '亮色', icon: Sunny },
  { value: 'dark' as ThemeMode, label: '暗色', icon: Moon },
  { value: 'auto' as ThemeMode, label: '跟随系统', icon: Monitor },
]

const infoForm = reactive({ name: '', subtitle: '' })
const savingInfo = ref(false)

function syncInfoForm() {
  infoForm.name = app.name
  infoForm.subtitle = app.subtitle
}

onMounted(async () => {
  await app.load()
  syncInfoForm()
  if (auth.isAdmin) {
    await loadUsers()
    await loadDepartments()
  }
})

async function saveInfo() {
  if (!infoForm.name.trim()) {
    ElMessage.warning('请填写软件名称')
    return
  }
  savingInfo.value = true
  try {
    await app.save({ name: infoForm.name.trim(), subtitle: infoForm.subtitle.trim() })
    syncInfoForm()
    ElMessage.success('软件名称与副标题已更新')
  } catch (error) {
    ElMessage.error(errorMessage(error, '保存失败'))
  } finally {
    savingInfo.value = false
  }
}

/* ---------- 用户与权限 ---------- */
const users = ref<UserRow[]>([])
const roleOptions = ref<SelectOption[]>([])
const currentUserId = ref(0)
const usersLoading = ref(false)

const roleTagType: Record<string, 'primary' | 'success' | 'info' | 'warning' | 'danger'> = {
  admin: 'primary',
  editor: 'success',
  viewer: 'info',
}

async function loadUsers() {
  usersLoading.value = true
  try {
    const result = await fetchUsers()
    users.value = result.items
    roleOptions.value = result.roles
    currentUserId.value = result.current_user_id
  } catch (error) {
    ElMessage.error(errorMessage(error, '用户列表加载失败'))
  } finally {
    usersLoading.value = false
  }
}

const userDialog = reactive({
  visible: false,
  submitting: false,
  id: 0,
  username: '',
  display_name: '',
  password: '',
  role: 'viewer',
  active: true,
})

const isEditingUser = computed(() => userDialog.id > 0)

function openCreateUser() {
  userDialog.id = 0
  userDialog.username = ''
  userDialog.display_name = ''
  userDialog.password = ''
  userDialog.role = 'viewer'
  userDialog.active = true
  userDialog.visible = true
}

function openEditUser(row: UserRow) {
  userDialog.id = row.id
  userDialog.username = row.username
  userDialog.display_name = row.display_name
  userDialog.password = ''
  userDialog.role = row.role
  userDialog.active = row.active
  userDialog.visible = true
}

async function submitUser() {
  if (!isEditingUser.value && !/^[A-Za-z0-9_.-]{3,32}$/.test(userDialog.username.trim())) {
    ElMessage.warning('账号需为 3-32 位字母、数字、下划线或短横线')
    return
  }
  if (!isEditingUser.value && userDialog.password.length < 6) {
    ElMessage.warning('密码至少 6 位')
    return
  }
  if (isEditingUser.value && userDialog.password && userDialog.password.length < 6) {
    ElMessage.warning('密码至少 6 位')
    return
  }
  userDialog.submitting = true
  try {
    if (isEditingUser.value) {
      await updateUser(userDialog.id, {
        display_name: userDialog.display_name.trim(),
        password: userDialog.password || undefined,
        role: userDialog.role,
        active: userDialog.active,
      })
      if (userDialog.id === currentUserId.value) await auth.ensureSession(true)
      ElMessage.success('用户已更新')
    } else {
      await createUser({
        username: userDialog.username.trim(),
        display_name: userDialog.display_name.trim(),
        password: userDialog.password,
        role: userDialog.role,
      })
      ElMessage.success('用户已创建')
    }
    userDialog.visible = false
    await loadUsers()
  } catch (error) {
    ElMessage.error(errorMessage(error, '保存用户失败'))
  } finally {
    userDialog.submitting = false
  }
}

async function removeUser(row: UserRow) {
  try {
    await ElMessageBox.confirm(
      `确定删除账号“${row.display_name}（${row.username}）”吗？删除后无法恢复。`,
      '删除用户',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    await deleteUser(row.id)
    ElMessage.success('用户已删除')
    await loadUsers()
  } catch (error) {
    ElMessage.error(errorMessage(error, '删除失败'))
  }
}

/* ---------- 部门管理 ---------- */
const deptLoading = ref(false)
const departments = computed(() => deptStore.items)

async function loadDepartments() {
  deptLoading.value = true
  try {
    await deptStore.load()
  } catch (error) {
    ElMessage.error(errorMessage(error, '部门列表加载失败'))
  } finally {
    deptLoading.value = false
  }
}

async function removeDepartment(row: Department) {
  try {
    await ElMessageBox.confirm(
      `确定删除部门“${row.name}”吗？该部门的日历设置、通知策略等配置将一并删除，且无法恢复。`,
      '删除部门',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    await deleteDepartment(row.id)
    ElMessage.success(`已删除部门：${row.name}`)
    await loadDepartments()
    return
  } catch (error) {
    const reason = errorMessage(error, '删除部门失败')
    // 被人员 / 办公室 / 排班记录挡住时，提供连同数据一起彻底删除
    if (!reason.includes('彻底删除')) {
      ElMessage.error(reason)
      return
    }
    try {
      await ElMessageBox.confirm(
        `${reason}。\n\n彻底删除将一并清除该部门的人员（含已停用）、办公室、全部班次与排班记录、通知与操作记录、换班与欠班，且无法恢复。\n\n确认彻底删除“${row.name}”？`,
        '彻底删除部门',
        { type: 'warning', confirmButtonText: '彻底删除', cancelButtonText: '取消' },
      )
    } catch {
      return
    }
    try {
      const res = await deleteDepartment(row.id, true)
      const purged = res.purged ?? {}
      ElMessage.success(
        `已彻底删除部门：${row.name}（人员 ${purged.people ?? 0}、办公室 ${purged.offices ?? 0}、班次 ${purged.slots ?? 0}）`,
      )
      await loadDepartments()
    } catch (error) {
      ElMessage.error(errorMessage(error, '彻底删除部门失败'))
    }
  }
}
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>
          系统设置
          <HelpTip text="外观、软件名称与多用户角色权限。" />
        </h1>
      </div>
    </div>

    <div class="panel card settings-panel">
      <el-tabs v-model="activeTab">
        <el-tab-pane label="外观" name="appearance">
          <div class="section">
            <div class="section-head">
              <h3>
                显示模式
                <HelpTip text="立即生效并保存在本机。" />
              </h3>
            </div>
            <div class="mode-grid">
              <button
                v-for="mode in modeOptions"
                :key="mode.value"
                type="button"
                class="mode-card"
                :class="{ active: theme.mode === mode.value }"
                @click="theme.setMode(mode.value)"
              >
                <el-icon class="mode-icon"><component :is="mode.icon" /></el-icon>
                <span>{{ mode.label }}</span>
                <el-icon v-if="theme.mode === mode.value" class="mode-check">
                  <Check />
                </el-icon>
              </button>
            </div>
          </div>

          <div class="section">
            <div class="section-head">
              <h3>
                主题色
                <HelpTip text="按钮、菜单选中态与图表强调色会同步更新。" />
              </h3>
            </div>
            <div class="theme-grid">
              <button
                v-for="color in THEME_COLORS"
                :key="color.value"
                type="button"
                class="theme-card"
                :class="{ active: theme.primary === color.value }"
                @click="theme.setPrimary(color.value)"
              >
                <span class="theme-dot" :style="{ background: color.value }"></span>
                <span class="theme-name">{{ color.name }}</span>
                <el-icon v-if="theme.primary === color.value" class="theme-check">
                  <Check />
                </el-icon>
              </button>
            </div>
          </div>
        </el-tab-pane>

        <el-tab-pane label="基本信息" name="basic">
          <div class="section basic-section">
            <div class="section-head">
              <h3>
                软件名称
                <HelpTip text="同步展示在侧边栏、登录页与浏览器标题。" />
              </h3>
            </div>
            <el-form label-width="88px" class="basic-form">
              <el-form-item label="软件名称">
                <el-input
                  v-model="infoForm.name"
                  maxlength="40"
                  show-word-limit
                  :disabled="!auth.isAdmin"
                  placeholder="例如：值班排班"
                />
              </el-form-item>
              <el-form-item label="副标题">
                <el-input
                  v-model="infoForm.subtitle"
                  maxlength="60"
                  show-word-limit
                  :disabled="!auth.isAdmin"
                  placeholder="例如：部门轮值 · 排班与通知"
                />
              </el-form-item>
              <el-form-item label="当前版本">
                <el-tag effect="plain">v{{ app.version || '—' }}</el-tag>
                <HelpTip text="版本号统一维护，随版本发布更新。" />
              </el-form-item>
              <el-form-item v-if="auth.isAdmin">
                <el-button type="primary" :loading="savingInfo" @click="saveInfo">
                  保存修改
                </el-button>
              </el-form-item>
              <el-alert
                v-else
                type="info"
                :closable="false"
                show-icon
                title="仅管理员可以修改软件名称与副标题"
              />
            </el-form>
          </div>
        </el-tab-pane>

        <el-tab-pane v-if="auth.isAdmin" label="用户与权限" name="users">
          <div class="section">
            <div class="section-head users-head">
              <div>
                <h3>
                  用户管理
                  <HelpTip text="管理员：全部权限；编辑：业务操作；只读：仅查看。" />
                </h3>
              </div>
              <el-button type="primary" :icon="Plus" @click="openCreateUser">
                新增用户
              </el-button>
            </div>

            <el-table v-loading="usersLoading" :data="users" style="width: 100%">
              <el-table-column label="用户" min-width="180">
                <template #default="{ row }">
                  <div class="user-cell">
                    <span class="user-avatar">{{ row.display_name.slice(0, 1) }}</span>
                    <div class="user-main">
                      <span class="user-name">
                        {{ row.display_name }}
                        <el-tag v-if="row.id === currentUserId" size="small" effect="plain">
                          本人
                        </el-tag>
                      </span>
                      <span class="user-account">@{{ row.username }}</span>
                    </div>
                  </div>
                </template>
              </el-table-column>
              <el-table-column label="角色" width="100">
                <template #default="{ row }">
                  <el-tag :type="roleTagType[row.role] ?? 'info'" effect="light" size="small">
                    {{ row.role_label }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column label="状态" width="90">
                <template #default="{ row }">
                  <el-tag :type="row.active ? 'success' : 'info'" effect="plain" size="small">
                    {{ row.active ? '启用' : '停用' }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column prop="last_login_at" label="最近登录" width="150">
                <template #default="{ row }">
                  <span class="faint">{{ row.last_login_at || '—' }}</span>
                </template>
              </el-table-column>
              <el-table-column prop="created_at" label="创建日期" width="110" />
              <el-table-column label="操作" width="150" fixed="right" class-name="action-cell">
                <template #default="{ row }">
                  <div class="action-buttons">
                    <el-button size="small" plain :icon="Edit" @click="openEditUser(row)">
                      编辑
                    </el-button>
                    <el-button
                      size="small"
                      type="danger"
                      plain
                      :icon="Delete"
                      :disabled="row.id === currentUserId"
                      @click="removeUser(row)"
                    >
                      删除
                    </el-button>
                  </div>
                </template>
              </el-table-column>
            </el-table>
          </div>
        </el-tab-pane>

        <el-tab-pane v-if="auth.isAdmin" label="部门管理" name="departments">
          <div class="section">
            <div class="section-head users-head">
              <div>
                <h3>
                  部门管理
                  <HelpTip text="空部门可直接删除；部门内有人员或排班记录时会提示“彻底删除”，连同人员（含停用）、办公室、班次与通知记录一并清除，操作不可恢复。" />
                </h3>
              </div>
              <el-button
                :icon="Refresh"
                plain
                :loading="deptLoading"
                @click="loadDepartments"
              >
                刷新
              </el-button>
            </div>

            <el-table
              v-loading="deptLoading"
              :data="departments"
              empty-text="暂无部门"
              style="width: 100%"
            >
              <el-table-column label="部门" min-width="160" prop="name" />
              <el-table-column label="人员" width="120" align="center">
                <template #default="{ row }">
                  {{ row.people_count }}
                  <span v-if="row.people_total > row.people_count" class="muted">
                    （停用 {{ row.people_total - row.people_count }}）
                  </span>
                </template>
              </el-table-column>
              <el-table-column label="办公室" width="110" align="center">
                <template #default="{ row }">
                  {{ row.office_count }}
                  <span v-if="row.office_total > row.office_count" class="muted">
                    （停用 {{ row.office_total - row.office_count }}）
                  </span>
                </template>
              </el-table-column>
              <el-table-column label="未来班次" width="100" align="center">
                <template #default="{ row }">{{ row.upcoming }}</template>
              </el-table-column>
              <el-table-column label="操作" width="110" fixed="right" class-name="action-cell">
                <template #default="{ row }">
                  <el-button
                    size="small"
                    type="danger"
                    plain
                    :icon="Delete"
                    @click="removeDepartment(row)"
                  >
                    删除
                  </el-button>
                </template>
              </el-table-column>
            </el-table>
          </div>
        </el-tab-pane>
      </el-tabs>
    </div>

    <el-dialog
      v-model="userDialog.visible"
      :title="isEditingUser ? '编辑用户' : '新增用户'"
      width="460px"
      destroy-on-close
    >
      <el-form label-width="82px">
        <el-form-item label="账号" required>
          <el-input
            v-model="userDialog.username"
            :disabled="isEditingUser"
            placeholder="3-32 位字母、数字、_ 或 -"
          />
        </el-form-item>
        <el-form-item label="显示名称">
          <el-input v-model="userDialog.display_name" placeholder="默认与账号相同" />
        </el-form-item>
        <el-form-item :label="isEditingUser ? '重置密码' : '密码'" :required="!isEditingUser">
          <el-input
            v-model="userDialog.password"
            type="password"
            show-password
            :placeholder="isEditingUser ? '留空则不修改密码' : '至少 6 位'"
          />
        </el-form-item>
        <el-form-item label="角色">
          <el-radio-group v-model="userDialog.role">
            <el-radio-button
              v-for="role in roleOptions"
              :key="role.value"
              :value="role.value"
            >
              {{ role.label }}
            </el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="isEditingUser" label="状态">
          <el-switch v-model="userDialog.active" active-text="启用" inactive-text="停用" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="userDialog.visible = false">取消</el-button>
        <el-button type="primary" :loading="userDialog.submitting" @click="submitUser">
          保存
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.settings-panel {
  padding: 18px 20px 22px;
}

.section + .section {
  margin-top: 26px;
  padding-top: 22px;
  border-top: 1px solid var(--line-soft);
}

.section-head {
  margin-bottom: 14px;
}

.section-head h3 {
  margin: 0 0 4px;
  font-size: 14px;
  font-weight: 600;
}

.section-head p {
  margin: 0;
  font-size: 12px;
  color: var(--text-muted);
  line-height: 1.6;
}

.mode-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 180px));
  gap: 10px;
}

.mode-card {
  position: relative;
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 13px 14px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--card);
  color: var(--text-muted);
  font-size: 13px;
  cursor: pointer;
  transition:
    border-color 0.15s ease,
    background-color 0.15s ease,
    color 0.15s ease;
}

.mode-card:hover {
  border-color: var(--el-color-primary-light-5);
}

.mode-card.active {
  border-color: var(--brand);
  background: var(--brand-soft);
  color: var(--brand);
  font-weight: 500;
}

.mode-icon {
  font-size: 16px;
}

.mode-check {
  margin-left: auto;
  font-size: 14px;
}

.theme-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: 10px;
  max-width: 760px;
}

.theme-card {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 11px 13px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--card);
  color: var(--text-muted);
  font-size: 13px;
  cursor: pointer;
  transition:
    border-color 0.15s ease,
    background-color 0.15s ease;
}

.theme-card:hover {
  border-color: var(--el-color-primary-light-5);
}

.theme-card.active {
  border-color: var(--brand);
  background: var(--brand-soft);
  color: var(--text);
}

.theme-dot {
  width: 18px;
  height: 18px;
  border-radius: 6px;
  box-shadow: inset 0 0 0 1px rgba(0, 0, 0, 0.08);
}

.theme-name {
  flex: 1;
  text-align: left;
}

.theme-check {
  color: var(--brand);
  font-size: 14px;
}

.basic-section {
  max-width: 560px;
}

.basic-form {
  margin-top: 6px;
}

.form-hint {
  margin-left: 10px;
  font-size: 11.5px;
}

.users-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.user-cell {
  display: flex;
  align-items: center;
  gap: 9px;
}

.user-avatar {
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
  flex-shrink: 0;
}

.user-main {
  display: flex;
  flex-direction: column;
  line-height: 1.3;
  min-width: 0;
}

.user-name {
  display: flex;
  align-items: center;
  gap: 6px;
  font-weight: 500;
}

.user-account {
  font-size: 11px;
  color: var(--text-faint);
}

@media (max-width: 767px) {
  .mode-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .users-head {
    flex-direction: column;
  }
}
</style>
