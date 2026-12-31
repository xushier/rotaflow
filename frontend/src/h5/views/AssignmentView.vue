<template>
  <div class="h5-shell">
    <van-nav-bar title="值班确认" safe-area-inset-top />

    <div v-if="loading" class="page-body">
      <div class="card">
        <van-skeleton title :row="5" />
      </div>
    </div>

    <div v-else-if="!detail" class="page-body">
      <section class="card empty-card">
        <van-empty image="error" image-size="92" description="链接无效或已失效" />
        <p class="empty-tip">
          请确认链接是否完整。如仍有问题，请联系管理员重新发送通知。
        </p>
      </section>
    </div>

    <div v-else class="page-body">
      <section class="card">
        <div class="hero-head">
          <span class="status-chip" :class="statusChipClass">{{
            detail.assignment.status_label
          }}</span>
          <span class="source-chip">{{ detail.assignment.source_label }}</span>
        </div>
        <p class="hero-day">
          {{ detail.slot.day_label }}
          <span class="weekday">{{ detail.slot.weekday }}</span>
        </p>
        <p class="hero-meta">{{ metaText }}</p>
        <p class="hero-person">
          <span class="label">值班人</span>{{ detail.person.name }}
        </p>
      </section>

      <div v-if="isHandoffPending" class="h5-notice">
        <van-icon name="exchange" />
        <span>
          {{ detail.parent_person?.name }} 把本次值班转给你，接受后请按时到岗；如无法参与，可退回给原值班人。
        </span>
      </div>
      <div v-else-if="isPending" class="h5-notice">
        <van-icon name="clock-o" />
        <span>
          请在 {{ detail.assignment.deadline_label }} 前确认，逾期未操作将视为自动接受。
        </span>
      </div>

      <section v-if="!isPending" class="result">
        <div class="result-icon" :class="isMutedResult ? 'is-muted' : ''">
          <van-icon :name="resultIcon" size="26" />
        </div>
        <h2>{{ resultTitle }}</h2>
        <p>{{ resultDesc }}</p>
      </section>

      <section class="info-list">
        <div class="info-row">
          <span class="key">班次</span>
          <span class="value">{{ dutyText }}</span>
        </div>
        <div class="info-row">
          <span class="key">部门</span>
          <span class="value">{{ detail.slot.department_name }}</span>
        </div>
        <div class="info-row">
          <span class="key">确认截止</span>
          <span class="value">{{ detail.assignment.deadline_label }}</span>
        </div>
        <div v-if="detail.assignment.confirmed_at" class="info-row">
          <span class="key">确认时间</span>
          <span class="value">{{ detail.assignment.confirmed_at }}</span>
        </div>
      </section>

      <div v-if="canConfirm" class="actions">
        <van-button type="primary" block :loading="submitting" @click="onConfirm">
          确认参加
        </van-button>
        <van-button
          plain
          block
          class="ghost"
          :disabled="submitting"
          @click="showAdjust = true"
        >
          我不方便，需要调整
        </van-button>
      </div>

      <div v-else-if="isPending" class="actions">
        <van-button type="primary" block :loading="submitting" @click="onConfirm">
          接受这次安排
        </van-button>
        <van-button
          plain
          block
          class="ghost"
          :disabled="submitting"
          @click="onReject"
        >
          拒绝并退回
        </van-button>
      </div>

      <p v-if="canConfirm" class="footnote">确认后如需变动，请及时联系管理员</p>

      <div v-if="canReportUnavailable" class="actions">
        <van-button plain block class="ghost" @click="showUnavailable = true">
          我出差 / 请假
        </van-button>
      </div>
    </div>

    <van-action-sheet
      v-model:show="showAdjust"
      :actions="adjustActions"
      cancel-text="取消"
      close-on-click-action
      @select="onAdjustSelect"
    />

    <van-popup v-model:show="showUnavailable" position="bottom" round>
      <div class="sheet">
        <p class="sheet-title">登记出差 / 请假</p>
        <p class="sheet-hint">
          从本班次当天开始计算，提交后立即生效：期间班次自动顺延，返岗后优先为你补班。
        </p>
        <div class="unavailable-kind">
          <button
            type="button"
            :class="['kind-btn', { on: unavailableKind === 'trip' }]"
            @click="unavailableKind = 'trip'"
          >
            出差
          </button>
          <button
            type="button"
            :class="['kind-btn', { on: unavailableKind === 'leave' }]"
            @click="unavailableKind = 'leave'"
          >
            请假
          </button>
          <van-stepper v-model="unavailableDays" :min="1" :max="60" integer />
          <span class="unit">天</span>
        </div>
        <van-button
          type="primary"
          block
          :loading="submitting"
          @click="onReportUnavailable"
        >
          提交登记
        </van-button>
      </div>
    </van-popup>

    <van-popup v-model:show="showPeople" position="bottom" round>
      <div v-if="detail" class="sheet">
        <p class="sheet-title">{{ pickerTitle }}</p>
        <p class="sheet-hint">{{ pickerHint }}</p>
        <div class="sheet-list">
          <button
            v-for="item in detail.eligible"
            :key="item.id"
            type="button"
            class="person-row"
            @click="pickPerson(item.id, item.name)"
          >
            <span class="person-name">{{ item.name }}</span>
            <span class="person-office">{{
              item.office_name || detail.slot.department_name
            }}</span>
            <van-icon name="arrow" />
          </button>
          <van-empty
            v-if="!detail.eligible.length"
            image-size="72"
            description="暂无可选人员，请联系管理员"
          />
        </div>
      </div>
    </van-popup>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { showConfirmDialog, showToast } from 'vant'

