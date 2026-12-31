<script setup lang="ts">
import { computed, ref } from 'vue'
import { ElMessage } from 'element-plus'
import {
  fetchNotifySettings,
  fetchSmsSettings,
  saveNotifySettings,
  testSms,
  testWebhook,
  updateSmsSettings,
  type NotifyResponse,
  type SmsSettingsPayload,
} from '@/api/admin'
import { errorMessage } from '@/api/http'
import HelpTip from '@/components/HelpTip.vue'
import { useAuthStore } from '@/stores/auth'
import { useDeptPage } from '@/composables/useDeptPage'

const loading = ref(false)
const saving = ref(false)
const auth = useAuthStore()
const data = ref<NotifyResponse | null>(null)
const webhook = ref('')
const policies = ref<
  { id: number; enabled: boolean; send_time: string; lead_days: number }[]
>([])
const templates = ref<Record<string, string>>({})
const phone = ref('')
const testingWebhook = ref(false)
const testingSms = ref(false)

const EMPTY_SMS_FORM: SmsSettingsPayload = {
  provider: '',
  backup_provider: '',
  aliyun_access_key_id: '',
  aliyun_access_key_secret: '',
  aliyun_sign_name: '',
  aliyun_template_code: '',
  tencent_secret_id: '',
  tencent_secret_key: '',
  tencent_sms_app_id: '',
  tencent_sign_name: '',
  tencent_template_id: '',
  tencent_region: '',
}
const smsForm = ref<SmsSettingsPayload>({ ...EMPTY_SMS_FORM })
const smsHasSecret = ref({ aliyun: false, tencent: false })
const smsSaving = ref(false)

const SMS_PROVIDER_OPTIONS = [
  { value: 'mock', label: '模拟发送（只写日志）' },
  { value: 'aliyun', label: '阿里云短信' },
  { value: 'tencent', label: '腾讯云短信' },
]

async function loadSmsSettings() {
  if (!auth.isAdmin) return
  try {
    const result = await fetchSmsSettings()
    smsForm.value = {
      provider: result.provider,
      backup_provider: result.backup_provider,
      aliyun_access_key_id: result.aliyun.access_key_id,
      aliyun_access_key_secret: '',
      aliyun_sign_name: result.aliyun.sign_name,
      aliyun_template_code: result.aliyun.template_code,
      tencent_secret_id: result.tencent.secret_id,
      tencent_secret_key: '',
      tencent_sms_app_id: result.tencent.sms_app_id,
      tencent_sign_name: result.tencent.sign_name,
      tencent_template_id: result.tencent.template_id,
      tencent_region: result.tencent.region,
    }
    smsHasSecret.value = {
      aliyun: result.aliyun.has_secret,
      tencent: result.tencent.has_secret,
    }
  } catch (error: any) {
    const status = error?.response?.status
    if (status !== 401 && status !== 403) {
      ElMessage.error(errorMessage(error, '短信配置加载失败'))
    }
  }
}

async function handleSaveSms() {
  smsSaving.value = true
  try {
    await updateSmsSettings(smsForm.value)
    ElMessage.success('短信通道配置已保存')
    await loadSmsSettings()
  } catch (error) {
    ElMessage.error(errorMessage(error, '短信配置保存失败'))
  } finally {
    smsSaving.value = false
  }
}

loadSmsSettings()

const templateMeta = computed(() => data.value?.templates ?? [])
const templateVariables = computed(() => data.value?.template_variables ?? [])

function resetTemplate(key: string) {
  const meta = templateMeta.value.find((item) => item.key === key)
  if (meta) templates.value[key] = meta.default
}

const recent = computed(() => data.value?.recent ?? [])
const quota = computed(
  () =>
    data.value?.quota ?? {
      year: new Date().getFullYear(),
      total_limit: 200,
      used: 0,
      remaining: 200,
      provider: '未配置',
    },
)
const stats = computed(
  () => data.value?.notice_stats ?? { pending: 0, sent: 0, failed: 0, skipped: 0 },
)
const smsAvailable = computed(() => data.value?.sms_available ?? false)

const statCards = computed(() => [
  { label: '待发送', value: stats.value.pending ?? 0 },
  { label: '已发送', value: stats.value.sent ?? 0 },
  { label: '发送失败', value: stats.value.failed ?? 0 },
  { label: '已跳过', value: stats.value.skipped ?? 0 },
])

