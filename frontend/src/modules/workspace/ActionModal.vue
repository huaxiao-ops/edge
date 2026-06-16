<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { algoEntries, senseDeviceCategories, type SupportedRoadnetFormat } from '../../data/monitorData'
import { checkDeviceConnection } from '../../lib/deviceApi'
import { getDeviceRuntimeId, inferDeviceCapabilities } from '../../lib/sceneRuntime'
import { useMonitorStore } from '../../stores/monitor'

const store = useMonitorStore()
const { activeModal, controlDraft, deviceDraft, modalError, sceneDraft, senseDraft, tempDevices } =
  storeToRefs(store)
const roadnetFileInputRef = ref<HTMLInputElement | null>(null)
const sumoPackageInputRef = ref<HTMLInputElement | null>(null)
const selectedTempDeviceIndex = ref(0)
const checkingDeviceIndexes = ref<Record<number, boolean>>({})
const offlineDataName = ref('离线数据')
const offlineDataPath = ref('')
const onlineDataName = ref('在线数据')
const onlineDataAddress = ref('')
const activeDeviceDataMode = ref<'offline' | 'online'>('offline')
const scenePopups = ref({
  data: false,
  deviceList: false,
  deviceDetail: false,
})
const taskPopups = ref({
  senseAlgo: false,
  senseParam: false,
  senseData: false,
  senseDevice: false,
  controlAlgo: false,
  controlParam: false,
})

const titleMap = {
  scene: '新增场景',
  sense: '新增感知任务',
  control: '新增控制任务',
} as const

const senseAlgoOptions = computed(() => algoEntries.filter((entry) => entry.domain === 'sense'))
const controlAlgoOptions = computed(() => algoEntries.filter((entry) => entry.domain === 'control'))

const selectedSenseAlgo = computed(
  () => senseAlgoOptions.value.find((entry) => entry.key === senseDraft.value.algoKey) ?? null,
)

const selectedControlAlgo = computed(
  () => controlAlgoOptions.value.find((entry) => entry.key === controlDraft.value.algoKey) ?? null,
)

const sceneDeviceSummary = computed(() => {
  if (tempDevices.value.length) return `已加入 ${tempDevices.value.length} 个设备`
  return deviceDraft.value.name.trim() ? `待加入：${deviceDraft.value.name.trim()}` : '未加入设备'
})

const senseAlgoSummary = computed(() => selectedSenseAlgo.value?.name ?? '未选择算法')
const senseDataSummary = computed(() => {
  const sceneName =
    senseDraft.value.sceneId === null
      ? store.activeScene?.name ?? '当前场景'
      : store.filteredScenes.find((scene) => scene.id === senseDraft.value.sceneId)?.name ?? '未绑定场景'
  return `${senseDraft.value.dataSource || '未选择数据'} · ${sceneName}`
})
const selectedSenseScene = computed(() => {
  if (senseDraft.value.sceneBinding === 'select' && typeof senseDraft.value.sceneId === 'number') {
    return store.filteredScenes.find((scene) => scene.id === senseDraft.value.sceneId) ?? null
  }

  return store.activeScene
})
const senseDeviceGroups = computed(() => {
  const scene = selectedSenseScene.value
  const devices = scene?.devices ?? []

  return senseDeviceCategories.map((category) => {
    const rows = devices
      .map((device, index) => ({
        ...device,
        id: getDeviceRuntimeId(device, index),
        capabilities: inferDeviceCapabilities(device),
        status: device.status ?? '待连接',
      }))
      .filter((device) =>
        category.capabilities.some((capability) => device.capabilities.includes(capability)),
      )

    return {
      ...category,
      devices: rows,
    }
  })
})
const selectedSenseDeviceSummary = computed(() => {
  const selectedIds = new Set(senseDraft.value.deviceIds)
  const counts = senseDeviceGroups.value.map((group) => {
    const count = group.devices.filter((device) => selectedIds.has(device.id)).length
    return `${group.label} ${count}`
  })
  const total = senseDraft.value.deviceIds.length

  return total ? `${counts.join(' / ')} · 共 ${total} 台` : '未选择设备'
})
const controlAlgoSummary = computed(() => selectedControlAlgo.value?.name ?? '未选择算法')
const sceneDeviceDataOptions = [
  { value: 'offline', label: '离线数据' },
  { value: 'online', label: '在线数据' },
]
const sceneDataSourceSummary = computed(() => {
  const name = sceneDraft.value.dataSourceName.trim() || '场景数据源'
  const endpoint = sceneDraft.value.dataSourceEndpoint.trim()
  const type = sceneDraft.value.dataSourceType === 'online' ? '在线数据' : '离线数据'
  return endpoint ? `${type} · ${name}` : `${type} · 未配置地址`
})
const sumoPrimaryScenario = computed(() => {
  const manifest = sceneDraft.value.sumoManifest
  return manifest?.scenarios.find((item) => item.id === manifest.primaryScenarioId) ?? manifest?.scenarios[0] ?? null
})
const sumoManifestSummary = computed(() => {
  const manifest = sceneDraft.value.sumoManifest
  if (!manifest) return '未解析 SUMO 包'
  const stats = manifest.roadnetStats
  return `${manifest.scenarioCount} 个配置 · ${stats.laneCount ?? 0} 条车道 · ${stats.junctionCount ?? 0} 个路口 · ${manifest.resultTables.length} 张结果表`
})
const canInspectSumo = computed(() => {
  if (sceneDraft.value.roadnetFormat !== 'sumo') return false
  if (sceneDraft.value.sumoImportMode === 'package-path') return !!sceneDraft.value.sumoPackagePath.trim()
  if (sceneDraft.value.sumoImportMode === 'package-zip') return !!sceneDraft.value.sumoPackageFile
  return false
})

