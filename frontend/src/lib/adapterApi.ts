import type {
  AdapterReadiness,
  RoadnetId,
  RoadnetSourceType,
  SceneDataSource,
  SceneDevice,
  SceneRecord,
  SupportedRoadnetFormat,
  SceneSpatialBinding,
} from '../data/monitorData'
import type { RoadnetSceneAsset } from './sceneMap'
import type { MonitorWorkspaceSnapshot } from './workspaceApi'
import type { WorkspaceBuiltinSceneDraft } from './workspaceApi'
import type { WorkspaceImportedSceneDraft } from './workspaceApi'
import { apiFetch } from './workspaceApi'

export interface SceneContext {
  scene: SceneRecord
  roadnetAsset: RoadnetSceneAsset | null
  devices: SceneRecord['devices']
  dataSources: SceneDataSource[]
  spatialBindings: SceneSpatialBinding[]
  semanticObjects: Record<string, unknown>
  readiness: AdapterReadiness
  mapConfig: SceneMapConfig
}

export interface SceneMapFeatureCollection {
  type: 'FeatureCollection'
  features: Array<{
    type: 'Feature'
    id?: string | number
    geometry: Record<string, unknown>
    properties: Record<string, unknown>
  }>
}

export interface SceneMapSource {
  url?: string
  data?: SceneMapFeatureCollection
  type?: 'FeatureCollection'
  features?: SceneMapFeatureCollection['features']
}

export interface SceneMapConfig {
  schemaVersion: number
  engine: 'maplibre'
  coordinateReference: {
    kind: 'wgs84' | 'local'
    units: string
    sourceCrs?: string
    label: string
  }
  bounds: [number, number, number, number]
  displayTransform: {
    type: 'identity' | 'affine'
    sourceBounds: [number, number, number, number]
    displayBounds: [number, number, number, number]
  }
  sources: {
    roads: SceneMapSource
    areas: SceneMapSource
    nodes: SceneMapSource
  }
  features: {
    devices: SceneMapFeatureCollection
    dataSources: SceneMapFeatureCollection
    bindings: SceneMapFeatureCollection
    coverage: SceneMapFeatureCollection
    semanticObjects: SceneMapFeatureCollection
  }
  capabilities: {
    selectRoadElement: boolean
    placeBinding: boolean
    drawCoverage: boolean
    coverageTypes: Array<'Polygon' | 'Circle' | 'Sector'>
    basemap: boolean
    nodeDisplayMode: 'always' | 'selection-only'
  }
  basemap: {
    available: boolean
    enabled: boolean
    styleUrl: string
    tileUrl: string
  }
  status: {
    deviceCount: number
    dataSourceCount: number
    bindingCount: number
    unboundDeviceCount: number
  }
}

export interface AdapterScenePageView {
  query: string
  totalSceneCount: number
  filteredSceneCount: number
  emptyText: string
  activeSceneId: number | null
  stage: {
    title: string
    subtitle: string
    footerItems: string[]
  }
  scenes: Array<{
    id: number
    index: number
    name: string
    detail: string
    roadnetSourceType?: RoadnetSourceType
    roadnetFmt?: string
    dataMode?: string
  }>
  activeScene: {
    id: number
    title: string
    summary: string
    roadnetDetails: Array<{ label: string; value: string }>
    deviceRows: Array<
      SceneDevice & {
        index: number
        status: string
        endpointLabel: string
        dataLabel: string
        capabilityLabel: string
      }
    >
    dataSources: SceneDataSource[]
    spatialBindings: SceneSpatialBinding[]
    readiness: AdapterReadiness
    readinessItems: Array<{ key: string; label: string; ready: boolean }>
    readyMessage: string
  } | null
}

interface AdapterEnvelope {
  ok: boolean
  error?: string
}

interface ContextEnvelope extends AdapterEnvelope {
  context: SceneContext
}

interface AdapterScenePageViewEnvelope extends AdapterEnvelope {
  view: AdapterScenePageView
}

