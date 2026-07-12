export type TabKey = 'scene' | 'sense' | 'control' | 'algo'
export type SideKey = 'left' | 'right'
export type TaskStatus = 'ready' | 'running' | 'done'
export type AlgoDomain = 'sense' | 'control'
export type RoadnetId = string
export type SupportedRoadnetFormat = 'geojson' | 'sumo' | 'opennet'
export type RoadnetSourceType = 'builtin' | 'imported'
export type SceneType = 'intersection' | 'corridor' | 'station' | 'highway' | 'bus_priority' | 'custom'
export type DeviceCapability =
  | 'camera_stream'
  | 'radar_fusion'
  | 'drone_stream'
  | 'rsu_v2x'
  | 'signal_control'
  | 'edge_compute'
  | 'vehicle_probe'
  | 'data_replay'

export interface NavTab {
  key: TabKey
  label: string
  sub: string
  order: string
}

export interface SceneDevice {
  id?: string
  type: string
  name: string
  vendor: string
  proto: string
  endpoint?: string
  dataConfig?: string
  status?: string
  capabilities?: DeviceCapability[]
  role?: string
  pointIds?: string[]
}

export interface SceneDataSource {
  id?: string
  sceneId?: number
  name: string
  sourceType: 'offline' | 'online'
  endpoint?: string
  status?: string
  config?: Record<string, unknown>
}

export interface SceneSpatialBinding {
  id?: string
  sceneId?: number
  targetType: 'device' | 'dataSource' | 'signal' | 'busStop' | 'busSegment' | 'detector' | 'custom'
  targetId: string
  roadnetElementType: 'lane' | 'junction' | 'edge' | 'stop' | 'area' | 'coordinate'
  roadnetElementId?: string
  label?: string
  position?: Record<string, unknown>
  coverageArea?: Record<string, unknown>
  transform?: Record<string, unknown>
}

export interface AdapterReadinessIssue {
  key: string
  level: string
  message: string
}

export interface AdapterReadiness {
  roadnetReady: boolean
  deviceReady: boolean
  dataReady: boolean
  bindingReady: boolean
  sensorReady: boolean
  controllerReady: boolean
  issues: AdapterReadinessIssue[]
}

export interface SceneRecord {
  id: number
  name: string
  roadnetId: RoadnetId
  roadnetFormat: SupportedRoadnetFormat
  roadnetFmt: string
  roadnetSourceType: RoadnetSourceType
  roadnetFileName: string | null
  dataMode: string
  sceneType?: SceneType
  description?: string
  status?: string
  tags?: string[]
  devices: SceneDevice[]
  dataSources?: SceneDataSource[]
  spatialBindings?: SceneSpatialBinding[]
  semanticObjects?: Record<string, unknown>
}

export interface TaskRecord {
  id: number
  typeName: string
  algoName: string
  algoKey: string
  status: TaskStatus
  sceneId?: number | null
  sceneName?: string
  parameterSummary?: string
  dataSummary?: string
  binding?: TaskBinding
}

export interface TaskBinding {
  sceneId: number | null
  focusPointId?: string | null
  deviceIds?: string[]
  inputCapabilities?: DeviceCapability[]
  dataSource?: string
  parameterPreset?: string
  parameterValues?: Record<string, number>
  controlTargetId?: string
  controlTargetType?: string
  signalDeviceId?: string
  spatialBindingId?: string
}

export interface PerceptionPoint {
  x: number
  y: number
}

export interface PerceptionObjectItem {
  id: string
  type: string
  label?: string
  confidence?: number
  center?: PerceptionPoint
  polygons?: PerceptionPoint[][]
  worldBounds?: {
    min_x: number
    max_x: number
    min_y: number
    max_y: number
  }
  timestamp?: number
  longitude?: number
  latitude?: number
  speedMps?: number
  speedKph?: number
  headingDeg?: number
  roadSegment?: string
  edgeId?: string
  laneId?: string
  lanePositionM?: number
  positionM?: number
  distanceToJ9StopLineM?: number
  simTimeS?: number
  stage?: string
}

export interface PerceptionTrackItem {
  id: string
  type?: string
  points: PerceptionPoint[]
}

