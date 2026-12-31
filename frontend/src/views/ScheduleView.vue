<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  assignSlot,
  cancelSlot,
  deleteSlots,
  fetchCandidates,
  fetchSchedule,
  generateSchedule,
  resetSchedule,
  type Candidate,
  type ScheduleItem,
  type ScheduleResponse,
} from '@/api/admin'
import { errorMessage } from '@/api/http'
import HelpTip from '@/components/HelpTip.vue'
import ScheduleTimeline from '@/components/ScheduleTimeline.vue'
import { useAuthStore } from '@/stores/auth'
import { useDepartmentStore } from '@/stores/department'

type DutyType = '' | 'duty' | 'clean'
type TabName = 'all' | 'duty' | 'clean'
type ViewMode = 'list' | 'timeline'

const PAGE_SIZE = 20
const TIMELINE_PAGE_SIZE = 500

const auth = useAuthStore()
const deptStore = useDepartmentStore()

function toISO(date: Date): string {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

function defaultRange(): [string, string] {
  const start = new Date()
  start.setHours(0, 0, 0, 0)
  const end = new Date(start)
  // 默认展示未来两个月（约 60 天）的班次
  end.setDate(end.getDate() + 60)
  return [toISO(start), toISO(end)]
}

const draftRange = ref<[string, string]>(defaultRange())
const draftDuty = ref<DutyType>('')
const draftOffice = ref<number | ''>('')

const applied = reactive({
  range: [...defaultRange()] as [string, string],
  duty: '' as DutyType,
  office: '' as number | '',
})

const activeTab = ref<TabName>('all')
const viewMode = ref<ViewMode>('timeline')
const page = ref(1)
const loading = ref(false)
const generating = ref(false)
const deleting = ref(false)
const resetVisible = ref(false)
const resetSubmitting = ref(false)
const resetIncludeUnavailable = ref(true)
const resetRegenerate = ref(true)
const data = ref<ScheduleResponse | null>(null)
const selectedSlots = ref<ScheduleItem[]>([])

const pageSize = computed(() =>
  viewMode.value === 'timeline' ? TIMELINE_PAGE_SIZE : PAGE_SIZE,
)

const items = computed(() => data.value?.items ?? [])
const offices = computed(() => data.value?.offices ?? [])
const total = computed(() => data.value?.total ?? 0)
const summary = computed(
  () => data.value?.summary ?? { upcoming: 0, pending: 0, unfilled: 0, iou: 0 },
)

const statCards = computed(() => [
  { label: '未来班次', value: summary.value.upcoming },
  { label: '待确认', value: summary.value.pending },
  { label: '待补班次', value: summary.value.unfilled },
  { label: '待履约换班', value: summary.value.iou },
])

async function load() {
  const deptId = deptStore.currentId
  if (!deptId) return
  loading.value = true
  try {
    data.value = await fetchSchedule(deptId, {
      start: applied.range[0],
      end: applied.range[1],
      duty_type: applied.duty,
      office_id: applied.office,
      page: page.value,
      page_size: pageSize.value,
    })
  } catch (error: any) {
    if (error?.response?.status !== 401) {
      ElMessage.error(errorMessage(error, '排班数据加载失败'))
    }
  } finally {
    loading.value = false
  }
}

onMounted(async () => {
  const idBefore = deptStore.currentId
  if (!deptStore.loaded) {
    try {
      await deptStore.load()
    } catch (error: any) {
      if (error?.response?.status !== 401) {
        ElMessage.error(errorMessage(error, '部门列表加载失败'))
      }
      return
    }
  }
  if (deptStore.currentId === idBefore) await load()
})

watch(
  () => deptStore.currentId,
  () => {
    if (!deptStore.currentId) return
    page.value = 1
    load()
  },
)

function applyFilters() {
  const range = draftRange.value
  applied.range = range && range.length === 2 ? [range[0], range[1]] : defaultRange()
  applied.duty = draftDuty.value
  applied.office = typeof draftOffice.value === 'number' ? draftOffice.value : ''
  activeTab.value = applied.duty === '' ? 'all' : (applied.duty as TabName)
  page.value = 1
  load()
}

function resetFilters() {
  draftRange.value = defaultRange()
  draftDuty.value = ''
  draftOffice.value = ''
  applyFilters()
}

function handleTabChange(name: TabName) {
  const duty: DutyType = name === 'all' ? '' : name
  draftDuty.value = duty
  applied.duty = duty
  page.value = 1
  load()
}

function handlePageChange(next: number) {
  page.value = next
  load()
}

watch(viewMode, () => {
  page.value = 1
  selectedSlots.value = []
  load()
})

const todayIso = toISO(new Date())

function isPast(row: ScheduleItem): boolean {
  return row.day < todayIso
}

type Preset = 'prev60' | 'next60' | 'month'

function applyPreset(preset: Preset) {
  const start = new Date()
  start.setHours(0, 0, 0, 0)
  if (preset === 'prev60') {
    const from = new Date(start)
    from.setDate(from.getDate() - 60)
    draftRange.value = [toISO(from), toISO(start)]
  } else if (preset === 'next60') {
    const end = new Date(start)
    end.setDate(end.getDate() + 60)
    draftRange.value = [toISO(start), toISO(end)]
  } else {
    const first = new Date(start.getFullYear(), start.getMonth(), 1)
    const last = new Date(start.getFullYear(), start.getMonth() + 1, 0)
    draftRange.value = [toISO(first), toISO(last)]
  }
  applyFilters()
}

async function handleDelete(rows: ScheduleItem[]) {
  const deptId = deptStore.currentId
  if (!deptId || rows.length === 0) return
  deleting.value = true
  try {
    const result = await deleteSlots(
      deptId,
      rows.map((row) => row.slot_id),
    )
    ElMessage.success(`已删除 ${result.removed} 个班次`)
    selectedSlots.value = []
    await load()
  } catch (error) {
    ElMessage.error(errorMessage(error, '删除失败'))
  } finally {
    deleting.value = false
  }
}

async function handleBatchDelete() {
  if (!selectedSlots.value.length) return
  try {
    await ElMessageBox.confirm(
      `将删除选中的 ${selectedSlots.value.length} 个班次，通知记录一并清除，且不会被自动重新生成。`,
      '删除班次',
      { confirmButtonText: '确认删除', cancelButtonText: '取消', type: 'warning' },
    )
  } catch {
    return
  }
  await handleDelete(selectedSlots.value)
}

async function handleGenerate() {
  const deptId = deptStore.currentId
  if (!deptId) {
    ElMessage.warning('请先选择部门')
    return
  }
  generating.value = true
  try {
    const result = await generateSchedule(deptId, applied.range[0], applied.range[1])
    const parts = [`已补齐 ${result.created} 个班次`]
    if (result.restored) parts.push(`恢复 ${result.restored} 个`)
    parts.push(`分配 ${result.assigned} 个`)
    if (result.unfilled) parts.push(`待补 ${result.unfilled} 个`)
    if (result.cancelled) parts.push(`取消 ${result.cancelled} 个`)
    ElMessage.success(parts.join('，'))
    page.value = 1
    await load()
  } catch (error) {
    ElMessage.error(errorMessage(error, '生成排班失败'))
  } finally {
    generating.value = false
  }
}

/* ---------- 重置排班 ---------- */
function openReset() {
  resetIncludeUnavailable.value = true
  resetRegenerate.value = true
  resetVisible.value = true
}

async function submitReset() {
  const deptId = deptStore.currentId
  if (!deptId) {
    ElMessage.warning('请先选择部门')
    return
  }
  resetSubmitting.value = true
  try {
    const result = await resetSchedule(
      deptId,
      resetIncludeUnavailable.value,
      resetRegenerate.value,
    )
    const parts = [`清除 ${result.slots} 个班次、${result.assignments} 条分配`]
    if (result.credits) parts.push(`返岗额度 ${result.credits} 条`)
    if (result.ious) parts.push(`换班记录 ${result.ious} 条`)
    if (result.unavailable) parts.push(`出差/请假 ${result.unavailable} 条`)
    if (result.generated?.created) parts.push(`已按名单顺序重新生成 ${result.generated.created} 个班次`)
    ElMessage.success(`已重置：${parts.join('，')}`)
    resetVisible.value = false
    selectedSlots.value = []
    await load()
  } catch (error) {
    ElMessage.error(errorMessage(error, '重置排班失败'))
  } finally {
    resetSubmitting.value = false
  }
}

/* ---------- 调整弹窗 ---------- */
const adjustVisible = ref(false)
const adjustLoading = ref(false)
const adjustSubmitting = ref(false)
const activeSlot = ref<ScheduleItem | null>(null)
const candidates = ref<Candidate[]>([])
const selectedPerson = ref<number | null>(null)

/** 候选人下拉：若当前人员不在候选人里（停用/请假等），补一条“当前”选项，避免只显示人员编号 */
const personOptions = computed(() => {
  const list = candidates.value.map((person) => ({
    id: person.id,
    label: person.office_name ? `${person.name}（${person.office_name}）` : person.name,
  }))
  const current = activeSlot.value?.assignment
  if (current && !list.some((item) => item.id === current.person_id)) {
    list.unshift({ id: current.person_id, label: `${current.person_name}（当前）` })
  }
  return list
})

async function openAdjust(row: ScheduleItem) {
  activeSlot.value = row
  selectedPerson.value = row.assignment?.person_id ?? null
  candidates.value = []
  adjustVisible.value = true
  adjustLoading.value = true
  try {
    candidates.value = await fetchCandidates(row.slot_id)
  } catch (error: any) {
    if (error?.response?.status !== 401) {
      ElMessage.error(errorMessage(error, '候选人加载失败'))
    }
  } finally {
    adjustLoading.value = false
  }
}

async function submitAdjust() {
  if (!activeSlot.value) return
  if (!selectedPerson.value) {
    ElMessage.warning('请选择要指派的人员')
    return
  }
  adjustSubmitting.value = true
  try {
    await assignSlot(activeSlot.value.slot_id, selectedPerson.value)
    ElMessage.success('已调整值班人员')
    adjustVisible.value = false
    await load()
  } catch (error) {
    ElMessage.error(errorMessage(error, '调整失败'))
  } finally {
    adjustSubmitting.value = false
  }
}

async function handleCancel(row: ScheduleItem) {
  try {
    await cancelSlot(row.slot_id)
    ElMessage.success('已取消该班次')
    await load()
  } catch (error) {
    ElMessage.error(errorMessage(error, '取消失败'))
  }
}

/* ---------- 展示辅助 ---------- */
function statusTagType(row: ScheduleItem): 'success' | 'warning' | 'info' | 'danger' {
  if (!row.assignment) {
    if (row.slot_status === 'unfilled') return 'danger'
    if (row.slot_status === 'cancelled' || row.slot_status === 'cancelled_calendar') return 'info'
    return 'warning'
  }
  switch (row.assignment.status) {
    case 'confirmed':
      return 'success'
    case 'pending':
      return 'warning'
    default:
      return 'info'
  }
}

function statusLabel(row: ScheduleItem): string {
  return row.assignment?.status_label ?? row.slot_status_label
}

function dateLabel(row: ScheduleItem): string {
  return `${row.day.slice(5)} ${row.weekday}`
}

function initial(name: string): string {
  return name ? name.slice(0, 1) : '?'
}
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>
          排班表
          <HelpTip text="值班与值日是否启用、安排在哪几天，由“日历设置 → 排班规则”决定；节假日值班需在日历上按天开启。" />
        </h1>
      </div>
      <div v-if="auth.canEdit" class="page-actions">
        <HelpTip text="系统已自动补齐未来 60 天班次，并会随日历、请假出差、换班实时调整；仅在想排出更大范围、恢复被手动取消/删除的班次时手动点击。补齐不会改动已有人且未取消的班次。" />
        <el-button type="primary" :loading="generating" @click="handleGenerate">补齐排班</el-button>
        <HelpTip text="重置排班 = 清空该部门全部班次与历史分配、通知与操作记录、返岗优先额度、换班欠班，并把轮转光标归零；人员、办公室、日历与规则保留。默认重置后立即按人员管理里的顺序生成未来 60 天。" />
        <el-button type="danger" plain @click="openReset">重置排班</el-button>
      </div>
    </div>

    <div class="stats">
      <div v-for="card in statCards" :key="card.label" class="stat card">
        <div class="stat-label">{{ card.label }}</div>
        <div class="stat-value">{{ card.value }}</div>
      </div>
    </div>

    <div class="panel card">
      <div class="filters">
        <el-form inline class="filters-form" @submit.prevent="applyFilters">
          <el-form-item label="日期范围">
            <el-date-picker
              v-model="draftRange"
              type="daterange"
              range-separator="至"
              start-placeholder="开始日期"
              end-placeholder="结束日期"
              value-format="YYYY-MM-DD"
              :clearable="false"
              class="range-picker"
            />
          </el-form-item>
          <el-form-item label="班次">
            <el-select v-model="draftDuty" class="duty-select" placeholder="全部">
              <el-option label="全部" value="" />
              <el-option label="值班" value="duty" />
              <el-option label="值日" value="clean" />
            </el-select>
          </el-form-item>
          <el-form-item label="办公室">
            <el-select v-model="draftOffice" class="office-select" placeholder="全部">
              <el-option label="全部" value="" />
              <el-option v-for="office in offices" :key="office.id" :label="office.name" :value="office.id" />
            </el-select>
          </el-form-item>
          <el-form-item class="filter-actions">
            <el-button type="primary" plain @click="applyFilters">查询</el-button>
            <el-button text @click="resetFilters">重置</el-button>
          </el-form-item>
        </el-form>
        <div class="presets">
          <span class="presets-label">快捷范围</span>
          <el-button size="small" text @click="applyPreset('prev60')">过去两月</el-button>
          <el-button size="small" text @click="applyPreset('month')">本月</el-button>
          <el-button size="small" text @click="applyPreset('next60')">未来两月</el-button>
        </div>
      </div>

      <div class="tabs-body">
        <el-tabs v-model="activeTab" @tab-change="handleTabChange">
          <el-tab-pane label="全部" name="all" />
          <el-tab-pane label="值班" name="duty" />
          <el-tab-pane label="值日" name="clean" />
        </el-tabs>
        <div class="view-switch">
          <el-radio-group v-model="viewMode" size="small">
            <el-radio-button value="list">列表</el-radio-button>
            <el-radio-button value="timeline">时间线</el-radio-button>
          </el-radio-group>
        </div>
      </div>

      <div v-if="auth.canEdit && viewMode === 'list' && selectedSlots.length" class="bulk-bar">
        <span>已选 {{ selectedSlots.length }} 个班次</span>
        <el-button size="small" type="danger" plain :loading="deleting" @click="handleBatchDelete">
          批量删除
        </el-button>
      </div>

      <div v-show="viewMode === 'list'" class="table-wrap">
        <el-table
          v-loading="loading"
          :data="items"
          empty-text="该时间范围内暂无班次"
          style="width: 100%"
          @selection-change="(rows: ScheduleItem[]) => (selectedSlots = rows)"
        >
          <el-table-column v-if="auth.canEdit" type="selection" width="44" />
          <el-table-column label="日期" width="150">
            <template #default="{ row }">
              <span>{{ dateLabel(row) }}</span>
              <el-tag v-if="isPast(row)" size="small" effect="plain" type="info" class="past-tag">
                历史
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="类型" width="92">
            <template #default="{ row }">
              <el-tag
                :type="row.duty_type === 'duty' ? 'warning' : 'success'"
                effect="light"
                size="small"
                round
              >
                {{ row.duty_type_label }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="办公室" width="96">
            <template #default="{ row }">{{ row.office_name || '—' }}</template>
          </el-table-column>
          <el-table-column label="人员" min-width="150">
            <template #default="{ row }">
              <div v-if="row.assignment" class="person">
                <span class="dot">{{ initial(row.assignment.person_name) }}</span>
                <span>{{ row.assignment.person_name }}</span>
              </div>
              <span v-else class="unassigned">待分配</span>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="118">
            <template #default="{ row }">
              <el-tag :type="statusTagType(row)" effect="plain" size="small">
                {{ statusLabel(row) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="截止时间" width="160">
            <template #default="{ row }">
              <span :class="{ 'text-faint': !row.assignment }">
                {{ row.assignment?.deadline || '—' }}
              </span>
            </template>
          </el-table-column>
          <el-table-column
            v-if="auth.canEdit"
            label="操作"
            width="232"
            align="right"
            fixed="right"
            class-name="action-cell"
          >
            <template #default="{ row }">
              <div class="action-buttons">
                <el-button size="small" type="primary" plain @click="openAdjust(row)">
                  调整
                </el-button>
                <el-popconfirm
                  title="确认取消该班次？"
                  confirm-button-text="取消班次"
                  cancel-button-text="返回"
                  width="220"
                  @confirm="handleCancel(row)"
                >
                  <template #reference>
                    <el-button
                      size="small"
                      type="danger"
                      plain
                      :disabled="!row.assignment"
                    >
                      取消
                    </el-button>
                  </template>
                </el-popconfirm>
                <el-popconfirm
                  title="删除会清空该班次与通知记录；下次点击“生成排班”会按轮转重新补上。确认删除？"
                  confirm-button-text="删除"
                  cancel-button-text="返回"
                  width="240"
                  @confirm="handleDelete([row])"
                >
                  <template #reference>
                    <el-button size="small" text type="danger">删除</el-button>
                  </template>
                </el-popconfirm>
              </div>
            </template>
          </el-table-column>
        </el-table>
      </div>

      <div v-show="viewMode === 'timeline'" class="table-wrap timeline-wrap">
        <ScheduleTimeline :items="items" :loading="loading" @select="openAdjust" />
      </div>

      <div v-if="viewMode === 'list'" class="pager">
        <el-pagination
          layout="total, prev, pager, next"
          :total="total"
          :page-size="pageSize"
          :current-page="page"
          @current-change="handlePageChange"
        />
      </div>
    </div>

    <el-dialog v-model="resetVisible" title="重置排班" width="480px">
      <div class="reset-hint">
        将清空当前部门的全部班次与人员分配（含历史记录）、通知与操作日志、返岗优先额度、换班欠班，并把轮转光标归零。
        人员、办公室、日历与排班规则不受影响；勾选下方选项时会立即按人员管理里的顺序生成未来 60 天。
      </div>
      <el-checkbox v-model="resetIncludeUnavailable" class="reset-check">
        同时清空出差/请假登记
      </el-checkbox>
      <el-checkbox v-model="resetRegenerate" class="reset-check">
        重置后立即按当前顺序生成未来 60 天
      </el-checkbox>
      <template #footer>
        <el-button @click="resetVisible = false">取消</el-button>
        <el-button type="danger" :loading="resetSubmitting" @click="submitReset">
          确认重置
        </el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="adjustVisible" title="调整值班人员" width="420px">
      <div v-if="activeSlot" class="slot-meta">
        <span>{{ dateLabel(activeSlot) }}</span>
        <span>{{ activeSlot.duty_type_label }}</span>
        <span>{{ activeSlot.office_name || '—' }}</span>
        <span>当前：{{ activeSlot.assignment?.person_name || '待分配' }}</span>
      </div>
      <el-form label-width="64px" @submit.prevent="submitAdjust">
        <el-form-item label="人员">
          <el-select
            v-model="selectedPerson"
            filterable
            placeholder="请选择人员"
            :loading="adjustLoading"
            :disabled="adjustLoading"
            style="width: 100%"
          >
            <el-option
              v-for="person in personOptions"
              :key="person.id"
              :label="person.label"
              :value="person.id"
            />
          </el-select>
        </el-form-item>
      </el-form>
      <div v-if="!adjustLoading && candidates.length === 0" class="dialog-hint">
        暂无符合条件的候选人。
      </div>
      <div v-else class="dialog-hint">
        手动调整会自动保持轮转公平：提前值班的人轮到其班次时跳过，被替换的人接手其后续班次。
      </div>
      <template #footer>
        <el-button @click="adjustVisible = false">取消</el-button>
        <el-button type="primary" :loading="adjustSubmitting" @click="submitAdjust">确定</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.page-actions {
  display: flex;
  gap: 10px;
  align-items: center;
}

.stats {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
  margin-bottom: 16px;
}

.stat {
  padding: 14px 16px;
}

.stat-label {
  font-size: 12px;
  color: var(--text-muted);
}

.stat-value {
  font-size: 23px;
  font-weight: 600;
  margin-top: 8px;
  letter-spacing: 0.3px;
}

.panel {
  overflow: hidden;
}

.filters {
  padding: 16px 18px 2px;
  border-bottom: 1px solid var(--line-soft);
}

.filters-form :deep(.el-form-item) {
  margin-bottom: 14px;
  margin-right: 16px;
}

.filters-form :deep(.el-form-item__label) {
  font-size: 12.5px;
  color: #4b5563;
  padding-right: 8px;
}

.range-picker {
  width: 260px;
}

.duty-select {
  width: 120px;
}

.office-select {
  width: 132px;
}

.tabs-body {
  padding: 4px 18px 0;
  display: flex;
  align-items: center;
  gap: 12px;
}

.tabs-body :deep(.el-tabs) {
  flex: 1;
  min-width: 0;
}

.view-switch {
  flex-shrink: 0;
  padding-top: 4px;
}

.presets {
  display: flex;
  align-items: center;
  gap: 2px;
  padding: 0 0 8px;
}

.presets-label {
  font-size: 12px;
  color: var(--text-faint);
  margin-right: 4px;
}

.bulk-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin: 10px 18px 0;
  padding: 8px 12px;
  border-radius: 8px;
  background: var(--soft-bg);
  border: 1px solid var(--line-soft);
  font-size: 12.5px;
  color: var(--text-muted);
}

.past-tag {
  margin-left: 6px;
  transform: scale(0.86);
  transform-origin: left center;
}

.timeline-wrap {
  padding-bottom: 6px;
}

.tabs-body :deep(.el-tabs__header) {
  margin-bottom: 0;
}

.tabs-body :deep(.el-tabs__nav-wrap::after) {
  height: 1px;
  background: var(--line-soft);
}

.tabs-body :deep(.el-tabs__item) {
  font-size: 13.5px;
  height: 44px;
  color: var(--text-muted);
}

.tabs-body :deep(.el-tabs__item.is-active) {
  color: var(--brand);
  font-weight: 600;
}

.tabs-body :deep(.el-tabs__active-bar) {
  background: var(--brand);
}

.table-wrap {
  padding: 8px 18px 0;
}

.person {
  display: flex;
  align-items: center;
  gap: 8px;
}

.person .dot {
  width: 24px;
  height: 24px;
  border-radius: 50%;
  background: #f3f4f6;
  color: #4b5563;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 11px;
  font-weight: 600;
  flex-shrink: 0;
}

.unassigned {
  color: var(--text-faint);
}

.text-faint {
  color: var(--text-faint);
}

.pager {
  display: flex;
  justify-content: flex-end;
  padding: 14px 18px 18px;
}

.pager :deep(.el-pagination) {
  font-size: 12.5px;
}

.slot-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  font-size: 12.5px;
  color: var(--text-muted);
  background: #fafbfc;
  border: 1px solid var(--line-soft);
  border-radius: 8px;
  padding: 10px 12px;
  margin-bottom: 16px;
}

.dialog-hint {
  font-size: 12.5px;
  color: var(--text-faint);
  padding-left: 64px;
}

.reset-hint {
  font-size: 13px;
  line-height: 1.7;
  color: var(--text-muted);
}

.reset-check {
  margin-top: 14px;
}

@media (max-width: 767px) {
  .stats {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .filters {
    padding: 14px 14px 0;
  }

  .filters-form :deep(.el-form-item) {
    width: 100%;
    margin-right: 0;
    display: block;
  }

  .filters-form :deep(.el-form-item__label) {
    display: block;
    padding: 0 0 4px;
    line-height: 1.4;
    text-align: left;
  }

  .filters-form :deep(.el-form-item__content) {
    margin-left: 0;
    width: 100%;
  }

  .range-picker,
  .duty-select,
  .office-select {
    width: 100%;
  }

  .tabs-body,
  .table-wrap {
    padding-left: 14px;
    padding-right: 14px;
  }

  .pager {
    padding: 12px 14px 16px;
    justify-content: center;
  }
}
</style>
