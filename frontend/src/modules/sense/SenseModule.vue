<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import MonitorShell from '../../components/MonitorShell.vue'
import MapStage from '../../stage/MapStage.vue'
import { useMonitorStore } from '../../stores/monitor'
import { resolvePerceptionAssetUrl } from '../../lib/perceptionApi'

const senseTaskTabs = ['对象感知', '状态感知', '事件感知'] as const

const store = useMonitorStore()
const {
  activeScene,
  activeSenseHotspot,
  activeSenseProfile,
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

const stageTitle = computed(() => {
  if (store.workspaceMode === 'remote' && sensorPageView.value.stageTitle) {
    return sensorPageView.value.stageTitle
  }
  if (store.collapsed.sense.left) {
    return activeSenseTask.value?.typeName ?? activeScene.value?.name ?? '可视化窗口'
  }

  return activeScene.value?.name ?? activeSenseProfile.value?.title ?? activeSenseHotspot.value?.name ?? '场景路网感知'
})

const stageSubtitle = computed(() => {
  if (store.workspaceMode === 'remote' && sensorPageView.value.stageSubtitle) {
    return sensorPageView.value.stageSubtitle
  }
  if (store.collapsed.sense.left) {
    const task = activeSenseTask.value
    if (!task) return '选择任务后查看结果'
    return `${task.algoName} · ${task.parameterSummary ?? '参数待配置'} · ${task.dataSummary ?? '数据待接入'}`
  }

  if (activeSenseProfile.value) {
    return `${activeSenseProfile.value.overview.hotspotCount} 个重点路口 · ${activeSenseProfile.value.overview.signalCount} 处信控路口 · ${activeSenseProfile.value.overview.entryFlowTotalVph} veh/h`
  }

  if (activeSenseHotspot.value) {
    return activeSenseHotspot.value.summary ?? '当前已定位到选中路口。'
  }

  return '加载场景路网后，可直接在中央舞台查看热点位置和任务挂接范围。'
})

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
  senseTaskTabs.map((label) => ({
    label,
    count: senseTaskRows.value.filter((task) => getSenseTaskCategory(task.typeName) === label).length,
  })),
)
const senseListSummary = computed(() =>
  senseTaskRows.value.filter((task) => getSenseTaskCategory(task.typeName) === activeSenseCategory.value),
)
const hasSenseTasks = computed(() => senseListSummary.value.length > 0)
const senseTaskEmptyText = computed(() =>
  useBackendPageView.value ? sensorPageView.value.emptyText || '暂无感知任务' : '暂无感知任务',
)

const resultView = computed(() => activeSensorResultView.value)
const activeResultMode = computed(() => resultView.value?.mode ?? 'roadnet')
const resultSceneName = computed(() => resultView.value?.sceneName ?? activeSenseTask.value?.sceneName ?? activeScene.value?.name ?? '当前场景')
const resultObjects = computed(() => resultView.value?.objects ?? [])
const resultEvents = computed(() => resultView.value?.events ?? [])
const resultObjectStats = computed(() => resultView.value?.objectStats ?? [])
const resultCameraUrl = computed(() => resolvePerceptionAssetUrl(resultView.value?.media.cameraUrl))
const resultBevUrl = computed(() => resolvePerceptionAssetUrl(resultView.value?.media.bevUrl))
const resultCameraIsVideo = computed(() => resultView.value?.media.cameraType === 'video' || isVideoAsset(resultCameraUrl.value))
const resultBevIsVideo = computed(() => resultView.value?.media.bevType === 'video' || isVideoAsset(resultBevUrl.value))
const resultCameraTitle = computed(() => resultView.value?.cameraTitle ?? '图像')
const resultPanelTitle = computed(() => resultView.value?.panelTitle ?? 'BEV')
const resultSummary = computed(() => activePerceptionError.value || resultView.value?.summary || '选择任务后查看结果')
const resultBadges = computed(() => resultView.value?.badges ?? [])

function getStatusLabel(status: string) {
  if (status === 'done') return '已完成'
  if (status === 'running') return '运行中'
  return '待运行'
}

