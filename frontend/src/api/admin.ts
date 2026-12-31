import { http } from './http'

export interface SessionUser {
  id: number
  username: string
  display_name: string
  role: 'admin' | 'editor' | 'viewer' | string
}

export interface SessionState {
  authenticated: boolean
  user: SessionUser | null
  base_url?: string
}

export interface Department {
  id: number
  name: string
  people_count: number
  office_count: number
  people_total: number
  office_total: number
  upcoming: number
  unfilled: number
}

export interface Office {
  id: number
  name: string
}

export interface AssignmentInfo {
  id: number
  person_id: number
  person_name: string
  status: string
  status_label: string
  source: string
  source_label: string
  deadline: string
  link_opened: boolean
}

export interface ScheduleItem {
  slot_id: number
  day: string
  weekday: string
  day_type: string
  day_type_label: string
  duty_type: string
  duty_type_label: string
  office_id: number | null
  office_name: string
  slot_status: string
  slot_status_label: string
  assignment: AssignmentInfo | null
}

export interface ScheduleSummary {
  upcoming: number
  pending: number
  unfilled: number
  iou: number
}

export interface ScheduleResponse {
  department: { id: number; name: string }
  range: { start: string; end: string }
  offices: Office[]
  summary: ScheduleSummary
  items: ScheduleItem[]
  total: number
  page: number
  page_size: number
}

export interface ScheduleQuery {
  start: string
  end: string
  duty_type?: '' | 'duty' | 'clean'
  office_id?: number | ''
  status?: string
  page?: number
  page_size?: number
}

export interface Candidate {
  id: number
  name: string
  office_id: number | null
  office_name: string
}

export interface GenerateResult {
  ok: boolean
  created: number
  restored: number
  assigned: number
  unfilled: number
  cancelled: number
}

export function fetchSession() {
  return http.get<SessionState>('/api/admin/session').then((res) => res.data)
}

export function login(username: string, password: string) {
  return http
    .post<{ ok: boolean }>('/api/admin/login', { username, password })
    .then((res) => res.data)
}

export function logout() {
  return http.post<{ ok: boolean }>('/api/admin/logout').then((res) => res.data)
}

export function fetchDepartments() {
  return http
    .get<{ items: Department[] }>('/api/admin/departments')
    .then((res) => res.data.items)
}

export function createDepartment(name: string) {
  return http
    .post<{ ok: boolean; id: number; name: string }>('/api/admin/departments', { name })
    .then((res) => res.data)
}

export function deleteDepartment(deptId: number, purge = false) {
  return http
    .delete<{ ok: boolean; purged?: Record<string, number> }>(
      `/api/admin/departments/${deptId}`,
      purge ? { params: { purge: true } } : undefined,
    )
    .then((res) => res.data)
}

/* ---------- 值班统计 ---------- */
export interface StatsYearBucket {
  year: number
  duty: number
  clean: number
  total: number
  past_duty: number
  past_clean: number
  past_total: number
}

export interface StatsPerson {
  person_id: number
  name: string
  active: boolean
  office_name: string
  duty: number
  clean: number
  total: number
  years: Record<string, { duty: number; clean: number; total: number }>
  last_day: string
}

export interface StatsResponse {
  department: { id: number; name: string }
  today: string
  summary: {
    duty: number
    clean: number
    total: number
    past_duty: number
    past_clean: number
    past_total: number
    people: number
  }
  years: number[]
  by_year: StatsYearBucket[]
  items: StatsPerson[]
}

export function fetchStats(deptId: number) {
  return http
    .get<StatsResponse>(`/api/admin/departments/${deptId}/stats`)
    .then((res) => res.data)
}

/* ---------- 测试中心 ---------- */
export interface TestClockState {
  active: boolean
  simulated_now: string | null
  real_now: string
  worker_paused: boolean
}

export interface TestTickStats {
  skipped: boolean
  at: string
  planned: number
  sent: number
  auto_accepted: number
  reverted: number
  error?: string
  reason?: string
}

export interface TestTickResponse {
  ok: boolean
  stats: TestTickStats
  state: TestClockState
  pending_notices: number
  next_notice_at: string | null
}

export function fetchTestState() {
  return http.get<TestClockState>('/api/admin/test/state').then((res) => res.data)
}

