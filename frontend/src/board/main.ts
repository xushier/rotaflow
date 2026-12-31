import './style.css'

type ThemeName = 'paper' | 'ticker'

interface Department {
  id: number
  name: string
}

interface BoardItem {
  id: number
  day: string
  day_label: string
  month_day: string
  weekday: string
  days_until: number
  duty_type: 'duty' | 'clean'
  duty_type_label: string
  office_name: string
  scope_label: string
  person_name: string
  phone: string
  status: string
  status_label: string
  source_label: string
  note: string
  lunar: string
  festival: string
}

interface BoardData {
  app_name: string
  today: string
  generated_at: string
  departments: Department[]
  department: Department
  duty: BoardItem[]
  clean: BoardItem[]
}

const WEEK = ['周日', '周一', '周二', '周三', '周四', '周五', '周六']
const AUTO_MS = 9000
const IDLE_MS = 15000
const REFRESH_MS = 60000

let data: BoardData | null = null
let token = ''
let deptId: number | null = null
let theme: ThemeName = 'paper'
let selectedKey = ''
let paused = false
let idleTimer = 0

const el = <K extends keyof HTMLElementTagNameMap>(
  tag: K,
  className = '',
  text = '',
): HTMLElementTagNameMap[K] => {
  const node = document.createElement(tag)
  if (className) node.className = className
  if (text) node.textContent = text
  return node
}

const $ = (id: string) => document.getElementById(id) as HTMLElement

const pad = (value: number) => String(value).padStart(2, '0')

const keyOf = (item: BoardItem) => `${item.duty_type}-${item.id}`

function readStored(key: string): string {
  try {
    return localStorage.getItem(`rotaflow.board.${key}`) || ''
  } catch {
    return ''
  }
}

function writeStored(key: string, value: string) {
  try {
    localStorage.setItem(`rotaflow.board.${key}`, value)
  } catch {
    // 隐私模式下无法写入本地存储，忽略即可
  }
}

function countdownText(days: number) {
  if (days <= 0) return '今天'
  if (days === 1) return '明天'
  return `${days} 天后`
}

function allItems(): BoardItem[] {
  if (!data) return []
  return [...data.duty, ...data.clean].sort((a, b) => {
    const byDay = a.day.localeCompare(b.day)
    if (byDay !== 0) return byDay
    if (a.duty_type !== b.duty_type) return a.duty_type === 'duty' ? -1 : 1
    return a.id - b.id
  })
}

/* ---------------- 主题 ---------------- */

function applyTheme(name: ThemeName) {
  theme = name
  document.documentElement.dataset.theme = name
  writeStored('theme', name)
  const meta = document.getElementById('themeColor') as HTMLMetaElement | null
  if (meta) meta.content = name === 'paper' ? '#f2eee3' : '#0a0c10'
  document.querySelectorAll<HTMLButtonElement>('#themeSeg button').forEach((btn) => {
    btn.classList.toggle('on', btn.dataset.themeValue === name)
  })
  syncUrl()
}

function syncUrl() {
  const url = new URL(location.href)
  if (deptId) url.searchParams.set('dept', String(deptId))
  else url.searchParams.delete('dept')
  url.searchParams.set('theme', theme)
  history.replaceState(null, '', url.toString())
}

/* ---------------- 数据 ---------------- */

async function load(silent = false) {
  if (!token) {
    showNotice(
      '需要访问令牌',
      '展示页需要用访问令牌打开，令牌由管理员在部署环境中配置。',
      `${location.origin}/board?token=你的令牌`,
    )
    return
  }

  const params = new URLSearchParams({ token })
  if (deptId) params.set('dept', String(deptId))

  try {
    const response = await fetch(`/api/board?${params.toString()}`, {
      headers: { Accept: 'application/json' },
      cache: 'no-store',
    })

    if (!response.ok) {
      const payload = await response.json().catch(() => ({}) as { detail?: string })
      if (response.status === 403) {
        showNotice(
          '访问令牌无效',
          '链接里的令牌与服务端配置的 BOARD_TOKEN 不一致。',
          `${location.origin}/board?token=你的令牌`,
        )
        return
      }
      if (response.status === 503) {
        showNotice(
          '展示页未启用',
          '服务端还没有配置 BOARD_TOKEN，配置后重启即可访问。',
          'BOARD_TOKEN=你的令牌',
        )
        return
      }
      showNotice('暂时无法获取排班', payload.detail || `接口返回 ${response.status}`, '')
      return
    }

    const payload: BoardData = await response.json()
    data = payload
    deptId = payload.department.id
    hideNotice()
    renderAll()
  } catch {
    if (!silent) {
      showNotice('连接失败', '请检查网络或服务状态，页面会自动重试。', '')
    }
  }
}

