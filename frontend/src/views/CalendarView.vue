<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { Upload } from '@element-plus/icons-vue'
import {
  fetchCalendar,
  fetchScheduleRule,
  importCalendar,
  resetCalendarDay,
  setCalendarDay,
  setCalendarRange,
  toggleHolidayDuty,
  updateScheduleRule,
  type CalendarDayInfo,
  type ScheduleRule,
} from '@/api/admin'
import { errorMessage } from '@/api/http'
import HelpTip from '@/components/HelpTip.vue'
import { useAuthStore } from '@/stores/auth'
import { useDeptPage } from '@/composables/useDeptPage'

function toISO(date: Date): string {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

const currentMonth = ref(new Date())
const days = ref<CalendarDayInfo[]>([])
const loading = ref(false)
const importing = ref(false)
const savingRule = ref(false)
const auth = useAuthStore()

const weekdayOptions = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']

const rule = reactive<ScheduleRule>({
  duty_enabled: true,
  duty_weekdays: [5],
  duty_rest_only: true,
  clean_enabled: true,
  clean_mode: 'first_workday',
  clean_weekdays: [0],
})

const dayMap = computed(() => {
  const map = new Map<string, CalendarDayInfo>()
  for (const item of days.value) map.set(item.day, item)
  return map
})

function inCurrentMonth(day: string): boolean {
  const [year, month] = day.split('-').map(Number)
  return year === currentMonth.value.getFullYear() && month === currentMonth.value.getMonth() + 1
}

const monthItems = computed(() => days.value.filter((item) => inCurrentMonth(item.day)))

const monthSummary = computed(() => {
  const counts = { work: 0, rest: 0, holiday: 0, custom: 0 }
  for (const item of monthItems.value) {
    counts[item.day_type as 'work' | 'rest' | 'holiday'] += 1
    if (item.overridden) counts.custom += 1
  }
  return counts
})

const overrides = computed(() => monthItems.value.filter((item) => item.overridden))

function fetchRange(): { start: string; end: string } {
  const year = currentMonth.value.getFullYear()
  const month = currentMonth.value.getMonth()
  const first = new Date(year, month, 1)
  const start = new Date(first)
  start.setDate(start.getDate() - 7)
  const last = new Date(year, month + 1, 0)
  const end = new Date(last)
  end.setDate(end.getDate() + 7)
  return { start: toISO(start), end: toISO(end) }
}

async function load(deptId: number) {
  const range = fetchRange()
  loading.value = true
  try {
    const [data, ruleData] = await Promise.all([
      fetchCalendar(deptId, range.start, range.end),
      fetchScheduleRule(deptId),
    ])
    days.value = data.items
    applyRule(ruleData)
  } catch (error: any) {
    if (error?.response?.status !== 401) {
      ElMessage.error(errorMessage(error, '日历数据加载失败'))
    }
  } finally {
    loading.value = false
  }
}

function applyRule(data: ScheduleRule) {
  rule.duty_enabled = data.duty_enabled
  rule.duty_weekdays = [...data.duty_weekdays]
  rule.duty_rest_only = data.duty_rest_only
  rule.clean_enabled = data.clean_enabled
  rule.clean_mode = data.clean_mode
  rule.clean_weekdays = [...data.clean_weekdays]
}

const dutyLegend = computed(() => {
  const labels = rule.duty_weekdays.length
    ? rule.duty_weekdays.map((day) => weekdayOptions[day]).join('、')
    : '未选择'
  return rule.duty_rest_only ? `${labels} · 休息日值班` : `${labels} · 值班`
})

const cleanLegend = computed(() => {
  if (!rule.clean_enabled) return '已关闭'
  if (rule.clean_mode === 'every_workday') return '每个工作日'
  if (rule.clean_mode === 'weekday') {
    const labels = rule.clean_weekdays.length
      ? rule.clean_weekdays.map((day) => weekdayOptions[day]).join('、')
      : '未选择'
    return `${labels}（工作日）`
  }
  return '每周首个工作日 / 假期后首日'
})

async function saveRule() {
  const deptId = deptStore.currentId
  if (!deptId) return
  if (rule.duty_enabled && !rule.duty_weekdays.length) {
    ElMessage.warning('请至少选择一个值班日')
    return
  }
  if (rule.clean_enabled && rule.clean_mode === 'weekday' && !rule.clean_weekdays.length) {
    ElMessage.warning('请至少选择一个值日星期')
    return
  }
  savingRule.value = true
  try {
    const result = await updateScheduleRule(deptId, { ...rule })
    applyRule(result)
    const parts: string[] = []
    if (result.created) parts.push(`新增 ${result.created} 个班次`)
    if (result.cancelled) parts.push(`取消 ${result.cancelled} 个班次`)
    ElMessage.success(parts.length ? `规则已保存，${parts.join('，')}` : '规则已保存')
    reload()
  } catch (error) {
    ElMessage.error(errorMessage(error, '保存规则失败'))
  } finally {
    savingRule.value = false
  }
}

const deptStore = useDeptPage(load)

function reload() {
  if (deptStore.currentId) load(deptStore.currentId)
}

watch(currentMonth, () => {
  reload()
})

function info(day: string): CalendarDayInfo | undefined {
  return dayMap.value.get(day)
}

function dayNum(day: string): number {
  return Number(day.slice(8))
}

const todayIso = toISO(new Date())

function numClass(day: string): Record<string, boolean> {
  const current = info(day)
  if (!current) return {}
  return {
    'is-holiday': current.day_type === 'holiday',
    'is-rest': current.day_type === 'rest',
    'is-duty': isDutyDay(day),
  }
}

function isDutyDay(day: string): boolean {
  const current = info(day)
  return !!current && (current.is_duty || current.holiday_duty)
}

function tagType(dayType: string): 'success' | 'warning' | 'danger' {
  if (dayType === 'rest') return 'warning'
  if (dayType === 'holiday') return 'danger'
  return 'success'
}

interface CellLine {
  key: string
  kind: 'duty' | 'clean'
  label: string
  name: string
  pending: boolean
}

function cellLines(day: string): CellLine[] {
  const current = info(day)
  if (!current) return []
  const lines: CellLine[] = []
  const duty = current.assignees.filter((row) => row.duty_type === 'duty')
  const clean = current.assignees.filter((row) => row.duty_type === 'clean')

  if (duty.length) {
    duty.forEach((row, index) =>
      lines.push({
        key: `duty-${index}`,
        kind: 'duty',
        label: '值',
        name: row.person_name,
        pending: false,
      }),
    )
  } else if (current.is_duty || current.holiday_duty) {
    lines.push({ key: 'duty-none', kind: 'duty', label: '值', name: '待排', pending: true })
  }

  if (clean.length) {
    clean.forEach((row, index) =>
      lines.push({
        key: `clean-${index}`,
        kind: 'clean',
        label: '日',
        name: row.person_name,
        pending: false,
      }),
    )
  } else if (current.is_clean) {
    lines.push({ key: 'clean-none', kind: 'clean', label: '日', name: '待排', pending: true })
  }
  return lines
}

function sourceMark(item?: CalendarDayInfo): string {
  if (!item || item.source_kind === 'system') return ''
  if (item.source_kind === 'csv') return '导'
  if (item.source_kind === 'builtin') return '内'
  return '自'
}

function cellTip(day: string): string {
  const current = info(day)
  if (!current) return ''
  const parts = [current.weekday, current.source]
  if (current.overridden) parts.push(`默认 ${current.base_type_label}`)
  if (current.assignees.length) {
    parts.push(
      current.assignees
        .map(
          (row) =>
            `${row.duty_type_label}${row.office_name ? `（${row.office_name}）` : ''} ${row.person_name}`,
        )
        .join('、'),
    )
  } else if (current.is_duty || current.is_clean) {
    parts.push('暂未排班')
  }
  if (current.is_past) parts.push('历史')
  return parts.join(' · ')
}

/* ---------- 单日设置 ---------- */
const dayDialog = reactive({
  visible: false,
  submitting: false,
  day: '',
  weekday: '',
  type: 'work',
  holidayDuty: false,
  source: '',
  baseTypeLabel: '',
  overridden: false,
})

function openDay(day: string) {
  const current = info(day)
  if (!current) return
  dayDialog.day = day
  dayDialog.weekday = current.weekday
  dayDialog.type = current.day_type
  dayDialog.holidayDuty = current.holiday_duty
  dayDialog.source = current.source
  dayDialog.baseTypeLabel = current.base_type_label
  dayDialog.overridden = current.overridden
  dayDialog.visible = true
}

async function submitDay() {
  const deptId = deptStore.currentId
  if (!deptId) return
  dayDialog.submitting = true
  try {
    const before = info(dayDialog.day)
    const result = await setCalendarDay(deptId, dayDialog.day, dayDialog.type)
    let cancelled = result.cancelled
    if (
      dayDialog.type === 'holiday' &&
      before &&
      dayDialog.holidayDuty !== before.holiday_duty
    ) {
      const toggle = await toggleHolidayDuty(deptId, dayDialog.day)
      cancelled += toggle.cancelled
    }
    ElMessage.success(
      cancelled > 0
        ? `已更新日历，取消 ${cancelled} 个不再适用的班次`
        : '已更新日历',
    )
    dayDialog.visible = false
    reload()
  } catch (error) {
    ElMessage.error(errorMessage(error, '设置失败'))
  } finally {
    dayDialog.submitting = false
  }
}

async function resetDay(day: string) {
  const deptId = deptStore.currentId
  if (!deptId) return
  try {
    const result = await resetCalendarDay(deptId, day)
    ElMessage.success(
      result.cancelled > 0
        ? `已恢复默认，取消 ${result.cancelled} 个不再适用的班次`
        : '已恢复默认',
    )
    dayDialog.visible = false
    reload()
  } catch (error) {
    ElMessage.error(errorMessage(error, '恢复默认失败'))
  }
}

/* ---------- 批量设置 ---------- */
const batch = reactive({
  range: [] as string[],
  type: 'rest',
  submitting: false,
})

async function applyBatch() {
  const deptId = deptStore.currentId
  if (!deptId) return
  if (!batch.range || batch.range.length !== 2) {
    ElMessage.warning('请选择日期范围')
    return
  }
  batch.submitting = true
  try {
    const result = await setCalendarRange(deptId, batch.range[0], batch.range[1], batch.type)
    ElMessage.success(
      result.cancelled > 0
        ? `已设置 ${result.days} 天，取消 ${result.cancelled} 个不再适用的班次`
        : `已设置 ${result.days} 天`,
    )
    reload()
  } catch (error) {
    ElMessage.error(errorMessage(error, '批量设置失败'))
  } finally {
    batch.submitting = false
  }
}

/* ---------- 导入日历 ---------- */
async function handleImport(options: { file: File }) {
  const deptId = deptStore.currentId
  if (!deptId) return
  importing.value = true
  try {
    const result = await importCalendar(deptId, options.file)
    ElMessage.success(
      `导入完成：${result.imported} 天，跳过 ${result.skipped} 行，取消 ${result.cancelled} 个班次`,
    )
    reload()
  } catch (error) {
    ElMessage.error(errorMessage(error, '导入失败'))
  } finally {
    importing.value = false
  }
}

const typeOptions = [
  { value: 'work', label: '工作日' },
  { value: 'rest', label: '休息日' },
  { value: 'holiday', label: '节假日' },
]
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>
          日历设置
          <HelpTip text="值班与值日可分别开关，并在“排班规则”中指定日期；节假日值班需在日历上按天开启。" />
        </h1>
      </div>
      <div v-if="auth.canEdit" class="page-actions">
        <el-upload
          :show-file-list="false"
          accept=".csv"
          :http-request="handleImport"
          :disabled="importing"
        >
          <el-button :icon="Upload" :loading="importing">导入日历 CSV</el-button>
        </el-upload>
      </div>
    </div>

    <div class="panel card rule-card">
      <div class="panel-head">
        <div>
          <div class="panel-title">
            排班规则
            <HelpTip text="按部门设置值班与值日是否启用、安排在哪几天；保存后自动补齐或取消未来班次，历史记录不受影响。" />
          </div>
          <div class="panel-sub">值班与值日互不影响，可分别开关和指定日期</div>
        </div>
        <el-button v-if="auth.canEdit" type="primary" :loading="savingRule" @click="saveRule">
          保存规则
        </el-button>
      </div>
      <div class="panel-body rule-body">
        <div class="rule-row">
          <div class="rule-name">
            <el-switch v-model="rule.duty_enabled" :disabled="!auth.canEdit" />
            <span>值班</span>
          </div>
          <div v-if="rule.duty_enabled" class="rule-controls">
            <span class="rule-hint">安排于</span>
            <el-select
              v-model="rule.duty_weekdays"
              multiple
              collapse-tags
              collapse-tags-tooltip
              class="weekday-select"
              :disabled="!auth.canEdit"
            >
              <el-option
                v-for="(label, index) in weekdayOptions"
                :key="label"
                :label="label"
                :value="index"
              />
            </el-select>
            <el-checkbox v-model="rule.duty_rest_only" :disabled="!auth.canEdit">
              仅在休息日
            </el-checkbox>
            <HelpTip
              text="开启“仅在休息日”时，所选星期只有被标记为休息日才安排值班，调休上班不排；关闭后所选星期均安排值班。节假日值班仍在日历上按天开启。"
            />
          </div>
          <span v-else class="rule-hint">已关闭，不再生成值班班次</span>
        </div>
        <div class="rule-row">
          <div class="rule-name">
            <el-switch v-model="rule.clean_enabled" :disabled="!auth.canEdit" />
            <span>值日</span>
          </div>
          <div v-if="rule.clean_enabled" class="rule-controls">
            <el-radio-group v-model="rule.clean_mode" :disabled="!auth.canEdit">
              <el-radio-button value="first_workday">每周第一个工作日</el-radio-button>
              <el-radio-button value="every_workday">每个工作日</el-radio-button>
              <el-radio-button value="weekday">指定星期</el-radio-button>
            </el-radio-group>
            <el-select
              v-if="rule.clean_mode === 'weekday'"
              v-model="rule.clean_weekdays"
              multiple
              collapse-tags
              collapse-tags-tooltip
              class="weekday-select"
              :disabled="!auth.canEdit"
            >
              <el-option
                v-for="(label, index) in weekdayOptions"
                :key="label"
                :label="label"
                :value="index"
              />
            </el-select>
            <HelpTip
              text="值日按办公室分别轮转，仅本办公室人员参与；“每周第一个工作日”遇假期会自动顺延到假期后第一个工作日。"
            />
          </div>
          <span v-else class="rule-hint">已关闭，不再生成值日班次</span>
        </div>
      </div>
    </div>

    <div class="panel card">
      <div class="legend">
        <span class="legend-item"><i class="pip neutral" />工作日</span>
        <span v-if="rule.duty_enabled" class="legend-item">
          <i class="pip duty" />值班 · {{ dutyLegend }}
        </span>
        <span v-else class="legend-item"><i class="pip neutral" />值班已关闭</span>
        <span class="legend-item"><i class="pip danger" />节假日</span>
        <span class="legend-item"><i class="pip clean" />值日 · {{ cleanLegend }}</span>
        <span class="legend-note">格子内「值 / 日」后为当天人员，过去日期为历史记录</span>
        <span class="legend-stats">
          本月：工作日 {{ monthSummary.work }} 天 · 休息日 {{ monthSummary.rest }} 天 ·
          节假日 {{ monthSummary.holiday }} 天 · 自定义 {{ monthSummary.custom }} 天
        </span>
        <HelpTip
          text="右上角「自 / 导 / 内」分别代表手工设置、CSV 导入、内置示例；日历中的值班、值日人员来自排班表，过去日期即历史值班记录。"
        />
      </div>

      <div v-loading="loading" class="calendar-wrap">
        <el-calendar v-model="currentMonth">
          <template #date-cell="{ data }">
            <div
              class="cal-cell"
              :class="{
                'is-out': !inCurrentMonth(data.day),
                'is-readonly': !auth.canEdit,
                'is-past': info(data.day)?.is_past,
                'is-today': data.day === todayIso,
              }"
              :title="cellTip(data.day)"
              @click.stop="auth.canEdit && openDay(data.day)"
            >
              <div class="cal-head">
                <span class="cal-num" :class="numClass(data.day)">{{ dayNum(data.day) }}</span>
                <span
                  v-if="sourceMark(info(data.day))"
                  class="cal-source"
                  :title="info(data.day)?.source"
                >
                  {{ sourceMark(info(data.day)) }}
                </span>
              </div>
              <div class="cal-lines">
                <div
                  v-for="line in cellLines(data.day)"
                  :key="line.key"
                  class="cal-line"
                  :class="[line.kind, { 'is-pending': line.pending }]"
                >
                  <i class="pip" />
                  <span class="cal-line-label">{{ line.label }}</span>
                  <span class="cal-line-name">{{ line.name }}</span>
                </div>
              </div>
            </div>
          </template>
        </el-calendar>
      </div>
    </div>

    <div v-if="auth.canEdit" class="panel card batch-card">
      <div class="panel-head">
        <div>
          <div class="panel-title">
            批量设置
            <HelpTip text="用于春节、国庆等连续假期，或整段调休。" />
          </div>
        </div>
      </div>
      <div class="panel-body">
        <el-form inline class="batch-form" @submit.prevent="applyBatch">
          <el-form-item label="日期范围">
            <el-date-picker
              v-model="batch.range"
              type="daterange"
              range-separator="至"
              start-placeholder="开始日期"
              end-placeholder="结束日期"
              value-format="YYYY-MM-DD"
              :clearable="false"
              class="batch-range"
            />
          </el-form-item>
          <el-form-item label="类型">
            <el-select v-model="batch.type" class="batch-type">
              <el-option
                v-for="option in typeOptions"
                :key="option.value"
                :label="option.label"
                :value="option.value"
              />
            </el-select>
          </el-form-item>
          <el-form-item>
            <el-button type="primary" plain :loading="batch.submitting" @click="applyBatch">
              应用
            </el-button>
          </el-form-item>
        </el-form>
      </div>
    </div>

    <div class="panel card overrides-card">
      <div class="panel-head">
        <div>
          <div class="panel-title">
            本月自定义日期
            <HelpTip text="手工或导入的日期会覆盖默认规则，可恢复为默认。" />
          </div>
        </div>
        <span class="faint">{{ overrides.length }} 天</span>
      </div>
      <el-table :data="overrides" empty-text="本月没有自定义日期" style="width: 100%">
        <el-table-column label="日期" width="130">
          <template #default="{ row }">{{ row.day }} {{ row.weekday }}</template>
        </el-table-column>
        <el-table-column label="默认类型" width="100">
          <template #default="{ row }">
            <span class="faint">{{ row.base_type_label }}</span>
          </template>
        </el-table-column>
        <el-table-column label="当前类型" width="100">
          <template #default="{ row }">
            <el-tag :type="tagType(row.day_type)" effect="light" size="small">
              {{ row.day_type_label }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="来源" width="120" prop="source" />
        <el-table-column label="备注" min-width="160">
          <template #default="{ row }">
            <span :class="{ faint: !row.note }">{{ row.note || '—' }}</span>
          </template>
        </el-table-column>
        <el-table-column
          v-if="auth.canEdit"
          label="操作"
          width="120"
          align="right"
          fixed="right"
          class-name="action-cell"
        >
          <template #default="{ row }">
            <div class="action-buttons">
              <el-button size="small" type="primary" plain @click="resetDay(row.day)">
                恢复默认
              </el-button>
            </div>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-dialog
      v-model="dayDialog.visible"
      :title="`设置 ${dayDialog.day}（${dayDialog.weekday}）`"
      width="min(440px, calc(100vw - 32px))"
    >
      <el-form label-width="96px" @submit.prevent="submitDay">
        <el-form-item label="日期类型">
          <el-radio-group v-model="dayDialog.type">
            <el-radio-button value="work">工作日</el-radio-button>
            <el-radio-button value="rest">休息日</el-radio-button>
            <el-radio-button value="holiday">节假日</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="dayDialog.type === 'holiday'" label="安排值班">
          <el-switch v-model="dayDialog.holidayDuty" />
          <HelpTip text="开启后当天生成值班班次。" />
        </el-form-item>
        <el-form-item v-if="dayDialog.overridden" label="默认类型">
          <span class="muted">{{ dayDialog.baseTypeLabel }}</span>
        </el-form-item>
        <el-form-item label="当前来源">
          <span class="muted">{{ dayDialog.source }}</span>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button
          v-if="dayDialog.overridden"
          type="danger"
          plain
          class="reset-btn"
          @click="resetDay(dayDialog.day)"
        >
          恢复默认
        </el-button>
        <el-button @click="dayDialog.visible = false">取消</el-button>
        <el-button type="primary" :loading="dayDialog.submitting" @click="submitDay">
          保存
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.legend {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
  padding: 14px 18px;
  border-bottom: 1px solid var(--line-soft);
}

.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12.5px;
  color: var(--text-muted);
}

