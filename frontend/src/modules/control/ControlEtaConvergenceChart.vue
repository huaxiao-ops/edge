<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { ControlRunAnalytics } from '../../lib/controlApi'

const props = defineProps<{
  analytics: ControlRunAnalytics[]
  checkpointLabels: Array<{ key: string; label: string }>
}>()

const selectedBusId = ref('')
const selectedCheckpointKey = ref('')
const WIDTH = 760
const HEIGHT = 270
const LEFT = 62
const RIGHT = 22
const TOP = 24
const BOTTOM = 42
const colors = ['#25d0b1', '#f4c45e', '#5ea8ff', '#ff7e8a']

const labelMap = computed(() => new Map(props.checkpointLabels.map((item) => [item.key, item.label])))
const busOptions = computed(() => {
  const ids = new Set<string>()
  props.analytics.forEach((item) => item.samples.forEach((sample) => ids.add(sample.busId)))
  return [...ids].sort()
})
const checkpointOptions = computed(() => {
  const keys = new Set<string>()
  props.analytics.forEach((item) => item.samples.forEach((sample) => {
    if (!selectedBusId.value || sample.busId === selectedBusId.value) keys.add(sample.checkpointKey)
  }))
  return [...keys].map((key) => ({ key, label: labelMap.value.get(key) || key }))
})

watch(busOptions, (values) => {
  if (!values.includes(selectedBusId.value)) selectedBusId.value = values[0] ?? ''
}, { immediate: true })
watch(checkpointOptions, (values) => {
  if (!values.some((item) => item.key === selectedCheckpointKey.value)) {
    selectedCheckpointKey.value = values[0]?.key ?? ''
  }
}, { immediate: true })

const series = computed(() => props.analytics.map((analytics, index) => {
  const points = analytics.samples
    .filter((sample) => (
      sample.busId === selectedBusId.value
      && sample.checkpointKey === selectedCheckpointKey.value
      && sample.predictedArrivalSimTimeS !== null
    ))
    .map((sample) => ({ x: sample.simTimeS, y: Number(sample.predictedArrivalSimTimeS) }))
    .sort((left, right) => left.x - right.x)
  const actual = analytics.checkpointResults.find((result) => (
    result.busId === selectedBusId.value && result.checkpointKey === selectedCheckpointKey.value
  ))?.actualArrivalSimTimeS ?? null
  return {
    runId: analytics.run.runId,
    label: analytics.run.parameterPreset || analytics.run.runId.slice(-8),
    color: colors[index % colors.length],
    points,
    actual,
  }
}).filter((item) => item.points.length))

const domains = computed(() => {
  const points = series.value.flatMap((item) => item.points)
  const actuals = series.value.flatMap((item) => item.actual == null ? [] : [item.actual])
  if (!points.length) return { xMin: 0, xMax: 1, yMin: 0, yMax: 1 }
  const xValues = points.map((point) => point.x)
  const yValues = [...points.map((point) => point.y), ...actuals]
  const xMin = Math.min(...xValues)
  const xMax = Math.max(...xValues)
  const rawYMin = Math.min(...yValues)
  const rawYMax = Math.max(...yValues)
  const yPadding = Math.max(5, (rawYMax - rawYMin) * 0.12)
  return {
    xMin,
    xMax: xMax === xMin ? xMin + 1 : xMax,
    yMin: Math.max(0, rawYMin - yPadding),
    yMax: rawYMax === rawYMin ? rawYMax + 10 : rawYMax + yPadding,
  }
})
const xTicks = computed(() => Array.from({ length: 5 }, (_, index) => (
  domains.value.xMin + (domains.value.xMax - domains.value.xMin) * index / 4
)))
const yTicks = computed(() => Array.from({ length: 5 }, (_, index) => (
  domains.value.yMax - (domains.value.yMax - domains.value.yMin) * index / 4
)))
const actualLines = computed(() => {
  const result = new Map<number, string>()
  series.value.forEach((item) => {
    if (item.actual != null) result.set(item.actual, item.color)
  })
  return [...result].map(([value, color]) => ({ value, color }))
})

function x(value: number) {
  return LEFT + (value - domains.value.xMin) / (domains.value.xMax - domains.value.xMin) * (WIDTH - LEFT - RIGHT)
}

function y(value: number) {
  return TOP + (domains.value.yMax - value) / (domains.value.yMax - domains.value.yMin) * (HEIGHT - TOP - BOTTOM)
}

function linePoints(points: Array<{ x: number; y: number }>) {
  return points.map((point) => `${x(point.x).toFixed(1)},${y(point.y).toFixed(1)}`).join(' ')
}
</script>