/* ---------------- 渲染 ---------------- */

function renderAll() {
  if (!data) return
  $('brandName').textContent = data.app_name || '值序'
  document.title = `${data.department.name}值班台`
  renderDepts()
  renderHero()
  renderDuty()
  renderClean()
  ensureSelection()
  renderDetail()
}

function renderDepts() {
  if (!data) return
  const box = $('depts')
  box.innerHTML = ''
  data.departments.forEach((dept) => {
    const btn = el('button', 'dept', dept.name)
    btn.type = 'button'
    btn.dataset.dept = String(dept.id)
    btn.classList.toggle('on', dept.id === data!.department.id)
    box.appendChild(btn)
  })
}

function renderHero() {
  const first = data!.duty[0] || data!.clean[0] || null
  const meta = $('heroMeta')
  meta.innerHTML = ''

  if (!first) {
    $('heroEyebrow').textContent = '近期排班'
    $('heroName').textContent = '暂无排班'
    return
  }

  const eyebrow =
    first.duty_type === 'duty'
      ? first.days_until === 0
        ? '今天值班'
        : first.days_until === 1
          ? '明天值班'
          : '下一次值班'
      : '下一次值日'

  $('heroEyebrow').textContent = eyebrow
  $('heroName').textContent = first.person_name || '待定'

  meta.appendChild(el('span', 'hero-date', `${first.day_label} ${first.weekday}`))
  if (first.days_until > 1) meta.appendChild(el('span', 'tag hot', countdownText(first.days_until)))
  if (first.status === 'pending') meta.appendChild(el('span', 'tag warn', '待确认'))
  if (first.duty_type === 'clean') meta.appendChild(el('span', 'tag', first.scope_label))
}

function renderDuty() {
  const box = $('dutyCards')
  box.innerHTML = ''
  const list = data!.duty

  if (!list.length) {
    box.appendChild(el('div', 'empty', '暂无排班'))
    return
  }

  list.forEach((item, index) => {
    const card = el('button', 'card')
    card.type = 'button'
    card.dataset.key = keyOf(item)
    if (index === 0) card.classList.add('lead')

    const top = el('div', 'top')
    top.append(el('span', 'day', item.day_label), el('span', 'tag', item.weekday))

    const body = el('div', 'body')
    body.appendChild(el('div', 'name', item.person_name || '待定'))
    const tags = el('div', 'tags')
    tags.appendChild(el('span', 'tag hot', countdownText(item.days_until)))
    body.appendChild(tags)

    card.append(top, body)
    box.appendChild(card)
  })
}

function renderClean() {
  const box = $('cleanChips')
  box.innerHTML = ''
  const list = data!.clean

  if (!list.length) {
    box.appendChild(el('div', 'empty', '暂无值日'))
    return
  }

  list.forEach((item) => {
    const chip = el('button', 'chip')
    chip.type = 'button'
    chip.dataset.key = keyOf(item)
    const top = el('div', 'chip-top')
    top.append(el('span', 'cd', item.day_label), el('span', 'tag', item.scope_label))
    chip.append(top, el('b', 'cn', item.person_name || '待定'))
    box.appendChild(chip)
  })
}

function ensureSelection() {
  const list = allItems()
  if (!list.length) {
    selectedKey = ''
    return
  }
  if (!list.some((item) => keyOf(item) === selectedKey)) {
    selectedKey = keyOf(list[0])
  }
  paintSelection()
}

function paintSelection() {
  document.querySelectorAll<HTMLElement>('[data-key]').forEach((node) => {
    node.classList.toggle('sel', node.dataset.key === selectedKey)
  })
}

function renderDetail() {
  const item = allItems().find((entry) => keyOf(entry) === selectedKey)
  const stamp = $('dStamp')
  const tags = $('dTags')

  if (!item) {
    $('dDay').textContent = '--.--'
    tags.innerHTML = ''
    $('dAvatar').textContent = '—'
    $('dName').textContent = '—'
    $('dScope').textContent = '—'
    $('dFields').innerHTML = ''
    stamp.textContent = '—'
    stamp.classList.add('grey')
    return
  }

  $('dDay').textContent = item.day_label

  tags.innerHTML = ''
  tags.append(
    el('span', 'tag', item.weekday),
    el('span', 'tag', item.duty_type_label),
  )
  if (item.festival) tags.appendChild(el('span', 'tag hot', item.festival))

  $('dAvatar').textContent = (item.person_name || '?').slice(0, 1)
  $('dName').textContent = item.person_name || '待定'
  $('dScope').textContent = item.office_name
    ? `${data!.department.name} · ${item.office_name}`
    : data!.department.name

  const fields = $('dFields')
  fields.innerHTML = ''
  const rows: Array<[string, string]> = [['联系方式', item.phone || '—']]
  if (item.note) rows.push(['备注', item.note])
  rows.forEach(([label, value]) => {
    const row = el('div')
    row.append(el('dt', '', label), el('dd', '', value))
    fields.appendChild(row)
  })

  stamp.textContent = item.status_label
  stamp.classList.toggle('grey', item.status === 'pending')
}

