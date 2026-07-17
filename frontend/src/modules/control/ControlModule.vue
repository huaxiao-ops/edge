<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import MonitorShell from '../../components/MonitorShell.vue'
import { useMonitorStore } from '../../stores/monitor'
import { resolvePerceptionAssetUrl } from '../../lib/perceptionApi'
import type { SumoRuntimeFrame } from '../../lib/controlApi'
import SumoRuntimeMap from '../../stage/SumoRuntimeMap.vue'
import ControlSignalPanel from './ControlSignalPanel.vue'
import ControlTaskWorkbench from './ControlTaskWorkbench.vue'

const store = useMonitorStore()
const {
  controlTaskBusy,
  liveFrameIndex,
  controlPageView,
  activeControlTaskId,
  activeControlFeatureKey,
  liveSignalFrames,
  currentLiveFrame,
  liveSignalHeads: signalHeads,
  livePhaseLabel,
  liveLampLabel,
  liveSummaryRows,
  activeControlTask,
  activeControlFeature,
  activeControlTaskView,
  activeControlEvents,
  activeControlCommandRows,
  activeControlEffectRows,
} = storeToRefs(store)
let liveTimer: number | null = null
let controlRefreshBusy = false
let lastControlRefreshAt = 0
let lastControlPageRefreshAt = 0
const CONTROL_REPLAY_REFRESH_MS = 2000
const CONTROL_IDLE_REFRESH_MS = 2000
const CONTROL_PAGE_REFRESH_MS = 3000
const SECTION_APPROACH_EDGES = new Set(['259', '255', '201', '117'])
const runtimeMapFrame = ref<SumoRuntimeFrame | null>(null)