export function setTestClock(now: string | null) {
  return http
    .put<TestClockState>('/api/admin/test/clock', { now })
    .then((res) => res.data)
}

export function runTestTick() {
  return http.post<TestTickResponse>('/api/admin/test/tick').then((res) => res.data)
}

export function fetchSchedule(deptId: number, query: ScheduleQuery) {
  // 后端对空字符串的 office_id 会校验失败，未选择的筛选项直接不传
  const params: Record<string, string | number> = {
    start: query.start,
    end: query.end,
    page: query.page ?? 1,
    page_size: query.page_size ?? 20,
  }
  if (query.duty_type) params.duty_type = query.duty_type
  if (query.office_id) params.office_id = query.office_id
  if (query.status) params.status = query.status

  return http
    .get<ScheduleResponse>(`/api/admin/departments/${deptId}/schedule`, { params })
    .then((res) => res.data)
}

export function generateSchedule(deptId: number, start?: string, end?: string) {
  return http
    .post<GenerateResult>(`/api/admin/departments/${deptId}/generate`, { start, end })
    .then((res) => res.data)
}

export function fetchCandidates(slotId: number) {
  return http
    .get<{ items: Candidate[] }>(`/api/admin/slots/${slotId}/candidates`)
    .then((res) => res.data.items)
}

export function assignSlot(slotId: number, personId: number) {
  return http
    .post<{ ok: boolean }>(`/api/admin/slots/${slotId}/assign`, { person_id: personId })
    .then((res) => res.data)
}

export function cancelSlot(slotId: number) {
  return http.post<{ ok: boolean }>(`/api/admin/slots/${slotId}/cancel`).then((res) => res.data)
}

export function deleteSlots(deptId: number, slotIds: number[]) {
  return http
    .post<{ ok: boolean; removed: number }>(
      `/api/admin/departments/${deptId}/slots/delete`,
      { slot_ids: slotIds },
    )
    .then((res) => res.data)
}

export function replanSchedule(deptId: number, start: string, end: string) {
  return http
    .post<{
      ok: boolean
      cleared: number
      created: number
      assigned: number
      unfilled: number
    }>(`/api/admin/departments/${deptId}/replan`, { start, end })
    .then((res) => res.data)
}

export function resetSchedule(
  deptId: number,
  includeUnavailable: boolean,
  regenerate = true,
) {
  return http
    .post<{
      ok: boolean
      slots: number
      assignments: number
      notices: number
      events: number
      ious: number
      credits: number
      unavailable: number
      generated: SyncStats | null
    }>(`/api/admin/departments/${deptId}/reset`, {
      include_unavailable: includeUnavailable,
      regenerate,
    })
    .then((res) => res.data)
}

/* ---------- 人员管理 ---------- */
export interface PeopleOffice {
  id: number
  name: string
  active: boolean
  people_count: number
}

export interface PersonRow {
  id: number
  name: string
  phone: string
  wecom_userid: string
  office_id: number | null
  office_name: string
  sort_order: number
  active: boolean
  upcoming: number
  unavailable_count: number
  credit_count: number
}

export interface UnavailableRow {
  id: number
  person_id: number
  person_name: string
  office_name: string
  start_day: string
  end_day: string
  kind: string
  kind_label: string
  note: string
}

export interface CreditRow {
  id: number
  person_id: number
  person_name: string
  duty_type: string
  duty_type_label: string
  office_name: string
  remaining: number
  expires_at: string
  reason: string
}

export interface PeopleResponse {
  department: { id: number; name: string }
  offices: PeopleOffice[]
  items: PersonRow[]
  unavailable: UnavailableRow[]
  credits: CreditRow[]
  summary: {
    total: number
    active: number
    inactive: number
    office_count: number
    on_leave: number
  }
}

export interface PersonPayload {
  name: string
  phone: string
  wecom_userid: string
  office_id: number
}

export interface PersonPatchPayload {
  name?: string
  phone?: string
  wecom_userid?: string
  office_id?: number
  active?: boolean
}

export interface UnavailablePayload {
  person_ids?: number[]
  office_ids?: number[]
  start: string
  end: string
  kind: string
  note: string
  reassign: boolean
}