export interface PerceptionEventItem {
  id: string
  type: string
  level?: string
  label: string
  frameId?: string
  count?: number
  active?: number | boolean
  busId?: string
  stationId?: string
  stationName?: string
  eventKind?: string
  fieldLabel?: string
  simTimeS?: number
  relativeSimTimeS?: number
  eventTime?: number
  timestamp?: number
}

export interface PerceptionZoneItem {
  id: string
  type: string
  bounds?: Record<string, number>
}

export interface PerceptionStateItem {
  id: string
  type: string
  label: string
  timestamp?: number
  approach?: string
  laneId?: string
  queueVehicleCount?: number
  queueLengthM?: number
  stoppedVehicleCount?: number
  averageSpeedKph?: number
  tailPositionM?: number
  frontQueueVehicles?: string[]
  runState?: string
}

export type PerceptionLayer =
  | { type: 'objects'; items: PerceptionObjectItem[] }
  | { type: 'tracks'; items: PerceptionTrackItem[] }
  | { type: 'events'; items: PerceptionEventItem[] }
  | { type: 'zones'; items: PerceptionZoneItem[] }
  | { type: 'states'; items: PerceptionStateItem[] }

export interface PerceptionResultFrame {
  taskId: number
  index: number
  frameId: string
  timestamp: number
  status: TaskStatus
  sceneId?: number | null
  media: {
    cameraUrl?: string
    bevUrl?: string
    cameraType?: 'image' | 'video'
    bevType?: 'image' | 'video' | 'table'
    rawImagePath?: string
    schematicPath?: string
    schematicUrl?: string
  }
  layers: PerceptionLayer[]
  summary: {
    source: string
    frame: string
    objectCount: number
    eventCount: number
    stateCount?: number
    riskLevel?: string
    message: string
  }
}

export interface PerceptionTaskSnapshot {
  taskId: number
  status: TaskStatus
  startedAt?: number | null
  updatedAt?: number | null
  stoppedAt?: number | null
  cursor: number
  latestFrame?: PerceptionResultFrame | null
  source: string
  error?: string
}

export interface AlgoEntry {
  domain: AlgoDomain
  key: string
  name: string
  input: string
  output: string
  metric: string
}

export interface SenseHotspot {
  id: string
  sceneKey: RoadnetId | 'fallback'
  x: number
  y: number
  name: string
  pin: number
  camera: string
  bev: string
  summary?: string
  demandVph?: number
  signalCycle?: number
  signalOffset?: number
  phaseCount?: number
  phaseNames?: string[]
  busLines?: string[]
  busStopCount?: number
  dominantApproach?: string
  dominantMovement?: string
  turnRatios?: {
    left: number
    through: number
    right: number
  }
}

export interface RegionFocusPoint {
  x: number
  y: number
  name: string
}

export interface SignalHeadConfig {
  label: string
  phases: Record<string, 'r' | 'g' | 'y'>
}

export interface SceneRoadnetOption {
  key: RoadnetId
  label: string
  format: SupportedRoadnetFormat
  formatLabel: string
  sourceType: RoadnetSourceType
}

export interface OptionItem {
  value: string
  label: string
}

export interface SenseDeviceCategory {
  key: string
  label: string
  capabilities: DeviceCapability[]
}

export interface SceneFormatGuide {
  title: string
  items: string[]
}

export const navTabs: NavTab[] = [
  { key: 'scene', label: '场景', sub: 'E-adapter', order: '1' },
  { key: 'sense', label: '感知', sub: 'E-sensor', order: '2' },
  { key: 'control', label: '控制', sub: 'E-controller', order: '3' },
  { key: 'algo', label: '算法', sub: 'E-computer', order: '4' },
]

export const sceneRoadnetOptions: SceneRoadnetOption[] = [
  {
    key: 'gaosubei',
    label: '高速北路网',
    format: 'geojson',
    formatLabel: 'GeoJSON 车道线 + 触发区',
    sourceType: 'builtin',
  },
  {
    key: 'shuiyangjiang',
    label: '水阳江路网',
    format: 'opennet',
    formatLabel: 'OpenNet 车道边界 + 触发区',
    sourceType: 'builtin',
  },
  {
    key: 'jiading-platform-flow',
    label: '嘉定示范区路网',
    format: 'geojson',
    formatLabel: 'GeoJSON 标线 + 雷视融合区',
    sourceType: 'builtin',
  },
  {
    key: 'roadside-video-flow',
    label: '路侧视频感知路网',
    format: 'geojson',
    formatLabel: 'GeoJSON 路侧地图元素 + 视频感知区',
    sourceType: 'builtin',
  },
]