.legend .pip {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  display: inline-block;
}

.legend .pip.neutral {
  background: var(--text-faint);
  opacity: 0.6;
}

.legend .pip.duty {
  background: #f59e0b;
}

.legend .pip.clean {
  background: #10b981;
}

.legend .pip.danger {
  background: #dc2626;
}

.legend-stats {
  margin-left: auto;
  font-size: 12.5px;
  color: var(--text-muted);
}

.legend-note {
  font-size: 12.5px;
  color: var(--text-faint);
  padding-left: 8px;
  border-left: 1px solid var(--line);
}

.rule-card {
  margin-bottom: 16px;
}

.rule-body {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.rule-row {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.rule-name {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 84px;
  font-weight: 600;
}

.rule-controls {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.rule-hint {
  font-size: 12.5px;
  color: var(--text-muted);
}

.weekday-select {
  width: 190px;
}

.calendar-wrap {
  padding: 8px 14px 16px;
}

.calendar-wrap :deep(.el-calendar) {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 12px;
  overflow: hidden;
  box-shadow: var(--shadow-card);
}

.calendar-wrap :deep(.el-calendar__header) {
  padding: 10px 14px;
  background: var(--soft-bg);
  border-bottom: 1px solid var(--line);
}

.calendar-wrap :deep(.el-calendar__title) {
  font-size: 15px;
  font-weight: 600;
}

.calendar-wrap :deep(.el-calendar__body) {
  padding: 0;
}

.calendar-wrap :deep(.el-calendar-table) {
  border-collapse: collapse;
  table-layout: fixed;
}

.calendar-wrap :deep(.el-calendar-table thead th) {
  font-size: 12.5px;
  color: var(--text-muted);
  font-weight: 600;
  padding: 9px 0;
  background: var(--table-head);
  border: 1px solid var(--line);
}

.calendar-wrap :deep(.el-calendar-table td) {
  border: 1px solid var(--line);
  background: var(--card);
  vertical-align: top;
}

/* 非本月日期压暗，明确当前月份范围 */
.calendar-wrap :deep(.el-calendar-table td.prev-month),
.calendar-wrap :deep(.el-calendar-table td.next-month) {
  background: var(--soft-bg);
}

.calendar-wrap :deep(.el-calendar-table td.prev-month .el-calendar-day),
.calendar-wrap :deep(.el-calendar-table td.next-month .el-calendar-day) {
  opacity: 0.55;
}

.calendar-wrap :deep(.el-calendar-table td.is-selected) {
  background: var(--brand-soft);
  box-shadow: inset 0 0 0 2px var(--brand);
}

.calendar-wrap :deep(.el-calendar-day) {
  height: 84px;
  padding: 6px 8px;
}

.cal-cell {
  height: 100%;
  min-width: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 2px 1px;
  cursor: pointer;
  border-radius: 4px;
  outline: none;
  transition: background 0.16s ease;
}

.cal-cell.is-readonly {
  cursor: default;
}

.cal-cell:hover {
  background: var(--hover-bg);
}

.cal-head {
  display: flex;
  align-items: center;
  gap: 6px;
}

.cal-num {
  font-size: 13.5px;
  font-weight: 600;
  color: var(--text);
  font-variant-numeric: tabular-nums;
}

.cal-num.is-holiday {
  color: #dc2626;
}

.cal-num.is-rest {
  color: var(--text-faint);
}

.cal-num.is-duty {
  color: #b45309;
}

.cal-cell.is-today .cal-num {
  color: var(--brand);
  text-decoration: underline;
  text-decoration-thickness: 2px;
  text-underline-offset: 3px;
}

.is-out .cal-num,
.is-out .cal-lines,
.is-out .cal-source {
  opacity: 0.42;
}

.cal-lines {
  margin-top: auto;
  display: flex;
  flex-direction: column;
  gap: 1px;
  min-width: 0;
}

.cal-line {
  display: flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
  font-size: 11px;
  line-height: 15px;
  color: var(--text-muted);
}

.cal-line .pip {
  width: 5px;
  height: 5px;
  flex: 0 0 5px;
  border-radius: 50%;
}

.cal-line.duty .pip {
  background: #f59e0b;
}

.cal-line.clean .pip {
  background: #10b981;
}

.cal-line.is-pending {
  color: var(--text-faint);
}

.cal-line.is-pending .pip {
  background: transparent;
  border: 1px solid currentColor;
}

.cal-line-label {
  font-size: 10px;
  color: var(--text-faint);
}

.cal-line-name {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.cal-cell.is-past .cal-line-name {
  color: var(--text-faint);
}

.cal-source {
  margin-left: auto;
  font-size: 9.5px;
  line-height: 1;
  color: var(--brand);
  opacity: 0.7;
}

.batch-card {
  margin-top: 16px;
}

.overrides-card {
  margin-top: 16px;
}

.batch-form :deep(.el-form-item) {
  margin-bottom: 0;
  margin-right: 16px;
}

.batch-range {
  width: 260px;
}

.batch-type {
  width: 120px;
}

.reset-btn {
  margin-right: auto;
}

@media (max-width: 767px) {
  .rule-row {
    align-items: flex-start;
  }

  .rule-name {
    min-width: 72px;
  }

  .weekday-select {
    width: 100%;
  }

  .legend {
    padding: 12px 14px;
  }

  .legend-stats {
    margin-left: 0;
    width: 100%;
  }

  .calendar-wrap {
    padding: 4px 6px 12px;
  }

  .calendar-wrap :deep(.el-calendar-day) {
    height: 76px;
    padding: 4px;
  }

  .cal-line {
    font-size: 10px;
    line-height: 13px;
    gap: 3px;
  }

  .cal-line-label {
    display: none;
  }

  .batch-form :deep(.el-form-item) {
    width: 100%;
    margin-right: 0;
    display: block;
    margin-bottom: 12px;
  }

  .batch-form :deep(.el-form-item__label) {
    display: block;
    padding: 0 0 4px;
    line-height: 1.4;
    text-align: left;
  }

  .batch-form :deep(.el-form-item__content) {
    margin-left: 0;
  }

  .batch-range,
  .batch-type {
    width: 100%;
  }
}
</style>