export function fetchPeople(deptId: number) {
  return http
    .get<PeopleResponse>(`/api/admin/departments/${deptId}/people`)
    .then((res) => res.data)
}

export function createPerson(deptId: number, payload: PersonPayload) {
  return http
    .post<{ ok: boolean; id: number }>(`/api/admin/departments/${deptId}/people`, payload)
    .then((res) => res.data)
}

export function updatePerson(personId: number, payload: PersonPatchPayload) {
  return http
    .patch<{ ok: boolean }>(`/api/admin/people/${personId}`, payload)
    .then((res) => res.data)
}

export function deletePerson(personId: number) {
  return http
    .delete<{ ok: boolean }>(`/api/admin/people/${personId}`)
    .then((res) => res.data)
}

export function reorderPeople(deptId: number, ids: number[]) {
  return http
    .post<{ ok: boolean; future_pending: number }>(
      `/api/admin/departments/${deptId}/people/reorder`,
      { ids },
    )
    .then((res) => res.data)
}

export function createOffice(deptId: number, name: string) {
  return http
    .post<{ ok: boolean; id: number }>(`/api/admin/departments/${deptId}/offices`, { name })
    .then((res) => res.data)
}

export function deleteOffice(officeId: number) {
  return http
    .delete<{ ok: boolean }>(`/api/admin/offices/${officeId}`)
    .then((res) => res.data)
}

export function importPeople(deptId: number, file: File) {
  const form = new FormData()
  form.append('file', file)
  return http
    .post<{ ok: boolean; created: number; skipped: number }>(
      `/api/admin/departments/${deptId}/people/import`,
      form,
    )
    .then((res) => res.data)
}

export function createUnavailable(deptId: number, payload: UnavailablePayload) {
  return http
    .post<{
      ok: boolean
      people: number
      reassigned: number
      unfilled: number
      credits: number
    }>(`/api/admin/departments/${deptId}/unavailable`, payload)
    .then((res) => res.data)
}

export interface CalendarAssignee {
  duty_type: 'duty' | 'clean'
  duty_type_label: string
  office_name: string
  person_name: string
  status: string
}

/* ---------- 日历设置 ---------- */
export interface SyncStats {
  created: number
  restored: number
  assigned: number
  unfilled: number
  cancelled: number
}

export interface CalendarDayInfo {
  day: string
  weekday: string
  day_type: string
  day_type_label: string
  base_type: string
  base_type_label: string
  source: string
  source_kind: 'system' | 'csv' | 'builtin' | 'manual'
  note: string
  overridden: boolean
  lunar: string
  festival: string
  holiday_name: string
  is_work: boolean
  is_clean: boolean
  is_duty: boolean
  holiday_duty: boolean
  is_past: boolean
  assignees: CalendarAssignee[]
}

export interface CalendarResponse {
  department: { id: number; name: string }
  range: { start: string; end: string }
  items: CalendarDayInfo[]
  summary: {
    work: number
    rest: number
    holiday: number
    custom: number
    holiday_duty: number
  }
}

export function fetchCalendar(deptId: number, start: string, end: string) {
  return http
    .get<CalendarResponse>(`/api/admin/departments/${deptId}/calendar`, {
      params: { start, end },
    })
    .then((res) => res.data)
}

export function setCalendarDay(deptId: number, day: string, dayType: string) {
  return http
    .put<{ ok: boolean } & SyncStats>(
      `/api/admin/departments/${deptId}/calendar/day`,
      { day, day_type: dayType },
    )
    .then((res) => res.data)
}

export function setCalendarRange(
  deptId: number,
  start: string,
  end: string,
  dayType: string,
) {
  return http
    .put<{ ok: boolean; days: number } & SyncStats>(
      `/api/admin/departments/${deptId}/calendar/range`,
      { start, end, day_type: dayType },
    )
    .then((res) => res.data)
}

export function resetCalendarDay(deptId: number, day: string) {
  return http
    .delete<{ ok: boolean } & SyncStats>(
      `/api/admin/departments/${deptId}/calendar/day`,
      { params: { day } },
    )
    .then((res) => res.data)
}

export function toggleHolidayDuty(deptId: number, day: string) {
  return http
    .put<{ ok: boolean; enabled: boolean } & SyncStats>(
      `/api/admin/departments/${deptId}/calendar/holiday-duty`,
      { day },
    )
    .then((res) => res.data)
}