export const sceneRoadnetSourceOptions: OptionItem[] = [
  { value: 'builtin', label: '使用已有路网' },
  { value: 'imported', label: '导入新路网' },
]

export const sceneRoadnetFormatOptions: OptionItem[] = [
  { value: 'geojson', label: 'GeoJSON 路网' },
  { value: 'sumo', label: 'SUMO 包 / 路网' },
  { value: 'opennet', label: 'OpenNet 路网 (.json)' },
]

export const sceneDataModeOptions: OptionItem[] = [
  { value: 'offline', label: '离线数据' },
  { value: 'online', label: '在线感知' },
  { value: 'scene-file', label: '场景文件接入' },
  { value: 'replay', label: '车路协同回放' },
]

export const sceneDeviceTypeOptions: OptionItem[] = [
  { value: 'roadside-camera', label: '路侧摄像头' },
  { value: 'radar', label: '雷达' },
  { value: 'drone', label: '无人机' },
  { value: 'signal', label: '信号机' },
  { value: 'rsu', label: 'RSU' },
  { value: 'obu', label: 'OBU' },
  { value: 'mec', label: 'MEC' },
  { value: 'traci', label: 'TraCI 接口' },
]

export const sceneDeviceVendorOptions: OptionItem[] = [
  { value: 'hisense', label: '海信' },
  { value: 'hikvision', label: '海康威视' },
  { value: 'dahua', label: '大华' },
  { value: 'robosense', label: 'RoboSense' },
  { value: 'openclaw', label: 'OpenClaw' },
  { value: 'eclipse', label: 'Eclipse' },
  { value: 'custom', label: '国产工控' },
]

export const sceneDeviceProtoOptions: OptionItem[] = [
  { value: 'v2x', label: 'V2X' },
  { value: 'gb28181', label: 'GB/T 28181' },
  { value: 'ntcip', label: 'NTCIP' },
  { value: 'private', label: '私有协议' },
  { value: 'rtsp', label: 'RTSP' },
  { value: 'mavlink', label: 'MAVLink' },
  { value: 'traci', label: 'TraCI' },
]

export const sceneFormatGuides: Record<SupportedRoadnetFormat, SceneFormatGuide> = {
  geojson: {
    title: 'GeoJSON 字段约定',
    items: [
      '根对象必须是 FeatureCollection。',
      'LineString 或 MultiLineString 作为车道线导入。',
      'Polygon 或 MultiPolygon 可作为车道面或触发区导入。',
      '推荐属性：lane_id、kind、name。',
    ],
  },
  sumo: {
    title: 'SUMO XML 字段约定',
    items: [
      '根节点必须是 net。',
      '读取 edge 下 lane 的 shape 与 width 生成多车道车道面和边界线。',
      '读取 junction 的 shape 作为路口区域与触发区。',
      '保留 internal connection，用于补全路口内部连接关系。',
    ],
  },
  opennet: {
    title: 'OpenNet 字段约定',
    items: [
      '文件为 JSON，根对象支持 lanes[]。',
      '每条 lane 至少提供 id 与 centerLine.geometry[]。',
      'leftBoundary、rightBoundary、triggerAreas、focusPoints 为可选增强字段。',
      '坐标同时支持 x/y 与 lng/lat 两套写法。',
    ],
  },
}

export const roadnetFileAcceptMap: Record<SupportedRoadnetFormat, string> = {
  geojson: '.geojson,.json,application/geo+json,application/json',
  sumo: '.net.xml,.xml,text/xml,application/xml',
  opennet: '.json,application/json',
}

export function getRoadnetFormatLabel(format: SupportedRoadnetFormat) {
  return sceneRoadnetFormatOptions.find((item) => item.value === format)?.label ?? '未知路网格式'
}

