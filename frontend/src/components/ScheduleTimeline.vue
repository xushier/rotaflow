<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type { ScheduleItem } from '@/api/admin'

const props = defineProps<{ items: ScheduleItem[]; loading?: boolean }>()
const emit = defineEmits<{ (e: 'select', item: ScheduleItem): void }>()

const host = ref<HTMLDivElement | null>(null)
const canvas = ref<HTMLCanvasElement | null>(null)
const hovered = ref<ScheduleItem | null>(null)

const DAY_WIDTH = 42
const AXIS_H = 68
const LABEL_W = 74
const PAD_X = 16
const FOOT_H = 18

interface Lane {
  key: string
  label: string
  duty: 'duty' | 'clean'
  officeId: number | null
}

let ctx: CanvasRenderingContext2D | null = null
let raf = 0
let width = 0
let height = 0
let dpr = 1
let scrollX = 0
let maxScroll = 0
let startTs = 0
let dragging = false
let dragFrom = 0
let dragBase = 0
let hits: { x: number; y: number; item: ScheduleItem }[] = []

const palette = {
  text: '#0f172a',
  muted: '#64748b',
  faint: '#94a3b8',
  line: '#e5e7eb',
  grid: 'rgba(148, 163, 184, 0.22)',
  today: '#2563eb',
  pending: '#f59e0b',
  confirmed: '#10b981',
  idle: '#cbd5e1',
  danger: '#ef4444',
  tipBg: 'rgba(15, 23, 42, 0.92)',
  tipText: '#f8fafc',
  past: 'rgba(100, 116, 139, 0.06)',
  rest: 'rgba(100, 116, 139, 0.05)',
}

function readPalette() {
  const style = getComputedStyle(document.documentElement)
  const pick = (name: string, fallback: string) => style.getPropertyValue(name).trim() || fallback
  const dark = document.documentElement.classList.contains('dark')
  palette.text = pick('--text', dark ? '#eef2f9' : '#0f172a')
  palette.muted = pick('--text-muted', dark ? '#b9c2d0' : '#4b5563')
  palette.faint = pick('--text-faint', dark ? '#8b95a7' : '#64748b')
  palette.line = pick('--line', dark ? '#262d3a' : '#e5e7eb')
  palette.today = pick('--brand', '#2563eb')
  palette.grid = dark ? 'rgba(148, 163, 184, 0.16)' : 'rgba(148, 163, 184, 0.24)'
  palette.idle = dark ? '#3b4557' : '#cbd5e1'
  palette.tipBg = dark ? 'rgba(8, 12, 18, 0.94)' : 'rgba(15, 23, 42, 0.92)'
}

const lanes = computed<Lane[]>(() => {
  const list: Lane[] = []
  if (props.items.some((item) => item.duty_type === 'duty')) {
    list.push({ key: 'duty', label: '值班', duty: 'duty', officeId: null })
  }
  const offices = new Map<number, string>()
  for (const item of props.items) {
    if (item.duty_type === 'clean' && item.office_id) {
      offices.set(item.office_id, item.office_name || '值日')
    }
  }
  for (const [id, name] of offices) {
    list.push({ key: `clean-${id}`, label: name, duty: 'clean', officeId: id })
  }
  return list
})

function isoOf(value: Date): string {
  const month = String(value.getMonth() + 1).padStart(2, '0')
  const day = String(value.getDate()).padStart(2, '0')
  return `${value.getFullYear()}-${month}-${day}`
}

const days = computed(() => {
  if (!props.items.length) return []
  const sorted = [...props.items].sort((a, b) => a.day.localeCompare(b.day))
  const [fy, fm, fd] = sorted[0].day.split('-').map(Number)
  const [ly, lm, ld] = sorted[sorted.length - 1].day.split('-').map(Number)
  const cursor = new Date(fy, fm - 1, fd)
  const last = new Date(ly, lm - 1, ld)
  const result: string[] = []
  while (cursor <= last && result.length < 400) {
    result.push(isoOf(cursor))
    cursor.setDate(cursor.getDate() + 1)
  }
  return result
})

