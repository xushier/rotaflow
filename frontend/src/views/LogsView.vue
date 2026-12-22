<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import {
  fetchEvents,
  fetchNotices,
  type EventResponse,
  type NoticeLogResponse,
} from '@/api/admin'
import { errorMessage } from '@/api/http'
import HelpTip from '@/components/HelpTip.vue'
import { useDeptPage } from '@/composables/useDeptPage'

const PAGE_SIZE = 20

function toISO(date: Date): string {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

function defaultRange(): [string, string] {
  const today = new Date()
  today.setHours(0, 0, 0, 0)
  const start = new Date(today)
  start.setDate(start.getDate() - 14)
  const end = new Date(today)
  end.setDate(end.getDate() + 14)
  return [toISO(start), toISO(end)]
}

const activeTab = ref<'events' | 'notices'>('events')

/* ---------- 班次事件 ---------- */
const eventFilter = reactive({ range: defaultRange() as string[], type: '' })
const eventPage = ref(1)
const eventLoading = ref(false)
const eventData = ref<EventResponse | null>(null)
const events = computed(() => eventData.value?.items ?? [])
const eventTotal = computed(() => eventData.value?.total ?? 0)
const eventTypes = computed(() => eventData.value?.event_types ?? [])

/* ---------- 通知记录 ---------- */
const noticeFilter = reactive({ range: defaultRange() as string[], type: '' })
const noticePage = ref(1)
const noticeLoading = ref(false)
const noticeData = ref<NoticeLogResponse | null>(null)
const notices = computed(() => noticeData.value?.items ?? [])
const noticeTotal = computed(() => noticeData.value?.total ?? 0)
const noticeStatuses = computed(() => noticeData.value?.statuses ?? [])

async function loadEvents(deptId: number) {
  eventLoading.value = true
  try {
    eventData.value = await fetchEvents(deptId, {
      start: eventFilter.range[0],
      end: eventFilter.range[1],
      type: eventFilter.type,
      page: eventPage.value,
      page_size: PAGE_SIZE,
    })
  } catch (error: any) {
    if (error?.response?.status !== 401) {
      ElMessage.error(errorMessage(error, '事件记录加载失败'))
    }
  } finally {
    eventLoading.value = false
  }
}

async function loadNotices(deptId: number) {
  noticeLoading.value = true
  try {
    noticeData.value = await fetchNotices(deptId, {
      start: noticeFilter.range[0],
      end: noticeFilter.range[1],
      type: noticeFilter.type,
      page: noticePage.value,
      page_size: PAGE_SIZE,
    })
  } catch (error: any) {
    if (error?.response?.status !== 401) {
      ElMessage.error(errorMessage(error, '通知记录加载失败'))
    }
  } finally {
    noticeLoading.value = false
  }
}

const deptStore = useDeptPage(async (deptId) => {
  eventPage.value = 1
  noticePage.value = 1
  await Promise.all([loadEvents(deptId), loadNotices(deptId)])
})

function applyEvents() {
  if (!deptStore.currentId) return
  eventPage.value = 1
  loadEvents(deptStore.currentId)
}

function resetEvents() {
  eventFilter.range = defaultRange()
  eventFilter.type = ''
  applyEvents()
}

function applyNotices() {
  if (!deptStore.currentId) return
  noticePage.value = 1
  loadNotices(deptStore.currentId)
}

function resetNotices() {
  noticeFilter.range = defaultRange()
  noticeFilter.type = ''
  applyNotices()
}

function changeEventPage(next: number) {
  eventPage.value = next
  if (deptStore.currentId) loadEvents(deptStore.currentId)
}

function changeNoticePage(next: number) {
  noticePage.value = next
  if (deptStore.currentId) loadNotices(deptStore.currentId)
}

/* ---------- 展示辅助 ---------- */
function eventTagType(type: string): 'success' | 'warning' | 'info' | 'danger' {
  if (type === 'confirmed' || type === 'iou_activated') return 'success'
  if (type === 'failed' || type === 'cancelled_by_admin' || type === 'handoff_reverted') {
    return 'danger'
  }
  if (
    type.startsWith('handoff') ||
    type === 'admin_reassigned' ||
    type === 'delegated' ||
    type === 'swap_requested'
  ) {
    return 'warning'
  }
  return 'info'
}

function noticeTagType(status: string): 'success' | 'warning' | 'info' | 'danger' {
  if (status === 'sent') return 'success'
  if (status === 'failed') return 'danger'
  if (status === 'pending') return 'warning'
  return 'info'
}
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>
          操作台账
          <HelpTip text="按班次日期查询确认、调整、换班与通知记录，用于追溯与对账。" />
        </h1>
      </div>
    </div>

    <div class="panel card">
      <el-tabs v-model="activeTab" class="panel-tabs">
        <el-tab-pane label="班次事件" name="events">
          <div class="filters">
            <el-form inline class="filters-form" @submit.prevent="applyEvents">
              <el-form-item label="班次日期">
                <el-date-picker
                  v-model="eventFilter.range"
                  type="daterange"
                  range-separator="至"
                  start-placeholder="开始日期"
                  end-placeholder="结束日期"
                  value-format="YYYY-MM-DD"
                  :clearable="false"
                  class="range-picker"
                />
              </el-form-item>
              <el-form-item label="事件类型">
                <el-select v-model="eventFilter.type" class="type-select" placeholder="全部事件">
                  <el-option label="全部事件" value="" />
                  <el-option
                    v-for="option in eventTypes"
                    :key="option.value"
                    :label="option.label"
                    :value="option.value"
                  />
                </el-select>
              </el-form-item>
              <el-form-item class="filter-actions">
                <el-button type="primary" plain @click="applyEvents">查询</el-button>
                <el-button text @click="resetEvents">重置</el-button>
              </el-form-item>
            </el-form>
          </div>

          <div class="table-wrap">
            <el-table
              v-loading="eventLoading"
              :data="events"
              empty-text="该时间范围内暂无事件"
              style="width: 100%"
            >
              <el-table-column label="时间" width="150" prop="created_at" />
              <el-table-column label="事件" width="140">
                <template #default="{ row }">
                  <el-tag :type="eventTagType(row.event_type)" effect="light" size="small">
                    {{ row.event_label }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column label="人员" width="100">
                <template #default="{ row }">
                  <span :class="{ faint: !row.person_name }">{{ row.person_name || '—' }}</span>
                </template>
              </el-table-column>
              <el-table-column label="班次日期" width="140">
                <template #default="{ row }">{{ row.day }} {{ row.weekday }}</template>
              </el-table-column>
              <el-table-column label="类型" width="80">
                <template #default="{ row }">{{ row.duty_type_label }}</template>
              </el-table-column>
              <el-table-column label="办公室" width="100">
                <template #default="{ row }">{{ row.office_name || '—' }}</template>
              </el-table-column>
              <el-table-column label="说明" min-width="180">
                <template #default="{ row }">
                  <span :class="{ faint: !row.detail }">{{ row.detail || '—' }}</span>
                </template>
              </el-table-column>
            </el-table>
          </div>

          <div class="table-pager">
            <el-pagination
              layout="total, prev, pager, next"
              :total="eventTotal"
              :page-size="PAGE_SIZE"
              :current-page="eventPage"
              @current-change="changeEventPage"
            />
          </div>
        </el-tab-pane>

        <el-tab-pane label="通知记录" name="notices">
          <div class="filters">
            <el-form inline class="filters-form" @submit.prevent="applyNotices">
              <el-form-item label="班次日期">
                <el-date-picker
                  v-model="noticeFilter.range"
                  type="daterange"
                  range-separator="至"
                  start-placeholder="开始日期"
                  end-placeholder="结束日期"
                  value-format="YYYY-MM-DD"
                  :clearable="false"
                  class="range-picker"
                />
              </el-form-item>
              <el-form-item label="状态">
                <el-select v-model="noticeFilter.type" class="type-select" placeholder="全部状态">
                  <el-option label="全部状态" value="" />
                  <el-option
                    v-for="option in noticeStatuses"
                    :key="option.value"
                    :label="option.label"
                    :value="option.value"
                  />
                </el-select>
              </el-form-item>
              <el-form-item class="filter-actions">
                <el-button type="primary" plain @click="applyNotices">查询</el-button>
                <el-button text @click="resetNotices">重置</el-button>
              </el-form-item>
            </el-form>
          </div>

          <div class="table-wrap">
            <el-table
              v-loading="noticeLoading"
              :data="notices"
              empty-text="该时间范围内暂无通知记录"
              style="width: 100%"
            >
              <el-table-column label="计划时间" width="150" prop="send_at" />
              <el-table-column label="人员" width="100" prop="person_name" />
              <el-table-column label="班次日期" width="140">
                <template #default="{ row }">{{ row.day }} {{ row.weekday }}</template>
              </el-table-column>
              <el-table-column label="类型" width="80">
                <template #default="{ row }">{{ row.duty_type_label }}</template>
              </el-table-column>
              <el-table-column label="渠道" width="100" prop="channel_label" />
              <el-table-column label="时机" width="90" prop="stage_label" />
              <el-table-column label="状态" width="100">
                <template #default="{ row }">
                  <el-tag :type="noticeTagType(row.status)" effect="plain" size="small">
                    {{ row.status_label }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column label="说明" min-width="180">
                <template #default="{ row }">
                  <span :class="{ faint: !row.error }">{{ row.error || '—' }}</span>
                </template>
              </el-table-column>
            </el-table>
          </div>

          <div class="table-pager">
            <el-pagination
              layout="total, prev, pager, next"
              :total="noticeTotal"
              :page-size="PAGE_SIZE"
              :current-page="noticePage"
              @current-change="changeNoticePage"
            />
          </div>
        </el-tab-pane>
      </el-tabs>
    </div>
  </div>
</template>

<style scoped>
.panel-tabs {
  padding: 0 18px;
}

.panel-tabs :deep(.el-tabs__header) {
  margin-bottom: 0;
}

.panel-tabs :deep(.el-tabs__item) {
  height: 46px;
  font-size: 13.5px;
  color: var(--text-muted);
}

.panel-tabs :deep(.el-tabs__item.is-active) {
  color: var(--brand);
  font-weight: 600;
}

.panel-tabs :deep(.el-tabs__active-bar) {
  background: var(--brand);
}

.panel-tabs :deep(.el-tabs__nav-wrap::after) {
  height: 1px;
  background: var(--line-soft);
}

.filters {
  padding: 16px 0 2px;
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

.type-select {
  width: 150px;
}

.table-wrap {
  padding-top: 8px;
}

@media (max-width: 767px) {
  .panel-tabs {
    padding: 0 14px;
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
  .type-select {
    width: 100%;
  }
}
</style>
