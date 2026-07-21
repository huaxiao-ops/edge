import type {
  AlgoEntry,
  OptionItem,
  DeviceCapability,
  PerceptionResultFrame,
  PerceptionTaskSnapshot,
  SceneDevice,
  TaskRecord,
} from '../data/monitorData'
import { apiFetch, resolveMonitorAssetUrl } from './workspaceApi'
import type { ApiFetchOptions } from './workspaceApi'
import type { ControlRuntimeMapConfig } from './controlApi'

interface PerceptionEnvelope {
  ok: boolean
  error?: string
  message?: string
}

interface AlgorithmsEnvelope extends PerceptionEnvelope {
  algorithms: AlgoEntry[]
}

interface TaskEnvelope extends PerceptionEnvelope {
  task: PerceptionTaskSnapshot
}

interface SensorTaskRecordEnvelope extends PerceptionEnvelope {
  task: TaskRecord
}

interface ResultsEnvelope extends PerceptionEnvelope {
  task: PerceptionTaskSnapshot
  frames: PerceptionResultFrame[]
  nextSince: number
  empty: boolean
  view: SensorResultView
}

export interface SensorRuntimeDevice extends SceneDevice {
  id: string
  capabilities: DeviceCapability[]
  connected: boolean
}

export interface SensorTaskRuntimeBinding {
  taskId: number
  sceneId: number | null
  status: string
  statusLabel: string
  focusPointId: string | null
  requiredCapabilities: DeviceCapability[]
  devices: SensorRuntimeDevice[]
  runnable: boolean
  canSave?: boolean
  issue: string
  checkSummary?: string
  dataSourceCheck?: {
    sourceId: string
    sourceName: string
    sourceType: string
    endpoint: string
    status: 'ready' | 'error' | string
    issue: string
    detail: string
  }
  bindingLabel: string
  actions: Array<{
    key: 'start' | 'stop'
    label: string
    enabled: boolean
    disabledReason: string
  }>
}

export interface SensorSceneRuntime {
  sceneId: number | null
  devices: SensorRuntimeDevice[]
  deviceGroups: Array<{
    key: string
    label: string
    capabilities: DeviceCapability[]
    devices: SensorRuntimeDevice[]
  }>
  selectedDeviceSummary: string
  tasks: SensorTaskRuntimeBinding[]
  readiness: {
    deviceCount: number
    connectedDeviceCount: number
    runnableSenseTaskCount: number
    runningSenseTaskCount: number
  }
  footerStats: Array<{
    key: string
    label: string
    value: string
  }>
}

export interface SensorResultView {
  sceneId?: number | null
  taskId?: number
  runId?: string
  mode: 'roadnet' | 'object' | 'event' | 'state'
  sceneName: string
  summary: string
  cameraTitle: string
  panelTitle: string
  media: {
    cameraUrl?: string | null
    cameraType?: string | null
    bevUrl?: string | null
    bevType?: string | null
  }
  objects: Array<{
    id: string
    type: string
    label?: string
    center?: { x: number; y: number }
    timestamp?: number
    simTimeS?: number
    longitude?: number
    latitude?: number
    speedKph?: number
    speedMps?: number
    headingDeg?: number
    edgeId?: string
    laneId?: string
    lanePositionM?: number
    positionM?: number
    distanceToJ9StopLineM?: number
    stage?: string
    targetBus?: boolean
  }>
  events: Array<{
    id: string
    label: string
    type?: string
    busId?: string
    stationId?: string
    stationName?: string
    eventKind?: string
    fieldLabel?: string
    simTimeS?: number
    relativeSimTimeS?: number
    eventTime?: number
  }>
  states: Array<{
    id: string
    type: string
    label: string
    laneId?: string
    queueVehicleCount?: number
    queueLengthM?: number
    stoppedVehicleCount?: number
    averageSpeedKph?: number
    tailPositionM?: number
    frontQueueVehicles?: string[]
    runState?: string
  }>
  objectStats: string[]
  stateStats: string[]
  badges: string[]
  mapConfig?: ControlRuntimeMapConfig
}

export interface SensorPageTaskView {
  id: number
  typeName: string
  algoName: string
  algoKey: string
  status: string
  sceneId: number | null
  sceneLabel: string
  paramLabel: string
  dataLabel: string
  bindingLabel: string
  runnable: boolean
  statusLabel: string
  actions: Array<{
    key: 'start' | 'stop'
    label: string
    enabled: boolean
    disabledReason: string
  }>
}

export interface SensorPageView {
  sceneId: number | null
  activeTaskId: number | null
  stageTitle: string
  stageSubtitle: string
  footerItems: string[]
  tasks: SensorPageTaskView[]
  query: string
  totalTaskCount: number
  filteredTaskCount: number
  emptyText: string
  readiness: SensorSceneRuntime['readiness'] | Record<string, never>
}