import {
  fetchAssignment,
  reportUnavailable,
  runAction,
  type ActionName,
  type AssignmentDetail,
} from '../api'

const route = useRoute()
const token = computed(() => String(route.params.token ?? ''))

const loading = ref(true)
const submitting = ref(false)
const detail = ref<AssignmentDetail | null>(null)
const showAdjust = ref(false)
const showPeople = ref(false)
const showUnavailable = ref(false)
const unavailableKind = ref<'trip' | 'leave'>('trip')
const unavailableDays = ref(1)
const pickerMode = ref<'designate' | 'swap'>('designate')

const ADJUST_MODES: Record<string, 'decline' | 'designate' | 'swap'> = {
  顺延给下一位同事: 'decline',
  指定他人代班: 'designate',
  与同事交换: 'swap',
}

const adjustActions = [
  { name: '顺延给下一位同事', subname: '按轮值顺序转给下一位同事' },
  { name: '指定他人代班', subname: '由你指定一位同事接手本次值班' },
  { name: '与同事交换', subname: '对方接手本次值班，之后还你一次' },
]

const isPending = computed(() => detail.value?.assignment.status === 'pending')
const isHandoffPending = computed(
  () => isPending.value && Boolean(detail.value?.is_handoff),
)
const canConfirm = computed(() => Boolean(detail.value?.can_adjust))
const canReportUnavailable = computed(() =>
  Boolean(detail.value?.can_report_unavailable),
)

const statusChipClass = computed(() => {
  const status = detail.value?.assignment.status
  if (status === 'confirmed' || status === 'auto_accepted') return 'is-done'
  if (status === 'transferred' || status === 'cancelled') return 'is-muted'
  return ''
})

const metaText = computed(() => {
  if (!detail.value) return ''
  const { department_name, duty_type_label, office_name } = detail.value.slot
  return [department_name, duty_type_label, office_name].filter(Boolean).join(' · ')
})

const dutyText = computed(() => {
  if (!detail.value) return ''
  const { duty_type_label, office_name } = detail.value.slot
  return office_name ? `${duty_type_label} · ${office_name}` : duty_type_label
})

const isMutedResult = computed(() => {
  const status = detail.value?.assignment.status
  return status === 'transferred' || status === 'cancelled'
})

const resultIcon = computed(() => {
  const status = detail.value?.assignment.status
  if (status === 'transferred') return 'exchange'
  if (status === 'cancelled') return 'revoke'
  return 'passed'
})

