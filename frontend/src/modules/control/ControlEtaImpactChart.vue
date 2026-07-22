<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  fetchControlEtaImpact,
  type ControlEtaCommandEvent,
  type ControlEtaImpact,
  type ControlEtaImpactSample,
  type ControlVisualCue,
} from '../../lib/controlApi'

const props = defineProps<{
  runId: string
  busId: string
  busOptions: string[]
  selectedCommandKey?: string
  activeCue?: ControlVisualCue | null
  running?: boolean
}>()

const emit = defineEmits<{
  selectBus: [busId: string]
  selectCommand: [commandKey: string]
}>()

const WIDTH = 760
const HEIGHT = 250
const LEFT = 58
const RIGHT = 18
const TOP = 20
const BOTTOM = 38
const impact = ref<ControlEtaImpact | null>(null)
const loading = ref(false)
const error = ref('')
const rangeMode = ref<'command' | 'full'>('command')
let refreshTimer: number | null = null
let requestId = 0
let requestController: AbortController | null = null

function commandKey(event: ControlEtaCommandEvent) {
  return event.sourceDecisionId || event.commandIds[0] || `${event.triggerSimTimeS}-${event.label}`
}

const selectedEvent = computed(() => {
  const events = impact.value?.commandEvents ?? []
  const requested = props.selectedCommandKey
  if (requested) {
    const matched = events.find((event) => (
      commandKey(event) === requested || event.commandIds.includes(requested)
    ))
    if (matched) return matched
  }
  return [...events].reverse().find((event) => event.executionStatus === 'applied') ?? events[events.length - 1] ?? null
})

const visibleSamples = computed(() => {
  const samples = impact.value?.samples ?? []
  if (!samples.length || rangeMode.value === 'full' || !selectedEvent.value) return samples
  const start = selectedEvent.value.triggerSimTimeS - 60
  const end = selectedEvent.value.triggerSimTimeS + 180
  return samples.filter((sample) => sample.simTimeS >= start && sample.simTimeS <= end)
})

const domains = computed(() => {
  const samples = visibleSamples.value
  const event = selectedEvent.value
  const allSamples = impact.value?.samples ?? []
  let xMin = samples[0]?.simTimeS ?? 0
  let xMax = samples[samples.length - 1]?.simTimeS ?? xMin + 1
  if (rangeMode.value === 'command' && event) {
    xMin = event.triggerSimTimeS - 60
    xMax = event.triggerSimTimeS + 180
  }
  const values = samples.flatMap((sample) => [
    sample.predictedArrivalSimTimeS,
    sample.targetMinArrivalSimTimeS,
    sample.targetMaxArrivalSimTimeS,
    sample.targetArrivalSimTimeS,
  ].filter((value): value is number => typeof value === 'number' && Number.isFinite(value)))
  const actual = impact.value?.actualArrivalSimTimeS
  if (typeof actual === 'number' && Number.isFinite(actual)) values.push(actual)
  if (!values.length && allSamples.length) {
    allSamples.forEach((sample) => {
      if (typeof sample.predictedArrivalSimTimeS === 'number') values.push(sample.predictedArrivalSimTimeS)
    })
  }
  const rawMin = values.length ? Math.min(...values) : 0
  const rawMax = values.length ? Math.max(...values) : 1
  const padding = Math.max(8, (rawMax - rawMin) * 0.14)
  return {
    xMin,
    xMax: xMax <= xMin ? xMin + 1 : xMax,
    yMin: Math.max(0, rawMin - padding),
    yMax: rawMax <= rawMin ? rawMin + 10 : rawMax + padding,
  }
})

