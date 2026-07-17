import type { AlgoEntry } from '../data/monitorData'
import { apiFetch } from './workspaceApi'

interface ComputerEnvelope {
  ok: boolean
  error?: string
}

interface AlgorithmsEnvelope extends ComputerEnvelope {
  algorithms: ComputerAlgorithm[]
}

export interface ComputerAlgorithm extends AlgoEntry {
  status: string
  implementation: string
  version: string
  runnerMode: 'sensor-stream' | 'control-stream' | 'batch'
  taskTypes: Array<{ value: string; label: string }>
  resultContracts: string[]
  health: { ok?: boolean; message?: string }
}

export interface ComputerResource {
  id: string
  name: string
  type: string
  status: string
  capacity: number
  used: number
  detail: string
}

interface ResourcesEnvelope extends ComputerEnvelope {
  resources: ComputerResource[]
}

export interface ComputerRunner {
  key: string
  name: string
  kind: 'perception' | 'control'
  algorithmKey: string
  status: string
  implementation: string
  runnerMode: 'sensor-stream' | 'control-stream' | 'batch'
  version: string
  taskTypes: Array<{ value: string; label: string }>
  resultContracts: string[]
  health: { ok?: boolean; message?: string }
  action: {
    kind: 'create-sensor-task' | 'create-control-task' | 'run-batch'
    enabled: boolean
  }
  paramsHint: {
    input: string
    output: string
    metric: string
  }
}

interface RunnersEnvelope extends ComputerEnvelope {
  runners: ComputerRunner[]
}

export interface ComputerWorkerStatus {
  enabled: boolean
  running: boolean
  intervalSeconds?: number
  batchLimit?: number
  lastTick?: {
    count: number
    advanced: ComputerJob[]
  }
  lastError?: string
}

interface WorkerEnvelope extends ComputerEnvelope {
  worker: ComputerWorkerStatus
}

export interface ComputerPageView {
  query: string
  totals: {
    algorithms: number
    resources: number
    runners: number
    jobs: number
  }
  filtered: {
    algorithms: number
    resources: number
    runners: number
    jobs: number
  }
  stage: {
    moduleLabel: string
    title: string
    note: string
    badges: string[]
    statusTitle: string
    statusSummary: string
    footerItems: string[]
  }
  metrics: Array<{ key: string; label: string; value: string }>
  worker: {
    title: string
    detail: string
    note: string
    label: string
    raw: ComputerWorkerStatus
  }
  algorithms: Array<ComputerAlgorithm & { domainLabel: string; summary: string; detail: string }>
  resources: Array<ComputerResource & { summary: string; detail: string }>
  runners: Array<ComputerRunner & { kindLabel: string; summary: string; detail: string }>
  jobs: Array<ComputerJob & { title: string; summary: string; detail: string }>
  emptyAlgorithmText: string
  emptyRuntimeText: string
}

interface PageViewEnvelope extends ComputerEnvelope {
  view: ComputerPageView
}

export interface ComputerJob {
  id: string
  jobId: string
  runnerKey: string
  algorithmKey: string
  status: string
  algorithm: ComputerAlgorithm
  params: Record<string, unknown>
  result: {
    ok?: boolean
    summary?: string
    artifacts?: unknown[]
  }
  trace: Array<{
    time: number
    actor: string
    action: string
    detail: string
  }>
  message: string
  createdAt: number
  updatedAt: number
  stoppedAt?: number | null
}

interface JobsEnvelope extends ComputerEnvelope {
  jobs: ComputerJob[]
}

interface JobEnvelope extends ComputerEnvelope {
  job: ComputerJob
}

async function readComputerEnvelope<T extends ComputerEnvelope>(response: Response): Promise<T> {
  const payload = (await response.json().catch(() => null)) as T | null
  if (!response.ok || !payload?.ok) {
    throw new Error(payload?.error || `Computer 接口请求失败: ${response.status}`)
  }
  return payload
}

export async function fetchComputerAlgorithms() {
  const response = await apiFetch('/api/computer/algorithms')
  const payload = await readComputerEnvelope<AlgorithmsEnvelope>(response)
  return payload.algorithms
}

export async function fetchComputerResources() {
  const response = await apiFetch('/api/computer/resources')
  const payload = await readComputerEnvelope<ResourcesEnvelope>(response)
  return payload.resources
}

export async function fetchComputerRunners() {
  const response = await apiFetch('/api/computer/runners')
  const payload = await readComputerEnvelope<RunnersEnvelope>(response)
  return payload.runners
}

export async function fetchComputerWorker() {
  const response = await apiFetch('/api/computer/worker')
  const payload = await readComputerEnvelope<WorkerEnvelope>(response)
  return payload.worker
}

export async function fetchComputerPageView(input: { limit?: number; query?: string } = {}) {
  const limit = input.limit ?? 20
  const params = new URLSearchParams({ limit: String(limit) })
  if (input.query?.trim()) {
    params.set('query', input.query.trim())
  }
  const response = await apiFetch(`/api/computer/page/view?${params}`)
  const payload = await readComputerEnvelope<PageViewEnvelope>(response)
  return payload.view
}

export async function fetchComputerJobs(limit = 20) {
  const params = new URLSearchParams({ limit: String(limit) })
  const response = await apiFetch(`/api/computer/jobs?${params}`)
  const payload = await readComputerEnvelope<JobsEnvelope>(response)
  return payload.jobs
}

export async function createComputerJob(algorithmKey: string, params: Record<string, unknown> = {}) {
  const response = await apiFetch('/api/computer/jobs', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ algorithmKey, params }),
  })
  const payload = await readComputerEnvelope<JobEnvelope>(response)
  return payload.job
}

export async function runComputerJob(jobId: string) {
  const response = await apiFetch(`/api/computer/jobs/${encodeURIComponent(jobId)}/run`, {
    method: 'POST',
  })
  const payload = await readComputerEnvelope<JobEnvelope>(response)
  return payload.job
}

export async function tickComputerJob(jobId: string) {
  const response = await apiFetch(`/api/computer/jobs/${encodeURIComponent(jobId)}/tick`, {
    method: 'POST',
  })
  const payload = await readComputerEnvelope<JobEnvelope>(response)
  return payload.job
}