const canSaveSense = computed(() => !!senseDraft.value.typeName)
const canSaveControl = computed(() => !!controlDraft.value.typeName)
const saveDisabled = computed(
  () =>
    store.workspaceSaving ||
    (activeModal.value === 'scene' && !store.canSaveScene) ||
    (activeModal.value === 'sense' && !canSaveSense.value) ||
    (activeModal.value === 'control' && !canSaveControl.value),
)

const currentTitle = computed(() => (activeModal.value ? titleMap[activeModal.value] : ''))
const roadnetTypeValue = computed<'builtin' | SupportedRoadnetFormat>({
  get: () =>
    sceneDraft.value.roadnetSourceType === 'builtin' ? 'builtin' : sceneDraft.value.roadnetFormat,
  set: (value) => {
    if (value === 'builtin') {
      store.updateSceneDraft('roadnetSourceType', 'builtin')
      return
    }

    store.updateSceneDraft('roadnetSourceType', 'imported')
    store.updateSceneDraft('roadnetFormat', value)
  },
})

const selectedTempDevice = computed(() => tempDevices.value[selectedTempDeviceIndex.value] ?? tempDevices.value[0] ?? null)

watch(activeModal, (modal) => {
  if (modal !== 'scene') {
    scenePopups.value = {
      data: false,
      deviceList: false,
      deviceDetail: false,
    }
  }

  if (modal !== 'sense' && modal !== 'control') {
    taskPopups.value = {
      senseAlgo: false,
      senseParam: false,
      senseData: false,
      senseDevice: false,
      controlAlgo: false,
      controlParam: false,
    }
  }
})

watch(
  () => [senseDraft.value.sceneBinding, senseDraft.value.sceneId],
  () => {
    senseDraft.value.deviceIds = []
  },
)

function onOverlayClick(event: MouseEvent) {
  if (event.target === event.currentTarget) {
    store.closeModal()
  }
}

function onRoadnetFileChange(event: Event) {
  const input = event.target as HTMLInputElement | null
  const file = input?.files?.[0] ?? null
  store.setSceneDraftRoadnetFile(file)
}

function onSumoPackageFileChange(event: Event) {
  const input = event.target as HTMLInputElement | null
  const file = input?.files?.[0] ?? null
  store.setSceneDraftSumoPackageFile(file)
}

function clearSelectedFile() {
  if (roadnetFileInputRef.value) {
    roadnetFileInputRef.value.value = ''
  }
  store.clearSceneDraftRoadnetFile()
}

function pickRoadnetFile() {
  roadnetFileInputRef.value?.click()
}

function clearSumoPackageFile() {
  if (sumoPackageInputRef.value) {
    sumoPackageInputRef.value.value = ''
  }
  store.clearSceneDraftSumoPackageFile()
}

function pickSumoPackageFile() {
  sumoPackageInputRef.value?.click()
}

function inspectSumoPackageDraft() {
  if (!canInspectSumo.value) return
  void store.inspectSceneDraftSumoPackage()
}

function inferDeviceDataMode(value: string | undefined) {
  return String(value ?? '').includes('在线') ? 'online' : 'offline'
}

function setDeviceDataMode(mode: 'offline' | 'online') {
  activeDeviceDataMode.value = mode
  deviceDraft.value.dataConfig = mode === 'online' ? onlineDataName.value : offlineDataName.value
}

function onDeviceDataModeChange(event: Event) {
  const value = (event.target as HTMLSelectElement | null)?.value ?? ''
  activeDeviceDataMode.value = inferDeviceDataMode(value)
  deviceDraft.value.dataConfig = value
}

function applyOfflineData() {
  const name = offlineDataName.value.trim() || '离线数据'
  const path = offlineDataPath.value.trim()
  activeDeviceDataMode.value = 'offline'
  deviceDraft.value.dataConfig = path ? `${name} · ${path}` : name
}