<template>
  <section class="eta-convergence-chart">
    <header>
      <div>
        <strong>Checkpoint ETA 滚动预测</strong>
        <span>ETA 是预计到达时刻；曲线可震荡，接近实际到达线表示逐步收敛</span>
      </div>
      <div class="eta-selectors">
        <select v-model="selectedBusId" aria-label="ETA 公交"><option v-for="busId in busOptions" :key="busId" :value="busId">{{ busId }}</option></select>
        <select v-model="selectedCheckpointKey" aria-label="ETA checkpoint"><option v-for="item in checkpointOptions" :key="item.key" :value="item.key">{{ item.label }}</option></select>
      </div>
    </header>

    <div v-if="series.length" class="eta-chart-body">
      <svg :viewBox="`0 0 ${WIDTH} ${HEIGHT}`" role="img" aria-label="ETA 预计到达时刻收敛折线图">
        <g class="grid-lines">
          <line v-for="tick in yTicks" :key="`y-${tick}`" :x1="LEFT" :x2="WIDTH - RIGHT" :y1="y(tick)" :y2="y(tick)" />
          <line v-for="tick in xTicks" :key="`x-${tick}`" :x1="x(tick)" :x2="x(tick)" :y1="TOP" :y2="HEIGHT - BOTTOM" />
        </g>
        <g class="axis-labels">
          <text v-for="tick in yTicks" :key="`yl-${tick}`" :x="LEFT - 8" :y="y(tick) + 4" text-anchor="end">{{ tick.toFixed(0) }}s</text>
          <text v-for="tick in xTicks" :key="`xl-${tick}`" :x="x(tick)" :y="HEIGHT - BOTTOM + 18" text-anchor="middle">{{ tick.toFixed(0) }}s</text>
          <text :x="(LEFT + WIDTH - RIGHT) / 2" :y="HEIGHT - 6" text-anchor="middle">预测生成时刻（仿真秒）</text>
          <text x="14" :y="(TOP + HEIGHT - BOTTOM) / 2" text-anchor="middle" :transform="`rotate(-90 14 ${(TOP + HEIGHT - BOTTOM) / 2})`">预计到达时刻</text>
        </g>
        <g class="actual-lines">
          <line v-for="item in actualLines" :key="item.value" :x1="LEFT" :x2="WIDTH - RIGHT" :y1="y(item.value)" :y2="y(item.value)" :style="{ stroke: item.color }" />
          <text v-for="item in actualLines" :key="`label-${item.value}`" :x="WIDTH - RIGHT - 4" :y="y(item.value) - 5" text-anchor="end" :style="{ fill: item.color }">实际到达 {{ item.value.toFixed(1) }}s</text>
        </g>
        <g v-for="item in series" :key="item.runId" class="prediction-series">
          <polyline :points="linePoints(item.points)" :style="{ stroke: item.color }" />
          <circle v-for="point in item.points" :key="`${point.x}-${point.y}`" :cx="x(point.x)" :cy="y(point.y)" r="2.8" :style="{ fill: item.color }">
            <title>仿真 {{ point.x.toFixed(1) }}s 预测到达 {{ point.y.toFixed(1) }}s</title>
          </circle>
          <circle :cx="x(item.points[item.points.length - 1].x)" :cy="y(item.points[item.points.length - 1].y)" r="5" :style="{ fill: item.color }" />
        </g>
      </svg>
      <footer>
        <span v-for="item in series" :key="item.runId"><i :style="{ background: item.color }"></i>{{ item.label }} · 最新 ETA {{ item.points[item.points.length - 1].y.toFixed(1) }}s</span>
        <b v-if="!actualLines.length">公交尚未到达，实际到达后锁定收敛终点</b>
      </footer>
    </div>
    <div v-else class="eta-empty">当前公交尚未生成该 checkpoint 的 ETA 预测。</div>
  </section>
</template>

<style scoped>
.eta-convergence-chart { min-width: 0; border: 1px solid #1b5268; background: #071d2a; }
.eta-convergence-chart > header { min-height: 42px; padding: 6px 9px; display: flex; align-items: center; justify-content: space-between; gap: 10px; border-bottom: 1px solid #1b5268; background: #0b3042; }
.eta-convergence-chart header div:first-child { min-width: 0; display: flex; flex-direction: column; gap: 3px; }
.eta-convergence-chart header strong { color: #eafaff; font-size: 12px; }
.eta-convergence-chart header span { color: #7fa9b8; font-size: 9px; }
.eta-selectors { display: flex; gap: 5px; }
.eta-selectors select { min-width: 128px; min-height: 27px; border: 1px solid #245f76; border-radius: 3px; color: #dff6fb; background: #071d2a; }
.eta-chart-body { min-width: 0; padding: 6px 8px 8px; }
svg { width: 100%; min-height: 240px; max-height: 310px; display: block; background: #051722; }
.grid-lines line { stroke: #173847; stroke-width: 1; }
.axis-labels text { fill: #6f99a8; font-size: 9px; }
.actual-lines line { stroke-width: 1.4; stroke-dasharray: 7 5; opacity: .9; }
.actual-lines text { font-size: 9px; }
.prediction-series polyline { fill: none; stroke-width: 2.4; stroke-linejoin: round; stroke-linecap: round; }
.prediction-series circle { stroke: #051722; stroke-width: 1.2; }
footer { padding: 6px 3px 0; display: flex; flex-wrap: wrap; gap: 7px 12px; color: #9bc2cf; font-size: 9px; }
footer span { display: flex; align-items: center; gap: 5px; }
footer i { width: 14px; height: 3px; display: inline-block; }
footer b { color: #d1a95c; font-weight: 500; }
.eta-empty { min-height: 210px; display: grid; place-items: center; color: #7199a8; font-size: 11px; }
@media (max-width: 900px) { .eta-convergence-chart > header { align-items: stretch; flex-direction: column; }.eta-selectors select { flex: 1; min-width: 0; } }
</style>
