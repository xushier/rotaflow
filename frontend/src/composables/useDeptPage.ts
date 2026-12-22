import { onMounted, watch } from 'vue'
import { useDepartmentStore } from '@/stores/department'

/**
 * 部门级页面通用逻辑：首次加载部门列表，并在当前部门变化时重新载入数据。
 * 同一个部门只触发一次，避免初始化阶段的重复请求。
 */
export function useDeptPage(loader: (deptId: number) => void | Promise<void>) {
  const deptStore = useDepartmentStore()
  let lastId: number | null = null

  async function run(id: number | null) {
    if (!id || id === lastId) return
    lastId = id
    await loader(id)
  }

  onMounted(async () => {
    if (!deptStore.loaded) {
      try {
        await deptStore.load()
      } catch {
        // 部门列表加载失败时由布局统一提示，这里不重复弹窗
      }
    }
    await run(deptStore.currentId)
  })

  watch(
    () => deptStore.currentId,
    (id) => {
      run(id)
    },
  )

  return deptStore
}
