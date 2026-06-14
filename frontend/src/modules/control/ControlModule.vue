<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import MonitorShell from '../../components/MonitorShell.vue'
import StageCanvas from '../../stage/StageCanvas.vue'
import { signalConfig } from '../../data/monitorData'
import { liveSignalEvents, liveSignalFrames, liveSignalRun, type LiveLampColor } from '../../data/liveSignalData'
import { useMonitorStore } from '../../stores/monitor'
import ControlSignalPanel from './ControlSignalPanel.vue'
import ControlStageOverlay from './ControlStageOverlay.vue'
import ControlTaskWorkbench from './ControlTaskWorkbench.vue'
import {
  controlEffectCandidates,
  controlStagePoints,
  getControlTaskFeatures,
  type ControlFeatureKey,
} from './controlEffectData'

const store = useMonitorStore()
const { currentPhase, filteredControlTasks } = storeToRefs(store)
const liveFrameIndex = ref(0)
const activeControlTaskId = ref<number | null>(filteredControlTasks.value[0]?.id ?? null)
const activeControlFeatureKey = ref<ControlFeatureKey>('chain')
let liveTimer: number | null = null

const currentLiveFrame = computed(() => liveSignalFrames[liveFrameIndex.value] ?? liveSignalFrames[0])
const activeControlTask = computed(
  () => filteredControlTasks.value.find((task) => task.id === activeControlTaskId.value) ?? filteredControlTasks.value[0] ?? null,
)
const activeControlFeatures = computed(() => getControlTaskFeatures(activeControlTask.value))
const activeControlFeature = computed(
  () =>
    activeControlFeatures.value.find((feature) => feature.key === activeControlFeatureKey.value) ??
    activeControlFeatures.value[0],
)
const activeControlStagePoints = computed(
  () => controlStagePoints[activeControlFeature.value.stageMode] ?? controlStagePoints.chain,
)

const signalHeads = computed(() =>
  signalConfig.map((item) => ({
    label: item.label,
    state:
      currentLiveFrame.value.phase && item.phases[currentLiveFrame.value.phase] === 'g'
        ? lampToSignalState(currentLiveFrame.value.lamp)
        : 'r',
  })),
)

const livePhaseLabel = computed(() => {
  const frame = currentLiveFrame.value
  if (!frame.phase) return '无运行相位'
  return `实测相位 ${frame.phase} · ${frame.elapsed ?? '-'}s / ${frame.total ?? '-'}s · 剩余 ${frame.remaining ?? '-'}s`
})
const liveLampLabel = computed(() => getLampLabel(currentLiveFrame.value.lamp))
const liveSummaryRows = computed(() => [
  { label: '实测来源', value: liveSignalRun.source, note: `${liveSignalRun.device} · ${liveSignalRun.peer}` },
  {
    label: '目标控制',
    value: `相位 ${liveSignalRun.targetPhase} 绿延 ${liveSignalRun.requestedSeconds}s`,
    note: `触发阈值 remaining<=${liveSignalRun.triggerRemaining}s`,
  },
  {
    label: '反馈状态',
    value: 'accepted_pending / duration=0',
    note: `request_id ${liveSignalRun.requestId}`,
  },
  { label: '验证结果', value: liveSignalRun.result, note: `${liveSignalRun.verifyWindow}s 验证窗口` },
])

function getStatusLabel(status: string) {
  if (status === 'done') return '已完成'
  if (status === 'running') return '运行中'
  return '待运行'
}

function lampToSignalState(lamp: LiveLampColor): 'r' | 'g' | 'y' {
  if (lamp === 'yellow') return 'y'
  if (lamp === 'green') return 'g'
  return 'r'
}

function getLampLabel(lamp: LiveLampColor) {
  if (lamp === 'green') return '绿灯'
  if (lamp === 'yellow') return '黄灯'
  return '灭灯/空相位'
}

function deleteTask(taskId: number, name: string) {
  if (!window.confirm(`删除控制任务「${name}」？`)) return
  void store.removeTask('control', taskId)
}

function selectTaskFeature(taskId: number, featureKey: ControlFeatureKey) {
  activeControlTaskId.value = taskId
  const task = filteredControlTasks.value.find((item) => item.id === taskId)
  const features = getControlTaskFeatures(task)
  activeControlFeatureKey.value = features.some((feature) => feature.key === featureKey) ? featureKey : features[0].key
}

function setLiveFrameIndex(index: number) {
  liveFrameIndex.value = index
}

onMounted(() => {
  liveTimer = window.setInterval(() => {
    liveFrameIndex.value = (liveFrameIndex.value + 1) % liveSignalFrames.length
  }, 1600)
})

onBeforeUnmount(() => {
  if (liveTimer !== null) {
    window.clearInterval(liveTimer)
  }
})

watch(
  filteredControlTasks,
  (tasks) => {
    const nextTask = tasks.find((task) => task.id === activeControlTaskId.value) ?? tasks[0] ?? null
    activeControlTaskId.value = nextTask?.id ?? null
    const features = getControlTaskFeatures(nextTask)
    if (!features.some((feature) => feature.key === activeControlFeatureKey.value)) {
      activeControlFeatureKey.value = features[0].key
    }
  },
  { immediate: true },
)
</script>

<template>
  <MonitorShell page-key="control" left-cap="控制任务" right-cap="信号控制">
    <template #stage>
      <div class="monitor-stage">
        <StageCanvas mode="control" />
        <ControlStageOverlay
          :task="activeControlTask"
          :feature="activeControlFeature"
          :points="activeControlStagePoints"
        />
        <div class="stage-caption stage-caption-control">
          <strong>{{ activeControlFeature.label }}</strong>
          <span>{{ activeControlTask?.typeName ?? '控制任务' }} · {{ activeControlTask?.algoName ?? '未选择算法' }}</span>
        </div>
        <div class="stage-footer">
          <span>当前相位 {{ currentPhase }}</span>
          <span>完成任务 {{ filteredControlTasks.filter((task) => task.status === 'done').length }}</span>
          <span>绿延请求 {{ liveSignalRun.requestedSeconds }}s</span>
        </div>
      </div>
    </template>

    <template #left>
      <ControlTaskWorkbench
        :tasks="filteredControlTasks"
        :active-task-id="activeControlTaskId"
        :active-feature-key="activeControlFeatureKey"
        :get-status-label="getStatusLabel"
        @select-task-feature="selectTaskFeature"
        @delete-task="deleteTask"
        @add-task="store.openModal('control')"
      />
    </template>

    <template #right>
      <ControlSignalPanel
        :feature="activeControlFeature"
        :current-frame="currentLiveFrame"
        :lamp-label="liveLampLabel"
        :phase-label="livePhaseLabel"
        :signal-heads="signalHeads"
        :frames="liveSignalFrames"
        :frame-index="liveFrameIndex"
        :summary-rows="liveSummaryRows"
        :candidates="controlEffectCandidates"
        :events="liveSignalEvents"
        @set-frame="setLiveFrameIndex"
      />
    </template>
  </MonitorShell>
</template>
