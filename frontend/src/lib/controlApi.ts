import { apiFetch } from './workspaceApi'
import type { WorkspaceTaskDraft } from './workspaceApi'
import type { AlgoEntry, OptionItem, SceneDevice, TaskRecord } from '../data/monitorData'

export type LiveLampColor = 'green' | 'yellow' | 'none'
export type SignalLampColor = LiveLampColor | 'red'

export interface SignalStatus {
  control_mode: string
  current_phase: number
  phase_elapsed: number
  phase_duration: number
  phase_remaining: number
  lamp: SignalLampColor
  timestamp: number
}

export interface SignalDeviceStatus {
  deviceId: string
  status: string
  source: string
  signal: SignalStatus
  phase: number
  lamp: SignalLampColor
  updatedAt: number
}

export interface GreenExtensionCommand {
  commandId: string
  deviceId: string
  type: 'green-extension'
  targetPhase: number
  requestedSeconds: number
  status: string
  ack: {
    state: string
    duration: number
    message: string
    receivedAt: number
  }
  signal: SignalStatus
  audit: Array<{
    time: number
    actor: string
    action: string
    detail: string
  }>
}

export interface ControlTaskRuntimeBinding {
  taskId: number
  sceneId: number | null
  status: TaskRecord['status']
  statusLabel: string
  requiredCapabilities: string[]
  devices: SceneDevice[]
  controlTarget?: {
    targetId: string
    targetType: string
    label: string
    deviceId: string
    spatialBindingId: string
  }
  runnable: boolean
  canSave?: boolean
  issue: string
  checkSummary?: string
  actions: Array<{
    key: 'start' | 'complete' | 'stop'
    label: string
    enabled: boolean
    disabledReason: string
  }>
  signal: SignalStatus
}

export interface ControlTaskRuntimeSnapshot {
  taskId: number
  status: TaskRecord['status']
  startedAt: number | null
  updatedAt: number | null
  stoppedAt: number | null
  cursor: number
  latestFrame: SignalStatus | null
  source: string
  error: string
  perceptionHealth?: 'healthy' | 'waiting' | 'degraded' | 'failed'
  perceptionAgeMs?: number | null
  lastPerceptionFrameAt?: number | null
  waitingSince?: number | null
  runStatus?: string
  runMessage?: string
}

export interface ControlTaskView {
  taskId: number
  sceneId?: number | null
  runId?: string
  status: TaskRecord['status']
  runtime: ControlTaskRuntimeSnapshot
  stagePoints: ControlStagePoint[]
  events: LiveSignalEvent[]
  commandRows: StationControlCommandRow[]
  effectRows: StationControlEffectRow[]
  stationControl?: StationControlSummary
  sectionControl?: SectionControlSummary
  mapConfig?: ControlRuntimeMapConfig
}

export interface ControlCheckpointMetric {
  checkpointKey: string
  busCount?: number
  maeS?: number | null
  p90AbsErrorS?: number | null
  biasS?: number | null
  finalErrorS?: number | null
  coverage?: number | null
}

export interface ControlRunEvaluation {
  runId: string
  taskId: number
  sceneId: number
  algorithmKey: string
  algorithmVersion: string
  status: string
  complete: boolean
  etaSource: 'native' | 'platform-evaluator' | 'none'
  checkpointVersion: string
  sumoFingerprint: string
  experimentId: string
  variantId: string
  parameterPreset: string
  parameters: Record<string, unknown>
  parameterMetadata: Array<{
    key: string
    label: string
    description: string
    unit: string
    min?: number
    max?: number
    step?: number
    value: unknown
  }>
  expectedBusIds: string[]
  metrics: {
    checkpoints?: ControlCheckpointMetric[]
    expectedBusCount?: number
    completedBusCount?: number
    cycleResultStatus?: string
    controlCost?: {
      commandCount?: number
      acceptedCount?: number
      acceptanceRate?: number | null
      greenExtensionTotalS?: number
      greenExtension?: number
      speedGuidance?: number
      stationHold?: number
      laneChange?: number
    }
    distributions?: {
      travelTimeS?: number[]
      stoppedTimeS?: number[]
      queueTimeS?: number[]
      averageSpeedKph?: number[]
    }
    outcome?: {
      headwayDeviationS?: number | null
      recoveryRate?: number | null
      averageSpeedKph?: number | null
      travelTimeS?: number | null
      stoppedTimeS?: number | null
      queueTimeS?: number | null
      laneChangeHitRate?: number | null
      laneChangeBenefit?: number | null
    }
    classifications?: Record<string, number>
  }
  evidence: Record<string, unknown>
  startedAt: number
  stoppedAt?: number | null
  simTimeS: number
}

export interface ControlEvaluationManifest {
  checkpointVersion: string
  etaSource: 'native' | 'platform-evaluator' | 'none'
  primaryMetric: string
  punctuality?: {
    checkpointKey: string
    mode: 'headway-band'
    minimumParameter: string
    maximumParameter: string
    targetParameter: string
  }
  checkpoints: Array<{ key: string; label: string }>
  metrics: Array<{ key: string; label: string; direction: 'minimize' | 'maximize'; unit: string }>
}

export interface ControlAlgorithmManifest {
  key: string
  version: string
  name: string
  parameterFields: ControlParameterField[]
  parameterPresets: ControlParameterPreset[]
  evaluation?: ControlEvaluationManifest
}

export interface ControlCheckpointSample {
  busId: string
  checkpointKey: string
  simTimeS: number
  predictedArrivalSimTimeS: number | null
  predictionSource: string
  stage: string
  payload: Record<string, unknown>
}

export interface ControlCheckpointResult {
  busId: string
  checkpointKey: string
  actualArrivalSimTimeS: number
  sampleCount: number
  maeS: number | null
  p90AbsErrorS: number | null
  biasS: number | null
  finalErrorS: number | null
  coverage: number | null
  detail: { errorsS?: number[]; sampleTimesS?: number[] }
}