interface ReadinessEnvelope extends AdapterEnvelope {
  readiness: AdapterReadiness
}

interface RoadnetAssetEnvelope extends AdapterEnvelope {
  asset: RoadnetSceneAsset
}

export interface AdapterSceneDraftValidation {
  canSave: boolean
  issue: string
  issues: Array<{ key: string; level: 'error' | 'warning'; message: string }>
  roadnetAccept: string
  normalized: {
    roadnetSourceType: RoadnetSourceType
    roadnetFormat: SupportedRoadnetFormat
    sumoImportMode: 'package-path' | 'package-zip' | 'net-file'
    environmentType: 'real' | 'simulation'
    dataSourceName: string
    dataSourceType: SceneDataSource['sourceType']
  }
}

export interface AdapterSceneDraft {
  name: string
  roadnetSourceType: RoadnetSourceType
  builtinRoadnetId: RoadnetId
  roadnetFormat: SupportedRoadnetFormat
  dataMode: string
  roadnetFileName: string
  sumoImportMode: 'package-path' | 'package-zip' | 'net-file'
  sumoPackagePath: string
  sumoPackageFileName: string
  coordinateMode: 'auto' | 'wgs84' | 'local'
  sourceCrs: string
  environmentType: 'real' | 'simulation'
  dataSourceName: string
  dataSourceEndpoint: string
  dataSourceType: SceneDataSource['sourceType']
  roadnetAccept: Record<SupportedRoadnetFormat, string>
  sumoImportModeOptions: Array<{ value: string; label: string }>
  validation: AdapterSceneDraftValidation
}

export interface AdapterSceneDraftView {
  draft: AdapterSceneDraft & AdapterSceneDraftCheckInput
  validation: AdapterSceneDraftValidation
  summary: {
    roadnet: string
    dataSource: string
    environment?: string
    device: string
    check: string
  }
  counts: {
    deviceCount: number
    warningCount: number
    errorCount: number
  }
  canSave: boolean
}

export interface AdapterSceneDraftCheckInput {
  name?: string
  roadnetSourceType: RoadnetSourceType
  builtinRoadnetId: RoadnetId
  roadnetFormat: SupportedRoadnetFormat
  roadnetFileName?: string
  roadnetFileSelected?: boolean
  sumoImportMode: 'package-path' | 'package-zip' | 'net-file'
  sumoPackagePath?: string
  sumoPackageFileName?: string
  sumoPackageFileSelected?: boolean
  coordinateMode?: 'auto' | 'wgs84' | 'local'
  sourceCrs?: string
  environmentType?: 'real' | 'simulation'
  dataSourceName?: string
  dataSourceEndpoint?: string
  dataSourceType?: SceneDataSource['sourceType']
  dataMode?: string
  obuDeviceName?: string
  obuVehicleId?: string
  obuEndpoint?: string
  devices?: Partial<SceneDevice>[]
  perceptionSumoEnabled?: boolean
  perceptionModuleRoot?: string
  perceptionSumocfgPath?: string
  perceptionModelConfigPath?: string
  perceptionDispatchPlanPath?: string
  perceptionObuDevicesPath?: string
  perceptionOutputDir?: string
  perceptionUseGui?: boolean
}

interface SceneDraftEnvelope extends AdapterEnvelope {
  draft: AdapterSceneDraft
}

interface SceneDraftValidationEnvelope extends AdapterEnvelope {
  validation: AdapterSceneDraftValidation
}

interface SceneDraftViewEnvelope extends AdapterEnvelope {
  view: AdapterSceneDraftView
}

interface AdapterBaseSceneCreatePlan {
  validation: AdapterSceneDraftValidation
  requiresRoadnetFile: boolean
  requiresSumoPackagePath: boolean
  requiresSumoPackageZip: boolean
}

