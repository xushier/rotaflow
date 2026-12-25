import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import {
  fetchTestState,
  runTestTick,
  setTestClock,
  type TestClockState,
  type TestTickResponse,
} from '@/api/admin'

export const useTestModeStore = defineStore('testmode', () => {
  const state = ref<TestClockState | null>(null)
  const loading = ref(false)

  const active = computed(() => !!state.value?.active)
  const effective = computed(
    () => state.value?.simulated_now ?? state.value?.real_now ?? '',
  )

  async function load() {
    loading.value = true
    try {
      state.value = await fetchTestState()
    } finally {
      loading.value = false
    }
  }

  async function setClock(value: string | null) {
    state.value = await setTestClock(value)
  }

  async function tick(): Promise<TestTickResponse> {
    const result = await runTestTick()
    state.value = result.state
    return result
  }

  return { state, loading, active, effective, load, setClock, tick }
})
