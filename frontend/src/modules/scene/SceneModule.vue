<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import MonitorShell from '../../components/MonitorShell.vue'
import SceneMapWorkbench from '../../stage/SceneMapWorkbench.vue'
import { useMonitorStore } from '../../stores/monitor'
import type { DeviceCapability, SceneDataSource, SceneDevice, SceneSpatialBinding } from '../../data/monitorData'
import type { SpatialBindingCandidate } from '../../lib/adapterApi'

const store = useMonitorStore()
const {
  activeAdapterReadiness,
  activeRoadnet,
  activeScene,
  activeSceneContext,
  activeSceneRuntimeContext,
  adapterScenePageView,
  activeSpatialBindingCandidates,
  filteredScenes,
  sceneContextErrors,
  sceneContextLoading,
} = storeToRefs(store)
const editingDeviceIndex = ref<number | null>(null)
const deviceEditorOpen = ref(false)
const deviceDraft = ref<SceneDevice>(createDeviceDraft())
const checkingDeviceIndex = ref<number | null>(null)
const editingDataSourceId = ref<string | null>(null)
const dataSourceEditorOpen = ref(false)
const dataSourceDraft = ref<SceneDataSource>(createDataSourceDraft())
const editingSpatialBindingId = ref<string | null>(null)
const spatialBindingEditorOpen = ref(false)
const spatialBindingDraft = ref<SceneSpatialBinding>(createSpatialBindingDraft())
const useBackendScenePageView = computed(() => store.workspaceMode === 'remote')
const sceneCards = computed(() =>
  useBackendScenePageView.value
    ? adapterScenePageView.value.scenes
    : filteredScenes.value.map((scene, index) => ({
        id: scene.id,
        index: index + 1,
        name: scene.name,
        detail: scene.roadnetSourceType === 'imported' ? scene.roadnetFileName ?? '导入路网' : scene.dataMode,
      })),
)
const hasSceneCards = computed(() => sceneCards.value.length > 0)
const sceneEmptyText = computed(() =>
  useBackendScenePageView.value ? adapterScenePageView.value.emptyText || '暂无场景' : '无匹配场景',
)
const activeSceneView = computed(() => (useBackendScenePageView.value ? adapterScenePageView.value.activeScene : null))
const sceneMapConfig = computed(() => activeSceneContext.value?.mapConfig ?? null)

const roadnetDetails = computed(() => {
  if (activeSceneView.value?.roadnetDetails) return activeSceneView.value.roadnetDetails
  if (!activeScene.value) return []
  const stats = activeRoadnet.value?.stats
  return [
    { label: 'ID', value: activeScene.value.roadnetId },
    { label: '文件', value: activeScene.value.roadnetFileName ?? '内置路网' },
    ...(stats
      ? [
          { label: '车道线', value: `${stats.lane_line_count}` },
          { label: '触发区', value: `${stats.trigger_area_count}` },
        ]
      : []),
  ]
})

const deviceRows = computed(() =>
  activeSceneView.value?.deviceRows ??
  activeSceneRuntimeContext.value.devices.map((device, index) => ({
    ...device,
    index: index + 1,
    status: device.status ?? '待连接',
    endpointLabel: device.endpoint || device.proto,
    dataLabel: device.dataConfig || activeScene.value?.dataMode || '-',
    capabilityLabel: formatCapabilities(device.capabilities),
  })),
)

