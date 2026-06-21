<script setup lang="ts">
import { onBeforeUnmount, onMounted } from 'vue'
import { storeToRefs } from 'pinia'
import MonitorShell from '../../components/MonitorShell.vue'
import StageCanvas from '../../stage/StageCanvas.vue'
import { useMonitorStore } from '../../stores/monitor'
import ControlSignalPanel from './ControlSignalPanel.vue'
import ControlStageOverlay from './ControlStageOverlay.vue'
import ControlTaskWorkbench from './ControlTaskWorkbench.vue'

const store = useMonitorStore()
const {
  currentPhase,
  controlTaskBusy,
  signalStatusError,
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
  activeControlStagePoints,
  activeControlEvents,
} = storeToRefs(store)
let liveTimer: number | null = null

function deleteTask(taskId: number, name: string) {
  if (!window.confirm(`删除控制任务「${name}」？`)) return
  void store.removeTask('control', taskId)
}

onMounted(async () => {
  await store.refreshControlView()
  liveTimer = window.setInterval(() => {
    void store.refreshControlView()
  }, 1600)
})

onBeforeUnmount(() => {
  if (liveTimer !== null) {
    window.clearInterval(liveTimer)
  }
})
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
          <span>{{ signalStatusError ? `灯态接口异常 ${signalStatusError}` : controlPageView.stage.syncLabel }}</span>
          <span v-for="stat in controlPageView.stage.footerStats" :key="stat.key">{{ stat.label }} {{ stat.value }}</span>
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
        @select-task-feature="store.selectControlTaskFeature"
        @start-task="store.startControlTask"
        @complete-task="store.completeControlTask"
        @stop-task="store.stopControlTask"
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
        :candidates="controlPageView.candidates"
        :events="activeControlEvents"
        @set-frame="store.setLiveFrameIndex"
      />
    </template>
  </MonitorShell>
</template>