export interface ControlRunAnalytics {
  run: ControlRunEvaluation
  samples: ControlCheckpointSample[]
  checkpointResults: ControlCheckpointResult[]
}

export interface ControlEtaImpactSample extends ControlCheckpointSample {
  frontReferenceTimeS: number | null
  targetMinArrivalSimTimeS: number | null
  targetMaxArrivalSimTimeS: number | null
  targetArrivalSimTimeS: number | null
  predictedHeadwayS: number | null
  punctualityStatus: 'early' | 'on_time' | 'late' | ''
  deviationToBandS: number | null
}

export interface ControlEtaCommandEvent {
  sourceDecisionId: string
  commandIds: string[]
  triggerSimTimeS: number
  executionSimTimeS: number | null
  kinds: string[]
  label: string
  executionStatus: 'pending' | 'applied' | 'rejected'
  accepted: boolean | null
}

export interface ControlEtaImpact {
  runId: string
  taskId: number
  sceneId: number
  busId: string
  checkpointKey: string
  etaSource: string
  samples: ControlEtaImpactSample[]
  commandEvents: ControlEtaCommandEvent[]
  actualArrivalSimTimeS: number | null
}

export interface ControlComparison {
  referenceRunId: string
  runs: ControlRunEvaluation[]
  analytics: ControlRunAnalytics[]
}

export interface ControlExperimentVariant {
  variantId: string
  experimentId: string
  order: number
  label: string
  sourceTaskId?: number | null
  parameterValues: Record<string, unknown>
  parameterPreset: string
  status: string
  completedCycles: number
  invalidCycles: number
  runIds: string[]
  metrics: Record<string, unknown>
}

export interface ControlExperiment {
  experimentId: string
  name: string
  sceneId: number
  algorithmKey: string
  algorithmVersion: string
  baseTaskId: number
  referenceVariantId: string
  cyclesPerVariant: 1 | 3
  status: string
  currentVariantIndex: number
  currentCycleIndex: number
  retryCount: number
  sumoFingerprint: string
  checkpointVersion: string
  message: string
  variants: ControlExperimentVariant[]
}

export interface ControlRuntimeMapJunction {
  junctionId: string
  tlLogicId: string
  position: { lng: number; lat: number }
  signalAnchor: { lng: number; lat: number }
  polygon: number[][]
  corridorLinkIndices: number[]
  movementLabel?: string
  controlledLinks?: Array<{
    linkIndex: number
    fromEdge: string
    toEdge: string
    fromLane: string
    toLane: string
  }>
  phases: Array<{ index: number; durationS: number; state: string }>
}

export interface ControlRuntimeMapStation {
  stationId: string
  name: string
  laneId: string
  startPosM: number
  endPosM: number
  position: { lng: number; lat: number }
}

export interface ControlRuntimeMapConfig {
  engine: 'maplibre'
  webMap?: {
    engine: 'maplibre'
    lanesUrl: string
    nodesUrl: string
    devicesUrl?: string
    bounds: [number, number, number, number]
  }
  junctions: ControlRuntimeMapJunction[]
  stations?: ControlRuntimeMapStation[]
  corridor: {
    startEdge?: string
    endEdge?: string
    edges: string[]
    segments: Array<{ id: string; edgeIds: string[] }>
  }
}

export interface SumoRuntimeVehicle {
  id: string
  vehicleId: string
  routeId?: string
  edgeId?: string
  laneId?: string
  lanePositionM?: number
  speedMps?: number
  speedKph?: number
  angle?: number
  position: { lng: number; lat: number }
  targetBus?: boolean
  simTimeS?: number
}

export interface SumoRuntimeSignal {
  junctionId: string
  tlLogicId: string
  phaseIndex: number
  programId: string
  rawState: string
  corridorAspect: 'red' | 'yellow' | 'green' | 'unknown'
  remainingS: number
  nextSwitchSimTimeS: number
  extensionS: number
  simTimeS: number
}

export interface SumoRuntimeFrame {
  runId: string
  sceneId: number
  executionEpoch?: number
  transportEpoch?: string
  sequence: number
  eventId: string
  simTimeS: number
  streamStatus: string
  speedRate?: number
  runtimePerformance?: {
    lastPersistDurationMs?: number
    maxPersistDurationMs?: number
    lastPublishGapMs?: number
  }
  timestamp: number
  vehicles: SumoRuntimeVehicle[]
  signals: SumoRuntimeSignal[]
  laneStats: SectionControlLaneSpeed[]
  events?: Array<{
    id: string
    eventType?: string
    fieldLabel?: string
    busId?: string
    stationId?: string
    stationName?: string
    simTimeS?: number
  }>
  control?: Record<string, unknown>
}

export interface ControlVisualCue {
  commandId: string
  relatedCommandIds?: string[]
  sourceDecisionId?: string
  kind: 'green-extension' | 'speed-guidance' | 'lane-guidance' | 'station-hold' | 'command'
  label: string
  detail: string
  busId?: string
  junctionId?: string
  triggerSimTimeS: number
  requestedSeconds?: number
  appliedSeconds?: number
  remainingBeforeS?: number
  remainingAfterS?: number
  speedBeforeKph?: number
  currentSpeedKph?: number
  targetSpeedKph?: number
}

export interface SumoRuntimeSettings {
  sceneId: number
  speedRate: 1 | 2 | 4
  allowedSpeedRates: Array<1 | 2 | 4>
  running: boolean
}

export interface ControlPageFooterStat {
  key: string
  label: string
  value: string
}

