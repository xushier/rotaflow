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
  setHolidayDutyRange,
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
  holiday_duty: true,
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
  rule.holiday_duty = data.holiday_duty
  rule.clean_enabled = data.clean_enabled
  rule.clean_mode = data.clean_mode
  rule.clean_weekdays = [...data.clean_weekdays]
}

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
    if (result.restored) parts.push(`恢复 ${result.restored} 个班次`)
    if (result.cancelled) parts.push(`取消 ${result.cancelled} 个班次`)
    ElMessage.success(parts.length ? `规则已保存，${parts.join('，')}` : '规则已保存')
    reload()
  } catch (error) {
    ElMessage.error(errorMessage(error, '保存规则失败'))
  } finally {
    savingRule.value = false
  }
}

const holidayRangeVisible = ref(false)
const savingHolidayRange = ref(false)
const holidayRange = reactive({ start: '', end: '', enabled: true })

function openHolidayRange() {
  const holidays = monthItems.value.filter((item) => item.day_type === 'holiday')
  const today = toISO(new Date())
  holidayRange.start = holidays[0]?.day || today
  holidayRange.end = holidays[holidays.length - 1]?.day || today
  holidayRange.enabled = true
  holidayRangeVisible.value = true
}

async function saveHolidayRange() {
  const deptId = deptStore.currentId
  if (!deptId) return
  if (!holidayRange.start || !holidayRange.end) {
    ElMessage.warning('请选择起止日期')
    return
  }
  if (holidayRange.end < holidayRange.start) {
    ElMessage.warning('结束日期不能早于开始日期')
    return
  }
  savingHolidayRange.value = true
  try {
    const result = await setHolidayDutyRange(deptId, { ...holidayRange })
    const parts = [`${result.days} 天已${result.enabled ? '开启' : '关闭'}值班`]
    if (result.created) parts.push(`新增 ${result.created} 个班次`)
    if (result.cancelled) parts.push(`取消 ${result.cancelled} 个班次`)
    ElMessage.success(parts.join('，'))
    holidayRangeVisible.value = false
    reload()
  } catch (error) {
    ElMessage.error(errorMessage(error, '设置假期值班失败'))
  } finally {
    savingHolidayRange.value = false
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
  }
}

/** 整格底色：只用今天、值班、值日三种填充色，其余留白 */
function fillClass(day: string): string {
  const current = info(day)
  if (!current) return ''
  if (day === todayIso) return 'fill-today'
  if (current.is_duty || current.holiday_duty) return 'fill-duty'
  if (current.is_clean) return 'fill-clean'
  return ''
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
  if (!item) return ''
  if (item.source_kind === 'csv') return '导'
  if (item.source_kind === 'manual') return '自'
  return ''
}

/** 格子右上角小字：优先显示节日，否则显示农历 */
function cellNote(day: string): { text: string; festival: boolean } {
  const current = info(day)
  if (!current) return { text: '', festival: false }
  if (current.festival) return { text: current.festival, festival: true }
  return { text: current.lunar, festival: false }
}

