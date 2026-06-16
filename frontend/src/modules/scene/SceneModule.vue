<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import MonitorShell from '../../components/MonitorShell.vue'
import StageCanvas from '../../stage/StageCanvas.vue'
import { useMonitorStore } from '../../stores/monitor'
import type { DeviceCapability, SceneDevice } from '../../data/monitorData'
import { checkDeviceConnection } from '../../lib/deviceApi'

const store = useMonitorStore()
const {
  activeAdapterReadiness,
  activeRoadnet,
  activeScene,
  activeSceneContext,
  activeSceneRuntimeContext,
  filteredControlTasks,
  filteredScenes,
  filteredSenseTasks,
  sceneContextErrors,
  sceneContextLoading,
} = storeToRefs(store)
const editingDeviceIndex = ref<number | null>(null)
const deviceEditorOpen = ref(false)
const deviceDraft = ref<SceneDevice>(createDeviceDraft())
const checkingDeviceIndex = ref<number | null>(null)

const roadnetDetails = computed(() => {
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
  activeSceneRuntimeContext.value.devices.map((device, index) => ({
    ...device,
    index: index + 1,
    status: device.status ?? '待连接',
    endpointLabel: device.endpoint || device.proto,
    dataLabel: device.dataConfig || activeScene.value?.dataMode || '-',
    capabilityLabel: formatCapabilities(device.capabilities),
  })),
)

const dataSourceRows = computed(() => activeSceneContext.value?.dataSources ?? activeScene.value?.dataSources ?? [])
const spatialBindingRows = computed(() => activeSceneContext.value?.spatialBindings ?? activeScene.value?.spatialBindings ?? [])
const sumoContext = computed(() => {
  const semantic = activeSceneContext.value?.semanticObjects ?? activeScene.value?.semanticObjects ?? {}
  const sumo = semantic.sumo
  return sumo && typeof sumo === 'object' ? (sumo as Record<string, any>) : null
})
const sumoManifest = computed(() => {
  const manifest = sumoContext.value?.manifest
  return manifest && typeof manifest === 'object' ? (manifest as Record<string, any>) : null
})
const sumoPrimaryScenario = computed(() => {
  const manifest = sumoManifest.value
  const scenarios = Array.isArray(manifest?.scenarios) ? manifest.scenarios : []
  return scenarios.find((item: any) => item.id === manifest?.primaryScenarioId) ?? scenarios[0] ?? null
})
const sumoResultTables = computed(() => {
  const tables = sumoContext.value?.resultTables
  return Array.isArray(tables) ? tables.slice(0, 8) : []
})
const sumoMetricCards = computed(() => {
  const manifest = sumoManifest.value
  const stats = manifest?.roadnetStats ?? {}
  const additional = manifest?.additionalStats ?? {}
  const route = manifest?.routeStats ?? {}
  if (!manifest) return []
  return [
    { label: '车道', value: stats.laneCount ?? 0 },
    { label: '路口', value: stats.junctionCount ?? 0 },
    { label: '信号灯', value: stats.trafficLightCount ?? 0 },
    { label: '车辆', value: route.vehicleCount ?? 0 },
    { label: '公交站', value: additional.busStopCount ?? 0 },
    { label: '检测器', value: additional.detectorCount ?? 0 },
  ]
})
const readinessItems = computed(() => {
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

watch(
  () => activeScene.value?.id,
  () => {
    cancelDeviceEdit()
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
    const result = await checkDeviceConnection(endpoint, device.proto)
    const ok = await store.updateSceneDevice(activeScene.value.id, index, {
      ...device,
      status: result.status,
    })
    if (ok) {
      store.showNotice(result.message, result.ok ? 'success' : 'error')
    }
  } catch (error) {
    await store.updateSceneDevice(activeScene.value.id, index, {
      ...device,
      status: '异常',
    })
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
    data_replay: '回放',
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
        <StageCanvas mode="scene" />
        <div class="stage-caption stage-caption-scene">
          <strong>{{ activeScene?.name ?? '场景路网' }}</strong>
          <span>
            {{
              activeScene
                ? `${activeScene.roadnetSourceType === 'imported' ? '导入路网' : '已有路网'} · ${activeScene.roadnetFmt} · ${activeScene.dataMode}`
                : '选择场景后查看路网与设备挂接'
            }}
          </span>
        </div>
        <div class="stage-footer">
          <span>场景 {{ filteredScenes.length }}</span>
          <span>设备 {{ activeScene?.devices.length ?? 0 }}</span>
          <span>任务 {{ filteredSenseTasks.length + filteredControlTasks.length }}</span>
        </div>
      </div>
    </template>

    <template #left>
      <div class="section-card scene-access-panel">
        <div class="scene-access-panel-head">
          <span>场景列表</span>
          <button class="scene-panel-add" type="button" @click="store.openModal('scene')">新增场景</button>
        </div>
        <div v-if="filteredScenes.length" class="scene-panel-list">
          <article v-for="(scene, index) in filteredScenes" :key="scene.id" class="scene-panel-item">
            <button
              class="scene-panel-main"
              type="button"
              :class="{ active: activeScene?.id === scene.id }"
              @click="store.setActiveScene(scene.id)"
            >
              <span>场景{{ index + 1 }}</span>
              <strong>{{ scene.name }}</strong>
            </button>
            <button class="scene-panel-delete" type="button" @click="deleteScene(scene.id, scene.name)">删除</button>
            <small>{{ scene.roadnetSourceType === 'imported' ? scene.roadnetFileName ?? '导入路网' : scene.dataMode }}</small>
          </article>
        </div>
        <div v-else class="scene-panel-empty">无匹配场景</div>
      </div>
    </template>

    <template #right>
      <div class="section-card scene-compact-card">
        <strong>{{ activeScene?.name ?? '场景详情' }}</strong>
        <span>{{ activeScene?.roadnetFmt ?? '-' }} · {{ activeScene?.dataMode ?? '-' }} · {{ deviceRows.length }} 台设备</span>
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
          <span>场景接入上下文已就绪</span>
        </div>
        <div v-if="activeContextError" class="adapter-issue-list fail">
          <span>{{ activeContextError }}</span>
        </div>
      </div>

      <div class="section-card scene-device-main-card">
        <div class="section-title scene-section-title-row">
          <span>场景数据源</span>
          <small>{{ dataSourceRows.length }} 项</small>
        </div>
        <div v-if="dataSourceRows.length" class="adapter-asset-list">
          <article v-for="source in dataSourceRows" :key="source.id ?? source.name" class="adapter-asset-card">
            <strong>{{ source.name }}</strong>
            <span>{{ source.sourceType === 'online' ? '在线数据' : '离线数据' }} · {{ source.status ?? 'ready' }}</span>
            <small>{{ source.endpoint || '未配置地址' }}</small>
          </article>
        </div>
        <div v-else class="scene-panel-empty">暂无数据源</div>
      </div>

      <div v-if="sumoManifest" class="section-card scene-device-main-card">
        <div class="section-title scene-section-title-row">
          <span>SUMO 场景属性</span>
          <small>{{ sumoManifest.scenarioCount ?? 0 }} 个配置</small>
        </div>
        <div class="sumo-scene-summary">
          <strong>{{ sumoPrimaryScenario?.name ?? sumoManifest.name }}</strong>
          <span>{{ sumoPrimaryScenario?.sumocfg || sumoPrimaryScenario?.netFile }}</span>
        </div>
        <div class="sumo-metric-grid scene-sumo-metrics">
          <div v-for="item in sumoMetricCards" :key="item.label">
            <span>{{ item.label }}</span>
            <strong>{{ item.value }}</strong>
          </div>
        </div>
        <div class="sumo-contract-row">
          <span>TraCI</span>
          <strong>{{ sumoContext?.traciContract?.status === 'not_connected' ? '接口已定义' : sumoContext?.traciContract?.status }}</strong>
        </div>
      </div>

      <div v-if="sumoResultTables.length" class="section-card scene-device-main-card">
        <div class="section-title scene-section-title-row">
          <span>SUMO 结果表</span>
          <small>{{ sumoResultTables.length }} 项</small>
        </div>
        <div class="adapter-asset-list">
          <article v-for="table in sumoResultTables" :key="table.path" class="adapter-asset-card">
            <strong>{{ table.name }}</strong>
            <span>{{ table.type === 'csv' ? 'CSV' : '文档' }} · {{ table.rows ?? '-' }} 行</span>
            <small>{{ table.path }}</small>
          </article>
        </div>
      </div>

      <div class="section-card scene-device-main-card">
        <div class="section-title scene-section-title-row">
          <span>空间绑定</span>
          <small>{{ spatialBindingRows.length }} 项</small>
        </div>
        <div v-if="spatialBindingRows.length" class="adapter-asset-list">
          <article v-for="binding in spatialBindingRows" :key="binding.id ?? binding.targetId" class="adapter-asset-card">
            <strong>{{ binding.label || binding.targetId }}</strong>
            <span>{{ binding.targetType }} -> {{ binding.roadnetElementType }}</span>
            <small>{{ binding.roadnetElementId || '坐标绑定' }}</small>
          </article>
        </div>
        <div v-else class="scene-panel-empty">暂无空间绑定</div>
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
