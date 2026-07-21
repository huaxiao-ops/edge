import { computed, ref, watch } from 'vue'
import { defineStore } from 'pinia'
import {
  deleteWorkspaceScene,
  fetchMonitorWorkspace,
  type MonitorWorkspaceSnapshot,
  updateWorkspaceScene,
} from '../lib/workspaceApi'
import {
  createSensorTask,
  deleteSensorTask,
  fetchPerceptionTaskResults,
  fetchSensorParameterSchema,
  fetchSensorPageView,
  fetchSensorSceneRuntime,
  fetchSensorTaskDraft,
  fetchSensorTaskDraftView,
  startPerceptionTask,
  stopPerceptionTask,
  updateSensorTask,
  type SensorParameterSchema,
  type SensorParameterPreset,
  type SensorDataSourceOption,
  type SensorTaskDraftView,
  type SensorPageView,
  type SensorResultView,
  type SensorSceneRuntime,
  type SensorTaskRuntimeBinding,
} from '../lib/perceptionApi'
import {
  addAdapterSceneDevice,
  addAdapterDataSource,
  checkAdapterDeviceDraft,
  checkAdapterSceneDevice,
  createAdapterSceneFromDraft,
  deleteAdapterDataSource,
  addAdapterSpatialBinding,
  deleteAdapterSpatialBinding,
  convertRoadnetAsset,
  deleteAdapterSceneDevice,
  fetchAdapterSceneDraft,
  fetchAdapterSceneDraftView,
  fetchAdapterScenePageView,
  fetchSceneContext,
  fetchSpatialBindingCandidates,
  importSumoPackage,
  inspectAdapterSceneDraftSumo,
  inspectSumoPackage,
  normalizeAdapterDeviceDraft,
  updateAdapterDataSource,
  updateAdapterSceneDevice,
  updateAdapterSpatialBinding,
  type AdapterScenePageView,
  type AdapterSceneDraftView,
  type SceneContext,
  type AdapterSceneDraftValidation,
  type SpatialBindingCandidates,
} from '../lib/adapterApi'
import { fetchPlatformConfig, type PlatformConfig } from '../lib/configApi'
import {
  calibrateSectionBaseline as calibrateSectionBaselineRuntime,
  completeControlTask as completeControlTaskRuntime,
  createEmptySignalView,
  createControlTask,
  deleteControlTask,
  fetchControlPageView,
  fetchControlSceneRuntime,
  fetchControlTasks,
  fetchControlTaskDraft,
  fetchControlTaskDraftView,
  fetchControlTaskView,
  fetchLiveSignalView,
  fetchSignalStatus,
  startControlTask as startControlTaskRuntime,
  stopControlTask as stopControlTaskRuntime,
  updateControlTask,
  type ControlFeatureKey,
  type ControlPageView,
  type ControlParameterField,
  type ControlParameterPreset,
  type ControlSceneRuntime,
  type ControlTaskDraftView,
  type ControlTaskFeature,
  type ControlTaskRuntimeBinding,
  type ControlTargetOption,
  type ControlTaskView,
} from '../lib/controlApi'
import {
  createComputerJob,
  fetchComputerAlgorithms,
  fetchComputerPageView,
  fetchComputerJobs,
  fetchComputerResources,
  fetchComputerRunners,
  fetchComputerWorker,
  type ComputerAlgorithm,
  type ComputerJob,
  type ComputerPageView,
  type ComputerResource,
  type ComputerRunner,
  type ComputerWorkerStatus,
} from '../lib/computerApi'
import {
  algoEntries as defaultAlgoEntries,
  controlTaskTypeOptions as defaultControlTaskTypeOptions,
  getRoadnetFormatLabel,
  navTabs as defaultNavTabs,
  phaseDurations as defaultPhaseDurations,
  roadnetFileAcceptMap,
  sceneDataModeOptions as defaultSceneDataModeOptions,
  sceneDeviceProtoOptions as defaultSceneDeviceProtoOptions,
  sceneDeviceTypeOptions as defaultSceneDeviceTypeOptions,
  sceneDeviceVendorOptions as defaultSceneDeviceVendorOptions,
  sceneRoadnetFormatOptions as defaultSceneRoadnetFormatOptions,
  sceneRoadnetOptions as defaultSceneRoadnetOptions,
  sceneRoadnetSourceOptions as defaultSceneRoadnetSourceOptions,
  senseDeviceCategories as defaultSenseDeviceCategories,
  senseHotspots,
  senseTaskDataSourceOptions as defaultSenseTaskDataSourceOptions,
  senseTaskParamPresetOptions as defaultSenseTaskParamPresetOptions,
  senseTaskSceneBindingOptions as defaultSenseTaskSceneBindingOptions,
  senseTaskTypeOptions as defaultSenseTaskTypeOptions,
  signalHeads as defaultSignalHeads,
  type AdapterReadiness,
  type AlgoDomain,
  type AlgoEntry,
  type OptionItem,
  type PerceptionResultFrame,
  type PerceptionTaskSnapshot,
  type RoadnetId,
  type SceneDevice,
  type SceneDataSource,
  type SceneRecord,
  type SceneSpatialBinding,
  type SideKey,
  type TaskRecord,
  type TabKey,
} from '../data/monitorData'
import { resolveSenseScenarioProfile } from '../data/senseProfiles'
import { importLocalRoadnetSceneFromFile } from '../lib/localRoadnetImport'
import {
  buildLocalSceneRuntimeContext,
  getSceneDeviceId,
  normalizeLocalRuntimeDevices,
  resolveLocalSenseTaskRuntime,
  type SceneRuntimeContext,
} from '../lib/localSceneRuntime'
import { buildRoadnetHotspots, isBuiltinRoadnet, loadRoadnetScene, type RoadnetSceneAsset } from '../lib/sceneMap'
import {
  createInitialDeviceDraft,
  createInitialSceneDraft,
  createInitialTaskDraft,
  type DeviceDraft,
  type SceneDraft,
  type TaskDraft,
} from './monitor/drafts'
import { persistLocalWorkspaceSnapshot, readLocalWorkspaceSnapshot } from './monitor/workspacePersistence'

type ModalKind = 'scene' | 'sense' | 'control'
type WorkspaceMode = 'remote' | 'local'
type NoticeTone = 'success' | 'error' | 'info'

interface UiNotice {
  id: number
  tone: NoticeTone
  message: string
}

const defaultPlatformConfig: PlatformConfig = {
  version: 1,
  navTabs: defaultNavTabs,
  sceneRoadnetOptions: defaultSceneRoadnetOptions,
  sceneRoadnetSourceOptions: defaultSceneRoadnetSourceOptions,
  sceneRoadnetFormatOptions: defaultSceneRoadnetFormatOptions,
  sceneDataModeOptions: defaultSceneDataModeOptions,
  sceneDeviceTypeOptions: defaultSceneDeviceTypeOptions,
  sceneDeviceVendorOptions: defaultSceneDeviceVendorOptions,
  sceneDeviceProtoOptions: defaultSceneDeviceProtoOptions,
  senseTaskTypeOptions: defaultSenseTaskTypeOptions,
  senseDeviceCategories: defaultSenseDeviceCategories,
  senseTaskSceneBindingOptions: defaultSenseTaskSceneBindingOptions,
  senseTaskParamPresetOptions: defaultSenseTaskParamPresetOptions,
  senseTaskDataSourceOptions: defaultSenseTaskDataSourceOptions,
  controlTaskTypeOptions: defaultControlTaskTypeOptions,
  algoEntries: defaultAlgoEntries,
  signalHeads: defaultSignalHeads,
  phaseDurations: defaultPhaseDurations,
}