export type AdapterSceneCreatePlan =
  | (AdapterBaseSceneCreatePlan & {
      mode: 'builtin'
      scene: WorkspaceBuiltinSceneDraft & {
        roadnetSourceType?: RoadnetSourceType
      }
    })
  | (AdapterBaseSceneCreatePlan & {
      mode: 'sumo-package'
      scene: WorkspaceImportedSceneDraft & {
        roadnetSourceType?: RoadnetSourceType
      }
      packagePath?: string
    })
  | (AdapterBaseSceneCreatePlan & {
      mode: 'imported-roadnet'
      scene: WorkspaceImportedSceneDraft & {
        roadnetId: string
        roadnetSourceType?: RoadnetSourceType
        roadnetFileName?: string | null
      }
    })

export interface AdapterSceneCreatePlanLegacyShape {
  mode: 'builtin' | 'sumo-package' | 'imported-roadnet'
  scene: WorkspaceImportedSceneDraft & {
    roadnetId?: string
    roadnetSourceType?: RoadnetSourceType
    roadnetFileName?: string | null
  }
  packagePath?: string
  validation: AdapterSceneDraftValidation
  requiresRoadnetFile: boolean
  requiresSumoPackagePath: boolean
  requiresSumoPackageZip: boolean
}

interface SceneCreatePlanEnvelope extends AdapterEnvelope {
  plan: AdapterSceneCreatePlan
}

interface SceneCreateEnvelope extends AdapterEnvelope {
  mode: AdapterSceneCreatePlan['mode']
  plan: AdapterSceneCreatePlan
  scene: SceneRecord
  context?: SceneContext & { sumo?: Record<string, unknown> }
  manifest?: SumoPackageManifest
  workspace: MonitorWorkspaceSnapshot
}

export interface SpatialBindingCandidate {
  type: string
  id: string
  label: string
  detail: string
  source: string
  bindingDraft?: Partial<SceneSpatialBinding>
}

export interface SpatialBindingCandidates {
  sceneId: number
  targets: SpatialBindingCandidate[]
  roadnetElements: SpatialBindingCandidate[]
}

interface SpatialBindingCandidatesEnvelope extends AdapterEnvelope {
  candidates: SpatialBindingCandidates
}

interface DeviceEnvelope extends AdapterEnvelope {
  device: SceneDevice
}

export interface AdapterDeviceCheckResult {
  ok: boolean
  status: string
  message: string
  detail?: Record<string, unknown>
}

interface DeviceCheckEnvelope extends AdapterEnvelope {
  device: SceneDevice
  check: AdapterDeviceCheckResult
}

interface DataSourceEnvelope extends AdapterEnvelope {
  dataSource: SceneDataSource
}

interface SpatialBindingEnvelope extends AdapterEnvelope {
  spatialBinding: SceneSpatialBinding
}

export interface SumoPackageManifest {
  packageId: string
  name: string
  packageRoot: string
  scenarioCount: number
  primaryScenarioId: string
  scenarios: SumoScenarioManifest[]
  roadnetStats: Record<string, number>
  routeStats: Record<string, unknown>
  additionalStats: Record<string, unknown>
  resultTables: SumoResultTable[]
  busStopCount: number
  busLines: unknown[]
  busStops: unknown[]
  detectors: unknown[]
  signals: unknown[]
  warnings: Array<{ key: string; message: string }>
}

export interface SumoScenarioManifest {
  id: string
  name: string
  sumocfg: string
  netFile: string
  routeFiles: string[]
  additionalFiles: string[]
  outputFiles: string[]
  time: {
    begin: string
    end: string
    stepLength: string
  }
  roadnetStats: Record<string, number>
  routeStats: Record<string, unknown>
  additionalStats: Record<string, unknown>
  busLines: unknown[]
  busStops: unknown[]
  detectors: unknown[]
  signals: unknown[]
}

export interface SumoResultTable {
  name: string
  path: string
  type: 'csv' | 'markdown'
  rows?: number | null
  columns?: string[]
  preview?: Array<Record<string, string>> | string
}

export interface SumoResultsPayload {
  tables: SumoResultTable[]
  summary: Record<string, unknown>
}

