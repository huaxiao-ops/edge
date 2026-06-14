import type { PerceptionResultFrame, SceneRecord, TaskRecord } from './monitorData'
import { resolveMonitorAssetUrl } from '../lib/workspaceApi'

export const platformFlowRoadnetId = 'jiading-platform-flow'
export const platformFlowPerceptionFramesUrl = '/perception/platform-flow-frames.json'

export interface PlatformFlowScenario {
  roadnetId: string
  algorithmKeys: string[]
  framesUrl: string
}

export interface PlatformFlowFramesPayload {
  frames: PerceptionResultFrame[]
}

export const platformFlowScenarios: PlatformFlowScenario[] = [
  {
    roadnetId: 'gaosubei',
    algorithmKeys: ['gaosubei-traffic-detect'],
    framesUrl: '/perception/gaosubei-frames.json',
  },
  {
    roadnetId: 'jiading-platform-flow',
    algorithmKeys: ['radar-fusion-detect'],
    framesUrl: '/perception/platform-flow-frames.json',
  },
  {
    roadnetId: 'roadside-video-flow',
    algorithmKeys: ['roadside-video-detect'],
    framesUrl: '/perception/roadside-video-frames.json',
  },
]

export const platformFlowRoadnetIds = platformFlowScenarios.map((scenario) => scenario.roadnetId)

export function getPlatformFlowScenario(task: TaskRecord | null | undefined, scene: SceneRecord | null | undefined) {
  return platformFlowScenarios.find(
    (scenario) =>
      scenario.roadnetId === scene?.roadnetId ||
      (task?.algoKey ? scenario.algorithmKeys.includes(task.algoKey) : false),
  )
}

export function isPlatformFlowSenseTask(task: TaskRecord | null | undefined, scene: SceneRecord | null | undefined) {
  return !!getPlatformFlowScenario(task, scene)
}

export async function fetchPlatformFlowPerceptionFrames(task: TaskRecord, scene: SceneRecord | null) {
  const scenario = getPlatformFlowScenario(task, scene)
  const response = await fetch(resolveMonitorAssetUrl(scenario?.framesUrl ?? platformFlowPerceptionFramesUrl), {
    cache: 'force-cache',
  })
  if (!response.ok) {
    throw new Error(`检测结果读取失败: ${response.status}`)
  }

  const payload = (await response.json()) as PlatformFlowFramesPayload
  return (payload.frames ?? []).map((frame, index) => ({
    ...frame,
    taskId: task.id,
    index,
    sceneId: scene?.id ?? task.sceneId ?? null,
  }))
}