export const senseTaskTypeOptions: OptionItem[] = [
  { value: 'object', label: '对象感知' },
  { value: 'state', label: '状态感知' },
  { value: 'event', label: '事件感知' },
]

export const senseDeviceCategories: SenseDeviceCategory[] = [
  { key: 'roadside-camera', label: '路侧摄像头', capabilities: ['camera_stream'] },
  { key: 'radar', label: '雷达', capabilities: ['radar_fusion'] },
  { key: 'drone', label: '无人机', capabilities: ['drone_stream'] },
  { key: 'sumo-traci', label: 'SUMO 回放', capabilities: ['data_replay'] },
]

export const senseTaskSceneBindingOptions: OptionItem[] = [
  { value: 'current', label: '当前场景' },
  { value: 'select', label: '指定场景' },
]

export const senseTaskParamPresetOptions: OptionItem[] = [
  { value: 'standard', label: '标准阈值' },
  { value: 'sparse', label: '轻量阈值' },
  { value: 'dense', label: '高灵敏阈值' },
  { value: 'custom', label: '自定义参数' },
]

export const senseTaskDataSourceOptions: OptionItem[] = [
  { value: 'camera', label: '路侧摄像头流' },
  { value: 'fusion', label: '雷达融合流' },
  { value: 'drone', label: '无人机流' },
  { value: 'replay', label: '回放数据' },
  { value: 'scene-file', label: '场景文件数据' },
]

export const controlTaskTypeOptions: OptionItem[] = [
  { value: 'station-priority', label: '进出站保障' },
  { value: 'section-priority', label: '区段保障' },
  { value: 'site-priority', label: '站点保障' },
  { value: 'integrated-priority', label: '综合保障' },
]

export const algoEntries: AlgoEntry[] = [
  { domain: 'sense', key: 'yolov8', name: 'YOLOv8', input: 'RGB 图像', output: '目标框 + 类别', metric: 'mAP / FPS' },
  { domain: 'sense', key: 'qwen4b', name: 'Qwen-4B VLM', input: 'RGB 图像 + 文本', output: '语义描述', metric: '准确率 / 延迟' },
  { domain: 'sense', key: 'bev-lss', name: 'BEV-LSS', input: '多视角图像', output: 'BEV 特征图', metric: 'IoU / FPS' },
  { domain: 'sense', key: 'scene-graph', name: '场景图模型', input: '检测结果', output: '场景图 JSON', metric: '关系召回率' },
  {
    domain: 'sense',
    key: 'radar-fusion-detect',
    name: '雷视融合检测',
    input: '视频流 + 雷达目标流',
    output: '对象框 + 轨迹摘要',
    metric: '检测率 / 延迟',
  },
  {
    domain: 'sense',
    key: 'gaosubei-traffic-detect',
    name: '高速北交通感知',
    input: '航拍视频 + 轨迹检测结果',
    output: '交通参与者 + 运行状态',
    metric: '目标数 / 速度',
  },
  {
    domain: 'sense',
    key: 'roadside-video-detect',
    name: '路侧视频感知',
    input: '路侧视频流 + 相机标定',
    output: '交通参与者 + 目标轨迹',
    metric: '检测率 / 帧率',
  },
  {
    domain: 'sense',
    key: 'sumo-object-perception',
    name: 'SUMO 对象感知算法',
    input: 'SUMO TraCI 车辆状态',
    output: '车辆位置、速度、航向角、时间戳',
    metric: '车辆数 / 刷新延迟',
  },
  {
    domain: 'sense',
    key: 'sumo-event-perception',
    name: '虚拟站台进出算法',
    input: 'OBU / SUMO 虚拟站触发记录',
    output: '进入虚拟站时刻、离开虚拟站时刻',
    metric: '事件时刻 / 时间一致性',
  },
  {
    domain: 'sense',
    key: 'sumo-state-perception',
    name: 'SUMO 状态感知算法',
    input: 'SUMO 车道与车辆运行状态',
    output: '排队车辆数、进口道排队、车道运行状态',
    metric: '排队长度 / 车道状态',
  },
  { domain: 'control', key: 'llm-conflict', name: 'LLM 冲突检测', input: '场景图 + 信号状态', output: '冲突判定 + 修复方案', metric: '检出率 / 误报率' },
  { domain: 'control', key: 'rule-engine', name: '规则引擎', input: '相位冲突表', output: '安全校验结果', metric: '覆盖率' },
  { domain: 'control', key: 'signal-opt', name: '信号优化模型', input: '流量数据', output: '相位时长方案', metric: '延误降低率' },
  {
    domain: 'control',
    key: 'station-priority-control',
    name: '进出站保障控制',
    input: '虚拟站进出事件 + 车道状态',
    output: '信号优先指令 + 保障效果评估',
    metric: '延误降低 / 指令命中率',
  },
  {
    domain: 'control',
    key: 'section-priority-control',
    name: '区段保障控制',
    input: 'SUMO 路网 + 公交轨迹 + 车道状态',
    output: '车道诱导 + 绿延控制指令 + 区段通行效果',
    metric: '区段均速提升 / 指令命中率',
  },
  { domain: 'control', key: 'cmts-gen', name: 'CMTS 方案生成', input: '相位配置 JSON', output: '.cmts 文件', metric: '方案合规率' },
]