const xTicks = computed(() => Array.from({ length: 5 }, (_, index) => (
  domains.value.xMin + (domains.value.xMax - domains.value.xMin) * index / 4
)))
const yTicks = computed(() => Array.from({ length: 5 }, (_, index) => (
  domains.value.yMax - (domains.value.yMax - domains.value.yMin) * index / 4
)))
const targetBandSamples = computed(() => visibleSamples.value.filter((sample) => (
  typeof sample.targetMinArrivalSimTimeS === 'number' && typeof sample.targetMaxArrivalSimTimeS === 'number'
)))
const visibleEvents = computed(() => (impact.value?.commandEvents ?? []).filter((event) => (
  event.triggerSimTimeS >= domains.value.xMin && event.triggerSimTimeS <= domains.value.xMax
)))
const beforeCommandSample = computed(() => {
  const event = selectedEvent.value
  if (!event) return null
  return [...(impact.value?.samples ?? [])].reverse().find((sample) => sample.simTimeS <= event.triggerSimTimeS) ?? null
})
const currentSample = computed(() => impact.value?.samples[impact.value.samples.length - 1] ?? null)
const observedImprovement = computed(() => {
  if (selectedEvent.value?.executionStatus !== 'applied') return null
  const before = beforeCommandSample.value?.deviationToBandS
  const current = currentSample.value?.deviationToBandS
  if (typeof before !== 'number' || typeof current !== 'number') return null
  return Math.abs(before) - Math.abs(current)
})

function x(value: number) {
  return LEFT + (value - domains.value.xMin) / (domains.value.xMax - domains.value.xMin) * (WIDTH - LEFT - RIGHT)
}

function y(value: number) {
  return TOP + (domains.value.yMax - value) / (domains.value.yMax - domains.value.yMin) * (HEIGHT - TOP - BOTTOM)
}

function predictionPoints(samples: ControlEtaImpactSample[]) {
  return samples
    .filter((sample) => typeof sample.predictedArrivalSimTimeS === 'number')
    .map((sample) => `${x(sample.simTimeS).toFixed(1)},${y(Number(sample.predictedArrivalSimTimeS)).toFixed(1)}`)
    .join(' ')
}

function targetBandPoints() {
  const upper = targetBandSamples.value.map((sample) => `${x(sample.simTimeS).toFixed(1)},${y(Number(sample.targetMaxArrivalSimTimeS)).toFixed(1)}`)
  const lower = [...targetBandSamples.value].reverse().map((sample) => `${x(sample.simTimeS).toFixed(1)},${y(Number(sample.targetMinArrivalSimTimeS)).toFixed(1)}`)
  return [...upper, ...lower].join(' ')
}

function targetCenterPoints() {
  return targetBandSamples.value
    .filter((sample) => typeof sample.targetArrivalSimTimeS === 'number')
    .map((sample) => `${x(sample.simTimeS).toFixed(1)},${y(Number(sample.targetArrivalSimTimeS)).toFixed(1)}`)
    .join(' ')
}

function deviationLabel(value: number | null | undefined) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '目标待形成'
  if (Math.abs(value) < 0.05) return '已进入准点带'
  return `${value < 0 ? '偏早' : '偏晚'} ${Math.abs(value).toFixed(1)}s`
}

function improvementLabel() {
  const value = observedImprovement.value
  if (typeof value !== 'number') return '等待执行后观测'
  if (Math.abs(value) < 0.05) return '偏差暂未变化'
  return `${value > 0 ? '偏差缩小' : '偏差暂时扩大'} ${Math.abs(value).toFixed(1)}s`
}

function eventTone(event: ControlEtaCommandEvent) {
  if (event.executionStatus === 'rejected') return 'rejected'
  if (event.executionStatus === 'applied') return 'applied'
  return 'pending'
}

function eventIsActive(event: ControlEtaCommandEvent) {
  const cue = props.activeCue
  if (!cue) return false
  return event.sourceDecisionId === cue.sourceDecisionId
    || event.commandIds.includes(cue.commandId)
    || Boolean(cue.relatedCommandIds?.some((id) => event.commandIds.includes(id)))
}

function eventIsSelected(event: ControlEtaCommandEvent) {
  return selectedEvent.value ? commandKey(event) === commandKey(selectedEvent.value) : false
}

function selectEvent(event: ControlEtaCommandEvent) {
  emit('selectCommand', commandKey(event))
}

function mergeImpact(next: ControlEtaImpact, reset: boolean) {
  if (reset || !impact.value || impact.value.runId !== next.runId || impact.value.busId !== next.busId) {
    impact.value = next
    return
  }
  const samples = new Map(impact.value.samples.map((sample) => [sample.simTimeS, sample]))
  next.samples.forEach((sample) => samples.set(sample.simTimeS, sample))
  impact.value = {
    ...next,
    samples: [...samples.values()].sort((left, right) => left.simTimeS - right.simTimeS),
  }
}