const resultTitle = computed(() => {
  if (!detail.value) return ''
  const { status, requires_explicit, status_label } = detail.value.assignment
  if (status === 'confirmed') return '已确认参加'
  if (status === 'auto_accepted') return '已默认接受'
  if (status === 'transferred') return '已转出本次值班'
  if (status === 'cancelled') {
    return requires_explicit ? '已退回原值班人' : '班次已取消'
  }
  return status_label
})

const resultDesc = computed(() => {
  if (!detail.value) return ''
  const { status } = detail.value.assignment
  if (status === 'confirmed') {
    return `已记录你的确认，请于 ${detail.value.slot.day_label} ${detail.value.slot.weekday} 按时到岗。`
  }
  if (status === 'auto_accepted') {
    return '超过确认时限未操作，系统已按默认接受处理。'
  }
  if (status === 'transferred') {
    const child = detail.value.child
    return child
      ? `已转给 ${child.person_name}（${child.status_label}）。`
      : '本次值班已转给其他同事，你无需到岗。'
  }
  if (status === 'cancelled') {
    return detail.value.assignment.requires_explicit
      ? '本次转办已退回，等待原值班人处理。'
      : '该班次已取消，无需到岗。'
  }
  return ''
})

const pickerTitle = computed(() =>
  pickerMode.value === 'swap' ? '选择交换的同事' : '选择代班人员',
)
const pickerHint = computed(() =>
  pickerMode.value === 'swap'
    ? '对方接手本次值班，之后会补还你一次同类班次'
    : '仅显示当前可接班的同事',
)

async function load() {
  loading.value = true
  try {
    detail.value = await fetchAssignment(token.value)
  } catch (error) {
    detail.value = null
    showToast((error as Error).message || '加载失败')
  } finally {
    loading.value = false
  }
}

async function askConfirm(message: string, confirmButtonText = '确定') {
  try {
    await showConfirmDialog({ title: '请确认', message, confirmButtonText })
    return true
  } catch {
    return false
  }
}

async function submitAction(action: ActionName, personId?: number) {
  submitting.value = true
  try {
    const res = await runAction(token.value, action, personId)
    showToast(res.message)
    if (res.ok) await load()
  } catch (error) {
    showToast((error as Error).message || '操作失败')
  } finally {
    submitting.value = false
  }
}

async function onConfirm() {
  if (submitting.value) return
  await submitAction('confirm')
}

async function onReject() {
  const ok = await askConfirm(
    '退回后该班次将回到原值班人，确认拒绝这次安排？',
    '确认退回',
  )
  if (!ok) return
  await submitAction('reject')
}

async function onReportUnavailable() {
  const label = unavailableKind.value === 'trip' ? '出差' : '请假'
  const ok = await askConfirm(
    `将登记${label} ${unavailableDays.value} 天，期间班次自动顺延，确认吗？`,
    '确认登记',
  )
  if (!ok) return
  submitting.value = true
  try {
    const res = await reportUnavailable(
      token.value,
      unavailableDays.value,
      unavailableKind.value,
    )
    showToast(res.message)
    if (res.ok) {
      showUnavailable.value = false
      await load()
    }
  } catch (error) {
    showToast((error as Error).message || '登记失败')
  } finally {
    submitting.value = false
  }
}

async function onAdjustSelect(action: { name?: string }) {
  const mode = ADJUST_MODES[action.name ?? '']
  if (!mode) return
  if (mode === 'decline') {
    const ok = await askConfirm('将按轮值顺序顺延给下一位同事，确认吗？')
    if (!ok) return
    await submitAction('decline')
    return
  }
  pickerMode.value = mode
  showPeople.value = true
}

async function pickPerson(personId: number, name: string) {
  showPeople.value = false
  const verb = pickerMode.value === 'swap' ? '交换' : '指定'
  const ok = await askConfirm(`将本次值班${verb}给 ${name}，确认吗？`)
  if (!ok) return
  await submitAction(pickerMode.value, personId)
}

onMounted(load)
</script>