interface SumoManifestEnvelope extends AdapterEnvelope {
  manifest: SumoPackageManifest
}

interface SumoImportEnvelope extends AdapterEnvelope {
  scene: SceneRecord
  context: SceneContext & { sumo?: Record<string, unknown> }
  manifest: SumoPackageManifest
  workspace: MonitorWorkspaceSnapshot
}

interface SumoContextEnvelope extends AdapterEnvelope {
  context: SceneContext & { sumo?: Record<string, unknown> }
}

interface SumoResultsEnvelope extends AdapterEnvelope {
  results: SumoResultsPayload
}

export interface AdapterSumoDraftInspectResult {
  manifest: SumoPackageManifest
  plan: AdapterSceneCreatePlan
  summary: {
    label: string
    primaryScenario?: SumoScenarioManifest
    metrics: Array<{ key: string; label: string; value: number | string }>
    warnings: Array<{ key: string; message: string }>
  }
}

interface SumoDraftInspectEnvelope extends AdapterEnvelope, AdapterSumoDraftInspectResult {}

function getAdapterApiUrl(path: string) {
  return path
}

async function readEnvelope<T extends AdapterEnvelope>(response: Response): Promise<T> {
  const payload = (await response.json().catch(() => null)) as T | null
  if (!response.ok) {
    throw new Error(payload?.error || `请求失败: ${response.status}`)
  }
  if (!payload?.ok) {
    throw new Error(payload?.error || 'Adapter 接口返回异常。')
  }
  return payload
}

async function requestAdapter<T extends AdapterEnvelope>(path: string, init?: RequestInit) {
  try {
    return await readEnvelope<T>(await apiFetch(getAdapterApiUrl(path), init))
  } catch (error) {
    if (error instanceof TypeError && /fetch/i.test(error.message)) {
      throw new Error('无法连接后端服务，请确认后端已启动后刷新页面。')
    }
    throw error
  }
}

export async function fetchSceneContext(sceneId: number) {
  const payload = await requestAdapter<ContextEnvelope>(`/api/adapter/scenes/${sceneId}/context`)
  return payload.context
}

export async function fetchAdapterScenePageView(input: { activeSceneId?: number | null; query?: string } = {}) {
  const params = new URLSearchParams()
  if (typeof input.activeSceneId === 'number') {
    params.set('activeSceneId', String(input.activeSceneId))
  }
  if (input.query?.trim()) {
    params.set('query', input.query.trim())
  }
  const suffix = params.toString() ? `?${params}` : ''
  const payload = await requestAdapter<AdapterScenePageViewEnvelope>(`/api/adapter/page/view${suffix}`)
  return payload.view
}

export async function fetchSceneReadiness(sceneId: number) {
  const payload = await requestAdapter<ReadinessEnvelope>(`/api/adapter/scenes/${sceneId}/readiness`)
  return payload.readiness
}

export async function fetchAdapterSceneDraft() {
  const payload = await requestAdapter<SceneDraftEnvelope>('/api/adapter/scenes/draft')
  return payload.draft
}

export async function checkAdapterSceneDraft(draft: AdapterSceneDraftCheckInput) {
  const payload = await requestAdapter<SceneDraftValidationEnvelope>('/api/adapter/scenes/draft/check', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ draft }),
  })
  return payload.validation
}

export async function fetchAdapterSceneDraftView(draft: AdapterSceneDraftCheckInput & { deviceDraft?: Partial<SceneDevice> }) {
  const payload = await requestAdapter<SceneDraftViewEnvelope>('/api/adapter/scenes/draft/view', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ draft }),
  })
  return payload.view
}

export async function fetchAdapterSceneCreatePlan(draft: AdapterSceneDraftCheckInput) {
  const payload = await requestAdapter<SceneCreatePlanEnvelope>('/api/adapter/scenes/create-plan', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ draft }),
  })
  return payload.plan
}