function applyOnlineData() {
  const name = onlineDataName.value.trim() || '在线数据'
  const address = onlineDataAddress.value.trim()
  activeDeviceDataMode.value = 'online'
  deviceDraft.value.dataConfig = address ? `${name} · ${address}` : name
}

function applySelectedDeviceData() {
  if (activeDeviceDataMode.value === 'online') {
    applyOnlineData()
  } else {
    applyOfflineData()
  }
}

function addTempDevice() {
  if (!store.addTempDevice()) return
  selectedTempDeviceIndex.value = Math.max(tempDevices.value.length - 1, 0)
  scenePopups.value = {
    ...scenePopups.value,
    deviceList: true,
  }
}

function removeTempDevice(index: number) {
  store.removeTempDevice(index)
  selectedTempDeviceIndex.value = Math.max(Math.min(selectedTempDeviceIndex.value, tempDevices.value.length - 1), 0)
}

function updateTempDeviceStatus(index: number, status: string) {
  tempDevices.value = tempDevices.value.map((device, itemIndex) =>
    itemIndex === index
      ? {
          ...device,
          status,
        }
      : device,
  )
}

async function checkTempDeviceConnection(index: number) {
  const device = tempDevices.value[index]
  if (!device) return
  const endpoint = (device.endpoint ?? '').trim()
  if (!endpoint) {
    updateTempDeviceStatus(index, '无法验证')
    store.showNotice('请先填写设备地址', 'error')
    return
  }

  checkingDeviceIndexes.value = {
    ...checkingDeviceIndexes.value,
    [index]: true,
  }
  updateTempDeviceStatus(index, '检查中')

  try {
    const result = await checkDeviceConnection(endpoint, device.proto)
    updateTempDeviceStatus(index, result.status)
    store.showNotice(result.message, result.ok ? 'success' : 'error')
  } catch (error) {
    updateTempDeviceStatus(index, '异常')
    store.showNotice(error instanceof Error ? error.message : '设备检查失败', 'error')
  } finally {
    checkingDeviceIndexes.value = {
      ...checkingDeviceIndexes.value,
      [index]: false,
    }
  }
}

function getDeviceConnectionLabel(status: string | undefined) {
  if (status === '已连接') return '连接成功'
  if (status === '检查中') return '检查中'
  if (status === '异常') return '连接失败'
  if (status === '无法验证') return '无法验证'
  return '待检查'
}

function getDeviceConnectionTone(status: string | undefined) {
  if (status === '已连接') return 'ok'
  if (status === '检查中') return 'checking'
  if (status === '异常') return 'fail'
  if (status === '无法验证') return 'warn'
  return 'pending'
}

function openSceneDataPopup() {
  activeDeviceDataMode.value = inferDeviceDataMode(deviceDraft.value.dataConfig)
  scenePopups.value = {
    ...scenePopups.value,
    data: true,
  }
}

function openSceneDeviceListPopup() {
  scenePopups.value = {
    ...scenePopups.value,
    deviceList: true,
  }
}

function openSceneDeviceDetail(index: number) {
  selectedTempDeviceIndex.value = index
  scenePopups.value = {
    ...scenePopups.value,
    deviceList: true,
    deviceDetail: true,
  }
}

function closeScenePopup(key: keyof typeof scenePopups.value) {
  if (key === 'deviceList') {
    scenePopups.value = {
      ...scenePopups.value,
      deviceList: false,
      deviceDetail: false,
    }
    return
  }

  scenePopups.value = {
    ...scenePopups.value,
    [key]: false,
  }
}

function openTaskPopup(key: keyof typeof taskPopups.value) {
  const blankPopups = {
    senseAlgo: false,
    senseParam: false,
    senseData: false,
    senseDevice: false,
    controlAlgo: false,
    controlParam: false,
  }

  taskPopups.value = {
    ...blankPopups,
    [key]: true,
  }
}

function closeTaskPopup(key: keyof typeof taskPopups.value) {
  taskPopups.value = {
    ...taskPopups.value,
    [key]: false,
  }
}

function toggleSenseDevice(deviceId: string) {
  const selected = new Set(senseDraft.value.deviceIds)
  if (selected.has(deviceId)) {
    selected.delete(deviceId)
  } else {
    selected.add(deviceId)
  }
  senseDraft.value.deviceIds = [...selected]
}

async function save() {
  if (activeModal.value === 'scene') {
    await store.addScene()
    return
  }

  if (activeModal.value === 'sense') {
    await store.addTask('sense')
    return
  }

  if (activeModal.value === 'control') {
    await store.addTask('control')
  }
}
</script>

