<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import MonitorShell from '../../components/MonitorShell.vue'
import { useMonitorStore } from '../../stores/monitor'
import { resolvePerceptionAssetUrl } from '../../lib/perceptionApi'
import type { ControlRuntimeMapConfig, SumoRuntimeFrame } from '../../lib/controlApi'
import SumoRuntimeMap from '../../stage/SumoRuntimeMap.vue'

const senseTaskTabs = ['对象感知', '状态感知', '事件感知'] as const

const store = useMonitorStore()
const {
  activeScene,
  activeSenseTask,
  activeSceneRuntimeContext,
  activeSenseTaskBinding,
  activePerceptionError,
  activeSensorResultView,
  filteredSenseTasks,
  sensorPageView,
} = storeToRefs(store)

const activeSenseCategory = ref<(typeof senseTaskTabs)[number]>('对象感知')
const useBackendPageView = computed(() => store.workspaceMode === 'remote')

const footerItems = computed(() => {
  if (store.workspaceMode === 'remote' && sensorPageView.value.footerItems.length) {
    return sensorPageView.value.footerItems
  }
  const runtime = activeScene.value ? store.sensorSceneRuntimes[activeScene.value.id] : null
  const task = activeSenseTask.value
  if (store.collapsed.sense.left && task) {
    return [
      task.sceneName ?? '未绑定场景',
      task.parameterSummary ?? '参数待配置',
      !activeSenseTaskBinding.value
        ? '后端上下文同步中'
        : activeSenseTaskBinding.value.runnable
        ? `匹配设备 ${activeSenseTaskBinding.value.devices.length}`
        : (activeSenseTaskBinding.value?.issue ?? '设备待匹配'),
    ]
  }

  if (runtime?.footerStats?.length) {
    return runtime.footerStats.map((item) => `${item.label} ${item.value}`)
  }

  return [
    `运行任务 ${activeSceneRuntimeContext.value.readiness.runningSenseTaskCount}`,
    `设备 ${activeSceneRuntimeContext.value.readiness.connectedDeviceCount}/${activeSceneRuntimeContext.value.readiness.deviceCount}`,
    `可运行 ${activeSceneRuntimeContext.value.readiness.runnableSenseTaskCount}`,
  ]
})

const senseTaskRows = computed(() =>
  useBackendPageView.value
    ? sensorPageView.value.tasks
    : filteredSenseTasks.value.map((task) => {
    const binding = store.getSenseTaskBinding(task)
    return {
      ...task,
      sceneLabel: task.sceneName ?? '未绑定场景',
      paramLabel: task.parameterSummary ?? '参数待配置',
      dataLabel: task.dataSummary ?? '数据待接入',
      bindingLabel: binding?.bindingLabel ?? '后端上下文同步中',
      runnable: binding?.runnable ?? false,
      statusLabel: binding?.statusLabel ?? getStatusLabel(task.status),
      actions: binding?.actions ?? [],
    }
  }),
)
const senseCategoryCounts = computed(() =>
  senseTaskTabs.map((label) => {
    const rows = senseTaskRows.value.filter((task) => getSenseTaskCategory(task.typeName) === label)
    const running = rows.filter(isRunningSenseTask).length
    return {
      label,
      count: `${running}/${rows.length}`,
    }
  }),
)
const senseListSummary = computed(() =>
  senseTaskRows.value.filter((task) => getSenseTaskCategory(task.typeName) === activeSenseCategory.value),
)
const hasSenseTasks = computed(() => senseListSummary.value.length > 0)
const senseTaskEmptyText = computed(() =>
  useBackendPageView.value ? sensorPageView.value.emptyText || '暂无感知任务' : '暂无感知任务',
)

