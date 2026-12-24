<script setup lang="ts">
import { computed, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { fetchStats, type StatsResponse } from '@/api/admin'
import { errorMessage } from '@/api/http'
import HelpTip from '@/components/HelpTip.vue'
import { useDeptPage } from '@/composables/useDeptPage'

const data = ref<StatsResponse | null>(null)
const loading = ref(false)
const selectedYear = ref('all')

const deptStore = useDeptPage(async (deptId) => {
  loading.value = true
  try {
    const result = await fetchStats(deptId)
    data.value = result
    if (selectedYear.value !== 'all' && !result.years.includes(Number(selectedYear.value))) {
      selectedYear.value = 'all'
    }
  } catch (error: any) {
    if (error?.response?.status !== 401) {
      ElMessage.error(errorMessage(error, '统计加载失败'))
    }
  } finally {
    loading.value = false
  }
})

const summary = computed(() => data.value?.summary)
const years = computed(() => data.value?.years ?? [])
const byYear = computed(() => data.value?.by_year ?? [])
const totalPeople = computed(() => data.value?.items.length ?? 0)

const rows = computed(() => {
  const items = data.value?.items ?? []
  if (selectedYear.value === 'all') {
    return items.filter((item) => item.total > 0)
  }
  return items
    .map((item) => {
      const bucket = item.years[selectedYear.value] ?? { duty: 0, clean: 0, total: 0 }
      return { ...item, ...bucket }
    })
    .filter((item) => item.total > 0)
})
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>
          值班统计
          <HelpTip
            text="仅统计有效分配（待确认、已确认、默认接受），已取消、已转出不计数；未来已排班也计入，并标注今天之前的次数。"
          />
        </h1>
      </div>
    </div>

    <div v-loading="loading">
      <div class="stat-grid">
        <div class="card stat-card">
          <div class="stat-label">累计值班</div>
          <div class="stat-value">{{ summary?.duty ?? 0 }}</div>
          <div class="stat-sub">其中已过 {{ summary?.past_duty ?? 0 }} 次</div>
        </div>
        <div class="card stat-card">
          <div class="stat-label">累计值日</div>
          <div class="stat-value">{{ summary?.clean ?? 0 }}</div>
          <div class="stat-sub">其中已过 {{ summary?.past_clean ?? 0 }} 次</div>
        </div>
        <div class="card stat-card">
          <div class="stat-label">值班 + 值日</div>
          <div class="stat-value">{{ summary?.total ?? 0 }}</div>
          <div class="stat-sub">其中已过 {{ summary?.past_total ?? 0 }} 次</div>
        </div>
        <div class="card stat-card">
          <div class="stat-label">参与人员</div>
          <div class="stat-value">{{ summary?.people ?? 0 }}</div>
          <div class="stat-sub">部门在册 {{ totalPeople }} 人</div>
        </div>
      </div>

      <div class="panel card stats-panel">
        <div class="panel-head">
          <div>
            <div class="panel-title">年度汇总</div>
            <div class="panel-sub">按班次日期所在年份统计，包含未来已排班</div>
          </div>
        </div>
        <el-table :data="byYear" empty-text="暂无排班记录" style="width: 100%">
          <el-table-column label="年度" min-width="100">
            <template #default="{ row }">{{ row.year }} 年</template>
          </el-table-column>
          <el-table-column label="值班" width="100" align="right">
            <template #default="{ row }">{{ row.duty }}</template>
          </el-table-column>
          <el-table-column label="值日" width="100" align="right">
            <template #default="{ row }">{{ row.clean }}</template>
          </el-table-column>
          <el-table-column label="合计" width="100" align="right">
            <template #default="{ row }">
              <strong>{{ row.total }}</strong>
            </template>
          </el-table-column>
          <el-table-column label="其中已过" width="120" align="right">
            <template #default="{ row }">{{ row.past_total }}</template>
          </el-table-column>
        </el-table>
      </div>

      <div class="panel card stats-panel">
        <div class="panel-head">
          <div>
            <div class="panel-title">人员明细</div>
            <div class="panel-sub">按次数从高到低排序，可切换年度查看</div>
          </div>
          <el-select v-model="selectedYear" class="year-select" placeholder="选择年度">
            <el-option label="全部年度" value="all" />
            <el-option
              v-for="year in years"
              :key="year"
              :label="`${year} 年`"
              :value="String(year)"
            />
          </el-select>
        </div>
        <el-table
          :data="rows"
          empty-text="该范围内暂无排班记录"
          style="width: 100%"
        >
          <el-table-column label="姓名" min-width="120">
            <template #default="{ row }">
              <span>{{ row.name }}</span>
              <el-tag v-if="!row.active" size="small" type="info" effect="plain" class="person-tag">
                停用
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="办公室" width="110">
            <template #default="{ row }">
              <span :class="{ faint: !row.office_name }">{{ row.office_name || '—' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="值班" width="90" align="right">
            <template #default="{ row }">{{ row.duty }}</template>
          </el-table-column>
          <el-table-column label="值日" width="90" align="right">
            <template #default="{ row }">{{ row.clean }}</template>
          </el-table-column>
          <el-table-column label="合计" width="90" align="right">
            <template #default="{ row }">
              <strong>{{ row.total }}</strong>
            </template>
          </el-table-column>
          <el-table-column label="最近班次" width="120" align="right">
            <template #default="{ row }">
              <span :class="{ faint: !row.last_day }">{{ row.last_day || '—' }}</span>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>
  </div>
</template>

<style scoped>
.stats-panel {
  margin-bottom: 16px;
}

.stats-panel :deep(.panel-head) {
  border-bottom: 1px solid var(--line-soft);
}

.stat-sub {
  margin-top: 4px;
  font-size: 12px;
  color: var(--text-muted);
}

.year-select {
  width: 132px;
}

.person-tag {
  margin-left: 6px;
}
</style>