interface SensorSceneRuntimeEnvelope extends PerceptionEnvelope {
  runtime: SensorSceneRuntime
}

interface SensorPageViewEnvelope extends PerceptionEnvelope {
  view: SensorPageView
}

interface SensorBindingEnvelope extends PerceptionEnvelope {
  binding: SensorTaskRuntimeBinding
}

export interface SensorParameterPreset {
  key: string
  label: string
  description: string
  defaults: Record<string, number>
}

export interface SensorParameterField {
  key: string
  label: string
  type: 'number' | 'string' | 'boolean'
  unit?: string
  min?: number
  max?: number
  step?: number
}

export interface SensorParameterSchema {
  schemaVersion: number
  algoKey: string
  taskType: string
  presets: SensorParameterPreset[]
  fields: SensorParameterField[]
  defaultPreset: string
  summaryTemplate: string
}

export interface SensorDataSourceOption {
  value: string
  label: string
  detail: string
}

export interface SensorTaskDraftView {
  draft: {
    typeName: string
    taskTypeOptions?: OptionItem[]
    algoKey: string
    algorithmOptions?: AlgoEntry[]
    sceneBinding: 'current' | 'select'
    sceneId: number | null
    paramPreset: string
    parameterValues: Record<string, number>
    dataSource: string
    dataSourceOptions?: SensorDataSourceOption[]
    deviceIds: string[]
    controlTargetId: string
    controlTargetType: string
  }
  schema: SensorParameterSchema
  runtime: SensorSceneRuntime
  binding: SensorTaskRuntimeBinding
  summary: {
    algorithm: string
    parameter: string
    data: string
    device: string
    check: string
    dataSourceCheck: string
  }
  options: {
    taskTypes: OptionItem[]
    algorithms: AlgoEntry[]
    dataSources: SensorDataSourceOption[]
    parameterPresets: SensorParameterPreset[]
    deviceGroups: SensorSceneRuntime['deviceGroups']
  }
  canSave: boolean
}

interface SensorParameterSchemaEnvelope extends PerceptionEnvelope {
  schema: SensorParameterSchema
}

interface SensorTaskDraftEnvelope extends PerceptionEnvelope {
  draft: {
    typeName: string
    taskTypeOptions: OptionItem[]
    algoKey: string
    algorithmOptions: AlgoEntry[]
    sceneBinding: 'current' | 'select'
    sceneId: number | null
    paramPreset: string
    parameterValues: Record<string, number>
    dataSource: string
    dataSourceOptions: SensorDataSourceOption[]
    deviceIds: string[]
    controlTargetId: string
    controlTargetType: string
  }
}

interface SensorTaskDraftViewEnvelope extends PerceptionEnvelope {
  view: SensorTaskDraftView
}

interface SensorTaskDraftCheck extends Partial<TaskRecord> {
  deviceIds?: string[]
  dataSource?: string
  paramPreset?: string
  parameterValues?: Record<string, number>
}

function getPerceptionApiUrl(path: string) {
  return path
}

async function readEnvelope<T extends PerceptionEnvelope>(response: Response): Promise<T> {
  let payload: T | null = null
  try {
    payload = (await response.json()) as T
  } catch {
    payload = null
  }

  if (!response.ok) {
    throw new Error(payload?.error || payload?.message || `请求失败: ${response.status}`)
  }

  if (!payload?.ok) {
    throw new Error(payload?.error || payload?.message || '感知接口返回异常。')
  }

  return payload
}

async function requestPerception<T extends PerceptionEnvelope>(path: string, init?: ApiFetchOptions) {
  const response = await apiFetch(getPerceptionApiUrl(path), init)
  return readEnvelope<T>(response)
}

export function resolvePerceptionAssetUrl(value: string | undefined | null) {
  return resolveMonitorAssetUrl(value)
}

export async function fetchPerceptionAlgorithms() {
  const payload = await requestPerception<AlgorithmsEnvelope>('/api/perception/algorithms')
  return payload.algorithms
}

export async function fetchSensorSceneRuntime(sceneId: number, focusPointId?: string | null, deviceIds: string[] = []) {
  const params = new URLSearchParams()
  if (focusPointId) {
    params.set('focusPointId', focusPointId)
  }
  deviceIds.forEach((deviceId) => params.append('deviceIds', deviceId))
  const suffix = params.toString() ? `?${params}` : ''
  const payload = await requestPerception<SensorSceneRuntimeEnvelope>(`/api/sensor/scenes/${sceneId}/runtime${suffix}`)
  return payload.runtime
}

