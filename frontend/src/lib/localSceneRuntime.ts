import type {
  DeviceCapability,
  SceneDevice,
  SceneRecord,
  SenseHotspot,
  TaskRecord,
} from '../data/monitorData'
import type { RoadnetSceneAsset } from './sceneMap'

export interface RuntimeDevice extends SceneDevice {
  id: string
  capabilities: DeviceCapability[]
  connected: boolean
}

export interface SenseTaskRuntimeBinding {
  task: TaskRecord
  scene: SceneRecord | null
  status: string
  statusLabel: string
  focusPointId: string | null
  requiredCapabilities: DeviceCapability[]
  devices: RuntimeDevice[]
  runnable: boolean
  issue: string
  bindingLabel: string
  actions: Array<{
    key: 'start' | 'stop'
    label: string
    enabled: boolean
    disabledReason: string
  }>
}

export interface SceneRuntimeContext {
  scene: SceneRecord | null
  roadnet: RoadnetSceneAsset | null
  focusPoints: SenseHotspot[]
  devices: RuntimeDevice[]
  senseTasks: SenseTaskRuntimeBinding[]
  readiness: {
    roadnetLoaded: boolean
    deviceCount: number
    connectedDeviceCount: number
    runnableSenseTaskCount: number
    runningSenseTaskCount: number
  }
}

const connectedStatuses = ['已连接', '回放中', '已加载', '在线']

export function getSceneDeviceId(device: SceneDevice, index: number) {
  return device.id?.trim() || device.endpoint?.trim() || device.name.trim() || `device-${index + 1}`
}

function inferLocalDeviceCapabilities(device: SceneDevice): DeviceCapability[] {
  const explicit = device.capabilities ?? []
  const text = `${device.type} ${device.proto} ${device.dataConfig ?? ''} ${device.name}`.toLowerCase()
  const inferred = new Set<DeviceCapability>(explicit)

  if (/摄像|camera|rtsp|gb\/?t?\s*28181|28181/.test(text)) inferred.add('camera_stream')
  if (/雷视|雷达|radar|fusion|融合/.test(text)) inferred.add('radar_fusion')
  if (/无人机|低空|uav|drone|mavlink/.test(text)) inferred.add('drone_stream')
  if (/rsu|v2x|路侧/.test(text)) inferred.add('rsu_v2x')
  if (/信号|signal|ntcip|相位|控制机/.test(text)) inferred.add('signal_control')
  if (/mec|边缘|compute|计算/.test(text)) inferred.add('edge_compute')
  if (/obu|车载|vehicle|probe/.test(text)) inferred.add('vehicle_probe')
  if (/回放|replay|离线/.test(text)) inferred.add('data_replay')

  return [...inferred]
}

function isLocalRuntimeDeviceConnected(device: SceneDevice) {
  return connectedStatuses.includes(device.status ?? '')
}

export function normalizeLocalRuntimeDevices(devices: SceneDevice[]) {
  return devices.map<RuntimeDevice>((device, index) => ({
    ...device,
    id: getSceneDeviceId(device, index),
    capabilities: inferLocalDeviceCapabilities(device),
    connected: isLocalRuntimeDeviceConnected(device),
  }))
}

function inferLocalTaskRequiredCapabilities(task: TaskRecord): DeviceCapability[] {
  const text = `${task.typeName} ${task.algoName} ${task.algoKey} ${task.dataSummary ?? ''}`.toLowerCase()
  const required = new Set<DeviceCapability>()

  if (/yolo|对象|目标|camera|摄像/.test(text)) required.add('camera_stream')
  if (/bev|状态|路口/.test(text)) required.add('camera_stream')
  if (/bev|状态|v2x|rsu/.test(text)) required.add('rsu_v2x')
  if (/雷视|融合|fusion|radar/.test(text)) required.add('radar_fusion')
  if (/无人机|低空|uav|drone/.test(text)) required.add('drone_stream')
  if (/事件|scene-graph|场景图/.test(text)) required.add('edge_compute')
  if (/回放|replay/.test(text)) required.add('data_replay')

  return [...(task.binding?.inputCapabilities?.length ? task.binding.inputCapabilities : required)]
}

