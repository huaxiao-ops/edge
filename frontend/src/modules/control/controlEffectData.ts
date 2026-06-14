import type { TaskRecord } from '../../data/monitorData'

export type ControlFeatureKey = 'chain' | 'phase' | 'verify' | 'candidate' | 'event'
export type ControlStageMode = 'chain' | 'phase' | 'verify' | 'table' | 'timeline'
export type ControlResultPanel = 'phase' | 'verify' | 'candidate' | 'event'

export interface ControlEffectMetric {
  label: string
  value: string
  note: string
}

export interface ControlTaskFeature {
  key: ControlFeatureKey
  label: string
  stageMode: ControlStageMode
  resultPanel: ControlResultPanel
  metrics: ControlEffectMetric[]
}

export interface ControlEffectCandidate {
  id: string
  phase: string
  trigger: string
  request: string
  feedback: string
  result: string
  tone: 'good' | 'warn' | 'normal'
}

export interface ControlStagePoint {
  label: string
  title: string
  detail: string
  active?: boolean
}

const baseFeatures: ControlTaskFeature[] = [
  {
    key: 'chain',
    label: '执行链路',
    stageMode: 'chain',
    resultPanel: 'event',
    metrics: [
      { label: '输入', value: '灯态', note: '实时相位' },
      { label: '判断', value: '阈值', note: 'remaining 触发' },
      { label: '下发', value: '请求', note: '信号机反馈' },
      { label: '验证', value: '回放', note: '窗口复核' },
    ],
  },
  {
    key: 'phase',
    label: '相位回放',
    stageMode: 'phase',
    resultPanel: 'phase',
    metrics: [
      { label: '当前相位', value: 'P3', note: '实测回放' },
      { label: '已运行', value: '25s', note: '触发点' },
      { label: '剩余', value: '25s', note: '请求阈值' },
      { label: '周期', value: '50s', note: '原始配时' },
    ],
  },
  {
    key: 'verify',
    label: '绿延验证',
    stageMode: 'verify',
    resultPanel: 'verify',
    metrics: [
      { label: '目标相位', value: 'P3', note: '北向放行' },
      { label: '绿延请求', value: '+8s', note: 'remaining=25s' },
      { label: '反馈', value: '收到', note: 'accepted_pending' },
      { label: '结论', value: '未延长', note: '60s 窗口' },
    ],
  },
  {
    key: 'candidate',
    label: '候选片段',
    stageMode: 'table',
    resultPanel: 'candidate',
    metrics: [
      { label: '片段', value: '4', note: '候选记录' },
      { label: '请求', value: '2', note: '绿延相关' },
      { label: '复核', value: '1', note: '需人工确认' },
      { label: '正常', value: '2', note: '相位切换' },
    ],
  },
  {
    key: 'event',
    label: '执行事件',
    stageMode: 'timeline',
    resultPanel: 'event',
    metrics: [
      { label: '事件', value: '5', note: '实测记录' },
      { label: '请求', value: '1', note: '绿延下发' },
      { label: '反馈', value: '1', note: '信号机返回' },
      { label: '告警', value: '2', note: '验证关注' },
    ],
  },
]

export function getControlTaskFeatures(task: TaskRecord | null | undefined) {
  if (!task) return baseFeatures
  if (task.algoKey === 'signal-opt') return baseFeatures.filter((item) => item.key !== 'candidate')
  if (task.algoKey === 'cmts-gen') return baseFeatures.filter((item) => item.key !== 'phase')
  return baseFeatures
}

export const controlStagePoints: Record<ControlStageMode, ControlStagePoint[]> = {
  chain: [
    { label: '1', title: '实时灯态', detail: '0x05 phase 上报', active: true },
    { label: '2', title: '触发判断', detail: 'P3 remaining=25s' },
    { label: '3', title: '绿延下发', detail: '0x03 +8s 请求' },
    { label: '4', title: '反馈验证', detail: '60s 窗口复核' },
  ],
  phase: [
    { label: '1', title: 'P1 放行', detail: '13:45:14' },
    { label: '2', title: 'P2 放行', detail: '13:45:52' },
    { label: '3', title: 'P3 放行', detail: '13:46:26', active: true },
    { label: '4', title: 'P3 转黄', detail: '13:47:13' },
  ],
  verify: [
    { label: '1', title: '触发', detail: 'remaining=25s' },
    { label: '2', title: '请求', detail: '+8s', active: true },
    { label: '3', title: '反馈', detail: 'duration=0' },
    { label: '4', title: '结论', detail: '未观测延长' },
  ],
  table: [
    { label: '1', title: 'C01', detail: '绿延请求', active: true },
    { label: '2', title: 'C02', detail: 'P1 切换' },
    { label: '3', title: 'C03', detail: 'P2 切换' },
    { label: '4', title: 'C04', detail: '反馈片段' },
  ],
  timeline: [
    { label: '1', title: '接入', detail: '13:45:14' },
    { label: '2', title: '下发', detail: '13:46:51', active: true },
    { label: '3', title: '反馈', detail: '13:46:53' },
    { label: '4', title: '验证', detail: '13:47:13' },
  ],
}

export const controlEffectCandidates: ControlEffectCandidate[] = [
  { id: 'C01', phase: 'P3', trigger: '13:46:51', request: '+8s', feedback: 'accepted_pending', result: '未延长', tone: 'warn' },
  { id: 'C02', phase: 'P1', trigger: '13:45:49', request: '观测', feedback: '绿转黄', result: '正常切换', tone: 'normal' },
  { id: 'C03', phase: 'P2', trigger: '13:46:23', request: '观测', feedback: '绿转黄', result: '正常切换', tone: 'normal' },
  { id: 'C04', phase: 'P3', trigger: '13:46:53', request: '+8s', feedback: 'duration=0', result: '待复核', tone: 'good' },
]