export interface ControlPageView {
  sceneId: number | null
  activeTaskId: number | null
  query: string
  totalTaskCount: number
  filteredTaskCount: number
  statusLabels: Record<TaskRecord['status'], string>
  taskFeatures: Record<string, ControlTaskFeature[]>
  tasks: Array<{
    id: number
    sceneId: number | null
    typeName: string
    algoName: string
    sceneName: string
    status: TaskRecord['status']
    statusLabel: string
    features: ControlTaskFeature[]
    issue: string
    actions: ControlTaskRuntimeBinding['actions']
  }>
  taskTypes: OptionItem[]
  candidates: ControlEffectCandidate[]
  footerStats: ControlPageFooterStat[]
  stage: {
    syncLabel: string
    footerStats: ControlPageFooterStat[]
  }
  emptyText: string
}

export interface ControlSceneRuntime {
  sceneId: number | null
  devices: SceneDevice[]
  tasks: ControlTaskRuntimeBinding[]
  readiness: {
    deviceCount: number
    signalDeviceCount: number
    runnableControlTaskCount: number
  }
}

export interface ControlTargetOption {
  value: string
  type: string
  label: string
  detail: string
}

export interface ControlParameterPreset {
  key: string
  label: string
  description: string
  defaults: Record<string, number>
}

export interface ControlPipelineRow {
  [key: string]: unknown
  logId: number
  sceneId: number
  taskId: number
  controlRunId: string
  simTimeS: number
  entityId: string
  pairId?: string
  busId?: string
  sourceDecisionId?: string
  commandId?: string
  actionType?: string
  actionLabel: string
  classificationLabel: string
  statusCode?: string
  statusLabel: string
  stageLabel: string
  candidate_feasible?: boolean
  issue_command?: boolean
  reason?: string
  reasonCode?: string
  reasonLabel?: string
  reject_reason?: string
  requested_extension_s?: number
  executed_extension_s?: number
  actual_speed_mps?: number
  actual_duration_s?: number
  raw?: Record<string, unknown>
}

export interface ControlPipeline {
  sceneId: number | null
  taskId: number | null
  controlRunId: string
  candidates: ControlPipelineRow[]
  decisions: ControlPipelineRow[]
  commands: ControlPipelineRow[]
  executions: ControlPipelineRow[]
  feedback: ControlPipelineRow[]
  signalSupply: ControlPipelineRow[]
  stageLimit?: number
  truncated?: Partial<Record<'candidates' | 'decisions' | 'commands' | 'executions' | 'feedback' | 'signalSupply', boolean>>
}

export interface ControlParameterField {
  key: string
  label: string
  description?: string
  unit?: string
  min?: number
  max?: number
  step?: number
  defaultValue?: number
}

export interface ControlTaskDraft {
  typeName: string
  taskTypeOptions: OptionItem[]
  algoKey: string
  algorithmOptions: AlgoEntry[]
  sceneBinding: 'current' | 'select'
  sceneId: number | null
  paramPreset: string
  parameterValues: Record<string, number>
  dataSource: string
  deviceIds: string[]
  controlTargetId: string
  controlTargetType: string
  targetOptions: ControlTargetOption[]
  parameterPresets: ControlParameterPreset[]
  parameterFields: ControlParameterField[]
}

export interface ControlTaskDraftView {
  draft: ControlTaskDraft
  binding: ControlTaskRuntimeBinding
  summary: {
    algorithm: string
    parameter: string
    target: string
    check: string
  }
  options: {
    taskTypes: OptionItem[]
    algorithms: AlgoEntry[]
    targets: ControlTargetOption[]
    parameterPresets: ControlParameterPreset[]
    parameterFields: ControlParameterField[]
  }
  canSave: boolean
}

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

export interface LiveSignalRun {
  source: string
  device: string
  endpoint: string
  peer: string
  requestId: string
  requestType: string
  targetPhase: number
  requestedSeconds: number
  triggerRemaining: number
  verifyWindow: number
  result: string
}

export interface LiveSignalReplay {
  run: LiveSignalRun
  frames: LiveSignalFrame[]
  events: LiveSignalEvent[]
}

export interface LiveSignalView extends LiveSignalReplay {
  currentFrame: LiveSignalFrame
  frameIndex: number
  phaseLabel: string
  lampLabel: string
  signalHeads: Array<{ label: string; state: 'r' | 'g' | 'y' }>
  summaryRows: Array<{ label: string; value: string; note: string }>
}

export type ControlFeatureKey = 'chain' | 'phase' | 'verify' | 'candidate' | 'event' | 'commands' | 'effects'
export type ControlStageMode = 'chain' | 'phase' | 'verify' | 'table' | 'timeline'
export type ControlResultPanel = 'phase' | 'verify' | 'candidate' | 'event' | 'command-table' | 'effect-table' | 'section-command-table'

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
  toneLabel: string
}

export interface ControlStagePoint {
  label: string
  title: string
  detail: string
  active?: boolean
}

export interface StationControlCommandRow {
  commandId: string
  sourceDecisionId?: string
  commandType?: string
  caseId?: string
  pairId?: string
  busId: string
  frontBusId?: string
  stationName: string
  triggerSimTimeS?: number
  triggerTime: string
  target: string
  kind?: string
  kindLabel?: string
  routeId?: string
  edgeId?: string
  fromLane?: string
  toLane?: string
  scoreGain?: number
  distanceM?: number
  remainingBeforeS?: number
  etaS?: number
  targetPhase?: number
  phase?: string
  classification?: 'on_time' | 'early' | 'late'
  classificationLabel?: string
  tone?: 'good' | 'warn' | 'normal'
  actionType?: string
  actionLabel?: string
  command: string
  commandItems?: StationControlCommandItem[]
  requestedSeconds: number
  appliedSeconds?: number
  remainingAfterS?: number
  holdSeconds?: number
  durationS?: number
  targetSpeedMps?: number
  targetSpeedKph?: number
  signalRequest?: boolean
  executionStatus?: string
  previousNextSwitchSimTimeS?: number | null
  nextSwitchSimTimeS?: number | null
  platformAck?: Record<string, unknown>
  status: string
  statusLabel: string
  instruction: string
  reason: string
}

