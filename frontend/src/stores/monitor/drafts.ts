import type { RoadnetId, RoadnetSourceType, SceneDataSource, SupportedRoadnetFormat } from '../../data/monitorData'
import type { AdapterSumoDraftInspectResult, SumoPackageManifest } from '../../lib/adapterApi'
import type { PlatformConfig } from '../../lib/configApi'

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
  sumoSummary: AdapterSumoDraftInspectResult['summary'] | null
  coordinateMode: 'auto' | 'wgs84' | 'local'
  sourceCrs: string
  environmentType: 'real' | 'simulation'
  dataSourceName: string
  dataSourceEndpoint: string
  dataSourceType: SceneDataSource['sourceType']
  obuDeviceName: string
  obuVehicleId: string
  obuEndpoint: string
  perceptionSumoEnabled: boolean
  perceptionModuleRoot: string
  perceptionSumocfgPath: string
  perceptionModelConfigPath: string
  perceptionDispatchPlanPath: string
  perceptionObuDevicesPath: string
  perceptionOutputDir: string
  perceptionUseGui: boolean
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
  parameterValues: Record<string, number>
  dataSource: string
  deviceIds: string[]
  controlTargetId: string
  controlTargetType: string
}

export function createInitialSceneDraft(config: PlatformConfig): SceneDraft {
  const builtin = config.sceneRoadnetOptions[0]
  return {
    name: '',
    roadnetSourceType: 'builtin',
    builtinRoadnetId: builtin?.key ?? 'gaosubei',
    roadnetFormat: builtin?.format ?? 'geojson',
    dataMode: config.sceneDataModeOptions[0]?.label ?? '离线数据',
    roadnetFile: null,
    roadnetFileName: '',
    sumoImportMode: 'package-path',
    sumoPackagePath: '',
    sumoPackageFile: null,
    sumoPackageFileName: '',
    sumoManifest: null,
    sumoSummary: null,
    coordinateMode: 'auto',
    sourceCrs: '',
    environmentType: 'simulation',
    dataSourceName: '场景数据源',
    dataSourceEndpoint: '',
    dataSourceType: 'online',
    obuDeviceName: '测试公交 OBU',
    obuVehicleId: 'v3_target_bus_01',
    obuEndpoint: '',
    perceptionSumoEnabled: true,
    perceptionModuleRoot: '感知预测模块',
    perceptionSumocfgPath: '感知预测模块/示例与验证/一键运行场景/03_8_5_12统一基础场景/v3_base_8_5_to_12.sumocfg',
    perceptionModelConfigPath: '感知预测模块/配置与接口/02_model_config.yaml',
    perceptionDispatchPlanPath: '感知预测模块/配置与接口/current_sumo_dispatch_plan.json',
    perceptionObuDevicesPath: '感知预测模块/配置与接口/current_sumo_obu_devices.json',
    perceptionOutputDir: '感知预测模块/示例与验证/总启动运行结果',
    perceptionUseGui: false,
  }
}

export function createInitialDeviceDraft(config: PlatformConfig): DeviceDraft {
  return {
    type: config.sceneDeviceTypeOptions[0]?.label ?? '路侧摄像头',
    name: '',
    vendor: config.sceneDeviceVendorOptions[0]?.label ?? '海信',
    proto: config.sceneDeviceProtoOptions[0]?.label ?? 'V2X',
    endpoint: '',
    dataConfig: '',
  }
}

export function createInitialTaskDraft(config: PlatformConfig, sceneId: number | null = null): TaskDraft {
  return {
    typeName: '',
    algoKey: '',
    sceneBinding: 'current',
    sceneId,
    paramPreset: config.senseTaskParamPresetOptions[0]?.label ?? '标准阈值',
    parameterValues: {},
    dataSource: config.senseTaskDataSourceOptions[0]?.label ?? '路侧摄像头流',
    deviceIds: [],
    controlTargetId: '',
    controlTargetType: '',
  }
}
