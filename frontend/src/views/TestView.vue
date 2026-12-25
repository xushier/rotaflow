<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import type { TestTickStats } from '@/api/admin'
import { errorMessage } from '@/api/http'
import HelpTip from '@/components/HelpTip.vue'
import { useAuthStore } from '@/stores/auth'
import { useTestModeStore } from '@/stores/testmode'

const auth = useAuthStore()
const testMode = useTestModeStore()

const timeInput = ref('')
const applying = ref(false)
const ticking = ref(false)
const advancing = ref(false)
const lastResult = ref<TestTickStats | null>(null)
const pendingCount = ref<number | null>(null)
const nextNoticeAt = ref<string | null>(null)

const state = computed(() => testMode.state)
const tickEmpty = computed(() => {
  const result = lastResult.value
  if (!result || result.error) return false
  return (
    result.planned + result.sent + result.auto_accepted + result.reverted === 0
  )
})

function formatText(value: string) {
  return value ? value.replace('T', ' ') : '—'
}

function toInput(value: string) {
  return value ? value.slice(0, 16) : ''
}

function pad(value: number) {
  return String(value).padStart(2, '0')
}

function toIso(value: Date) {
  return (
    `${value.getFullYear()}-${pad(value.getMonth() + 1)}-${pad(value.getDate())}` +
    `T${pad(value.getHours())}:${pad(value.getMinutes())}:${pad(value.getSeconds())}`
  )
}

async function load() {
  try {
    await testMode.load()
    timeInput.value = toInput(testMode.effective)
  } catch (error) {
    ElMessage.error(errorMessage(error, '测试状态加载失败'))
  }
}

onMounted(() => {
  if (auth.isAdmin) load()
})

async function applyClock(value?: string | null) {
  applying.value = true
  try {
    const target = value === undefined ? (timeInput.value ? `${timeInput.value}:00` : '') : value
    if (value === undefined && !target) {
      ElMessage.warning('请选择模拟时间')
      return
    }
    await testMode.setClock(target || null)
    timeInput.value = toInput(testMode.effective)
    ElMessage.success(target ? '已应用模拟时间' : '已恢复真实时间')
  } catch (error) {
    ElMessage.error(errorMessage(error, '设置模拟时间失败'))
  } finally {
    applying.value = false
  }
}

async function shift(hours: number) {
  const base = new Date(testMode.effective)
  base.setHours(base.getHours() + hours)
  await applyClock(toIso(base))
}

async function nextMorning() {
  const base = new Date(testMode.effective)
  base.setDate(base.getDate() + 1)
  base.setHours(8, 0, 0, 0)
  await applyClock(toIso(base))
}

async function restore() {
  await applyClock(null)
}

async function runTick() {
  ticking.value = true
  try {
    const result = await testMode.tick()
    const stats = result.stats
    lastResult.value = stats
    pendingCount.value = result.pending_notices
    nextNoticeAt.value = result.next_notice_at
    if (stats.error) {
      ElMessage.error(`调度失败：${stats.error}`)
    } else if (
      stats.planned + stats.sent + stats.auto_accepted + stats.reverted ===
      0
    ) {
      ElMessage.info('本次没有到期事项')
    } else {
      ElMessage.success('已执行一次调度')
    }
  } catch (error) {
    ElMessage.error(errorMessage(error, '执行调度失败'))
  } finally {
    ticking.value = false
  }
}

async function advanceToNext() {
  if (!nextNoticeAt.value) return
  advancing.value = true
  try {
    await testMode.setClock(nextNoticeAt.value)
    timeInput.value = toInput(nextNoticeAt.value)
    await runTick()
  } catch (error) {
    ElMessage.error(errorMessage(error, '推进时间失败'))
  } finally {
    advancing.value = false
  }
}
</script>

