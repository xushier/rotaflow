import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { fetchDepartments, type Department } from '@/api/admin'

const STORAGE_KEY = 'duty.currentDepartmentId'

export const useDepartmentStore = defineStore('department', () => {
  const items = ref<Department[]>([])
  const currentId = ref<number | null>(readStoredId())
  const loaded = ref(false)

  const current = computed<Department | null>(
    () => items.value.find((item) => item.id === currentId.value) ?? null,
  )

  function readStoredId(): number | null {
    const raw = localStorage.getItem(STORAGE_KEY)
    const value = raw ? Number(raw) : NaN
    return Number.isFinite(value) ? value : null
  }

  async function load() {
    const list = await fetchDepartments()
    items.value = list
    loaded.value = true
    if (!list.some((item) => item.id === currentId.value)) {
      currentId.value = list.length > 0 ? list[0].id : null
      persist()
    }
    return list
  }

  function setCurrent(id: number) {
    currentId.value = id
    persist()
  }

  function persist() {
    if (currentId.value == null) localStorage.removeItem(STORAGE_KEY)
    else localStorage.setItem(STORAGE_KEY, String(currentId.value))
  }

  function reset() {
    items.value = []
    loaded.value = false
  }

  return { items, currentId, current, loaded, load, setCurrent, reset }
})