const resultView = computed(() => activeSensorResultView.value)
const runtimeMapFrame = ref<SumoRuntimeFrame | null>(null)
const activeResultMode = computed(() => resultView.value?.mode ?? 'roadnet')
const resultSceneName = computed(() => resultView.value?.sceneName ?? activeSenseTask.value?.sceneName ?? activeScene.value?.name ?? '当前场景')
const resultObjects = computed(() => resultView.value?.objects ?? [])
const resultEvents = computed(() => resultView.value?.events ?? [])
const resultStates = computed(() => resultView.value?.states ?? [])
const resultObjectStats = computed(() => resultView.value?.objectStats ?? [])
const resultStateStats = computed(() => resultView.value?.stateStats ?? [])
const resultObjectChips = computed(() =>
  resultObjectStats.value.length ? resultObjectStats.value : resultObjects.value.slice(0, 6).map(formatObjectChip),
)
const resultEventChips = computed(() => resultEvents.value.slice(0, 6).map(formatEventChip))
const resultStateChips = computed(() =>
  resultStateStats.value.length ? resultStateStats.value : resultStates.value.slice(0, 6).map(formatStateChip),
)
const resultCameraUrl = computed(() => resolvePerceptionAssetUrl(resultView.value?.media.cameraUrl))
const resultBevUrl = computed(() => resolvePerceptionAssetUrl(resultView.value?.media.bevUrl))
const resultCameraIsVideo = computed(() => resultView.value?.media.cameraType === 'video' || isVideoAsset(resultCameraUrl.value))
const resultBevIsVideo = computed(() => resultView.value?.media.bevType === 'video' || isVideoAsset(resultBevUrl.value))
const resultCameraTitle = computed(() => resultView.value?.cameraTitle ?? '图像')
const cachedRuntimeMapConfig = ref<{ sceneId: number; config: ControlRuntimeMapConfig } | null>(null)
const resultMapConfig = computed(() => {
  const direct = resultView.value?.mapConfig
  if (direct) return direct
  const sceneId = activeSenseTask.value?.sceneId
  const cached = cachedRuntimeMapConfig.value
  if (cached && cached.sceneId === sceneId) return cached.config
  return null
})
const resultMapSubtitle = computed(() => {
  const simTime = runtimeMapFrame.value?.simTimeS
  return `${resultSceneName.value} · ${typeof simTime === 'number' ? `仿真 ${simTime.toFixed(1)}s` : '等待实时帧'}`
})
const resultPanelTitle = computed(() => resultView.value?.panelTitle ?? 'BEV')
const resultSummary = computed(() => activePerceptionError.value || resultView.value?.summary || '选择任务后查看结果')
const resultBadges = computed(() => resultView.value?.badges ?? [])
const isObjectResult = computed(() => activeResultMode.value === 'object')
const isEventResult = computed(() => activeResultMode.value === 'event')
const isStateResult = computed(() => activeResultMode.value === 'state')
const isSumoResult = computed(
  () =>
    resultCameraTitle.value.includes('SUMO') ||
    resultSummary.value.includes('SUMO') ||
    resultBadges.value.some((item) => item.includes('SUMO')),
)
const showSumoVehicleTable = computed(() => isObjectResult.value && isSumoResult.value)
const showSumoStateTable = computed(() => isStateResult.value && isSumoResult.value)
const showSumoEventTable = computed(() => isEventResult.value && isSumoResult.value)
const showSumoTablePanel = computed(
  () => showSumoVehicleTable.value || showSumoStateTable.value || showSumoEventTable.value,
)
const shouldRefreshSumoResult = computed(() => {
  const task = activeSenseTask.value
  if (!task) return false
  if (task.status !== 'running') return false
  const text = [
    task.algoKey,
    task.algoName,
    task.dataSummary,
    resultCameraTitle.value,
    resultSummary.value,
    ...resultBadges.value,
  ]
    .join(' ')
    .toLowerCase()
  return text.includes('sumo')
})
const resultVehicleRows = computed(() =>
  resultObjects.value.map((item) => ({
    id: item.id || item.label || '车辆',
    lane: item.laneId || item.edgeId || '-',
    position: formatVehiclePosition(item),
    speed: formatVehicleSpeed(item),
    heading: formatVehicleHeading(item),
    timestamp: formatSimTime(item.simTimeS ?? item.timestamp),
  })),
)
const resultStateRows = computed(() =>
  resultStates.value.map((item) => ({
    id: item.id || item.laneId || item.label || 'lane-state',
    lane: item.laneId || item.label || '-',
    queueCount: formatCount(item.queueVehicleCount, '辆'),
    queueLength: formatMeters(item.queueLengthM),
    stopped: formatCount(item.stoppedVehicleCount, '辆'),
    speed: formatVehicleSpeed({ speedKph: item.averageSpeedKph }),
    runState: item.runState || '运行',
    frontVehicles: item.frontQueueVehicles?.length ? item.frontQueueVehicles.join(' / ') : '-',
  })),
)
const resultEventRows = computed(() =>
  resultEvents.value.map((item) => ({
    id: item.id || `${item.type ?? 'event'}-${item.eventTime ?? item.label}`,
    label: item.fieldLabel || item.label || item.type || '事件',
    bus: item.busId || '-',
    station: item.stationName || item.stationId || '-',
    time: formatEventMoment(item),
  })),
)
const resultPanelKindLabel = computed(() => {
  if (showSumoVehicleTable.value) return '车辆表'
  if (showSumoStateTable.value) return '状态表'
  if (showSumoEventTable.value) return '事件表'
  return 'BEV'
})
const resultPanelReadyLabel = computed(() => {
  if (showSumoVehicleTable.value) return resultVehicleRows.value.length ? '已生成' : '-'
  if (showSumoStateTable.value) return resultStateRows.value.length ? '已生成' : '-'
  if (showSumoEventTable.value) return resultEventRows.value.length ? '已生成' : '-'
  return resultBevUrl.value ? '已生成' : '-'
})

