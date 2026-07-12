<script setup lang="ts">
import { computed } from 'vue'
import { resolvePerceptionAssetUrl } from '../../lib/perceptionApi'
import type { SectionControlSummary, StationControlSummary } from '../../lib/controlApi'

type ControlSimulationKind = 'station' | 'section' | 'generic'
type ControlSimulationSummary = StationControlSummary | SectionControlSummary | null

const props = defineProps<{
  control: ControlSimulationSummary
  controlKind: ControlSimulationKind
  fallbackSource: string
  running: boolean
}>()

const media = computed(() => props.control?.media ?? null)
const mediaUrl = computed(() => {
  const url = resolvePerceptionAssetUrl(media.value?.cameraUrl || media.value?.bevUrl || '')
  return props.running ? url : freezeSvgAnimation(url)
})
const title = computed(() => '结果查看')
const subtitle = computed(() => {
  const source = props.control?.sourceLabel || props.control?.source || props.fallbackSource
  const simTime = typeof props.control?.simTimeS === 'number' ? `仿真 ${props.control.simTimeS.toFixed(1)}s` : '等待回放'
  return `${source} · ${simTime}`
})
const emptyDetail = computed(() => {
  if (props.controlKind === 'section') {
    return '启动区段保障控制任务后，左侧显示 J9-J12 区段 SUMO output 回放地图与车辆。'
  }
  if (props.controlKind === 'station') {
    return '启动进出站保障控制任务后，左侧显示 SUMO output 回放地图与车辆。'
  }
  return '启动保障控制任务后，左侧显示 SUMO output 回放地图与车辆。'
})

function freezeSvgAnimation(url: string) {
  if (!url.startsWith('data:image/svg+xml')) return url
  const commaIndex = url.indexOf(',')
  if (commaIndex < 0) return url
  const prefix = url.slice(0, commaIndex + 1)
  const payload = url.slice(commaIndex + 1)
  try {
    const svg = decodeURIComponent(payload)
      .replace(/<animate\b[^>]*\/>/g, '')
      .replace(/<animate\b[\s\S]*?<\/animate>/g, '')
    return `${prefix}${encodeURIComponent(svg)}`
  } catch {
    return url
  }
}
</script>

<template>
  <article class="sense-visual-card camera control-simulation-card">
    <div class="sense-visual-card-head">
      <strong>{{ title }}</strong>
      <span>{{ subtitle }}</span>
    </div>
    <div class="sense-visual-media control-simulation-media">
      <img v-if="mediaUrl" :src="mediaUrl" :alt="title" />
      <div v-else class="sense-result-empty">
        <strong>暂无仿真帧</strong>
        <span>{{ emptyDetail }}</span>
      </div>
    </div>
  </article>
</template>