const dayTypeMap = computed(() => {
  const map = new Map<string, string>()
  for (const item of props.items) map.set(item.day, item.day_type)
  return map
})

const laneIndex = computed(() => {
  const map = new Map<string, number>()
  lanes.value.forEach((lane, index) => map.set(lane.key, index))
  return map
})

function laneKeyOf(item: ScheduleItem): string {
  return item.duty_type === 'duty' ? 'duty' : `clean-${item.office_id}`
}

const cellMap = computed(() => {
  const map = new Map<string, ScheduleItem>()
  for (const item of props.items) {
    map.set(`${item.day}|${laneKeyOf(item)}`, item)
  }
  return map
})

const todayIso = (() => {
  const now = new Date()
  const month = String(now.getMonth() + 1).padStart(2, '0')
  const day = String(now.getDate()).padStart(2, '0')
  return `${now.getFullYear()}-${month}-${day}`
})()

function totalWidth(): number {
  return LABEL_W + PAD_X * 2 + days.value.length * DAY_WIDTH
}

function clampedScroll(value: number): number {
  return Math.max(0, Math.min(maxScroll, value))
}

function nodeColor(item: ScheduleItem): string {
  const assignment = item.assignment
  if (!assignment) {
    return item.slot_status === 'unfilled' ? palette.danger : palette.idle
  }
  if (assignment.status === 'confirmed' || assignment.status === 'auto_accepted') {
    return palette.confirmed
  }
  if (assignment.status === 'pending') return palette.pending
  return palette.idle
}

function alpha(hex: string, value: number): string {
  const clean = hex.replace('#', '')
  if (clean.length !== 6) return hex
  const r = parseInt(clean.slice(0, 2), 16)
  const g = parseInt(clean.slice(2, 4), 16)
  const b = parseInt(clean.slice(4, 6), 16)
  return `rgba(${r}, ${g}, ${b}, ${value})`
}

function roundRect(
  c: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  r: number,
) {
  c.beginPath()
  c.moveTo(x + r, y)
  c.arcTo(x + w, y, x + w, y + h, r)
  c.arcTo(x + w, y + h, x, y + h, r)
  c.arcTo(x, y + h, x, y, r)
  c.arcTo(x, y, x + w, y, r)
  c.closePath()
}