export interface StationControlEffectRow {
  commandId: string
  caseId?: string
  busId: string
  stationName: string
  routeId?: string
  downstreamStationName?: string
  classification?: 'on_time' | 'early' | 'late'
  classificationLabel?: string
  commandSummary?: string
  expectedHeadwayS?: number | null
  actualHeadwayS?: number | null
  expectedDownstreamArrivalSimTimeS?: number
  actualDownstreamArrivalSimTimeS?: number
  expectedDownstreamArrivalTime?: string
  actualDownstreamArrivalTime?: string
  optimizationSeconds?: number | null
  optimizationTime?: string
  enterSimTimeS?: number
  leaveSimTimeS?: number
  enterTime: string
  leaveTime: string
  baselineTravelTimeS?: number
  priorityTravelTimeS?: number
  travelTime?: string
  baselineSpeedKph?: number
  prioritySpeedKph?: number
  redWaitS?: number
  redWait?: string
  endSimTimeS?: number
  queueBefore: string
  queueAfter: string
  speedBefore: string
  speedAfter: string
  delayBefore: string
  delayAfter: string
  savedSeconds: string
  effective: boolean
  result: string
  evidence: string
}

export interface StationControlCommandItem {
  label: string
  value: string
  tone?: 'good' | 'warn' | 'normal'
}

export interface StationControlClassification {
  caseId: string
  pairId?: string
  busId: string
  frontBusId?: string
  stationName: string
  triggerSimTimeS?: number
  triggerTime: string
  status: 'on_time' | 'early' | 'late'
  statusLabel: string
  tone: 'good' | 'warn' | 'normal'
  predictedStatus?: string
  headwayS?: number | null
  headwayText: string
  expectedHeadwayS?: number | null
  expectedHeadwayText: string
  actualHeadwayS?: number | null
  actualHeadwayText: string
  recovered?: boolean
  actionType: string
  sourceDecisionId?: string
  actionLabel: string
  policy: string
  commandSummary: string
  commandItems: StationControlCommandItem[]
  instruction: string
  issueCommand: boolean
  target: string
  targetPhase?: number
  requestedSeconds?: number
  holdSeconds?: number
  targetSpeedMps?: number
  targetSpeedKph?: number
  reason: string
  source?: string
}

export interface StationControlClassificationGroup {
  key: 'on_time' | 'early' | 'late'
  label: string
  policy: string
  tone: 'good' | 'warn' | 'normal'
  isStrategyOnly?: boolean
  actions?: Array<{ actionType: string; label: string; commandKinds: string[] }>
  count: number
  rows: StationControlClassification[]
}

export interface StationControlSummary {
  taskId?: number
  sceneId?: number
  simTimeS?: number
  playbackTimeCompensationS?: number
  playbackStepS?: number
  playbackSpeed?: number
  source?: string
  sourceLabel?: string
  media?: {
    cameraUrl?: string
    cameraType?: string
    bevUrl?: string
    bevType?: string
  }
  simulationSummary?: Record<string, unknown>
  inputEvents?: unknown[]
  inputStates?: unknown[]
  vehicles?: unknown[]
  classifications?: StationControlClassification[]
  classificationGroups?: StationControlClassificationGroup[]
  allClassificationGroups?: StationControlClassificationGroup[]
  commands?: StationControlCommandRow[]
  effects?: StationControlEffectRow[]
  allClassifications?: StationControlClassification[]
  allCommands?: StationControlCommandRow[]
  allEffects?: StationControlEffectRow[]
  currentClassificationCount?: number
  totalClassificationCount?: number
  currentCommandCount?: number
  currentEffectCount?: number
  totalCommandCount?: number
  totalEffectCount?: number
  controlPipeline?: ControlPipeline
}

export interface SectionControlMetricSummary {
  segment: string
  segmentLabel?: string
  approach: string
  selectedStrategy: string
  fixedExtensionS: number
  baselineAvgKph?: number
  priorityAvgKph?: number
  improvementPct?: number
  baselineCompleted?: number
  priorityCompleted?: number
  currentAverageSpeedKph?: number
  currentVehicleCount?: number
  currentQueueVehicleCount?: number
  currentStoppedVehicleCount?: number
  baselineStatus?: 'missing' | 'stale' | 'pending' | 'calibrating' | 'completed' | 'invalid' | string
  baselineCalibrationStatus?: string
  baselineSource?: string
  baselineCalibratedAt?: number | null
  baselineCycleCount?: number
  baselineRequestedCycles?: number
  baselineCompletedCycles?: number
  baselineMessage?: string
  expectedBusCount?: number
  completedBusCount?: number
  cycleResultStatus?: 'calculating' | 'calibrating' | 'completed' | 'invalid' | string
  lastCompletedCycle?: SectionCompletedCycle | null
}

export interface SectionCycleVehicleResult {
  vehicleId: string
  startSimTimeS?: number
  endSimTimeS?: number
  distanceM?: number
  travelTimeS?: number
  averageSpeedKph?: number
  stoppedTimeS?: number
  queueTimeS?: number
  baselineAverageSpeedKph?: number
  improvementPct?: number | null
}

export interface SectionCompletedCycle {
  runId?: string
  status?: string
  completedAt?: number
  expectedBusCount?: number
  completedBusCount?: number
  pairedSampleCount?: number
  baselineAverageSpeedKph?: number | null
  controlAverageSpeedKph?: number | null
  improvementPct?: number | null
  vehicleResults?: SectionCycleVehicleResult[]
}

export interface SectionBaselineStatus {
  taskId: number
  sceneId: number
  status: string
  calibrationStatus?: string
  source?: string
  fingerprint?: string
  metricVersion?: string
  segmentLabel?: string
  averageSpeedKph?: number | null
  sampleCount: number
  cycleCount: number
  calibratedAt?: number | null
  vehicleResults?: SectionCycleVehicleResult[]
  requestedCycles?: number
  completedCycles?: number
  message?: string
}