const dataSourceRows = computed(() => activeSceneView.value?.dataSources ?? activeSceneContext.value?.dataSources ?? activeScene.value?.dataSources ?? [])
const spatialBindingRows = computed(() => activeSceneView.value?.spatialBindings ?? activeSceneContext.value?.spatialBindings ?? activeScene.value?.spatialBindings ?? [])
const targetCandidates = computed(() => activeSpatialBindingCandidates.value?.targets ?? [])
const roadnetElementCandidates = computed(() => activeSpatialBindingCandidates.value?.roadnetElements ?? [])
const selectedTargetCandidate = computed(() =>
  findCandidate(targetCandidates.value, spatialBindingDraft.value.targetType, spatialBindingDraft.value.targetId),
)
const selectedRoadnetElementCandidate = computed(() =>
  findCandidate(
    roadnetElementCandidates.value,
    spatialBindingDraft.value.roadnetElementType,
    spatialBindingDraft.value.roadnetElementId,
  ),
)
const targetCandidateKey = computed({
  get: () => makeCandidateKey(spatialBindingDraft.value.targetType, spatialBindingDraft.value.targetId),
  set: (value: string) => {
    const candidate = findCandidateByKey(targetCandidates.value, value)
    if (!candidate) return
    spatialBindingDraft.value = {
      ...spatialBindingDraft.value,
      ...candidate.bindingDraft,
      label: spatialBindingDraft.value.label || candidate.bindingDraft?.label || candidate.label,
    }
  },
})
const roadnetElementCandidateKey = computed({
  get: () => makeCandidateKey(spatialBindingDraft.value.roadnetElementType, spatialBindingDraft.value.roadnetElementId),
  set: (value: string) => {
    const candidate = findCandidateByKey(roadnetElementCandidates.value, value)
    if (!candidate) return
    spatialBindingDraft.value = {
      ...spatialBindingDraft.value,
      ...candidate.bindingDraft,
    }
  },
})
const visibleDataSourceRows = computed(() => dataSourceRows.value.filter((source) => !source.config?.hidden))
const readinessItems = computed(() => {
  if (activeSceneView.value?.readinessItems) return activeSceneView.value.readinessItems
  const readiness = activeAdapterReadiness.value
  if (!readiness) return []
  return [
    { key: 'roadnetReady', label: '路网', ready: readiness.roadnetReady },
    { key: 'dataReady', label: '数据', ready: readiness.dataReady },
    { key: 'deviceReady', label: '设备', ready: readiness.deviceReady },
    { key: 'bindingReady', label: '绑定', ready: readiness.bindingReady },
    { key: 'sensorReady', label: '感知', ready: readiness.sensorReady },
    { key: 'controllerReady', label: '控制', ready: readiness.controllerReady },
  ]
})
const activeContextLoading = computed(() => {
  const sceneId = activeScene.value?.id
  return sceneId ? !!sceneContextLoading.value[sceneId] : false
})
const activeContextError = computed(() => {
  const sceneId = activeScene.value?.id
  return sceneId ? sceneContextErrors.value[sceneId] ?? '' : ''
})
const environmentConfig = computed(() => {
  const semanticObjects = activeSceneContext.value?.semanticObjects ?? activeScene.value?.semanticObjects ?? {}
  const value = semanticObjects.environment
  if (value && typeof value === 'object') return value as Record<string, unknown>
  return null
})
const perceptionSumoConfig = computed(() => {
  const semanticObjects = activeSceneContext.value?.semanticObjects ?? activeScene.value?.semanticObjects ?? {}
  const value = semanticObjects.perceptionSumo
  if (!value || typeof value !== 'object') return null
  return value as Record<string, unknown>
})
const environmentRows = computed(() => {
  const environment = environmentConfig.value
  const sumo = perceptionSumoConfig.value
  const rows = [
    {
      label: '环境类型',
      value: String(environment?.label || (sumo ? '仿真环境' : '真实环境')),
    },
  ]
  if (!sumo) return rows
  return [
    ...rows,
    { label: '仿真配置', value: String(sumo.sumocfgPath || '-') },
    { label: '输出目录', value: String(sumo.outputDir || '-') },
  ]
})

watch(
  () => activeScene.value?.id,
  () => {
    cancelDeviceEdit()
    cancelDataSourceEdit()
    cancelSpatialBindingEdit()
  },
)

function createDeviceDraft(device?: SceneDevice): SceneDevice {
  return {
    type: device?.type ?? store.sceneDeviceTypeOptions[0]?.label ?? '摄像头',
    name: device?.name ?? '',
    vendor: device?.vendor ?? store.sceneDeviceVendorOptions[0]?.label ?? '海信',
    proto: device?.proto ?? store.sceneDeviceProtoOptions[0]?.label ?? 'V2X',
    endpoint: device?.endpoint ?? '',
    dataConfig: device?.dataConfig ?? '',
    status: device?.status ?? '待连接',
    capabilities: device?.capabilities,
    role: device?.role,
    pointIds: device?.pointIds,
  }
}