export const regionRoads: number[][][] = [
  [[60, 520], [170, 470], [310, 445], [470, 454], [648, 420], [860, 448], [1040, 438]],
  [[90, 442], [214, 382], [380, 326], [566, 310], [760, 286], [1036, 304]],
  [[118, 346], [256, 282], [432, 228], [648, 198], [846, 166], [1048, 184]],
  [[182, 562], [230, 456], [272, 338], [316, 226], [364, 112]],
  [[346, 560], [392, 444], [446, 320], [506, 198], [574, 90]],
  [[548, 566], [590, 470], [646, 354], [712, 236], [782, 110]],
  [[742, 570], [784, 470], [838, 354], [906, 234], [972, 112]],
  [[176, 154], [286, 228], [420, 294], [592, 342], [764, 360], [940, 334]],
  [[210, 256], [322, 324], [468, 384], [638, 418], [806, 432], [970, 404]],
]

export const regionFocus: RegionFocusPoint[] = [
  { x: 694, y: 218, name: '桃花桥北侧' },
  { x: 842, y: 286, name: '将军路立交南入口' },
  { x: 602, y: 388, name: '青年西路南入口' },
  { x: 932, y: 404, name: '政和路东入口' },
]

export const senseHotspots: SenseHotspot[] = [
  { id: 'fallback-1', sceneKey: 'fallback', x: 842, y: 286, name: '路口 1', pin: 1, camera: '当前图像', bev: 'BEV 场景图' },
  { id: 'fallback-2', sceneKey: 'fallback', x: 694, y: 218, name: '路口 2', pin: 2, camera: '当前图像', bev: 'BEV 场景图' },
  { id: 'fallback-3', sceneKey: 'fallback', x: 602, y: 388, name: '路口 3', pin: 3, camera: '当前图像', bev: 'BEV 场景图' },
  { id: 'fallback-4', sceneKey: 'fallback', x: 932, y: 404, name: '路口 4', pin: 4, camera: '当前图像', bev: 'BEV 场景图' },
]

export const signalHeads: SignalHeadConfig[] = [
  { label: '北', phases: { 1: 'r', 2: 'r', 3: 'g', 4: 'r', 5: 'g', 6: 'r' } },
  { label: '西', phases: { 1: 'g', 2: 'r', 3: 'r', 4: 'r', 5: 'r', 6: 'g' } },
  { label: '南', phases: { 1: 'r', 2: 'g', 3: 'r', 4: 'g', 5: 'r', 6: 'r' } },
  { label: '东', phases: { 1: 'g', 2: 'r', 3: 'r', 4: 'r', 5: 'r', 6: 'g' } },
  { label: '北左', phases: { 1: 'r', 2: 'r', 3: 'r', 4: 'r', 5: 'g', 6: 'r' } },
  { label: '西左', phases: { 1: 'r', 2: 'r', 3: 'g', 4: 'r', 5: 'r', 6: 'r' } },
]

export const phaseDurations = [30, 25, 20, 30, 25, 20]