export async function createAdapterSceneFromDraft(input: {
  draft: AdapterSceneDraftCheckInput
  roadnetFile?: File | null
  sumoPackageZip?: File | null
}) {
  if (input.roadnetFile || input.sumoPackageZip) {
    const formData = new FormData()
    formData.append('draft', JSON.stringify(input.draft))
    if (input.roadnetFile) {
      formData.append('roadnetFile', input.roadnetFile)
    }
    if (input.sumoPackageZip) {
      formData.append('sumoPackageZip', input.sumoPackageZip)
    }
    return requestAdapter<SceneCreateEnvelope>('/api/adapter/scenes/create', {
      method: 'POST',
      body: formData,
    })
  }

  return requestAdapter<SceneCreateEnvelope>('/api/adapter/scenes/create', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ draft: input.draft }),
  })
}

export async function inspectAdapterSceneDraftSumo(input: {
  draft: AdapterSceneDraftCheckInput
  sumoPackageZip?: File | null
}) {
  if (input.sumoPackageZip) {
    const formData = new FormData()
    formData.append('draft', JSON.stringify(input.draft))
    formData.append('sumoPackageZip', input.sumoPackageZip)
    return requestAdapter<SumoDraftInspectEnvelope>('/api/adapter/scenes/sumo/inspect-draft', {
      method: 'POST',
      body: formData,
    })
  }

  return requestAdapter<SumoDraftInspectEnvelope>('/api/adapter/scenes/sumo/inspect-draft', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ draft: input.draft }),
  })
}

export async function fetchSpatialBindingCandidates(sceneId: number) {
  const payload = await requestAdapter<SpatialBindingCandidatesEnvelope>(
    `/api/adapter/scenes/${sceneId}/binding-candidates`,
  )
  return payload.candidates
}

export async function convertRoadnetAsset(input: {
  file: File
  roadnetId: RoadnetId
  name: string
  format: SupportedRoadnetFormat
  coordinateMode?: 'auto' | 'wgs84' | 'local'
  sourceCrs?: string
}) {
  const formData = new FormData()
  formData.append('roadnetFile', input.file)
  formData.append('roadnetId', input.roadnetId)
  formData.append('name', input.name)
  formData.append('format', input.format)
  formData.append('coordinateMode', input.coordinateMode ?? 'auto')
  formData.append('sourceCrs', input.sourceCrs ?? '')
  const payload = await requestAdapter<RoadnetAssetEnvelope>('/api/adapter/roadnets/convert', {
    method: 'POST',
    body: formData,
  })
  return payload.asset
}

export async function addAdapterSceneDevice(sceneId: number, device: Partial<SceneDevice>) {
  const payload = await requestAdapter<DeviceEnvelope>(`/api/scenes/${sceneId}/devices`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ device }),
  })
  return payload.device
}

export async function updateAdapterSceneDevice(sceneId: number, deviceId: string, device: Partial<SceneDevice>) {
  const payload = await requestAdapter<DeviceEnvelope>(
    `/api/scenes/${sceneId}/devices/${encodeURIComponent(deviceId)}`,
    {
      method: 'PATCH',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ device }),
    },
  )
  return payload.device
}

export async function checkAdapterDeviceDraft(device: Partial<SceneDevice>) {
  const payload = await requestAdapter<DeviceCheckEnvelope>('/api/adapter/devices/check', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ device }),
  })
  return {
    device: payload.device,
    check: payload.check,
  }
}

export async function normalizeAdapterDeviceDraft(device: Partial<SceneDevice>) {
  const payload = await requestAdapter<DeviceEnvelope>('/api/adapter/devices/normalize', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ device }),
  })
  return payload.device
}

export async function checkAdapterSceneDevice(sceneId: number, deviceId: string) {
  const payload = await requestAdapter<DeviceCheckEnvelope>(
    `/api/adapter/scenes/${sceneId}/devices/${encodeURIComponent(deviceId)}/check`,
    {
      method: 'POST',
    },
  )
  return {
    device: payload.device,
    check: payload.check,
  }
}