function getStatusLabel(status: string) {
  if (status === 'done') return '已完成'
  if (status === 'queued') return '排队中'
  if (status === 'running') return '运行中'
  return '待运行'
}

function isRunningSenseTask(task: { status?: string; statusLabel?: string }) {
  return task.status === 'running' || task.statusLabel === '运行中'
}

function isVideoAsset(value: string) {
  return /\.(mp4|webm|ogg)(\?|#|$)/i.test(value)
}

function getSenseTaskCategory(typeName: string) {
  if (typeName.includes('状态')) return '状态感知'
  if (typeName.includes('事件')) return '事件感知'
  return '对象感知'
}

function formatNumber(value: unknown, digits = 1) {
  const numeric = Number(value)
  return Number.isFinite(numeric) ? numeric.toFixed(digits) : ''
}

function formatCount(value: unknown, unit: string) {
  const numeric = Number(value)
  return Number.isFinite(numeric) ? `${numeric}${unit}` : '-'
}

function formatMeters(value: unknown) {
  const distance = formatNumber(value)
  return distance ? `${distance}m` : '-'
}

function formatVehiclePosition(item: {
  positionM?: number
  lanePositionM?: number
  center?: { x?: number; y?: number }
  edgeId?: string
  laneId?: string
}) {
  const distance = formatNumber(item.positionM ?? item.lanePositionM)
  if (distance) return `${item.laneId || item.edgeId || 'lane'} · ${distance}m`
  const x = formatNumber(item.center?.x)
  const y = formatNumber(item.center?.y)
  return x && y ? `x ${x} · y ${y}` : '-'
}

function formatVehicleSpeed(item: { speedKph?: number; speedMps?: number }) {
  const speedKph = item.speedKph ?? (typeof item.speedMps === 'number' ? item.speedMps * 3.6 : undefined)
  const speed = formatNumber(speedKph)
  return speed ? `${speed} km/h` : '-'
}

function formatVehicleHeading(item: { headingDeg?: number }) {
  const heading = formatNumber(item.headingDeg)
  return heading ? `${heading}°` : '-'
}

function formatSimTime(value: unknown) {
  const numeric = Number(value)
  if (!Number.isFinite(numeric)) return '-'
  if (numeric > 1000000000) return formatEventTime(numeric)
  return `${numeric.toFixed(1)}s`
}

function formatEventTime(value: unknown) {
  const numeric = Number(value)
  if (!Number.isFinite(numeric) || numeric <= 0) return ''
  return new Date(numeric).toLocaleTimeString('zh-CN', { hour12: false })
}

function formatEventMoment(item: { eventTime?: number; simTimeS?: number }) {
  const sim = formatSimTime(item.simTimeS)
  if (sim !== '-') return sim
  return '-'
}

function formatObjectChip(item: { id: string; label?: string; speedKph?: number; headingDeg?: number; laneId?: string; distanceToJ9StopLineM?: number }) {
  const parts = [item.id || item.label || '车辆']
  const speed = formatNumber(item.speedKph)
  const heading = formatNumber(item.headingDeg)
  const distance = formatNumber(item.distanceToJ9StopLineM)
  if (speed) parts.push(`${speed}km/h`)
  if (heading) parts.push(`航向${heading}`)
  if (item.laneId) parts.push(item.laneId)
  if (distance) parts.push(`距J9 ${distance}m`)
  return parts.join(' · ')
}

function formatEventChip(item: { label: string; fieldLabel?: string; eventTime?: number; stationName?: string; stationId?: string; simTimeS?: number }) {
  const parts = [item.fieldLabel || item.label]
  const sim = formatSimTime(item.simTimeS)
  if (sim !== '-') parts.push(sim)
  if (item.stationName || item.stationId) parts.push(item.stationName || item.stationId || '')
  return parts.join(' · ')
}

function formatStateChip(item: { label: string; laneId?: string; queueVehicleCount?: number; queueLengthM?: number; runState?: string }) {
  const queueLength = formatNumber(item.queueLengthM)
  return `${item.laneId || item.label} · 排队${item.queueVehicleCount ?? '-'}辆 · ${queueLength || '-'}m · ${item.runState ?? '运行'}`
}

function runTask(taskId: number) {
  return store.startSenseTask(taskId)
}

function actionButtonClass(actionKey: string) {
  return actionKey === 'stop' ? 'sense-task-btn stop' : 'sense-task-btn run'
}

function stopTask(taskId: number) {
  return store.stopSenseTask(taskId)
}

function focusTaskScene(sceneId: number | null | undefined) {
  if (typeof sceneId === 'number') {
    store.setActiveScene(sceneId)
  }
}

function browseTask(taskId: number, sceneId: number | null | undefined) {
  focusTaskScene(sceneId)
  store.setActiveSenseTask(taskId)
  store.setSideCollapsed('sense', 'left', true)
  if (['running', 'done'].includes(activeSenseTask.value?.status ?? '')) {
    void store.ensureSenseTaskResult(taskId, true)
  }
}

function showRoadnet(taskId: number, sceneId: number | null | undefined) {
  focusTaskScene(sceneId)
  store.setActiveSenseTask(taskId)
  if (['running', 'done'].includes(activeSenseTask.value?.status ?? '')) {
    void store.ensureSenseTaskResult(taskId, true)
  }
}

function handleRunTask(taskId: number, sceneId: number | null | undefined) {
  focusTaskScene(sceneId)
  store.setActiveSenseTask(taskId)
  return runTask(taskId)
}

function handleStopTask(taskId: number, sceneId: number | null | undefined) {
  focusTaskScene(sceneId)
  store.setActiveSenseTask(taskId)
  return stopTask(taskId)
}

function deleteTask(taskId: number, name: string) {
  if (!window.confirm(`删除感知任务「${name}」？`)) return
  void store.removeTask('sense', taskId)
}

function handleRuntimeMapFrame(frame: SumoRuntimeFrame) {
  if (frame.sceneId !== activeSenseTask.value?.sceneId) return
  runtimeMapFrame.value = frame
}

async function refreshActiveSumoResultFrame() {
  const taskId = activeSenseTask.value?.id
  if (!taskId || !shouldRefreshSumoResult.value || document.hidden) return
  await store.ensureSenseTaskResult(taskId, true)
}

function handleSumoResultVisibilityChange() {
  if (!document.hidden) void refreshActiveSumoResultFrame()
}

watch(
  senseTaskRows,
  (tasks) => {
    if (!tasks.length) {
      store.setActiveSenseTask(null)
      return
    }

    if (!store.activeSenseTaskId || !tasks.some((task) => task.id === store.activeSenseTaskId)) {
      store.setActiveSenseTask(tasks[0]?.id ?? null)
    }
  },
  { immediate: true },
)

watch(
  () => activeSenseTask.value?.id,
  () => {
    const task = activeSenseTask.value
    if (!task) return
    const category = getSenseTaskCategory(task.typeName)
    if (activeSenseCategory.value !== category) {
      activeSenseCategory.value = category
    }
  },
  { immediate: true },
)

watch(
  () => activeSenseTask.value?.sceneId,
  (sceneId) => {
    runtimeMapFrame.value = null
    if (cachedRuntimeMapConfig.value?.sceneId !== sceneId) cachedRuntimeMapConfig.value = null
  },
)

watch(
  () => resultView.value?.mapConfig,
  (config) => {
    const sceneId = activeSenseTask.value?.sceneId
    if (config && typeof sceneId === 'number') cachedRuntimeMapConfig.value = { sceneId, config }
  },
  { immediate: true },
)

onMounted(() => {
  document.addEventListener('visibilitychange', handleSumoResultVisibilityChange)
})

onBeforeUnmount(() => {
  document.removeEventListener('visibilitychange', handleSumoResultVisibilityChange)
})

watch(
  senseTaskRows,
  (tasks) => {
    if (!tasks.some((task) => getSenseTaskCategory(task.typeName) === activeSenseCategory.value)) {
      activeSenseCategory.value =
        senseTaskTabs.find((label) => tasks.some((task) => getSenseTaskCategory(task.typeName) === label)) ?? '对象感知'
    }
  },
  { immediate: true },
)
</script>

<template>
  <MonitorShell page-key="sense" left-cap="感知任务" right-cap="感知结果" hide-right>
    <template #stage>
        <div class="monitor-stage">
        <div class="sense-result-stage control-result-stage">
            <div class="sense-result-shell control-result-shell">
              <div class="sense-result-header">
                <div>
                  <strong>{{ activeSenseTask?.typeName ?? '感知结果' }}</strong>
                  <span>{{ resultSummary }}</span>
                </div>
                <div class="control-result-status">
                  <span>{{ resultSceneName }}</span>
                  <span>{{ activeSenseTask?.algoName ?? '未选择感知算法' }}</span>
                </div>
              </div>

              <div v-if="senseListSummary.length > 1" class="sense-result-tabs" aria-label="感知任务切换">
                <button
                  v-for="(task, index) in senseListSummary"
                  :key="task.id"
                  type="button"
                  :class="{ active: store.activeSenseTaskId === task.id }"
                  @click="browseTask(task.id, task.sceneId)"
                >
                  <strong>任务{{ index + 1 }} · {{ task.typeName }}</strong>
                  <span>{{ task.sceneLabel }} · {{ task.algoName }}</span>
                </button>
              </div>

              <div class="sense-result-grid control-result-grid" :class="`mode-${activeResultMode}`">
                <SumoRuntimeMap
                  v-if="resultMapConfig"
                  :scene-id="activeSenseTask?.sceneId"
                  :running="shouldRefreshSumoResult"
                  :map-config="resultMapConfig"
                  :fallback-url="resultCameraUrl"
                  :title="resultCameraTitle"
                  :subtitle="resultMapSubtitle"
                  @frame="handleRuntimeMapFrame"
                />
                <article v-else class="sense-visual-card camera control-simulation-card">
                  <div class="sense-visual-card-head">
                    <strong>{{ resultCameraTitle }}</strong>
                    <span>{{ resultSceneName }}</span>
                  </div>
                  <div class="sense-visual-media control-simulation-media">
                    <video
                      v-if="resultCameraUrl && resultCameraIsVideo"
                      :src="resultCameraUrl"
                      autoplay
                      muted
                      loop
                      playsinline
                      controls
                    ></video>
                    <img v-else-if="resultCameraUrl" :src="resultCameraUrl" :alt="resultCameraTitle" />
                    <div v-else class="sense-result-empty">
                      <strong>暂无图像帧</strong>
                      <span>{{ resultSummary }}</span>
                    </div>
                  </div>
                </article>

                <div class="control-result-panel">
                  <article class="sense-visual-card panel">
                    <div class="sense-visual-card-head">
                      <strong>{{ resultPanelTitle }}</strong>
                      <span>{{ activeSenseTask?.algoName ?? '结果面板' }}</span>
                    </div>

                    <div class="sense-visual-media bev" :class="{ table: showSumoTablePanel }">
                    <div v-if="showSumoVehicleTable" class="sense-vehicle-table-wrap">
                      <div class="sense-vehicle-table-title">
                        <strong>当前在网公交</strong>
                        <span>{{ resultVehicleRows.length }} 辆</span>
                      </div>
                      <div v-if="resultVehicleRows.length" class="sense-vehicle-table">
                        <div class="sense-vehicle-row head">
                          <span>车辆ID</span>
                          <span>位置</span>
                          <span>速度</span>
                          <span>朝向</span>
                        </div>
                        <div v-for="item in resultVehicleRows" :key="item.id" class="sense-vehicle-row">
                          <strong>{{ item.id }}</strong>
                          <span>{{ item.position }}</span>
                          <span>{{ item.speed }}</span>
                          <span>{{ item.heading }}</span>
                        </div>
                      </div>
                      <div v-else class="sense-result-empty">
                        <strong>暂无在网目标公交</strong>
                        <span>{{ resultSummary }}</span>
                      </div>
                    </div>
                    <div v-else-if="showSumoStateTable" class="sense-vehicle-table-wrap">
                      <div class="sense-vehicle-table-title">
                        <strong>当前车道状态</strong>
                        <span>{{ resultStateRows.length }} 条</span>
                      </div>
                      <div v-if="resultStateRows.length" class="sense-vehicle-table">
                        <div class="sense-vehicle-row sense-state-row head">
                          <span>车道</span>
                          <span>排队数</span>
                          <span>排队长度</span>
                          <span>停车数</span>
                          <span>平均速度</span>
                          <span>状态</span>
                        </div>
                        <div v-for="item in resultStateRows" :key="item.id" class="sense-vehicle-row sense-state-row">
                          <strong>{{ item.lane }}</strong>
                          <span>{{ item.queueCount }}</span>
                          <span>{{ item.queueLength }}</span>
                          <span>{{ item.stopped }}</span>
                          <span>{{ item.speed }}</span>
                          <span>{{ item.runState }}</span>
                        </div>
                      </div>
                      <div v-else class="sense-result-empty">
                        <strong>暂无车道状态</strong>
                        <span>{{ resultSummary }}</span>
                      </div>
                    </div>
                    <div v-else-if="showSumoEventTable" class="sense-vehicle-table-wrap">
                      <div class="sense-vehicle-table-title">
                        <strong>当前虚拟站事件</strong>
                        <span>{{ resultEventRows.length }} 条</span>
                      </div>
                      <p class="sense-event-time-note">本轮仿真时刻：当前 SUMO cycle 从 0s 开始计时。</p>
                      <div v-if="resultEventRows.length" class="sense-vehicle-table">
                        <div class="sense-vehicle-row sense-event-row head">
                          <span>事件</span>
                          <span>车辆</span>
                          <span>虚拟站</span>
                          <span>本轮仿真时刻</span>
                        </div>
                        <div v-for="item in resultEventRows" :key="item.id" class="sense-vehicle-row sense-event-row">
                          <strong>{{ item.label }}</strong>
                          <span>{{ item.bus }}</span>
                          <span>{{ item.station }}</span>
                          <span>{{ item.time }}</span>
                        </div>
                      </div>
                      <div v-else class="sense-result-empty">
                        <strong>暂无虚拟站事件</strong>
                        <span>{{ resultSummary }}</span>
                      </div>
                    </div>
                    <video
                      v-else-if="resultBevUrl && resultBevIsVideo"
                      :src="resultBevUrl"
                      autoplay
                      muted
                      loop
                      playsinline
                      controls
                    ></video>
                    <img v-else-if="resultBevUrl" :src="resultBevUrl" :alt="resultPanelTitle" />
                    <div v-else class="sense-result-empty">
                      <strong>暂无结果帧</strong>
                      <span>{{ resultSummary }}</span>
                    </div>
                    </div>
                  </article>
                </div>
              </div>

              <div class="sense-result-insight-grid" :class="`mode-${activeResultMode}`">
                <article v-if="isObjectResult" class="sense-result-insight">
                  <strong>对象</strong>
                  <span>{{ resultObjects.length }} 个</span>
                  <div v-if="resultObjects.length" class="sense-result-list">
                    <span v-for="item in resultObjectChips" :key="item">
                      {{ item }}
                    </span>
                  </div>
                  <small v-else>暂无对象图层</small>
                </article>
                <article v-if="isEventResult" class="sense-result-insight">
                  <strong>事件</strong>
                  <span>{{ resultEvents.length }} 个</span>
                  <div v-if="resultEvents.length" class="sense-result-list">
                    <span v-for="item in resultEventChips" :key="item">
                      {{ item }}
                    </span>
                  </div>
                  <small v-else>暂无事件</small>
                </article>
                <article v-if="isStateResult" class="sense-result-insight">
                  <strong>状态</strong>
                  <span>{{ resultStates.length }} 条</span>
                  <div v-if="resultStates.length" class="sense-result-list">
                    <span v-for="item in resultStateChips" :key="item">
                      {{ item }}
                    </span>
                  </div>
                  <small v-else>暂无状态</small>
                </article>
              </div>

              <div class="sense-result-footer">
                <span v-for="item in footerItems" :key="item">{{ item }}</span>
                <span v-for="item in resultBadges" :key="item">{{ item }}</span>
              </div>
            </div>
          </div>
        </div>
    </template>

    <template #left>
      <div class="section-card sense-task-panel">
        <label class="task-scene-selector">
          <span>当前场景</span>
          <select :value="store.activeSceneId ?? ''" @change="store.setActiveScene(Number(($event.target as HTMLSelectElement).value))">
            <option v-for="scene in store.taskDraftSceneOptions" :key="scene.id" :value="scene.id">{{ scene.name }}</option>
          </select>
        </label>
        <div class="sense-task-panel-head">
          <div class="panel-count-title">
            <strong>{{ senseTaskRows.length }}</strong>
            <span>项</span>
          </div>
          <button class="sense-task-add" type="button" @click="store.openModal('sense')">新增任务</button>
        </div>
        <div class="sense-category-tabs" aria-label="感知任务类型">
          <button
            v-for="item in senseCategoryCounts"
            :key="item.label"
            type="button"
            :class="{ active: activeSenseCategory === item.label }"
            @click="activeSenseCategory = item.label"
          >
            <strong>{{ item.label }}</strong>
            <span>{{ item.count }}</span>
          </button>
        </div>
        <div v-if="hasSenseTasks" class="sense-task-list">
          <article v-for="(task, index) in senseListSummary" :key="task.id" class="sense-task-item">
            <button
              class="sense-task-main"
              type="button"
              :class="{ active: store.activeSenseTaskId === task.id }"
              @click="showRoadnet(task.id, task.sceneId)"
            >
              <strong>任务{{ index + 1 }} · {{ task.typeName }}</strong>
              <span>{{ task.algoName }}</span>
              <small>{{ task.sceneLabel }}</small>
            </button>
            <div class="sense-task-actions">
              <span class="status-chip" :class="task.status">{{ task.statusLabel }}</span>
              <button
                v-for="action in task.actions"
                :key="`${task.id}-${action.key}`"
                :class="actionButtonClass(action.key)"
                type="button"
                :disabled="!action.enabled"
                :title="action.disabledReason"
                @click="
                  action.key === 'start' ? handleRunTask(task.id, task.sceneId) : handleStopTask(task.id, task.sceneId)
                "
              >
                {{ action.label }}
              </button>
              <button class="sense-task-browse" type="button" @click="browseTask(task.id, task.sceneId)">结果</button>
              <button class="sense-task-btn delete" type="button" @click="deleteTask(task.id, task.typeName)">删除</button>
            </div>
          </article>
        </div>
        <div v-else class="sense-task-empty">{{ senseTaskEmptyText }}</div>
      </div>
    </template>

    <template #right>
      <div class="section-card sense-runtime-card">
        <div class="section-title scene-section-title-row">
          <span>运行指标</span>
          <small>{{ resultSummary }}</small>
        </div>
        <div class="sense-runtime-grid">
          <article>
            <span>任务</span>
            <strong>{{ sensorPageView.readiness.runningSenseTaskCount ?? activeSceneRuntimeContext.readiness.runningSenseTaskCount }}</strong>
          </article>
          <article>
            <span>设备</span>
            <strong>
              {{
                sensorPageView.readiness.connectedDeviceCount ?? activeSceneRuntimeContext.readiness.connectedDeviceCount
              }}/{{ sensorPageView.readiness.deviceCount ?? activeSceneRuntimeContext.readiness.deviceCount }}
            </strong>
          </article>
          <article>
            <span>可运行</span>
            <strong>{{ sensorPageView.readiness.runnableSenseTaskCount ?? activeSceneRuntimeContext.readiness.runnableSenseTaskCount }}</strong>
          </article>
          <article v-if="isObjectResult">
            <span>对象</span>
            <strong>{{ resultObjects.length }}</strong>
          </article>
          <article v-if="isEventResult">
            <span>事件</span>
            <strong>{{ resultEvents.length }}</strong>
          </article>
          <article v-if="isStateResult">
            <span>状态</span>
            <strong>{{ resultStates.length }}</strong>
          </article>
        </div>
      </div>

      <div class="section-card sense-runtime-card">
        <div class="section-title scene-section-title-row">
          <span>当前结果</span>
          <small>{{ activeSenseTask?.status ?? 'ready' }}</small>
        </div>
        <div class="sense-runtime-lines">
          <div>
            <span>场景</span>
            <strong>{{ resultSceneName }}</strong>
          </div>
          <div>
            <span>图像</span>
            <strong>{{ resultCameraUrl ? '已生成' : '-' }}</strong>
          </div>
          <div>
            <span>{{ resultPanelKindLabel }}</span>
            <strong>{{ resultPanelReadyLabel }}</strong>
          </div>
        </div>
      </div>

      <div class="section-card sense-runtime-card">
        <div class="section-title scene-section-title-row">
          <span>结果标签</span>
          <small>{{ resultBadges.length }} 项</small>
        </div>
        <div v-if="resultBadges.length" class="sense-runtime-signal-list">
          <article v-for="item in resultBadges" :key="item">
            <strong>{{ item }}</strong>
            <span>ResultStore</span>
            <small>view</small>
          </article>
        </div>
        <div v-else class="sense-task-empty">暂无标签</div>
      </div>
    </template>
  </MonitorShell>
</template>