<template>
  <div v-if="auth.isAdmin">
    <div class="page-head">
      <div>
        <h1>
          测试中心
          <HelpTip
            text="模拟时间仅在本进程内生效，重启后恢复真实时间；模拟期间后台自动调度暂停，需要手动执行调度。"
          />
        </h1>
      </div>
    </div>

    <el-alert
      v-if="testMode.active"
      class="test-alert"
      type="warning"
      :closable="false"
      show-icon
      title="模拟时间运行中，后台自动调度已暂停"
      :description="`当前生效时间：${formatText(testMode.effective)}，测试完成后请恢复真实时间。`"
    />

    <div class="panel card test-panel">
      <div class="panel-head">
        <div>
          <div class="panel-title">时间模拟</div>
          <div class="panel-sub">
            把系统时间临时调整到目标时刻，用于立即验证排班与通知
          </div>
        </div>
      </div>
      <div class="panel-body">
        <div class="time-facts">
          <div class="fact">
            <span class="fact-label">真实时间</span>
            <span class="fact-value">{{ formatText(state?.real_now ?? '') }}</span>
          </div>
          <div class="fact">
            <span class="fact-label">当前生效时间</span>
            <span class="fact-value" :class="{ simulated: testMode.active }">
              {{ formatText(testMode.effective) }}
            </span>
          </div>
          <div class="fact">
            <span class="fact-label">后台调度</span>
            <el-tag :type="testMode.active ? 'warning' : 'success'" effect="plain" size="small">
              {{ testMode.active ? '已暂停' : '正常运行' }}
            </el-tag>
          </div>
        </div>

        <div class="time-controls">
          <el-date-picker
            v-model="timeInput"
            type="datetime"
            placeholder="选择模拟时间"
            format="YYYY-MM-DD HH:mm"
            value-format="YYYY-MM-DDTHH:mm"
            class="time-picker"
          />
          <el-button type="primary" :loading="applying" @click="applyClock()">
            应用模拟时间
          </el-button>
          <el-button :disabled="applying" @click="restore">恢复真实时间</el-button>
        </div>
        <div class="quick-actions">
          <span class="quick-label">快速调整：</span>
          <el-button size="small" plain :disabled="applying" @click="shift(1)">
            +1 小时
          </el-button>
          <el-button size="small" plain :disabled="applying" @click="shift(24)">
            +1 天
          </el-button>
          <el-button size="small" plain :disabled="applying" @click="nextMorning">
            明天 08:00
          </el-button>
        </div>
      </div>
    </div>

    <div class="panel card test-panel">
      <div class="panel-head">
        <div>
          <div class="panel-title">手动调度</div>
          <div class="panel-sub">
            立即补齐未来班次，并处理到期的通知、自动接受与转办退回
          </div>
        </div>
        <el-button type="primary" :loading="ticking" @click="runTick">
          执行一次调度
        </el-button>
      </div>
      <div class="panel-body">
        <div v-if="lastResult" class="result-grid">
          <div class="result-item">
            <span class="result-label">新增班次</span>
            <span class="result-value">{{ lastResult.planned }}</span>
          </div>
          <div class="result-item">
            <span class="result-label">发送通知</span>
            <span class="result-value">{{ lastResult.sent }}</span>
          </div>
          <div class="result-item">
            <span class="result-label">自动接受</span>
            <span class="result-value">{{ lastResult.auto_accepted }}</span>
          </div>
          <div class="result-item">
            <span class="result-label">退回转办</span>
            <span class="result-value">{{ lastResult.reverted }}</span>
          </div>
          <div class="result-at">执行时间：{{ formatText(lastResult.at) }}</div>
        </div>
        <div v-if="tickEmpty" class="result-empty">
          {{
            nextNoticeAt
              ? '本次没有到期事项，可点击“推进到最近通知并执行”。'
              : '本次没有需要处理的事项。可继续调整时间后再执行。'
          }}
        </div>
        <div v-else-if="!lastResult" class="muted-tip">
          尚未执行。点击右上角按钮后，这里会显示本次调度结果。
        </div>
        <div v-if="pendingCount !== null" class="pending-row">
          <span class="pending-text">
            后续待发送通知 {{ pendingCount }} 条<template v-if="nextNoticeAt"
              >，最近发送时间 {{ formatText(nextNoticeAt) }}</template
            >
          </span>
          <el-button
            v-if="nextNoticeAt"
            size="small"
            type="primary"
            plain
            :loading="advancing"
            @click="advanceToNext"
          >
            推进到最近通知并执行
          </el-button>
        </div>
      </div>
    </div>

    <div class="panel card test-panel">
      <div class="panel-head">
        <div>
          <div class="panel-title">推荐测试流程</div>
          <div class="panel-sub">使用测试部门和虚拟人员，不影响真实排班</div>
        </div>
      </div>
      <div class="panel-body">
        <ol class="test-steps">
          <li>新建“测试部”和几名测试人员，办公室随意填写，手机号可留空。</li>
          <li>在“日历设置”把目标日期设为工作日、休息日或节假日，并按需开启节假日值班。</li>
          <li>把模拟时间调到通知发送时间前 1 分钟，执行一次调度，确认通知进入待发送。</li>
          <li>
            再点击“推进到最近通知并执行”，或手动前进到发送时间后执行调度，在“通知设置 → 最近通知”查看发送结果；打开 H5 链接测试确认、顺延、换班。
          </li>
          <li>继续前进到截止时间并执行调度，验证超时自动接受、转办退回与换班履约。</li>
          <li>测试完成后点击“恢复真实时间”，后台调度会自动恢复。</li>
        </ol>
        <div class="muted-tip">
          通知会按当前配置真实发送到企业微信或短信；未配置时仅做 dry-run 记录，不会真正发出。
        </div>
      </div>
    </div>
  </div>
  <el-empty v-else description="仅管理员可使用测试中心" />
</template>

<style scoped>
.test-alert {
  margin-bottom: 12px;
}

.test-panel {
  margin-bottom: 16px;
}

.time-facts {
  display: flex;
  flex-wrap: wrap;
  gap: 24px;
  padding: 4px 0 16px;
}

.fact {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.fact-label {
  font-size: 12px;
  color: var(--text-muted);
}

.fact-value {
  font-size: 15px;
  font-weight: 600;
}

.fact-value.simulated {
  color: var(--el-color-warning);
}

.time-controls {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
}

.time-picker {
  width: 220px;
}

.quick-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-top: 12px;
}

.quick-label {
  font-size: 13px;
  color: var(--text-muted);
}

.result-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
  gap: 12px;
}

.result-item {
  padding: 12px;
  border-radius: 10px;
  background: var(--el-fill-color-lighter);
  border: 1px solid var(--el-border-color-lighter);
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.result-label {
  font-size: 12px;
  color: var(--text-muted);
}

.result-value {
  font-size: 22px;
  font-weight: 600;
}

.result-at {
  grid-column: 1 / -1;
  font-size: 12px;
  color: var(--text-muted);
}

.result-empty {
  margin-top: 12px;
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--el-fill-color-lighter);
  font-size: 13px;
  color: var(--text-muted);
}

.pending-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 12px;
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--el-color-primary-light-9);
  font-size: 13px;
}

.pending-text {
  flex: 1;
  min-width: 0;
  color: var(--el-color-primary-dark-2);
}

.muted-tip {
  font-size: 13px;
  color: var(--text-muted);
  line-height: 1.7;
}

.test-steps {
  margin: 0;
  padding-left: 20px;
  font-size: 13px;
  line-height: 1.9;
}
</style>