export function setHolidayDutyRange(
  deptId: number,
  payload: { start: string; end: string; enabled: boolean },
) {
  return http
    .put<{ ok: boolean; days: number; enabled: boolean } & SyncStats>(
      `/api/admin/departments/${deptId}/calendar/holiday-duty-range`,
      payload,
    )
    .then((res) => res.data)
}

export function importCalendar(deptId: number, file: File) {
  const form = new FormData()
  form.append('file', file)
  return http
    .post<{ ok: boolean; imported: number; skipped: number } & SyncStats>(
      `/api/admin/departments/${deptId}/calendar/import`,
      form,
    )
    .then((res) => res.data)
}

/* ---------- 排班规则 ---------- */
export type CleanMode = 'first_workday' | 'every_workday' | 'weekday'

export interface ScheduleRule {
  duty_enabled: boolean
  duty_weekdays: number[]
  duty_rest_only: boolean
  holiday_duty: boolean
  clean_enabled: boolean
  clean_mode: CleanMode
  clean_weekdays: number[]
}

export interface ScheduleRuleResponse extends ScheduleRule {
  clean_mode_labels: Record<string, string>
}

export function fetchScheduleRule(deptId: number) {
  return http
    .get<ScheduleRuleResponse>(`/api/admin/departments/${deptId}/schedule-rule`)
    .then((res) => res.data)
}

export function updateScheduleRule(deptId: number, payload: ScheduleRule) {
  return http
    .put<
      ScheduleRule & {
        ok: boolean
      } & SyncStats
    >(`/api/admin/departments/${deptId}/schedule-rule`, payload)
    .then((res) => res.data)
}

/* ---------- 通知设置 ---------- */
export interface NotifyPolicy {
  id: number
  duty_type: string
  duty_type_label: string
  stage: string
  stage_label: string
  channel: string
  channel_label: string
  enabled: boolean
  send_time: string
  lead_days: number
}

export interface NotifyRecent {
  id: number
  send_at: string
  sent_at: string
  channel: string
  channel_label: string
  stage: string
  stage_label: string
  status: string
  status_label: string
  person_name: string
  day: string
  duty_type_label: string
  error: string
}

export interface NotifyTemplate {
  key: 'reminder' | 'handoff'
  label: string
  content: string
  default: string
  customized: boolean
}

export interface NotifyResponse {
  department: { id: number; name: string; wecom_webhook: string }
  wecom_configured: boolean
  handoff_confirm_minutes: number
  policies: NotifyPolicy[]
  sms_available: boolean
  quota: {
    year: number
    total_limit: number
    used: number
    remaining: number
    provider: string
  }
  notice_stats: Record<string, number>
  recent: NotifyRecent[]
  templates: NotifyTemplate[]
  template_variables: string[]
}

export interface NotifySettingsPayload {
  wecom_webhook: string
  policies: { id: number; enabled: boolean; send_time: string; lead_days: number }[]
  templates: Record<string, string>
}

export function fetchNotifySettings(deptId: number) {
  return http
    .get<NotifyResponse>(`/api/admin/departments/${deptId}/notify`)
    .then((res) => res.data)
}

export function saveNotifySettings(deptId: number, payload: NotifySettingsPayload) {
  return http
    .put<{ ok: boolean; refreshed: number }>(
      `/api/admin/departments/${deptId}/notify`,
      payload,
    )
    .then((res) => res.data)
}

export function testWebhook(deptId: number) {
  return http
    .post<{ ok: boolean; error: string }>(
      `/api/admin/departments/${deptId}/notify/test-webhook`,
    )
    .then((res) => res.data)
}

export function testSms(deptId: number, phone: string) {
  return http
    .post<{ ok: boolean; error: string }>(
      `/api/admin/departments/${deptId}/notify/test-sms`,
      { phone },
    )
    .then((res) => res.data)
}

/* ---------- 短信通道配置 ---------- */
export interface SmsSettings {
  provider: string
  backup_provider: string
  aliyun: {
    access_key_id: string
    sign_name: string
    template_code: string
    has_secret: boolean
  }
  tencent: {
    secret_id: string
    sms_app_id: string
    sign_name: string
    template_id: string
    region: string
    has_secret: boolean
  }
}

