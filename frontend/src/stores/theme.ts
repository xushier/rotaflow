import { defineStore } from 'pinia'
import { computed, ref, watch } from 'vue'

export type ThemeMode = 'light' | 'dark' | 'auto'

export interface ThemeColor {
  name: string
  value: string
}

const MODE_KEY = 'duty.themeMode'
const COLOR_KEY = 'duty.themeColor'
const DEFAULT_COLOR = '#2563eb'

export const THEME_COLORS: ThemeColor[] = [
  { name: '经典蓝', value: '#2563eb' },
  { name: '松石青', value: '#0f9b8e' },
  { name: '罗兰紫', value: '#7c3aed' },
  { name: '石榴红', value: '#e11d48' },
  { name: '琥珀橙', value: '#ea580c' },
  { name: '森林绿', value: '#059669' },
]

function normalizeHex(value: string): string {
  return /^#[0-9a-fA-F]{6}$/.test(value) ? value : DEFAULT_COLOR
}

/** 按比例混合两种颜色，weightB 为第二种颜色的占比 */
function mix(hexA: string, hexB: string, weightB: number): string {
  const channels = (hex: string) =>
    [1, 3, 5].map((offset) => parseInt(hex.slice(offset, offset + 2), 16))
  const a = channels(hexA)
  const b = channels(hexB)
  const merged = a.map((value, index) =>
    Math.round(value * (1 - weightB) + b[index] * weightB),
  )
  return `#${merged.map((value) => value.toString(16).padStart(2, '0')).join('')}`
}

export const useThemeStore = defineStore('theme', () => {
  const mode = ref<ThemeMode>(readMode())
  const primary = ref<string>(normalizeHex(localStorage.getItem(COLOR_KEY) ?? DEFAULT_COLOR))
  const systemDark = ref(
    typeof window !== 'undefined' &&
      window.matchMedia('(prefers-color-scheme: dark)').matches,
  )

  const isDark = computed(
    () => mode.value === 'dark' || (mode.value === 'auto' && systemDark.value),
  )

  function readMode(): ThemeMode {
    const raw = localStorage.getItem(MODE_KEY)
    return raw === 'light' || raw === 'dark' || raw === 'auto' ? raw : 'light'
  }

  function apply() {
    const dark = isDark.value
    const root = document.documentElement
    root.classList.toggle('dark', dark)
    root.dataset.themeMode = mode.value

    const base = dark ? '#141414' : '#ffffff'
    const vars: Record<string, string> = {
      '--brand': primary.value,
      '--brand-soft': mix(primary.value, base, 0.9),
      '--el-color-primary': primary.value,
      '--el-color-primary-light-3': mix(primary.value, base, 0.3),
      '--el-color-primary-light-5': mix(primary.value, base, 0.5),
      '--el-color-primary-light-7': mix(primary.value, base, 0.7),
      '--el-color-primary-light-8': mix(primary.value, base, 0.8),
      '--el-color-primary-light-9': mix(primary.value, base, 0.9),
      '--el-color-primary-dark-2': dark
        ? mix(primary.value, '#ffffff', 0.2)
        : mix(primary.value, '#000000', 0.2),
    }
    for (const [key, value] of Object.entries(vars)) {
      root.style.setProperty(key, value)
    }
  }

  function init() {
    if (typeof window === 'undefined') return
    const query = window.matchMedia('(prefers-color-scheme: dark)')
    query.addEventListener('change', (event) => {
      systemDark.value = event.matches
    })

    watch(
      [mode, primary, isDark],
      () => {
        localStorage.setItem(MODE_KEY, mode.value)
        localStorage.setItem(COLOR_KEY, primary.value)
        apply()
      },
      { immediate: true },
    )
  }

  function setMode(next: ThemeMode) {
    mode.value = next
  }

  function setPrimary(value: string) {
    primary.value = normalizeHex(value)
  }

  function toggleDark() {
    mode.value = isDark.value ? 'light' : 'dark'
  }

  return {
    mode,
    primary,
    isDark,
    init,
    setMode,
    setPrimary,
    toggleDark,
  }
})
