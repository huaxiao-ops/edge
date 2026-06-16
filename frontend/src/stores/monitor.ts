import { computed, ref, watch } from 'vue'
import { defineStore } from 'pinia'
import {
  bootstrapMonitorWorkspace,
  createBuiltinWorkspaceScene,
  createImportedWorkspaceScene,
  createWorkspaceTask,
  deleteWorkspaceScene,
  deleteWorkspaceTask,
  fetchMonitorWorkspace,
  type MonitorWorkspaceSnapshot,
  updateWorkspaceScene,
  updateWorkspaceTask,
} from '../lib/workspaceApi'
import { fetchPerceptionTaskResults, startPerceptionTask, stopPerceptionTask } from '../lib/perceptionApi'
import { fetchSceneContext, importSumoPackage, inspectSumoPackage, type SceneContext } from '../lib/adapterApi'
import {
  algoEntries,
  controlTaskTypeOptions,
  createSeedState,
  getRoadnetFormatLabel,
  navTabs,
  phaseDurations,
  roadnetFileAcceptMap,
  sceneDataModeOptions,
  sceneDeviceProtoOptions,
  sceneDeviceTypeOptions,
  sceneDeviceVendorOptions,
  sceneRoadnetFormatOptions,
  sceneRoadnetOptions,
  sceneRoadnetSourceOptions,
  senseHotspots,
  senseTaskDataSourceOptions,
  senseTaskParamPresetOptions,
  senseTaskSceneBindingOptions,
  senseTaskTypeOptions,
  type AdapterReadiness,
  type AlgoDomain,
  type PerceptionResultFrame,
  type PerceptionTaskSnapshot,
  type RoadnetId,
  type SceneDevice,
  type SceneDataSource,
  type SceneRecord,
  type SideKey,
  type TaskRecord,
  type TabKey,
} from '../data/monitorData'
import { resolveSenseScenarioProfile } from '../data/senseProfiles'
import { importRoadnetSceneFromFile } from '../lib/roadnetImport'
import {
  buildSceneRuntimeContext,
  getDeviceRuntimeId,
  inferDeviceCapabilities,
  inferTaskRequiredCapabilities,
  normalizeRuntimeDevices,
  resolveSenseTaskRuntime,
} from '../lib/sceneRuntime'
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

