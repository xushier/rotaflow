import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { fetchAppInfo, updateAppInfo, type AppInfo } from '@/api/admin'

const FALLBACK: AppInfo = {
  name: '值班排班',
  subtitle: '部门轮值 · 排班与通知',
  version: '',
  developer: '',
  changelog: [],
  roles: [],
}

export const useAppStore = defineStore('app', () => {
  const info = ref<AppInfo>({ ...FALLBACK })
  const loaded = ref(false)

  const name = computed(() => info.value.name)
  const subtitle = computed(() => info.value.subtitle)
  const version = computed(() => info.value.version)
  const developer = computed(() => info.value.developer)
  const changelog = computed(() => info.value.changelog)

  function syncTitle() {
    document.title = info.value.name ? `${info.value.name} · 管理后台` : '管理后台'
  }

  async function load(force = false) {
    if (loaded.value && !force) return info.value
    try {
      info.value = await fetchAppInfo()
      loaded.value = true
    } catch {
      // 接口异常时沿用默认文案，不阻断页面
    }
    syncTitle()
    return info.value
  }

  async function save(payload: { name: string; subtitle: string }) {
    const result = await updateAppInfo(payload)
    info.value = { ...info.value, name: result.name, subtitle: result.subtitle }
    syncTitle()
  }

  return {
    info,
    loaded,
    name,
    subtitle,
    version,
    developer,
    changelog,
    load,
    save,
    syncTitle,
  }
})