export interface SectionControlVehicleSpeed {
  vehicleId: string
  busId?: string
  routeId?: string
  edgeId?: string
  laneId?: string
  lanePositionM?: number
  speedMps?: number
  speedKph?: number
  simTimeS?: number
  stage?: string
}

export interface SectionControlLaneSpeed {
  laneId: string
  simTimeS?: number
  vehicleCount?: number
  averageSpeedKph?: number
  queueCount?: number
  stoppedCount?: number
}

export interface SectionControlSummary {
  taskId?: number
  sceneId?: number
  simTimeS?: number
  currentSimTimeS?: number
  playbackStepS?: number
  playbackSpeed?: number
  playbackTimeCompensationS?: number
  source?: string
  sourceLabel?: string
  scope?: string
  strategy?: string
  runStatus?: string
  media?: StationControlSummary['media']
  metrics?: SectionControlMetricSummary
  currentVehicleSpeeds?: SectionControlVehicleSpeed[]
  currentLaneSpeeds?: SectionControlLaneSpeed[]
  commands?: StationControlCommandRow[]
  effects?: StationControlEffectRow[]
  events?: LiveSignalEvent[]
  allCommands?: StationControlCommandRow[]
  allEffects?: StationControlEffectRow[]
  currentCommandCount?: number
  currentEffectCount?: number
  totalCommandCount?: number
  totalEffectCount?: number
  simulationSummary?: Record<string, unknown>
  completedCycleVehicles?: SectionCycleVehicleResult[]
}

export interface ControlEffects {
  features: ControlTaskFeature[]
  stagePoints: Record<ControlStageMode, ControlStagePoint[]>
  candidates: ControlEffectCandidate[]
}

interface ReplayEnvelope {
  ok: boolean
  replay?: LiveSignalReplay
  error?: string
}

interface SignalViewEnvelope {
  ok: boolean
  view?: LiveSignalView
  error?: string
}

interface EffectsEnvelope {
  ok: boolean
  effects?: ControlEffects
  error?: string
}

interface SignalStatusEnvelope {
  ok: boolean
  status?: SignalStatus
  error?: string
}

interface SignalDeviceStatusEnvelope {
  ok: boolean
  status?: SignalDeviceStatus
  error?: string
}

interface GreenExtensionEnvelope {
  ok: boolean
  command?: GreenExtensionCommand
  error?: string
}

interface ControlCommandsEnvelope {
  ok: boolean
  commands?: GreenExtensionCommand[]
  error?: string
}

interface ControlTaskEnvelope {
  ok: boolean
  task?: ControlTaskRuntimeSnapshot
  error?: string
}

interface ControlTaskRecordEnvelope {
  ok: boolean
  task?: TaskRecord
  error?: string
}

interface ControlTasksEnvelope {
  ok: boolean
  tasks?: TaskRecord[]
  error?: string
}

interface ControlTaskDraftEnvelope {
  ok: boolean
  draft?: ControlTaskDraft
  error?: string
}

interface ControlTaskDraftViewEnvelope {
  ok: boolean
  view?: ControlTaskDraftView
  error?: string
}

interface ControlBindingEnvelope {
  ok: boolean
  binding?: ControlTaskRuntimeBinding
  error?: string
}

interface ControlDeleteEnvelope {
  ok: boolean
  error?: string
}

interface ControlTaskViewEnvelope {
  ok: boolean
  view?: ControlTaskView
  error?: string
}

interface ControlPageViewEnvelope {
  ok: boolean
  view?: ControlPageView
  error?: string
}

interface ControlSceneRuntimeEnvelope {
  ok: boolean
  runtime?: ControlSceneRuntime
  error?: string
}

interface SumoRuntimeSettingsEnvelope {
  ok: boolean
  settings?: SumoRuntimeSettings
  error?: string
}

interface SectionBaselineEnvelope {
  ok: boolean
  baseline?: SectionBaselineStatus
  error?: string
}

interface ControlRunsEnvelope {
  ok: boolean
  runs?: ControlRunEvaluation[]
  error?: string
}

interface ControlAnalyticsEnvelope {
  ok: boolean
  analytics?: ControlRunAnalytics
  error?: string
}

interface ControlEtaImpactEnvelope {
  ok: boolean
  impact?: ControlEtaImpact
  error?: string
}

interface ControlComparisonEnvelope {
  ok: boolean
  comparison?: ControlComparison
  error?: string
}

interface ControlExperimentEnvelope {
  ok: boolean
  experiment?: ControlExperiment
  error?: string
}

interface ControlExperimentsEnvelope {
  ok: boolean
  experiments?: ControlExperiment[]
  error?: string
}

export function createEmptySignalReplay(): LiveSignalReplay {
  return {
    run: {
      source: '-',
      device: '-',
      endpoint: '-',
      peer: '-',
      requestId: '-',
      requestType: '-',
      targetPhase: 0,
      requestedSeconds: 0,
      triggerRemaining: 0,
      verifyWindow: 0,
      result: '暂无回放数据',
    },
    frames: [],
    events: [],
  }
}

export function createEmptySignalView(): LiveSignalView {
  return {
    ...createEmptySignalReplay(),
    currentFrame: {
      seq: '-',
      time: '--:--:--',
      timestamp: 0,
      phase: null,
      lamp: 'none',
      elapsed: null,
      remaining: null,
      total: null,
      note: '暂无回放数据',
    },
    frameIndex: 0,
    phaseLabel: '无运行相位',
    lampLabel: '灭灯/空相位',
    signalHeads: [],
    summaryRows: [],
  }
}

export function createEmptyControlEffects(): ControlEffects {
  return {
    features: [
      {
        key: 'chain',
        label: '执行链路',
        stageMode: 'chain',
        resultPanel: 'event',
        metrics: [],
      },
    ],
    stagePoints: {
      chain: [],
      phase: [],
      verify: [],
      table: [],
      timeline: [],
    },
    candidates: [],
  }
}