export const useMonitorStore = defineStore('monitor', () => {
  const platformConfig = ref<PlatformConfig>(defaultPlatformConfig)
  const activeTab = ref<TabKey>('scene')
  const query = ref('')
  const collapsed = ref<Record<TabKey, Record<SideKey, boolean>>>({
    scene: { left: false, right: false },
    sense: { left: false, right: false },
    control: { left: false, right: false },
    algo: { left: false, right: false },
  })
  const scenes = ref<SceneRecord[]>([])
  const senseTasks = ref<TaskRecord[]>([])
  const controlTasks = ref<TaskRecord[]>([])
  const activeSceneId = ref<number | null>(scenes.value[0]?.id ?? null)
  const activeSenseHotspotId = ref<string | null>(null)
  const activeAlgo = ref<{ domain: AlgoDomain; key: string }>({ domain: 'sense', key: 'sumo-object-perception' })
  const currentPhase = ref(1)
  const phaseElapsed = ref(0)
  const phaseDuration = ref(defaultPhaseDurations[0] ?? 30)
  const signalStatusError = ref('')
  const regionPulse = ref(0)
  const roadnetAssets = ref<Record<RoadnetId, RoadnetSceneAsset>>({})
  const roadnetLoading = ref<Partial<Record<RoadnetId, boolean>>>({})
  const workspaceReady = ref(false)
  const workspaceSaving = ref(false)
  const workspaceError = ref('')
  const workspaceMode = ref<WorkspaceMode>('remote')
  const activeModal = ref<ModalKind | null>(null)
  const modalError = ref('')
  const uiNotice = ref<UiNotice | null>(null)
  const perceptionSnapshots = ref<Record<number, PerceptionTaskSnapshot>>({})
  const perceptionFrames = ref<Record<number, PerceptionResultFrame>>({})
  const perceptionErrors = ref<Record<number, string>>({})
  const sensorResultViews = ref<Record<number, SensorResultView>>({})
  const sensorSceneRuntimes = ref<Record<number, SensorSceneRuntime>>({})
  const sensorPageView = ref<SensorPageView>(createEmptySensorPageView())
  const sensorPageViewError = ref('')
  const sensorSceneRuntimeLoading = ref<Record<number, boolean>>({})
  const sensorSceneRuntimeErrors = ref<Record<number, string>>({})
  const senseDraftRuntime = ref<SensorSceneRuntime | null>(null)
  const senseDraftBinding = ref<SensorTaskRuntimeBinding | null>(null)
  const senseDraftView = ref<SensorTaskDraftView | null>(null)
  const senseDraftTaskTypeOptions = ref<OptionItem[]>([])
  const senseDraftAlgorithmOptions = ref<AlgoEntry[]>([])
  const senseDraftDataSourceOptions = ref<SensorDataSourceOption[]>([])
  const senseParameterSchema = ref<SensorParameterSchema | null>(null)
  const senseDraftRuntimeError = ref('')
  const senseParameterSchemaError = ref('')
  let senseDraftViewRequestId = 0
  let controlDraftViewRequestId = 0
  let senseDraftViewRefreshTimer: number | null = null
  let controlDraftViewRefreshTimer: number | null = null
  const draftViewRefreshDebounceMs = 180
  const controlSceneRuntimes = ref<Record<number, ControlSceneRuntime>>({})
  const controlDraftTaskTypeOptions = ref<OptionItem[]>([])
  const controlDraftAlgorithmOptions = ref<AlgoEntry[]>([])
  const controlDraftTargetOptions = ref<ControlTargetOption[]>([])
  const controlDraftParameterPresets = ref<ControlParameterPreset[]>([])
  const controlDraftParameterFields = ref<ControlParameterField[]>([])
  const controlDraftBinding = ref<ControlTaskRuntimeBinding | null>(null)
  const controlDraftView = ref<ControlTaskDraftView | null>(null)
  const controlDraftRuntimeError = ref('')
  const controlRuntimeLoading = ref<Record<number, boolean>>({})
  const controlRuntimeErrors = ref<Record<number, string>>({})
  const liveFrameIndex = ref(0)
  const liveSignalView = ref(createEmptySignalView())
  const controlTaskViews = ref<Record<string, ControlTaskView>>({})
  const controlPageView = ref<ControlPageView>(createEmptyControlPageView())
  const activeControlTaskId = ref<number | null>(null)
  const activeControlFeatureKey = ref<ControlFeatureKey>('chain')
  const sceneContexts = ref<Record<number, SceneContext>>({})
  const adapterScenePageView = ref<AdapterScenePageView>(createEmptyAdapterScenePageView())
  const adapterScenePageViewError = ref('')
  const adapterSceneDraftView = ref<AdapterSceneDraftView | null>(null)
  const sceneDraftValidation = ref<AdapterSceneDraftValidation | null>(null)
  const sceneDraftValidationError = ref('')
  const sceneContextLoading = ref<Record<number, boolean>>({})
  const sceneContextErrors = ref<Record<number, string>>({})
  const spatialBindingCandidates = ref<Record<number, SpatialBindingCandidates>>({})
  const spatialBindingCandidateLoading = ref<Record<number, boolean>>({})
  const spatialBindingCandidateErrors = ref<Record<number, string>>({})
  const computerAlgorithms = ref<ComputerAlgorithm[]>([])
  const computerResources = ref<ComputerResource[]>([])
  const computerRunners = ref<ComputerRunner[]>([])
  const computerJobs = ref<ComputerJob[]>([])
  const computerWorker = ref<ComputerWorkerStatus>({ enabled: false, running: false })
  const computerPageView = ref<ComputerPageView>(createEmptyComputerPageView())
  const computerLoading = ref(false)
  const computerError = ref('')
  const runningComputerRunnerKey = ref('')
  const sceneDraft = ref(createInitialSceneDraft(platformConfig.value))
  const tempDevices = ref<SceneDevice[]>([])
  const deviceDraft = ref<DeviceDraft>(createInitialDeviceDraft(platformConfig.value))
  const senseDraft = ref<TaskDraft>(createInitialTaskDraft(platformConfig.value))
  const controlDraft = ref<TaskDraft>(createInitialTaskDraft(platformConfig.value))
  const activeSenseTaskId = ref<number | null>(senseTasks.value[0]?.id ?? null)
  let clockId: number | null = null
  let signalStatusBusy = false
  const signalStatusRefreshMs = 2000
  let noticeTimer: number | null = null
  let adapterScenePageViewRequestId = 0
  let sensorPageViewRequestId = 0
  let controlPageViewRequestId = 0
  let controlTaskViewRequestId = 0
  let activeSceneRefreshTimer: number | null = null
  let sensorPageRefreshTimer: number | null = null
  let adapterPageRefreshTimer: number | null = null
  let controlPageRefreshTimer: number | null = null
  let computerRefreshTimer: number | null = null
  const viewRefreshDebounceMs = 250
  const controlTaskViewBusy: Record<string, boolean> = {}
  const perceptionTaskResultBusy: Record<number, boolean> = {}
  const perceptionPollers: Record<number, number> = {}
  const perceptionPollingGeneration: Record<number, number> = {}
  const controlTaskBusy = ref<Record<number, boolean>>({})

  const normalizedQuery = computed(() => query.value.trim().toLowerCase())

  function matchesQuery(values: Array<string | number | undefined | null>) {
    if (!normalizedQuery.value) return true
    return values.some((value) => String(value ?? '').toLowerCase().includes(normalizedQuery.value))
  }

  const filteredScenes = computed(() =>
    scenes.value.filter((scene) =>
      matchesQuery([
        scene.name,
        scene.roadnetFmt,
        scene.roadnetSourceType === 'imported' ? '导入路网' : '已有路网',
        scene.roadnetFileName,
        scene.dataMode,
        ...scene.devices.map(
          (device) =>
            `${device.type} ${device.name} ${device.vendor} ${device.proto} ${device.endpoint ?? ''} ${device.dataConfig ?? ''} ${device.status ?? ''}`,
        ),
      ]),
    ),
  )
  const taskDraftSceneOptions = computed(() => scenes.value.map((scene) => ({ id: scene.id, name: scene.name })))

  const filteredSenseTasks = computed(() =>
    senseTasks.value.filter(
      (task) =>
        task.sceneId === activeScene.value?.id &&
        matchesQuery([task.typeName, task.algoName, task.status, task.sceneName, task.parameterSummary, task.dataSummary]),
    ),
  )

  const filteredControlTasks = computed(() =>
    controlTasks.value.filter(
      (task) =>
        task.sceneId === activeScene.value?.id &&
        matchesQuery([task.typeName, task.algoName, task.status, task.sceneName, task.parameterSummary, task.dataSummary]),
    ),
  )
  const liveSignalFrames = computed(() => liveSignalView.value.frames)
  const currentLiveFrame = computed(() => liveSignalView.value.currentFrame)
  const liveSignalHeads = computed(() => liveSignalView.value.signalHeads)
  const livePhaseLabel = computed(() => liveSignalView.value.phaseLabel)
  const liveLampLabel = computed(() => liveSignalView.value.lampLabel)
  const liveSummaryRows = computed(() => liveSignalView.value.summaryRows)
  const activeControlTask = computed(
    () =>
      filteredControlTasks.value.find((task) => task.id === activeControlTaskId.value) ??
      (workspaceMode.value === 'remote'
        ? filteredControlTasks.value.find((task) => task.id === controlPageView.value.tasks[0]?.id)
        : filteredControlTasks.value[0]) ??
      null,
  )
  const emptyControlFeature: ControlTaskFeature = {
    key: 'chain',
    label: '控制链路',
    stageMode: 'chain',
    resultPanel: 'phase',
    metrics: [],
  }
  const activeControlPageTask = computed(() =>
    activeControlTaskId.value
      ? controlPageView.value.tasks.find((task) => task.id === activeControlTaskId.value) ?? null
      : null,
  )
  const activeControlFeatures = computed(() => activeControlPageTask.value?.features ?? [])
  const activeControlFeature = computed(
    () =>
      activeControlFeatures.value.find((feature) => feature.key === activeControlFeatureKey.value) ??
      activeControlFeatures.value[0] ??
      emptyControlFeature,
  )
  const activeControlTaskView = computed(() =>
    activeControlTask.value
      ? (() => {
          const view = controlTaskViews.value[controlTaskViewKey(activeControlTask.value.id, activeControlFeatureKey.value)] ?? null
          if (!view) return null
          if (typeof view.sceneId === 'number' && view.sceneId !== activeScene.value?.id) return null
          return view.taskId === activeControlTask.value.id ? view : null
        })()
      : null,
  )
  const activeControlTaskStatus = computed(
    () => activeControlPageTask.value?.status ?? activeControlTask.value?.status ?? 'ready',
  )
  const activeControlStagePoints = computed(() => activeControlTaskView.value?.stagePoints ?? [])
  const activeControlEvents = computed(() => activeControlTaskView.value?.events ?? liveSignalView.value.events)
  const activeControlCommandRows = computed(() => activeControlTaskView.value?.commandRows ?? [])
  const activeControlEffectRows = computed(() => activeControlTaskView.value?.effectRows ?? [])
  const connectedComputerAlgorithms = computed(() =>
    computerAlgorithms.value.filter((item) => item.status === 'available'),
  )
  const senseComputerAlgorithms = computed(() => computerAlgorithms.value.filter((item) => item.domain === 'sense'))
  const controlComputerAlgorithms = computed(() => computerAlgorithms.value.filter((item) => item.domain === 'control'))
  const onlineComputerResources = computed(() => computerResources.value.filter((item) => item.status === 'online'))
  const availableComputerRunners = computed(() => computerRunners.value.filter((item) => item.status === 'available'))
  const activeComputerJobs = computed(() =>
    computerJobs.value.filter((item) => ['queued', 'running'].includes(item.status)),
  )
  const computerWorkerLabel = computed(() =>
    computerWorker.value.enabled ? (computerWorker.value.running ? '运行中' : '已启用') : '未启用',
  )

  const navTabs = computed(() => platformConfig.value.navTabs)
  const sceneRoadnetOptions = computed(() => platformConfig.value.sceneRoadnetOptions)
  const sceneRoadnetSourceOptions = computed(() => platformConfig.value.sceneRoadnetSourceOptions)
  const sceneRoadnetFormatOptions = computed(() => platformConfig.value.sceneRoadnetFormatOptions)
  const sceneDataModeOptions = computed(() => platformConfig.value.sceneDataModeOptions)
  const sceneDeviceTypeOptions = computed(() => platformConfig.value.sceneDeviceTypeOptions)
  const sceneDeviceVendorOptions = computed(() => platformConfig.value.sceneDeviceVendorOptions)
  const sceneDeviceProtoOptions = computed(() => platformConfig.value.sceneDeviceProtoOptions)
  const senseTaskTypeOptions = computed(() => platformConfig.value.senseTaskTypeOptions)
  const senseDeviceCategories = computed(() => platformConfig.value.senseDeviceCategories)
  const senseTaskSceneBindingOptions = computed(() => platformConfig.value.senseTaskSceneBindingOptions)
  const senseTaskParamPresetOptions = computed(() => platformConfig.value.senseTaskParamPresetOptions)
  const senseTaskDataSourceOptions = computed(() => platformConfig.value.senseTaskDataSourceOptions)
  const controlTaskTypeOptions = computed(() => platformConfig.value.controlTaskTypeOptions)
  const algoEntries = computed(() => platformConfig.value.algoEntries)
  const signalHeads = computed(() => platformConfig.value.signalHeads)
  const phaseDurations = computed(() => platformConfig.value.phaseDurations)

  const filteredAlgoEntries = computed(() =>
    algoEntries.value.filter((entry) =>
      matchesQuery([
        entry.name,
        entry.domain === 'sense' ? '感知算法' : '控制算法',
        entry.input,
        entry.output,
        entry.metric,
      ]),
    ),
  )
  const selectedSenseDraftAlgo = computed(
    () => algoEntries.value.find((item) => item.key === senseDraft.value.algoKey) ?? null,
  )
  const senseParameterPresets = computed<SensorParameterPreset[]>(() =>
    senseParameterSchema.value?.presets?.length
      ? senseParameterSchema.value.presets
      : senseTaskParamPresetOptions.value.map((item) => ({
          key: item.value,
          label: item.label,
          defaults: {},
          description: '',
        })),
  )
  const selectedSenseParameterPreset = computed(
    () =>
      senseParameterPresets.value.find((item) => item.label === senseDraft.value.paramPreset) ??
      senseParameterPresets.value[0] ??
      null,
  )

  const activeScene = computed(
    () =>
      filteredScenes.value.find((scene) => scene.id === activeSceneId.value) ??
      filteredScenes.value[0] ??
      scenes.value[0] ??
      null,
  )

  const activeRoadnet = computed(() => {
    const id = activeScene.value?.roadnetId
    return id ? roadnetAssets.value[id] ?? null : null
  })

  const activeSenseProfile = computed(() => resolveSenseScenarioProfile(activeScene.value))

  const activeSenseHotspots = computed(() => {
    const scene = activeScene.value
    if (!scene) return senseHotspots

    if (activeSenseProfile.value) {
      return activeSenseProfile.value.hotspots
    }

    const asset = roadnetAssets.value[scene.roadnetId]
    if (!asset?.focusPoints?.length) {
      return senseHotspots.filter((item) => item.sceneKey === 'fallback')
    }

    return buildRoadnetHotspots(scene.roadnetId, asset.focusPoints)
  })

  const activeSenseHotspot = computed(
    () => activeSenseHotspots.value.find((item) => item.id === activeSenseHotspotId.value) ?? null,
  )
  const activeSenseTask = computed(
    () => filteredSenseTasks.value.find((task) => task.id === activeSenseTaskId.value) ?? null,
  )
  const activeSceneRuntimeContext = computed(() => {
    const backendRuntime = activeScene.value ? sensorSceneRuntimes.value[activeScene.value.id] : null
    const base = {
      scene: activeScene.value,
      roadnet: activeRoadnet.value,
      focusPoints: activeSenseHotspots.value,
      senseTasks: senseTasks.value,
      activeFocusPointId: activeSenseHotspotId.value,
    }
    if (backendRuntime) {
      return buildBackendSensorSceneRuntimeContext(base, backendRuntime)
    }
    if (workspaceMode.value === 'remote') {
      return buildPendingBackendSensorSceneRuntimeContext(base)
    }
    return buildLocalSceneRuntimeContext(base)
  })
  const activeSceneContext = computed(() => {
    const sceneId = activeScene.value?.id
    return sceneId ? sceneContexts.value[sceneId] ?? null : null
  })
  const activeSpatialBindingCandidates = computed(() => {
    const sceneId = activeScene.value?.id
    return sceneId ? spatialBindingCandidates.value[sceneId] ?? null : null
  })
  const activeAdapterReadiness = computed<AdapterReadiness | null>(() => activeSceneContext.value?.readiness ?? null)
  const activeSenseTaskBinding = computed(() => {
    const task = activeSenseTask.value
    const scene = task ? getTaskScene(task) : activeScene.value
    if (!task) return null
    const runtimeBinding = scene ? sensorSceneRuntimes.value[scene.id]?.tasks.find((item) => item.taskId === task.id) : null
    if (runtimeBinding) {
      return {
        ...runtimeBinding,
        task,
        scene,
      }
    }
    if (workspaceMode.value === 'remote') {
      return null
    }
    return resolveLocalSenseTaskRuntime(
      task,
      scene,
      normalizeLocalRuntimeDevices(scene?.devices ?? []),
      activeSenseHotspotId.value,
    )
  })
  const activePerceptionSnapshot = computed(() => {
    const taskId = activeSenseTaskId.value
    return taskId ? perceptionSnapshots.value[taskId] ?? null : null
  })
  const activePerceptionFrame = computed(() => {
    const taskId = activeSenseTaskId.value
    if (!taskId) return null
    return perceptionFrames.value[taskId] ?? activePerceptionSnapshot.value?.latestFrame ?? null
  })
  const activePerceptionError = computed(() => {
    const taskId = activeSenseTaskId.value
    return taskId ? perceptionErrors.value[taskId] ?? activePerceptionSnapshot.value?.error ?? '' : ''
  })
  const activeSensorResultView = computed(() => {
    const taskId = activeSenseTaskId.value
    const task = activeSenseTask.value
    const view = taskId ? sensorResultViews.value[taskId] ?? null : null
    if (!task || !view) return null
    if (typeof view.sceneId === 'number' && view.sceneId !== task.sceneId) return null
    return view
  })

  const activeAlgoEntry = computed(
    () =>
      filteredAlgoEntries.value.find(
        (entry) => entry.domain === activeAlgo.value.domain && entry.key === activeAlgo.value.key,
      ) ??
      filteredAlgoEntries.value[0] ??
      null,
  )

  const currentPhaseDuration = computed(() => phaseDuration.value || phaseDurations.value[currentPhase.value - 1] || 30)
  const availableRoadnetAccept = computed(
    () => sceneDraftValidation.value?.roadnetAccept || roadnetFileAcceptMap[sceneDraft.value.roadnetFormat],
  )
  const selectedBuiltinRoadnet = computed(
    () => sceneRoadnetOptions.value.find((item) => item.key === sceneDraft.value.builtinRoadnetId) ?? null,
  )
  const canAddDevice = computed(() => deviceDraft.value.name.trim().length > 0)
  const canSaveScene = computed(() => {
    if (workspaceMode.value === 'remote') {
      return !!sceneDraftValidation.value?.canSave && !sceneDraftValidationError.value
    }
    if (sceneDraft.value.roadnetSourceType === 'builtin') {
      return !!sceneDraft.value.builtinRoadnetId
    }
    if (sceneDraft.value.roadnetFormat === 'sumo') {
      if (sceneDraft.value.sumoImportMode === 'package-path') {
        return !!sceneDraft.value.sumoPackagePath.trim()
      }
      if (sceneDraft.value.sumoImportMode === 'package-zip') {
        return !!sceneDraft.value.sumoPackageFile
      }
    }
    return !!sceneDraft.value.roadnetFile
  })

  function setActiveTab(tab: TabKey) {
    activeTab.value = tab
    if (tab === 'sense') {
      resumeRunningSenseTasks()
    } else {
      stopInactiveSensePolling(null)
    }
    const scene = activeScene.value
    if (scene) {
      scheduleTimer('activeScene', () => refreshActiveTabSceneState(scene), 0)
    }
    if (workspaceMode.value === 'remote' && tab === 'algo') {
      scheduleTimer('computer', () => {
        void refreshComputerView()
      }, 0)
    }
  }

  function setQuery(value: string) {
    query.value = value
  }

  function toggleSide(page: TabKey, side: SideKey) {
    collapsed.value[page][side] = !collapsed.value[page][side]
  }

  function setSideCollapsed(page: TabKey, side: SideKey, value: boolean) {
    collapsed.value[page][side] = value
  }

  function setActiveScene(id: number) {
    if (activeSceneId.value === id) return
    activeSceneId.value = id
    activeSenseHotspotId.value = null
    stopInactiveSensePolling(null)
    activeSenseTaskId.value = senseTasks.value.find((task) => task.sceneId === id)?.id ?? null
    activeControlTaskId.value = controlTasks.value.find((task) => task.sceneId === id)?.id ?? null
    activeControlFeatureKey.value = 'chain'
    sensorPageView.value = createEmptySensorPageView()
    controlPageView.value = createEmptyControlPageView()
  }

  function setActiveSenseHotspot(id: string | null) {
    activeSenseHotspotId.value = id
  }

  function setActiveSenseTask(id: number | null) {
    activeSenseTaskId.value = id
    stopInactiveSensePolling(id)
    if (typeof id !== 'number') return
    const task = senseTasks.value.find((item) => item.id === id)
    if (task && !['running', 'done'].includes(task.status)) {
      clearPerceptionTaskState(id)
    } else if (task?.status === 'running') {
      startSensePolling(id)
    }
  }

  function setActiveAlgo(domain: AlgoDomain, key: string) {
    activeAlgo.value = { domain, key }
  }

  function resetSceneDraft() {
    sceneDraft.value = createInitialSceneDraft(platformConfig.value)
    tempDevices.value = []
    deviceDraft.value = createInitialDeviceDraft(platformConfig.value)
    adapterSceneDraftView.value = null
    sceneDraftValidation.value = null
    sceneDraftValidationError.value = ''
    modalError.value = ''
  }

  function buildAdapterSceneDraftCheckInput() {
    return {
      name: sceneDraft.value.name,
      roadnetSourceType: sceneDraft.value.roadnetSourceType,
      builtinRoadnetId: sceneDraft.value.builtinRoadnetId,
      roadnetFormat: sceneDraft.value.roadnetFormat,
      roadnetFileName: sceneDraft.value.roadnetFileName,
      roadnetFileSelected: !!sceneDraft.value.roadnetFile,
      sumoImportMode: sceneDraft.value.sumoImportMode,
      sumoPackagePath: sceneDraft.value.sumoPackagePath,
      sumoPackageFileName: sceneDraft.value.sumoPackageFileName,
      sumoPackageFileSelected: !!sceneDraft.value.sumoPackageFile,
      coordinateMode: sceneDraft.value.coordinateMode,
      sourceCrs: sceneDraft.value.sourceCrs,
      environmentType: sceneDraft.value.environmentType,
      obuDeviceName: sceneDraft.value.obuDeviceName,
      obuVehicleId: sceneDraft.value.obuVehicleId,
      obuEndpoint: sceneDraft.value.obuEndpoint,
      dataMode: sceneDraft.value.dataMode,
      perceptionSumoEnabled: sceneDraft.value.perceptionSumoEnabled,
      perceptionModuleRoot: sceneDraft.value.perceptionModuleRoot,
      perceptionSumocfgPath: sceneDraft.value.perceptionSumocfgPath,
      perceptionModelConfigPath: sceneDraft.value.perceptionModelConfigPath,
      perceptionDispatchPlanPath: sceneDraft.value.perceptionDispatchPlanPath,
      perceptionObuDevicesPath: sceneDraft.value.perceptionObuDevicesPath,
      perceptionOutputDir: sceneDraft.value.perceptionOutputDir,
      perceptionUseGui: sceneDraft.value.perceptionUseGui,
      devices: tempDevices.value.map(sanitizeDeviceDraft),
      deviceDraft: sanitizeDeviceDraft(deviceDraft.value as SceneDevice),
    }
  }

  async function refreshSceneDraftValidation() {
    if (workspaceMode.value !== 'remote') return null
    try {
      const view = await fetchAdapterSceneDraftView(buildAdapterSceneDraftCheckInput())
      adapterSceneDraftView.value = view
      sceneDraftValidation.value = view.validation
      sceneDraftValidationError.value = ''
      return view.validation
    } catch (error) {
      adapterSceneDraftView.value = null
      sceneDraftValidation.value = null
      sceneDraftValidationError.value = error instanceof Error ? error.message : '场景草稿校验失败。'
      return null
    }
  }

  async function applyRemoteSceneDraft() {
    if (workspaceMode.value !== 'remote') return
    try {
      const draft = await fetchAdapterSceneDraft()
      sceneDraft.value = {
        ...sceneDraft.value,
        name: sceneDraft.value.name || draft.name,
        roadnetSourceType: draft.roadnetSourceType,
        builtinRoadnetId: draft.builtinRoadnetId,
        roadnetFormat: draft.roadnetFormat,
        dataMode: draft.dataMode,
        roadnetFileName: sceneDraft.value.roadnetFileName || draft.roadnetFileName,
        sumoImportMode: draft.sumoImportMode,
        sumoPackagePath: sceneDraft.value.sumoPackagePath || draft.sumoPackagePath,
        sumoPackageFileName: sceneDraft.value.sumoPackageFileName || draft.sumoPackageFileName,
        coordinateMode: draft.coordinateMode,
        sourceCrs: sceneDraft.value.sourceCrs || draft.sourceCrs,
        environmentType: sceneDraft.value.environmentType || draft.environmentType,
      }
      const view = await fetchAdapterSceneDraftView(buildAdapterSceneDraftCheckInput())
      adapterSceneDraftView.value = view
      sceneDraftValidation.value = view.validation
      sceneDraftValidationError.value = ''
    } catch (error) {
      adapterSceneDraftView.value = null
      sceneDraftValidation.value = null
      sceneDraftValidationError.value = error instanceof Error ? error.message : '场景草稿读取失败。'
      modalError.value = sceneDraftValidationError.value
    }
  }

  function resetTaskDraft(kind: 'sense' | 'control') {
    const target = kind === 'sense' ? senseDraft : controlDraft
    target.value = createInitialTaskDraft(platformConfig.value, activeScene.value?.id ?? null)
    if (kind === 'sense') {
      target.value = {
        ...target.value,
        dataSource: getSceneDefaultDataSource(activeScene.value) || target.value.dataSource,
      }
      senseDraftRuntime.value = null
      senseDraftBinding.value = null
      senseDraftView.value = null
      senseDraftRuntimeError.value = ''
    } else {
      controlDraftBinding.value = null
      controlDraftView.value = null
      controlDraftParameterFields.value = []
      controlDraftRuntimeError.value = ''
    }
    modalError.value = ''
  }

  async function applyRemoteSenseTaskDraft(
    sceneId: number | null = activeScene.value?.id ?? null,
    mode: 'full' | 'scene-options' = 'full',
  ) {
    if (workspaceMode.value !== 'remote') return
    try {
      const draft = await fetchSensorTaskDraft({ sceneId })
      const { taskTypeOptions, algorithmOptions, dataSourceOptions, ...taskDraft } = draft
      senseDraft.value =
        mode === 'scene-options'
          ? {
              ...senseDraft.value,
              sceneBinding:
                senseDraft.value.sceneBinding === 'select' || taskDraft.sceneId !== activeScene.value?.id
                  ? 'select'
                  : taskDraft.sceneBinding,
              sceneId: taskDraft.sceneId,
              algoKey: taskDraft.algoKey || senseDraft.value.algoKey,
              paramPreset: taskDraft.paramPreset || senseDraft.value.paramPreset,
              parameterValues: taskDraft.parameterValues || senseDraft.value.parameterValues,
              dataSource: taskDraft.dataSource,
            }
          : {
              ...senseDraft.value,
              ...taskDraft,
            }
      senseDraftDataSourceOptions.value = dataSourceOptions
      senseDraftAlgorithmOptions.value = algorithmOptions
      senseDraftTaskTypeOptions.value = taskTypeOptions
      modalError.value = ''
      void refreshSenseParameterSchema()
      if (typeof taskDraft.sceneId === 'number') {
        scheduleSenseDraftViewRefresh(taskDraft.sceneId, 0)
      }
    } catch (error) {
      senseDraftDataSourceOptions.value = []
      senseDraftAlgorithmOptions.value = []
      senseDraftTaskTypeOptions.value = []
      modalError.value = error instanceof Error ? error.message : '感知任务草稿读取失败。'
    }
  }

  async function applyRemoteControlTaskDraft() {
    if (workspaceMode.value !== 'remote') return
    try {
      const draft = await fetchControlTaskDraft({ sceneId: activeScene.value?.id ?? null })
      const { taskTypeOptions, algorithmOptions, targetOptions, parameterPresets, parameterFields, ...taskDraft } = draft
      controlDraft.value = {
        ...controlDraft.value,
        ...taskDraft,
      }
      controlDraftTargetOptions.value = targetOptions
      controlDraftParameterPresets.value = parameterPresets
      controlDraftParameterFields.value = parameterFields ?? []
      controlDraftAlgorithmOptions.value = algorithmOptions
      controlDraftTaskTypeOptions.value = taskTypeOptions
      modalError.value = ''
      if (typeof taskDraft.sceneId === 'number') {
        scheduleControlDraftViewRefresh(taskDraft.sceneId, 0)
      }
    } catch (error) {
      controlDraftTargetOptions.value = []
      controlDraftParameterPresets.value = []
      controlDraftParameterFields.value = []
      controlDraftAlgorithmOptions.value = []
      controlDraftTaskTypeOptions.value = []
      controlDraftBinding.value = null
      modalError.value = error instanceof Error ? error.message : '控制任务草稿读取失败。'
    }
  }

  function openModal(kind: ModalKind) {
    activeModal.value = kind
    if (kind === 'scene') {
      resetSceneDraft()
      void applyRemoteSceneDraft()
    } else if (kind === 'sense') {
      resetTaskDraft('sense')
      void applyRemoteSenseTaskDraft()
    } else {
      resetTaskDraft('control')
      if (workspaceMode.value === 'remote') {
        void refreshControlTasks()
      }
      void applyRemoteControlTaskDraft()
    }
  }

  function closeModal() {
    clearDraftViewRefreshTimers()
    activeModal.value = null
    modalError.value = ''
  }

  function clearNotice() {
    if (noticeTimer !== null) {
      window.clearTimeout(noticeTimer)
      noticeTimer = null
    }
    uiNotice.value = null
  }

  function showNotice(message: string, tone: NoticeTone = 'success') {
    if (!message.trim()) return
    if (noticeTimer !== null) {
      window.clearTimeout(noticeTimer)
    }
    uiNotice.value = {
      id: Date.now(),
      tone,
      message,
    }
    noticeTimer = window.setTimeout(() => {
      uiNotice.value = null
      noticeTimer = null
    }, 2200)
  }

  function scheduleTimer(slot: 'activeScene' | 'sensorPage' | 'adapterPage' | 'controlPage' | 'computer', action: () => void, delay = viewRefreshDebounceMs) {
    const current =
      slot === 'activeScene'
        ? activeSceneRefreshTimer
        : slot === 'sensorPage'
          ? sensorPageRefreshTimer
          : slot === 'adapterPage'
            ? adapterPageRefreshTimer
            : slot === 'controlPage'
              ? controlPageRefreshTimer
              : computerRefreshTimer
    if (current !== null) window.clearTimeout(current)
    const next = window.setTimeout(() => {
      if (slot === 'activeScene') activeSceneRefreshTimer = null
      else if (slot === 'sensorPage') sensorPageRefreshTimer = null
      else if (slot === 'adapterPage') adapterPageRefreshTimer = null
      else if (slot === 'controlPage') controlPageRefreshTimer = null
      else computerRefreshTimer = null
      action()
    }, delay)
    if (slot === 'activeScene') activeSceneRefreshTimer = next
    else if (slot === 'sensorPage') sensorPageRefreshTimer = next
    else if (slot === 'adapterPage') adapterPageRefreshTimer = next
    else if (slot === 'controlPage') controlPageRefreshTimer = next
    else computerRefreshTimer = next
  }

  function refreshActiveTabSceneState(scene: SceneRecord) {
    void ensureRoadnetLoaded(scene.roadnetId)
    if (workspaceMode.value !== 'remote') return
    if (activeTab.value === 'scene') {
      void refreshSceneContext(scene.id)
      void refreshAdapterScenePageView()
      void refreshSpatialBindingCandidates(scene.id)
      return
    }
    if (activeTab.value === 'sense') {
      void refreshSensorSceneRuntime(scene.id)
      void refreshSensorPageView()
      return
    }
    if (activeTab.value === 'control') {
      void refreshControlSceneRuntime(scene.id)
      void refreshControlPageView()
    }
  }

  function updateSceneDraft<K extends keyof SceneDraft>(key: K, value: SceneDraft[K]) {
    sceneDraft.value = {
      ...sceneDraft.value,
      [key]: value,
    }

    if (key === 'roadnetSourceType') {
      modalError.value = ''
      if (value === 'builtin') {
        const builtin = selectedBuiltinRoadnet.value ?? sceneRoadnetOptions.value[0]
        sceneDraft.value = {
          ...sceneDraft.value,
          roadnetFormat: builtin?.format ?? sceneDraft.value.roadnetFormat,
          roadnetFile: null,
          roadnetFileName: '',
          sumoManifest: null,
          sumoSummary: null,
        }
      }
    }

    if (key === 'builtinRoadnetId') {
      const builtin = sceneRoadnetOptions.value.find((item) => item.key === value)
      if (builtin) {
        sceneDraft.value = {
          ...sceneDraft.value,
          roadnetFormat: builtin.format,
        }
      }
    }

    if (key === 'roadnetFormat') {
      sceneDraft.value = {
        ...sceneDraft.value,
        roadnetFile: null,
        roadnetFileName: '',
        sumoManifest: null,
        sumoSummary: null,
      }
      if (value === 'sumo') {
        sceneDraft.value = {
          ...sceneDraft.value,
          dataMode: 'offline',
        }
      }
    }
    void refreshSceneDraftValidation()
  }

  function setSceneDraftRoadnetFile(file: File | null) {
    sceneDraft.value = {
      ...sceneDraft.value,
      roadnetFile: file,
      roadnetFileName: file?.name ?? '',
    }
    modalError.value = ''
    void refreshSceneDraftValidation()
  }

  function clearSceneDraftRoadnetFile() {
    setSceneDraftRoadnetFile(null)
  }

  function setSceneDraftSumoPackageFile(file: File | null) {
    sceneDraft.value = {
      ...sceneDraft.value,
      sumoPackageFile: file,
      sumoPackageFileName: file?.name ?? '',
      sumoManifest: null,
      sumoSummary: null,
    }
    modalError.value = ''
    void refreshSceneDraftValidation()
  }

  function clearSceneDraftSumoPackageFile() {
    setSceneDraftSumoPackageFile(null)
  }

  function updateSceneDraftSumoImportMode(value: SceneDraft['sumoImportMode']) {
    sceneDraft.value = {
      ...sceneDraft.value,
      sumoImportMode: value,
      sumoManifest: null,
      sumoSummary: null,
    }
    modalError.value = ''
    void refreshSceneDraftValidation()
  }

  async function inspectSceneDraftSumoPackage() {
    modalError.value = ''
    if (sceneDraft.value.roadnetFormat !== 'sumo') return null

    try {
      const result =
        workspaceMode.value === 'remote'
          ? await inspectAdapterSceneDraftSumo({
              draft: {
                ...buildAdapterSceneDraftCheckInput(),
                dataMode: sceneDraft.value.dataMode,
                devices: tempDevices.value.map(sanitizeDeviceDraft),
              },
              sumoPackageZip: sceneDraft.value.sumoPackageFile,
            })
          : { manifest: await inspectSumoPackage({ packagePath: sceneDraft.value.sumoPackagePath, packageZip: sceneDraft.value.sumoPackageFile ?? undefined }) }
      const manifest = result.manifest
      sceneDraft.value = {
        ...sceneDraft.value,
        sumoManifest: manifest,
        sumoSummary: 'summary' in result ? result.summary : null,
        name: sceneDraft.value.name || manifest.name,
      }
      showNotice('场景文件已解析')
      return manifest
    } catch (error) {
      modalError.value = error instanceof Error ? error.message : 'SUMO 包解析失败。'
      showNotice(modalError.value, 'error')
      return null
    }
  }

  function updateDeviceDraft<K extends keyof DeviceDraft>(key: K, value: DeviceDraft[K]) {
    deviceDraft.value = {
      ...deviceDraft.value,
      [key]: value,
    }
  }

  function updateTaskDraft(kind: 'sense' | 'control', value: TaskDraft) {
    if (kind === 'sense') {
      senseDraft.value = value
      return
    }
    controlDraft.value = value
  }

  async function normalizeDeviceDraft(device: SceneDevice | Partial<SceneDevice>) {
    if (workspaceMode.value === 'local') {
      return sanitizeDeviceDraft(device as SceneDevice) as SceneDevice
    }
    try {
      return await normalizeAdapterDeviceDraft(sanitizeDeviceDraft(device as SceneDevice))
    } catch (error) {
      modalError.value = error instanceof Error ? error.message : '设备草稿规范化失败。'
      showNotice(modalError.value, 'error')
      return null
    }
  }

  async function addTempDevice() {
    const name = deviceDraft.value.name.trim()
    if (!name) return false
    const dataConfig = deviceDraft.value.dataConfig.trim()
    const endpoint = deviceDraft.value.endpoint.trim()
    const normalized = await normalizeDeviceDraft({
      type: deviceDraft.value.type,
      name,
      vendor: deviceDraft.value.vendor,
      proto: deviceDraft.value.proto,
      endpoint,
      dataConfig,
      status: /离线|回放|replay/i.test(dataConfig) ? '已加载' : endpoint ? '待检查' : '待连接',
    })
    if (!normalized) return false

    tempDevices.value = [
      ...tempDevices.value,
      normalized,
    ]

    deviceDraft.value = {
      ...deviceDraft.value,
      name: '',
      endpoint: '',
      dataConfig: '',
    }

    return true
  }

  function applyWorkspaceSnapshot(workspace: MonitorWorkspaceSnapshot | null) {
    if (!workspace) return

    const nextScenes = workspace.scenes ?? []
    scenes.value = nextScenes
    senseTasks.value = workspace.senseTasks ?? []
    controlTasks.value = workspace.controlTasks ?? []
    const senseTaskIds = new Set(senseTasks.value.map((task) => task.id))
    const controlTaskIds = new Set(controlTasks.value.map((task) => task.id))
    perceptionSnapshots.value = Object.fromEntries(
      Object.entries(perceptionSnapshots.value).filter(([taskId]) => senseTaskIds.has(Number(taskId))),
    )
    perceptionFrames.value = Object.fromEntries(
      Object.entries(perceptionFrames.value).filter(([taskId]) => senseTaskIds.has(Number(taskId))),
    )
    perceptionErrors.value = Object.fromEntries(
      Object.entries(perceptionErrors.value).filter(([taskId]) => senseTaskIds.has(Number(taskId))),
    )
    sensorResultViews.value = Object.fromEntries(
      Object.entries(sensorResultViews.value).filter(([taskId]) => senseTaskIds.has(Number(taskId))),
    )
    controlTaskViews.value = Object.fromEntries(
      Object.entries(controlTaskViews.value).filter(([key]) => controlTaskIds.has(Number(key.split(":")[0]))),
    )
    roadnetAssets.value = Object.fromEntries(
      Object.entries(workspace.roadnetAssets ?? {}).filter(([roadnetId]) => !isBuiltinRoadnet(roadnetId)),
    )
    roadnetLoading.value = {}

    if (activeSceneId.value && scenes.value.some((scene) => scene.id === activeSceneId.value)) {
      if (activeSenseTaskId.value && !senseTasks.value.some((task) => task.id === activeSenseTaskId.value)) {
        activeSenseTaskId.value = senseTasks.value[0]?.id ?? null
      }
      if (activeControlTaskId.value && !controlTasks.value.some((task) => task.id === activeControlTaskId.value)) {
        activeControlTaskId.value = controlTasks.value[0]?.id ?? null
      }
      return
    }

    activeSceneId.value = scenes.value[0]?.id ?? null
    activeSenseHotspotId.value = null
    activeSenseTaskId.value = senseTasks.value[0]?.id ?? null
    activeControlTaskId.value = controlTasks.value[0]?.id ?? null
  }

  function buildWorkspaceSnapshot(): MonitorWorkspaceSnapshot {
    return {
      version: 1,
      scenes: scenes.value,
      senseTasks: senseTasks.value,
      controlTasks: controlTasks.value,
      roadnetAssets: roadnetAssets.value,
    }
  }

  function buildLocalSceneDataSources(sceneId: number): SceneDataSource[] {
    void sceneId
    return []
  }

  function buildSceneDataSourceDraft() {
    return {}
  }

  function buildPerceptionSumoSemanticObject() {
    const environmentType = sceneDraft.value.environmentType || 'simulation'
    const semantic: Record<string, unknown> = {
      environment: {
        type: environmentType,
        label: environmentType === 'simulation' ? '仿真环境' : '真实环境',
      },
    }
    if (environmentType !== 'simulation') return semantic
    semantic.perceptionSumo = {
      enabled: true,
      moduleRoot: sceneDraft.value.perceptionModuleRoot.trim(),
      sumocfgPath: sceneDraft.value.perceptionSumocfgPath.trim(),
      modelConfigPath: sceneDraft.value.perceptionModelConfigPath.trim(),
      dispatchPlanPath: sceneDraft.value.perceptionDispatchPlanPath.trim(),
      obuDevicesPath: sceneDraft.value.perceptionObuDevicesPath.trim(),
      outputDir: sceneDraft.value.perceptionOutputDir.trim(),
      useGui: sceneDraft.value.perceptionUseGui,
      runner: 'run_full_prediction_module.py',
    }
    return semantic
  }

  function createEmptyWorkspaceSnapshot(): MonitorWorkspaceSnapshot {
    return {
      version: 1,
      scenes: [],
      senseTasks: [],
      controlTasks: [],
      roadnetAssets: {},
    }
  }

  function useLocalWorkspaceFallback() {
    const localSnapshot = readLocalWorkspaceSnapshot() ?? createEmptyWorkspaceSnapshot()
    applyWorkspaceSnapshot(localSnapshot)
    workspaceMode.value = 'local'
    workspaceError.value = ''
    if (readLocalWorkspaceSnapshot()) {
      persistLocalWorkspaceSnapshot(localSnapshot)
    }
  }

  async function loadPlatformConfig() {
    try {
      platformConfig.value = {
        ...defaultPlatformConfig,
        ...(await fetchPlatformConfig()),
      }
    } catch (error) {
      console.warn('platform_config_fallback', error)
    }
  }

  async function initWorkspace() {
    workspaceError.value = ''
    await loadPlatformConfig()

    try {
      const remote = await fetchMonitorWorkspace()
      if (remote) {
        applyWorkspaceSnapshot(remote)
      } else {
        applyWorkspaceSnapshot(createEmptyWorkspaceSnapshot())
      }
      workspaceMode.value = 'remote'
      workspaceReady.value = true
      resumeRunningSenseTasks()
    } catch {
      useLocalWorkspaceFallback()
      workspaceReady.value = true
    }
  }

  function removeTempDevice(index: number) {
    tempDevices.value = tempDevices.value.filter((_, itemIndex) => itemIndex !== index)
  }

  async function checkTempDevice(index: number) {
    const device = tempDevices.value[index]
    if (!device) return null
    const endpoint = (device.endpoint ?? '').trim()
    if (!endpoint) {
      const check = { ok: false, status: '待连接', message: '请先填写设备地址' }
      tempDevices.value = tempDevices.value.map((item, itemIndex) =>
        itemIndex === index ? { ...item, status: check.status } : item,
      )
      return { device: { ...device, status: check.status }, check }
    }

    tempDevices.value = tempDevices.value.map((item, itemIndex) =>
      itemIndex === index ? { ...item, status: '检查中' } : item,
    )
    try {
      const result = await checkAdapterDeviceDraft(sanitizeDeviceDraft(device))
      tempDevices.value = tempDevices.value.map((item, itemIndex) =>
        itemIndex === index ? { ...item, ...result.device } : item,
      )
      return result
    } catch (error) {
      tempDevices.value = tempDevices.value.map((item, itemIndex) =>
        itemIndex === index ? { ...item, status: '异常' } : item,
      )
      modalError.value = error instanceof Error ? error.message : '设备检查失败。'
      showNotice(modalError.value, 'error')
      return null
    }
  }

  async function addScene() {
    modalError.value = ''
    workspaceSaving.value = true

    try {
      const nextId = scenes.value.reduce((maxId, scene) => Math.max(maxId, scene.id), 0) + 1
      const name = sceneDraft.value.name.trim() || `场景 ${nextId}`

      if (workspaceMode.value === 'remote') {
        const result = await createAdapterSceneFromDraft({
          draft: {
            ...buildAdapterSceneDraftCheckInput(),
            name,
            dataMode: sceneDraft.value.dataMode,
            devices: tempDevices.value.map(sanitizeDeviceDraft),
          },
          roadnetFile: sceneDraft.value.roadnetFile,
          sumoPackageZip: sceneDraft.value.sumoPackageFile,
        })
        applyWorkspaceSnapshot(result.workspace)
        setActiveScene(result.scene.id)
        closeModal()
        if (result.scene.roadnetId && isBuiltinRoadnet(result.scene.roadnetId)) {
          await ensureRoadnetLoaded(result.scene.roadnetId)
        }
        showNotice('场景已接入')
        return true
      }

      if (sceneDraft.value.roadnetSourceType === 'builtin') {
        const builtin = sceneRoadnetOptions.value.find((item) => item.key === sceneDraft.value.builtinRoadnetId)
        if (!builtin) {
          throw new Error('请选择要接入的已有路网。')
        }

        const newScene: SceneRecord = {
          id: nextId,
          name,
          roadnetId: builtin.key,
          roadnetFormat: builtin.format,
          roadnetFmt: builtin.formatLabel,
          roadnetSourceType: 'builtin',
          roadnetFileName: null,
          dataMode: sceneDraft.value.dataMode,
          devices: [...tempDevices.value],
          dataSources: buildLocalSceneDataSources(nextId),
          spatialBindings: [],
          semanticObjects: buildPerceptionSumoSemanticObject(),
        }

        scenes.value = [...scenes.value, newScene]
        persistLocalWorkspaceSnapshot(buildWorkspaceSnapshot())
        setActiveScene(newScene.id)
        closeModal()
        await ensureRoadnetLoaded(newScene.roadnetId)
        showNotice('场景已接入')
        return true
      }

      if (sceneDraft.value.roadnetFormat === 'sumo' && sceneDraft.value.sumoImportMode !== 'net-file') {
        const response = await importSumoPackage({
          scene: {
            name,
            dataMode: '离线场景数据',
            devices: tempDevices.value.map(sanitizeDeviceDraft),
            dataSourceDraft: buildSceneDataSourceDraft(),
            semanticObjects: buildPerceptionSumoSemanticObject(),
          },
          packagePath:
            sceneDraft.value.sumoImportMode === 'package-path' ? sceneDraft.value.sumoPackagePath.trim() : undefined,
          packageZip: sceneDraft.value.sumoImportMode === 'package-zip' ? sceneDraft.value.sumoPackageFile ?? undefined : undefined,
        })
        applyWorkspaceSnapshot(response.workspace)
        setActiveScene(response.scene.id)
        closeModal()
        showNotice('场景已接入')
        return true
      }

      if (!sceneDraft.value.roadnetFile) {
        throw new Error('请先选择要导入的路网文件。')
      }

      const roadnetId = createImportedRoadnetId(name, nextId)

      const newScene: SceneRecord = {
        id: nextId,
        name,
        roadnetId,
        roadnetFormat: sceneDraft.value.roadnetFormat,
        roadnetFmt: getRoadnetFormatLabel(sceneDraft.value.roadnetFormat),
        roadnetSourceType: 'imported',
        roadnetFileName: sceneDraft.value.roadnetFile.name,
        dataMode: sceneDraft.value.dataMode,
        devices: [...tempDevices.value],
        dataSources: buildLocalSceneDataSources(nextId),
        spatialBindings: [],
        semanticObjects: buildPerceptionSumoSemanticObject(),
      }

      let asset: RoadnetSceneAsset
      try {
        asset = await convertRoadnetAsset({
          file: sceneDraft.value.roadnetFile,
          roadnetId,
          name,
          format: sceneDraft.value.roadnetFormat,
          coordinateMode: sceneDraft.value.coordinateMode,
          sourceCrs: sceneDraft.value.sourceCrs,
        })
      } catch {
        asset = await importLocalRoadnetSceneFromFile(sceneDraft.value.roadnetFile, {
          key: roadnetId,
          name,
          format: sceneDraft.value.roadnetFormat,
        })
      }
      scenes.value = [...scenes.value, newScene]
      roadnetAssets.value = {
        ...roadnetAssets.value,
        [roadnetId]: asset,
      }
      persistLocalWorkspaceSnapshot(buildWorkspaceSnapshot())
      setActiveScene(newScene.id)
      closeModal()
      showNotice('场景已接入')
      return true
    } catch (error) {
      modalError.value = error instanceof Error ? error.message : '新增场景失败，请检查路网文件。'
      showNotice(modalError.value, 'error')
      return false
    } finally {
      workspaceSaving.value = false
    }
  }

  function getAlgoLabel(domain: AlgoDomain, key: string) {
    return algoEntries.value.find((entry) => entry.domain === domain && entry.key === key)?.name ?? '未选择'
  }

  function createSenseBinding(scene: SceneRecord | null, draft: TaskDraft) {
    return {
      sceneId: scene?.id ?? null,
      focusPointId: scene?.id === activeScene.value?.id ? activeSenseHotspotId.value : null,
      deviceIds: draft.deviceIds,
      dataSource: draft.dataSource,
      parameterPreset: draft.paramPreset,
      parameterValues: draft.parameterValues,
    }
  }

  function createControlBinding(scene: SceneRecord | null, draft: TaskDraft) {
    return {
      sceneId: scene?.id ?? null,
      controlTargetId: draft.controlTargetId,
      controlTargetType: draft.controlTargetType,
      signalDeviceId: draft.controlTargetType === 'device' ? draft.controlTargetId : '',
      spatialBindingId: draft.controlTargetType === 'spatialBinding' ? draft.controlTargetId : '',
      parameterPreset: draft.paramPreset,
      parameterValues: draft.parameterValues,
    }
  }

  function getControlTargetSummary(scene: SceneRecord | null, draft: TaskDraft) {
    if (!draft.controlTargetId) return '控制对象自动匹配'
    const context = scene ? sceneContexts.value[scene.id] : null
    const binding = (context?.spatialBindings ?? scene?.spatialBindings ?? []).find(
      (item) => item.id === draft.controlTargetId || item.targetId === draft.controlTargetId,
    )
    if (binding) return binding.label || binding.targetId
    const device = scene?.devices.find(
      (item, index) =>
        item.id === draft.controlTargetId ||
        item.endpoint === draft.controlTargetId ||
        item.name === draft.controlTargetId ||
        `${index + 1}` === draft.controlTargetId,
    )
    return device?.name || draft.controlTargetId
  }

  function getSceneDefaultDataSource(scene: SceneRecord | null) {
    if (!scene) return ''
    const sources = sceneContexts.value[scene.id]?.dataSources ?? scene.dataSources ?? []
    const visible = sources.find((source) => !source.config?.hidden)
    return visible?.name || visible?.id || ''
  }

  function createRemoteTaskDraft(kind: 'sense' | 'control', scene: SceneRecord | null, draft: TaskDraft) {
    const base = {
      typeName: draft.typeName,
      algoKey: draft.algoKey,
      sceneId: scene?.id ?? null,
      paramPreset: draft.paramPreset,
      parameterValues: draft.parameterValues,
      dataSource: draft.dataSource,
    }
    if (kind === 'sense') {
      return {
        ...base,
        focusPointId: scene?.id === activeScene.value?.id ? activeSenseHotspotId.value : null,
        deviceIds: draft.deviceIds,
      }
    }
    return {
      ...base,
      controlTargetId: draft.controlTargetId,
      controlTargetType: draft.controlTargetType,
    }
  }

  function addTask(kind: 'sense' | 'control') {
    return addTaskAsync(kind)
  }

  function summarizeSenseDraftDevices(scene: SceneRecord | null, draft: TaskDraft) {
    if (!scene || !draft.deviceIds.length) return '设备自动匹配'
    const selectedIds = new Set(draft.deviceIds)
    const devices = normalizeLocalRuntimeDevices(scene.devices).filter(
      (device) => selectedIds.has(device.id) || selectedIds.has(device.name),
    )
    if (!devices.length) return '设备未匹配'
    return devices.map((device) => device.name).join('、')
  }

  async function addTaskAsync(kind: 'sense' | 'control') {
    const draft = kind === 'sense' ? senseDraft.value : controlDraft.value
    if (!draft.typeName) return false

    const source = kind === 'sense' ? senseTasks : controlTasks
    const nextId = source.value.reduce((maxId, task) => Math.max(maxId, task.id), 0) + 1
    const boundScene =
      draft.sceneBinding === 'select'
        ? scenes.value.find((scene) => scene.id === draft.sceneId) ?? activeScene.value
        : activeScene.value

    workspaceSaving.value = true

    try {
      if (workspaceMode.value === 'local') {
        const baseEntry: TaskRecord = {
          id: nextId,
          typeName: draft.typeName,
          algoName: draft.algoKey ? getAlgoLabel(kind === 'sense' ? 'sense' : 'control', draft.algoKey) : '未选择',
          algoKey: draft.algoKey,
          status: 'ready',
          sceneId: boundScene?.id ?? null,
          sceneName: boundScene?.name ?? '未绑定场景',
          parameterSummary: `${draft.paramPreset} · ${kind === 'sense' ? '采样 1s' : '执行等待'}`,
          dataSummary:
            kind === 'sense'
              ? `${draft.dataSource} · ${summarizeSenseDraftDevices(boundScene, draft)}`
              : `${getControlTargetSummary(boundScene, draft)} · ${boundScene?.dataMode ?? '离线数据'}`,
        }
        const entry: TaskRecord =
          kind === 'sense'
            ? {
                ...baseEntry,
                binding: createSenseBinding(boundScene, draft),
              }
            : {
                ...baseEntry,
                binding: createControlBinding(boundScene, draft),
              }
        source.value = [...source.value, entry]
        activeSenseTaskId.value = kind === 'sense' ? entry.id : activeSenseTaskId.value
        persistLocalWorkspaceSnapshot(buildWorkspaceSnapshot())
        closeModal()
        showNotice('任务已创建')
        return true
      }

      if (kind === 'control') {
        const createdTask = await createControlTask(createRemoteTaskDraft(kind, boundScene, draft))
        if (typeof createdTask.sceneId === 'number') activeSceneId.value = createdTask.sceneId
        activeControlTaskId.value = createdTask.id
        applyWorkspaceSnapshot(await fetchMonitorWorkspace())
        activeControlTaskId.value = createdTask.id
        if (typeof createdTask.sceneId === 'number') activeSceneId.value = createdTask.sceneId
        if (boundScene) {
          void refreshControlSceneRuntime(boundScene.id)
        }
        await refreshControlPageView()
      } else {
        const createdTask = await createSensorTask(createRemoteTaskDraft(kind, boundScene, draft))
        if (boundScene) {
          activeSceneId.value = boundScene.id
        }
        activeSenseTaskId.value = createdTask.id
        applyWorkspaceSnapshot(await fetchMonitorWorkspace())
        activeSenseTaskId.value = createdTask.id
        if (typeof createdTask.sceneId === 'number') {
          activeSceneId.value = createdTask.sceneId
        }
        if (boundScene) {
          await refreshSensorSceneRuntime(boundScene.id)
        }
        await refreshSensorPageView()
      }
      closeModal()
      showNotice('任务已创建')
      return true
    } catch (error) {
      modalError.value = error instanceof Error ? error.message : '新增任务失败。'
      showNotice(modalError.value, 'error')
      return false
    } finally {
      workspaceSaving.value = false
    }
  }

  async function removeScene(sceneId: number) {
    const scene = scenes.value.find((item) => item.id === sceneId)
    if (!scene) return false

    workspaceSaving.value = true

    try {
      const sceneSenseTaskIds = senseTasks.value.filter((task) => task.sceneId === sceneId).map((task) => task.id)
      const sceneControlTaskIds = controlTasks.value.filter((task) => task.sceneId === sceneId).map((task) => task.id)
      sceneSenseTaskIds.forEach((taskId) => {
        stopSensePolling(taskId)
        clearPerceptionTaskState(taskId)
      })
      sceneControlTaskIds.forEach(clearControlTaskState)

      if (workspaceMode.value === 'local') {
        scenes.value = scenes.value.filter((item) => item.id !== sceneId)
        senseTasks.value = senseTasks.value.filter((task) => task.sceneId !== sceneId)
        controlTasks.value = controlTasks.value.filter((task) => task.sceneId !== sceneId)

        if (scene.roadnetSourceType === 'imported') {
          const nextAssets = { ...roadnetAssets.value }
          delete nextAssets[scene.roadnetId]
          roadnetAssets.value = nextAssets
        }

        if (activeSceneId.value === sceneId) {
          activeSceneId.value = scenes.value[0]?.id ?? null
        }

        if (activeSenseTaskId.value && !senseTasks.value.some((task) => task.id === activeSenseTaskId.value)) {
          activeSenseTaskId.value = senseTasks.value[0]?.id ?? null
        }
        if (activeControlTaskId.value && !controlTasks.value.some((task) => task.id === activeControlTaskId.value)) {
          activeControlTaskId.value = controlTasks.value[0]?.id ?? null
        }

        activeSenseHotspotId.value = null
        persistLocalWorkspaceSnapshot(buildWorkspaceSnapshot())
        showNotice('场景已删除')
        return true
      }

      const workspace = await deleteWorkspaceScene(sceneId)
      applyWorkspaceSnapshot(workspace)
      if (activeSceneId.value === sceneId) {
        activeSceneId.value = scenes.value[0]?.id ?? null
      }
      if (activeSenseTaskId.value && !senseTasks.value.some((task) => task.id === activeSenseTaskId.value)) {
        activeSenseTaskId.value = senseTasks.value[0]?.id ?? null
      }
      if (activeControlTaskId.value && !controlTasks.value.some((task) => task.id === activeControlTaskId.value)) {
        activeControlTaskId.value = controlTasks.value[0]?.id ?? null
      }
      activeSenseHotspotId.value = null
      showNotice('场景已删除')
      return true
    } catch (error) {
      modalError.value = error instanceof Error ? error.message : '删除场景失败。'
      showNotice(modalError.value, 'error')
      return false
    } finally {
      workspaceSaving.value = false
    }
  }

  async function updateSceneDevices(sceneId: number, devices: SceneDevice[]) {
    const scene = scenes.value.find((item) => item.id === sceneId)
    if (!scene) return false

    const normalizedDevices = devices.map((device, index) => ({
      id: getSceneDeviceId(device, index),
      type: device.type,
      name: device.name.trim() || '未命名设备',
      vendor: device.vendor,
      proto: device.proto,
      endpoint: device.endpoint?.trim() ?? '',
      dataConfig: device.dataConfig?.trim() ?? '',
      status: device.status || '待连接',
      role: device.role,
      pointIds: device.pointIds,
    }))
    workspaceSaving.value = true

    try {
      if (workspaceMode.value === 'local') {
        scenes.value = scenes.value.map((item) =>
          item.id === sceneId
            ? {
                ...item,
                devices: normalizedDevices,
              }
            : item,
        )
        persistLocalWorkspaceSnapshot(buildWorkspaceSnapshot())
        return true
      }

      const workspace = await updateWorkspaceScene(sceneId, { devices: normalizedDevices })
      applyWorkspaceSnapshot(workspace)
      void refreshSceneBackendState(sceneId)
      return true
    } catch (error) {
      modalError.value = error instanceof Error ? error.message : '设备列表保存失败。'
      showNotice(modalError.value, 'error')
      return false
    } finally {
      workspaceSaving.value = false
    }
  }

  async function refreshSceneContext(sceneId: number) {
    sceneContextLoading.value = {
      ...sceneContextLoading.value,
      [sceneId]: true,
    }

    try {
      const context = await fetchSceneContext(sceneId)
      sceneContexts.value = {
        ...sceneContexts.value,
        [sceneId]: context,
      }
      const nextErrors = { ...sceneContextErrors.value }
      delete nextErrors[sceneId]
      sceneContextErrors.value = nextErrors
      return context
    } catch (error) {
      sceneContextErrors.value = {
        ...sceneContextErrors.value,
        [sceneId]: error instanceof Error ? error.message : '场景接入上下文读取失败。',
      }
      return null
    } finally {
      sceneContextLoading.value = {
        ...sceneContextLoading.value,
        [sceneId]: false,
      }
    }
  }

  async function refreshAdapterScenePageView() {
    if (workspaceMode.value !== 'remote') {
      adapterScenePageView.value = createEmptyAdapterScenePageView()
      adapterScenePageViewError.value = ''
      return adapterScenePageView.value
    }

    const requestId = ++adapterScenePageViewRequestId
    const requestedActiveSceneId = activeSceneId.value
    const requestedQuery = query.value
    try {
      const view = await fetchAdapterScenePageView({
        activeSceneId: requestedActiveSceneId,
        query: requestedQuery,
      })
      if (
        requestId !== adapterScenePageViewRequestId ||
        requestedActiveSceneId !== activeSceneId.value ||
        requestedQuery !== query.value
      ) {
        return adapterScenePageView.value
      }
      adapterScenePageView.value = view
      syncActiveSceneFromPageView(view)
      adapterScenePageViewError.value = ''
      return view
    } catch (error) {
      adapterScenePageViewError.value = error instanceof Error ? error.message : '场景页面视图读取失败。'
      return null
    }
  }

  function syncActiveSceneFromPageView(view: AdapterScenePageView | null) {
    if (!view) return
    const nextSceneId = typeof view.activeSceneId === 'number' ? view.activeSceneId : null
    if (nextSceneId === null || activeSceneId.value === nextSceneId) return
    if (!scenes.value.some((scene) => scene.id === nextSceneId)) return
    activeSceneId.value = nextSceneId
  }

  async function addSceneDevice(sceneId: number, device: SceneDevice) {
    const scene = scenes.value.find((item) => item.id === sceneId)
    if (!scene) return false
    if (workspaceMode.value === 'local') {
      return updateSceneDevices(sceneId, [...scene.devices, device])
    }

    workspaceSaving.value = true
    try {
      await addAdapterSceneDevice(sceneId, sanitizeDeviceDraft(device))
      applyWorkspaceSnapshot(await fetchMonitorWorkspace())
      await refreshSceneBackendState(sceneId)
      return true
    } catch (error) {
      modalError.value = error instanceof Error ? error.message : '设备添加失败。'
      showNotice(modalError.value, 'error')
      return false
    } finally {
      workspaceSaving.value = false
    }
  }

  async function refreshSpatialBindingCandidates(sceneId: number) {
    spatialBindingCandidateLoading.value = {
      ...spatialBindingCandidateLoading.value,
      [sceneId]: true,
    }

    try {
      const candidates = await fetchSpatialBindingCandidates(sceneId)
      spatialBindingCandidates.value = {
        ...spatialBindingCandidates.value,
        [sceneId]: candidates,
      }
      const nextErrors = { ...spatialBindingCandidateErrors.value }
      delete nextErrors[sceneId]
      spatialBindingCandidateErrors.value = nextErrors
      return candidates
    } catch (error) {
      spatialBindingCandidateErrors.value = {
        ...spatialBindingCandidateErrors.value,
        [sceneId]: error instanceof Error ? error.message : '空间绑定候选读取失败。',
      }
      return null
    } finally {
      spatialBindingCandidateLoading.value = {
        ...spatialBindingCandidateLoading.value,
        [sceneId]: false,
      }
    }
  }

  async function updateSceneDevice(sceneId: number, index: number, device: SceneDevice) {
    const scene = scenes.value.find((item) => item.id === sceneId)
    if (!scene || index < 0 || index >= scene.devices.length) return false
    if (workspaceMode.value === 'local') {
      return updateSceneDevices(
        sceneId,
        scene.devices.map((item, itemIndex) => (itemIndex === index ? device : item)),
      )
    }

    const deviceId = getSceneDeviceId(scene.devices[index], index)
    workspaceSaving.value = true
    try {
      await updateAdapterSceneDevice(sceneId, deviceId, sanitizeDeviceDraft(device))
      applyWorkspaceSnapshot(await fetchMonitorWorkspace())
      await refreshSceneBackendState(sceneId)
      return true
    } catch (error) {
      modalError.value = error instanceof Error ? error.message : '设备保存失败。'
      showNotice(modalError.value, 'error')
      return false
    } finally {
      workspaceSaving.value = false
    }
  }

  async function checkSceneDevice(sceneId: number, index: number) {
    const scene = scenes.value.find((item) => item.id === sceneId)
    if (!scene || index < 0 || index >= scene.devices.length) return null
    const device = scene.devices[index]
    const endpoint = (device.endpoint ?? '').trim()
    if (!endpoint) {
      const check = { ok: false, status: '待连接', message: '请先填写设备地址' }
      if (workspaceMode.value === 'local') {
        await updateSceneDevices(
          sceneId,
          scene.devices.map((item, itemIndex) => (itemIndex === index ? { ...item, status: check.status } : item)),
        )
      }
      return { device: { ...device, status: check.status }, check }
    }
    if (workspaceMode.value === 'local') {
      const check = { ok: true, status: '已连接', message: '本地草稿已标记为已连接。' }
      await updateSceneDevices(
        sceneId,
        scene.devices.map((item, itemIndex) => (itemIndex === index ? { ...item, status: check.status } : item)),
      )
      return { device: { ...device, status: check.status }, check }
    }

    const deviceId = getSceneDeviceId(device, index)
    workspaceSaving.value = true
    try {
      const result = await checkAdapterSceneDevice(sceneId, deviceId)
      applyWorkspaceSnapshot(await fetchMonitorWorkspace())
      await refreshSceneBackendState(sceneId)
      return result
    } catch (error) {
      modalError.value = error instanceof Error ? error.message : '设备检查失败。'
      showNotice(modalError.value, 'error')
      return null
    } finally {
      workspaceSaving.value = false
    }
  }

  async function removeSceneDevice(sceneId: number, index: number) {
    const scene = scenes.value.find((item) => item.id === sceneId)
    if (!scene || index < 0 || index >= scene.devices.length) return false
    if (workspaceMode.value === 'local') {
      return updateSceneDevices(
        sceneId,
        scene.devices.filter((_, itemIndex) => itemIndex !== index),
      )
    }

    const deviceId = getSceneDeviceId(scene.devices[index], index)
    workspaceSaving.value = true
    try {
      await deleteAdapterSceneDevice(sceneId, deviceId)
      applyWorkspaceSnapshot(await fetchMonitorWorkspace())
      await refreshSceneBackendState(sceneId)
      return true
    } catch (error) {
      modalError.value = error instanceof Error ? error.message : '设备删除失败。'
      showNotice(modalError.value, 'error')
      return false
    } finally {
      workspaceSaving.value = false
    }
  }

  function sanitizeDataSourceDraft(source: Partial<SceneDataSource>): Partial<SceneDataSource> {
    return {
      name: source.name?.trim() || '场景数据源',
      sourceType: source.sourceType || 'online',
      endpoint: source.endpoint?.trim() ?? '',
      config: source.config ?? {},
    }
  }

  async function addSceneDataSource(sceneId: number, source: Partial<SceneDataSource>) {
    const scene = scenes.value.find((item) => item.id === sceneId)
    if (!scene) return false
    workspaceSaving.value = true
    try {
      const draft = sanitizeDataSourceDraft(source)
      if (workspaceMode.value === 'local') {
        const nextSource: SceneDataSource = {
          id: `${sceneId}-source-${Date.now()}`,
          sceneId,
          name: draft.name ?? '场景数据源',
          sourceType: draft.sourceType ?? 'online',
          endpoint: draft.endpoint ?? '',
          status: draft.endpoint ? 'ready' : 'pending',
          config: draft.config ?? {},
        }
        scenes.value = scenes.value.map((item) =>
          item.id === sceneId
            ? {
                ...item,
                dataSources: [...(item.dataSources ?? []), nextSource],
              }
            : item,
        )
        persistLocalWorkspaceSnapshot(buildWorkspaceSnapshot())
        return true
      }
      await addAdapterDataSource(sceneId, draft)
      applyWorkspaceSnapshot(await fetchMonitorWorkspace())
      await refreshSceneBackendState(sceneId)
      return true
    } catch (error) {
      modalError.value = error instanceof Error ? error.message : '数据源添加失败。'
      showNotice(modalError.value, 'error')
      return false
    } finally {
      workspaceSaving.value = false
    }
  }

  async function updateSceneDataSource(sceneId: number, sourceId: string, patch: Partial<SceneDataSource>) {
    const scene = scenes.value.find((item) => item.id === sceneId)
    if (!scene) return false
    workspaceSaving.value = true
    try {
      const draft = sanitizeDataSourceDraft(patch)
      if (workspaceMode.value === 'local') {
        scenes.value = scenes.value.map((item) =>
          item.id === sceneId
            ? {
                ...item,
                dataSources: (item.dataSources ?? []).map((source) =>
                  source.id === sourceId ? { ...source, ...draft, id: sourceId, sceneId } : source,
                ),
              }
            : item,
        )
        persistLocalWorkspaceSnapshot(buildWorkspaceSnapshot())
        return true
      }
      await updateAdapterDataSource(sceneId, sourceId, draft)
      applyWorkspaceSnapshot(await fetchMonitorWorkspace())
      await refreshSceneBackendState(sceneId)
      return true
    } catch (error) {
      modalError.value = error instanceof Error ? error.message : '数据源保存失败。'
      showNotice(modalError.value, 'error')
      return false
    } finally {
      workspaceSaving.value = false
    }
  }

  async function removeSceneDataSource(sceneId: number, sourceId: string) {
    const scene = scenes.value.find((item) => item.id === sceneId)
    if (!scene) return false
    workspaceSaving.value = true
    try {
      if (workspaceMode.value === 'local') {
        scenes.value = scenes.value.map((item) =>
          item.id === sceneId
            ? {
                ...item,
                dataSources: (item.dataSources ?? []).filter((source) => source.id !== sourceId),
              }
            : item,
        )
        persistLocalWorkspaceSnapshot(buildWorkspaceSnapshot())
        return true
      }
      await deleteAdapterDataSource(sceneId, sourceId)
      applyWorkspaceSnapshot(await fetchMonitorWorkspace())
      await refreshSceneBackendState(sceneId)
      return true
    } catch (error) {
      modalError.value = error instanceof Error ? error.message : '数据源删除失败。'
      showNotice(modalError.value, 'error')
      return false
    } finally {
      workspaceSaving.value = false
    }
  }

  function sanitizeSpatialBindingDraft(binding: Partial<SceneSpatialBinding>): Partial<SceneSpatialBinding> {
    return {
      targetType: binding.targetType || 'custom',
      targetId: binding.targetId?.trim() || 'custom',
      roadnetElementType: binding.roadnetElementType || 'coordinate',
      roadnetElementId: binding.roadnetElementId?.trim() ?? '',
      label: binding.label?.trim() || binding.targetId?.trim() || '空间绑定',
      position: binding.position,
      coverageArea: binding.coverageArea,
      transform: binding.transform ?? {},
    }
  }

  async function addSceneSpatialBinding(sceneId: number, binding: Partial<SceneSpatialBinding>) {
    const scene = scenes.value.find((item) => item.id === sceneId)
    if (!scene) return false
    workspaceSaving.value = true
    try {
      const draft = sanitizeSpatialBindingDraft(binding)
      if (workspaceMode.value === 'local') {
        const nextBinding: SceneSpatialBinding = {
          id: `${sceneId}-binding-${Date.now()}`,
          sceneId,
          targetType: draft.targetType ?? 'custom',
          targetId: draft.targetId ?? 'custom',
          roadnetElementType: draft.roadnetElementType ?? 'coordinate',
          roadnetElementId: draft.roadnetElementId ?? '',
          label: draft.label,
          position: draft.position,
          coverageArea: draft.coverageArea,
          transform: draft.transform,
        }
        scenes.value = scenes.value.map((item) =>
          item.id === sceneId
            ? {
                ...item,
                spatialBindings: [...(item.spatialBindings ?? []), nextBinding],
              }
            : item,
        )
        persistLocalWorkspaceSnapshot(buildWorkspaceSnapshot())
        return true
      }
      await addAdapterSpatialBinding(sceneId, draft)
      applyWorkspaceSnapshot(await fetchMonitorWorkspace())
      await refreshSceneBackendState(sceneId)
      return true
    } catch (error) {
      modalError.value = error instanceof Error ? error.message : '空间绑定添加失败。'
      showNotice(modalError.value, 'error')
      return false
    } finally {
      workspaceSaving.value = false
    }
  }

  async function updateSceneSpatialBinding(sceneId: number, bindingId: string, patch: Partial<SceneSpatialBinding>) {
    const scene = scenes.value.find((item) => item.id === sceneId)
    if (!scene) return false
    workspaceSaving.value = true
    try {
      const draft = sanitizeSpatialBindingDraft(patch)
      if (workspaceMode.value === 'local') {
        scenes.value = scenes.value.map((item) =>
          item.id === sceneId
            ? {
                ...item,
                spatialBindings: (item.spatialBindings ?? []).map((binding) =>
                  binding.id === bindingId ? { ...binding, ...draft, id: bindingId, sceneId } : binding,
                ),
              }
            : item,
        )
        persistLocalWorkspaceSnapshot(buildWorkspaceSnapshot())
        return true
      }
      await updateAdapterSpatialBinding(sceneId, bindingId, draft)
      applyWorkspaceSnapshot(await fetchMonitorWorkspace())
      await refreshSceneBackendState(sceneId)
      return true
    } catch (error) {
      modalError.value = error instanceof Error ? error.message : '空间绑定保存失败。'
      showNotice(modalError.value, 'error')
      return false
    } finally {
      workspaceSaving.value = false
    }
  }

  async function removeSceneSpatialBinding(sceneId: number, bindingId: string) {
    const scene = scenes.value.find((item) => item.id === sceneId)
    if (!scene) return false
    workspaceSaving.value = true
    try {
      if (workspaceMode.value === 'local') {
        scenes.value = scenes.value.map((item) =>
          item.id === sceneId
            ? {
                ...item,
                spatialBindings: (item.spatialBindings ?? []).filter((binding) => binding.id !== bindingId),
              }
            : item,
        )
        persistLocalWorkspaceSnapshot(buildWorkspaceSnapshot())
        return true
      }
      await deleteAdapterSpatialBinding(sceneId, bindingId)
      applyWorkspaceSnapshot(await fetchMonitorWorkspace())
      await refreshSceneBackendState(sceneId)
      return true
    } catch (error) {
      modalError.value = error instanceof Error ? error.message : '空间绑定删除失败。'
      showNotice(modalError.value, 'error')
      return false
    } finally {
      workspaceSaving.value = false
    }
  }

  function applyTaskStatus(kind: 'sense' | 'control', taskId: number, status: TaskRecord['status']) {
    if (kind === 'sense') {
      senseTasks.value = senseTasks.value.map((task) => (task.id === taskId ? { ...task, status } : task))
      return
    }
    controlTasks.value = controlTasks.value.map((task) => (task.id === taskId ? { ...task, status } : task))
  }

  function applyPerceptionSnapshot(snapshot: PerceptionTaskSnapshot | null | undefined) {
    if (!snapshot) return
    perceptionSnapshots.value = {
      ...perceptionSnapshots.value,
      [snapshot.taskId]: snapshot,
    }
    if (snapshot.latestFrame) {
      perceptionFrames.value = {
        ...perceptionFrames.value,
        [snapshot.taskId]: snapshot.latestFrame,
      }
    }
    if (snapshot.error) {
      perceptionErrors.value = {
        ...perceptionErrors.value,
        [snapshot.taskId]: snapshot.error,
      }
    }
  }

  function getTaskScene(task: TaskRecord) {
    if (typeof task.sceneId === 'number') {
      return scenes.value.find((scene) => scene.id === task.sceneId) ?? null
    }
    return null
  }

  function getSenseTaskBinding(task: TaskRecord) {
    const scene = getTaskScene(task)
    const runtimeBinding = scene ? sensorSceneRuntimes.value[scene.id]?.tasks.find((item) => item.taskId === task.id) : null
    if (runtimeBinding) {
      return {
        ...runtimeBinding,
        task,
        scene,
      }
    }
    if (workspaceMode.value === 'remote') {
      return null
    }
    return resolveLocalSenseTaskRuntime(
      task,
      scene,
      normalizeLocalRuntimeDevices(scene?.devices ?? []),
      activeSenseHotspotId.value,
    )
  }

  async function refreshSensorSceneRuntime(sceneId: number) {
    if (sensorSceneRuntimeLoading.value[sceneId]) {
      return sensorSceneRuntimes.value[sceneId] ?? null
    }
    sensorSceneRuntimeLoading.value = {
      ...sensorSceneRuntimeLoading.value,
      [sceneId]: true,
    }

    try {
      const runtime = await fetchSensorSceneRuntime(sceneId, activeSenseHotspotId.value)
      sensorSceneRuntimes.value = {
        ...sensorSceneRuntimes.value,
        [sceneId]: runtime,
      }
      const nextErrors = { ...sensorSceneRuntimeErrors.value }
      delete nextErrors[sceneId]
      sensorSceneRuntimeErrors.value = nextErrors
      return runtime
    } catch (error) {
      sensorSceneRuntimeErrors.value = {
        ...sensorSceneRuntimeErrors.value,
        [sceneId]: error instanceof Error ? error.message : '感知运行上下文读取失败。',
      }
      return null
    } finally {
      sensorSceneRuntimeLoading.value = {
        ...sensorSceneRuntimeLoading.value,
        [sceneId]: false,
      }
    }
  }

  async function refreshSensorPageView() {
    if (workspaceMode.value !== 'remote') {
      sensorPageView.value = createEmptySensorPageView()
      sensorPageViewError.value = ''
      return sensorPageView.value
    }
    const requestId = ++sensorPageViewRequestId
    const requestedSceneId = activeScene.value?.id ?? null
    const requestedTaskId = activeSenseTaskId.value
    const requestedQuery = query.value
    try {
      const view = await fetchSensorPageView({
        sceneId: requestedSceneId,
        activeTaskId: requestedTaskId,
        collapsedLeft: collapsed.value.sense.left,
        focusPointId: activeSenseHotspotId.value,
        query: requestedQuery,
      })
      if (
        requestId !== sensorPageViewRequestId ||
        requestedSceneId !== activeScene.value?.id ||
        requestedQuery !== query.value
      ) return sensorPageView.value
      sensorPageView.value = view
      if (view.activeTaskId !== activeSenseTaskId.value) setActiveSenseTask(view.activeTaskId)
      sensorPageViewError.value = ''
      return view
    } catch (error) {
      sensorPageViewError.value = error instanceof Error ? error.message : '感知页面视图读取失败。'
      return null
    }
  }

  function createSensorDraftTask(scene: SceneRecord) {
    return {
      id: 0,
      typeName: senseDraft.value.typeName || '感知任务',
      algoKey: senseDraft.value.algoKey,
      status: 'ready' as const,
      sceneId: scene.id,
      deviceIds: senseDraft.value.deviceIds,
      dataSource: senseDraft.value.dataSource,
      paramPreset: senseDraft.value.paramPreset,
      parameterValues: senseDraft.value.parameterValues,
    }
  }

  function createControlDraftTask(scene: SceneRecord) {
    return {
      id: 0,
      typeName: controlDraft.value.typeName || '控制任务',
      algoKey: controlDraft.value.algoKey,
      status: 'ready' as const,
      sceneId: scene.id,
      controlTargetId: controlDraft.value.controlTargetId,
      controlTargetType: controlDraft.value.controlTargetType,
      paramPreset: controlDraft.value.paramPreset,
      parameterValues: controlDraft.value.parameterValues,
    }
  }

  function applySenseParameterPresetDefaults() {
    const defaults = selectedSenseParameterPreset.value?.defaults ?? {}
    if (!Object.keys(defaults).length) return
    const schemaKeys = new Set((senseParameterSchema.value?.fields ?? []).map((field) => field.key))
    const preserved = Object.fromEntries(
      Object.entries(senseDraft.value.parameterValues).filter(([key]) => !schemaKeys.has(key)),
    )
    senseDraft.value = {
      ...senseDraft.value,
      parameterValues: {
        ...preserved,
        ...defaults,
      },
    }
  }

  async function refreshSenseParameterSchema() {
    try {
      const schema = await fetchSensorParameterSchema({
        algoKey: senseDraft.value.algoKey,
        taskType: senseDraft.value.typeName,
      })
      senseParameterSchema.value = schema
      senseParameterSchemaError.value = ''
      if (!senseDraft.value.paramPreset && schema.defaultPreset) {
        senseDraft.value = {
          ...senseDraft.value,
          paramPreset: schema.defaultPreset,
        }
      }
      applySenseParameterPresetDefaults()
      return schema
    } catch (error) {
      senseParameterSchema.value = null
      senseParameterSchemaError.value = error instanceof Error ? error.message : '感知参数 schema 读取失败。'
      return null
    }
  }

  function clearDraftViewRefreshTimers() {
    clearSenseDraftViewRefreshTimer()
    clearControlDraftViewRefreshTimer()
  }

  function clearSenseDraftViewRefreshTimer() {
    if (senseDraftViewRefreshTimer !== null) {
      window.clearTimeout(senseDraftViewRefreshTimer)
      senseDraftViewRefreshTimer = null
    }
  }

  function clearControlDraftViewRefreshTimer() {
    if (controlDraftViewRefreshTimer !== null) {
      window.clearTimeout(controlDraftViewRefreshTimer)
      controlDraftViewRefreshTimer = null
    }
  }

  function scheduleSenseDraftViewRefresh(sceneId: number, delay = draftViewRefreshDebounceMs) {
    clearSenseDraftViewRefreshTimer()
    senseDraftViewRefreshTimer = window.setTimeout(() => {
      senseDraftViewRefreshTimer = null
      void refreshSenseDraftView(sceneId)
    }, delay)
  }

  function scheduleControlDraftViewRefresh(sceneId: number, delay = draftViewRefreshDebounceMs) {
    clearControlDraftViewRefreshTimer()
    controlDraftViewRefreshTimer = window.setTimeout(() => {
      controlDraftViewRefreshTimer = null
      void refreshControlDraftView(sceneId)
    }, delay)
  }

  async function refreshSenseDraftView(sceneId: number) {
    const requestId = ++senseDraftViewRequestId
    const scene = scenes.value.find((item) => item.id === sceneId) ?? null
    if (!scene) {
      if (requestId !== senseDraftViewRequestId) return null
      senseDraftView.value = null
      senseDraftRuntime.value = null
      senseDraftBinding.value = null
      return null
    }
    try {
      const view = await fetchSensorTaskDraftView({
        sceneId,
        task: createSensorDraftTask(scene),
        focusPointId: activeSenseHotspotId.value,
      })
      if (requestId !== senseDraftViewRequestId) return null
      const normalizedDraft = view.draft
      const nextAlgoKey = normalizedDraft.algoKey || senseDraft.value.algoKey
      const nextDataSource = normalizedDraft.dataSource || senseDraft.value.dataSource
      const nextParamPreset = normalizedDraft.paramPreset || senseDraft.value.paramPreset
      const nextParameterValues = normalizedDraft.parameterValues || senseDraft.value.parameterValues
      if (
        senseDraft.value.algoKey !== nextAlgoKey ||
        senseDraft.value.dataSource !== nextDataSource ||
        senseDraft.value.paramPreset !== nextParamPreset ||
        JSON.stringify(senseDraft.value.parameterValues) !== JSON.stringify(nextParameterValues)
      ) {
        senseDraft.value = {
          ...senseDraft.value,
          algoKey: nextAlgoKey,
          dataSource: nextDataSource,
          paramPreset: nextParamPreset,
          parameterValues: nextParameterValues,
        }
      }
      senseDraftView.value = view
      senseDraftRuntime.value = view.runtime
      senseDraftBinding.value = view.binding
      senseParameterSchema.value = view.schema
      senseDraftTaskTypeOptions.value = view.options.taskTypes
      senseDraftAlgorithmOptions.value = view.options.algorithms
      senseDraftDataSourceOptions.value = view.options.dataSources
      senseDraftRuntimeError.value = ''
      senseParameterSchemaError.value = ''
      return view
    } catch (error) {
      if (requestId !== senseDraftViewRequestId) return null
      senseDraftRuntimeError.value = error instanceof Error ? error.message : '感知草稿视图读取失败。'
      return null
    }
  }

  async function refreshControlDraftView(sceneId: number) {
    const requestId = ++controlDraftViewRequestId
    const scene = scenes.value.find((item) => item.id === sceneId) ?? null
    if (!scene) {
      controlDraftView.value = null
      controlDraftBinding.value = null
      controlDraftTargetOptions.value = []
      controlDraftParameterPresets.value = []
      controlDraftParameterFields.value = []
      return null
    }
    try {
      const view = await fetchControlTaskDraftView({
        sceneId,
        task: createControlDraftTask(scene),
      })
      if (requestId !== controlDraftViewRequestId) return null
      controlDraft.value = {
        ...controlDraft.value,
        ...view.draft,
      }
      controlDraftView.value = view
      controlDraftBinding.value = view.binding
      controlDraftTaskTypeOptions.value = view.options.taskTypes
      controlDraftAlgorithmOptions.value = view.options.algorithms
      controlDraftTargetOptions.value = view.options.targets
      controlDraftParameterPresets.value = view.options.parameterPresets
      controlDraftParameterFields.value = view.options.parameterFields ?? []
      controlDraftRuntimeError.value = ''
      return view
    } catch (error) {
      if (requestId !== controlDraftViewRequestId) return null
      controlDraftRuntimeError.value = error instanceof Error ? error.message : '控制草稿视图读取失败。'
      return null
    }
  }

  function updateSenseParameterValue(key: string, value: string) {
    const numeric = Number(value)
    senseDraft.value = {
      ...senseDraft.value,
      parameterValues: {
        ...senseDraft.value.parameterValues,
        [key]: Number.isFinite(numeric) ? numeric : 0,
      },
    }
  }

  function updateControlParameterValue(key: string, value: string) {
    const numeric = Number(value)
    controlDraft.value = {
      ...controlDraft.value,
      parameterValues: {
        ...controlDraft.value.parameterValues,
        [key]: Number.isFinite(numeric) ? numeric : 0,
      },
    }
  }

  function applyControlParameterPresetDefaults() {
    const presets = controlDraftView.value?.options.parameterPresets.length
      ? controlDraftView.value.options.parameterPresets
      : controlDraftParameterPresets.value
    const preset = presets.find((item) => item.label === controlDraft.value.paramPreset)
    const defaults = preset?.defaults ?? {}
    if (!Object.keys(defaults).length) return
    controlDraft.value = {
      ...controlDraft.value,
      parameterValues: {
        ...defaults,
      },
    }
  }

  async function refreshSceneBackendState(sceneId: number) {
    await Promise.all([
      refreshSceneContext(sceneId),
      refreshAdapterScenePageView(),
      refreshSpatialBindingCandidates(sceneId),
      refreshSensorSceneRuntime(sceneId),
      refreshControlSceneRuntime(sceneId),
    ])
  }

  async function refreshComputerView() {
    computerLoading.value = true
    computerError.value = ''
    try {
      const [nextAlgorithms, nextResources, nextRunners, nextJobs, nextWorker, nextPageView] = await Promise.all([
        fetchComputerAlgorithms(),
        fetchComputerResources(),
        fetchComputerRunners(),
        fetchComputerJobs(),
        fetchComputerWorker(),
        fetchComputerPageView({ query: query.value }),
      ])
      computerAlgorithms.value = nextAlgorithms
      computerResources.value = nextResources
      computerRunners.value = nextRunners
      computerJobs.value = nextJobs
      computerWorker.value = nextWorker
      computerPageView.value = nextPageView
      return true
    } catch (error) {
      computerError.value = error instanceof Error ? error.message : 'Computer 模块读取失败。'
      return false
    } finally {
      computerLoading.value = false
    }
  }

  async function createComputerJobForRunner(runner: ComputerRunner) {
    runningComputerRunnerKey.value = runner.key
    computerError.value = ''
    try {
      const taskType = runner.taskTypes[0]
      if (runner.runnerMode === 'sensor-stream') {
        activeModal.value = 'sense'
        resetTaskDraft('sense')
        await applyRemoteSenseTaskDraft()
        senseDraft.value = {
          ...senseDraft.value,
          typeName: taskType?.label ?? senseDraft.value.typeName,
          algoKey: runner.algorithmKey,
        }
        if (typeof senseDraft.value.sceneId === 'number') {
          scheduleSenseDraftViewRefresh(senseDraft.value.sceneId, 0)
        }
        return true
      }
      if (runner.runnerMode === 'control-stream') {
        activeModal.value = 'control'
        resetTaskDraft('control')
        await applyRemoteControlTaskDraft()
        controlDraft.value = {
          ...controlDraft.value,
          typeName: taskType?.label ?? controlDraft.value.typeName,
          algoKey: runner.algorithmKey,
        }
        if (typeof controlDraft.value.sceneId === 'number') {
          scheduleControlDraftViewRefresh(controlDraft.value.sceneId, 0)
        }
        return true
      }
      await createComputerJob(runner.algorithmKey, { source: 'algo-module' })
      const [nextJobs, nextWorker, nextPageView] = await Promise.all([
        fetchComputerJobs(),
        fetchComputerWorker(),
        fetchComputerPageView({ query: query.value }),
      ])
      computerJobs.value = nextJobs
      computerWorker.value = nextWorker
      computerPageView.value = nextPageView
      return true
    } catch (error) {
      computerError.value = error instanceof Error ? error.message : 'Computer job 创建失败。'
      showNotice(computerError.value, 'error')
      return false
    } finally {
      runningComputerRunnerKey.value = ''
    }
  }

  function controlTaskViewKey(taskId: number, featureKey: string) {
    return `${taskId}:${featureKey}`
  }

  async function refreshControlTasks() {
    try {
      controlTasks.value = await fetchControlTasks()
      const controlTaskIds = new Set(controlTasks.value.map((task) => task.id))
      controlTaskViews.value = Object.fromEntries(
        Object.entries(controlTaskViews.value).filter(([key]) => controlTaskIds.has(Number(key.split(':')[0]))),
      )
      if (activeControlTaskId.value && !controlTaskIds.has(activeControlTaskId.value)) {
        activeControlTaskId.value = controlTasks.value[0]?.id ?? null
      }
      return true
    } catch (error) {
      signalStatusError.value = error instanceof Error ? error.message : '控制任务列表读取失败。'
      return false
    }
  }

  async function refreshControlPageView() {
    const requestId = ++controlPageViewRequestId
    const requestedSceneId = activeScene.value?.id ?? null
    const requestedTaskId = activeControlTaskId.value
    const requestedQuery = query.value
    try {
      const view = await fetchControlPageView({
        sceneId: requestedSceneId,
        activeTaskId: requestedTaskId,
        query: requestedQuery,
      })
      if (
        requestId !== controlPageViewRequestId ||
        requestedSceneId !== activeScene.value?.id ||
        requestedQuery !== query.value
      ) return true
      controlPageView.value = view
      if (view.activeTaskId !== activeControlTaskId.value) activeControlTaskId.value = view.activeTaskId
      return true
    } catch (error) {
      signalStatusError.value = error instanceof Error ? error.message : '控制页视图读取失败。'
      return false
    }
  }

  async function refreshControlTaskView(task = activeControlTask.value, featureKey = activeControlFeatureKey.value) {
    if (!task) return false
    const requestId = ++controlTaskViewRequestId
    const requestedSceneId = task.sceneId
    const key = controlTaskViewKey(task.id, featureKey)
    if (controlTaskViewBusy[key]) return true
    controlTaskViewBusy[key] = true
    try {
      const view = await fetchControlTaskView(task.id, featureKey)
      if (
        requestId !== controlTaskViewRequestId ||
        task.id !== activeControlTask.value?.id ||
        requestedSceneId !== activeScene.value?.id ||
        (typeof view.sceneId === 'number' && view.sceneId !== requestedSceneId)
      ) return false
      controlTaskViews.value = {
        ...controlTaskViews.value,
        [key]: view,
      }
      return true
    } catch (error) {
      signalStatusError.value = error instanceof Error ? error.message : '控制任务视图读取失败。'
      return false
    } finally {
      controlTaskViewBusy[key] = false
    }
  }

  async function refreshLiveSignalView(index = liveFrameIndex.value) {
    try {
      const view = await fetchLiveSignalView(index)
      liveSignalView.value = view
      liveFrameIndex.value = view.frameIndex
      return true
    } catch (error) {
      signalStatusError.value = error instanceof Error ? error.message : '信号视图读取失败。'
      return false
    }
  }

  function selectControlTaskFeature(taskId: number, featureKey: ControlFeatureKey) {
    const task = controlTasks.value.find((item) => item.id === taskId)
    if (!task || typeof task.sceneId !== 'number') return
    setActiveScene(task.sceneId)
    activeControlTaskId.value = taskId
    const features = controlPageView.value.tasks.find((item) => item.id === taskId)?.features ?? []
    activeControlFeatureKey.value = features.some((feature) => feature.key === featureKey)
      ? featureKey
      : (features[0]?.key ?? 'chain')
    void refreshControlTaskView(task, activeControlFeatureKey.value)
  }

  function setLiveFrameIndex(index: number) {
    liveFrameIndex.value = index
    void refreshLiveSignalView(index)
  }

  async function refreshControlView() {
    await Promise.all([refreshLiveSignalView(), refreshControlPageView()])
    if (activeControlTaskStatus.value === 'running') {
      await refreshControlTaskView()
    }
  }

  async function refreshControlSceneRuntime(sceneId: number) {
    if (controlRuntimeLoading.value[sceneId]) {
      return controlSceneRuntimes.value[sceneId] ?? null
    }
    controlRuntimeLoading.value = {
      ...controlRuntimeLoading.value,
      [sceneId]: true,
    }

    try {
      const runtime = await fetchControlSceneRuntime(sceneId)
      controlSceneRuntimes.value = {
        ...controlSceneRuntimes.value,
        [sceneId]: runtime,
      }
      const nextErrors = { ...controlRuntimeErrors.value }
      delete nextErrors[sceneId]
      controlRuntimeErrors.value = nextErrors
      return runtime
    } catch (error) {
      controlRuntimeErrors.value = {
        ...controlRuntimeErrors.value,
        [sceneId]: error instanceof Error ? error.message : '控制运行上下文读取失败。',
      }
      return null
    } finally {
      controlRuntimeLoading.value = {
        ...controlRuntimeLoading.value,
        [sceneId]: false,
      }
    }
  }

  function setControlTaskBusy(taskId: number, busy: boolean) {
    controlTaskBusy.value = {
      ...controlTaskBusy.value,
      [taskId]: busy,
    }
  }

  async function runControlTaskAction(
    taskId: number,
    action: 'start' | 'complete' | 'stop',
    successMessage: string,
  ) {
    const task = controlTasks.value.find((item) => item.id === taskId)
    if (!task) return false
    setControlTaskBusy(taskId, true)
    workspaceSaving.value = true
    try {
      if (action === 'start') {
        await startControlTaskRuntime(taskId)
      } else if (action === 'complete') {
        await completeControlTaskRuntime(taskId)
      } else {
        await stopControlTaskRuntime(taskId)
      }
      applyWorkspaceSnapshot(await fetchMonitorWorkspace())
      await Promise.all([refreshControlPageView(), refreshControlTaskView(controlTasks.value.find((item) => item.id === taskId) ?? task)])
      if (task.sceneId) {
        void refreshControlSceneRuntime(task.sceneId)
      }
      showNotice(successMessage, action === 'stop' ? 'info' : 'success')
      return true
    } catch (error) {
      const message = error instanceof Error ? error.message : '控制任务执行失败。'
      controlRuntimeErrors.value = {
        ...controlRuntimeErrors.value,
        [taskId]: message,
      }
      showNotice(message, 'error')
      return false
    } finally {
      setControlTaskBusy(taskId, false)
      workspaceSaving.value = false
    }
  }

  function startControlTask(taskId: number) {
    return runControlTaskAction(taskId, 'start', '控制任务已启动')
  }

  function completeControlTask(taskId: number) {
    return runControlTaskAction(taskId, 'complete', '控制任务已完成')
  }

  function stopControlTask(taskId: number) {
    return runControlTaskAction(taskId, 'stop', '控制任务已停止')
  }

  async function calibrateSectionBaseline(taskId: number, cycleCount: 1 | 3) {
    const task = controlTasks.value.find((item) => item.id === taskId)
    if (!task) return false
    setControlTaskBusy(taskId, true)
    try {
      const baseline = await calibrateSectionBaselineRuntime(taskId, cycleCount)
      await refreshControlTaskView(task)
      showNotice(
        baseline.status === 'calibrating'
          ? `正在进行 ${cycleCount} 轮无控制基线校准`
          : `已安排 ${cycleCount} 轮无控制基线校准，将从下一轮 SUMO 开始`,
        'info',
      )
      return true
    } catch (error) {
      showNotice(error instanceof Error ? error.message : '区段实测基线校准失败。', 'error')
      return false
    } finally {
      setControlTaskBusy(taskId, false)
    }
  }

  function clearPerceptionTaskState(taskId: number) {
    const nextSnapshots = { ...perceptionSnapshots.value }
    const nextFrames = { ...perceptionFrames.value }
    const nextErrors = { ...perceptionErrors.value }
    const nextViews = { ...sensorResultViews.value }
    delete nextSnapshots[taskId]
    delete nextFrames[taskId]
    delete nextErrors[taskId]
    delete nextViews[taskId]
    perceptionSnapshots.value = nextSnapshots
    perceptionFrames.value = nextFrames
    perceptionErrors.value = nextErrors
    sensorResultViews.value = nextViews
  }

  function clearControlTaskState(taskId: number) {
    controlTaskViews.value = Object.fromEntries(
      Object.entries(controlTaskViews.value).filter(([key]) => !key.startsWith(`${taskId}:`)),
    )
  }

  function removeControlTaskLocally(taskId: number) {
    controlTasks.value = controlTasks.value.filter((task) => task.id !== taskId)
    clearControlTaskState(taskId)
    if (activeControlTaskId.value && !controlTasks.value.some((task) => task.id === activeControlTaskId.value)) {
      activeControlTaskId.value = controlTasks.value[0]?.id ?? null
    }
  }

  function stopSensePolling(taskId: number) {
    perceptionPollingGeneration[taskId] = (perceptionPollingGeneration[taskId] ?? 0) + 1
    const poller = perceptionPollers[taskId]
    if (!poller) return
    window.clearInterval(poller)
    delete perceptionPollers[taskId]
  }

  function stopInactiveSensePolling(activeTaskId = activeSenseTaskId.value) {
    Object.keys(perceptionPollers).forEach((taskIdText) => {
      const taskId = Number(taskIdText)
      if (taskId !== activeTaskId) {
        stopSensePolling(taskId)
      }
    })
  }

  async function pollSenseTaskResult(taskId: number) {
    if (activeSenseTaskId.value !== taskId || document.hidden || perceptionTaskResultBusy[taskId]) {
      if (activeSenseTaskId.value !== taskId) stopSensePolling(taskId)
      return false
    }
    const task = senseTasks.value.find((item) => item.id === taskId)
    if (!task) {
      stopSensePolling(taskId)
      clearPerceptionTaskState(taskId)
      return false
    }

    perceptionTaskResultBusy[taskId] = true
    try {
      const result = await fetchPerceptionTaskResults(taskId, 1)
      if (
        activeSenseTaskId.value !== taskId ||
        task.sceneId !== activeScene.value?.id ||
        (typeof result.view?.sceneId === 'number' && result.view.sceneId !== task.sceneId)
      ) return false
      applyPerceptionSnapshot(result.task)
      if (result.frames[0]) {
        perceptionFrames.value = {
          ...perceptionFrames.value,
          [taskId]: result.frames[0],
        }
      }
      if (result.view) {
        sensorResultViews.value = {
          ...sensorResultViews.value,
          [taskId]: result.view,
        }
      }
      if (!result.empty) {
        const nextErrors = { ...perceptionErrors.value }
        delete nextErrors[taskId]
        perceptionErrors.value = nextErrors
      }
      if (result.task.status && result.task.status !== 'running') {
        stopSensePolling(taskId)
        return false
      }
      return true
    } catch (error) {
      perceptionErrors.value = {
        ...perceptionErrors.value,
        [taskId]: error instanceof Error ? error.message : '感知结果读取失败。',
      }
      return false
    } finally {
      perceptionTaskResultBusy[taskId] = false
    }
  }

  function startSensePolling(taskId: number) {
    if (activeSenseTaskId.value !== taskId) return
    stopInactiveSensePolling(taskId)
    stopSensePolling(taskId)
    const generation = perceptionPollingGeneration[taskId]
    void pollSenseTaskResult(taskId).then((shouldContinue) => {
      if (
        !shouldContinue ||
        perceptionPollers[taskId] ||
        perceptionPollingGeneration[taskId] !== generation ||
        activeSenseTaskId.value !== taskId ||
        activeTab.value !== 'sense'
      ) return
      perceptionPollers[taskId] = window.setInterval(() => {
        void pollSenseTaskResult(taskId)
      }, 1000)
    })
  }

  async function ensureSenseTaskResult(taskId: number, force = false) {
    const task = senseTasks.value.find((item) => item.id === taskId)
    if (!task) return false
    if (!['running', 'done'].includes(task.status)) {
      clearPerceptionTaskState(taskId)
      return false
    }
    if (activeSenseTaskId.value !== taskId && !force) return !!perceptionFrames.value[taskId]
    return !force && perceptionFrames.value[taskId] ? true : pollSenseTaskResult(taskId)
  }

  async function startSenseTask(taskId: number) {
    const task = senseTasks.value.find((item) => item.id === taskId)
    if (!task) return false
    const scene = getTaskScene(task)
    const runtimeContext = scene ? sensorSceneRuntimes.value[scene.id]?.tasks.find((item) => item.taskId === taskId) : null
    activeSenseTaskId.value = taskId
    perceptionErrors.value = {
      ...perceptionErrors.value,
      [taskId]: '',
    }

    try {
      const snapshot = await startPerceptionTask(task, {
        focusPointId: runtimeContext?.focusPointId ?? activeSenseHotspotId.value ?? task.binding?.focusPointId ?? null,
      })
      applyPerceptionSnapshot(snapshot)
      applyWorkspaceSnapshot(await fetchMonitorWorkspace())
      startSensePolling(taskId)
      if (scene) {
        void refreshSensorSceneRuntime(scene.id)
      }
      void refreshSensorPageView()
      showNotice('感知任务已运行')
      return true
    } catch (error) {
      perceptionErrors.value = {
        ...perceptionErrors.value,
        [taskId]: error instanceof Error ? error.message : '感知任务启动失败。',
      }
      if (scene) {
        void refreshSensorSceneRuntime(scene.id)
      }
      void refreshSensorPageView()
      showNotice(perceptionErrors.value[taskId], 'error')
      return false
    }
  }

  async function stopSenseTask(taskId: number) {
    const task = senseTasks.value.find((item) => item.id === taskId)
    if (!task) return false
    stopSensePolling(taskId)

    try {
      const snapshot = await stopPerceptionTask(task)
      applyPerceptionSnapshot(snapshot)
      applyWorkspaceSnapshot(await fetchMonitorWorkspace())
    } catch (error) {
      perceptionErrors.value = {
        ...perceptionErrors.value,
        [taskId]: error instanceof Error ? error.message : '感知任务停止失败。',
      }
      showNotice(perceptionErrors.value[taskId], 'error')
      return false
    }

    const scene = getTaskScene(task)
    if (scene) {
      void refreshSensorSceneRuntime(scene.id)
    }
    void refreshSensorPageView()
    showNotice('感知任务已停止', 'info')
    return true
  }

  function resumeRunningSenseTasks() {
    const taskId = activeSenseTaskId.value
    if (typeof taskId === 'number' && senseTasks.value.some((task) => task.id === taskId && task.status === 'running')) {
      startSensePolling(taskId)
    }
  }

  async function removeTask(kind: 'sense' | 'control', taskId: number) {
    workspaceSaving.value = true

    try {
      if (kind === 'sense') {
        const task = senseTasks.value.find((item) => item.id === taskId)
        stopSensePolling(taskId)
        clearPerceptionTaskState(taskId)
        if (task) {
          try {
            await stopPerceptionTask(task)
          } catch {
            // 删除任务不应被运行态清理失败阻塞。
          }
        }
      }

      if (workspaceMode.value === 'local') {
        if (kind === 'sense') {
          senseTasks.value = senseTasks.value.filter((task) => task.id !== taskId)
          if (activeSenseTaskId.value === taskId) {
            activeSenseTaskId.value = senseTasks.value[0]?.id ?? null
          }
        } else {
          removeControlTaskLocally(taskId)
        }

        persistLocalWorkspaceSnapshot(buildWorkspaceSnapshot())
        showNotice('任务已删除')
        return true
      }

      if (kind === 'control') {
        const task = controlTasks.value.find((item) => item.id === taskId)
        await deleteControlTask(taskId)
        removeControlTaskLocally(taskId)
        void fetchMonitorWorkspace()
          .then(applyWorkspaceSnapshot)
          .catch((error) => {
            signalStatusError.value = error instanceof Error ? error.message : '任务删除后刷新工作区失败。'
          })
        if (task?.sceneId) {
          void refreshControlSceneRuntime(task.sceneId)
        }
        void refreshControlTasks()
        void refreshControlPageView()
      } else {
        const task = senseTasks.value.find((item) => item.id === taskId)
        await deleteSensorTask(taskId)
        applyWorkspaceSnapshot(await fetchMonitorWorkspace())
        if (activeSenseTaskId.value === taskId) {
          activeSenseTaskId.value = senseTasks.value[0]?.id ?? null
        }
        if (task?.sceneId) {
          void refreshSensorSceneRuntime(task.sceneId)
        }
        void refreshSensorPageView()
      }
      showNotice('任务已删除')
      return true
    } catch (error) {
      modalError.value = error instanceof Error ? error.message : '删除任务失败。'
      showNotice(modalError.value, 'error')
      return false
    } finally {
      workspaceSaving.value = false
    }
  }

  async function setTaskStatus(kind: 'sense' | 'control', taskId: number, status: TaskRecord['status']) {
    const source = kind === 'sense' ? senseTasks.value : controlTasks.value
    const target = source.find((task) => task.id === taskId)
    if (!target || target.status === status) return false

    workspaceSaving.value = true

    try {
      if (workspaceMode.value === 'local') {
        applyTaskStatus(kind, taskId, status)
        persistLocalWorkspaceSnapshot(buildWorkspaceSnapshot())
        return true
      }

      if (kind === 'control') {
        await updateControlTask(taskId, { status })
        applyWorkspaceSnapshot(await fetchMonitorWorkspace())
      } else {
        await updateSensorTask(taskId, { status })
        applyWorkspaceSnapshot(await fetchMonitorWorkspace())
      }
      return true
    } catch (error) {
      modalError.value = error instanceof Error ? error.message : '更新任务状态失败。'
      showNotice(modalError.value, 'error')
      return false
    } finally {
      workspaceSaving.value = false
    }
  }

  function advancePhase() {
    if (phaseElapsed.value % 4 === 0) {
      const pulseCount = Math.max(activeSenseHotspots.value.length, 1)
      regionPulse.value = (regionPulse.value + 1) % pulseCount
    }
  }

  async function refreshSignalStatus() {
    if (signalStatusBusy || document.hidden) return
    signalStatusBusy = true
    try {
      const status = await fetchSignalStatus()
      currentPhase.value = status.current_phase
      phaseElapsed.value = status.phase_elapsed
      phaseDuration.value = status.phase_duration
      signalStatusError.value = ''
      advancePhase()
    } catch (error) {
      signalStatusError.value = error instanceof Error ? error.message : '信号状态接口请求失败。'
    } finally {
      signalStatusBusy = false
    }
  }

  function handleClockVisibilityChange() {
    if (!document.hidden) {
      void refreshSignalStatus()
    }
  }

  function startClock() {
    if (clockId !== null) return
    void refreshSignalStatus()
    document.addEventListener('visibilitychange', handleClockVisibilityChange)
    clockId = window.setInterval(() => {
      void refreshSignalStatus()
    }, signalStatusRefreshMs)
  }

  function stopClock() {
    if (clockId === null) return
    window.clearInterval(clockId)
    clockId = null
    document.removeEventListener('visibilitychange', handleClockVisibilityChange)
  }

  async function ensureRoadnetLoaded(roadnetId: RoadnetId) {
    if (roadnetLoading.value[roadnetId]) return
    if (!isBuiltinRoadnet(roadnetId)) return

    roadnetLoading.value = {
      ...roadnetLoading.value,
      [roadnetId]: true,
    }

    try {
      const asset = await loadRoadnetScene(roadnetId)
      roadnetAssets.value = {
        ...roadnetAssets.value,
        [roadnetId]: asset,
      }
    } finally {
      roadnetLoading.value = {
        ...roadnetLoading.value,
        [roadnetId]: false,
      }
    }
  }

  watch(
    activeScene,
    (scene) => {
      if (scene) {
        scheduleTimer('activeScene', () => refreshActiveTabSceneState(scene))
      }
    },
    { immediate: true },
  )

  watch(
    () => [activeSceneId.value, query.value],
    () => {
      if (workspaceMode.value === 'remote' && activeTab.value === 'scene') {
        scheduleTimer('adapterPage', () => {
          void refreshAdapterScenePageView()
        })
      }
    },
    { immediate: true },
  )

  watch(
    () => query.value,
    () => {
      if (workspaceMode.value === 'remote' && activeTab.value === 'control') {
        scheduleTimer('controlPage', () => {
          void refreshControlPageView()
        })
      }
      if (workspaceMode.value === 'remote' && activeTab.value === 'algo') {
        scheduleTimer('computer', () => {
          void refreshComputerView()
        })
      }
    },
  )

  watch(
    () => [
      sceneDraft.value.name,
      sceneDraft.value.roadnetSourceType,
      sceneDraft.value.builtinRoadnetId,
      sceneDraft.value.roadnetFormat,
      sceneDraft.value.roadnetFileName,
      sceneDraft.value.sumoImportMode,
      sceneDraft.value.sumoPackagePath,
      sceneDraft.value.sumoPackageFileName,
      sceneDraft.value.environmentType,
      sceneDraft.value.obuDeviceName,
      sceneDraft.value.obuVehicleId,
      sceneDraft.value.obuEndpoint,
      sceneDraft.value.perceptionObuDevicesPath,
      tempDevices.value.length,
      deviceDraft.value.name,
      deviceDraft.value.endpoint,
      deviceDraft.value.dataConfig,
    ],
    () => {
      if (activeModal.value === 'scene' && workspaceMode.value === 'remote') {
        void refreshSceneDraftValidation()
      }
    },
  )

  watch(
    [activeSenseHotspotId, senseTasks],
    () => {
      const sceneId = activeScene.value?.id
      if (sceneId && workspaceMode.value === 'remote' && activeTab.value === 'sense') {
        scheduleTimer('sensorPage', () => {
          void refreshSensorSceneRuntime(sceneId)
          void refreshSensorPageView()
        })
      }
    },
  )

  watch(
    () => [activeSenseTaskId.value, collapsed.value.sense.left, query.value],
    () => {
      if (workspaceMode.value === 'remote' && activeTab.value === 'sense') {
        scheduleTimer('sensorPage', () => {
          void refreshSensorPageView()
        })
      }
    },
    { immediate: true },
  )

  watch(
    [() => senseDraft.value.algoKey, () => senseDraft.value.typeName],
    () => {
      if (senseDraft.value.sceneId && workspaceMode.value === 'remote') {
        scheduleSenseDraftViewRefresh(senseDraft.value.sceneId)
      } else {
        clearSenseDraftViewRefreshTimer()
        void refreshSenseParameterSchema()
      }
    },
    { immediate: true },
  )

  watch(
    () => senseDraft.value.paramPreset,
    () => {
      applySenseParameterPresetDefaults()
    },
  )

  watch(
    () => senseDraft.value.sceneId,
    (sceneId) => {
      if (typeof sceneId === 'number' && workspaceMode.value === 'remote') {
        void applyRemoteSenseTaskDraft(sceneId, 'scene-options')
      }
    },
  )

  watch(
    () => [senseDraft.value.sceneId, senseDraft.value.dataSource, senseDraft.value.deviceIds.join('|')],
    ([sceneId]) => {
      if (typeof sceneId === 'number' && workspaceMode.value === 'remote') {
        scheduleSenseDraftViewRefresh(sceneId)
      } else {
        clearSenseDraftViewRefreshTimer()
      }
    },
  )

  watch(
    () => controlDraft.value.paramPreset,
    () => {
      applyControlParameterPresetDefaults()
    },
  )

  watch(
    () => [
      controlDraft.value.sceneId,
      controlDraft.value.typeName,
      controlDraft.value.algoKey,
      controlDraft.value.controlTargetId,
      controlDraft.value.controlTargetType,
    ],
    ([sceneId]) => {
      if (typeof sceneId === 'number' && workspaceMode.value === 'remote') {
        scheduleControlDraftViewRefresh(sceneId)
      } else {
        clearControlDraftViewRefreshTimer()
      }
    },
  )

  watch(
    [filteredControlTasks, controlPageView],
    ([localTasks, pageView]) => {
      const pageTaskIds = new Set(pageView.tasks.map((task) => task.id))
      const tasks =
        workspaceMode.value === 'remote'
          ? controlTasks.value.filter((task) => pageTaskIds.has(task.id))
          : localTasks
      const nextTask = tasks.find((task) => task.id === activeControlTaskId.value) ?? tasks[0] ?? null
      activeControlTaskId.value = nextTask?.id ?? null
      const features = pageView.tasks.find((task) => task.id === nextTask?.id)?.features ?? []
      if (features.length && !features.some((feature) => feature.key === activeControlFeatureKey.value)) {
        activeControlFeatureKey.value = features[0].key
      }
    },
    { immediate: true },
  )

  watch(
    activeControlTask,
    (task) => {
      if (activeTab.value === 'control') {
        void refreshControlTaskView(task)
      }
    },
    { immediate: true },
  )

  watch(activeControlFeatures, (features) => {
    if (features.length && !features.some((feature) => feature.key === activeControlFeatureKey.value)) {
      activeControlFeatureKey.value = features[0].key
    }
  })

  watch(activeControlFeatureKey, () => {
    if (activeTab.value === 'control') {
      void refreshControlTaskView()
    }
  })

  return {
    activeTab,
    query,
    collapsed,
    scenes,
    senseTasks,
    controlTasks,
    activeSceneId,
    activeSenseHotspotId,
    activeAlgo,
    currentPhase,
    phaseElapsed,
    signalStatusError,
    regionPulse,
    roadnetAssets,
    roadnetLoading,
    sensorSceneRuntimes,
    sensorResultViews,
    sensorPageView,
    sensorPageViewError,
    sensorSceneRuntimeLoading,
    sensorSceneRuntimeErrors,
    senseDraftView,
    senseDraftRuntime,
    senseDraftBinding,
    senseDraftTaskTypeOptions,
    senseDraftAlgorithmOptions,
    senseDraftDataSourceOptions,
    senseParameterSchema,
    senseDraftRuntimeError,
    senseParameterSchemaError,
    controlSceneRuntimes,
    controlDraftTaskTypeOptions,
    controlDraftAlgorithmOptions,
    controlDraftTargetOptions,
    controlDraftParameterPresets,
    controlDraftParameterFields,
    controlDraftBinding,
    controlDraftView,
    controlDraftRuntimeError,
    controlRuntimeLoading,
    controlRuntimeErrors,
    controlTaskBusy,
    liveFrameIndex,
    liveSignalView,
    controlTaskViews,
    controlPageView,
    activeControlTaskId,
    activeControlFeatureKey,
    sceneContexts,
    adapterScenePageView,
    adapterScenePageViewError,
    adapterSceneDraftView,
    sceneContextLoading,
    sceneContextErrors,
    sceneDraftValidation,
    sceneDraftValidationError,
    spatialBindingCandidates,
    spatialBindingCandidateLoading,
    spatialBindingCandidateErrors,
    computerAlgorithms,
    computerResources,
    computerRunners,
    computerJobs,
    computerWorker,
    computerPageView,
    computerLoading,
    computerError,
    runningComputerRunnerKey,
    workspaceReady,
    workspaceSaving,
    workspaceError,
    workspaceMode,
    activeModal,
    modalError,
    uiNotice,
    sceneDraft,
    tempDevices,
    deviceDraft,
    senseDraft,
    controlDraft,
    activeSenseTaskId,
    currentPhaseDuration,
    filteredScenes,
    taskDraftSceneOptions,
    filteredSenseTasks,
    filteredControlTasks,
    liveSignalFrames,
    currentLiveFrame,
    liveSignalHeads,
    livePhaseLabel,
    liveLampLabel,
    liveSummaryRows,
    activeControlTask,
    activeControlFeatures,
    activeControlFeature,
    activeControlTaskView,
    activeControlStagePoints,
    activeControlEvents,
    activeControlCommandRows,
    activeControlEffectRows,
    filteredAlgoEntries,
    selectedSenseDraftAlgo,
    senseParameterPresets,
    selectedSenseParameterPreset,
    connectedComputerAlgorithms,
    senseComputerAlgorithms,
    controlComputerAlgorithms,
    onlineComputerResources,
    availableComputerRunners,
    activeComputerJobs,
    computerWorkerLabel,
    algoEntries,
    activeScene,
    activeRoadnet,
    activeSenseProfile,
    activeSenseHotspots,
    activeSenseHotspot,
    activeSenseTask,
    activeSceneRuntimeContext,
    activeSceneContext,
    activeSpatialBindingCandidates,
    activeAdapterReadiness,
    activeSenseTaskBinding,
    activePerceptionSnapshot,
    activePerceptionFrame,
    activePerceptionError,
    activeSensorResultView,
    activeAlgoEntry,
    availableRoadnetAccept,
    canAddDevice,
    canSaveScene,
    navTabs,
    sceneRoadnetOptions,
    sceneRoadnetSourceOptions,
    sceneRoadnetFormatOptions,
    sceneDataModeOptions,
    sceneDeviceTypeOptions,
    sceneDeviceVendorOptions,
    sceneDeviceProtoOptions,
    senseTaskTypeOptions,
    senseDeviceCategories,
    senseTaskSceneBindingOptions,
    senseTaskParamPresetOptions,
    senseTaskDataSourceOptions,
    controlTaskTypeOptions,
    signalHeads,
    setActiveTab,
    setQuery,
    toggleSide,
    setSideCollapsed,
    setActiveScene,
    setActiveSenseHotspot,
    setActiveSenseTask,
    setActiveAlgo,
    openModal,
    closeModal,
    clearNotice,
    showNotice,
    updateSceneDraft,
    setSceneDraftRoadnetFile,
    clearSceneDraftRoadnetFile,
    setSceneDraftSumoPackageFile,
    clearSceneDraftSumoPackageFile,
    updateSceneDraftSumoImportMode,
    inspectSceneDraftSumoPackage,
    updateDeviceDraft,
    updateTaskDraft,
    addTempDevice,
    checkTempDevice,
    removeTempDevice,
    addScene,
    addTask,
    addTaskAsync,
    removeScene,
    addSceneDevice,
    updateSceneDevice,
    checkSceneDevice,
    removeSceneDevice,
    addSceneDataSource,
    updateSceneDataSource,
    removeSceneDataSource,
    addSceneSpatialBinding,
    updateSceneSpatialBinding,
    removeSceneSpatialBinding,
    updateSceneDevices,
    refreshSceneContext,
    refreshAdapterScenePageView,
    refreshSceneDraftValidation,
    refreshSpatialBindingCandidates,
    refreshSensorSceneRuntime,
    refreshSensorPageView,
    refreshSenseDraftView,
    refreshControlDraftView,
    scheduleSenseDraftViewRefresh,
    scheduleControlDraftViewRefresh,
    refreshSenseParameterSchema,
    applySenseParameterPresetDefaults,
    updateSenseParameterValue,
    updateControlParameterValue,
    applyControlParameterPresetDefaults,
    refreshControlSceneRuntime,
    refreshControlView,
    refreshControlPageView,
    refreshControlTaskView,
    refreshLiveSignalView,
    selectControlTaskFeature,
    setLiveFrameIndex,
    refreshComputerView,
    createComputerJobForRunner,
    removeTask,
    setTaskStatus,
    getSenseTaskBinding,
    ensureSenseTaskResult,
    startSenseTask,
    stopSenseTask,
    startControlTask,
    completeControlTask,
    stopControlTask,
    calibrateSectionBaseline,
    advancePhase,
    startClock,
    stopClock,
    ensureRoadnetLoaded,
    initWorkspace,
  }
})

