<script setup lang="ts">
import { computed, watch } from 'vue'
import { storeToRefs } from 'pinia'
import MonitorShell from '../../components/MonitorShell.vue'
import StageCanvas from '../../stage/StageCanvas.vue'
import { useMonitorStore } from '../../stores/monitor'
import { resolvePerceptionAssetUrl } from '../../lib/perceptionApi'
import type { DeviceCapability } from '../../data/monitorData'

const store = useMonitorStore()
const {
  activeScene,
  activeSenseHotspot,
  activeSenseProfile,
  activeSenseTask,
  activeSceneRuntimeContext,
  activeSenseTaskBinding,
  activePerceptionFrame,
  activePerceptionError,
  activePerceptionSnapshot,
  filteredSenseTasks,
} = storeToRefs(store)

const stageTitle = computed(() => {
  if (store.collapsed.sense.left) {
    return activeSenseTask.value?.typeName ?? activeScene.value?.name ?? '可视化窗口'
  }

  return activeScene.value?.name ?? activeSenseProfile.value?.title ?? activeSenseHotspot.value?.name ?? '场景路网感知'
})

const stageSubtitle = computed(() => {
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
  const task = activeSenseTask.value
  if (store.collapsed.sense.left && task) {
    return [
      task.sceneName ?? '未绑定场景',
      task.parameterSummary ?? '参数待配置',
      activeSenseTaskBinding.value?.runnable
        ? `匹配设备 ${activeSenseTaskBinding.value.devices.length}`
        : (activeSenseTaskBinding.value?.issue ?? '设备待匹配'),
    ]
  }

  return [
    `运行任务 ${filteredSenseTasks.value.filter((item) => item.status === 'running').length}`,
    `设备 ${activeSceneRuntimeContext.value.readiness.connectedDeviceCount}/${activeSceneRuntimeContext.value.readiness.deviceCount}`,
    `可运行 ${activeSceneRuntimeContext.value.readiness.runnableSenseTaskCount}`,
  ]
})

const senseListSummary = computed(() =>
  filteredSenseTasks.value.map((task) => {
    const binding = store.getSenseTaskBinding(task)
    return {
      ...task,
      sceneLabel: task.sceneName ?? '未绑定场景',
      paramLabel: task.parameterSummary ?? '参数待配置',
      dataLabel: task.dataSummary ?? '数据待接入',
      bindingLabel: binding.runnable
        ? `${binding.devices.length} 台设备 · ${formatCapabilities(binding.requiredCapabilities)}`
        : binding.issue,
      runnable: binding.runnable,
    }
  }),
)

const activeResultMode = computed(() => {
  const task = activeSenseTask.value
  if (!task) return 'roadnet'
  if (task.typeName.includes('事件')) return 'event'
  if (task.typeName.includes('状态')) return 'state'
  return 'object'
})

const resultSceneName = computed(() => activeSenseTask.value?.sceneName ?? activeScene.value?.name ?? '当前场景')

const resultFrame = computed(() => activePerceptionFrame.value)

const resultObjects = computed(() => {
  const layer = resultFrame.value?.layers.find((item) => item.type === 'objects')
  return layer?.type === 'objects' ? layer.items : []
})

const resultEvents = computed(() => {
  const layer = resultFrame.value?.layers.find((item) => item.type === 'events')
  return layer?.type === 'events' ? layer.items : []
})

const resultObjectStats = computed(() => {
  const labels: Record<string, string> = {
    vehicle: '机动车',
    truck: '货车',
    bus: '公交车',
    cyclist: '非机动车',
    pedestrian: '行人',
  }
  const counts = new Map<string, number>()
  resultObjects.value.forEach((item) => {
    const label = labels[item.type] ?? '目标'
    counts.set(label, (counts.get(label) ?? 0) + 1)
  })
  return [...counts.entries()].map(([label, count]) => `${label} ${count}`)
})

const resultCameraUrl = computed(() => resolvePerceptionAssetUrl(resultFrame.value?.media.cameraUrl))
const resultBevUrl = computed(() => resolvePerceptionAssetUrl(resultFrame.value?.media.bevUrl))
const resultCameraIsVideo = computed(() => resultFrame.value?.media.cameraType === 'video' || isVideoAsset(resultCameraUrl.value))
const resultBevIsVideo = computed(() => resultFrame.value?.media.bevType === 'video' || isVideoAsset(resultBevUrl.value))
const isDroneResult = computed(
  () =>
    activeSenseTaskBinding.value?.requiredCapabilities.includes('drone_stream') ||
    activeSenseTask.value?.dataSummary?.includes('无人机'),
)
const isRoadsideVideoResult = computed(
  () => activeSenseTask.value?.algoKey === 'roadside-video-detect' || activeSenseTask.value?.dataSummary?.includes('路侧摄像头'),
)
const resultCameraTitle = computed(() => {
  if (isDroneResult.value) return '图像 · 无人机'
  if (isRoadsideVideoResult.value) return '图像 · 路侧'
  return '图像'
})
const resultPanelTitle = computed(() => 'BEV')