export async function fetchSensorPageView(input: {
  sceneId?: number | null
  activeTaskId?: number | null
  collapsedLeft?: boolean
  focusPointId?: string | null
  query?: string
} = {}) {
  const params = new URLSearchParams()
  if (typeof input.sceneId === 'number') {
    params.set('sceneId', String(input.sceneId))
  }
  if (typeof input.activeTaskId === 'number') {
    params.set('activeTaskId', String(input.activeTaskId))
  }
  if (input.collapsedLeft) {
    params.set('collapsedLeft', 'true')
  }
  if (input.focusPointId) {
    params.set('focusPointId', input.focusPointId)
  }
  if (input.query?.trim()) {
    params.set('query', input.query.trim())
  }
  const suffix = params.toString() ? `?${params}` : ''
  const payload = await requestPerception<SensorPageViewEnvelope>(`/api/sensor/page/view${suffix}`)
  return payload.view
}

export async function fetchSensorParameterSchema(input: { algoKey?: string; taskType?: string } = {}) {
  const params = new URLSearchParams()
  if (input.algoKey) {
    params.set('algoKey', input.algoKey)
  }
  if (input.taskType) {
    params.set('taskType', input.taskType)
  }
  const suffix = params.toString() ? `?${params}` : ''
  const payload = await requestPerception<SensorParameterSchemaEnvelope>(`/api/sensor/parameter-schemas${suffix}`)
  return payload.schema
}

export async function fetchSensorTaskDraft(input: { sceneId?: number | null } = {}) {
  const params = new URLSearchParams()
  if (typeof input.sceneId === 'number') {
    params.set('sceneId', String(input.sceneId))
  }
  const suffix = params.toString() ? `?${params}` : ''
  const payload = await requestPerception<SensorTaskDraftEnvelope>(`/api/sensor/tasks/draft${suffix}`)
  return payload.draft
}

export async function fetchSensorTaskDraftView(input: {
  sceneId?: number | null
  task?: SensorTaskDraftCheck
  focusPointId?: string | null
}) {
  const payload = await requestPerception<SensorTaskDraftViewEnvelope>('/api/sensor/tasks/draft/view', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      sceneId: input.sceneId ?? input.task?.sceneId ?? null,
      task: input.task ?? null,
      focusPointId: input.focusPointId ?? null,
    }),
  })
  return payload.view
}

export async function checkSensorTaskBinding(input: {
  taskId?: number
  task?: SensorTaskDraftCheck
  focusPointId?: string | null
}) {
  const taskId = input.taskId ?? input.task?.id ?? 0
  const payload = await requestPerception<SensorBindingEnvelope>(`/api/sensor/tasks/${taskId}/bindings/check`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      task: input.task ?? null,
      focusPointId: input.focusPointId ?? input.task?.binding?.focusPointId ?? null,
      binding: input.task?.binding ?? null,
    }),
  })
  return payload.binding
}

export async function createSensorTask(task: {
  typeName: string
  algoKey: string
  sceneId?: number | null
  paramPreset?: string
  parameterValues?: Record<string, number>
  dataSource?: string
  deviceIds?: string[]
  focusPointId?: string | null
}) {
  const payload = await requestPerception<SensorTaskRecordEnvelope>('/api/sensor/tasks', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ task }),
  })
  return payload.task
}

export async function updateSensorTask(taskId: number, task: Partial<TaskRecord>) {
  const payload = await requestPerception<SensorTaskRecordEnvelope>(`/api/sensor/tasks/${taskId}`, {
    method: 'PATCH',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ task }),
  })
  return payload.task
}

export async function deleteSensorTask(taskId: number) {
  await requestPerception<PerceptionEnvelope>(`/api/sensor/tasks/${taskId}`, {
    method: 'DELETE',
  })
}

export async function startPerceptionTask(
  task: TaskRecord,
  context?: {
    focusPointId?: string | null
  },
) {
  const payload = await requestPerception<TaskEnvelope>(`/api/perception/tasks/${task.id}/start`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    timeoutMs: 60000,
    body: JSON.stringify({
      focusPointId: context?.focusPointId ?? task.binding?.focusPointId ?? null,
      binding: task.binding ?? null,
    }),
  })
  return payload.task
}

export async function stopPerceptionTask(task: TaskRecord) {
  const payload = await requestPerception<TaskEnvelope>(`/api/perception/tasks/${task.id}/stop`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ task }),
  })
  return payload.task
}

export async function fetchPerceptionTaskSnapshot(taskId: number) {
  const payload = await requestPerception<TaskEnvelope>(`/api/perception/tasks/${taskId}/snapshot`)
  return payload.task
}

export async function fetchPerceptionTaskResults(taskId: number, limit = 1) {
  const params = new URLSearchParams()
  params.set('limit', String(limit))

  const payload = await requestPerception<ResultsEnvelope>(`/api/perception/tasks/${taskId}/results?${params}`)
  return payload
}