function createImportedRoadnetId(name: string, sceneId: number) {
  const slug =
    name
      .toLowerCase()
      .replace(/[^a-z0-9\u4e00-\u9fa5]+/g, '-')
      .replace(/^-+|-+$/g, '')
      .slice(0, 36) || 'scene'
  return `imported-${sceneId}-${slug}`
}

function createEmptyControlPageView(): ControlPageView {
  return {
    sceneId: null,
    activeTaskId: null,
    query: '',
    totalTaskCount: 0,
    filteredTaskCount: 0,
    statusLabels: {
      ready: '待运行',
      running: '运行中',
      done: '已完成',
    },
    taskFeatures: {},
    tasks: [],
    taskTypes: [],
    candidates: [],
    footerStats: [],
    stage: {
      syncLabel: '后端灯态同步',
      footerStats: [],
    },
    emptyText: '当前搜索条件下没有控制任务。',
  }
}

function createEmptySensorPageView(): SensorPageView {
  return {
    sceneId: null,
    activeTaskId: null,
    stageTitle: '场景路网感知',
    stageSubtitle: '加载场景路网后，可直接在中央舞台查看热点位置和任务挂接范围。',
    footerItems: [],
    tasks: [],
    query: '',
    totalTaskCount: 0,
    filteredTaskCount: 0,
    emptyText: '暂无感知任务',
    readiness: {},
  }
}