function getTaskStatusLabel(status: string) {
  if (status === 'done') return '已完成'
  if (status === 'running') return '运行中'
  return '待运行'
}

function buildSenseTaskActions(status: string, runnable: boolean, issue: string) {
  return [
    {
      key: 'start' as const,
      label: '运行',
      enabled: status !== 'running' && runnable,
      disabledReason: status === 'running' ? '任务运行中。' : !runnable ? issue : '',
    },
    {
      key: 'stop' as const,
      label: '停止',
      enabled: status === 'running',
      disabledReason: status === 'running' ? '' : '任务尚未运行。',
    },
  ]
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

export function resolveLocalSenseTaskRuntime(
  task: TaskRecord,
  scene: SceneRecord | null,
  devices: RuntimeDevice[],
  activeFocusPointId: string | null,
): SenseTaskRuntimeBinding {
  const focusPointId = task.binding?.focusPointId ?? activeFocusPointId ?? null
  const requiredCapabilities = inferLocalTaskRequiredCapabilities(task)
  const explicitDeviceIds = new Set(task.binding?.deviceIds ?? [])
  const matchedByExplicit = explicitDeviceIds.size
    ? devices.filter((device) => explicitDeviceIds.has(device.id) || explicitDeviceIds.has(device.name))
    : []
  const matchedByCapability = devices.filter(
    (device) =>
      device.connected &&
      (!requiredCapabilities.length ||
        requiredCapabilities.some((capability) => device.capabilities.includes(capability))),
  )
  const matchedDevices = matchedByExplicit.length ? matchedByExplicit.filter((device) => device.connected) : matchedByCapability

  let issue = ''
  if (!scene) {
    issue = '感知任务未绑定场景。'
  } else if (!devices.length) {
    issue = '当前场景没有接入设备。'
  } else if (explicitDeviceIds.size && !matchedByExplicit.length) {
    issue = '已选设备不在当前场景。'
  } else if (explicitDeviceIds.size && matchedByExplicit.length && !matchedDevices.length) {
    issue = '已选设备未连接。'
  } else if (!devices.some((device) => device.connected)) {
    issue = '当前场景没有可用设备，请先完成设备检查。'
  } else if (!matchedDevices.length) {
    issue = '当前场景没有满足任务输入能力的设备。'
  }

  return {
    task,
    scene,
    status: task.status,
    statusLabel: getTaskStatusLabel(task.status),
    focusPointId,
    requiredCapabilities,
    devices: matchedDevices,
    runnable: !issue,
    issue,
    bindingLabel: !issue ? `${matchedDevices.length} 台设备 · ${formatCapabilities(requiredCapabilities)}` : issue,
    actions: buildSenseTaskActions(task.status, !issue, issue),
  }
}

export function buildLocalSceneRuntimeContext(input: {
  scene: SceneRecord | null
  roadnet: RoadnetSceneAsset | null
  focusPoints: SenseHotspot[]
  senseTasks: TaskRecord[]
  activeFocusPointId: string | null
}): SceneRuntimeContext {
  const devices = normalizeLocalRuntimeDevices(input.scene?.devices ?? [])
  const senseTasks = input.senseTasks
    .filter((task) => !input.scene || task.sceneId === input.scene.id)
    .map((task) => resolveLocalSenseTaskRuntime(task, input.scene, devices, input.activeFocusPointId))

  return {
    scene: input.scene,
    roadnet: input.roadnet,
    focusPoints: input.focusPoints,
    devices,
    senseTasks,
    readiness: {
      roadnetLoaded: !!input.roadnet,
      deviceCount: devices.length,
      connectedDeviceCount: devices.filter((device) => device.connected).length,
      runnableSenseTaskCount: senseTasks.filter((task) => task.runnable).length,
      runningSenseTaskCount: input.senseTasks.filter((task) => task.status === 'running').length,
    },
  }
}
