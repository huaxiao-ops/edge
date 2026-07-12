<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted } from 'vue'
import { storeToRefs } from 'pinia'
import MonitorShell from '../../components/MonitorShell.vue'
import { useMonitorStore } from '../../stores/monitor'
import ControlSignalPanel from './ControlSignalPanel.vue'
import ControlSimulationViewer from './ControlSimulationViewer.vue'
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
const CONTROL_REPLAY_REFRESH_MS = 2000

const stationControl = computed(() => activeControlTaskView.value?.stationControl ?? null)
const sectionControl = computed(() => activeControlTaskView.value?.sectionControl ?? null)
const priorityControl = computed(() => {
  if (stationControl.value && Object.keys(stationControl.value).length > 0) {
    return stationControl.value
  }
  if (sectionControl.value && Object.keys(sectionControl.value).length > 0) {
    return sectionControl.value
  }
  return null
})
const priorityControlKind = computed<'station' | 'section' | 'generic'>(() => {
  if (stationControl.value && Object.keys(stationControl.value).length > 0) return 'station'
  if (sectionControl.value && Object.keys(sectionControl.value).length > 0) return 'section'
  const typeName = activeControlTask.value?.typeName ?? ''
  if (typeName.includes('进出站')) return 'station'
  if (typeName.includes('区段')) return 'section'
  return 'generic'
})
const controlPlaybackRunning = computed(
  () => activeControlTask.value?.status === 'running' && activeControlTaskView.value?.runtime.status === 'running',
)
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

function deleteTask(taskId: number, name: string) {
  if (!window.confirm(`删除控制任务「${name}」？`)) return
  void store.removeTask('control', taskId)
}

onMounted(async () => {
  await store.refreshControlView()
  liveTimer = window.setInterval(() => {
    void store.refreshControlView()
  }, CONTROL_REPLAY_REFRESH_MS)
})

onBeforeUnmount(() => {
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
              </div>
            </div>

            <div class="sense-result-grid control-result-grid">
              <ControlSimulationViewer
                :control="priorityControl"
                :control-kind="priorityControlKind"
                :fallback-source="controlPageView.stage.syncLabel"
                :running="controlPlaybackRunning"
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