const quotaPercent = computed(() => {
  if (!quota.value.total_limit) return 0
  return Math.min(Math.round((quota.value.used / quota.value.total_limit) * 100), 100)
})

async function load(deptId: number) {
  loading.value = true
  try {
    const result = await fetchNotifySettings(deptId)
    data.value = result
    webhook.value = result.department.wecom_webhook
    policies.value = result.policies.map((policy) => ({
      id: policy.id,
      enabled: policy.enabled,
      send_time: policy.send_time,
      lead_days: policy.lead_days,
    }))
    templates.value = Object.fromEntries(
      result.templates.map((item) => [item.key, item.content]),
    )
  } catch (error: any) {
    if (error?.response?.status !== 401) {
      ElMessage.error(errorMessage(error, '通知设置加载失败'))
    }
  } finally {
    loading.value = false
  }
}

const deptStore = useDeptPage(load)

async function handleSave() {
  const deptId = deptStore.currentId
  if (!deptId) return
  saving.value = true
  try {
    const result = await saveNotifySettings(deptId, {
      wecom_webhook: webhook.value.trim(),
      policies: policies.value,
      templates: templates.value,
    })
    ElMessage.success(
      result.refreshed
        ? `通知设置已保存，已按新策略重排 ${result.refreshed} 个未来班次的待发通知`
        : '通知设置已保存',
    )
    await load(deptId)
  } catch (error) {
    ElMessage.error(errorMessage(error, '保存失败'))
  } finally {
    saving.value = false
  }
}

async function handleTestWebhook() {
  const deptId = deptStore.currentId
  if (!deptId) return
  testingWebhook.value = true
  try {
    const result = await testWebhook(deptId)
    if (result.ok) {
      ElMessage.success(result.error || '测试消息已发送')
    } else {
      ElMessage.error(result.error || '测试消息发送失败')
    }
  } catch (error) {
    ElMessage.error(errorMessage(error, '测试发送失败'))
  } finally {
    testingWebhook.value = false
  }
}

async function handleTestSms() {
  const deptId = deptStore.currentId
  if (!deptId) return
  if (!phone.value.trim()) {
    ElMessage.warning('请填写接收测试短信的手机号')
    return
  }
  testingSms.value = true
  try {
    const result = await testSms(deptId, phone.value.trim())
    if (result.ok) {
      ElMessage.success(result.error || '测试短信已发送')
    } else {
      ElMessage.error(result.error || '测试短信发送失败')
    }
  } catch (error) {
    ElMessage.error(errorMessage(error, '测试发送失败'))
  } finally {
    testingSms.value = false
  }
}

