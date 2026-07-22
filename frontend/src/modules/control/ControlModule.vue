<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import MonitorShell from '../../components/MonitorShell.vue'
import { useMonitorStore } from '../../stores/monitor'
import { resolvePerceptionAssetUrl } from '../../lib/perceptionApi'
import type {
  ControlVisualCue,
  StationControlCommandRow,
  SumoRuntimeFrame,
} from '../../lib/controlApi'
import SumoRuntimeMap from '../../stage/SumoRuntimeMap.vue'
import ControlSignalPanel from './ControlSignalPanel.vue'
import ControlComparisonWorkbench from './ControlComparisonWorkbench.vue'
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
  activeSceneId,
  taskDraftSceneOptions,
} = storeToRefs(store)
let liveTimer: number | null = null
let controlRefreshBusy = false
let lastControlRefreshAt = 0
let lastControlPageRefreshAt = 0
const CONTROL_REPLAY_REFRESH_MS = 2000
const CONTROL_IDLE_REFRESH_MS = 2000
const CONTROL_PAGE_REFRESH_MS = 3000
const CONTROL_CUE_DURATION_MS = 3600
const runtimeMapFrame = ref<SumoRuntimeFrame | null>(null)
const activeControlCue = ref<ControlVisualCue | null>(null)
const resultMode = ref<'live' | 'comparison'>('live')
const seenControlCommandIds = new Set<string>()
let controlCueTimer: number | null = null
let controlCueTaskId: number | null = null

