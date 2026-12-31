export type AssignmentStatus =
  | 'pending'
  | 'confirmed'
  | 'auto_accepted'
  | 'transferred'
  | 'cancelled'

export interface SlotInfo {
  day: string
  day_label: string
  weekday: string
  duty_type: string
  duty_type_label: string
  department_name: string
  office_name: string
}

export interface EligiblePerson {
  id: number
  name: string
  office_name: string
}

export interface AssignmentDetail {
  assignment: {
    token: string
    status: AssignmentStatus
    status_label: string
    requires_explicit: boolean
    deadline_label: string
    source: string
    source_label: string
    confirmed_at: string
  }
  slot: SlotInfo
  person: { id: number; name: string }
  parent_person: { name: string } | null
  child: { person_name: string; status_label: string } | null
  eligible: EligiblePerson[]
  is_handoff: boolean
  can_adjust: boolean
  can_report_unavailable: boolean
}

export interface ActionResult {
  ok: boolean
  message: string
  next_token?: string | null
  parent_token?: string | null
}

export type ActionName = 'confirm' | 'decline' | 'designate' | 'swap' | 'reject'

function base(token: string) {
  return `/api/h5/assignments/${encodeURIComponent(token)}`
}

export async function fetchAssignment(
  token: string,
): Promise<AssignmentDetail | null> {
  const res = await fetch(base(token))
  if (res.status === 404) return null
  if (!res.ok) throw new Error(`加载失败（${res.status}）`)
  return (await res.json()) as AssignmentDetail
}

export async function runAction(
  token: string,
  action: ActionName,
  personId?: number,
): Promise<ActionResult> {
  const res = await fetch(`${base(token)}/${action}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(personId ? { person_id: personId } : {}),
  })
  if (!res.ok) {
    const detail = (await res.json().catch(() => null)) as { detail?: string } | null
    return { ok: false, message: detail?.detail || `请求失败（${res.status}）` }
  }
  return (await res.json()) as ActionResult
}

export async function reportUnavailable(
  token: string,
  days: number,
  kind: 'trip' | 'leave',
): Promise<ActionResult> {
  const res = await fetch(`${base(token)}/unavailable`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ days, kind }),
  })
  if (!res.ok) {
    const detail = (await res.json().catch(() => null)) as { detail?: string } | null
    return { ok: false, message: detail?.detail || `登记失败（${res.status}）` }
  }
  return (await res.json()) as ActionResult
}