async function refresh(reset = false) {
  if (!props.runId || !props.busId || document.hidden) return
  const currentRequestId = ++requestId
  requestController?.abort()
  requestController = new AbortController()
  loading.value = reset || !impact.value
  if (reset) error.value = ''
  const since = !reset && impact.value?.samples.length
    ? impact.value.samples[impact.value.samples.length - 1].simTimeS
    : undefined
  try {
    const next = await fetchControlEtaImpact({
      runId: props.runId,
      busId: props.busId,
      checkpointKey: 'downstream_arrival',
      since,
      signal: requestController.signal,
    })
    if (currentRequestId !== requestId) return
    mergeImpact(next, reset)
    error.value = ''
  } catch (cause) {
    if (currentRequestId !== requestId) return
    error.value = cause instanceof Error ? cause.message : 'ETA 联动数据读取失败。'
  } finally {
    if (currentRequestId === requestId) loading.value = false
  }
}

function handleVisibilityChange() {
  if (!document.hidden) void refresh(false)
}

watch(() => [props.runId, props.busId], () => {
  impact.value = null
  void refresh(true)
}, { immediate: true })

watch(() => props.running, (running) => {
  if (refreshTimer !== null) window.clearInterval(refreshTimer)
  refreshTimer = running ? window.setInterval(() => void refresh(false), 2000) : null
}, { immediate: true })

onMounted(() => document.addEventListener('visibilitychange', handleVisibilityChange))
onBeforeUnmount(() => {
  document.removeEventListener('visibilitychange', handleVisibilityChange)
  requestController?.abort()
  if (refreshTimer !== null) window.clearInterval(refreshTimer)
})
</script>

