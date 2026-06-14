import { getMonitorApiBaseUrl } from './workspaceApi'

export interface DeviceCheckResult {
  ok: boolean
  status: string
  message: string
  detail?: Record<string, unknown>
}

function getDeviceApiUrl(path: string) {
  return `${getMonitorApiBaseUrl()}${path}`
}

export async function checkDeviceConnection(endpoint: string, proto: string) {
  const response = await fetch(getDeviceApiUrl('/api/monitor/devices/check'), {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ endpoint, proto }),
  })

  const payload = (await response.json().catch(() => null)) as DeviceCheckResult | null
  if (!payload) {
    throw new Error(`设备检查失败: ${response.status}`)
  }

  return payload
}