export async function fetchLiveSignalReplay() {
  const response = await apiFetch('/api/control/signal/replay')
  const payload = (await response.json().catch(() => null)) as ReplayEnvelope | null
  if (!response.ok || !payload?.ok || !payload.replay) {
    throw new Error(payload?.error || `信号回放接口请求失败: ${response.status}`)
  }
  return payload.replay
}

export async function fetchLiveSignalView(frameIndex?: number) {
  const params = new URLSearchParams()
  if (typeof frameIndex === 'number') {
    params.set('frameIndex', String(frameIndex))
  }
  const suffix = params.toString() ? `?${params}` : ''
  const response = await apiFetch(`/api/control/signal/view${suffix}`)
  const payload = (await response.json().catch(() => null)) as SignalViewEnvelope | null
  if (!response.ok || !payload?.ok || !payload.view) {
    throw new Error(payload?.error || `信号视图接口请求失败: ${response.status}`)
  }
  return payload.view
}

export async function fetchControlEffects(algoKey: string | undefined | null) {
  const params = new URLSearchParams()
  if (algoKey) {
    params.set('algoKey', algoKey)
  }
  const suffix = params.toString() ? `?${params}` : ''
  const response = await apiFetch(`/api/controller/effects${suffix}`)
  const payload = (await response.json().catch(() => null)) as EffectsEnvelope | null
  if (!response.ok || !payload?.ok || !payload.effects) {
    throw new Error(payload?.error || `控制效果接口请求失败: ${response.status}`)
  }
  return payload.effects
}

export async function fetchSignalStatus() {
  const response = await apiFetch('/api/status', { dedupeKey: 'GET /api/status' })
  const payload = (await response.json().catch(() => null)) as SignalStatusEnvelope | null
  if (!response.ok || !payload?.ok || !payload.status) {
    throw new Error(payload?.error || `信号状态接口请求失败: ${response.status}`)
  }
  return payload.status
}

export async function fetchSignalDeviceStatus(deviceId: string) {
  const response = await apiFetch(`/api/controller/signals/${encodeURIComponent(deviceId)}/status`)
  const payload = (await response.json().catch(() => null)) as SignalDeviceStatusEnvelope | null
  if (!response.ok || !payload?.ok || !payload.status) {
    throw new Error(payload?.error || `信号机状态接口请求失败: ${response.status}`)
  }
  return payload.status
}

export async function requestGreenExtension(deviceId: string, input: { targetPhase: number; requestedSeconds: number }) {
  const response = await apiFetch(`/api/controller/signals/${encodeURIComponent(deviceId)}/green-extension`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(input),
  })
  const payload = (await response.json().catch(() => null)) as GreenExtensionEnvelope | null
  if (!response.ok || !payload?.ok || !payload.command) {
    throw new Error(payload?.error || `绿延命令下发失败: ${response.status}`)
  }
  return payload.command
}

export async function fetchControlCommands(limit = 50) {
  const params = new URLSearchParams({ limit: String(limit) })
  const response = await apiFetch(`/api/controller/commands?${params}`)
  const payload = (await response.json().catch(() => null)) as ControlCommandsEnvelope | null
  if (!response.ok || !payload?.ok || !payload.commands) {
    throw new Error(payload?.error || `控制命令列表接口请求失败: ${response.status}`)
  }
  return payload.commands
}

export async function fetchSignalCommands(deviceId: string, limit = 50) {
  const params = new URLSearchParams({ limit: String(limit) })
  const response = await apiFetch(`/api/controller/signals/${encodeURIComponent(deviceId)}/commands?${params}`)
  const payload = (await response.json().catch(() => null)) as ControlCommandsEnvelope | null
  if (!response.ok || !payload?.ok || !payload.commands) {
    throw new Error(payload?.error || `信号机命令列表接口请求失败: ${response.status}`)
  }
  return payload.commands
}

export async function fetchControlSceneRuntime(sceneId: number) {
  const response = await apiFetch(`/api/controller/scenes/${sceneId}/runtime`)
  const payload = (await response.json().catch(() => null)) as ControlSceneRuntimeEnvelope | null
  if (!response.ok || !payload?.ok || !payload.runtime) {
    throw new Error(payload?.error || `控制运行上下文接口请求失败: ${response.status}`)
  }
  return payload.runtime
}

export async function fetchSumoRuntimeSettings(sceneId: number) {
  const response = await apiFetch(`/api/sensor/scenes/${sceneId}/runtime/settings`, {
    dedupeKey: `GET /api/sensor/scenes/${sceneId}/runtime/settings`,
  })
  const payload = (await response.json().catch(() => null)) as SumoRuntimeSettingsEnvelope | null
  if (!response.ok || !payload?.ok || !payload.settings) {
    throw new Error(payload?.error || `SUMO 档位读取失败: ${response.status}`)
  }
  return payload.settings
}

export async function updateSumoRuntimeSettings(sceneId: number, speedRate: 1 | 2 | 4) {
  const response = await apiFetch(`/api/sensor/scenes/${sceneId}/runtime/settings`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ speedRate }),
    dedupeKey: `PATCH /api/sensor/scenes/${sceneId}/runtime/settings`,
  })
  const payload = (await response.json().catch(() => null)) as SumoRuntimeSettingsEnvelope | null
  if (!response.ok || !payload?.ok || !payload.settings) {
    throw new Error(payload?.error || `SUMO 档位切换失败: ${response.status}`)
  }
  return payload.settings
}

export async function fetchControlTasks(sceneId?: number | null) {
  const suffix = typeof sceneId === 'number' ? `?sceneId=${sceneId}` : ''
  const response = await apiFetch(`/api/controller/tasks${suffix}`)
  const payload = (await response.json().catch(() => null)) as ControlTasksEnvelope | null
  if (!response.ok || !payload?.ok || !payload.tasks) {
    throw new Error(payload?.error || `控制任务列表接口请求失败: ${response.status}`)
  }
  return payload.tasks
}