function isVideoAsset(value: string) {
  return /\.(mp4|webm|ogg)(\?|#|$)/i.test(value)
}

function getSenseTaskCategory(typeName: string) {
  if (typeName.includes('状态')) return '状态感知'
  if (typeName.includes('事件')) return '事件感知'
  return '对象感知'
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
  store.setActiveSenseTask(taskId)
  focusTaskScene(sceneId)
  store.setSideCollapsed('sense', 'left', true)
  void store.ensureSenseTaskResult(taskId)
}

function showRoadnet(taskId: number, sceneId: number | null | undefined) {
  store.setActiveSenseTask(taskId)
  focusTaskScene(sceneId)
  store.setSideCollapsed('sense', 'left', false)
}

function handleRunTask(taskId: number, sceneId: number | null | undefined) {
  store.setActiveSenseTask(taskId)
  focusTaskScene(sceneId)
  return runTask(taskId)
}

function handleStopTask(taskId: number, sceneId: number | null | undefined) {
  store.setActiveSenseTask(taskId)
  focusTaskScene(sceneId)
  return stopTask(taskId)
}

function deleteTask(taskId: number, name: string) {
  if (!window.confirm(`删除感知任务「${name}」？`)) return
  void store.removeTask('sense', taskId)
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
  <MonitorShell page-key="sense" left-cap="感知任务" right-cap="感知结果">
    <template #stage>
        <div class="monitor-stage">
          <div v-if="!store.collapsed.sense.left" class="stage-focus-area stage-focus-area-sense">
          <MapStage mode="sense" />
          </div>

        <div v-else class="stage-focus-area stage-focus-area-sense">
          <div class="sense-result-stage">
            <div class="sense-result-shell">
              <div class="sense-result-header">
                <div>
                  <strong>{{ activeSenseTask?.typeName ?? '感知结果' }}</strong>
                  <span>{{ resultSummary }}</span>
                </div>
                <button class="panel-action-btn" type="button" @click="store.setSideCollapsed('sense', 'left', false)">
                  返回路网
                </button>
              </div>

              <div v-if="senseListSummary.length > 1" class="sense-result-tabs" aria-label="感知任务切换">
                <button
                  v-for="task in senseListSummary"
                  :key="task.id"
                  type="button"
                  :class="{ active: store.activeSenseTaskId === task.id }"
                  @click="browseTask(task.id, task.sceneId)"
                >
                  <strong>{{ task.sceneLabel }}</strong>
                  <span>{{ task.algoName }}</span>
                </button>
              </div>

              <div class="sense-result-grid" :class="`mode-${activeResultMode}`">
                <article class="sense-visual-card camera">
                  <div class="sense-visual-card-head">
                    <strong>{{ resultCameraTitle }}</strong>
                    <span>{{ resultSceneName }}</span>
                  </div>
                  <div class="sense-visual-media">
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

                <article class="sense-visual-card panel">
                  <div class="sense-visual-card-head">
                    <strong>{{ resultPanelTitle }}</strong>
                    <span>{{ activeSenseTask?.algoName ?? '结果面板' }}</span>
                  </div>

                  <div class="sense-visual-media bev">
                    <video
                      v-if="resultBevUrl && resultBevIsVideo"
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

              <div class="sense-result-insight-grid">
                <article class="sense-result-insight">
                  <strong>对象</strong>
                  <span>{{ resultObjects.length }} 个</span>
                  <div v-if="resultObjects.length" class="sense-result-list">
                    <span v-for="item in resultObjectStats" :key="item">
                      {{ item }}
                    </span>
                  </div>
                  <small v-else>暂无对象图层</small>
                </article>
                <article class="sense-result-insight">
                  <strong>事件</strong>
                  <span>{{ resultEvents.length }} 个</span>
                  <div v-if="resultEvents.length" class="sense-result-list">
                    <span v-for="item in resultEvents.slice(0, 6)" :key="item.id">
                      {{ item.label }}
                    </span>
                  </div>
                  <small v-else>暂无事件</small>
                </article>
              </div>

              <div class="sense-result-footer">
                <span v-for="item in resultBadges" :key="item">{{ item }}</span>
              </div>
            </div>
          </div>
        </div>

        <div v-if="!store.collapsed.sense.left" class="stage-caption stage-caption-sense">
          <strong>{{ stageTitle }}</strong>
          <span>{{ stageSubtitle }}</span>
        </div>
        <div v-if="!store.collapsed.sense.left" class="stage-footer">
          <span v-for="item in footerItems" :key="item">{{ item }}</span>
        </div>
      </div>
    </template>

    <template #left>
      <div class="section-card sense-task-panel">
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
              <span>任务{{ index + 1 }} · {{ task.typeName }}</span>
              <strong>{{ task.algoName }}</strong>
              <small>{{ task.sceneLabel }} · {{ task.bindingLabel }}</small>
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
          <article>
            <span>对象</span>
            <strong>{{ resultObjects.length }}</strong>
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
            <span>BEV</span>
            <strong>{{ resultBevUrl ? '已生成' : '-' }}</strong>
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