function openAddDevice() {
  editingDeviceIndex.value = null
  deviceDraft.value = createDeviceDraft()
  deviceEditorOpen.value = true
}

function openEditDevice(index: number) {
  const device = activeScene.value?.devices[index]
  if (!device) return
  editingDeviceIndex.value = index
  deviceDraft.value = createDeviceDraft(device)
  deviceEditorOpen.value = true
}

function cancelDeviceEdit() {
  editingDeviceIndex.value = null
  deviceEditorOpen.value = false
  deviceDraft.value = createDeviceDraft()
}

function createDataSourceDraft(source?: Partial<SceneDataSource>): SceneDataSource {
  return {
    id: source?.id ?? '',
    sceneId: source?.sceneId ?? activeScene.value?.id ?? 0,
    name: source?.name ?? '',
    sourceType: source?.sourceType ?? 'online',
    endpoint: source?.endpoint ?? '',
    status: source?.status ?? '',
    config: source?.config ?? {},
  }
}

function openAddDataSource() {
  editingDataSourceId.value = null
  dataSourceDraft.value = createDataSourceDraft()
  dataSourceEditorOpen.value = true
}

function openEditDataSource(source: SceneDataSource) {
  editingDataSourceId.value = source.id ?? null
  dataSourceDraft.value = createDataSourceDraft(source)
  dataSourceEditorOpen.value = true
}

function cancelDataSourceEdit() {
  editingDataSourceId.value = null
  dataSourceEditorOpen.value = false
  dataSourceDraft.value = createDataSourceDraft()
}

async function saveDataSourceEdit() {
  if (!activeScene.value || !dataSourceDraft.value.name.trim()) return
  const source = createDataSourceDraft({
    ...dataSourceDraft.value,
    name: dataSourceDraft.value.name.trim(),
  })
  const sourceId = editingDataSourceId.value
  const ok = sourceId
    ? await store.updateSceneDataSource(activeScene.value.id, sourceId, source)
    : await store.addSceneDataSource(activeScene.value.id, source)
  if (ok) {
    store.showNotice(sourceId ? '数据源已保存' : '数据源已添加')
    cancelDataSourceEdit()
  }
}

async function deleteDataSource(source: SceneDataSource) {
  if (!activeScene.value || !source.id) return
  if (!window.confirm(`删除数据源「${source.name}」？`)) return
  const ok = await store.removeSceneDataSource(activeScene.value.id, source.id)
  if (ok) {
    store.showNotice('数据源已删除')
    cancelDataSourceEdit()
  }
}

function createSpatialBindingDraft(binding?: Partial<SceneSpatialBinding>): SceneSpatialBinding {
  return {
    id: binding?.id ?? '',
    sceneId: binding?.sceneId ?? activeScene.value?.id ?? 0,
    targetType: binding?.targetType ?? 'device',
    targetId: binding?.targetId ?? '',
    roadnetElementType: binding?.roadnetElementType ?? 'coordinate',
    roadnetElementId: binding?.roadnetElementId ?? '',
    label: binding?.label ?? '',
    position: binding?.position,
    coverageArea: binding?.coverageArea,
    transform: binding?.transform ?? {},
  }
}

const bindingPositionSummary = computed(() => {
  const position = spatialBindingDraft.value.position
  if (!position) return '尚未放置，可在左侧地图点击放置'
  if (position.coordinateSystem === 'wgs84') return `${position.lng.toFixed(6)}, ${position.lat.toFixed(6)}`
  return `x ${position.x.toFixed(2)}m · y ${position.y.toFixed(2)}m`
})

const bindingCoverageSummary = computed(() => {
  const coverage = spatialBindingDraft.value.coverageArea
  if (!coverage) return '未配置覆盖区'
  if (coverage.type === 'Polygon') return `多边形 · ${Math.max(0, (coverage.coordinates[0]?.length ?? 1) - 1)} 个顶点`
  if (coverage.type === 'Circle') return `圆形 · ${coverage.radiusM.toFixed(1)}m`
  return `扇形 · ${coverage.radiusM.toFixed(1)}m / ${coverage.bearingDeg.toFixed(0)}° / ${coverage.angleDeg.toFixed(0)}°`
})