<template>
  <section class="eta-impact-chart">
    <header class="eta-impact-head">
      <div>
        <strong>下游站 ETA 与准点目标</strong>
        <span>原始滚动预测允许震荡；指令标记后持续观察是否逐步进入准点带</span>
      </div>
      <div class="eta-impact-controls">
        <select :value="busId" aria-label="选择公交" @change="emit('selectBus', ($event.target as HTMLSelectElement).value)">
          <option v-for="option in busOptions" :key="option" :value="option">{{ option }}</option>
        </select>
        <div class="eta-range-toggle">
          <button type="button" :class="{ active: rangeMode === 'command' }" @click="rangeMode = 'command'">指令窗口</button>
          <button type="button" :class="{ active: rangeMode === 'full' }" @click="rangeMode = 'full'">本轮全程</button>
        </div>
      </div>
    </header>

    <div class="eta-impact-summary">
      <article><span>指令下发时</span><strong>{{ deviationLabel(beforeCommandSample?.deviationToBandS) }}</strong></article>
      <article><span>当前状态</span><strong>{{ deviationLabel(currentSample?.deviationToBandS) }}</strong></article>
      <article :class="{ positive: (observedImprovement ?? 0) > 0, negative: (observedImprovement ?? 0) < 0 }"><span>下发后观测</span><strong>{{ improvementLabel() }}</strong></article>
      <article><span>当前 ETA</span><strong>{{ currentSample?.predictedArrivalSimTimeS == null ? '-' : `仿真 ${currentSample.predictedArrivalSimTimeS.toFixed(1)}s` }}</strong></article>
    </div>

    <div v-if="visibleSamples.length" class="eta-impact-body">
      <svg :viewBox="`0 0 ${WIDTH} ${HEIGHT}`" role="img" aria-label="控制指令与下游站 ETA 渐进优化折线图">
        <g class="eta-grid">
          <line v-for="tick in yTicks" :key="`y-${tick}`" :x1="LEFT" :x2="WIDTH - RIGHT" :y1="y(tick)" :y2="y(tick)" />
          <line v-for="tick in xTicks" :key="`x-${tick}`" :x1="x(tick)" :x2="x(tick)" :y1="TOP" :y2="HEIGHT - BOTTOM" />
        </g>
        <polygon v-if="targetBandSamples.length" class="eta-target-band" :points="targetBandPoints()" />
        <polyline v-if="targetBandSamples.length" class="eta-target-center" :points="targetCenterPoints()" />
        <g class="eta-axis-labels">
          <text v-for="tick in yTicks" :key="`yl-${tick}`" :x="LEFT - 7" :y="y(tick) + 3" text-anchor="end">{{ tick.toFixed(0) }}s</text>
          <text v-for="tick in xTicks" :key="`xl-${tick}`" :x="x(tick)" :y="HEIGHT - BOTTOM + 16" text-anchor="middle">{{ tick.toFixed(0) }}s</text>
          <text :x="(LEFT + WIDTH - RIGHT) / 2" :y="HEIGHT - 5" text-anchor="middle">预测生成时刻（仿真秒）</text>
        </g>
        <line
          v-if="impact?.actualArrivalSimTimeS != null"
          class="eta-actual-line"
          :x1="LEFT"
          :x2="WIDTH - RIGHT"
          :y1="y(impact.actualArrivalSimTimeS)"
          :y2="y(impact.actualArrivalSimTimeS)"
        />
        <g
          v-for="event in visibleEvents"
          :key="commandKey(event)"
          class="eta-command-marker"
          :class="[eventTone(event), { active: eventIsActive(event), selected: eventIsSelected(event) }]"
          role="button"
          tabindex="0"
          @click="selectEvent(event)"
          @keydown.enter="selectEvent(event)"
        >
          <line :x1="x(event.triggerSimTimeS)" :x2="x(event.triggerSimTimeS)" :y1="TOP" :y2="HEIGHT - BOTTOM" />
          <circle :cx="x(event.triggerSimTimeS)" :cy="TOP + 7" r="5"><title>仿真 {{ event.triggerSimTimeS.toFixed(1) }}s · {{ event.label }} · {{ event.executionStatus }}</title></circle>
          <text :x="x(event.triggerSimTimeS) + 5" :y="TOP + 10">{{ event.label }}</text>
        </g>
        <polyline class="eta-prediction-line" :points="predictionPoints(visibleSamples)" />
        <circle
          v-for="sample in visibleSamples.filter((row) => row.predictedArrivalSimTimeS != null)"
          :key="sample.simTimeS"
          class="eta-prediction-point"
          :cx="x(sample.simTimeS)"
          :cy="y(Number(sample.predictedArrivalSimTimeS))"
          r="2.4"
        >
          <title>仿真 {{ sample.simTimeS.toFixed(1) }}s 预测到达 {{ Number(sample.predictedArrivalSimTimeS).toFixed(1) }}s · {{ deviationLabel(sample.deviationToBandS) }}</title>
        </circle>
      </svg>
      <footer>
        <span><i class="legend prediction"></i>滚动 ETA</span>
        <span><i class="legend target"></i>准点目标带</span>
        <span><i class="legend command"></i>真实控制指令</span>
        <b v-if="impact?.actualArrivalSimTimeS == null">实际到达后锁定最终结果</b>
      </footer>
    </div>
    <div v-else class="eta-impact-empty">
      <strong>{{ loading ? '正在读取 ETA 预测…' : '等待 ETA 滚动预测' }}</strong>
      <span>{{ error || (runId ? '当前公交形成有效预测后，曲线会随仿真逐步更新。' : '启动进出站保障控制任务后显示。') }}</span>
    </div>
  </section>
</template>