export async function fetchControlTaskDraft(input: { sceneId?: number | null } = {}) {
  const params = new URLSearchParams()
  if (typeof input.sceneId === 'number') {
    params.set('sceneId', String(input.sceneId))
  }
  const suffix = params.toString() ? `?${params}` : ''
  const response = await apiFetch(`/api/controller/tasks/draft${suffix}`)
  const payload = (await response.json().catch(() => null)) as ControlTaskDraftEnvelope | null
  if (!response.ok || !payload?.ok || !payload.draft) {
    throw new Error(payload?.error || `控制任务草稿接口请求失败: ${response.status}`)
  }
  return payload.draft
}

export async function fetchControlTaskDraftView(input: { sceneId?: number | null; task?: Partial<WorkspaceTaskDraft & TaskRecord> }) {
  const response = await apiFetch('/api/controller/tasks/draft/view', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      sceneId: input.sceneId ?? input.task?.sceneId ?? null,
      task: input.task ?? null,
    }),
  })
  const payload = (await response.json().catch(() => null)) as ControlTaskDraftViewEnvelope | null
  if (!response.ok || !payload?.ok || !payload.view) {
    throw new Error(payload?.error || `控制任务草稿视图接口请求失败: ${response.status}`)
  }
  return payload.view
}

export async function checkControlTaskBinding(input: { taskId?: number; task?: Partial<WorkspaceTaskDraft & TaskRecord> }) {
  const taskId = input.taskId ?? input.task?.id ?? 0
  const response = await apiFetch(`/api/controller/tasks/${taskId}/bindings/check`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ task: input.task ?? null }),
  })
  const payload = (await response.json().catch(() => null)) as ControlBindingEnvelope | null
  if (!response.ok || !payload?.ok || !payload.binding) {
    throw new Error(payload?.error || `控制任务绑定校验失败: ${response.status}`)
  }
  return payload.binding
}

export async function createControlTask(task: WorkspaceTaskDraft) {
  const response = await apiFetch('/api/controller/tasks', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ task }),
  })
  const payload = (await response.json().catch(() => null)) as ControlTaskRecordEnvelope | null
  if (!response.ok || !payload?.ok || !payload.task) {
    throw new Error(payload?.error || `控制任务创建失败: ${response.status}`)
  }
  return payload.task
}

export async function updateControlTask(taskId: number, task: Partial<TaskRecord>) {
  const response = await apiFetch(`/api/controller/tasks/${taskId}`, {
    method: 'PATCH',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ task }),
  })
  const payload = (await response.json().catch(() => null)) as ControlTaskRecordEnvelope | null
  if (!response.ok || !payload?.ok || !payload.task) {
    throw new Error(payload?.error || `控制任务更新失败: ${response.status}`)
  }
  return payload.task
}

export async function deleteControlTask(taskId: number) {
  const response = await apiFetch(`/api/controller/tasks/${taskId}`, {
    method: 'DELETE',
  })
  const payload = (await response.json().catch(() => null)) as ControlDeleteEnvelope | null
  if (!response.ok || !payload?.ok) {
    throw new Error(payload?.error || `控制任务删除失败: ${response.status}`)
  }
}

async function updateControlTaskRuntime(taskId: number, action: 'start' | 'complete' | 'stop') {
  const response = await apiFetch(`/api/controller/tasks/${taskId}/${action}`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    timeoutMs: action === 'start' ? 180000 : 30000,
    body: JSON.stringify({}),
  })
  const payload = (await response.json().catch(() => null)) as ControlTaskEnvelope | null
  if (!response.ok || !payload?.ok || !payload.task) {
    throw new Error(payload?.error || `控制任务${action}失败: ${response.status}`)
  }
  return payload.task
}

export function startControlTask(taskId: number) {
  return updateControlTaskRuntime(taskId, 'start')
}

export function completeControlTask(taskId: number) {
  return updateControlTaskRuntime(taskId, 'complete')
}

export function stopControlTask(taskId: number) {
  return updateControlTaskRuntime(taskId, 'stop')
}

export async function fetchControlTaskView(taskId: number, featureKey: string) {
  const params = new URLSearchParams()
  params.set('featureKey', featureKey)
  const response = await apiFetch(`/api/controller/tasks/${taskId}/view?${params}`, {
    dedupeKey: `GET /api/controller/tasks/${taskId}/view`,
  })
  const payload = (await response.json().catch(() => null)) as ControlTaskViewEnvelope | null
  if (!response.ok || !payload?.ok || !payload.view) {
    throw new Error(payload?.error || `控制任务视图接口请求失败: ${response.status}`)
  }
  return payload.view
}

export async function fetchSectionBaseline(taskId: number) {
  const response = await apiFetch(`/api/controller/tasks/${taskId}/baseline`, {
    dedupeKey: `GET /api/controller/tasks/${taskId}/baseline`,
  })
  const payload = (await response.json().catch(() => null)) as SectionBaselineEnvelope | null
  if (!response.ok || !payload?.ok || !payload.baseline) {
    throw new Error(payload?.error || `区段实测基线读取失败: ${response.status}`)
  }
  return payload.baseline
}