function draw(ts: number) {
  const c = ctx
  if (!c) return
  c.setTransform(dpr, 0, 0, dpr, 0, 0)
  c.clearRect(0, 0, width, height)

  const list = days.value
  const laneList = lanes.value
  if (!list.length || !laneList.length) return

  const rowsTop = AXIS_H
  const rowH = Math.max(42, Math.min(78, (height - rowsTop - FOOT_H - 8) / laneList.length))
  const xFor = (index: number) => LABEL_W + PAD_X + index * DAY_WIDTH - scrollX
  const centerX = (index: number) => xFor(index) + DAY_WIDTH / 2
  const elapsed = ts - startTs
  const enter = Math.min(1, elapsed / 520)
  const pulse = (ts % 2200) / 2200
  const flow = (ts / 26) % 16

  c.textBaseline = 'middle'
  c.font = '600 11px "PingFang SC", "Microsoft YaHei", system-ui, sans-serif'

  // 顶部日期轴
  let lastMonth = ''
  for (let i = 0; i < list.length; i += 1) {
    const x = centerX(i)
    if (x < LABEL_W - 10 || x > width + 30) continue
    const day = list[i]
    const [year, month, dateNum] = day.split('-')
    const monthKey = `${year}-${month}`
    if (monthKey !== lastMonth) {
      lastMonth = monthKey
      c.fillStyle = palette.muted
      c.font = '600 11px "PingFang SC", "Microsoft YaHei", system-ui, sans-serif'
      c.textAlign = 'left'
      c.fillText(`${Number(month)} 月`, Math.max(LABEL_W + 4, x - 12), 13)
    }
    const weekday = '日一二三四五六'[new Date(`${day}T00:00:00`).getDay()]
    c.textAlign = 'center'
    c.fillStyle = day === todayIso ? palette.today : palette.text
    c.font = '600 13px "PingFang SC", "Microsoft YaHei", system-ui, sans-serif'
    c.fillText(String(Number(dateNum)), x, 30)
    c.fillStyle = palette.faint
    c.font = '10px "PingFang SC", "Microsoft YaHei", system-ui, sans-serif'
    c.fillText(weekday, x, 44)
  }

  // 过去区域底色 + 今日标线
  const todayIndex = list.indexOf(todayIso)
  if (todayIndex > 0) {
    const edge = xFor(todayIndex)
    if (edge > LABEL_W) {
      c.fillStyle = palette.past
      c.fillRect(LABEL_W, rowsTop - 4, Math.max(0, edge - LABEL_W), height - rowsTop + 4)
    }
  }
  if (todayIndex >= 0) {
    const x = centerX(todayIndex)
    if (x > LABEL_W - 2 && x < width + 2) {
      const gradient = c.createLinearGradient(0, rowsTop - 6, 0, height - FOOT_H)
      gradient.addColorStop(0, alpha(palette.today, 0.9))
      gradient.addColorStop(1, alpha(palette.today, 0.15))
      c.strokeStyle = gradient
      c.lineWidth = 1.4
      c.setLineDash([4, 4])
      c.beginPath()
      c.moveTo(x, rowsTop - 6)
      c.lineTo(x, height - FOOT_H)
      c.stroke()
      c.setLineDash([])
      c.fillStyle = palette.today
      c.font = '600 10px "PingFang SC", "Microsoft YaHei", system-ui, sans-serif'
      c.textAlign = 'center'
      c.fillText('今天', x, rowsTop - 10)
    }
  }

  // 每日竖线 + 休息日底纹
  c.save()
  c.beginPath()
  c.rect(LABEL_W, 0, Math.max(0, width - LABEL_W), height)
  c.clip()
  for (let i = 0; i < list.length; i += 1) {
    const x = xFor(i)
    if (x > width || x + DAY_WIDTH < LABEL_W) continue
    const dayType = dayTypeMap.value.get(list[i])
    const weekday = new Date(`${list[i]}T00:00:00`).getDay()
    const isRest = dayType ? dayType !== 'work' : weekday === 0 || weekday === 6
    if (isRest) {
      c.fillStyle = palette.rest
      c.fillRect(x, rowsTop - 4, DAY_WIDTH, height - rowsTop + 4)
    }
    c.strokeStyle = palette.grid
    c.lineWidth = 1
    c.beginPath()
    c.moveTo(x, rowsTop - 4)
    c.lineTo(x, height - FOOT_H)
    c.stroke()
  }
  c.restore()

  hits = []

  // 泳道
  for (let laneIdx = 0; laneIdx < laneList.length; laneIdx += 1) {
    const lane = laneList[laneIdx]
    const rowY = rowsTop + laneIdx * rowH + rowH / 2

    c.strokeStyle = palette.line
    c.globalAlpha = 0.9
    c.beginPath()
    c.moveTo(LABEL_W, rowsTop + (laneIdx + 1) * rowH)
    c.lineTo(width, rowsTop + (laneIdx + 1) * rowH)
    c.stroke()
    c.globalAlpha = 1

    // 固定泳道名称：值班一行，值日两行（值日 + 办公室）
    c.textAlign = 'left'
    if (lane.duty === 'duty') {
      c.fillStyle = palette.muted
      c.font = '600 11px "PingFang SC", "Microsoft YaHei", system-ui, sans-serif'
      c.fillText('值班', 10, rowY)
    } else {
      c.fillStyle = palette.muted
      c.font = '600 11px "PingFang SC", "Microsoft YaHei", system-ui, sans-serif'
      c.fillText('值日', 10, rowY - 8)
      c.fillStyle = palette.faint
      c.font = '10px "PingFang SC", "Microsoft YaHei", system-ui, sans-serif'
      const officeLabel = lane.label.length > 5 ? `${lane.label.slice(0, 5)}…` : lane.label
      c.fillText(officeLabel, 10, rowY + 7)
    }

    // 流动的轨道线
    c.save()
    c.beginPath()
    c.rect(LABEL_W, rowsTop + laneIdx * rowH, Math.max(0, width - LABEL_W), rowH)
    c.clip()
    const trackColor = lane.duty === 'duty' ? palette.pending : palette.confirmed
    c.strokeStyle = alpha(trackColor, 0.28)
    c.lineWidth = 2
    c.setLineDash([1, 15])
    c.lineDashOffset = -flow
    c.beginPath()
    c.moveTo(LABEL_W, rowY)
    c.lineTo(width, rowY)
    c.stroke()
    c.setLineDash([])
    c.restore()

    for (let i = 0; i < list.length; i += 1) {
      const item = cellMap.value.get(`${list[i]}|${lane.key}`)
      const x = centerX(i)
      if (x < LABEL_W - 14 || x > width + 14) continue
      if (!item) {
        c.fillStyle = palette.idle
        c.globalAlpha = 0.55
        c.beginPath()
        c.arc(x, rowY, 1.6, 0, Math.PI * 2)
        c.fill()
        c.globalAlpha = 1
        continue
      }

      const color = nodeColor(item)
      const assignment = item.assignment
      const isHover = hovered.value?.slot_id === item.slot_id
      const radius = (isHover ? 6.6 : 5.2) * (0.4 + 0.6 * enter)

      if (!assignment) {
        c.strokeStyle = color
        c.lineWidth = 1.6
        c.beginPath()
        c.arc(x, rowY, radius, 0, Math.PI * 2)
        c.stroke()
      } else {
        if (assignment.status === 'pending') {
          const ringRadius = radius + 3 + pulse * 7
          c.strokeStyle = alpha(color, 0.5 * (1 - pulse))
          c.lineWidth = 1.4
          c.beginPath()
          c.arc(x, rowY, ringRadius, 0, Math.PI * 2)
          c.stroke()
        }
        c.save()
        c.shadowColor = alpha(color, isHover ? 0.85 : 0.55)
        c.shadowBlur = isHover ? 16 : 9
        c.fillStyle = color
        c.beginPath()
        c.arc(x, rowY, radius, 0, Math.PI * 2)
        c.fill()
        c.restore()
        c.fillStyle = 'rgba(255, 255, 255, 0.92)'
        c.beginPath()
        c.arc(x, rowY, Math.max(1.2, radius - 3.4), 0, Math.PI * 2)
        c.fill()
      }

      const name = assignment?.person_name || (item.slot_status === 'unfilled' ? '待补' : '待分配')
      c.fillStyle = assignment ? palette.muted : palette.faint
      c.font = '10.5px "PingFang SC", "Microsoft YaHei", system-ui, sans-serif'
      c.textAlign = 'center'
      c.fillText(name.length > 4 ? `${name.slice(0, 4)}…` : name, x, rowY + rowH / 2 - 9)

      hits.push({ x, y: rowY, item })
    }
  }

  // 底部滚动指示
  if (days.value.length > 0) {
    const trackW = Math.max(0, width - LABEL_W - 12)
    const ratio = Math.min(1, width / Math.max(width, totalWidth() - 40))
    const barW = Math.max(36, trackW * ratio)
    const progress = maxScroll > 0 ? scrollX / maxScroll : 0
    const barX = LABEL_W + 6 + (trackW - barW) * progress
    c.fillStyle = alpha(palette.muted, 0.14)
    roundRect(c, LABEL_W + 6, height - 8, trackW, 3, 1.5)
    c.fill()
    c.fillStyle = alpha(palette.today, 0.55)
    roundRect(c, barX, height - 8, barW, 3, 1.5)
    c.fill()
  }

  // 悬停提示
  const tip = hovered.value
  if (tip) {
    const hit = hits.find((row) => row.item.slot_id === tip.slot_id)
    if (hit) {
      const lines = [
        `${tip.day} ${tip.weekday}`,
        `${tip.duty_type_label}${tip.office_name ? ` · ${tip.office_name}` : ''}`,
        tip.assignment
          ? `${tip.assignment.person_name} · ${tip.assignment.status_label}`
          : tip.slot_status_label,
      ]
      c.font = '11px "PingFang SC", "Microsoft YaHei", system-ui, sans-serif'
      const boxW =
        Math.max(
          ...lines.map((line) => c.measureText(line).width),
        ) + 20
      const boxH = 84
      let boxX = hit.x - boxW / 2
      boxX = Math.max(LABEL_W + 4, Math.min(width - boxW - 4, boxX))
      let boxY = hit.y - boxH - 12
      if (boxY < 4) boxY = hit.y + 14
      c.save()
      c.shadowColor = 'rgba(15, 23, 42, 0.28)'
      c.shadowBlur = 18
      c.fillStyle = palette.tipBg
      roundRect(c, boxX, boxY, boxW, boxH, 8)
      c.fill()
      c.restore()
      c.fillStyle = palette.tipText
      c.textAlign = 'left'
      lines.forEach((line, index) => {
        c.font =
          index === 0
            ? '600 11px "PingFang SC", "Microsoft YaHei", system-ui, sans-serif'
            : '11px "PingFang SC", "Microsoft YaHei", system-ui, sans-serif'
        c.globalAlpha = index === 0 ? 1 : 0.82
        c.fillText(line, boxX + 10, boxY + 18 + index * 18)
      })
      c.globalAlpha = 1
      c.fillStyle = alpha(palette.tipText, 0.55)
      c.font = '9.5px "PingFang SC", "Microsoft YaHei", system-ui, sans-serif'
      c.fillText('点击可调整人员', boxX + 10, boxY + boxH - 12)
    }
  }
}

