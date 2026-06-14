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
  focusPointId: string | null
  requiredCapabilities: DeviceCapability[]
  devices: RuntimeDevice[]
  runnable: boolean
  issue: string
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
  }
}

const connectedStatuses = ['已连接', '回放中', '已加载', '在线']

export function getDeviceRuntimeId(device: SceneDevice, index: number) {
  return device.id?.trim() || device.endpoint?.trim() || device.name.trim() || `device-${index + 1}`
}

export function inferDeviceCapabilities(device: SceneDevice): DeviceCapability[] {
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

export function isRuntimeDeviceConnected(device: SceneDevice) {
  return connectedStatuses.includes(device.status ?? '')
}

export function normalizeRuntimeDevices(devices: SceneDevice[]) {
  return devices.map<RuntimeDevice>((device, index) => ({
    ...device,
    id: getDeviceRuntimeId(device, index),
    capabilities: inferDeviceCapabilities(device),
    connected: isRuntimeDeviceConnected(device),
  }))
}

export function inferTaskRequiredCapabilities(task: TaskRecord): DeviceCapability[] {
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

export function resolveSenseTaskRuntime(
  task: TaskRecord,
  scene: SceneRecord | null,
  devices: RuntimeDevice[],
  activeFocusPointId: string | null,
): SenseTaskRuntimeBinding {
  const focusPointId = task.binding?.focusPointId ?? activeFocusPointId ?? null
  const requiredCapabilities = inferTaskRequiredCapabilities(task)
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
    focusPointId,
    requiredCapabilities,
    devices: matchedDevices,
    runnable: !issue,
    issue,
  }
}

export function buildSceneRuntimeContext(input: {
  scene: SceneRecord | null
  roadnet: RoadnetSceneAsset | null
  focusPoints: SenseHotspot[]
  senseTasks: TaskRecord[]
  activeFocusPointId: string | null
}): SceneRuntimeContext {
  const devices = normalizeRuntimeDevices(input.scene?.devices ?? [])
  const senseTasks = input.senseTasks
    .filter((task) => !input.scene || task.sceneId === input.scene.id)
    .map((task) => resolveSenseTaskRuntime(task, input.scene, devices, input.activeFocusPointId))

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
    },
  }
}
