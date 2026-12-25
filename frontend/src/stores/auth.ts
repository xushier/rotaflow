import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import {
  fetchSession,
  login as apiLogin,
  logout as apiLogout,
  type SessionUser,
} from '@/api/admin'

export const useAuthStore = defineStore('auth', () => {
  const authenticated = ref(false)
  const user = ref<SessionUser | null>(null)
  const baseUrl = ref('')
  const checked = ref(false)
  const checkedAt = ref(0)
  const loading = ref(false)

  // 登录态缓存有效期：期间路由跳转直接使用缓存，避免每次点击菜单都等待接口
  const SESSION_TTL = 5 * 60 * 1000

  const role = computed(() => user.value?.role ?? 'viewer')
  const isAdmin = computed(() => role.value === 'admin')
  const canEdit = computed(() => role.value === 'admin' || role.value === 'editor')
  const displayName = computed(
    () => user.value?.display_name || user.value?.username || '未登录',
  )

  /** 读取登录态；force=true 时始终请求后端，否则在有效期内使用缓存 */
  async function ensureSession(force = false): Promise<boolean> {
    if (checked.value && !force && Date.now() - checkedAt.value < SESSION_TTL) {
      return authenticated.value
    }
    loading.value = true
    try {
      const state = await fetchSession()
      authenticated.value = !!state.authenticated
      user.value = state.user
      baseUrl.value = state.base_url ?? ''
      checked.value = true
      checkedAt.value = Date.now()
      return authenticated.value
    } catch {
      authenticated.value = false
      user.value = null
      checked.value = true
      checkedAt.value = 0
      return false
    } finally {
      loading.value = false
    }
  }

  async function login(username: string, password: string) {
    await apiLogin(username, password)
    authenticated.value = true
    checked.value = true
    checkedAt.value = Date.now()
    await ensureSession(true)
  }

  async function logout() {
    try {
      await apiLogout()
    } finally {
      authenticated.value = false
      user.value = null
      checked.value = true
      checkedAt.value = 0
    }
  }

  /** 接口返回 401 时同步本地登录态 */
  function markUnauthenticated() {
    authenticated.value = false
    user.value = null
    checked.value = true
    checkedAt.value = 0
  }

  return {
    authenticated,
    user,
    baseUrl,
    checked,
    loading,
    role,
    isAdmin,
    canEdit,
    displayName,
    ensureSession,
    login,
    logout,
    markUnauthenticated,
  }
})