function createEmptyAdapterScenePageView(): AdapterScenePageView {
  return {
    query: '',
    totalSceneCount: 0,
    filteredSceneCount: 0,
    emptyText: '暂无场景',
    activeSceneId: null,
    stage: {
      title: '场景路网',
      subtitle: '选择场景后查看路网与设备挂接',
      footerItems: ['场景 0', '设备 0', '任务 0'],
    },
    scenes: [],
    activeScene: null,
  }
}

function createEmptyComputerPageView(): ComputerPageView {
  return {
    query: '',
    totals: {
      algorithms: 0,
      resources: 0,
      runners: 0,
      jobs: 0,
    },
    filtered: {
      algorithms: 0,
      resources: 0,
      runners: 0,
      jobs: 0,
    },
    stage: {
      moduleLabel: 'E-computer',
      title: '算法模块',
      note: '算法注册、能力、资源和执行入口由后端 Computer 模块统一管理。',
      badges: ['算法 0', '在线资源 0', '任务 0', 'Worker 未启用'],
      statusTitle: '算法注册表',
      statusSummary: '感知 0 个 · 控制 0 个 · 可接入 0 个',
      footerItems: ['模块 E-computer', '注册表 0', '活跃任务 0', 'Worker 未启用'],
    },
    metrics: [
      { key: 'onlineResources', label: '在线资源', value: '0' },
      { key: 'availableRunners', label: '可用 Runner', value: '0' },
      { key: 'worker', label: 'Worker', value: '未启用' },
    ],
    worker: {
      title: 'Computer Worker',
      detail: '后端自动推进未启用',
      note: '最近推进 0 项',
      label: '未启用',
      raw: { enabled: false, running: false },
    },
    algorithms: [],
    resources: [],
    runners: [],
    jobs: [],
    emptyAlgorithmText: '暂无算法',
    emptyRuntimeText: '暂无接入状态',
  }
}