export async function deleteAdapterSceneDevice(sceneId: number, deviceId: string) {
  await requestAdapter<AdapterEnvelope>(`/api/scenes/${sceneId}/devices/${encodeURIComponent(deviceId)}`, {
    method: 'DELETE',
  })
}

export async function addAdapterDataSource(sceneId: number, dataSource: Partial<SceneDataSource>) {
  const payload = await requestAdapter<DataSourceEnvelope>(`/api/adapter/scenes/${sceneId}/data-sources`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ dataSource }),
  })
  return payload.dataSource
}

export async function updateAdapterDataSource(
  sceneId: number,
  sourceId: string,
  dataSource: Partial<SceneDataSource>,
) {
  const payload = await requestAdapter<DataSourceEnvelope>(
    `/api/adapter/scenes/${sceneId}/data-sources/${encodeURIComponent(sourceId)}`,
    {
      method: 'PATCH',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ dataSource }),
    },
  )
  return payload.dataSource
}

export async function deleteAdapterDataSource(sceneId: number, sourceId: string) {
  await requestAdapter<AdapterEnvelope>(`/api/adapter/scenes/${sceneId}/data-sources/${encodeURIComponent(sourceId)}`, {
    method: 'DELETE',
  })
}

export async function addAdapterSpatialBinding(sceneId: number, spatialBinding: Partial<SceneSpatialBinding>) {
  const payload = await requestAdapter<SpatialBindingEnvelope>(`/api/adapter/scenes/${sceneId}/spatial-bindings`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ spatialBinding }),
  })
  return payload.spatialBinding
}

export async function updateAdapterSpatialBinding(
  sceneId: number,
  bindingId: string,
  spatialBinding: Partial<SceneSpatialBinding>,
) {
  const payload = await requestAdapter<SpatialBindingEnvelope>(
    `/api/adapter/scenes/${sceneId}/spatial-bindings/${encodeURIComponent(bindingId)}`,
    {
      method: 'PATCH',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ spatialBinding }),
    },
  )
  return payload.spatialBinding
}

export async function deleteAdapterSpatialBinding(sceneId: number, bindingId: string) {
  await requestAdapter<AdapterEnvelope>(`/api/adapter/scenes/${sceneId}/spatial-bindings/${encodeURIComponent(bindingId)}`, {
    method: 'DELETE',
  })
}

export async function inspectSumoPackage(input: { packagePath?: string; packageZip?: File }) {
  if (input.packageZip) {
    const formData = new FormData()
    formData.append('packageZip', input.packageZip)
    const payload = await requestAdapter<SumoManifestEnvelope>('/api/adapter/sumo-packages/inspect', {
      method: 'POST',
      body: formData,
    })
    return payload.manifest
  }

  const payload = await requestAdapter<SumoManifestEnvelope>('/api/adapter/sumo-packages/inspect', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ packagePath: input.packagePath ?? '' }),
  })
  return payload.manifest
}

export async function importSumoPackage(input: {
  scene: WorkspaceImportedSceneDraft
  packagePath?: string
  packageZip?: File
}) {
  if (input.packageZip) {
    const formData = new FormData()
    formData.append('scene', JSON.stringify(input.scene))
    formData.append('packageZip', input.packageZip)
    return requestAdapter<SumoImportEnvelope>('/api/adapter/sumo-packages/import', {
      method: 'POST',
      body: formData,
    })
  }

  return requestAdapter<SumoImportEnvelope>('/api/adapter/sumo-packages/import', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ scene: input.scene, packagePath: input.packagePath ?? '' }),
  })
}

export async function fetchSumoSceneContext(sceneId: number) {
  const payload = await requestAdapter<SumoContextEnvelope>(`/api/adapter/scenes/${sceneId}/sumo/context`)
  return payload.context
}

export async function fetchSumoSceneResults(sceneId: number) {
  const payload = await requestAdapter<SumoResultsEnvelope>(`/api/adapter/scenes/${sceneId}/sumo/results`)
  return payload.results
}