const stationControl = computed(() => {
  const control = activeControlTaskView.value?.stationControl ?? null
  const frame = runtimeMapFrame.value
  if (!control || !frame) return control
  return {
    ...control,
    ...frame.control,
    simTimeS: frame.simTimeS,
    currentSimTimeS: frame.simTimeS,
    vehicles: frame.vehicles,
    inputSignals: frame.signals,
    inputStates: frame.laneStats,
  }
})
const sectionControl = computed(() => {
  const control = activeControlTaskView.value?.sectionControl ?? null
  const frame = runtimeMapFrame.value
  if (!control || !frame) return control
  return {
    ...control,
    ...frame.control,
    simTimeS: frame.simTimeS,
    currentSimTimeS: frame.simTimeS,
    currentVehicleSpeeds: frame.vehicles
      .filter((vehicle) => vehicle.targetBus && SECTION_APPROACH_EDGES.has(vehicle.edgeId || ''))
      .map((vehicle) => ({
        vehicleId: vehicle.vehicleId,
        busId: vehicle.vehicleId,
        routeId: vehicle.routeId,
        edgeId: vehicle.edgeId,
        laneId: vehicle.laneId,
        lanePositionM: vehicle.lanePositionM,
        speedMps: vehicle.speedMps,
        speedKph: vehicle.speedKph,
        simTimeS: frame.simTimeS,
      })),
    currentLaneSpeeds: frame.laneStats,
  }
})
const priorityControl = computed(() => {
  if (stationControl.value && Object.keys(stationControl.value).length > 0) {
    return stationControl.value
  }
  if (sectionControl.value && Object.keys(sectionControl.value).length > 0) {
    return sectionControl.value
  }
  return null
})
const simulationMedia = computed(() => priorityControl.value?.media ?? null)
const controlPlaybackRunning = computed(
  () => activeControlTask.value?.status === 'running' && activeControlTaskView.value?.runtime.status === 'running',
)
const simulationUrl = computed(() => {
  const url = resolvePerceptionAssetUrl(simulationMedia.value?.cameraUrl || simulationMedia.value?.bevUrl || '')
  return controlPlaybackRunning.value ? url : freezeSvgAnimation(url)
})
const simulationTitle = computed(() => {
  return '结果查看'
})
const simulationSubtitle = computed(() => {
  const source = priorityControl.value?.sourceLabel || priorityControl.value?.source || controlPageView.value.stage.syncLabel
  const currentTime = runtimeMapFrame.value?.simTimeS ?? priorityControl.value?.simTimeS
  const simTime = typeof currentTime === 'number' ? `仿真 ${currentTime.toFixed(1)}s` : '等待回放'
  return `${source} · ${simTime}`
})
const resultSummary = computed(() => {
  if (priorityControl.value) {
    const currentCommands = priorityControl.value.currentCommandCount ?? activeControlCommandRows.value.length
    const totalCommands = priorityControl.value.totalCommandCount ?? currentCommands
    const currentEffects = priorityControl.value.currentEffectCount ?? activeControlEffectRows.value.length
    const totalEffects = priorityControl.value.totalEffectCount ?? currentEffects
    return `控制指令 ${currentCommands}/${totalCommands} 条 · 控制效果 ${currentEffects}/${totalEffects} 条`
  }
  if (activeControlCommandRows.value.length || activeControlEffectRows.value.length) {
    return `控制指令 ${activeControlCommandRows.value.length} 条 · 控制效果 ${activeControlEffectRows.value.length} 条`
  }
  return activeControlTask.value ? '启动控制任务后显示指令与效果' : '选择控制任务后查看结果'
})
const stageFooterStats = computed(() => controlPageView.value.stage.footerStats)
const perceptionHealthNotice = computed(() => {
  const runtime = activeControlTaskView.value?.runtime
  if (!runtime || !['waiting', 'degraded'].includes(runtime.perceptionHealth || '')) return ''
  return runtime.runMessage || '感知短暂延迟，控制已保持'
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

function deleteTask(taskId: number, name: string) {
  if (!window.confirm(`删除控制任务「${name}」？`)) return
  void store.removeTask('control', taskId)
}

function handleRuntimeMapFrame(frame: SumoRuntimeFrame) {
  if (frame.sceneId !== activeControlTask.value?.sceneId) return
  runtimeMapFrame.value = frame
}

watch(
  () => activeControlTask.value?.id,
  () => {
    runtimeMapFrame.value = null
  },
)

async function refreshControlViewSafely(force = false) {
  if (document.hidden && !force) return
  const now = Date.now()
  const shouldUseReplayCadence = activeControlTask.value?.status === 'running'
  if (!force && !shouldUseReplayCadence && now - lastControlRefreshAt < CONTROL_IDLE_REFRESH_MS) return
  if (controlRefreshBusy) return
  controlRefreshBusy = true
  lastControlRefreshAt = now
  try {
    if (shouldUseReplayCadence && !force) {
      await store.refreshControlTaskView()
      if (now - lastControlPageRefreshAt >= CONTROL_PAGE_REFRESH_MS) {
        lastControlPageRefreshAt = now
        void store.refreshControlPageView()
      }
    } else {
      lastControlPageRefreshAt = now
      await store.refreshControlView()
    }
  } finally {
    controlRefreshBusy = false
  }
}

function handleVisibilityChange() {
  if (!document.hidden) {
    void refreshControlViewSafely(true)
  }
}

onMounted(async () => {
  await refreshControlViewSafely(true)
  document.addEventListener('visibilitychange', handleVisibilityChange)
  liveTimer = window.setInterval(() => {
    void refreshControlViewSafely()
  }, CONTROL_REPLAY_REFRESH_MS)
})

onBeforeUnmount(() => {
  document.removeEventListener('visibilitychange', handleVisibilityChange)
  if (liveTimer !== null) {
    window.clearInterval(liveTimer)
  }
})
</script>

<template>
  <MonitorShell page-key="control" left-cap="控制任务" right-cap="控制结果" hide-right>
    <template #stage>
      <div class="monitor-stage">
        <div class="sense-result-stage control-result-stage">
          <div class="sense-result-shell control-result-shell">
            <div class="sense-result-header">
              <div>
                <strong>{{ activeControlTask?.typeName ?? '控制结果' }}</strong>
                <span>{{ resultSummary }}</span>
                <span v-if="perceptionHealthNotice" class="control-health-notice">{{ perceptionHealthNotice }}</span>
              </div>
            </div>

            <div class="sense-result-grid control-result-grid">
              <SumoRuntimeMap
                :scene-id="activeControlTask?.sceneId"
                :control-task-id="activeControlTask?.id"
                :running="controlPlaybackRunning"
                :map-config="activeControlTaskView?.mapConfig"
                :fallback-url="simulationUrl"
                :title="simulationTitle"
                :subtitle="simulationSubtitle"
                @frame="handleRuntimeMapFrame"
              />

              <div class="control-result-panel">
                <ControlSignalPanel
                  :feature="activeControlFeature"
                  :current-frame="currentLiveFrame"
                  :lamp-label="liveLampLabel"
                  :phase-label="livePhaseLabel"
                  :signal-heads="signalHeads"
                  :frames="liveSignalFrames"
                  :frame-index="liveFrameIndex"
                  :summary-rows="liveSummaryRows"
                  :candidates="controlPageView.candidates"
                  :events="activeControlEvents"
                  :command-rows="activeControlCommandRows"
                  :effect-rows="activeControlEffectRows"
                  :station-control="stationControl"
                  :section-control="sectionControl"
                  @set-frame="store.setLiveFrameIndex"
                />
              </div>
            </div>

            <div class="sense-result-footer">
              <span>{{ activeControlTask?.algoName ?? '未选择控制算法' }}</span>
              <span v-for="stat in stageFooterStats" :key="stat.key">{{ stat.label }} {{ stat.value }}</span>
            </div>
          </div>
        </div>
      </div>
    </template>

    <template #left>
      <ControlTaskWorkbench
        :task-rows="controlPageView.tasks"
        :active-task-id="activeControlTaskId"
        :active-feature-key="activeControlFeatureKey"
        :empty-text="controlPageView.emptyText"
        :task-busy="controlTaskBusy"
        :task-types="controlPageView.taskTypes"
        @select-task-feature="store.selectControlTaskFeature"
        @start-task="store.startControlTask"
        @complete-task="store.completeControlTask"
        @stop-task="store.stopControlTask"
        @delete-task="deleteTask"
        @add-task="store.openModal('control')"
      />
    </template>
  </MonitorShell>
</template>

<style scoped>
.control-health-notice {
  color: #ffd27a;
}
</style>