function sanitizeDeviceDraft(device: SceneDevice): Partial<SceneDevice> {
  return {
    type: device.type,
    name: device.name.trim() || '未命名设备',
    vendor: device.vendor,
    proto: device.proto,
    endpoint: device.endpoint?.trim() ?? '',
    dataConfig: device.dataConfig?.trim() ?? '',
    status: device.status || '待连接',
    role: device.role,
    pointIds: device.pointIds,
  }
}

function buildPendingBackendSensorSceneRuntimeContext(input: {
  scene: SceneRecord | null
  roadnet: RoadnetSceneAsset | null
  focusPoints: typeof senseHotspots
  senseTasks: TaskRecord[]
  activeFocusPointId: string | null
}): SceneRuntimeContext {
  const devices = (input.scene?.devices ?? []).map((device, index) => ({
    ...device,
    id: getSceneDeviceId(device, index),
    capabilities: device.capabilities ?? [],
    connected: false,
  }))
  const pendingTasks = input.senseTasks
    .filter((task) => !input.scene || task.sceneId === input.scene.id)
    .map((task) => ({
      task,
      scene: input.scene,
      status: task.status,
      statusLabel: task.status,
      focusPointId: input.activeFocusPointId,
      requiredCapabilities: [],
      devices: [],
      runnable: false,
      issue: '后端感知运行上下文待同步。',
      bindingLabel: '后端感知运行上下文待同步。',
      actions: [],
    }))
  return {
    scene: input.scene,
    roadnet: input.roadnet,
    focusPoints: input.focusPoints,
    devices,
    senseTasks: pendingTasks,
    readiness: {
      roadnetLoaded: !!input.roadnet,
      deviceCount: devices.length,
      connectedDeviceCount: 0,
      runnableSenseTaskCount: 0,
      runningSenseTaskCount: input.senseTasks.filter((task) => task.status === 'running').length,
    },
  }
}