<style scoped>
.eta-impact-chart { min-width: 0; border-bottom: 1px solid #1a526b; background: #061b28; }
.eta-impact-head { min-height: 46px; display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 7px 9px; border-bottom: 1px solid #1a526b; background: #0a2b3d; }
.eta-impact-head > div:first-child { min-width: 0; display: flex; flex-direction: column; gap: 3px; }
.eta-impact-head strong { color: #e9faff; font-size: 12px; }
.eta-impact-head span { color: #8ab4c3; font-size: 9px; }
.eta-impact-controls { display: flex; align-items: center; gap: 6px; }
.eta-impact-controls select { width: 142px; height: 28px; border: 1px solid #24637d; border-radius: 3px; background: #041722; color: #dcf5ff; padding: 0 7px; }
.eta-range-toggle { display: flex; border: 1px solid #24637d; border-radius: 3px; overflow: hidden; }
.eta-range-toggle button { min-width: 52px; height: 26px; border: 0; border-right: 1px solid #24637d; background: #092334; color: #8eb6c5; font-size: 9px; }
.eta-range-toggle button:last-child { border-right: 0; }
.eta-range-toggle button.active { background: #0b6285; color: #fff; }
.eta-impact-summary { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 5px; padding: 7px 8px 0; }
.eta-impact-summary article { min-width: 0; min-height: 42px; display: flex; flex-direction: column; justify-content: center; gap: 3px; padding: 5px 7px; border: 1px solid #1a4c61; border-radius: 3px; background: #0a2635; }
.eta-impact-summary article.positive { border-color: #1d765f; background: #0b392f; }
.eta-impact-summary article.negative { border-color: #8b5f25; background: #3b2b16; }
.eta-impact-summary span { color: #7da7b7; font-size: 9px; }
.eta-impact-summary strong { color: #e6f7fb; font-size: 11px; overflow-wrap: anywhere; }
.eta-impact-body { padding: 6px 8px 7px; }
.eta-impact-body svg { width: 100%; min-height: 215px; max-height: 270px; display: block; background: #04151f; }
.eta-grid line { stroke: #183949; stroke-width: 1; }
.eta-axis-labels text { fill: #729cab; font-size: 9px; }
.eta-target-band { fill: rgba(38, 190, 132, 0.17); stroke: rgba(65, 218, 157, 0.45); stroke-width: 1; }
.eta-target-center { fill: none; stroke: #4ed29d; stroke-width: 1.2; stroke-dasharray: 5 4; }
.eta-prediction-line { fill: none; stroke: #5ab9ff; stroke-width: 2.5; stroke-linecap: round; stroke-linejoin: round; }
.eta-prediction-point { fill: #9bd9ff; stroke: #04151f; stroke-width: 1; }
.eta-actual-line { stroke: #f5cf6a; stroke-width: 1.4; stroke-dasharray: 7 4; }
.eta-command-marker { cursor: pointer; }
.eta-command-marker line { stroke-width: 1.5; stroke-dasharray: 4 3; }
.eta-command-marker circle { stroke: #04151f; stroke-width: 1.5; }
.eta-command-marker text { font-size: 8px; }
.eta-command-marker.pending line, .eta-command-marker.pending circle { stroke: #efb74e; fill: #efb74e; }
.eta-command-marker.pending text { fill: #efc979; }
.eta-command-marker.applied line, .eta-command-marker.applied circle { stroke: #2be1b2; fill: #2be1b2; }
.eta-command-marker.applied text { fill: #7ef0cf; }
.eta-command-marker.rejected line, .eta-command-marker.rejected circle { stroke: #84949b; fill: #84949b; }
.eta-command-marker.rejected text { fill: #9faeb4; }
.eta-command-marker.selected line { stroke-width: 2.4; }
.eta-command-marker.active circle { animation: eta-command-pulse 0.72s ease-in-out infinite alternate; }
.eta-impact-body footer { display: flex; align-items: center; flex-wrap: wrap; gap: 5px 12px; padding-top: 5px; color: #93bac8; font-size: 9px; }
.eta-impact-body footer span { display: inline-flex; align-items: center; gap: 4px; }
.eta-impact-body footer b { margin-left: auto; color: #d7b761; font-weight: 500; }
.legend { width: 14px; height: 3px; display: inline-block; }
.legend.prediction { background: #5ab9ff; }
.legend.target { background: #42d49a; }
.legend.command { background: #2be1b2; }
.eta-impact-empty { min-height: 112px; display: grid; place-content: center; gap: 5px; padding: 12px; text-align: center; color: #789fad; }
.eta-impact-empty strong { color: #a8c8d3; font-size: 11px; }
.eta-impact-empty span { font-size: 9px; }
@keyframes eta-command-pulse { from { r: 5px; opacity: .75; } to { r: 8px; opacity: 1; } }
@media (max-width: 960px) {
  .eta-impact-head { align-items: stretch; flex-direction: column; }
  .eta-impact-controls select { flex: 1; width: auto; }
  .eta-impact-summary { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
</style>
