import type {
  AlgoEntry,
  NavTab,
  OptionItem,
  SceneRoadnetOption,
  SenseDeviceCategory,
  SignalHeadConfig,
} from '../data/monitorData'
import { getMonitorApiBaseUrl } from './workspaceApi'

export interface PlatformConfig {
  version: number
  navTabs: NavTab[]
  sceneRoadnetOptions: SceneRoadnetOption[]
  sceneRoadnetSourceOptions: OptionItem[]
  sceneRoadnetFormatOptions: OptionItem[]
  sceneDataModeOptions: OptionItem[]
  sceneDeviceTypeOptions: OptionItem[]
  sceneDeviceVendorOptions: OptionItem[]
  sceneDeviceProtoOptions: OptionItem[]
  senseTaskTypeOptions: OptionItem[]
  senseDeviceCategories: SenseDeviceCategory[]
  senseTaskSceneBindingOptions: OptionItem[]
  senseTaskParamPresetOptions: OptionItem[]
  senseTaskDataSourceOptions: OptionItem[]
  controlTaskTypeOptions: OptionItem[]
  algoEntries: AlgoEntry[]
  signalHeads: SignalHeadConfig[]
  phaseDurations: number[]
}

interface ConfigEnvelope {
  ok: boolean
  config?: PlatformConfig
  error?: string
}

export async function fetchPlatformConfig() {
  const response = await fetch(`${getMonitorApiBaseUrl()}/api/config`)
  let payload: ConfigEnvelope | null = null

  try {
    payload = (await response.json()) as ConfigEnvelope
  } catch {
    payload = null
  }

  if (!response.ok || !payload?.ok || !payload.config) {
    throw new Error(payload?.error || `配置接口请求失败: ${response.status}`)
  }

  return payload.config
}
