import type {
  AlgoEntry,
  DeviceCapability,
  PerceptionResultFrame,
  PerceptionTaskSnapshot,
  SceneDevice,
  SceneRecord,
  TaskRecord,
} from '../data/monitorData'
import { getMonitorApiBaseUrl, resolveMonitorAssetUrl } from './workspaceApi'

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

interface ResultsEnvelope extends PerceptionEnvelope {
  task: PerceptionTaskSnapshot
  frames: PerceptionResultFrame[]
  nextSince: number
  empty: boolean
}

function getPerceptionApiUrl(path: string) {
  return `${getMonitorApiBaseUrl()}${path}`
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

async function requestPerception<T extends PerceptionEnvelope>(path: string, init?: RequestInit) {
  const response = await fetch(getPerceptionApiUrl(path), init)
  return readEnvelope<T>(response)
}

export function resolvePerceptionAssetUrl(value: string | undefined | null) {
  return resolveMonitorAssetUrl(value)
}

export async function fetchPerceptionAlgorithms() {
  const payload = await requestPerception<AlgorithmsEnvelope>('/api/perception/algorithms')
  return payload.algorithms
}

export async function startPerceptionTask(
  task: TaskRecord,
  context?: {
    scene: SceneRecord
    devices: SceneDevice[]
    focusPointId?: string | null
    inputCapabilities?: DeviceCapability[]
  },
) {
  const payload = await requestPerception<TaskEnvelope>(`/api/perception/tasks/${task.id}/start`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      task,
      scene: context?.scene,
      devices: context?.devices ?? [],
      focusPointId: context?.focusPointId ?? task.binding?.focusPointId ?? null,
      inputCapabilities: context?.inputCapabilities ?? task.binding?.inputCapabilities ?? [],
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

export async function fetchPerceptionTaskResults(taskId: number, since: number | null, limit = 1) {
  const params = new URLSearchParams()
  params.set('limit', String(limit))
  if (typeof since === 'number') {
    params.set('since', String(since))
  }

  const payload = await requestPerception<ResultsEnvelope>(`/api/perception/tasks/${taskId}/results?${params}`)
  return payload
}