function makeCandidateKey(type?: string, id?: string) {
  return `${type ?? ''}::${id ?? ''}`
}

function findCandidate(candidates: SpatialBindingCandidate[], type?: string, id?: string) {
  const key = makeCandidateKey(type, id)
  return candidates.find((candidate) => makeCandidateKey(candidate.type, candidate.id) === key) ?? null
}

function findCandidateByKey(candidates: SpatialBindingCandidate[], key: string) {
  return candidates.find((candidate) => makeCandidateKey(candidate.type, candidate.id) === key) ?? null
}

function formatCandidateOption(candidate: SpatialBindingCandidate) {
  return [candidate.label || candidate.id, candidate.type, candidate.detail].filter(Boolean).join(' · ')
}

function applyDefaultSpatialBindingCandidates() {
  const target = targetCandidates.value[0]
  const roadnetElement = roadnetElementCandidates.value[0]
  spatialBindingDraft.value = {
    ...spatialBindingDraft.value,
    ...(target?.bindingDraft ?? {}),
    ...(roadnetElement?.bindingDraft ?? {}),
    label: spatialBindingDraft.value.label || target?.bindingDraft?.label || target?.label || '',
  }
}

function openAddSpatialBinding() {
  editingSpatialBindingId.value = null
  spatialBindingDraft.value = createSpatialBindingDraft()
  applyDefaultSpatialBindingCandidates()
  spatialBindingEditorOpen.value = true
}

function openEditSpatialBinding(binding: SceneSpatialBinding) {
  editingSpatialBindingId.value = binding.id ?? null
  spatialBindingDraft.value = createSpatialBindingDraft(binding)
  spatialBindingEditorOpen.value = true
}

function cancelSpatialBindingEdit() {
  editingSpatialBindingId.value = null
  spatialBindingEditorOpen.value = false
  spatialBindingDraft.value = createSpatialBindingDraft()
}

function updateSpatialBindingDraftFromMap(value: SceneSpatialBinding) {
  spatialBindingDraft.value = value
}

function selectSpatialBindingFromMap(bindingId: string) {
  const binding = spatialBindingRows.value.find((item) => item.id === bindingId)
  if (binding) openEditSpatialBinding(binding)
}

async function saveSpatialBindingEdit() {
  if (!activeScene.value || !spatialBindingDraft.value.targetId.trim()) return
  const binding = createSpatialBindingDraft({
    ...spatialBindingDraft.value,
    targetId: spatialBindingDraft.value.targetId.trim(),
    label: spatialBindingDraft.value.label?.trim() || spatialBindingDraft.value.targetId.trim(),
  })
  const bindingId = editingSpatialBindingId.value
  const ok = bindingId
    ? await store.updateSceneSpatialBinding(activeScene.value.id, bindingId, binding)
    : await store.addSceneSpatialBinding(activeScene.value.id, binding)
  if (ok) {
    store.showNotice(bindingId ? '空间绑定已保存' : '空间绑定已添加')
    cancelSpatialBindingEdit()
  }
}

async function deleteSpatialBinding(binding: SceneSpatialBinding) {
  if (!activeScene.value || !binding.id) return
  if (!window.confirm(`删除空间绑定「${binding.label || binding.targetId}」？`)) return
  const ok = await store.removeSceneSpatialBinding(activeScene.value.id, binding.id)
  if (ok) {
    store.showNotice('空间绑定已删除')
    cancelSpatialBindingEdit()
  }
}

async function saveDeviceEdit() {
  if (!activeScene.value || !deviceDraft.value.name.trim()) return
  const editingIndex = editingDeviceIndex.value
  const isCreate = editingIndex === null
  const device = createDeviceDraft({
    ...deviceDraft.value,
    name: deviceDraft.value.name.trim(),
  })
  const ok =
    isCreate
      ? await store.addSceneDevice(activeScene.value.id, device)
      : await store.updateSceneDevice(activeScene.value.id, editingIndex, device)
  if (ok) {
    store.showNotice(isCreate ? '设备已添加' : '设备已保存')
    cancelDeviceEdit()
  }
}

