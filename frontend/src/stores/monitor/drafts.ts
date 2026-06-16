import {
  sceneDataModeOptions,
  sceneDeviceProtoOptions,
  sceneDeviceTypeOptions,
  sceneDeviceVendorOptions,
  sceneRoadnetOptions,
  senseTaskDataSourceOptions,
  senseTaskParamPresetOptions,
  type RoadnetId,
  type RoadnetSourceType,
  type SceneDataSource,
  type SupportedRoadnetFormat,
} from '../../data/monitorData'
import type { SumoPackageManifest } from '../../lib/adapterApi'

export interface SceneDraft {
  name: string
  roadnetSourceType: RoadnetSourceType
  builtinRoadnetId: RoadnetId
  roadnetFormat: SupportedRoadnetFormat
  dataMode: string
  roadnetFile: File | null
  roadnetFileName: string
  sumoImportMode: 'package-path' | 'package-zip' | 'net-file'
  sumoPackagePath: string
  sumoPackageFile: File | null
  sumoPackageFileName: string
  sumoManifest: SumoPackageManifest | null
  dataSourceName: string
  dataSourceEndpoint: string
  dataSourceType: SceneDataSource['sourceType']
}

export interface DeviceDraft {
  type: string
  name: string
  vendor: string
  proto: string
  endpoint: string
  dataConfig: string
}

export interface TaskDraft {
  typeName: string
  algoKey: string
  sceneBinding: 'current' | 'select'
  sceneId: number | null
  paramPreset: string
  dataSource: string
  deviceIds: string[]
}

export function createInitialSceneDraft(): SceneDraft {
  const builtin = sceneRoadnetOptions[0]
  return {
    name: '',
    roadnetSourceType: 'builtin',
    builtinRoadnetId: builtin?.key ?? 'gaosubei',
    roadnetFormat: builtin?.format ?? 'geojson',
    dataMode: sceneDataModeOptions[0]?.label ?? '离线数据',
    roadnetFile: null,
    roadnetFileName: '',
    sumoImportMode: 'package-path',
    sumoPackagePath: '',
    sumoPackageFile: null,
    sumoPackageFileName: '',
    sumoManifest: null,
    dataSourceName: '场景数据源',
    dataSourceEndpoint: '',
    dataSourceType: 'online',
  }
}

export function createInitialDeviceDraft(): DeviceDraft {
  return {
    type: sceneDeviceTypeOptions[0]?.label ?? '路侧摄像头',
    name: '',
    vendor: sceneDeviceVendorOptions[0]?.label ?? '海信',
    proto: sceneDeviceProtoOptions[0]?.label ?? 'V2X',
    endpoint: '',
    dataConfig: '',
  }
}

export function createInitialTaskDraft(sceneId: number | null = null): TaskDraft {
  return {
    typeName: '',
    algoKey: '',
    sceneBinding: 'current',
    sceneId,
    paramPreset: senseTaskParamPresetOptions[0]?.label ?? '标准阈值',
    dataSource: senseTaskDataSourceOptions[0]?.label ?? '路侧摄像头流',
    deviceIds: [],
  }
}