function cellTip(day: string): string {
  const current = info(day)
  if (!current) return ''
  const parts = [current.weekday]
  if (current.lunar) parts.push(`农历${current.lunar}`)
  if (current.festival && current.festival !== current.lunar) parts.push(current.festival)
  parts.push(current.source)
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

/** 日历调整后统一提示取消 / 恢复 / 指派的班次数量 */
function syncMessage(prefix: string, result: {
  cancelled: number
  restored: number
  assigned: number
}): string {
  const parts: string[] = []
  if (result.restored) parts.push(`恢复 ${result.restored} 个班次`)
  if (result.cancelled) parts.push(`取消 ${result.cancelled} 个班次`)
  if (result.assigned) parts.push(`指派 ${result.assigned} 人`)
  return parts.length ? `${prefix}，${parts.join('，')}` : prefix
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
  lunar: '',
  festival: '',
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
  dayDialog.lunar = current.lunar
  dayDialog.festival = current.festival
  dayDialog.visible = true
}

async function submitDay() {
  const deptId = deptStore.currentId
  if (!deptId) return
  dayDialog.submitting = true
  try {
    const before = info(dayDialog.day)
    const result = await setCalendarDay(deptId, dayDialog.day, dayDialog.type)
    let extra = { cancelled: 0, restored: 0, assigned: 0 }
    if (
      dayDialog.type === 'holiday' &&
      before &&
      dayDialog.holidayDuty !== before.holiday_duty
    ) {
      const toggle = await toggleHolidayDuty(deptId, dayDialog.day)
      extra = {
        cancelled: toggle.cancelled,
        restored: toggle.restored,
        assigned: toggle.assigned,
      }
    }
    ElMessage.success(
      syncMessage('已更新日历', {
        cancelled: result.cancelled + extra.cancelled,
        restored: result.restored + extra.restored,
        assigned: result.assigned + extra.assigned,
      }),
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
    ElMessage.success(syncMessage('已恢复默认', result))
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
    ElMessage.success(syncMessage(`已设置 ${result.days} 天`, result))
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
      syncMessage(
        `导入完成：${result.imported} 天，跳过 ${result.skipped} 行`,
        result,
      ),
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
          <HelpTip text="日历已内置法定节假日、农历与周末：节假日自动不排值班，休息日按排班规则中的星期安排，只有调休上班等特殊情况才需要手动调整。" />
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
        <div class="rule-actions">
          <el-button v-if="auth.canEdit" @click="openHolidayRange">整段假期值班</el-button>
          <el-button v-if="auth.canEdit" type="primary" :loading="savingRule" @click="saveRule">
            保存规则
          </el-button>
        </div>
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
            <el-checkbox v-model="rule.holiday_duty" :disabled="!auth.canEdit">
              节假日每天排
            </el-checkbox>
            <HelpTip
              text="开启“仅在休息日”时，所选星期只有被标记为休息日才安排值班，调休上班不排；关闭后所选星期均安排值班。“节假日每天排”开启后，节假日默认每天安排值班，可在日历上按天或整段关闭。"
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
        <span class="legend-item"><i class="swatch plain" />普通日期</span>
        <span class="legend-item"><i class="swatch duty" />值班日</span>
        <span class="legend-item"><i class="swatch clean" />值日日</span>
        <span class="legend-item"><i class="swatch today" />今天</span>
        <span class="legend-note">
          小字为农历 / 节日；数字红色为节假日；格子内「值 / 日」后为当天人员
        </span>
        <span class="legend-stats">
          本月：工作日 {{ monthSummary.work }} 天 · 休息日 {{ monthSummary.rest }} 天 ·
          节假日 {{ monthSummary.holiday }} 天 · 自定义 {{ monthSummary.custom }} 天
        </span>
        <HelpTip
          text="日历默认使用内置的法定节假日、农历和周末，无需手动维护；调休上班日可手动改为工作日。右上角「自 / 导」分别代表手工设置、CSV 导入；休息日只表示周末放假，是否值班仍按排班规则的星期判断，只有节假日会取消值班（可在当天单独开启）。"
        />
      </div>

      <div v-loading="loading" class="calendar-wrap">
        <el-calendar v-model="currentMonth">
          <template #date-cell="{ data }">
            <div
              class="cal-cell"
              :class="[
                fillClass(data.day),
                {
                  'is-out': !inCurrentMonth(data.day),
                  'is-readonly': !auth.canEdit,
                  'is-past': info(data.day)?.is_past,
                  'is-today': data.day === todayIso,
                },
              ]"
              :title="cellTip(data.day)"
              @click.stop="auth.canEdit && openDay(data.day)"
            >
              <div class="cal-head">
                <span class="cal-num" :class="numClass(data.day)">{{ dayNum(data.day) }}</span>
                <span
                  v-if="cellNote(data.day).text"
                  class="cal-lunar"
                  :class="{ 'is-festival': cellNote(data.day).festival }"
                >
                  {{ cellNote(data.day).text }}
                </span>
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
        <el-table-column label="农历 / 节日" width="150">
          <template #default="{ row }">
            <span class="faint">{{ row.lunar || '—' }}</span>
            <span v-if="row.festival" class="festival-text"> · {{ row.festival }}</span>
          </template>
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
          <div>
            <el-radio-group v-model="dayDialog.type">
              <el-radio-button value="work">工作日</el-radio-button>
              <el-radio-button value="rest">休息日</el-radio-button>
              <el-radio-button value="holiday">节假日</el-radio-button>
            </el-radio-group>
            <div class="type-tip">
              休息日只表示周末放假，是否值班仍按排班规则中的星期判断；标记为节假日会按规则安排值班（默认每天），可关闭当天。
            </div>
          </div>
        </el-form-item>
        <el-form-item label="农历">
          <span class="muted">
            {{ dayDialog.lunar || '—' }}
            <template v-if="dayDialog.festival"> · {{ dayDialog.festival }}</template>
          </span>
        </el-form-item>
        <el-form-item v-if="dayDialog.type === 'holiday'" label="安排值班">
          <el-switch v-model="dayDialog.holidayDuty" />
          <HelpTip text="开启后当天生成值班班次；修改后会立即补齐或取消当天班次。" />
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

    <el-dialog v-model="holidayRangeVisible" title="整段假期值班" width="min(440px, calc(100vw - 32px))">
      <el-form label-width="96px" @submit.prevent="saveHolidayRange">
        <el-form-item label="开始日期">
          <el-date-picker v-model="holidayRange.start" type="date" value-format="YYYY-MM-DD" />
        </el-form-item>
        <el-form-item label="结束日期">
          <el-date-picker v-model="holidayRange.end" type="date" value-format="YYYY-MM-DD" />
        </el-form-item>
        <el-form-item label="设置">
          <el-radio-group v-model="holidayRange.enabled">
            <el-radio-button :value="true">安排值班</el-radio-button>
            <el-radio-button :value="false">不安排</el-radio-button>
          </el-radio-group>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="holidayRangeVisible = false">取消</el-button>
        <el-button type="primary" :loading="savingHolidayRange" @click="saveHolidayRange">
          保存并同步排班
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.rule-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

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

.legend .swatch {
  width: 11px;
  height: 11px;
  border-radius: 3px;
  display: inline-block;
}

.legend .swatch.plain {
  background: var(--card);
  border: 1px solid var(--line);
}

.legend .swatch.duty {
  background: #fdf1de;
  border: 1px solid #f0d5ac;
}

.legend .swatch.clean {
  background: #e8f8ef;
  border: 1px solid #b3e2c9;
}

.legend .swatch.today {
  background: var(--brand);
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
  padding: 0;
}

/* 非本月日期只降低内容不透明度，不再叠加灰色底块 */
.calendar-wrap :deep(.el-calendar-table td.prev-month .cal-cell),
.calendar-wrap :deep(.el-calendar-table td.next-month .cal-cell) {
  opacity: 0.4;
}

.calendar-wrap :deep(.el-calendar-table td.is-selected) {
  background: var(--card);
  box-shadow: none;
}

.calendar-wrap :deep(.el-calendar-day) {
  height: 84px;
  padding: 0;
}

.cal-cell {
  height: 100%;
  min-width: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 7px 9px;
  cursor: pointer;
  outline: none;
  background: transparent;
  transition: background 0.16s ease, filter 0.16s ease;
}

.cal-cell.is-readonly {
  cursor: default;
}

/* 四种填充：留白 / 今天 / 值班 / 值日，hover 统一浅主题色 */
.cal-cell.fill-duty {
  background: #fdf1de;
}

.cal-cell.fill-clean {
  background: #e8f8ef;
}

.cal-cell.fill-today {
  background: var(--brand);
}

.cal-cell:hover {
  background: var(--brand-soft);
}

.cal-cell.fill-today:hover {
  background: var(--brand);
  filter: brightness(1.08);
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

.cal-lunar {
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 10.5px;
  line-height: 1;
  color: var(--text-faint);
}

.cal-lunar.is-festival {
  color: #c2410c;
  font-weight: 600;
}

.fill-duty .cal-lunar {
  color: #a16207;
}

.fill-clean .cal-lunar {
  color: #0f766e;
}

.fill-today .cal-lunar {
  color: #fff;
  opacity: 0.9;
}

.type-tip {
  margin-top: 6px;
  font-size: 12px;
  line-height: 1.6;
  color: var(--text-faint);
}

.festival-text {
  color: #c2410c;
}

.is-out .cal-num,
.is-out .cal-lines,
.is-out .cal-lunar,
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
  background: #d97706;
}

.cal-line.clean .pip {
  background: #0d9488;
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

/* 填充色内的文字对比 */
.fill-duty .cal-num,
.fill-duty .cal-line,
.fill-duty .cal-line-name {
  color: #8a4b08;
}

.fill-duty .cal-line-label,
.fill-duty .cal-line.is-pending,
.fill-duty .cal-source {
  color: #a16207;
}

.fill-clean .cal-num,
.fill-clean .cal-line,
.fill-clean .cal-line-name {
  color: #065f46;
}

.fill-clean .cal-line-label,
.fill-clean .cal-line.is-pending,
.fill-clean .cal-source {
  color: #0f766e;
}

.fill-today .cal-num,
.fill-today .cal-num.is-holiday,
.fill-today .cal-num.is-rest,
.fill-today .cal-line,
.fill-today .cal-line-name,
.fill-today .cal-line-label,
.fill-today .cal-line.is-pending,
.fill-today .cal-source,
.fill-today.is-past .cal-line-name {
  color: #fff;
}

.fill-today .cal-source {
  opacity: 0.85;
}

.fill-today .cal-line .pip {
  background: rgba(255, 255, 255, 0.9);
}

.fill-today .cal-line.is-pending .pip {
  background: transparent;
  border-color: rgba(255, 255, 255, 0.8);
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