export const useMonitorStore = defineStore('monitor', () => {
  const seed = createSeedState()
  const removedPlatformFlowRoadnetIds = new Set<RoadnetId>(['uav-platform-flow', 'shuiyangjiang'])
  const activeTab = ref<TabKey>('scene')
  const query = ref('')
  const collapsed = ref<Record<TabKey, Record<SideKey, boolean>>>({
    scene: { left: false, right: false },
    sense: { left: false, right: false },
    control: { left: false, right: false },
    algo: { left: false, right: false },
  })
  const scenes = ref(seed.scenes)
  const senseTasks = ref(seed.senseTasks)
  const controlTasks = ref(seed.controlTasks)
  const activeSceneId = ref<number | null>(scenes.value[0]?.id ?? null)
  const activeSenseHotspotId = ref<string | null>(null)
  const activeAlgo = ref<{ domain: AlgoDomain; key: string }>({ domain: 'sense', key: 'bev-lss' })
  const currentPhase = ref(1)
  const phaseElapsed = ref(0)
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
  const perceptionCursors = ref<Record<number, number | null>>({})
  const sceneContexts = ref<Record<number, SceneContext>>({})
  const sceneContextLoading = ref<Record<number, boolean>>({})
  const sceneContextErrors = ref<Record<number, string>>({})
  const sceneDraft = ref(createInitialSceneDraft())
  const tempDevices = ref<SceneDevice[]>([])
  const deviceDraft = ref<DeviceDraft>(createInitialDeviceDraft())
  const senseDraft = ref<TaskDraft>(createInitialTaskDraft())
  const controlDraft = ref<TaskDraft>(createInitialTaskDraft())
  const activeSenseTaskId = ref<number | null>(senseTasks.value[0]?.id ?? null)
  let clockId: number | null = null
  let noticeTimer: number | null = null
  const perceptionPollers: Record<number, number> = {}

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

  const filteredSenseTasks = computed(() =>
    senseTasks.value.filter((task) =>
      matchesQuery([task.typeName, task.algoName, task.status, task.sceneName, task.parameterSummary, task.dataSummary]),
    ),
  )

  const filteredControlTasks = computed(() =>
    controlTasks.value.filter((task) =>
      matchesQuery([task.typeName, task.algoName, task.status, task.sceneName, task.parameterSummary, task.dataSummary]),
    ),
  )

  const filteredAlgoEntries = computed(() =>
    algoEntries.filter((entry) =>
      matchesQuery([
        entry.name,
        entry.domain === 'sense' ? '感知算法' : '控制算法',
        entry.input,
        entry.output,
        entry.metric,
      ]),
    ),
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
  const activeSenseTask = computed(() => senseTasks.value.find((task) => task.id === activeSenseTaskId.value) ?? null)
  const activeSceneRuntimeContext = computed(() =>
    buildSceneRuntimeContext({
      scene: activeScene.value,
      roadnet: activeRoadnet.value,
      focusPoints: activeSenseHotspots.value,
      senseTasks: senseTasks.value,
      activeFocusPointId: activeSenseHotspotId.value,
    }),
  )
  const activeSceneContext = computed(() => {
    const sceneId = activeScene.value?.id
    return sceneId ? sceneContexts.value[sceneId] ?? null : null
  })
  const activeAdapterReadiness = computed<AdapterReadiness | null>(() => activeSceneContext.value?.readiness ?? null)
  const activeSenseTaskBinding = computed(() => {
    const task = activeSenseTask.value
    const scene = task ? getTaskScene(task) : activeScene.value
    if (!task) return null
    return resolveSenseTaskRuntime(
      task,
      scene,
      normalizeRuntimeDevices(scene?.devices ?? []),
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

  const activeAlgoEntry = computed(
    () =>
      filteredAlgoEntries.value.find(
        (entry) => entry.domain === activeAlgo.value.domain && entry.key === activeAlgo.value.key,
      ) ??
      filteredAlgoEntries.value[0] ??
      null,
  )

  const currentPhaseDuration = computed(() => phaseDurations[currentPhase.value - 1] ?? 30)
  const availableRoadnetAccept = computed(() => roadnetFileAcceptMap[sceneDraft.value.roadnetFormat])
  const selectedBuiltinRoadnet = computed(
    () => sceneRoadnetOptions.find((item) => item.key === sceneDraft.value.builtinRoadnetId) ?? null,
  )
  const canAddDevice = computed(() => deviceDraft.value.name.trim().length > 0)
  const canSaveScene = computed(() => {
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
    activeSceneId.value = id
    activeSenseHotspotId.value = null
  }

  function setActiveSenseHotspot(id: string | null) {
    activeSenseHotspotId.value = id
  }

  function setActiveSenseTask(id: number | null) {
    activeSenseTaskId.value = id
  }

  function setActiveAlgo(domain: AlgoDomain, key: string) {
    activeAlgo.value = { domain, key }
  }

  function resetSceneDraft() {
    sceneDraft.value = createInitialSceneDraft()
    tempDevices.value = []
    deviceDraft.value = createInitialDeviceDraft()
    modalError.value = ''
  }

  function resetTaskDraft(kind: 'sense' | 'control') {
    const target = kind === 'sense' ? senseDraft : controlDraft
    target.value = createInitialTaskDraft(activeScene.value?.id ?? null)
    modalError.value = ''
  }

  function openModal(kind: ModalKind) {
    activeModal.value = kind
    if (kind === 'scene') {
      resetSceneDraft()
    } else if (kind === 'sense') {
      resetTaskDraft('sense')
    } else {
      resetTaskDraft('control')
    }
  }

  function closeModal() {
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

  function updateSceneDraft<K extends keyof SceneDraft>(key: K, value: SceneDraft[K]) {
    sceneDraft.value = {
      ...sceneDraft.value,
      [key]: value,
    }

    if (key === 'roadnetSourceType') {
      modalError.value = ''
      if (value === 'builtin') {
        const builtin = selectedBuiltinRoadnet.value ?? sceneRoadnetOptions[0]
        sceneDraft.value = {
          ...sceneDraft.value,
          roadnetFormat: builtin?.format ?? sceneDraft.value.roadnetFormat,
          roadnetFile: null,
          roadnetFileName: '',
          sumoManifest: null,
        }
      }
    }

    if (key === 'builtinRoadnetId') {
      const builtin = sceneRoadnetOptions.find((item) => item.key === value)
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
      }
      if (value === 'sumo') {
        sceneDraft.value = {
          ...sceneDraft.value,
          dataMode: 'SUMO 仿真',
          dataSourceType: 'offline',
          dataSourceName: 'SUMO 场景包',
        }
      }
    }
  }

  function setSceneDraftRoadnetFile(file: File | null) {
    sceneDraft.value = {
      ...sceneDraft.value,
      roadnetFile: file,
      roadnetFileName: file?.name ?? '',
    }
    modalError.value = ''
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
    }
    modalError.value = ''
  }

  function clearSceneDraftSumoPackageFile() {
    setSceneDraftSumoPackageFile(null)
  }

  function updateSceneDraftSumoImportMode(value: SceneDraft['sumoImportMode']) {
    sceneDraft.value = {
      ...sceneDraft.value,
      sumoImportMode: value,
      sumoManifest: null,
    }
    modalError.value = ''
  }

  async function inspectSceneDraftSumoPackage() {
    modalError.value = ''
    if (sceneDraft.value.roadnetFormat !== 'sumo') return null

    try {
      if (sceneDraft.value.sumoImportMode === 'package-path' && !sceneDraft.value.sumoPackagePath.trim()) {
        throw new Error('请填写 SUMO 包服务器路径。')
      }
      if (sceneDraft.value.sumoImportMode === 'package-zip' && !sceneDraft.value.sumoPackageFile) {
        throw new Error('请选择 SUMO zip 文件。')
      }
      const manifest =
        sceneDraft.value.sumoImportMode === 'package-zip'
          ? await inspectSumoPackage({ packageZip: sceneDraft.value.sumoPackageFile ?? undefined })
          : await inspectSumoPackage({ packagePath: sceneDraft.value.sumoPackagePath })
      sceneDraft.value = {
        ...sceneDraft.value,
        sumoManifest: manifest,
        name: sceneDraft.value.name || manifest.name,
      }
      showNotice('SUMO 包已解析')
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

  function addTempDevice() {
    const name = deviceDraft.value.name.trim()
    if (!name) return false
    const dataConfig = deviceDraft.value.dataConfig.trim()
    const endpoint = deviceDraft.value.endpoint.trim()

    tempDevices.value = [
      ...tempDevices.value,
      {
        type: deviceDraft.value.type,
        name,
        vendor: deviceDraft.value.vendor,
        proto: deviceDraft.value.proto,
        endpoint,
        dataConfig,
        status: /离线|回放|replay/i.test(dataConfig) ? '已加载' : endpoint ? '已连接' : '待连接',
      },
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

    const nextScenes = sanitizeWorkspaceScenes(workspace.scenes ?? [])
    scenes.value = nextScenes
    senseTasks.value = sanitizeWorkspaceTasks(workspace.senseTasks ?? [], nextScenes)
    controlTasks.value = sanitizeWorkspaceTasks(workspace.controlTasks ?? [], nextScenes)
    roadnetAssets.value = Object.fromEntries(
      Object.entries(workspace.roadnetAssets ?? {}).filter(([roadnetId]) => !isBuiltinRoadnet(roadnetId)),
    )
    roadnetLoading.value = {}

    if (activeSceneId.value && scenes.value.some((scene) => scene.id === activeSceneId.value)) {
      if (activeSenseTaskId.value && !senseTasks.value.some((task) => task.id === activeSenseTaskId.value)) {
        activeSenseTaskId.value = senseTasks.value[0]?.id ?? null
      }
      return
    }

    activeSceneId.value = scenes.value[0]?.id ?? null
    activeSenseHotspotId.value = null
    activeSenseTaskId.value = senseTasks.value[0]?.id ?? null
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

  function buildSceneDataSources(sceneId: number): SceneDataSource[] {
    const name = sceneDraft.value.dataSourceName.trim()
    const endpoint = sceneDraft.value.dataSourceEndpoint.trim()
    if (!name && !endpoint) return []
    return [
      {
        id: `${sceneId}-source-1`,
        sceneId,
        name: name || '场景数据源',
        sourceType: sceneDraft.value.dataSourceType,
        endpoint,
        status: endpoint ? 'ready' : 'pending',
        config: {
          mode: sceneDraft.value.dataMode,
        },
      },
    ]
  }

  function sanitizeWorkspaceScenes(source: SceneRecord[]) {
    return source.filter((scene) => !removedPlatformFlowRoadnetIds.has(scene.roadnetId))
  }

  function sanitizeWorkspaceTasks(source: TaskRecord[], availableScenes: SceneRecord[]) {
    const availableSceneIds = new Set(availableScenes.map((scene) => scene.id))
    const isStalePlatformTask = (task: TaskRecord) =>
      (task.sceneName === '路侧视频感知场景' || task.sceneName === '高速北 T 形路口') &&
      typeof task.sceneId === 'number' &&
      !availableSceneIds.has(task.sceneId)
    const isRemovedPlatformTask = (task: TaskRecord) =>
      task.algoKey === 'uav-low-altitude-detect' ||
      task.sceneName?.includes('水阳江') ||
      task.sceneName?.includes('无人机低空感知场景') ||
      task.dataSummary?.includes('无人机低空感知')
    return source.filter(
      (task) =>
        !isStalePlatformTask(task) &&
        !isRemovedPlatformTask(task) &&
        !(typeof task.sceneId === 'number' && !availableSceneIds.has(task.sceneId)),
    )
  }

  function useLocalWorkspaceFallback() {
    const localSnapshot = readLocalWorkspaceSnapshot() ?? buildWorkspaceSnapshot()
    applyWorkspaceSnapshot(localSnapshot)
    workspaceMode.value = 'local'
    workspaceError.value = ''
    persistLocalWorkspaceSnapshot(localSnapshot)
  }

  async function initWorkspace() {
    workspaceError.value = ''

    try {
      const remote = await fetchMonitorWorkspace()
      if (remote) {
        applyWorkspaceSnapshot(remote)
      } else {
        applyWorkspaceSnapshot(buildWorkspaceSnapshot())
        const bootstrapped = await bootstrapMonitorWorkspace(buildWorkspaceSnapshot())
        applyWorkspaceSnapshot(bootstrapped)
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

  async function addScene() {
    modalError.value = ''
    workspaceSaving.value = true

    try {
      const nextId = scenes.value.reduce((maxId, scene) => Math.max(maxId, scene.id), 0) + 1
      const name = sceneDraft.value.name.trim() || `场景 ${nextId}`

      if (sceneDraft.value.roadnetSourceType === 'builtin') {
        const builtin = sceneRoadnetOptions.find((item) => item.key === sceneDraft.value.builtinRoadnetId)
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
          dataSources: buildSceneDataSources(nextId),
          spatialBindings: [],
          semanticObjects: {},
        }

        if (workspaceMode.value === 'local') {
          scenes.value = [...scenes.value, newScene]
          persistLocalWorkspaceSnapshot(buildWorkspaceSnapshot())
          setActiveScene(newScene.id)
          closeModal()
          await ensureRoadnetLoaded(newScene.roadnetId)
          showNotice('场景已接入')
          return true
        }

        const workspace = await createBuiltinWorkspaceScene(newScene)
        applyWorkspaceSnapshot(workspace)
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
            dataMode: 'SUMO 仿真',
            sceneType: 'bus_priority',
            devices: [...tempDevices.value],
            dataSources: buildSceneDataSources(nextId),
          },
          packagePath:
            sceneDraft.value.sumoImportMode === 'package-path' ? sceneDraft.value.sumoPackagePath.trim() : undefined,
          packageZip: sceneDraft.value.sumoImportMode === 'package-zip' ? sceneDraft.value.sumoPackageFile ?? undefined : undefined,
        })
        applyWorkspaceSnapshot(response.workspace)
        setActiveScene(response.scene.id)
        closeModal()
        showNotice('SUMO 场景已接入')
        return true
      }

      if (!sceneDraft.value.roadnetFile) {
        throw new Error('请先选择要导入的路网文件。')
      }

      const roadnetId = createImportedRoadnetId(name, nextId)
      const asset = await importRoadnetSceneFromFile(sceneDraft.value.roadnetFile, {
        key: roadnetId,
        name,
        format: sceneDraft.value.roadnetFormat,
      })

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
        dataSources: buildSceneDataSources(nextId),
        spatialBindings: [],
        semanticObjects: {},
      }

      if (workspaceMode.value === 'local') {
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
      }

      const workspace = await createImportedWorkspaceScene(newScene, asset, sceneDraft.value.roadnetFile)
      applyWorkspaceSnapshot(workspace)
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
    return algoEntries.find((entry) => entry.domain === domain && entry.key === key)?.name ?? '未选择'
  }

  function createSenseBinding(task: TaskRecord, scene: SceneRecord | null, draft: TaskDraft) {
    const requiredCapabilities = inferTaskRequiredCapabilities(task)
    const devices = normalizeRuntimeDevices(scene?.devices ?? [])
    const selectedDeviceIds = new Set(draft.deviceIds)
    const selectedDevices = selectedDeviceIds.size
      ? devices.filter((device) => selectedDeviceIds.has(device.id) || selectedDeviceIds.has(device.name))
      : []
    const matchedDevices = selectedDevices.length
      ? selectedDevices
      : devices.filter(
          (device) =>
            device.connected &&
            (!requiredCapabilities.length ||
              requiredCapabilities.some((capability) => device.capabilities.includes(capability))),
        )
    const inputCapabilities =
      selectedDeviceIds.size && matchedDevices.length
        ? [...new Set(matchedDevices.flatMap((device) => device.capabilities))]
        : requiredCapabilities

    return {
      sceneId: scene?.id ?? null,
      focusPointId: scene?.id === activeScene.value?.id ? activeSenseHotspotId.value : null,
      deviceIds: matchedDevices.map((device) => device.id),
      inputCapabilities,
      dataSource: draft.dataSource,
      parameterPreset: draft.paramPreset,
    }
  }

  function addTask(kind: 'sense' | 'control') {
    return addTaskAsync(kind)
  }

  function summarizeSenseDraftDevices(scene: SceneRecord | null, draft: TaskDraft) {
    if (!scene || !draft.deviceIds.length) return '设备自动匹配'
    const selectedIds = new Set(draft.deviceIds)
    const devices = normalizeRuntimeDevices(scene.devices).filter(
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
          : `${draft.dataSource} · ${boundScene?.dataMode ?? '离线数据'}`,
    }
    const entry: TaskRecord =
      kind === 'sense'
        ? {
            ...baseEntry,
            binding: createSenseBinding(baseEntry, boundScene, draft),
          }
        : baseEntry

    workspaceSaving.value = true

    try {
      if (workspaceMode.value === 'local') {
        source.value = [...source.value, entry]
        activeSenseTaskId.value = kind === 'sense' ? entry.id : activeSenseTaskId.value
        persistLocalWorkspaceSnapshot(buildWorkspaceSnapshot())
        closeModal()
        showNotice('任务已创建')
        return true
      }

      const workspace = await createWorkspaceTask(kind, entry)
      applyWorkspaceSnapshot(workspace)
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
      senseTasks.value
        .filter((task) => task.sceneId === sceneId)
        .forEach((task) => {
          stopSensePolling(task.id)
          clearPerceptionTaskState(task.id)
        })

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
      id: getDeviceRuntimeId(device, index),
      type: device.type,
      name: device.name.trim() || '未命名设备',
      vendor: device.vendor,
      proto: device.proto,
      endpoint: device.endpoint?.trim() ?? '',
      dataConfig: device.dataConfig?.trim() ?? '',
      status: device.status || '待连接',
      capabilities: inferDeviceCapabilities(device),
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
      void refreshSceneContext(sceneId)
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

  function addSceneDevice(sceneId: number, device: SceneDevice) {
    const scene = scenes.value.find((item) => item.id === sceneId)
    if (!scene) return false
    return updateSceneDevices(sceneId, [...scene.devices, device])
  }

  function updateSceneDevice(sceneId: number, index: number, device: SceneDevice) {
    const scene = scenes.value.find((item) => item.id === sceneId)
    if (!scene || index < 0 || index >= scene.devices.length) return false
    return updateSceneDevices(
      sceneId,
      scene.devices.map((item, itemIndex) => (itemIndex === index ? device : item)),
    )
  }

  function removeSceneDevice(sceneId: number, index: number) {
    const scene = scenes.value.find((item) => item.id === sceneId)
    if (!scene || index < 0 || index >= scene.devices.length) return false
    return updateSceneDevices(
      sceneId,
      scene.devices.filter((_, itemIndex) => itemIndex !== index),
    )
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
    perceptionCursors.value = {
      ...perceptionCursors.value,
      [snapshot.taskId]: snapshot.cursor,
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
    return resolveSenseTaskRuntime(
      task,
      scene,
      normalizeRuntimeDevices(scene?.devices ?? []),
      activeSenseHotspotId.value,
    )
  }

  function clearPerceptionTaskState(taskId: number) {
    const nextSnapshots = { ...perceptionSnapshots.value }
    const nextFrames = { ...perceptionFrames.value }
    const nextErrors = { ...perceptionErrors.value }
    const nextCursors = { ...perceptionCursors.value }
    delete nextSnapshots[taskId]
    delete nextFrames[taskId]
    delete nextErrors[taskId]
    delete nextCursors[taskId]
    perceptionSnapshots.value = nextSnapshots
    perceptionFrames.value = nextFrames
    perceptionErrors.value = nextErrors
    perceptionCursors.value = nextCursors
  }

  function stopSensePolling(taskId: number) {
    const poller = perceptionPollers[taskId]
    if (!poller) return
    window.clearInterval(poller)
    delete perceptionPollers[taskId]
  }

  async function pollSenseTaskResult(taskId: number) {
    const task = senseTasks.value.find((item) => item.id === taskId)
    if (!task) {
      stopSensePolling(taskId)
      clearPerceptionTaskState(taskId)
      return false
    }

    try {
      const result = await fetchPerceptionTaskResults(taskId, perceptionCursors.value[taskId] ?? null, 1)
      applyPerceptionSnapshot(result.task)
      if (result.frames[0]) {
        perceptionFrames.value = {
          ...perceptionFrames.value,
          [taskId]: result.frames[0],
        }
      }
      perceptionCursors.value = {
        ...perceptionCursors.value,
        [taskId]: result.nextSince,
      }
      if (!result.empty) {
        const nextErrors = { ...perceptionErrors.value }
        delete nextErrors[taskId]
        perceptionErrors.value = nextErrors
      }
      return true
    } catch (error) {
      perceptionErrors.value = {
        ...perceptionErrors.value,
        [taskId]: error instanceof Error ? error.message : '感知结果读取失败。',
      }
      return false
    }
  }

  function startSensePolling(taskId: number) {
    stopSensePolling(taskId)
    void pollSenseTaskResult(taskId)
    perceptionPollers[taskId] = window.setInterval(() => {
      void pollSenseTaskResult(taskId)
    }, 1000)
  }

  async function ensureSenseTaskResult(taskId: number) {
    const task = senseTasks.value.find((item) => item.id === taskId)
    if (!task) return false
    return perceptionFrames.value[taskId] ? true : pollSenseTaskResult(taskId)
  }

  async function startSenseTask(taskId: number) {
    const task = senseTasks.value.find((item) => item.id === taskId)
    if (!task) return false
    const scene = getTaskScene(task)
    const runtimeContext = resolveSenseTaskRuntime(
      task,
      scene,
      normalizeRuntimeDevices(scene?.devices ?? []),
      activeSenseHotspotId.value,
    )
    if (!runtimeContext.runnable || !runtimeContext.scene) {
      const message = runtimeContext.issue || '感知任务无法运行。'
      perceptionErrors.value = {
        ...perceptionErrors.value,
        [taskId]: message,
      }
      showNotice(message, 'error')
      return false
    }
    activeSenseTaskId.value = taskId
    perceptionErrors.value = {
      ...perceptionErrors.value,
      [taskId]: '',
    }

    try {
      const snapshot = await startPerceptionTask(task, {
        scene: runtimeContext.scene,
        devices: runtimeContext.devices,
        focusPointId: runtimeContext.focusPointId,
        inputCapabilities: runtimeContext.requiredCapabilities,
      })
      applyPerceptionSnapshot(snapshot)
      const saved = await setTaskStatus('sense', taskId, 'running')
      if (!saved) {
        applyTaskStatus('sense', taskId, 'running')
      }
      startSensePolling(taskId)
      showNotice('感知任务已运行')
      return true
    } catch (error) {
      perceptionErrors.value = {
        ...perceptionErrors.value,
        [taskId]: error instanceof Error ? error.message : '感知任务启动失败。',
      }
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
    } catch (error) {
      perceptionErrors.value = {
        ...perceptionErrors.value,
        [taskId]: error instanceof Error ? error.message : '感知任务停止失败。',
      }
    }

    const saved = await setTaskStatus('sense', taskId, 'ready')
    if (!saved) {
      applyTaskStatus('sense', taskId, 'ready')
    }
    showNotice('感知任务已停止', 'info')
    return true
  }

  function resumeRunningSenseTasks() {
    senseTasks.value
      .filter((task) => task.status === 'running')
      .forEach((task) => {
        startSensePolling(task.id)
      })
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
          controlTasks.value = controlTasks.value.filter((task) => task.id !== taskId)
        }

        persistLocalWorkspaceSnapshot(buildWorkspaceSnapshot())
        showNotice('任务已删除')
        return true
      }

      const workspace = await deleteWorkspaceTask(kind, taskId)
      applyWorkspaceSnapshot(workspace)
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

    const nextEntry: TaskRecord = {
      ...target,
      status,
    }

    workspaceSaving.value = true

    try {
      if (workspaceMode.value === 'local') {
        applyTaskStatus(kind, taskId, status)
        persistLocalWorkspaceSnapshot(buildWorkspaceSnapshot())
        return true
      }

      const workspace = await updateWorkspaceTask(kind, taskId, nextEntry)
      applyWorkspaceSnapshot(workspace)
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
    phaseElapsed.value += 1
    if (phaseElapsed.value >= currentPhaseDuration.value) {
      phaseElapsed.value = 0
      currentPhase.value = currentPhase.value >= phaseDurations.length ? 1 : currentPhase.value + 1
    }
    if (phaseElapsed.value % 4 === 0) {
      const pulseCount = Math.max(activeSenseHotspots.value.length, 1)
      regionPulse.value = (regionPulse.value + 1) % pulseCount
    }
  }

  function startClock() {
    if (clockId !== null) return
    clockId = window.setInterval(() => {
      advancePhase()
    }, 1000)
  }

  function stopClock() {
    if (clockId === null) return
    window.clearInterval(clockId)
    clockId = null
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
        void ensureRoadnetLoaded(scene.roadnetId)
        if (workspaceMode.value === 'remote') {
          void refreshSceneContext(scene.id)
        }
      }
    },
    { immediate: true },
  )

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
    regionPulse,
    roadnetAssets,
    roadnetLoading,
    sceneContexts,
    sceneContextLoading,
    sceneContextErrors,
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
    filteredSenseTasks,
    filteredControlTasks,
    filteredAlgoEntries,
    activeScene,
    activeRoadnet,
    activeSenseProfile,
    activeSenseHotspots,
    activeSenseHotspot,
    activeSenseTask,
    activeSceneRuntimeContext,
    activeSceneContext,
    activeAdapterReadiness,
    activeSenseTaskBinding,
    activePerceptionSnapshot,
    activePerceptionFrame,
    activePerceptionError,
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
    senseTaskSceneBindingOptions,
    senseTaskParamPresetOptions,
    senseTaskDataSourceOptions,
    controlTaskTypeOptions,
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
    removeTempDevice,
    addScene,
    addTask,
    addTaskAsync,
    removeScene,
    addSceneDevice,
    updateSceneDevice,
    removeSceneDevice,
    updateSceneDevices,
    refreshSceneContext,
    removeTask,
    setTaskStatus,
    getSenseTaskBinding,
    ensureSenseTaskResult,
    startSenseTask,
    stopSenseTask,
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