function statusTagType(status: string): 'success' | 'warning' | 'info' | 'danger' {
  switch (status) {
    case 'sent':
      return 'success'
    case 'failed':
      return 'danger'
    case 'pending':
      return 'warning'
    default:
      return 'info'
  }
}
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>
          通知设置
          <HelpTip text="配置企业微信与短信提醒；短信按年度额度控制，超出后停止发送。" />
        </h1>
      </div>
      <div v-if="auth.canEdit" class="page-actions">
        <el-button type="primary" :loading="saving" @click="handleSave">保存设置</el-button>
      </div>
    </div>

    <div class="stat-grid">
      <div v-for="card in statCards" :key="card.label" class="stat-card card">
        <div class="stat-label">{{ card.label }}</div>
        <div class="stat-value">{{ card.value }}</div>
      </div>
    </div>

    <div class="two-col">
      <div class="panel card">
        <div class="panel-head">
          <div>
            <div class="panel-title">
              企业微信群机器人
              <HelpTip text="未配置时回退到环境变量；两者都为空则只写日志不实际发送。" />
            </div>
          </div>
          <el-tag
            :type="data?.wecom_configured ? 'success' : 'info'"
            effect="light"
            size="small"
          >
            {{ data?.wecom_configured ? '已配置' : '未配置' }}
          </el-tag>
        </div>
        <div class="panel-body">
          <el-input
            v-model="webhook"
            type="textarea"
            :rows="3"
            resize="none"
            :disabled="!auth.canEdit"
            placeholder="https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=..."
            class="webhook-input"
          />
          <div v-if="auth.canEdit" class="row-actions">
            <el-button :loading="testingWebhook" @click="handleTestWebhook">发送测试消息</el-button>
          </div>
        </div>
      </div>

      <div class="panel card">
        <div class="panel-head">
          <div class="panel-title">
            短信额度
            <HelpTip
              text="短信需企业资质，未配置时短信策略默认关闭；通道与密钥在下方「短信通道配置」中设置。"
            />
          </div>
          <el-tag type="info" effect="plain" size="small">{{ quota.year }} 年</el-tag>
        </div>
        <div class="panel-body">
          <div class="quota-line">
            <span class="quota-used">{{ quota.used }}</span>
            <span class="quota-total">/ {{ quota.total_limit }} 条</span>
            <span class="quota-remain">剩余 {{ quota.remaining }} 条</span>
          </div>
          <el-progress
            :percentage="quotaPercent"
            :stroke-width="8"
            :show-text="false"
            class="quota-bar"
          />
          <div class="quota-meta">
            <span>发送通道</span>
            <el-tag type="info" effect="plain" size="small">{{ quota.provider }}</el-tag>
          </div>
          <div v-if="auth.canEdit" class="quota-test">
            <el-input
              v-model="phone"
              placeholder="输入手机号发送测试短信"
              maxlength="20"
              :disabled="!smsAvailable"
            >
              <template #append>
                <el-button
                  :loading="testingSms"
                  :disabled="!smsAvailable"
                  @click="handleTestSms"
                >
                  发送测试
                </el-button>
              </template>
            </el-input>
            <div v-if="!smsAvailable" class="sms-hint">
              短信通道未开通：阿里云 / 腾讯云发短信需要企业资质，配置完整后自动可用。
            </div>
          </div>
        </div>
      </div>
    </div>

    <div v-if="auth.isAdmin" class="panel card sms-card">
      <div class="panel-head">
        <div>
          <div class="panel-title">
            短信通道配置
            <HelpTip text="阿里云 / 腾讯云短信需要企业资质；配置齐全后短信策略才可启用。密钥保存后不回显，留空表示保持原值。" />
          </div>
        </div>
        <div class="panel-head-actions">
          <el-tag type="warning" effect="plain" size="small">仅管理员</el-tag>
          <el-button type="primary" size="small" :loading="smsSaving" @click="handleSaveSms">
            保存短信配置
          </el-button>
        </div>
      </div>
      <div class="panel-body">
        <div class="sms-channel-row">
          <div class="sms-field">
            <span class="sms-label">主通道</span>
            <el-select v-model="smsForm.provider" placeholder="未配置">
              <el-option
                v-for="item in SMS_PROVIDER_OPTIONS"
                :key="item.value"
                :label="item.label"
                :value="item.value"
              />
            </el-select>
          </div>
          <div class="sms-field">
            <span class="sms-label">备用通道</span>
            <el-select v-model="smsForm.backup_provider" placeholder="不启用">
              <el-option label="不启用" value="" />
              <el-option
                v-for="item in SMS_PROVIDER_OPTIONS"
                :key="item.value"
                :label="item.label"
                :value="item.value"
              />
            </el-select>
          </div>
        </div>

        <div class="sms-provider-grid">
          <div class="sms-provider" :class="{ active: smsForm.provider === 'aliyun' }">
            <div class="sms-provider-head">
              <span>阿里云短信</span>
              <el-tag
                :type="smsHasSecret.aliyun ? 'success' : 'info'"
                effect="plain"
                size="small"
              >
                {{ smsHasSecret.aliyun ? '密钥已保存' : '未保存密钥' }}
              </el-tag>
            </div>
            <div class="sms-field">
              <span class="sms-label">AccessKey ID</span>
              <el-input v-model="smsForm.aliyun_access_key_id" placeholder="LTAI..." />
            </div>
            <div class="sms-field">
              <span class="sms-label">AccessKey Secret</span>
              <el-input
                v-model="smsForm.aliyun_access_key_secret"
                type="password"
                show-password
                :placeholder="smsHasSecret.aliyun ? '已保存，留空保持不变' : '请输入 AccessKey Secret'"
              />
            </div>
            <div class="sms-field">
              <span class="sms-label">短信签名</span>
              <el-input v-model="smsForm.aliyun_sign_name" placeholder="例如：值班提醒" />
            </div>
            <div class="sms-field">
              <span class="sms-label">模板 CODE</span>
              <el-input v-model="smsForm.aliyun_template_code" placeholder="SMS_123456789" />
            </div>
          </div>

          <div class="sms-provider" :class="{ active: smsForm.provider === 'tencent' }">
            <div class="sms-provider-head">
              <span>腾讯云短信</span>
              <el-tag
                :type="smsHasSecret.tencent ? 'success' : 'info'"
                effect="plain"
                size="small"
              >
                {{ smsHasSecret.tencent ? '密钥已保存' : '未保存密钥' }}
              </el-tag>
            </div>
            <div class="sms-field">
              <span class="sms-label">SecretId</span>
              <el-input v-model="smsForm.tencent_secret_id" placeholder="AKID..." />
            </div>
            <div class="sms-field">
              <span class="sms-label">SecretKey</span>
              <el-input
                v-model="smsForm.tencent_secret_key"
                type="password"
                show-password
                :placeholder="smsHasSecret.tencent ? '已保存，留空保持不变' : '请输入 SecretKey'"
              />
            </div>
            <div class="sms-field">
              <span class="sms-label">SmsSdkAppId</span>
              <el-input v-model="smsForm.tencent_sms_app_id" placeholder="1400xxxxxx" />
            </div>
            <div class="sms-field">
              <span class="sms-label">短信签名</span>
              <el-input v-model="smsForm.tencent_sign_name" placeholder="例如：值班提醒" />
            </div>
            <div class="sms-field">
              <span class="sms-label">模板 ID</span>
              <el-input v-model="smsForm.tencent_template_id" placeholder="1234567" />
            </div>
            <div class="sms-field">
              <span class="sms-label">地域</span>
              <el-input v-model="smsForm.tencent_region" placeholder="ap-guangzhou" />
            </div>
          </div>
        </div>
      </div>
    </div>

    <div class="panel card template-card">
      <div class="panel-head">
        <div>
          <div class="panel-title">
            通知文案模板
            <HelpTip text="按部门保存；留空使用内置模板。短信正文由云厂商审核模板决定，仅传姓名、日期、类型、链接。" />
          </div>
        </div>
        <el-tag type="info" effect="plain" size="small">企业微信</el-tag>
      </div>
      <div class="panel-body">
        <div class="template-grid">
          <div v-for="item in templateMeta" :key="item.key" class="template-item">
            <div class="template-head">
              <span class="template-label">{{ item.label }}</span>
              <span v-if="templates[item.key] !== item.default" class="template-flag">
                已自定义
              </span>
              <el-button
                v-if="auth.canEdit"
                link
                type="primary"
                size="small"
                @click="resetTemplate(item.key)"
              >
                恢复默认
              </el-button>
            </div>
            <el-input
              v-model="templates[item.key]"
              type="textarea"
              :rows="5"
              resize="none"
              :disabled="!auth.canEdit"
              class="template-input"
            />
          </div>
        </div>
        <div class="template-vars">
          <span class="template-vars-label">可用变量</span>
          <code v-for="name in templateVariables" :key="name" class="var-chip">
            {{ '{' + name + '}' }}
          </code>
        </div>
      </div>
    </div>

    <div class="panel card policy-card">
      <div class="panel-head">
        <div>
          <div class="panel-title">
            提醒策略
            <HelpTip text="默认提前 2 天与提前 1 天 15:00 各提醒一次，当天不再提醒；提前天数（0 表示当天）与发送时间都可修改，保存后立即按新策略重排未来班次的待发通知，可用于临时补发。短信需企业资质，未开通时短信策略强制关闭。" />
          </div>
        </div>
      </div>      <el-table v-loading="loading" :data="data?.policies ?? []" style="width: 100%">
        <el-table-column label="班次类型" width="110">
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
        <el-table-column label="提前天数" width="150">
          <template #default="{ row }">
            <el-input-number
              v-model="policies.find((item) => item.id === row.id)!.lead_days"
              :min="0"
              :max="30"
              :step="1"
              step-strictly
              size="small"
              controls-position="right"
              :disabled="!auth.canEdit"
              :style="{ width: '100%' }"
            />
          </template>
        </el-table-column>
        <el-table-column label="渠道" width="120">
          <template #default="{ row }">
            <el-tag
              :type="row.channel === 'wecom' ? 'primary' : 'info'"
              effect="plain"
              size="small"
            >
              {{ row.channel_label }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="发送时间" width="160">
          <template #default="{ row }">
            <el-time-picker
              v-model="policies.find((item) => item.id === row.id)!.send_time"
              format="HH:mm"
              value-format="HH:mm"
              :clearable="false"
              :disabled="!auth.canEdit"
              size="small"
              class="time-picker"
              :style="{ width: '100%' }"
            />
          </template>
        </el-table-column>
        <el-table-column label="启用" width="90" align="center">
          <template #default="{ row }">
            <el-switch
              v-model="policies.find((item) => item.id === row.id)!.enabled"
              size="small"
              :disabled="!auth.canEdit || (row.channel === 'sms' && !smsAvailable)"
            />
          </template>
        </el-table-column>
        <el-table-column label="说明" min-width="200">
          <template #default="{ row }">
            <span class="faint">
              {{
                row.channel === 'sms' && !smsAvailable
                  ? '短信未开通（需企业资质），暂不可启用'
                  : (policies.find((item) => item.id === row.id)?.lead_days ?? row.lead_days) === 0
                    ? '当天提醒，作为最后确认'
                    : (policies.find((item) => item.id === row.id)?.lead_days ?? row.lead_days) === 1
                      ? '提前一天提醒，便于预知排班'
                      : `提前 ${policies.find((item) => item.id === row.id)?.lead_days ?? row.lead_days} 天提醒`
              }}
            </span>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <div class="panel card recent-card">
      <div class="panel-head">
        <div>
          <div class="panel-title">
            最近通知
            <HelpTip text="展示最近 8 条发送记录，完整记录见操作台账。" />
          </div>
        </div>
      </div>
      <el-table :data="recent" empty-text="暂无通知记录" style="width: 100%">
        <el-table-column label="计划时间" width="150" prop="send_at" />
        <el-table-column label="人员" width="110" prop="person_name" />
        <el-table-column label="班次" width="150">
          <template #default="{ row }">{{ row.day }} · {{ row.duty_type_label }}</template>
        </el-table-column>
        <el-table-column label="渠道" width="100" prop="channel_label" />
        <el-table-column label="时机" width="90" prop="stage_label" />
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag :type="statusTagType(row.status)" effect="plain" size="small">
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
  </div>
</template>

<style scoped>
.webhook-input :deep(.el-textarea__inner) {
  font-size: 12.5px;
  line-height: 1.7;
}

.row-actions {
  display: flex;
  justify-content: flex-end;
  margin-top: 12px;
}

.quota-line {
  display: flex;
  align-items: baseline;
  gap: 6px;
}

.quota-used {
  font-size: 26px;
  font-weight: 600;
  letter-spacing: 0.3px;
}

.quota-total {
  font-size: 12.5px;
  color: var(--text-muted);
}

.quota-remain {
  margin-left: auto;
  font-size: 12.5px;
  color: var(--text-muted);
}

.quota-bar {
  margin: 12px 0 14px;
}

.quota-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12.5px;
  color: var(--text-muted);
  margin-bottom: 12px;
}

