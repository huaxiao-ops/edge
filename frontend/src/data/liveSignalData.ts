export type LiveLampColor = 'green' | 'yellow' | 'none'

export interface LiveSignalFrame {
  seq: string
  time: string
  timestamp: number
  phase: number | null
  lamp: LiveLampColor
  elapsed: number | null
  remaining: number | null
  total: number | null
  note: string
}

export interface LiveSignalEvent {
  time: string
  title: string
  detail: string
  tone: 'normal' | 'good' | 'warn'
}

export const liveSignalRun = {
  source: 'live_data_2.txt',
  device: '0tlCS',
  endpoint: '0.0.0.0:9090',
  peer: '10.201.1.90:52586',
  requestId: '20260530134657000',
  requestType: '0x03 green-extension',
  targetPhase: 3,
  requestedSeconds: 8,
  triggerRemaining: 25,
  verifyWindow: 60,
  result: '未在验证窗口内观测到绿灯延长',
}

export const liveSignalFrames: LiveSignalFrame[] = [
  {
    seq: '000003',
    time: '13:45:14',
    timestamp: 1780148714,
    phase: 1,
    lamp: 'green',
    elapsed: 58,
    remaining: 37,
    total: 95,
    note: '接入后首个实时相位',
  },
  {
    seq: '000076',
    time: '13:45:49',
    timestamp: 1780148749,
    phase: 1,
    lamp: 'yellow',
    elapsed: 93,
    remaining: 2,
    total: 95,
    note: '相位 1 绿转黄',
  },
  {
    seq: '000082',
    time: '13:45:52',
    timestamp: 1780148752,
    phase: 2,
    lamp: 'green',
    elapsed: 1,
    remaining: 34,
    total: 35,
    note: '相位 2 放行',
  },
  {
    seq: '000147',
    time: '13:46:23',
    timestamp: 1780148783,
    phase: 2,
    lamp: 'yellow',
    elapsed: 32,
    remaining: 3,
    total: 35,
    note: '相位 2 绿转黄',
  },
  {
    seq: '000154',
    time: '13:46:26',
    timestamp: 1780148786,
    phase: 3,
    lamp: 'green',
    elapsed: 0,
    remaining: 50,
    total: 50,
    note: '相位 3 开始放行',
  },
  {
    seq: '000206',
    time: '13:46:51',
    timestamp: 1780148811,
    phase: 3,
    lamp: 'green',
    elapsed: 25,
    remaining: 25,
    total: 50,
    note: '触发绿延请求',
  },
  {
    seq: '000212',
    time: '13:46:53',
    timestamp: 1780148813,
    phase: 3,
    lamp: 'green',
    elapsed: 27,
    remaining: 23,
    total: 50,
    note: '收到 accepted_pending 反馈',
  },
  {
    seq: '000253',
    time: '13:47:13',
    timestamp: 1780148833,
    phase: 3,
    lamp: 'yellow',
    elapsed: 47,
    remaining: 3,
    total: 50,
    note: '相位 3 未延长并转黄',
  },
  {
    seq: '000260',
    time: '13:47:16',
    timestamp: 1780148836,
    phase: null,
    lamp: 'none',
    elapsed: null,
    remaining: null,
    total: null,
    note: '无运行相位',
  },
  {
    seq: '000262',
    time: '13:47:17',
    timestamp: 1780148837,
    phase: 1,
    lamp: 'green',
    elapsed: 1,
    remaining: 94,
    total: 95,
    note: '回到相位 1',
  },
]

export const liveSignalEvents: LiveSignalEvent[] = [
  {
    time: '13:45:14',
    title: '实时灯态接入',
    detail: '设备 0tlCS 开始上报 0x05 realtime_phase，相位 1 绿灯，剩余 37s。',
    tone: 'normal',
  },
  {
    time: '13:46:51',
    title: '绿延请求下发',
    detail: '目标相位 3，触发时 remaining=25s，请求本地策略延长 8s。',
    tone: 'good',
  },
  {
    time: '13:46:53',
    title: '信号机反馈',
    detail: '0x04 priority_feedback 返回 accepted_pending，duration=0，无拒绝原因。',
    tone: 'normal',
  },
  {
    time: '13:47:13',
    title: '实测转黄',
    detail: '相位 3 在 total=50s 内转黄，未观察到剩余时间或总时长增加。',
    tone: 'warn',
  },
  {
    time: '13:47:16',
    title: '验证结论',
    detail: '60s 验证窗口内未观测到绿灯延长，当前结果仅作为实测回放接入。',
    tone: 'warn',
  },
]