/* ---------------- 交互 ---------------- */

function select(key: string) {
  selectedKey = key
  paintSelection()
  renderDetail()
}

function autoAdvance() {
  if (paused || document.hidden || document.body.classList.contains('sheet-open')) return
  const list = allItems()
  if (list.length < 2) return
  const index = list.findIndex((item) => keyOf(item) === selectedKey)
  const next = list[(index + 1) % list.length]
  select(keyOf(next))
}

function hold() {
  paused = true
  window.clearTimeout(idleTimer)
  idleTimer = window.setTimeout(() => {
    paused = false
  }, IDLE_MS)
}

function closeSheet() {
  document.body.classList.remove('sheet-open')
}

function bindEvents() {
  document.querySelectorAll<HTMLButtonElement>('#themeSeg button').forEach((btn) => {
    btn.addEventListener('click', () => {
      applyTheme(btn.dataset.themeValue === 'ticker' ? 'ticker' : 'paper')
    })
  })

  $('depts').addEventListener('click', (event) => {
    const target = (event.target as HTMLElement).closest<HTMLElement>('[data-dept]')
    if (!target || !target.dataset.dept) return
    const id = Number(target.dataset.dept)
    if (!id || id === deptId) return
    deptId = id
    writeStored('dept', String(id))
    selectedKey = ''
    load()
    syncUrl()
  })

  const onPick = (event: Event) => {
    const target = (event.target as HTMLElement).closest<HTMLElement>('[data-key]')
    if (!target || !target.dataset.key) return
    select(target.dataset.key)
    if (window.matchMedia('(max-width: 1180px)').matches) {
      document.body.classList.add('sheet-open')
    }
  }

  $('dutyCards').addEventListener('click', onPick)
  $('cleanChips').addEventListener('click', onPick)
  $('sideClose').addEventListener('click', closeSheet)
  $('veil').addEventListener('click', closeSheet)
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') closeSheet()
    hold()
  })
  document.addEventListener('pointerdown', hold)
}

/* ---------------- 时钟与防烧屏 ---------------- */

function tickClock() {
  const current = new Date()
  $('clock').textContent = `${pad(current.getHours())}:${pad(current.getMinutes())}`
  $('dateLine').textContent = `${current.getFullYear()}.${pad(current.getMonth() + 1)}.${pad(
    current.getDate(),
  )} ${WEEK[current.getDay()]}`
}

function drift() {
  const x = Math.round((Math.random() - 0.5) * 10)
  const y = Math.round((Math.random() - 0.5) * 8)
  document.documentElement.style.setProperty('--drift-x', `${x}px`)
  document.documentElement.style.setProperty('--drift-y', `${y}px`)
}

/* ---------------- 提示层 ---------------- */

function showNotice(title: string, text: string, hint = '') {
  $('noticeTitle').textContent = title
  $('noticeText').textContent = text
  const code = $('noticeHint')
  code.textContent = hint
  code.hidden = !hint
  $('notice').hidden = false
}

function hideNotice() {
  $('notice').hidden = true
}

/* ---------------- 启动 ---------------- */

function init() {
  const params = new URLSearchParams(location.search)

  const tokenParam = params.get('token')
  if (tokenParam) {
    token = tokenParam
    writeStored('token', tokenParam)
  } else {
    token = readStored('token')
  }

  const deptParam = params.get('dept')
  const storedDept = readStored('dept')
  deptId =
    deptParam && /^\d+$/.test(deptParam)
      ? Number(deptParam)
      : storedDept && /^\d+$/.test(storedDept)
        ? Number(storedDept)
        : null

  const themeParam = params.get('theme')
  theme =
    themeParam === 'ticker' || themeParam === 'paper'
      ? themeParam
      : readStored('theme') === 'ticker'
        ? 'ticker'
        : 'paper'

  applyTheme(theme)
  bindEvents()
  tickClock()
  window.setInterval(tickClock, 1000)
  drift()
  window.setInterval(drift, 45000)
  load()
  window.setInterval(() => load(true), REFRESH_MS)
  window.setInterval(autoAdvance, AUTO_MS)
}

init()