.quota-test {
  margin-bottom: 10px;
}

.hint {
  font-size: 11.5px;
  color: var(--text-faint);
  line-height: 1.6;
}

.sms-hint {
  margin-bottom: 12px;
}

.sms-card {
  margin-bottom: 16px;
}

.panel-head-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}

.sms-channel-row {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.sms-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-bottom: 10px;
}

.sms-field:last-child {
  margin-bottom: 0;
}

.sms-label {
  font-size: 12px;
  color: var(--text-muted);
}

.sms-provider-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
  margin: 10px 0 12px;
  align-items: start;
}

.sms-provider {
  padding: 12px 14px 14px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--soft-bg);
}

.sms-provider.active {
  border-color: var(--brand);
  background: var(--brand-soft);
}

.sms-provider-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
  font-size: 13px;
  font-weight: 600;
}

@media (max-width: 900px) {
  .sms-channel-row,
  .sms-provider-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

.template-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

.template-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.template-label {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-muted);
}

.template-flag {
  font-size: 10.5px;
  line-height: 16px;
  padding: 0 5px;
  border-radius: 3px;
  color: var(--brand);
  background: var(--brand-soft);
}

.template-head .el-button {
  margin-left: auto;
}

.template-input :deep(.el-textarea__inner) {
  font-size: 12.5px;
  line-height: 1.7;
}

.template-vars {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin: 12px 0 8px;
}

.template-vars-label {
  font-size: 12px;
  color: var(--text-muted);
  margin-right: 2px;
}

.var-chip {
  padding: 1px 6px;
  border: 1px solid var(--line);
  border-radius: 4px;
  background: var(--soft-bg);
  font-size: 11.5px;
  color: var(--text-muted);
}

.policy-card {
  margin-top: 16px;
}

@media (max-width: 900px) {
  .template-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

.recent-card {
  margin-top: 16px;
}
</style>