const resultSummary = computed(() => {
  if (activePerceptionError.value) return activePerceptionError.value
  if (!activeSenseTask.value) return '选择任务后查看结果'
  if (!resultFrame.value) return activePerceptionSnapshot.value?.status === 'running' ? '等待感知结果帧' : '任务尚未运行'
  return resultFrame.value.summary.message
})

const resultBadges = computed(() => {
  const task = activeSenseTask.value
  if (!task) return []
  return [
    task.algoName,
    getFrameSourceLabel(resultFrame.value?.summary.source ?? activePerceptionSnapshot.value?.source),
    task.parameterSummary ?? '参数待配置',
    task.dataSummary ?? '数据待接入',
    resultFrame.value ? `帧 ${resultFrame.value.frameId}` : getStatusLabel(task.status),
  ]
})

function getStatusLabel(status: string) {
  if (status === 'done') return '已完成'
  if (status === 'running') return '运行中'
  return '待运行'
}

function getFrameSourceLabel(source: string | undefined) {
  if (source === 'algorithm-service') return '算法服务'
  if (source === 'none') return '无数据'
  return '治理回放'
}

function getCapabilityLabel(capability: DeviceCapability) {
  const labels: Record<DeviceCapability, string> = {
    camera_stream: '视频',
    radar_fusion: '雷达',
    drone_stream: '无人机',
    rsu_v2x: 'V2X',
    signal_control: '信号',
    edge_compute: '边缘',
    vehicle_probe: '车端',
    data_replay: '回放',
  }
  return labels[capability] ?? capability
}

function formatCapabilities(capabilities: DeviceCapability[]) {
  return capabilities.length ? capabilities.map(getCapabilityLabel).join('/') : '通用输入'
}

function isVideoAsset(value: string) {
  return /\.(mp4|webm|ogg)(\?|#|$)/i.test(value)
}

function runTask(taskId: number) {
  return store.startSenseTask(taskId)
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
  filteredSenseTasks,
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
</script>

<template>
  <MonitorShell page-key="sense" left-cap="感知任务" right-cap="感知结果" :hide-right="true">
    <template #stage>
      <div class="monitor-stage">
        <div v-if="!store.collapsed.sense.left" class="stage-focus-area stage-focus-area-sense">
          <StageCanvas mode="sense" />
          <div class="sense-stage-select-bar">选择算法运行</div>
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
          <span>任务列表</span>
          <button class="sense-task-add" type="button" @click="store.openModal('sense')">新增任务</button>
        </div>
        <div v-if="filteredSenseTasks.length" class="sense-task-list">
          <article v-for="(task, index) in senseListSummary" :key="task.id" class="sense-task-item">
            <span class="sense-task-index">任务{{ index + 1 }}</span>
            <button
              class="sense-task-chip type"
              type="button"
              :class="{ active: store.activeSenseTaskId === task.id }"
              @click="showRoadnet(task.id, task.sceneId)"
            >
              {{ task.typeName }}
            </button>
            <button class="sense-task-chip algo" type="button" @click="showRoadnet(task.id, task.sceneId)">
              {{ task.algoName }}
            </button>
            <button
              class="sense-task-btn run"
              type="button"
              :disabled="task.status === 'running' || !task.runnable"
              @click="handleRunTask(task.id, task.sceneId)"
            >
              运行
            </button>
            <button
              class="sense-task-btn stop"
              type="button"
              :disabled="task.status !== 'running'"
              @click="handleStopTask(task.id, task.sceneId)"
            >
              停止
            </button>
            <button class="sense-task-btn delete" type="button" @click="deleteTask(task.id, task.typeName)">删除</button>
            <button class="sense-task-browse" type="button" @click="browseTask(task.id, task.sceneId)">浏览结果</button>
            <small>{{ getStatusLabel(task.status) }} · {{ task.sceneLabel }} · {{ task.bindingLabel }}</small>
          </article>
        </div>
        <div v-else class="sense-task-empty">暂无感知任务</div>
      </div>
    </template>
  </MonitorShell>
</template>