function frame(ts: number) {
  if (!startTs) startTs = ts
  draw(ts)
  raf = requestAnimationFrame(frame)
}

function resize() {
  const el = host.value
  const element = canvas.value
  if (!el || !element) return
  dpr = window.devicePixelRatio || 1
  width = el.clientWidth
  height = el.clientHeight
  element.width = Math.floor(width * dpr)
  element.height = Math.floor(height * dpr)
  element.style.width = `${width}px`
  element.style.height = `${height}px`
  ctx = element.getContext('2d')
  maxScroll = Math.max(0, totalWidth() - width)
  scrollX = clampedScroll(scrollX)
  readPalette()
  draw(performance.now())
}

function hitAt(event: PointerEvent): ScheduleItem | null {
  const rect = canvas.value?.getBoundingClientRect()
  if (!rect) return null
  const x = event.clientX - rect.left
  const y = event.clientY - rect.top
  let found: ScheduleItem | null = null
  let best = 16
  for (const hit of hits) {
    const distance = Math.hypot(hit.x - x, hit.y - y)
    if (distance < best) {
      best = distance
      found = hit.item
    }
  }
  return found
}

function onWheel(event: WheelEvent) {
  if (maxScroll <= 0) return
  const delta = Math.abs(event.deltaX) > Math.abs(event.deltaY) ? event.deltaX : event.deltaY
  if (!delta) return
  event.preventDefault()
  scrollX = clampedScroll(scrollX + delta)
}

