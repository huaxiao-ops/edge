import type { RoadnetId, SceneRecord, TaskRecord } from '../data/monitorData'
import type { RoadnetSceneAsset } from './sceneMap'

export interface MonitorWorkspaceSnapshot {
  version: number
  savedAt?: string
  scenes: SceneRecord[]
  senseTasks: TaskRecord[]
  controlTasks: TaskRecord[]
  roadnetAssets: Record<RoadnetId, RoadnetSceneAsset>
  roadnetUploads?: Record<RoadnetId, Record<string, unknown>>
}

interface WorkspaceEnvelope {
  ok: boolean
  workspace: MonitorWorkspaceSnapshot | null
  error?: string
}

type TaskKind = 'sense' | 'control'

export interface WorkspaceTaskDraft {
  typeName: string
  algoKey: string
  sceneId?: number | null
  paramPreset?: string
  parameterValues?: Record<string, number>
  dataSource?: string
  deviceIds?: string[]
  focusPointId?: string | null
  controlTargetId?: string
  controlTargetType?: string
  binding?: TaskRecord['binding']
}

export interface WorkspaceSceneDraft {
  name: string
  roadnetId?: string
  dataMode: string
  devices?: Partial<SceneRecord['devices'][number]>[]
  semanticObjects?: SceneRecord['semanticObjects']
  dataSourceDraft?: {
    name?: string
    endpoint?: string
    sourceType?: string
  }
}

export interface WorkspaceBuiltinSceneDraft extends WorkspaceSceneDraft {
  roadnetId: string
}

export interface WorkspaceImportedSceneDraft extends WorkspaceSceneDraft {
  roadnetFormat?: SceneRecord['roadnetFormat']
}

function getMonitorApiBase() {
  const fromEnv = String(import.meta.env.VITE_MONITOR_API_BASE ?? '').trim()
  if (fromEnv) {
    if (fromEnv === 'same-origin') return ''
    return fromEnv.replace(/\/+$/, '')
  }

  if (typeof window === 'undefined') {
    return 'http://127.0.0.1:5010'
  }

  const { protocol, hostname } = window.location
  return `${protocol}//${hostname}:5010`
}

export function getMonitorApiBaseUrl() {
  return getMonitorApiBase()
}

export function resolveMonitorAssetUrl(path: string | undefined | null) {
  const text = String(path ?? '').trim()
  if (!text) return ''
  if (/^https?:\/\//i.test(text) || text.startsWith('data:') || text.startsWith('blob:')) {
    return text
  }
  if (text.startsWith('/')) {
    return `${getMonitorApiBase()}${text}`
  }
  return text
}

function getMonitorApiUrl(path: string) {
  return `${getMonitorApiBase()}${path}`
}

export interface ApiFetchOptions extends RequestInit {
  timeoutMs?: number
  dedupeKey?: string
}

const inFlightApiRequests = new Map<string, AbortController>()
const DEFAULT_API_TIMEOUT_MS = 8000

function buildApiRequestKey(url: string, init?: RequestInit) {
  const method = String(init?.method ?? 'GET').toUpperCase()
  const body = typeof init?.body === 'string' ? init.body : ''
  return `${method} ${url} ${body}`
}

function resolveApiUrl(pathOrUrl: string) {
  if (/^https?:\/\//i.test(pathOrUrl)) return pathOrUrl
  if (pathOrUrl.startsWith('/')) return getMonitorApiUrl(pathOrUrl)
  return pathOrUrl
}

export async function apiFetch(pathOrUrl: string, init: ApiFetchOptions = {}) {
  const { timeoutMs = DEFAULT_API_TIMEOUT_MS, dedupeKey, signal, ...fetchInit } = init
  const url = resolveApiUrl(pathOrUrl)
  const key = dedupeKey ?? buildApiRequestKey(url, fetchInit)
  const previous = inFlightApiRequests.get(key)
  if (previous) previous.abort()

  const controller = new AbortController()
  let timeoutId: number | null = null
  const handleAbort = () => controller.abort()
  if (signal) {
    if (signal.aborted) controller.abort()
    else signal.addEventListener('abort', handleAbort, { once: true })
  }
  if (timeoutMs > 0) {
    timeoutId = window.setTimeout(() => controller.abort(), timeoutMs)
  }
  inFlightApiRequests.set(key, controller)

  try {
    return await fetch(url, {
      ...fetchInit,
      signal: controller.signal,
    })
  } catch (error) {
    if (controller.signal.aborted) {
      throw new Error(`后端请求超时或已被新请求替换：${url}`)
    }
    throw error
  } finally {
    if (timeoutId !== null) window.clearTimeout(timeoutId)
    if (signal) signal.removeEventListener('abort', handleAbort)
    if (inFlightApiRequests.get(key) === controller) {
      inFlightApiRequests.delete(key)
    }
  }
}

async function readEnvelope(response: Response) {
  let payload: WorkspaceEnvelope | null = null

  try {
    payload = (await response.json()) as WorkspaceEnvelope
  } catch {
    payload = null
  }

  if (!response.ok) {
    throw new Error(payload?.error || `请求失败: ${response.status}`)
  }

  if (!payload?.ok) {
    throw new Error(payload?.error || '工作区接口返回异常。')
  }

  return payload
}

async function requestWorkspace(path: string, init?: RequestInit) {
  let response: Response
  try {
    response = await apiFetch(path, init)
  } catch (error) {
    if (error instanceof TypeError && /fetch/i.test(error.message)) {
      throw new Error(`无法连接后端服务 ${getMonitorApiBaseUrl() || '同源 API'}，请确认后端已启动后刷新页面。`)
    }
    throw error
  }
  const payload = await readEnvelope(response)
  return payload.workspace
}

export async function fetchMonitorWorkspace() {
  return requestWorkspace('/api/monitor/workspace')
}

export async function createBuiltinWorkspaceScene(scene: WorkspaceBuiltinSceneDraft | SceneRecord) {
  return requestWorkspace('/api/monitor/workspace/scenes', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ scene }),
  })
}

export async function createImportedWorkspaceScene(
  scene: WorkspaceImportedSceneDraft | SceneRecord,
  roadnetFile: File,
) {
  const formData = new FormData()
  formData.append('scene', JSON.stringify(scene))
  formData.append('roadnetFile', roadnetFile)

  return requestWorkspace('/api/monitor/workspace/scenes', {
    method: 'POST',
    body: formData,
  })
}

export async function deleteWorkspaceScene(sceneId: number) {
  return requestWorkspace(`/api/monitor/workspace/scenes/${sceneId}`, {
    method: 'DELETE',
  })
}

export async function updateWorkspaceScene(sceneId: number, scene: Partial<SceneRecord>) {
  return requestWorkspace(`/api/monitor/workspace/scenes/${sceneId}`, {
    method: 'PATCH',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ scene }),
  })
}

export async function createWorkspaceTask(kind: TaskKind, task: WorkspaceTaskDraft) {
  return requestWorkspace('/api/monitor/workspace/tasks', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ kind, task }),
  })
}

export async function deleteWorkspaceTask(kind: TaskKind, taskId: number) {
  return requestWorkspace(`/api/monitor/workspace/tasks/${kind}/${taskId}`, {
    method: 'DELETE',
  })
}

export async function updateWorkspaceTask(kind: TaskKind, taskId: number, task: Partial<TaskRecord>) {
  return requestWorkspace(`/api/monitor/workspace/tasks/${kind}/${taskId}`, {
    method: 'PATCH',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ task }),
  })
}