const activeControlKind = computed<'station' | 'section'>(() => {
  const algorithmKey = String(activeControlTask.value?.algoKey || '')
  const typeName = String(activeControlTask.value?.typeName || '')
  return algorithmKey === 'section-priority-control' || typeName === '区段保障'
    ? 'section'
    : 'station'
})
const stationControl = computed(() => {
  if (activeControlKind.value !== 'station') return null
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
  if (activeControlKind.value !== 'section') return null
  const control = activeControlTaskView.value?.sectionControl ?? null
  const frame = runtimeMapFrame.value
  if (!control || !frame) return control
  const liveControl = frame.control as typeof control
  return {
    ...control,
    ...liveControl,
    simTimeS: frame.simTimeS,
    currentSimTimeS: frame.simTimeS,
    currentVehicleSpeeds: liveControl?.currentVehicleSpeeds ?? control.currentVehicleSpeeds ?? [],
    currentLaneSpeeds: liveControl?.currentLaneSpeeds ?? control.currentLaneSpeeds ?? [],
  }
})
const priorityControl = computed(() => {
  return activeControlKind.value === 'section' ? sectionControl.value : stationControl.value
})
const synchronizedControlCue = computed<ControlVisualCue | null>(() => {
  const cue = activeControlCue.value
  if (!cue) return null
  if (cue.kind !== 'speed-guidance' || !cue.busId) return cue
  const vehicle = runtimeMapFrame.value?.vehicles.find((row) => (row.vehicleId || row.id) === cue.busId)
  const currentSpeedKph = finiteNumber(vehicle?.speedKph)
  if (currentSpeedKph === undefined) return cue
  return {
    ...cue,
    currentSpeedKph,
    detail: `当前实速 ${currentSpeedKph.toFixed(1)} km/h → 引导目标 ${Number(cue.targetSpeedKph ?? 0).toFixed(1)} km/h`,
  }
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

function calibrateSectionBaseline(cycleCount: 1 | 3) {
  const taskId = activeControlTask.value?.id
  if (!taskId) return
  void store.calibrateSectionBaseline(taskId, cycleCount)
}

function handleRuntimeMapFrame(frame: SumoRuntimeFrame) {
  if (frame.sceneId !== activeControlTask.value?.sceneId) return
  runtimeMapFrame.value = frame
  syncControlCue(frame)
}

function finiteNumber(...values: unknown[]) {
  for (const value of values) {
    if (value === null || value === undefined || value === '') continue
    const number = Number(value)
    if (Number.isFinite(number)) return number
  }
  return undefined
}

function controlCommandRows(frame: SumoRuntimeFrame) {
  const control = frame.control as {
    commands?: StationControlCommandRow[]
    allCommands?: StationControlCommandRow[]
  } | undefined
  const rows = [...(control?.allCommands ?? []), ...(control?.commands ?? [])]
  const unique = new Map<string, StationControlCommandRow>()
  rows.forEach((row) => {
    const commandId = String(row.commandId || row.sourceDecisionId || '')
    if (commandId) unique.set(commandId, row)
  })
  return [...unique.values()]
}

function commandWasExecuted(row: StationControlCommandRow) {
  const status = String(row.executionStatus || row.status || '').toLowerCase()
  if (['rejected', 'error', 'failed', 'cancelled'].some((value) => status.includes(value))) return false
  return !status || ['accepted', 'applied', 'done', 'issued', 'assumed_accepted'].includes(status)
}

function commandItemNumber(row: StationControlCommandRow, label: string) {
  const item = row.commandItems?.find((candidate) => candidate.label.includes(label))
  const match = String(item?.value ?? '').match(/-?\d+(?:\.\d+)?/)
  return match ? Number(match[0]) : undefined
}

function commandItemValue(row: StationControlCommandRow, label: string) {
  return String(row.commandItems?.find((candidate) => candidate.label.includes(label))?.value ?? '').trim()
}

function controlJunctionId(row: StationControlCommandRow) {
  const text = [row.target, row.stationName, row.command].filter(Boolean).join(' ')
  return text.match(/J(?:9|10|11|12)/i)?.[0]?.toUpperCase()
}

function controlCueKind(row: StationControlCommandRow): ControlVisualCue['kind'] {
  const kind = String(row.kind || row.commandType || row.actionType || '').toLowerCase()
  if (kind.includes('green') || kind.includes('signal') || Number(row.requestedSeconds || 0) > 0 || row.signalRequest) {
    return 'green-extension'
  }
  if (kind.includes('lane') || row.toLane) return 'lane-guidance'
  if (kind.includes('speed') || finiteNumber(row.targetSpeedKph, row.targetSpeedMps) !== undefined) return 'speed-guidance'
  if (kind.includes('hold') || Number(row.holdSeconds || 0) > 0 || String(row.command || '').includes('驻站')) {
    return 'station-hold'
  }
  return 'command'
}

function buildControlCue(row: StationControlCommandRow, frame: SumoRuntimeFrame): ControlVisualCue {
  const kind = controlCueKind(row)
  const triggerSimTimeS = finiteNumber(row.triggerSimTimeS, frame.simTimeS) ?? frame.simTimeS
  const junctionId = controlJunctionId(row)
  if (kind === 'green-extension') {
    const ack = row.platformAck ?? {}
    const previousSwitch = finiteNumber(row.previousNextSwitchSimTimeS, ack.previousNextSwitchSimTimeS)
    const nextSwitch = finiteNumber(row.nextSwitchSimTimeS, ack.nextSwitchSimTimeS)
    const remainingBeforeS = finiteNumber(
      row.remainingBeforeS,
      previousSwitch === undefined ? undefined : previousSwitch - triggerSimTimeS,
      commandItemNumber(row, '剩余绿灯'),
    )
    const requestedSeconds = finiteNumber(
      row.requestedSeconds,
      remainingBeforeS !== undefined && nextSwitch !== undefined ? nextSwitch - triggerSimTimeS - remainingBeforeS : undefined,
    ) ?? 0
    const appliedSeconds = finiteNumber(
      row.appliedSeconds,
      ack.duration,
      remainingBeforeS !== undefined && nextSwitch !== undefined ? nextSwitch - triggerSimTimeS - remainingBeforeS : undefined,
      requestedSeconds,
    ) ?? 0
    const remainingAfterS = finiteNumber(
      row.remainingAfterS,
      nextSwitch === undefined ? undefined : nextSwitch - triggerSimTimeS,
      remainingBeforeS === undefined ? undefined : remainingBeforeS + appliedSeconds,
    )
    const detail = remainingBeforeS !== undefined && remainingAfterS !== undefined
      ? `请求 +${requestedSeconds.toFixed(1)}s · 剩余绿灯 ${remainingBeforeS.toFixed(1)}s → ${remainingAfterS.toFixed(1)}s`
      : `请求 +${requestedSeconds.toFixed(1)}s · 实际延长 +${appliedSeconds.toFixed(1)}s`
    return {
      commandId: row.commandId,
      sourceDecisionId: row.sourceDecisionId,
      kind,
      label: `${junctionId || '信号路口'} 实际绿延 +${appliedSeconds.toFixed(1)}s`,
      detail,
      busId: row.busId,
      junctionId,
      triggerSimTimeS,
      requestedSeconds,
      appliedSeconds,
      remainingBeforeS,
      remainingAfterS,
    }
  }
  if (kind === 'speed-guidance') {
    const vehicle = frame.vehicles.find((item) => (item.vehicleId || item.id) === row.busId)
    const speedBeforeKph = finiteNumber(vehicle?.speedKph)
    const targetSpeedKph = finiteNumber(row.targetSpeedKph, Number(row.targetSpeedMps) * 3.6) ?? 0
    return {
      commandId: row.commandId,
      sourceDecisionId: row.sourceDecisionId,
      kind,
      label: `${row.busId || '目标车辆'} 速度引导`,
      detail: `当前实速 ${Number(speedBeforeKph ?? 0).toFixed(1)} km/h → 引导目标 ${targetSpeedKph.toFixed(1)} km/h`,
      busId: row.busId,
      triggerSimTimeS,
      speedBeforeKph,
      currentSpeedKph: speedBeforeKph,
      targetSpeedKph,
    }
  }
  if (kind === 'lane-guidance') {
    const laneValue = commandItemValue(row, '车道').replace(/\s*->\s*/g, ' → ')
    const commandLaneValue = String(row.command || '').match(/车道\s+(.+)$/)?.[1]?.replace(/\s*->\s*/g, ' → ')
    return {
      commandId: row.commandId,
      sourceDecisionId: row.sourceDecisionId,
      kind,
      label: `${row.busId || '目标车辆'} 车道诱导`,
      detail: laneValue || commandLaneValue || `${row.fromLane || '原车道'} → ${row.toLane || '目标车道'}`,
      busId: row.busId,
      triggerSimTimeS,
    }
  }
  if (kind === 'station-hold') {
    const holdSeconds = finiteNumber(row.holdSeconds, row.durationS) ?? 0
    return {
      commandId: row.commandId,
      sourceDecisionId: row.sourceDecisionId,
      kind,
      label: `${row.busId || '目标车辆'} 驻站保持`,
      detail: `驻站等待 ${holdSeconds.toFixed(1)}s`,
      busId: row.busId,
      triggerSimTimeS,
    }
  }
  return {
    commandId: row.commandId,
    sourceDecisionId: row.sourceDecisionId,
    kind,
    label: row.command || '控制指令已下发',
    detail: row.instruction || row.reason || row.statusLabel,
    busId: row.busId,
    junctionId,
    triggerSimTimeS,
  }
}

function buildCombinedControlCue(rows: StationControlCommandRow[], frame: SumoRuntimeFrame): ControlVisualCue {
  const cues = rows.map((row) => buildControlCue(row, frame))
  const priority: Record<ControlVisualCue['kind'], number> = {
    'green-extension': 0,
    'speed-guidance': 1,
    'station-hold': 2,
    'lane-guidance': 3,
    command: 4,
  }
  const primary = [...cues].sort((left, right) => priority[left.kind] - priority[right.kind])[0]
  if (cues.length === 1) return primary
  const labels = [...new Set(cues.map((cue) => {
    if (cue.kind === 'green-extension') return '信号绿延'
    if (cue.kind === 'speed-guidance') return '速度引导'
    if (cue.kind === 'station-hold') return '驻站保持'
    if (cue.kind === 'lane-guidance') return '车道诱导'
    return '控制命令'
  }))]
  return {
    ...primary,
    relatedCommandIds: cues.map((cue) => cue.commandId),
    busId: primary.busId || cues.find((cue) => cue.busId)?.busId,
    junctionId: primary.junctionId || cues.find((cue) => cue.junctionId)?.junctionId,
    label: `${primary.busId || cues.find((cue) => cue.busId)?.busId || '目标对象'} 联合控制 · ${labels.join(' + ')}`,
    detail: [...new Set(cues.map((cue) => cue.detail).filter(Boolean))].join('；'),
  }
}

function syncControlCue(frame: SumoRuntimeFrame) {
  const taskId = activeControlTask.value?.id ?? null
  const rows = controlCommandRows(frame)
  if (controlCueTaskId !== taskId) {
    controlCueTaskId = taskId
    seenControlCommandIds.clear()
    rows.forEach((row) => seenControlCommandIds.add(row.commandId))
    activeControlCue.value = null
    return
  }
  const newRows = rows
    .filter((row) => !seenControlCommandIds.has(row.commandId))
    .filter(commandWasExecuted)
    .sort((left, right) => Number(left.triggerSimTimeS || 0) - Number(right.triggerSimTimeS || 0))
  rows.filter(commandWasExecuted).forEach((row) => seenControlCommandIds.add(row.commandId))
  if (!newRows.length) return
  const latest = newRows[newRows.length - 1]
  const relatedRows = latest.sourceDecisionId
    ? rows.filter((row) => row.sourceDecisionId === latest.sourceDecisionId && commandWasExecuted(row))
    : [latest]
  activeControlCue.value = buildCombinedControlCue(relatedRows, frame)
  if (controlCueTimer !== null) window.clearTimeout(controlCueTimer)
  controlCueTimer = window.setTimeout(() => {
    activeControlCue.value = null
    controlCueTimer = null
  }, CONTROL_CUE_DURATION_MS)
}

watch(
  () => activeControlTask.value?.id,
  () => {
    runtimeMapFrame.value = null
    activeControlCue.value = null
    controlCueTaskId = null
    seenControlCommandIds.clear()
    if (controlCueTimer !== null) {
      window.clearTimeout(controlCueTimer)
      controlCueTimer = null
    }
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
  if (controlCueTimer !== null) window.clearTimeout(controlCueTimer)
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
              <div class="control-result-modes" role="tablist" aria-label="控制结果模式">
                <button type="button" :class="{ active: resultMode === 'live' }" @click="resultMode = 'live'">实时结果</button>
                <button type="button" :class="{ active: resultMode === 'comparison' }" @click="resultMode = 'comparison'">参数对比</button>
              </div>
            </div>

            <div v-if="resultMode === 'live'" class="sense-result-grid control-result-grid">
              <SumoRuntimeMap
                :scene-id="activeControlTask?.sceneId"
                :control-task-id="activeControlTask?.id"
                :running="controlPlaybackRunning"
                :map-config="activeControlTaskView?.mapConfig"
                :fallback-url="simulationUrl"
                :title="simulationTitle"
                :subtitle="simulationSubtitle"
                :active-control-cue="synchronizedControlCue"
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
                  :active-cue="synchronizedControlCue"
                  :task-id="activeControlTask?.id"
                  :run-id="activeControlTaskView?.runId || ''"
                  :running="controlPlaybackRunning"
                  :baseline-busy="Boolean(activeControlTask?.id && controlTaskBusy[activeControlTask.id])"
                  @set-frame="store.setLiveFrameIndex"
                  @calibrate-baseline="calibrateSectionBaseline"
                />
              </div>
            </div>

            <div v-else class="sense-result-grid control-result-grid control-comparison-grid">
              <SumoRuntimeMap
                :scene-id="activeControlTask?.sceneId"
                :control-task-id="activeControlTask?.id"
                :running="controlPlaybackRunning"
                :map-config="activeControlTaskView?.mapConfig"
                :fallback-url="simulationUrl"
                :title="simulationTitle"
                :subtitle="simulationSubtitle"
                :active-control-cue="synchronizedControlCue"
                @frame="handleRuntimeMapFrame"
              />

              <div class="control-result-panel comparison-result-panel">
                <ControlComparisonWorkbench
                  class="control-comparison-stage"
                  embedded
                  :task="activeControlTask"
                  :tasks="controlPageView.tasks"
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
        :scene-options="taskDraftSceneOptions"
        :active-scene-id="activeSceneId"
        @select-task-feature="store.selectControlTaskFeature"
        @start-task="store.startControlTask"
        @complete-task="store.completeControlTask"
        @stop-task="store.stopControlTask"
        @delete-task="deleteTask"
        @add-task="store.openModal('control')"
        @select-scene="store.setActiveScene"
      />
    </template>
  </MonitorShell>
</template>

<style scoped>
.control-health-notice {
  color: #ffd27a;
}
.control-result-modes {
  display: inline-flex;
  border: 1px solid #245a70;
  background: #082638;
}
.control-result-modes button {
  min-width: 74px;
  min-height: 26px;
  border: 0;
  border-right: 1px solid #245a70;
  color: #83a9b8;
  background: transparent;
  cursor: pointer;
}
.control-result-modes button:last-child { border-right: 0; }
.control-result-modes button.active { color: #fff; background: #0d6b91; }
.control-comparison-stage { flex: 1; min-height: 0; }
.control-comparison-grid { min-height: 0; }
.comparison-result-panel { min-width: 0; min-height: 0; overflow: hidden; }
</style>