export interface SmsSettingsPayload {
  provider: string
  backup_provider: string
  aliyun_access_key_id: string
  aliyun_access_key_secret: string
  aliyun_sign_name: string
  aliyun_template_code: string
  tencent_secret_id: string
  tencent_secret_key: string
  tencent_sms_app_id: string
  tencent_sign_name: string
  tencent_template_id: string
  tencent_region: string
}

export function fetchSmsSettings() {
  return http.get<SmsSettings>('/api/admin/sms-settings').then((res) => res.data)
}

export function updateSmsSettings(payload: SmsSettingsPayload) {
  return http.put<{ ok: boolean }>('/api/admin/sms-settings', payload).then((res) => res.data)
}

/* ---------- 操作台账 ---------- */
export interface SelectOption {
  value: string
  label: string
}

export interface EventRow {
  id: number
  created_at: string
  event_type: string
  event_label: string
  person_name: string
  day: string
  weekday: string
  duty_type_label: string
  office_name: string
  detail: string
}

export interface EventResponse {
  items: EventRow[]
  total: number
  page: number
  page_size: number
  event_types: SelectOption[]
}

export interface NoticeLogRow {
  id: number
  send_at: string
  sent_at: string
  channel: string
  channel_label: string
  stage: string
  stage_label: string
  status: string
  status_label: string
  person_name: string
  day: string
  weekday: string
  duty_type_label: string
  attempts: number
  error: string
}

export interface NoticeLogResponse {
  items: NoticeLogRow[]
  total: number
  page: number
  page_size: number
  statuses: SelectOption[]
  channels: SelectOption[]
}

export interface LogQuery {
  start: string
  end: string
  type: string
  page: number
  page_size: number
}

export function fetchEvents(deptId: number, query: LogQuery) {
  const params: Record<string, string | number> = {
    start: query.start,
    end: query.end,
    page: query.page,
    page_size: query.page_size,
  }
  if (query.type) params.event_type = query.type
  return http
    .get<EventResponse>(`/api/admin/departments/${deptId}/events`, { params })
    .then((res) => res.data)
}

export function fetchNotices(deptId: number, query: LogQuery) {
  const params: Record<string, string | number> = {
    start: query.start,
    end: query.end,
    page: query.page,
    page_size: query.page_size,
  }
  if (query.type) params.status = query.type
  return http
    .get<NoticeLogResponse>(`/api/admin/departments/${deptId}/notices`, { params })
    .then((res) => res.data)
}

/* ---------- 应用信息 ---------- */
export interface ChangelogEntry {
  version: string
  date: string
  items: string[]
}

export interface AppInfo {
  name: string
  subtitle: string
  version: string
  developer: string
  changelog: ChangelogEntry[]
  roles: SelectOption[]
}

export function fetchAppInfo() {
  return http.get<AppInfo>('/api/app/info').then((res) => res.data)
}

export function updateAppInfo(payload: { name: string; subtitle: string }) {
  return http
    .put<{ ok: boolean; name: string; subtitle: string }>('/api/admin/app-info', payload)
    .then((res) => res.data)
}

/* ---------- 用户与权限 ---------- */
export interface UserRow {
  id: number
  username: string
  display_name: string
  role: string
  role_label: string
  active: boolean
  last_login_at: string
  created_at: string
}

export interface UserListResponse {
  items: UserRow[]
  roles: SelectOption[]
  current_user_id: number
}

export interface UserCreatePayload {
  username: string
  display_name: string
  password: string
  role: string
}

export interface UserPatchPayload {
  display_name?: string
  password?: string
  role?: string
  active?: boolean
}

export function fetchUsers() {
  return http.get<UserListResponse>('/api/admin/users').then((res) => res.data)
}

export function createUser(payload: UserCreatePayload) {
  return http
    .post<{ ok: boolean; id: number }>('/api/admin/users', payload)
    .then((res) => res.data)
}

export function updateUser(userId: number, payload: UserPatchPayload) {
  return http
    .patch<{ ok: boolean }>(`/api/admin/users/${userId}`, payload)
    .then((res) => res.data)
}

export function deleteUser(userId: number) {
  return http.delete<{ ok: boolean }>(`/api/admin/users/${userId}`).then((res) => res.data)
}