function buildBackendSensorSceneRuntimeContext(
  input: {
    scene: SceneRecord | null
    roadnet: RoadnetSceneAsset | null
    focusPoints: typeof senseHotspots
    senseTasks: TaskRecord[]
    activeFocusPointId: string | null
  },
  runtime: SensorSceneRuntime,
): SceneRuntimeContext {
  const taskRuntimeById = new Map(runtime.tasks.map((item) => [item.taskId, item]))
  const senseTasks = input.senseTasks
    .filter((task) => !input.scene || task.sceneId === input.scene.id)
    .map((task) => {
      const runtimeBinding = taskRuntimeById.get(task.id)
      return runtimeBinding
        ? {
            ...runtimeBinding,
            task,
            scene: input.scene,
          }
        : {
            task,
            scene: input.scene,
            status: task.status,
            statusLabel: task.status,
            focusPointId: input.activeFocusPointId,
            requiredCapabilities: [],
            devices: [],
            runnable: false,
            issue: '后端感知运行上下文待同步。',
            bindingLabel: '后端感知运行上下文待同步。',
            actions: [],
          }
    })

  return {
    scene: input.scene,
    roadnet: input.roadnet,
    focusPoints: input.focusPoints,
    devices: runtime.devices,
    senseTasks,
    readiness: {
      roadnetLoaded: !!input.roadnet,
      deviceCount: runtime.readiness.deviceCount,
      connectedDeviceCount: runtime.readiness.connectedDeviceCount,
      runnableSenseTaskCount: runtime.readiness.runnableSenseTaskCount,
      runningSenseTaskCount: runtime.readiness.runningSenseTaskCount,
    },
  }
}