async function deleteDevice(index: number) {
  if (!activeScene.value) return
  const device = activeScene.value.devices[index]
  if (!window.confirm(`删除设备「${device?.name ?? index + 1}」？`)) return
  const ok = await store.removeSceneDevice(activeScene.value.id, index)
  if (ok) {
    store.showNotice('设备已删除')
    cancelDeviceEdit()
  }
}

async function checkDevice(index: number) {
  if (!activeScene.value) return
  const device = activeScene.value.devices[index]
  if (!device) return
  const endpoint = (device.endpoint ?? '').trim()
  if (!endpoint) {
    store.showNotice('请先填写设备地址', 'error')
    return
  }

  checkingDeviceIndex.value = index
  try {
    const result = await store.checkSceneDevice(activeScene.value.id, index)
    if (result) store.showNotice(result.check.message, result.check.ok ? 'success' : 'error')
  } catch (error) {
    store.showNotice(error instanceof Error ? error.message : '设备检查失败', 'error')
  } finally {
    checkingDeviceIndex.value = null
  }
}

function deleteScene(sceneId: number, sceneName: string) {
  if (!window.confirm(`删除场景「${sceneName}」？相关任务也会解除。`)) return
  void store.removeScene(sceneId)
}

async function copyEndpoint(value: string) {
  const text = value.trim()
  if (!text) return
  const copied = await copyText(text)
  store.showNotice(copied ? '地址已复制' : '复制失败，请手动复制', copied ? 'success' : 'error')
}

async function copyText(text: string) {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text)
      return true
    }
  } catch {
    // fallback below
  }

  try {
    const input = document.createElement('textarea')
    input.value = text
    input.setAttribute('readonly', 'true')
    input.style.position = 'fixed'
    input.style.left = '-9999px'
    document.body.appendChild(input)
    input.select()
    const copied = document.execCommand('copy')
    document.body.removeChild(input)
    return copied
  } catch {
    return false
  }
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
    data_replay: '数据',
  }
  return labels[capability] ?? capability
}

function formatCapabilities(capabilities: DeviceCapability[]) {
  return capabilities.length ? capabilities.map(getCapabilityLabel).join(' / ') : '未识别能力'
}
</script>