<template>
  <div v-if="activeModal" class="modal-overlay show" @click="onOverlayClick">
    <section
      class="modal-card"
      :class="{
        'scene-modal-card': activeModal === 'scene',
        'sense-modal-card': activeModal === 'sense',
        'control-modal-card': activeModal === 'control',
      }"
      role="dialog"
      aria-modal="true"
      :aria-label="currentTitle"
    >
      <header class="modal-card-head">
        <strong>{{ currentTitle }}</strong>
        <button class="modal-close-btn" type="button" aria-label="关闭弹窗" @click="store.closeModal()">×</button>
      </header>

      <div class="modal-card-body">
        <template v-if="activeModal === 'scene'">
          <div class="scene-access-modal">
            <div class="scene-access-main">
              <label class="scene-form-row">
                <span>场景名称:</span>
                <input v-model="sceneDraft.name" class="scene-form-control" type="text" placeholder="请输入场景名称" />
              </label>

              <section class="scene-form-section">
                <div class="scene-form-section-title">导入路网</div>
                <label class="scene-form-row">
                  <span>路网类型</span>
                  <select v-model="roadnetTypeValue" class="scene-form-control">
                    <option value="builtin">使用已有路网</option>
                    <option v-for="item in store.sceneRoadnetFormatOptions" :key="item.value" :value="item.value">
                      {{ item.label }}
                    </option>
                  </select>
                </label>

                <label v-if="sceneDraft.roadnetSourceType === 'builtin'" class="scene-form-row">
                  <span>文件位置</span>
                  <select
                    :value="sceneDraft.builtinRoadnetId"
                    class="scene-form-control"
                    @change="
                      store.updateSceneDraft(
                        'builtinRoadnetId',
                        ($event.target as HTMLSelectElement).value as typeof sceneDraft.builtinRoadnetId,
                      )
                    "
                  >
                    <option v-for="item in store.sceneRoadnetOptions" :key="item.key" :value="item.key">
                      {{ item.label }}
                    </option>
                  </select>
                </label>

                <template v-else-if="sceneDraft.roadnetFormat === 'sumo'">
                  <label class="scene-form-row">
                    <span>接入方式</span>
                    <select
                      :value="sceneDraft.sumoImportMode"
                      class="scene-form-control"
                      @change="
                        store.updateSceneDraftSumoImportMode(
                          ($event.target as HTMLSelectElement).value as typeof sceneDraft.sumoImportMode,
                        )
                      "
                    >
                      <option value="package-path">服务器目录</option>
                      <option value="package-zip">上传 zip</option>
                      <option value="net-file">单 net.xml</option>
                    </select>
                  </label>

                  <label v-if="sceneDraft.sumoImportMode === 'package-path'" class="scene-form-row">
                    <span>包路径</span>
                    <input
                      v-model="sceneDraft.sumoPackagePath"
                      class="scene-form-control"
                      type="text"
                      placeholder="D:\Research\... 或 /data/ClawTLC/..."
                    />
                  </label>

                  <div v-else-if="sceneDraft.sumoImportMode === 'package-zip'" class="scene-form-row">
                    <span>zip 文件</span>
                    <div class="scene-file-picker">
                      <button class="scene-form-control scene-file-btn" type="button" @click="pickSumoPackageFile">
                        {{ sceneDraft.sumoPackageFileName || '选择 SUMO zip' }}
                      </button>
                      <button
                        v-if="sceneDraft.sumoPackageFileName"
                        class="scene-mini-btn ghost"
                        type="button"
                        @click="clearSumoPackageFile"
                      >
                        清空
                      </button>
                    </div>
                  </div>

                  <div v-else class="scene-form-row">
                    <span>net.xml</span>
                    <div class="scene-file-picker">
                      <button class="scene-form-control scene-file-btn" type="button" @click="pickRoadnetFile">
                        {{ sceneDraft.roadnetFileName || '选择 .net.xml' }}
                      </button>
                      <button
                        v-if="sceneDraft.roadnetFileName"
                        class="scene-mini-btn ghost"
                        type="button"
                        @click="clearSelectedFile"
                      >
                        清空
                      </button>
                    </div>
                  </div>

                  <div v-if="sceneDraft.sumoImportMode !== 'net-file'" class="sumo-inspect-card">
                    <div>
                      <strong>{{ sumoManifestSummary }}</strong>
                      <span v-if="sumoPrimaryScenario">
                        {{ sumoPrimaryScenario.name }} · {{ sumoPrimaryScenario.time.begin }}-{{ sumoPrimaryScenario.time.end || '结束' }}s
                      </span>
                      <span v-else>解析后自动生成场景路网、数据源和 TraCI 契约</span>
                    </div>
                    <button class="scene-mini-btn success" type="button" :disabled="!canInspectSumo" @click="inspectSumoPackageDraft">
                      解析
                    </button>
                  </div>

                  <div v-if="sceneDraft.sumoManifest" class="sumo-metric-grid">
                    <div>
                      <span>信号灯</span>
                      <strong>{{ sceneDraft.sumoManifest.roadnetStats.trafficLightCount ?? 0 }}</strong>
                    </div>
                    <div>
                      <span>公交站</span>
                      <strong>{{ sceneDraft.sumoManifest.busStopCount ?? 0 }}</strong>
                    </div>
                    <div>
                      <span>检测器</span>
                      <strong>{{ sceneDraft.sumoManifest.additionalStats.detectorCount ?? 0 }}</strong>
                    </div>
                  </div>
                </template>

                <div v-else class="scene-form-row">
                  <span>文件位置</span>
                  <div class="scene-file-picker">
                    <button class="scene-form-control scene-file-btn" type="button" @click="pickRoadnetFile">
                      {{ sceneDraft.roadnetFileName || '选择文件' }}
                    </button>
                    <button
                      v-if="sceneDraft.roadnetFileName"
                      class="scene-mini-btn ghost"
                      type="button"
                      @click="clearSelectedFile"
                    >
                      清空
                    </button>
                  </div>
                </div>

                <input
                  ref="roadnetFileInputRef"
                  class="scene-hidden-file"
                  type="file"
                  :accept="store.availableRoadnetAccept"
                  @change="onRoadnetFileChange"
                />
                <input
                  ref="sumoPackageInputRef"
                  class="scene-hidden-file"
                  type="file"
                  accept=".zip,application/zip,application/x-zip-compressed"
                  @change="onSumoPackageFileChange"
                />
              </section>

              <section class="scene-form-section">
                <div class="scene-form-section-title">场景数据源</div>
                <label class="scene-form-row">
                  <span>数据类型</span>
                  <select v-model="sceneDraft.dataSourceType" class="scene-form-control">
                    <option value="online">在线数据</option>
                    <option value="offline">离线数据</option>
                  </select>
                </label>
                <label class="scene-form-row">
                  <span>数据名称</span>
                  <input v-model="sceneDraft.dataSourceName" class="scene-form-control" type="text" placeholder="请输入数据源名称" />
                </label>
                <label class="scene-form-row">
                  <span>数据地址</span>
                  <input
                    v-model="sceneDraft.dataSourceEndpoint"
                    class="scene-form-control"
                    type="text"
                    placeholder="流地址 / 文件路径 / SUMO 输出目录"
                  />
                </label>
                <div class="scene-adapter-summary">{{ sceneDataSourceSummary }}</div>
              </section>

              <section class="scene-form-section">
                <div class="scene-form-section-title">场景设备配置</div>
                <div class="scene-form-row">
                  <span>设备列表</span>
                  <div class="task-config-entry">
                    <strong>{{ sceneDeviceSummary }}</strong>
                    <button class="scene-subtle-btn" type="button" @click="openSceneDeviceListPopup">
                      新增设备
                    </button>
                  </div>
                </div>
              </section>

              <section class="scene-form-section">
                <div class="scene-form-section-title">空间绑定</div>
                <div class="scene-adapter-summary">
                  保存场景后可在场景详情中把设备、数据源、信号机、站点或区段绑定到路网元素。
                </div>
              </section>
            </div>
          </div>
        </template>

        <template v-else-if="activeModal === 'sense'">
          <div class="sense-task-modal-form">
            <label class="sense-modal-row">
              <span>任务类型</span>
              <select v-model="senseDraft.typeName" class="sense-modal-control">
                <option value="">请选择…</option>
                <option v-for="item in store.senseTaskTypeOptions" :key="item.value" :value="item.label">
                  {{ item.label }}
                </option>
              </select>
            </label>

            <label class="sense-modal-row">
              <span>感知算法</span>
              <div class="task-config-entry">
                <strong>{{ senseAlgoSummary }}</strong>
                <button class="scene-subtle-btn" type="button" @click="openTaskPopup('senseAlgo')">配置</button>
              </div>
            </label>

            <label class="sense-modal-row">
              <span>感知参数</span>
              <div class="task-config-entry">
                <strong>{{ senseDraft.paramPreset }}</strong>
                <button class="scene-subtle-btn" type="button" @click="openTaskPopup('senseParam')">配置</button>
              </div>
            </label>

            <label class="sense-modal-row">
              <span>感知数据</span>
              <div class="task-config-entry">
                <strong>{{ senseDataSummary }}</strong>
                <button class="scene-subtle-btn" type="button" @click="openTaskPopup('senseData')">配置</button>
              </div>
            </label>

            <label class="sense-modal-row">
              <span>感知设备</span>
              <div class="task-config-entry">
                <strong>{{ selectedSenseDeviceSummary }}</strong>
                <button class="scene-subtle-btn" type="button" @click="openTaskPopup('senseDevice')">配置</button>
              </div>
            </label>
          </div>
        </template>

        <template v-else-if="activeModal === 'control'">
          <div class="sense-task-modal-form">
            <label class="sense-modal-row">
              <span>任务类型</span>
              <select v-model="controlDraft.typeName" class="sense-modal-control">
                <option value="">请选择…</option>
                <option v-for="item in store.controlTaskTypeOptions" :key="item.value" :value="item.label">
                  {{ item.label }}
                </option>
              </select>
            </label>

            <label class="sense-modal-row">
              <span>控制算法</span>
              <div class="task-config-entry">
                <strong>{{ controlAlgoSummary }}</strong>
                <button class="scene-subtle-btn" type="button" @click="openTaskPopup('controlAlgo')">配置</button>
              </div>
            </label>

            <label class="sense-modal-row">
              <span>控制参数</span>
              <div class="task-config-entry">
                <strong>{{ controlDraft.paramPreset }}</strong>
                <button class="scene-subtle-btn" type="button" @click="openTaskPopup('controlParam')">配置</button>
              </div>
            </label>
          </div>
        </template>

        <div v-if="modalError" class="modal-error-banner">{{ modalError }}</div>
      </div>

      <footer class="modal-card-foot">
        <button class="modal-btn ghost" type="button" @click="store.closeModal()">取消</button>
        <button
          class="modal-btn primary"
          type="button"
          :disabled="saveDisabled"
          @click="save"
        >
          {{ store.workspaceSaving ? '保存中…' : '确认添加' }}
        </button>
      </footer>
    </section>

    <section
      v-if="activeModal === 'scene' && scenePopups.data"
      class="scene-pop-card scene-submodal scene-data-pop"
      role="dialog"
      aria-label="数据设置弹窗"
    >
      <button class="scene-submodal-close" type="button" aria-label="关闭数据设置" @click="closeScenePopup('data')">×</button>
      <div class="scene-pop-title">数据设置弹窗</div>
      <div class="scene-data-mode-tabs" role="radiogroup" aria-label="设备数据类型">
        <button
          class="scene-mini-btn"
          :class="{ ghost: activeDeviceDataMode !== 'offline' }"
          type="button"
          @click="setDeviceDataMode('offline')"
        >
          离线数据
        </button>
        <button
          class="scene-mini-btn"
          :class="{ ghost: activeDeviceDataMode !== 'online' }"
          type="button"
          @click="setDeviceDataMode('online')"
        >
          在线数据
        </button>
      </div>
      <template v-if="activeDeviceDataMode === 'offline'">
        <label class="scene-pop-row">
          <span>离线数据名称</span>
          <input v-model="offlineDataName" class="scene-form-control" type="text" />
        </label>
        <label class="scene-pop-row">
          <span>离线数据文件地址</span>
          <input v-model="offlineDataPath" class="scene-form-control" type="text" />
        </label>
      </template>
      <template v-else>
        <label class="scene-pop-row">
          <span>在线数据名称</span>
          <input v-model="onlineDataName" class="scene-form-control" type="text" />
        </label>
        <label class="scene-pop-row">
          <span>配置在线数据流地址</span>
          <input v-model="onlineDataAddress" class="scene-form-control" type="text" />
        </label>
      </template>
      <button class="scene-mini-btn" type="button" @click="applySelectedDeviceData">添加数据</button>
    </section>

    <section
      v-if="activeModal === 'scene' && scenePopups.deviceList"
      class="scene-pop-card scene-submodal scene-device-list-pop"
      :class="{ 'scene-device-list-pop-stacked': scenePopups.data }"
      role="dialog"
      aria-label="设备列表"
    >
      <button class="scene-submodal-close" type="button" aria-label="关闭设备列表" @click="closeScenePopup('deviceList')">×</button>
      <div class="scene-pop-title">设备列表</div>
      <div class="scene-device-rows">
        <article
          v-for="(device, index) in tempDevices"
          :key="`${device.name}-${index}`"
          class="scene-device-row"
          :class="{ active: selectedTempDeviceIndex === index }"
        >
          <button class="scene-device-name" type="button" @click="selectedTempDeviceIndex = index">
            设备{{ index + 1 }}
          </button>
          <span>{{ device.name }}</span>
          <b :class="getDeviceConnectionTone(device.status)">
            {{ getDeviceConnectionLabel(device.status) }}
          </b>
          <button class="scene-mini-btn ghost" type="button" @click="openSceneDeviceDetail(index)">查看</button>
        </article>
        <div v-if="!tempDevices.length" class="scene-empty-line">暂无设备</div>
      </div>

      <div class="scene-device-list-form">
        <label class="scene-form-row">
          <span>设备类型</span>
          <select v-model="deviceDraft.type" class="scene-form-control">
            <option v-for="item in store.sceneDeviceTypeOptions" :key="item.value" :value="item.label">
              {{ item.label }}
            </option>
          </select>
        </label>
        <label class="scene-form-row">
          <span>设备名称</span>
          <input v-model="deviceDraft.name" class="scene-form-control" type="text" placeholder="请输入设备名称" />
        </label>
        <label class="scene-form-row">
          <span>设备IP</span>
          <input v-model="deviceDraft.endpoint" class="scene-form-control" type="text" placeholder="请输入设备IP" />
        </label>
        <label class="scene-form-row">
          <span>设备厂商</span>
          <input v-model="deviceDraft.vendor" class="scene-form-control" type="text" placeholder="请输入设备厂商" />
        </label>
        <label class="scene-form-row">
          <span>添加设备数据</span>
          <div class="scene-data-picker">
            <select
              v-model="deviceDraft.dataConfig"
              class="scene-form-control"
              @change="onDeviceDataModeChange"
            >
              <option value="">请选择</option>
              <option v-for="item in sceneDeviceDataOptions" :key="item.value" :value="item.label">
                {{ item.label }}
              </option>
            </select>
            <button class="scene-subtle-btn" type="button" @click="openSceneDataPopup">配置</button>
          </div>
        </label>
        <button class="scene-join-device" type="button" :disabled="!store.canAddDevice" @click="addTempDevice">
          加入设备
        </button>
      </div>
    </section>

    <section
      v-if="activeModal === 'scene' && scenePopups.deviceDetail && selectedTempDevice"
      class="scene-pop-card scene-submodal scene-device-detail"
      role="dialog"
      aria-label="设备详情"
    >
      <button class="scene-submodal-close" type="button" aria-label="关闭设备详情" @click="closeScenePopup('deviceDetail')">×</button>
      <div class="scene-pop-title">{{ selectedTempDevice.name }}</div>
      <div class="scene-detail-row"><span>设备类型</span><strong>{{ selectedTempDevice.type }}</strong></div>
      <div class="scene-detail-row"><span>设备名称</span><strong>{{ selectedTempDevice.name }}</strong></div>
      <div class="scene-detail-row"><span>设备IP</span><strong>{{ selectedTempDevice.endpoint || '-' }}</strong></div>
      <div class="scene-detail-row"><span>设备厂商</span><strong>{{ selectedTempDevice.vendor || '-' }}</strong></div>
      <div class="scene-detail-row"><span>使用数据类型</span><strong>{{ selectedTempDevice.dataConfig || '-' }}</strong></div>
      <div class="scene-detail-actions">
        <button
          class="scene-mini-btn success"
          type="button"
          :disabled="checkingDeviceIndexes[selectedTempDeviceIndex]"
          @click="checkTempDeviceConnection(selectedTempDeviceIndex)"
        >
          {{ checkingDeviceIndexes[selectedTempDeviceIndex] ? '检查中' : '检查连接' }}
        </button>
        <button class="scene-mini-btn danger" type="button" @click="removeTempDevice(selectedTempDeviceIndex)">
          删除设备
        </button>
      </div>
    </section>

    <section
      v-if="activeModal === 'sense' && taskPopups.senseAlgo"
      class="scene-pop-card scene-submodal task-submodal task-submodal-primary"
      role="dialog"
      aria-label="感知算法配置"
    >
      <button class="scene-submodal-close" type="button" aria-label="关闭感知算法配置" @click="closeTaskPopup('senseAlgo')">×</button>
      <div class="scene-pop-title">感知算法配置</div>
      <label class="scene-pop-row">
        <span>算法选择</span>
        <select v-model="senseDraft.algoKey" class="scene-form-control">
          <option value="">请选择…</option>
          <option v-for="item in senseAlgoOptions" :key="item.key" :value="item.key">
            {{ item.name }}
          </option>
        </select>
      </label>
      <div v-if="selectedSenseAlgo" class="task-pop-summary">
        <strong>{{ selectedSenseAlgo.name }}</strong>
        <span>输入：{{ selectedSenseAlgo.input }}</span>
        <span>输出：{{ selectedSenseAlgo.output }}</span>
        <span>指标：{{ selectedSenseAlgo.metric }}</span>
      </div>
      <div v-else class="scene-empty-line">请选择感知算法</div>
    </section>

    <section
      v-if="activeModal === 'sense' && taskPopups.senseParam"
      class="scene-pop-card scene-submodal task-submodal task-submodal-secondary"
      role="dialog"
      aria-label="感知参数配置"
    >
      <button class="scene-submodal-close" type="button" aria-label="关闭感知参数配置" @click="closeTaskPopup('senseParam')">×</button>
      <div class="scene-pop-title">感知参数配置</div>
      <label class="scene-pop-row">
        <span>参数模板</span>
        <select v-model="senseDraft.paramPreset" class="scene-form-control">
          <option v-for="item in store.senseTaskParamPresetOptions" :key="item.value" :value="item.label">
            {{ item.label }}
          </option>
        </select>
      </label>
      <div class="task-pop-summary">
        <span>采样周期：1s</span>
        <span>结果回写：可视化窗口</span>
      </div>
    </section>

    <section
      v-if="activeModal === 'sense' && taskPopups.senseData"
      class="scene-pop-card scene-submodal task-submodal task-submodal-tertiary"
      role="dialog"
      aria-label="感知数据配置"
    >
      <button class="scene-submodal-close" type="button" aria-label="关闭感知数据配置" @click="closeTaskPopup('senseData')">×</button>
      <div class="scene-pop-title">感知数据配置</div>
      <label class="scene-pop-row">
        <span>数据来源</span>
        <select v-model="senseDraft.dataSource" class="scene-form-control">
          <option value="">请选择</option>
          <option v-for="item in store.senseTaskDataSourceOptions" :key="item.value" :value="item.label">
            {{ item.label }}
          </option>
        </select>
      </label>
      <label class="scene-pop-row">
        <span>绑定场景</span>
        <select v-model="senseDraft.sceneId" class="scene-form-control" @change="senseDraft.sceneBinding = 'select'">
          <option :value="null">请选择…</option>
          <option v-for="scene in store.filteredScenes" :key="scene.id" :value="scene.id">
            {{ scene.name }}
          </option>
        </select>
      </label>
    </section>

    <section
      v-if="activeModal === 'sense' && taskPopups.senseDevice"
      class="scene-pop-card scene-submodal task-submodal task-submodal-device"
      role="dialog"
      aria-label="感知设备配置"
    >
      <button class="scene-submodal-close" type="button" aria-label="关闭感知设备配置" @click="closeTaskPopup('senseDevice')">×</button>
      <div class="scene-pop-title">感知设备配置</div>
      <div class="sense-device-scene-line">
        <span>绑定场景</span>
        <strong>{{ selectedSenseScene?.name ?? '未绑定场景' }}</strong>
      </div>
      <div class="sense-device-group-list">
        <section v-for="group in senseDeviceGroups" :key="group.key" class="sense-device-group">
          <div class="sense-device-group-head">
            <strong>{{ group.label }}</strong>
            <span>{{ group.devices.length }} 台</span>
          </div>
          <div v-if="group.devices.length" class="sense-device-option-list">
            <button
              v-for="device in group.devices"
              :key="device.id"
              class="sense-device-option"
              :class="{ active: senseDraft.deviceIds.includes(device.id) }"
              type="button"
              @click="toggleSenseDevice(device.id)"
            >
              <span>{{ device.name }}</span>
              <small>{{ device.status }} · {{ device.endpoint || device.proto }}</small>
            </button>
          </div>
          <div v-else class="scene-empty-line">暂无{{ group.label }}</div>
        </section>
      </div>
    </section>

    <section
      v-if="activeModal === 'control' && taskPopups.controlAlgo"
      class="scene-pop-card scene-submodal task-submodal task-submodal-primary"
      role="dialog"
      aria-label="控制算法配置"
    >
      <button class="scene-submodal-close" type="button" aria-label="关闭控制算法配置" @click="closeTaskPopup('controlAlgo')">×</button>
      <div class="scene-pop-title">控制算法配置</div>
      <label class="scene-pop-row">
        <span>算法选择</span>
        <select v-model="controlDraft.algoKey" class="scene-form-control">
          <option value="">请选择…</option>
          <option v-for="item in controlAlgoOptions" :key="item.key" :value="item.key">
            {{ item.name }}
          </option>
        </select>
      </label>
      <div v-if="selectedControlAlgo" class="task-pop-summary">
        <strong>{{ selectedControlAlgo.name }}</strong>
        <span>输入：{{ selectedControlAlgo.input }}</span>
        <span>输出：{{ selectedControlAlgo.output }}</span>
        <span>指标：{{ selectedControlAlgo.metric }}</span>
      </div>
      <div v-else class="scene-empty-line">请选择控制算法</div>
    </section>

    <section
      v-if="activeModal === 'control' && taskPopups.controlParam"
      class="scene-pop-card scene-submodal task-submodal task-submodal-secondary"
      role="dialog"
      aria-label="控制参数配置"
    >
      <button class="scene-submodal-close" type="button" aria-label="关闭控制参数配置" @click="closeTaskPopup('controlParam')">×</button>
      <div class="scene-pop-title">控制参数配置</div>
      <label class="scene-pop-row">
        <span>参数模板</span>
        <select v-model="controlDraft.paramPreset" class="scene-form-control">
          <option v-for="item in store.senseTaskParamPresetOptions" :key="item.value" :value="item.label">
            {{ item.label }}
          </option>
        </select>
      </label>
      <div class="task-pop-summary">
        <span>执行方式：生成后下发</span>
        <span>反馈来源：信号机回执</span>
      </div>
    </section>
  </div>
</template>