function onPointerDown(event: PointerEvent) {
  dragging = true
  dragFrom = event.clientX
  dragBase = scrollX
  canvas.value?.setPointerCapture(event.pointerId)
}

function onPointerMove(event: PointerEvent) {
  if (dragging) {
    scrollX = clampedScroll(dragBase - (event.clientX - dragFrom))
    const el = canvas.value
    if (el) el.style.cursor = 'grabbing'
    return
  }
  hovered.value = hitAt(event)
  const el = canvas.value
  if (el) el.style.cursor = hovered.value ? 'pointer' : 'grab'
}

function onPointerUp(event: PointerEvent) {
  if (!dragging) return
  dragging = false
  const moved = Math.abs(event.clientX - dragFrom)
  canvas.value?.releasePointerCapture(event.pointerId)
  const el = canvas.value
  if (el) el.style.cursor = 'grab'
  if (moved > 6) return
  const item = hitAt(event)
  if (item) emit('select', item)
}

function onPointerLeave() {
  dragging = false
  hovered.value = null
}

let observer: ResizeObserver | null = null
let themeObserver: MutationObserver | null = null

onMounted(() => {
  resize()
  startTs = 0
  raf = requestAnimationFrame(frame)
  if (host.value) {
    observer = new ResizeObserver(() => resize())
    observer.observe(host.value)
  }
  themeObserver = new MutationObserver(() => {
    readPalette()
    draw(performance.now())
  })
  themeObserver.observe(document.documentElement, {
    attributes: true,
    attributeFilter: ['class'],
  })
})