<template>
  <MonitorShell page-key="scene" left-cap="场景接入" right-cap="场景详情">
      <template #stage>
        <div class="monitor-stage">
          <SceneMapWorkbench
            :scene-id="activeScene?.id"
            :scene-name="activeScene?.name"
            :map-config="sceneMapConfig"
            :binding-draft="spatialBindingDraft"
            :editing="spatialBindingEditorOpen"
            @update:binding-draft="updateSpatialBindingDraftFromMap"
            @select-binding="selectSpatialBindingFromMap"
          />
      </div>
    </template>

    <template #left>
      <div class="section-card scene-access-panel">
        <div class="scene-access-panel-head">
          <span>场景列表</span>
          <button class="scene-panel-add" type="button" @click="store.openModal('scene')">新增场景</button>
        </div>
        <div v-if="hasSceneCards" class="scene-panel-list">
          <article v-for="scene in sceneCards" :key="scene.id" class="scene-panel-item">
            <button
              class="scene-panel-main"
              type="button"
              :class="{ active: activeScene?.id === scene.id }"
              @click="store.setActiveScene(scene.id)"
            >
              <span>场景{{ scene.index }}</span>
              <strong>{{ scene.name }}</strong>
            </button>
            <button class="scene-panel-delete" type="button" @click="deleteScene(scene.id, scene.name)">删除</button>
            <small>{{ scene.detail }}</small>
          </article>
        </div>
        <div v-else class="scene-panel-empty">{{ sceneEmptyText }}</div>
      </div>
    </template>

    <template #right>
      <div class="section-card scene-compact-card">
        <strong>{{ activeSceneView?.title ?? activeScene?.name ?? '场景详情' }}</strong>
        <span>{{ activeSceneView?.summary ?? `${activeScene?.roadnetFmt ?? '-'} · ${activeScene?.dataMode ?? '-'} · ${deviceRows.length} 台设备` }}</span>
      </div>

      <div v-if="environmentRows.length" class="section-card scene-device-main-card">
        <div class="section-title scene-section-title-row">
          <span>运行环境配置</span>
        </div>
        <div class="adapter-asset-list">
          <article v-for="item in environmentRows" :key="item.label" class="adapter-asset-card">
            <strong>{{ item.label }}</strong>
            <small>{{ item.value }}</small>
          </article>
        </div>
      </div>

      <div class="section-card scene-device-main-card">
        <div class="section-title scene-section-title-row">
          <span>场景设备配置</span>
          <button class="scene-subtle-btn" type="button" @click="openAddDevice">添加设备</button>
        </div>
        <div v-if="deviceRows.length" class="scene-device-card-list">
          <article v-for="device in deviceRows" :key="`${device.name}-${device.index}`" class="scene-device-card">
            <div class="scene-device-card-main">
              <strong>{{ device.name }}</strong>
              <span>{{ device.type }} · {{ device.capabilityLabel }}</span>
              <small>{{ device.endpointLabel || '未配置地址' }}</small>
            </div>
            <span
              class="device-status-pill"
              :class="{
                ok: device.status === '已连接',
                warn: device.status === '回放中' || device.status === '无法验证',
                fail: device.status === '异常',
              }"
            >
              {{ device.status || '待连接' }}
            </span>
            <div class="scene-device-card-actions">
              <button v-if="device.endpoint" class="table-link-btn" type="button" @click="copyEndpoint(device.endpoint)">复制</button>
              <button class="table-link-btn" type="button" @click="openEditDevice(device.index - 1)">编辑</button>
              <button
                class="table-link-btn"
                type="button"
                :disabled="checkingDeviceIndex === device.index - 1"
                @click="checkDevice(device.index - 1)"
              >
                {{ checkingDeviceIndex === device.index - 1 ? '检查中' : '检查' }}
              </button>
              <button class="table-link-btn danger" type="button" @click="deleteDevice(device.index - 1)">删除</button>
            </div>
          </article>
        </div>
        <div v-else class="scene-panel-empty">暂无设备</div>
      </div>

      <div class="section-card scene-device-main-card">
        <div class="section-title scene-section-title-row">
          <span>场景接入检查</span>
          <button
            class="scene-subtle-btn"
            type="button"
            :disabled="!activeScene || activeContextLoading"
            @click="activeScene && store.refreshSceneContext(activeScene.id)"
          >
            {{ activeContextLoading ? '检查中' : '刷新' }}
          </button>
        </div>
        <div v-if="readinessItems.length" class="adapter-readiness-grid">
          <div v-for="item in readinessItems" :key="item.key" class="adapter-readiness-item" :class="{ ok: item.ready }">
            <span>{{ item.label }}</span>
            <strong>{{ item.ready ? '已就绪' : '待完善' }}</strong>
          </div>
        </div>
        <div v-if="activeAdapterReadiness?.issues?.length" class="adapter-issue-list">
          <span v-for="issue in activeAdapterReadiness.issues" :key="`${issue.key}-${issue.message}`">
            {{ issue.message }}
          </span>
        </div>
        <div v-else-if="!activeContextError" class="adapter-issue-list ok">
          <span>{{ activeSceneView?.readyMessage || '场景接入上下文已就绪' }}</span>
        </div>
        <div v-if="activeContextError" class="adapter-issue-list fail">
          <span>{{ activeContextError }}</span>
        </div>
      </div>

      <div class="section-card scene-device-main-card">
        <div class="section-title scene-section-title-row">
          <span>场景数据源</span>
          <button class="scene-subtle-btn" type="button" @click="openAddDataSource">添加数据源</button>
        </div>
        <div v-if="visibleDataSourceRows.length" class="adapter-asset-list">
          <article v-for="source in visibleDataSourceRows" :key="source.id ?? source.name" class="adapter-asset-card">
            <strong>{{ source.name }}</strong>
            <span>{{ source.sourceType === 'online' ? '在线数据' : '离线数据' }} · {{ source.status ?? 'ready' }}</span>
            <small>{{ source.endpoint || '未配置地址' }}</small>
            <div class="scene-device-card-actions">
              <button class="table-link-btn" type="button" @click="openEditDataSource(source)">编辑</button>
              <button class="table-link-btn danger" type="button" @click="deleteDataSource(source)">删除</button>
            </div>
          </article>
        </div>
        <div v-else class="scene-panel-empty">暂无数据源</div>
        <div v-if="dataSourceEditorOpen" class="scene-device-editor">
          <strong>{{ editingDataSourceId ? '编辑数据源' : '添加数据源' }}</strong>
          <label class="scene-device-editor-row">
            <span>名称</span>
            <input v-model="dataSourceDraft.name" type="text" placeholder="数据源名称" />
          </label>
          <label class="scene-device-editor-row">
            <span>类型</span>
            <select v-model="dataSourceDraft.sourceType">
              <option value="online">在线数据</option>
              <option value="offline">离线数据</option>
            </select>
          </label>
          <label class="scene-device-editor-row">
            <span>地址</span>
            <input v-model="dataSourceDraft.endpoint" type="text" placeholder="流地址 / 文件路径 / Topic" />
          </label>
          <div class="scene-device-editor-row">
            <span>状态</span>
            <strong>{{ dataSourceDraft.status || '由后端判定' }}</strong>
          </div>
          <div class="scene-device-editor-actions">
            <button class="scene-mini-btn ghost" type="button" @click="cancelDataSourceEdit">取消</button>
            <button
              class="scene-mini-btn success"
              type="button"
              :disabled="!dataSourceDraft.name.trim() || store.workspaceSaving"
              @click="saveDataSourceEdit"
            >
              {{ store.workspaceSaving ? '保存中' : '保存数据源' }}
            </button>
          </div>
        </div>
      </div>

      <div class="section-card scene-device-main-card">
        <div class="section-title scene-section-title-row">
          <span>空间绑定</span>
          <button class="scene-subtle-btn" type="button" @click="openAddSpatialBinding">添加绑定</button>
        </div>
        <div v-if="spatialBindingRows.length" class="adapter-asset-list">
          <article v-for="binding in spatialBindingRows" :key="binding.id ?? binding.targetId" class="adapter-asset-card">
            <strong>{{ binding.label || binding.targetId }}</strong>
            <span>{{ binding.targetType }} -> {{ binding.roadnetElementType }}</span>
            <small>{{ binding.roadnetElementId || '坐标绑定' }}</small>
            <div class="scene-device-card-actions">
              <button class="table-link-btn" type="button" @click="openEditSpatialBinding(binding)">编辑</button>
              <button class="table-link-btn danger" type="button" @click="deleteSpatialBinding(binding)">删除</button>
            </div>
          </article>
        </div>
        <div v-else class="scene-panel-empty">暂无空间绑定</div>
        <div v-if="spatialBindingEditorOpen" class="scene-device-editor">
          <strong>{{ editingSpatialBindingId ? '编辑空间绑定' : '添加空间绑定' }}</strong>
          <label class="scene-device-editor-row">
            <span>目标类型</span>
            <select v-model="spatialBindingDraft.targetType">
              <option value="device">设备</option>
              <option value="dataSource">数据源</option>
              <option value="signal">信号机</option>
              <option value="busStop">公交站</option>
              <option value="busSegment">公交区段</option>
              <option value="detector">检测器</option>
              <option value="custom">自定义</option>
            </select>
          </label>
          <label class="scene-device-editor-row">
            <span>目标 ID</span>
            <select v-if="targetCandidates.length" v-model="targetCandidateKey">
              <option v-for="candidate in targetCandidates" :key="makeCandidateKey(candidate.type, candidate.id)" :value="makeCandidateKey(candidate.type, candidate.id)">
                {{ formatCandidateOption(candidate) }}
              </option>
            </select>
            <input v-else v-model="spatialBindingDraft.targetId" type="text" placeholder="设备 / 数据源 / 对象 ID" />
            <small v-if="selectedTargetCandidate">{{ selectedTargetCandidate.source }}</small>
          </label>
          <label class="scene-device-editor-row">
            <span>路网元素</span>
            <select v-model="spatialBindingDraft.roadnetElementType">
              <option value="lane">lane</option>
              <option value="junction">junction</option>
              <option value="edge">edge</option>
              <option value="stop">stop</option>
              <option value="area">area</option>
              <option value="coordinate">coordinate</option>
            </select>
          </label>
          <label class="scene-device-editor-row">
            <span>元素 ID</span>
            <select v-if="roadnetElementCandidates.length" v-model="roadnetElementCandidateKey">
              <option
                v-for="candidate in roadnetElementCandidates"
                :key="makeCandidateKey(candidate.type, candidate.id)"
                :value="makeCandidateKey(candidate.type, candidate.id)"
              >
                {{ formatCandidateOption(candidate) }}
              </option>
            </select>
            <input v-else v-model="spatialBindingDraft.roadnetElementId" type="text" placeholder="lane / junction / 坐标标签" />
            <small v-if="selectedRoadnetElementCandidate">{{ selectedRoadnetElementCandidate.source }}</small>
          </label>
          <label class="scene-device-editor-row">
            <span>标签</span>
            <input v-model="spatialBindingDraft.label" type="text" placeholder="显示名称" />
          </label>
          <div class="scene-device-editor-row">
            <span>地图点位</span>
            <strong>{{ bindingPositionSummary }}</strong>
          </div>
          <div class="scene-device-editor-row">
            <span>覆盖范围</span>
            <strong>{{ bindingCoverageSummary }}</strong>
          </div>
          <div class="scene-device-editor-actions">
            <button class="scene-mini-btn ghost" type="button" @click="cancelSpatialBindingEdit">取消</button>
            <button
              class="scene-mini-btn success"
              type="button"
              :disabled="!spatialBindingDraft.targetId.trim() || store.workspaceSaving"
              @click="saveSpatialBindingEdit"
            >
              {{ store.workspaceSaving ? '保存中' : '保存绑定' }}
            </button>
          </div>
        </div>
      </div>

      <div class="section-card scene-device-main-card">
        <div class="scene-roadnet-brief">
          <div v-for="item in roadnetDetails" :key="item.label">
            <span>{{ item.label }}</span>
            <strong>{{ item.value }}</strong>
          </div>
        </div>

        <div v-if="deviceEditorOpen" class="scene-device-editor">
          <strong>{{ editingDeviceIndex === null ? '添加设备' : '编辑设备' }}</strong>
          <label class="scene-device-editor-row">
            <span>类型</span>
            <select v-model="deviceDraft.type">
              <option v-for="item in store.sceneDeviceTypeOptions" :key="item.value" :value="item.label">
                {{ item.label }}
              </option>
            </select>
          </label>
          <label class="scene-device-editor-row">
            <span>名称</span>
            <input v-model="deviceDraft.name" type="text" placeholder="设备名称" />
          </label>
          <label class="scene-device-editor-row">
            <span>厂商</span>
            <select v-model="deviceDraft.vendor">
              <option v-for="item in store.sceneDeviceVendorOptions" :key="item.value" :value="item.label">
                {{ item.label }}
              </option>
            </select>
          </label>
          <label class="scene-device-editor-row">
            <span>协议</span>
            <select v-model="deviceDraft.proto">
              <option v-for="item in store.sceneDeviceProtoOptions" :key="item.value" :value="item.label">
                {{ item.label }}
              </option>
            </select>
          </label>
          <label class="scene-device-editor-row">
            <span>地址</span>
            <input v-model="deviceDraft.endpoint" type="text" placeholder="IP / RTSP / Topic" />
          </label>
          <label class="scene-device-editor-row">
            <span>数据</span>
            <input v-model="deviceDraft.dataConfig" type="text" placeholder="数据配置" />
          </label>
          <label class="scene-device-editor-row">
            <span>状态</span>
            <select v-model="deviceDraft.status">
              <option value="待连接">待连接</option>
              <option value="已连接">已连接</option>
              <option value="异常">异常</option>
              <option value="无法验证">无法验证</option>
              <option value="回放中">回放中</option>
            </select>
          </label>
          <div class="scene-device-editor-actions">
            <button class="scene-mini-btn ghost" type="button" @click="cancelDeviceEdit">取消</button>
            <button
              class="scene-mini-btn success"
              type="button"
              :disabled="!deviceDraft.name.trim() || store.workspaceSaving"
              @click="saveDeviceEdit"
            >
              {{ store.workspaceSaving ? '保存中' : '保存设备' }}
            </button>
          </div>
        </div>
      </div>
    </template>
  </MonitorShell>
</template>
