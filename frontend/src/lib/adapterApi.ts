import type {
  AdapterReadiness,
  SceneDataSource,
  SceneRecord,
  SceneSpatialBinding,
} from '../data/monitorData'
import type { RoadnetSceneAsset } from './sceneMap'
import type { MonitorWorkspaceSnapshot } from './workspaceApi'
import { getMonitorApiBaseUrl } from './workspaceApi'

export interface SceneContext {
  scene: SceneRecord
  roadnetAsset: RoadnetSceneAsset | null
  devices: SceneRecord['devices']
  dataSources: SceneDataSource[]
  spatialBindings: SceneSpatialBinding[]
  semanticObjects: Record<string, unknown>
  readiness: AdapterReadiness
}

interface AdapterEnvelope {
  ok: boolean
  error?: string
}

interface ContextEnvelope extends AdapterEnvelope {
  context: SceneContext
}

interface ReadinessEnvelope extends AdapterEnvelope {
  readiness: AdapterReadiness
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

function getAdapterApiUrl(path: string) {
  return `${getMonitorApiBaseUrl()}${path}`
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
  return readEnvelope<T>(await fetch(getAdapterApiUrl(path), init))
}

export async function fetchSceneContext(sceneId: number) {
  const payload = await requestAdapter<ContextEnvelope>(`/api/adapter/scenes/${sceneId}/context`)
  return payload.context
}

export async function fetchSceneReadiness(sceneId: number) {
  const payload = await requestAdapter<ReadinessEnvelope>(`/api/adapter/scenes/${sceneId}/readiness`)
  return payload.readiness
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
  scene: Partial<SceneRecord>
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