export async function calibrateSectionBaseline(taskId: number, cycleCount: 1 | 3) {
  const response = await apiFetch(`/api/controller/tasks/${taskId}/baseline/calibrate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ cycleCount }),
  })
  const payload = (await response.json().catch(() => null)) as SectionBaselineEnvelope | null
  if (!response.ok || !payload?.ok || !payload.baseline) {
    throw new Error(payload?.error || `区段实测基线校准失败: ${response.status}`)
  }
  return payload.baseline
}

export async function fetchControlPageView(input: { sceneId?: number | null; activeTaskId?: number | null; query?: string } = {}) {
  const params = new URLSearchParams()
  if (typeof input.sceneId === 'number') params.set('sceneId', String(input.sceneId))
  if (typeof input.activeTaskId === 'number') params.set('activeTaskId', String(input.activeTaskId))
  if (input.query?.trim()) {
    params.set('query', input.query.trim())
  }
  const suffix = params.toString() ? `?${params}` : ''
  const response = await apiFetch(`/api/controller/page/view${suffix}`)
  const payload = (await response.json().catch(() => null)) as ControlPageViewEnvelope | null
  if (!response.ok || !payload?.ok || !payload.view) {
    throw new Error(payload?.error || `控制页视图接口请求失败: ${response.status}`)
  }
  return payload.view
}

export async function fetchControlTaskRuns(taskId: number) {
  const response = await apiFetch(`/api/controller/tasks/${taskId}/runs`, {
    dedupeKey: `GET /api/controller/tasks/${taskId}/runs`,
  })
  const payload = (await response.json().catch(() => null)) as ControlRunsEnvelope | null
  if (!response.ok || !payload?.ok || !payload.runs) {
    throw new Error(payload?.error || `控制运行列表读取失败: ${response.status}`)
  }
  return payload.runs
}

export async function fetchControlAlgorithmManifest(algorithmKey: string) {
  const response = await apiFetch(`/api/computer/algorithms/${encodeURIComponent(algorithmKey)}/manifest`, {
    dedupeKey: `GET /api/computer/algorithms/${algorithmKey}/manifest`,
  })
  const payload = (await response.json().catch(() => null)) as {
    ok?: boolean
    error?: string
    manifest?: ControlAlgorithmManifest
  } | null
  if (!response.ok || !payload?.ok || !payload.manifest) {
    throw new Error(payload?.error || `控制算法评价配置读取失败: ${response.status}`)
  }
  return payload.manifest
}

export async function fetchControlRunAnalytics(runId: string) {
  const response = await apiFetch(`/api/controller/runs/${encodeURIComponent(runId)}/analytics`, {
    dedupeKey: `GET /api/controller/runs/${runId}/analytics`,
  })
  const payload = (await response.json().catch(() => null)) as ControlAnalyticsEnvelope | null
  if (!response.ok || !payload?.ok || !payload.analytics) {
    throw new Error(payload?.error || `控制运行评价读取失败: ${response.status}`)
  }
  return payload.analytics
}

export async function fetchControlEtaImpact(input: {
  runId: string
  busId: string
  checkpointKey?: string
  since?: number
  signal?: AbortSignal
}) {
  const params = new URLSearchParams({
    busId: input.busId,
    checkpointKey: input.checkpointKey || 'downstream_arrival',
  })
  if (typeof input.since === 'number' && Number.isFinite(input.since)) params.set('since', String(input.since))
  const response = await apiFetch(`/api/controller/runs/${encodeURIComponent(input.runId)}/eta-impact?${params}`, {
    dedupeKey: `GET /api/controller/runs/${input.runId}/eta-impact/${input.busId}`,
    signal: input.signal,
  })
  const payload = (await response.json().catch(() => null)) as ControlEtaImpactEnvelope | null
  if (!response.ok || !payload?.ok || !payload.impact) {
    throw new Error(payload?.error || `控制指令 ETA 联动读取失败: ${response.status}`)
  }
  return payload.impact
}

export async function fetchControlComparison(runIds: string[], referenceRunId: string) {
  const response = await apiFetch('/api/controller/comparisons/view', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ runIds, referenceRunId }),
  })
  const payload = (await response.json().catch(() => null)) as ControlComparisonEnvelope | null
  if (!response.ok || !payload?.ok || !payload.comparison) {
    throw new Error(payload?.error || `参数对比生成失败: ${response.status}`)
  }
  return payload.comparison
}

export async function createControlExperiment(input: {
  name: string
  baseTaskId: number
  cyclesPerVariant: 1 | 3
  referenceVariantId?: string
  variants: Array<{
    variantId?: string
    label: string
    sourceTaskId?: number
    parameterPreset?: string
    parameterValues?: Record<string, unknown>
  }>
}) {
  const response = await apiFetch('/api/controller/experiments', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
    timeoutMs: 180000,
  })
  const payload = (await response.json().catch(() => null)) as ControlExperimentEnvelope | null
  if (!response.ok || !payload?.ok || !payload.experiment) {
    throw new Error(payload?.error || `参数实验创建失败: ${response.status}`)
  }
  return payload.experiment
}

export async function fetchControlExperiments(sceneId: number, algorithmKey: string) {
  const params = new URLSearchParams({ sceneId: String(sceneId), algorithmKey })
  const response = await apiFetch(`/api/controller/experiments?${params}`, {
    dedupeKey: `GET /api/controller/experiments/${sceneId}/${algorithmKey}`,
  })
  const payload = (await response.json().catch(() => null)) as ControlExperimentsEnvelope | null
  if (!response.ok || !payload?.ok || !payload.experiments) {
    throw new Error(payload?.error || `参数实验列表读取失败: ${response.status}`)
  }
  return payload.experiments
}

export async function fetchControlExperiment(experimentId: string) {
  const response = await apiFetch(`/api/controller/experiments/${encodeURIComponent(experimentId)}`, {
    dedupeKey: `GET /api/controller/experiments/${experimentId}`,
  })
  const payload = (await response.json().catch(() => null)) as ControlExperimentEnvelope | null
  if (!response.ok || !payload?.ok || !payload.experiment) {
    throw new Error(payload?.error || `参数实验读取失败: ${response.status}`)
  }
  return payload.experiment
}

export async function cancelControlExperiment(experimentId: string) {
  const response = await apiFetch(`/api/controller/experiments/${encodeURIComponent(experimentId)}/cancel`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({}),
  })
  const payload = (await response.json().catch(() => null)) as ControlExperimentEnvelope | null
  if (!response.ok || !payload?.ok || !payload.experiment) {
    throw new Error(payload?.error || `参数实验取消失败: ${response.status}`)
  }
  return payload.experiment
}