onBeforeUnmount(() => {
  cancelAnimationFrame(raf)
  observer?.disconnect()
  themeObserver?.disconnect()
})

watch(
  () => props.items,
  () => {
    startTs = 0
    hovered.value = null
    maxScroll = Math.max(0, totalWidth() - width)
    scrollX = 0
  },
)
</script>

<template>
  <div class="timeline">
    <div ref="host" v-loading="loading" class="timeline-canvas">
      <div v-if="!loading && items.length === 0" class="timeline-empty">
        该时间范围内暂无班次
      </div>
      <canvas
        ref="canvas"
        @wheel="onWheel"
        @pointerdown="onPointerDown"
        @pointermove="onPointerMove"
        @pointerup="onPointerUp"
        @pointerleave="onPointerLeave"
      />
    </div>
    <div class="timeline-legend">
      <span class="legend-item"><i class="dot pending" />待确认</span>
      <span class="legend-item"><i class="dot confirmed" />已确认</span>
      <span class="legend-item"><i class="ring" />待补 / 待分配</span>
      <span class="timeline-hint">滚轮横向滚动 · 拖动平移 · 点击节点调整</span>
    </div>
  </div>
</template>

<style scoped>
.timeline {
  padding: 4px 0 0;
}

.timeline-canvas {
  position: relative;
  height: 320px;
  border-radius: 10px;
  background: linear-gradient(180deg, var(--soft-bg) 0%, transparent 70%);
  overflow: hidden;
}

.timeline-canvas canvas {
  display: block;
  touch-action: none;
}

.timeline-empty {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 13px;
  color: var(--text-faint);
  pointer-events: none;
}

.timeline-legend {
  display: flex;
  align-items: center;
  gap: 16px;
  flex-wrap: wrap;
  padding: 10px 4px 2px;
  font-size: 12px;
  color: var(--text-muted);
}

.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  display: inline-block;
}

.dot.pending {
  background: #f59e0b;
  box-shadow: 0 0 8px rgba(245, 158, 11, 0.6);
}

.dot.confirmed {
  background: #10b981;
  box-shadow: 0 0 8px rgba(16, 185, 129, 0.55);
}

.ring {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  border: 1.6px solid var(--text-faint);
  display: inline-block;
}

.timeline-hint {
  margin-left: auto;
  color: var(--text-faint);
  font-size: 11.5px;
}

@media (max-width: 767px) {
  .timeline-canvas {
    height: 260px;
  }

  .timeline-hint {
    margin-left: 0;
    width: 100%;
  }
}
</style>
