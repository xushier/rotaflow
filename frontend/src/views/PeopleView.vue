<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  Delete,
  OfficeBuilding,
  Plus,
  Rank,
  Search,
  Upload,
} from '@element-plus/icons-vue'
import Sortable from 'sortablejs'
import {
  createOffice,
  createPerson,
  createUnavailable,
  deleteOffice,
  deletePerson,
  fetchPeople,
  importPeople,
  reorderPeople,
  replanSchedule,
  updatePerson,
  type PeopleOffice,
  type PeopleResponse,
  type PersonRow,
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

const loading = ref(false)
const auth = useAuthStore()
const data = ref<PeopleResponse | null>(null)
const keyword = ref('')
const officeFilter = ref<number | ''>('')
const activeTab = ref<'people' | 'leave'>('people')

const items = computed(() => data.value?.items ?? [])
const offices = computed(() => data.value?.offices ?? [])
const unavailable = computed(() => data.value?.unavailable ?? [])
const credits = computed(() => data.value?.credits ?? [])
const summary = computed(
  () =>
    data.value?.summary ?? {
      total: 0,
      active: 0,
      inactive: 0,
      office_count: 0,
      on_leave: 0,
    },
)

const filtered = computed(() => {
  const kw = keyword.value.trim()
  return items.value.filter((person) => {
    if (officeFilter.value !== '' && person.office_id !== officeFilter.value) return false
    if (!kw) return true
    return (
      person.name.includes(kw) ||
      person.phone.includes(kw) ||
      person.wecom_userid.includes(kw)
    )
  })
})

const statCards = computed(() => [
  { label: '在职人员', value: summary.value.active },
  { label: '已停用', value: summary.value.inactive },
  { label: '办公室', value: summary.value.office_count },
  { label: '出差 / 请假中', value: summary.value.on_leave },
])

async function load(deptId: number) {
  loading.value = true
  try {
    data.value = await fetchPeople(deptId)
  } catch (error: any) {
    if (error?.response?.status !== 401) {
      ElMessage.error(errorMessage(error, '人员数据加载失败'))
    }
  } finally {
    loading.value = false
    await nextTick()
    initSortable()
  }
}

const deptStore = useDeptPage(load)

function reload() {
  if (deptStore.currentId) load(deptStore.currentId)
}

function initial(name: string): string {
  return name ? name.slice(0, 1) : '?'
}

/* ---------- 轮转顺序 ---------- */
const orderIndex = computed(() => {
  const map = new Map<number, number>()
  items.value.forEach((person, index) => map.set(person.id, index + 1))
  return map
})

const reordering = ref(false)
const tableWrap = ref<HTMLElement | null>(null)
let sortable: Sortable | null = null

// 拖动排序仅在未筛选时启用，避免局部顺序与全量顺序混淆
const dragDisabled = computed(
  () => !auth.canEdit || filtered.value.length !== items.value.length,
)

const dragTip = computed(() =>
  dragDisabled.value ? '清空搜索与办公室筛选后可拖动排序' : '拖动调整轮转顺序',
)

function initSortable() {
  if (sortable || !tableWrap.value) return
  const tbody = tableWrap.value.querySelector(
    '.el-table__body-wrapper tbody',
  ) as HTMLElement | null
  if (!tbody) return
  sortable = Sortable.create(tbody, {
    animation: 160,
    handle: '.drag-handle',
    ghostClass: 'drag-ghost',
    disabled: dragDisabled.value,
    onEnd: (event) => {
      const { oldIndex, newIndex } = event
      if (oldIndex === undefined || newIndex === undefined || oldIndex === newIndex) {
        return
      }
      void applyDragOrder(oldIndex, newIndex)
    },
  })
}

async function applyDragOrder(oldIndex: number, newIndex: number) {
  const deptId = deptStore.currentId
  if (!deptId) return
  if (dragDisabled.value) {
    reload()
    return
  }
  const ids = items.value.map((person) => person.id)
  const [moved] = ids.splice(oldIndex, 1)
  ids.splice(newIndex, 0, moved)
  reordering.value = true
  try {
    const result = await reorderPeople(deptId, ids)
    ElMessage.success('轮转顺序已更新')
    reload()
    await promptReplan(deptId, result.future_pending)
  } catch (error) {
    ElMessage.error(errorMessage(error, '调整顺序失败'))
    reload()
  } finally {
    reordering.value = false
  }
}

async function promptReplan(deptId: number, futurePending: number) {
  if (!futurePending) return
  try {
    await ElMessageBox.confirm(
      `未来还有 ${futurePending} 个待确认班次仍按旧顺序安排。是否立即按新的轮转顺序重排？已确认的班次不受影响。`,
      '按新顺序重排未来班次',
      {
        confirmButtonText: '立即重排',
        cancelButtonText: '保持不变',
        type: 'info',
      },
    )
  } catch {
    return
  }
  try {
    const start = new Date()
    const end = new Date()
    end.setDate(end.getDate() + 60)
    const result = await replanSchedule(deptId, toISO(start), toISO(end))
    ElMessage.success(
      `已重排：撤销 ${result.cleared} 个旧安排，重新分配 ${result.assigned} 个`,
    )
    reload()
  } catch (error) {
    ElMessage.error(errorMessage(error, '重排未来班次失败'))
  }
}

watch([dragDisabled, reordering], ([disabled, busy]) => {
  sortable?.option('disabled', disabled || busy)
})

onMounted(async () => {
  await nextTick()
  initSortable()
})

onBeforeUnmount(() => {
  sortable?.destroy()
  sortable = null
})

/* ---------- 新增 / 编辑人员 ---------- */
const personDialog = reactive({
  visible: false,
  submitting: false,
  mode: 'create' as 'create' | 'edit',
  id: 0,
  name: '',
  phone: '',
  wecom_userid: '',
  office_id: null as number | null,
})

function openCreatePerson() {
  if (offices.value.length === 0) {
    ElMessage.warning('请先新增办公室')
    return
  }
  personDialog.mode = 'create'
  personDialog.id = 0
  personDialog.name = ''
  personDialog.phone = ''
  personDialog.wecom_userid = ''
  personDialog.office_id = offices.value[0].id
  personDialog.visible = true
}

function openEditPerson(row: PersonRow) {
  personDialog.mode = 'edit'
  personDialog.id = row.id
  personDialog.name = row.name
  personDialog.phone = row.phone
  personDialog.wecom_userid = row.wecom_userid
  personDialog.office_id = row.office_id
  personDialog.visible = true
}

async function confirmDuplicateName(name: string): Promise<boolean> {
  const same = items.value.filter((person) => person.name === name)
  if (!same.length) return true
  const detail = same
    .map(
      (person) =>
        `${person.office_name || '未分组'}${person.active ? '' : '（已停用）'}`,
    )
    .join('、')
  try {
    await ElMessageBox.confirm(
      `已存在同名人员“${name}”（${detail}），仍要添加吗？`,
      '存在同名人员',
      { type: 'warning', confirmButtonText: '仍然添加', cancelButtonText: '取消' },
    )
    return true
  } catch {
    return false
  }
}

async function submitPerson() {
  const deptId = deptStore.currentId
  if (!deptId) return
  const name = personDialog.name.trim()
  if (!name) {
    ElMessage.warning('请填写姓名')
    return
  }
  if (!personDialog.office_id) {
    ElMessage.warning('请选择办公室')
    return
  }
  if (personDialog.mode === 'create' && !(await confirmDuplicateName(name))) {
    return
  }
  personDialog.submitting = true
  try {
    if (personDialog.mode === 'create') {
      await createPerson(deptId, {
        name,
        phone: personDialog.phone.trim(),
        wecom_userid: personDialog.wecom_userid.trim(),
        office_id: personDialog.office_id,
      })
      ElMessage.success(`已新增人员：${name}`)
    } else {
      await updatePerson(personDialog.id, {
        name,
        phone: personDialog.phone.trim(),
        wecom_userid: personDialog.wecom_userid.trim(),
        office_id: personDialog.office_id,
      })
      ElMessage.success('人员信息已更新')
    }
    personDialog.visible = false
    reload()
  } catch (error) {
    ElMessage.error(errorMessage(error, '保存失败'))
  } finally {
    personDialog.submitting = false
  }
}

async function beforeToggle(row: PersonRow): Promise<boolean> {
  if (!row.active) return true
  try {
    await ElMessageBox.confirm(
      `停用后 ${row.name} 将不再参与轮值，确认停用？`,
      '停用人员',
      { type: 'warning', confirmButtonText: '停用', cancelButtonText: '取消' },
    )
    return true
  } catch {
    return false
  }
}

async function toggleActive(row: PersonRow, value: boolean) {
  try {
    await updatePerson(row.id, { active: value })
    ElMessage.success(value ? `已启用 ${row.name}` : `已停用 ${row.name}`)
    reload()
  } catch (error) {
    ElMessage.error(errorMessage(error, '状态更新失败'))
  }
}

async function removePerson(row: PersonRow) {
  try {
    await ElMessageBox.confirm(
      `确定删除人员“${row.name}”吗？删除后无法恢复；已有排班记录的人员请改用停用。`,
      '删除人员',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    await deletePerson(row.id)
    ElMessage.success(`已删除 ${row.name}`)
    reload()
  } catch (error) {
    ElMessage.error(errorMessage(error, '删除失败'))
  }
}

/* ---------- 办公室 ---------- */
const officeDialog = reactive({ visible: false, submitting: false, name: '' })
const officeManageVisible = ref(false)

function openOfficeDialog() {
  if (!deptStore.currentId) {
    ElMessage.warning('请先创建部门')
    return
  }
  officeDialog.name = ''
  officeDialog.visible = true
}

function openOfficeManage() {
  if (!deptStore.currentId) {
    ElMessage.warning('请先创建部门')
    return
  }
  officeManageVisible.value = true
}

async function removeOffice(row: PeopleOffice) {
  if (row.people_count > 0) {
    ElMessage.warning(
      `办公室“${row.name}”下还有 ${row.people_count} 名人员，请先调整人员所属办公室`,
    )
    return
  }
  try {
    await ElMessageBox.confirm(
      `确定删除办公室“${row.name}”吗？删除后无法恢复。`,
      '删除办公室',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    await deleteOffice(row.id)
    ElMessage.success(`已删除办公室：${row.name}`)
    reload()
  } catch (error) {
    ElMessage.error(errorMessage(error, '删除办公室失败'))
  }
}

async function submitOffice() {
  const deptId = deptStore.currentId
  if (!deptId) {
    ElMessage.warning('请先创建部门')
    return
  }
  const name = officeDialog.name.trim()
  if (!name) {
    ElMessage.warning('请填写办公室名称')
    return
  }
  officeDialog.submitting = true
  try {
    await createOffice(deptId, name)
    ElMessage.success(`已新增办公室：${name}`)
    officeDialog.visible = false
    reload()
  } catch (error) {
    ElMessage.error(errorMessage(error, '新增办公室失败'))
  } finally {
    officeDialog.submitting = false
  }
}

/* ---------- 导入人员 ---------- */
const importing = ref(false)

async function handleImport(options: { file: File }) {
  const deptId = deptStore.currentId
  if (!deptId) return
  importing.value = true
  try {
    const result = await importPeople(deptId, options.file)
    ElMessage.success(`导入完成：新增 ${result.created} 人，跳过 ${result.skipped} 行`)
    reload()
  } catch (error) {
    ElMessage.error(errorMessage(error, '导入失败'))
  } finally {
    importing.value = false
  }
}

/* ---------- 出差 / 请假 ---------- */
const leaveDialog = reactive({
  visible: false,
  submitting: false,
  mode: 'person' as 'person' | 'office',
  person_ids: [] as number[],
  office_ids: [] as number[],
  range: [] as string[],
  kind: 'trip',
  note: '',
  reassign: true,
})

function openLeaveDialog() {
  const start = new Date()
  const end = new Date(start)
  end.setDate(end.getDate() + 2)
  leaveDialog.mode = 'person'
  leaveDialog.person_ids = []
  leaveDialog.office_ids = []
  leaveDialog.range = [toISO(start), toISO(end)]
  leaveDialog.kind = 'trip'
  leaveDialog.note = ''
  leaveDialog.reassign = true
  leaveDialog.visible = true
}

async function submitLeave() {
  const deptId = deptStore.currentId
  if (!deptId) return
  if (!leaveDialog.range || leaveDialog.range.length !== 2) {
    ElMessage.warning('请选择起止日期')
    return
  }
  const payload = {
    start: leaveDialog.range[0],
    end: leaveDialog.range[1],
    kind: leaveDialog.kind,
    note: leaveDialog.note.trim(),
    reassign: leaveDialog.reassign,
    person_ids: leaveDialog.mode === 'person' ? leaveDialog.person_ids : [],
    office_ids: leaveDialog.mode === 'office' ? leaveDialog.office_ids : [],
  }
  if (payload.person_ids.length === 0 && payload.office_ids.length === 0) {
    ElMessage.warning(leaveDialog.mode === 'person' ? '请选择人员' : '请选择办公室')
    return
  }
  leaveDialog.submitting = true
  try {
    const result = await createUnavailable(deptId, payload)
    ElMessage.success(
      `已登记 ${result.people} 人；重排 ${result.reassigned} 班，待补 ${result.unfilled} 班，返岗优先额度 ${result.credits}`,
    )
    leaveDialog.visible = false
    reload()
  } catch (error) {
    ElMessage.error(errorMessage(error, '登记失败'))
  } finally {
    leaveDialog.submitting = false
  }
}

/* ---------- 展示辅助 ---------- */
const kindOptions = [
  { value: 'trip', label: '出差' },
  { value: 'leave', label: '请假' },
  { value: 'other', label: '其他' },
]
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>
          人员管理
          <HelpTip text="维护人员与所属办公室；拖动“轮转序”前的图标可调整顺序，支持 CSV / Excel 导入。" />
        </h1>
      </div>
      <div v-if="auth.canEdit" class="page-actions">
        <el-button :icon="OfficeBuilding" plain @click="openOfficeManage">
          管理办公室
        </el-button>
        <el-button :icon="Plus" plain @click="openOfficeDialog">新增办公室</el-button>
        <el-upload
          :show-file-list="false"
          accept=".csv,.xlsx,.xlsm"
          :http-request="handleImport"
          :disabled="importing"
        >
          <el-button :icon="Upload" :loading="importing">导入人员</el-button>
        </el-upload>
        <el-button type="primary" :icon="Plus" @click="openCreatePerson">新增人员</el-button>
      </div>
    </div>

    <div class="stat-grid">
      <div v-for="card in statCards" :key="card.label" class="stat-card card">
        <div class="stat-label">{{ card.label }}</div>
        <div class="stat-value">{{ card.value }}</div>
      </div>
    </div>

    <div class="panel card">
      <el-tabs v-model="activeTab" class="panel-tabs">
        <el-tab-pane label="人员名单" name="people">
          <div class="toolbar">
            <div class="toolbar-left">
              <el-input
                v-model="keyword"
                class="search-input"
                placeholder="搜索姓名 / 手机号"
                clearable
                :prefix-icon="Search"
              />
              <el-select v-model="officeFilter" class="office-filter" placeholder="全部办公室">
                <el-option label="全部办公室" value="" />
                <el-option
                  v-for="office in offices"
                  :key="office.id"
                  :label="`${office.name}（${office.people_count} 人）`"
                  :value="office.id"
                />
              </el-select>
            </div>
            <span class="faint toolbar-count">共 {{ filtered.length }} 人</span>
          </div>

          <div ref="tableWrap" class="table-wrap">
            <el-table
              v-loading="loading"
              :data="filtered"
              row-key="id"
              empty-text="暂无人员，请新增或导入"
              style="width: 100%"
            >
              <el-table-column label="姓名" min-width="150">
                <template #default="{ row }">
                  <div class="person-cell">
                    <span class="dot" :class="{ off: !row.active }">{{ initial(row.name) }}</span>
                    <div class="person-main">
                      <span class="person-name">{{ row.name }}</span>
                      <span v-if="row.unavailable_count" class="person-flag">出差 / 请假中</span>
                    </div>
                  </div>
                </template>
              </el-table-column>
              <el-table-column label="轮转序" width="96" align="center">
                <template #default="{ row }">
                  <div class="order-cell">
                    <el-icon
                      v-if="auth.canEdit"
                      class="drag-handle"
                      :class="{ disabled: dragDisabled }"
                      :title="dragTip"
                    >
                      <Rank />
                    </el-icon>
                    <span class="order-no">{{ orderIndex.get(row.id) }}</span>
                  </div>
                </template>
              </el-table-column>
              <el-table-column label="办公室" width="120">
                <template #default="{ row }">
                  <el-tag v-if="row.office_name" type="info" effect="plain" size="small">
                    {{ row.office_name }}
                  </el-tag>
                  <span v-else class="faint">未分组</span>
                </template>
              </el-table-column>
              <el-table-column label="手机号" width="140">
                <template #default="{ row }">
                  <span :class="{ faint: !row.phone }">{{ row.phone || '—' }}</span>
                </template>
              </el-table-column>
              <el-table-column label="企微 UserID" width="150">
                <template #default="{ row }">
                  <span :class="{ faint: !row.wecom_userid }">
                    {{ row.wecom_userid || '—' }}
                  </span>
                </template>
              </el-table-column>
              <el-table-column label="未来班次" width="100" align="center">
                <template #default="{ row }">{{ row.upcoming }}</template>
              </el-table-column>
              <el-table-column label="启用" width="90" align="center">
                <template #default="{ row }">
                  <el-switch
                    v-if="auth.canEdit"
                    :model-value="row.active"
                    :before-change="() => beforeToggle(row)"
                    @change="(value: boolean) => toggleActive(row, value)"
                  />
                  <el-tag v-else :type="row.active ? 'success' : 'info'" effect="plain" size="small">
                    {{ row.active ? '启用' : '停用' }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column
                v-if="auth.canEdit"
                label="操作"
                width="152"
                align="right"
                fixed="right"
                class-name="action-cell"
              >
                <template #default="{ row }">
                  <div class="action-buttons">
                    <el-button size="small" type="primary" plain @click="openEditPerson(row)">
                      编辑
                    </el-button>
                    <el-button
                      size="small"
                      type="danger"
                      plain
                      :icon="Delete"
                      @click="removePerson(row)"
                    >
                      删除
                    </el-button>
                  </div>
                </template>
              </el-table-column>
            </el-table>
          </div>
        </el-tab-pane>

        <el-tab-pane label="出差与返岗额度" name="leave">
          <div class="toolbar">
            <div class="toolbar-left">
              <span class="muted">出差 / 请假登记</span>
              <HelpTip text="登记后可不排受影响班次，并可自动重排；出差返岗会生成优先额度。" />
            </div>
            <el-button
              v-if="auth.canEdit"
              type="primary"
              plain
              :icon="Plus"
              @click="openLeaveDialog"
            >
              登记出差 / 请假
            </el-button>
          </div>

          <div class="sub-title">进行中的登记</div>
          <el-table
            v-loading="loading"
            :data="unavailable"
            empty-text="暂无出差 / 请假登记"
            style="width: 100%"
          >
            <el-table-column label="人员" min-width="120" prop="person_name" />
            <el-table-column label="办公室" width="110">
              <template #default="{ row }">{{ row.office_name || '—' }}</template>
            </el-table-column>
            <el-table-column label="类型" width="90">
              <template #default="{ row }">
                <el-tag :type="row.kind === 'trip' ? 'warning' : 'success'" effect="light" size="small">
                  {{ row.kind_label }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="开始" width="120" prop="start_day" />
            <el-table-column label="结束" width="120" prop="end_day" />
            <el-table-column label="备注" min-width="160">
              <template #default="{ row }">
                <span :class="{ faint: !row.note }">{{ row.note || '—' }}</span>
              </template>
            </el-table-column>
          </el-table>

          <div class="sub-title">返岗优先额度</div>
          <el-table
            v-loading="loading"
            :data="credits"
            empty-text="暂无待使用的返岗优先额度"
            style="width: 100%"
          >
            <el-table-column label="人员" min-width="120" prop="person_name" />
            <el-table-column label="类型" width="90">
              <template #default="{ row }">
                <el-tag type="success" effect="plain" size="small">
                  {{ row.duty_type_label }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="办公室" width="110">
              <template #default="{ row }">{{ row.office_name || '—' }}</template>
            </el-table-column>
            <el-table-column label="剩余" width="80" align="center" prop="remaining" />
            <el-table-column label="到期" width="120" prop="expires_at" />
            <el-table-column label="说明" min-width="160">
              <template #default="{ row }">{{ row.reason }}</template>
            </el-table-column>
          </el-table>
        </el-tab-pane>
      </el-tabs>
    </div>

    <!-- 新增 / 编辑人员 -->
    <el-dialog
      v-model="personDialog.visible"
      :title="personDialog.mode === 'create' ? '新增人员' : '编辑人员'"
      width="min(440px, calc(100vw - 32px))"
    >
      <el-form label-width="104px" @submit.prevent="submitPerson">
        <el-form-item label="姓名" required>
          <el-input v-model="personDialog.name" placeholder="请输入姓名" maxlength="40" />
        </el-form-item>
        <el-form-item label="办公室" required>
          <el-select v-model="personDialog.office_id" placeholder="请选择办公室" style="width: 100%">
            <el-option
              v-for="office in offices"
              :key="office.id"
              :label="office.name"
              :value="office.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="手机号">
          <el-input v-model="personDialog.phone" placeholder="用于短信提醒" maxlength="20" />
        </el-form-item>
        <el-form-item label="企微 UserID">
          <div class="field-inline">
            <el-input
              v-model="personDialog.wecom_userid"
              placeholder="用于群机器人 @ 提醒"
              maxlength="60"
            />
            <HelpTip text="企业微信管理后台 → 通讯录 → 成员详情里的「账号」；群机器人 @ 提醒使用。" />
          </div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="personDialog.visible = false">取消</el-button>
        <el-button type="primary" :loading="personDialog.submitting" @click="submitPerson">
          保存
        </el-button>
      </template>
    </el-dialog>

    <!-- 新增办公室 -->
    <el-dialog v-model="officeDialog.visible" title="新增办公室" width="min(400px, calc(100vw - 32px))">
      <el-form label-width="84px" @submit.prevent="submitOffice">
        <el-form-item label="名称" required>
          <el-input v-model="officeDialog.name" placeholder="如：301" maxlength="40" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="officeDialog.visible = false">取消</el-button>
        <el-button type="primary" :loading="officeDialog.submitting" @click="submitOffice">
          保存
        </el-button>
      </template>
    </el-dialog>

    <!-- 办公室管理 -->
    <el-dialog
      v-model="officeManageVisible"
      title="办公室管理"
      width="min(520px, calc(100vw - 32px))"
    >
      <el-table :data="offices" empty-text="暂无办公室" style="width: 100%">
        <el-table-column label="办公室" min-width="140">
          <template #default="{ row }">
            <span>{{ row.name }}</span>
          </template>
        </el-table-column>
        <el-table-column label="人数" width="80" align="center">
          <template #default="{ row }">{{ row.people_count }}</template>
        </el-table-column>
        <el-table-column v-if="auth.canEdit" label="操作" width="100" align="right">
          <template #default="{ row }">
            <el-button
              size="small"
              type="danger"
              plain
              :icon="Delete"
              @click="removeOffice(row)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <template #footer>
        <el-button @click="officeManageVisible = false">关闭</el-button>
      </template>
    </el-dialog>

    <!-- 登记出差 / 请假 -->
    <el-dialog
      v-model="leaveDialog.visible"
      title="登记出差 / 请假"
      width="min(480px, calc(100vw - 32px))"
    >
      <el-form label-width="96px" @submit.prevent="submitLeave">
        <el-form-item label="选择方式">
          <el-radio-group v-model="leaveDialog.mode">
            <el-radio-button value="person">按人员</el-radio-button>
            <el-radio-button value="office">按办公室</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="leaveDialog.mode === 'person'" label="人员" required>
          <el-select
            v-model="leaveDialog.person_ids"
            multiple
            filterable
            collapse-tags
            collapse-tags-tooltip
            placeholder="可多选"
            style="width: 100%"
          >
            <el-option
              v-for="person in items.filter((item) => item.active)"
              :key="person.id"
              :label="person.office_name ? `${person.name}（${person.office_name}）` : person.name"
              :value="person.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item v-else label="办公室" required>
          <el-select
            v-model="leaveDialog.office_ids"
            multiple
            collapse-tags
            collapse-tags-tooltip
            placeholder="可多选"
            style="width: 100%"
          >
            <el-option
              v-for="office in offices"
              :key="office.id"
              :label="office.name"
              :value="office.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="起止日期" required>
          <el-date-picker
            v-model="leaveDialog.range"
            type="daterange"
            range-separator="至"
            start-placeholder="开始日期"
            end-placeholder="结束日期"
            value-format="YYYY-MM-DD"
            :clearable="false"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item label="类型">
          <el-select v-model="leaveDialog.kind" style="width: 100%">
            <el-option v-for="item in kindOptions" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="leaveDialog.note" placeholder="可选" maxlength="60" />
        </el-form-item>
        <el-form-item label="重排班次">
          <el-switch v-model="leaveDialog.reassign" />
          <HelpTip text="自动为受影响班次重新找人；出差人员获得返岗优先额度。" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="leaveDialog.visible = false">取消</el-button>
        <el-button type="primary" :loading="leaveDialog.submitting" @click="submitLeave">
          登记
        </el-button>
      </template>
    </el-dialog>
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

.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 14px 0;
  flex-wrap: wrap;
}

.toolbar-left {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.search-input {
  width: 220px;
}

.office-filter {
  width: 168px;
}

.toolbar-count {
  font-size: 12.5px;
}

.table-wrap {
  padding-bottom: 6px;
}

.person-cell {
  display: flex;
  align-items: center;
  gap: 10px;
}

.person-cell .dot {
  width: 26px;
  height: 26px;
  border-radius: 50%;
  background: #f3f4f6;
  color: #4b5563;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 11.5px;
  font-weight: 600;
  flex-shrink: 0;
}

.person-cell .dot.off {
  background: #f9fafb;
  color: var(--text-faint);
}

.person-main {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.person-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.person-flag {
  font-size: 11px;
  color: #b45309;
  background: #fffbeb;
  border: 1px solid #fde68a;
  border-radius: 4px;
  padding: 0 5px;
  line-height: 18px;
  flex-shrink: 0;
}

.sub-title {
  font-size: 12.5px;
  color: var(--text-muted);
  margin: 4px 0 10px;
  padding-top: 4px;
}

.order-cell {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.drag-handle {
  cursor: grab;
  color: var(--text-faint);
}

.drag-handle:hover {
  color: var(--brand);
}

.drag-handle:active {
  cursor: grabbing;
}

.drag-handle.disabled {
  cursor: not-allowed;
  opacity: 0.45;
}

/* SortableJS 拖动中的行占位样式 */
:deep(.drag-ghost) {
  opacity: 0.45;
  background: var(--el-fill-color-light);
}

.field-inline {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
}

.field-inline :deep(.el-input) {
  flex: 1;
}

.order-no {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 24px;
  height: 22px;
  padding: 0 6px;
  border-radius: 999px;
  background: var(--surface-soft, #f1f5f9);
  color: var(--text-muted);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}

@media (max-width: 767px) {
  .panel-tabs {
    padding: 0 14px;
  }

  .search-input,
  .office-filter {
    width: 100%;
  }

  .toolbar-left {
    width: 100%;
  }

  .toolbar-count {
    display: none;
  }

  .person-main {
    flex-wrap: wrap;
  }
}
</style>
