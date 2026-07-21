<script setup lang="ts">
import { computed, ref, watch, type Directive } from 'vue'
import { storeToRefs } from 'pinia'
import type { AlgoEntry, SceneDataSource, SupportedRoadnetFormat } from '../../data/monitorData'
import { useMonitorStore } from '../../stores/monitor'

const store = useMonitorStore()
const {
  activeModal,
  adapterSceneDraftView,
  activeSceneContext,
  controlDraft,
  deviceDraft,
  modalError,
  sceneDraft,
  senseDraft,
  tempDevices,
  senseDraftView,
  senseDraftRuntime,
  senseDraftBinding,
  senseDraftRuntimeError,
  senseDraftTaskTypeOptions,
  senseDraftAlgorithmOptions,
  senseDraftDataSourceOptions,
  senseParameterSchema,
  selectedSenseDraftAlgo,
  senseParameterPresets,
  selectedSenseParameterPreset,
  controlDraftTaskTypeOptions,
  controlDraftAlgorithmOptions,
  controlDraftTargetOptions,
  controlDraftParameterPresets,
  controlDraftParameterFields,
  controlDraftBinding,
  controlDraftView,
  controlDraftRuntimeError,
  sceneDraftValidation,
  sceneDraftValidationError,
} = storeToRefs(store)
const roadnetFileInputRef = ref<HTMLInputElement | null>(null)
const sumoPackageInputRef = ref<HTMLInputElement | null>(null)
const selectedTempDeviceIndex = ref(0)
const checkingDeviceIndexes = ref<Record<number, boolean>>({})
const offlineDataName = ref('离线数据')
const offlineDataPath = ref('')
const onlineDataName = ref('在线数据')
const onlineDataAddress = ref('')
const activeDeviceDataMode = ref<'offline' | 'online'>('offline')
const scenePopups = ref({
  data: false,
  deviceList: false,
  deviceDetail: false,
})
const taskPopups = ref({
  senseAlgo: false,
  senseParam: false,
  senseScene: false,
  senseData: false,
  senseDevice: false,
  controlAlgo: false,
  controlParam: false,
  controlScene: false,
})

function buildControlParameterFieldFallbacks(defaults: Record<string, number | string | undefined> = {}) {
  return Object.entries(defaults).map(([key, value]) => ({
    key,
    label: key,
    description: '',
    unit: '',
    min: 0,
    max: 999999,
    step: 1,
    defaultValue: Number(value ?? 0),
  }))
}

const titleMap = {
  scene: '新增场景',
  sense: '新增感知任务',
  control: '新增控制任务',
} as const

const senseTaskTypeOptions = computed(() =>
  senseDraftView.value?.options.taskTypes.length
    ? senseDraftView.value.options.taskTypes
    : senseDraftTaskTypeOptions.value.length
      ? senseDraftTaskTypeOptions.value
      : store.senseTaskTypeOptions,
)
const controlTaskTypeOptions = computed(() =>
  controlDraftView.value?.options.taskTypes.length
    ? controlDraftView.value.options.taskTypes
    : controlDraftTaskTypeOptions.value.length
      ? controlDraftTaskTypeOptions.value
      : store.controlTaskTypeOptions,
)
const senseAlgoOptions = computed<AlgoEntry[]>(() =>
  senseDraftView.value?.options.algorithms.length
    ? senseDraftView.value.options.algorithms
    : senseDraftAlgorithmOptions.value.length
      ? senseDraftAlgorithmOptions.value
      : store.algoEntries.filter((entry) => entry.domain === 'sense'),
)
const controlAlgoOptions = computed<AlgoEntry[]>(() =>
  controlDraftView.value?.options.algorithms.length
    ? controlDraftView.value.options.algorithms
    : controlDraftAlgorithmOptions.value.length
      ? controlDraftAlgorithmOptions.value
      : store.algoEntries.filter((entry) => entry.domain === 'control'),
)

const selectedSenseAlgo = computed(
  () => senseAlgoOptions.value.find((entry) => entry.key === senseDraft.value.algoKey) ?? selectedSenseDraftAlgo.value,
)

const selectedControlAlgo = computed(
  () => controlAlgoOptions.value.find((entry) => entry.key === controlDraft.value.algoKey) ?? null,
)

const sceneDeviceSummary = computed(() => {
  if (adapterSceneDraftView.value?.summary.device) return adapterSceneDraftView.value.summary.device
  if (tempDevices.value.length) return `已加入 ${tempDevices.value.length} 个设备`
  return deviceDraft.value.name.trim() ? `待加入：${deviceDraft.value.name.trim()}` : '未加入设备'
})

const senseAlgoSummary = computed(() => senseDraftView.value?.summary.algorithm ?? selectedSenseAlgo.value?.name ?? '未选择算法')
const selectedSenseScene = computed(() => {
  if (
    typeof senseDraft.value.sceneId === 'number' &&
    (senseDraft.value.sceneBinding === 'select' || senseDraft.value.sceneId !== store.activeScene?.id)
  ) {
    return store.scenes.find((scene) => scene.id === senseDraft.value.sceneId) ?? null
  }

  return store.activeScene
})
const senseSceneSummary = computed(() => {
  const scene = selectedSenseScene.value
  if (!scene) return '未选择感知场景'
  return scene.name
})
const selectedSenseSceneDataSources = computed<SceneDataSource[]>(() => {
  const scene = selectedSenseScene.value
  if (!scene) return []
  if (activeSceneContext.value?.scene.id === scene.id) {
    return activeSceneContext.value.dataSources ?? []
  }
  return scene.dataSources ?? []
})
const selectedSenseSceneDevices = computed(() => {
  const scene = selectedSenseScene.value
  if (!scene) return []
  if (activeSceneContext.value?.scene.id === scene.id) {
    return activeSceneContext.value.devices ?? []
  }
  return scene.devices ?? []
})
const senseDataSourceOptions = computed(() => {
  if (senseDraftView.value?.options.dataSources.length) return senseDraftView.value.options.dataSources
  if (senseDraftDataSourceOptions.value.length) return senseDraftDataSourceOptions.value
  const backendSources = selectedSenseSceneDataSources.value
    .filter((source) => !source.config?.hidden)
    .map((source) => ({
      value: source.id || source.name,
      label: source.name || source.id || '场景数据源',
      detail: source.endpoint || source.sourceType,
    }))
  const deviceSources = selectedSenseSceneDevices.value
    .map((device) => {
      const dataConfig = String(device.dataConfig ?? '').trim()
      const endpoint = String(device.endpoint ?? '').trim()
      if (!dataConfig && !endpoint) return null
      const label = dataConfig || endpoint
      return {
        value: device.id || label,
        label,
        detail: device.name ? `${device.name} 绑定数据` : '设备绑定数据',
      }
    })
    .filter((item): item is { value: string; label: string; detail: string } => !!item)
  if (backendSources.length || deviceSources.length) return [...backendSources, ...deviceSources]
  return store.senseTaskDataSourceOptions.map((item) => ({
    value: item.label,
    label: item.label,
    detail: '本地默认',
  }))
})
const senseDataSummary = computed(() => {
  const option = senseDataSourceOptions.value.find((item) => item.label === senseDraft.value.dataSource)
  if (option) return option.detail ? `${option.label} · ${option.detail}` : option.label
  return senseDraft.value.dataSource || '未选择数据'
})
const senseDeviceGroups = computed(() => {
  const groups = senseDraftView.value?.options.deviceGroups.length
    ? senseDraftView.value.options.deviceGroups
    : (() => {
        const scene = selectedSenseScene.value
        const runtime = senseDraftRuntime.value ?? (scene ? store.sensorSceneRuntimes[scene.id] : null)
        return runtime?.deviceGroups ?? []
      })()
  return groups
    .filter((group) => ['roadside-camera', 'radar', 'drone', 'sumo-traci'].includes(group.key))
    .map((group) => ({
      ...group,
      devices: group.devices.filter((device) => !isObuDeviceLabel(`${device.type ?? ''} ${device.name ?? ''} ${device.proto ?? ''}`)),
    }))
})
const selectedSenseDeviceSummary = computed(() => {
  const selectedIds = new Set(senseDraft.value.deviceIds.map((item) => String(item)))
  if (!selectedIds.size) return ''
  const names = senseDeviceGroups.value
    .flatMap((group) => group.devices)
    .filter((device) => selectedIds.has(String(device.id)) || selectedIds.has(String(device.name)))
    .map((device) => String(device.name || device.id || '').trim())
    .filter(Boolean)
  return names.join('、')
})
const senseDataSourceCheck = computed(() => senseDraftBinding.value?.dataSourceCheck ?? null)
const senseDataSourceCheckSummary = computed(() => {
  const check = senseDataSourceCheck.value
  if (!check) return senseDraftView.value?.summary.dataSourceCheck ?? `${senseDataSummary.value} · 校验中`
  if (check.issue) return check.issue
  return senseDraftView.value?.summary.dataSourceCheck ?? `${check.sourceName || senseDraft.value.dataSource} · ${check.detail || '已登记'}`
})

type DragState = {
  x: number
  y: number
  pointerId: number | null
  cleanup: () => void
  clamp: () => void
}

const dialogDragStates = new WeakMap<HTMLElement, DragState>()
let dialogZIndex = 40

const vDraggableDialog: Directive<HTMLElement, string> = {
  mounted(element, binding) {
    const handleSelector = binding.value || '.modal-card-head'
    const handle = element.querySelector<HTMLElement>(handleSelector)
    if (!handle) return
    let x = 0
    let y = 0
    let pointerId: number | null = null
    let startClientX = 0
    let startClientY = 0
    let startX = 0
    let startY = 0
    let startRect: DOMRect | null = null
    const safeMargin = 12

    const apply = () => {
      element.style.transform = `translate3d(${x}px, ${y}px, 0)`
    }
    const clamp = () => {
      const rect = element.getBoundingClientRect()
      if (rect.width >= window.innerWidth - safeMargin * 2) x += safeMargin - rect.left
      else if (rect.left < safeMargin) x += safeMargin - rect.left
      else if (rect.right > window.innerWidth - safeMargin) x -= rect.right - (window.innerWidth - safeMargin)
      if (rect.height >= window.innerHeight - safeMargin * 2) y += safeMargin - rect.top
      else if (rect.top < safeMargin) y += safeMargin - rect.top
      else if (rect.bottom > window.innerHeight - safeMargin) y -= rect.bottom - (window.innerHeight - safeMargin)
      apply()
    }
    const stop = (event?: PointerEvent) => {
      if (pointerId === null) return
      if (event && event.pointerId !== pointerId) return
      if (handle.hasPointerCapture(pointerId)) handle.releasePointerCapture(pointerId)
      pointerId = null
      startRect = null
      handle.classList.remove('dragging')
    }
    const move = (event: PointerEvent) => {
      if (pointerId !== event.pointerId || !startRect) return
      const rawDx = event.clientX - startClientX
      const rawDy = event.clientY - startClientY
      const dx = Math.min(
        window.innerWidth - safeMargin - startRect.right,
        Math.max(safeMargin - startRect.left, rawDx),
      )
      const dy = Math.min(
        window.innerHeight - safeMargin - startRect.bottom,
        Math.max(safeMargin - startRect.top, rawDy),
      )
      x = startX + dx
      y = startY + dy
      apply()
    }
    const start = (event: PointerEvent) => {
      if (event.button !== 0) return
      const target = event.target as HTMLElement
      if (target.closest('button, input, select, textarea, a, [data-no-dialog-drag]')) return
      pointerId = event.pointerId
      startClientX = event.clientX
      startClientY = event.clientY
      startX = x
      startY = y
      startRect = element.getBoundingClientRect()
      element.style.zIndex = String(++dialogZIndex)
      handle.setPointerCapture(pointerId)
      handle.classList.add('dragging')
      event.preventDefault()
    }
    const raise = () => {
      element.style.zIndex = String(++dialogZIndex)
    }
    handle.addEventListener('pointerdown', start)
    handle.addEventListener('pointermove', move)
    handle.addEventListener('pointerup', stop)
    handle.addEventListener('pointercancel', stop)
    element.addEventListener('pointerdown', raise, { capture: true })
    window.addEventListener('resize', clamp)
    dialogDragStates.set(element, {
      x,
      y,
      pointerId,
      clamp,
      cleanup: () => {
        handle.removeEventListener('pointerdown', start)
        handle.removeEventListener('pointermove', move)
        handle.removeEventListener('pointerup', stop)
        handle.removeEventListener('pointercancel', stop)
        element.removeEventListener('pointerdown', raise, { capture: true })
        window.removeEventListener('resize', clamp)
      },
    })
  },
  unmounted(element) {
    dialogDragStates.get(element)?.cleanup()
    dialogDragStates.delete(element)
  },
}
const senseDraftCheckSummary = computed(() => {
  if (store.workspaceMode !== 'remote') return selectedSenseDeviceSummary.value
  if (senseDraftRuntimeError.value) return senseDraftRuntimeError.value
  if (!senseDraftBinding.value) return senseDraftView.value?.summary.check ?? `${senseSceneSummary.value} · 感知输入校验中`
  return senseDraftView.value?.summary.check ?? senseDraftBinding.value.checkSummary ?? (senseDraftBinding.value.runnable ? '感知输入可运行' : '感知输入不可运行')
})
const controlAlgoSummary = computed(() => controlDraftView.value?.summary.algorithm ?? selectedControlAlgo.value?.name ?? '未选择算法')
const controlParameterPresets = computed(() =>
  controlDraftView.value?.options.parameterPresets.length
    ? controlDraftView.value.options.parameterPresets
    : controlDraftParameterPresets.value.length
      ? controlDraftParameterPresets.value
      : [],
)
const selectedControlParameterPreset = computed(
  () => controlParameterPresets.value.find((item) => item.label === controlDraft.value.paramPreset) ?? null,
)
const activeControlParameterFields = computed(() => {
  const fields = controlDraftView.value?.options.parameterFields.length
    ? controlDraftView.value.options.parameterFields
    : controlDraftParameterFields.value
  if (fields.length) return fields
  return buildControlParameterFieldFallbacks(selectedControlParameterPreset.value?.defaults ?? controlDraft.value.parameterValues)
})
const controlParameterSummary = computed(() => {
  if (controlDraftView.value?.summary.parameter) return controlDraftView.value.summary.parameter
  if (selectedControlParameterPreset.value?.description) return selectedControlParameterPreset.value.description
  if (selectedControlParameterPreset.value?.label) return selectedControlParameterPreset.value.label
  const values = Object.entries(controlDraft.value.parameterValues)
    .slice(0, 3)
    .map(([key, value]) => `${key} ${value}`)
    .join(' · ')
  return values || '未配置控制参数'
})
const selectedControlScene = computed(() => {
  if (typeof controlDraft.value.sceneId === 'number') {
    return store.scenes.find((scene) => scene.id === controlDraft.value.sceneId) ?? null
  }
  return controlDraft.value.sceneBinding === 'select' ? null : store.activeScene
})
const controlSceneSummary = computed(() => {
  const scene = selectedControlScene.value
  if (!scene) return '未选择控制场景'
  return scene.name
})
const controlDraftCheckSummary = computed(() => {
  if (!selectedControlScene.value) return '请选择控制场景'
  if (store.workspaceMode !== 'remote') return controlSceneSummary.value
  if (controlDraftRuntimeError.value) return controlDraftRuntimeError.value
  if (!controlDraftBinding.value) return controlDraftView.value?.summary.check ?? `${controlSceneSummary.value} · 控制输入校验中`
  return (
    controlDraftView.value?.summary.check ??
    controlDraftBinding.value.checkSummary ??
    (controlDraftBinding.value.runnable ? '控制任务可运行' : controlDraftBinding.value.issue || '控制任务不可运行')
  )
})
const fallbackControlTargetOptions = computed(() => {
  const scene = selectedControlScene.value
  if (!scene) return []
  const context = activeSceneContext.value?.scene.id === scene.id ? activeSceneContext.value : null
  const spatialTargets = (context?.spatialBindings ?? scene.spatialBindings ?? [])
    .filter((binding) => ['signal', 'device'].includes(binding.targetType))
    .map((binding) => ({
      value: binding.id || binding.targetId,
      type: 'spatialBinding',
      label: binding.label || binding.targetId,
      detail: `${binding.targetType} · ${binding.roadnetElementType}`,
    }))
  const deviceTargets = scene.devices
    .filter((device) => (device.capabilities ?? []).includes('signal_control'))
    .map((device) => ({
      value: device.id || device.endpoint || device.name,
      type: 'device',
      label: device.name,
      detail: device.endpoint || device.proto,
    }))
  return [...spatialTargets, ...deviceTargets].filter((item) => item.value)
})
const controlTargetOptions = computed(() =>
  controlDraftView.value?.options.targets.length
    ? controlDraftView.value.options.targets
    : controlDraftTargetOptions.value.length
      ? controlDraftTargetOptions.value
      : fallbackControlTargetOptions.value,
)
const sceneDeviceDataOptions = [
  { value: 'offline', label: '离线数据' },
  { value: 'online', label: '在线数据' },
]
const sceneDraftCheckSummary = computed(() => {
  if (sceneDraftValidationError.value) return sceneDraftValidationError.value
  if (adapterSceneDraftView.value?.summary.check) return adapterSceneDraftView.value.summary.check
  if (!sceneDraftValidation.value) return '接入配置校验中'
  if (sceneDraftValidation.value.issue) return sceneDraftValidation.value.issue
  return sceneDraftValidation.value.canSave ? '接入配置可保存' : '接入配置不可保存'
})
const sumoPrimaryScenario = computed(() => {
  return sceneDraft.value.sumoSummary?.primaryScenario ?? null
})
const sumoManifestSummary = computed(() => {
  return sceneDraft.value.sumoSummary?.label ?? '未解析 SUMO 包'
})
const environmentSummary = computed(() => {
  const label = sceneDraft.value.environmentType === 'real' ? '真实环境' : '仿真环境'
  const detail =
    sceneDraft.value.environmentType === 'real'
      ? '使用真实 OBU、路侧设备和在线/离线数据源'
      : '使用 SUMO output 回放，左侧展示仿真地图与车辆'
  return `${label} · ${detail}`
})
const environmentOptions = [
  { value: 'real', label: '真实环境' },
  { value: 'simulation', label: '仿真环境' },
] as const
const canInspectSumo = computed(() => {
  if (sceneDraft.value.roadnetFormat !== 'sumo') return false
  if (sceneDraft.value.sumoImportMode === 'net-file') return false
  if (store.workspaceMode !== 'remote') {
    if (sceneDraft.value.sumoImportMode === 'package-path') return !!sceneDraft.value.sumoPackagePath.trim()
    if (sceneDraft.value.sumoImportMode === 'package-zip') return !!sceneDraft.value.sumoPackageFile
    return false
  }
  return !!sceneDraftValidation.value?.canSave
})

const canSaveSense = computed(
  () =>
    !!senseDraft.value.typeName &&
    (store.workspaceMode !== 'remote' ||
      (!senseDraftRuntimeError.value &&
        (senseDraftView.value?.canSave ?? (!!senseDraftBinding.value && (senseDraftBinding.value.canSave ?? senseDraftBinding.value.runnable))))),
)
const canSaveControl = computed(
  () =>
    !!controlDraft.value.typeName &&
    typeof controlDraft.value.sceneId === 'number' &&
    (store.workspaceMode !== 'remote' ||
      (!controlDraftRuntimeError.value &&
        (controlDraftView.value?.canSave ?? (!!controlDraftBinding.value && (controlDraftBinding.value.canSave ?? controlDraftBinding.value.runnable))))),
)
const saveDisabled = computed(
  () =>
    store.workspaceSaving ||
    (activeModal.value === 'scene' && !store.canSaveScene) ||
    (activeModal.value === 'sense' && !canSaveSense.value) ||
    (activeModal.value === 'control' && !canSaveControl.value),
)

const currentTitle = computed(() => (activeModal.value ? titleMap[activeModal.value] : ''))
const roadnetTypeValue = computed<'builtin' | SupportedRoadnetFormat>({
  get: () =>
    sceneDraft.value.roadnetSourceType === 'builtin' ? 'builtin' : sceneDraft.value.roadnetFormat,
  set: (value) => {
    if (value === 'builtin') {
      store.updateSceneDraft('roadnetSourceType', 'builtin')
      return
    }

    store.updateSceneDraft('roadnetSourceType', 'imported')
    store.updateSceneDraft('roadnetFormat', value)
  },
})

const selectedTempDevice = computed(() => tempDevices.value[selectedTempDeviceIndex.value] ?? tempDevices.value[0] ?? null)
const isObuDeviceDraft = computed(() => isObuDeviceLabel(deviceDraft.value.type) || isObuDeviceLabel(deviceDraft.value.name))
const deviceObuVehicleId = computed({
  get: () => extractObuVehicleId(deviceDraft.value.dataConfig),
  set: (value: string) => {
    const vehicleId = value.trim()
    deviceDraft.value.dataConfig = vehicleId ? `OBU车辆ID=${vehicleId} · 回放` : ''
    if (vehicleId && !deviceDraft.value.name.trim()) {
      deviceDraft.value.name = `${vehicleId} OBU`
    }
  },
})

function isObuDeviceLabel(value: string) {
  return /obu|车载/i.test(value)
}

function extractObuVehicleId(value: string | undefined) {
  return String(value ?? '').match(/v3_target_bus_\d+|target_bus_\d+/i)?.[0] ?? ''
}

function selectEnvironmentType(value: 'real' | 'simulation') {
  sceneDraft.value.environmentType = value
}

function ensureObuDeviceDefaults() {
  const vehicleId = extractObuVehicleId(deviceDraft.value.dataConfig) || sceneDraft.value.obuVehicleId.trim() || 'v3_target_bus_01'
  if (!deviceDraft.value.name.trim()) {
    deviceDraft.value.name = `${vehicleId} OBU`
  }
  if (!deviceDraft.value.vendor.trim()) {
    deviceDraft.value.vendor = 'OpenClaw'
  }
  if (!deviceDraft.value.proto.trim()) {
    deviceDraft.value.proto = 'V2X'
  }
  if (!deviceDraft.value.dataConfig.trim()) {
    deviceDraft.value.dataConfig = `OBU车辆ID=${vehicleId} · 回放`
  }
}

watch(activeModal, (modal) => {
  if (modal !== 'scene') {
    scenePopups.value = {
      data: false,
      deviceList: false,
      deviceDetail: false,
    }
  }

  if (modal !== 'sense' && modal !== 'control') {
    taskPopups.value = {
      senseAlgo: false,
      senseParam: false,
      senseScene: false,
      senseData: false,
      senseDevice: false,
      controlAlgo: false,
      controlParam: false,
      controlScene: false,
    }
  }
})

watch(
  () => [senseDraft.value.sceneBinding, senseDraft.value.sceneId],
  () => {
    senseDraft.value.deviceIds = []
  },
)

watch(
  () => sceneDraft.value.environmentType,
  (value) => {
    sceneDraft.value.perceptionSumoEnabled = value === 'simulation'
  },
  { immediate: true },
)

watch(
  () => deviceDraft.value.type,
  (type) => {
    if (isObuDeviceLabel(type)) {
      ensureObuDeviceDefaults()
      return
    }
    if (/OBU车辆ID=/i.test(deviceDraft.value.dataConfig)) {
      deviceDraft.value.dataConfig = ''
    }
  },
)

watch(
  selectedSenseScene,
  (scene) => {
    applySenseDataSourceDefault()
    if (scene && store.workspaceMode === 'remote') {
      void store.refreshSceneContext(scene.id)
      void store.refreshSensorSceneRuntime(scene.id)
      store.scheduleSenseDraftViewRefresh(scene.id)
    }
  },
  { immediate: true },
)

watch(
  controlTargetOptions,
  () => {
    if (controlDraft.value.controlTargetId && controlTargetOptions.value.some((item) => item.value === controlDraft.value.controlTargetId)) {
      return
    }
    const target = controlTargetOptions.value[0]
    controlDraft.value.controlTargetId = target?.value ?? ''
    controlDraft.value.controlTargetType = target?.type ?? ''
  },
  { immediate: true },
)

watch(
  controlAlgoOptions,
  () => {
    if (controlDraft.value.algoKey && controlAlgoOptions.value.some((item) => item.key === controlDraft.value.algoKey)) {
      return
    }
    controlDraft.value.algoKey = controlAlgoOptions.value[0]?.key ?? ''
  },
  { immediate: true },
)

watch(
  controlTaskTypeOptions,
  () => {
    if (controlDraft.value.typeName && controlTaskTypeOptions.value.some((item) => item.label === controlDraft.value.typeName)) {
      return
    }
    controlDraft.value.typeName = controlTaskTypeOptions.value[0]?.label ?? ''
  },
  { immediate: true },
)

watch(
  selectedControlParameterPreset,
  (preset) => {
    if (!preset) return
    if (controlDraft.value.paramPreset !== preset.label) {
      controlDraft.value.paramPreset = preset.label
    }
    if (Object.keys(controlDraft.value.parameterValues).length) return
    controlDraft.value.parameterValues = { ...preset.defaults }
  },
  { immediate: true },
)

watch(
  () => [controlDraft.value.algoKey, controlParameterPresets.value.map((item) => item.label).join('|')],
  () => {
    if (!controlParameterPresets.value.length) return
    const selected = controlParameterPresets.value.find((item) => item.label === controlDraft.value.paramPreset)
    if (selected) return
    const first = controlParameterPresets.value[0]
    controlDraft.value.paramPreset = first.label
    controlDraft.value.parameterValues = { ...first.defaults }
  },
  { immediate: true },
)

watch(
  () => controlDraft.value.controlTargetId,
  (targetId) => {
    const target = controlTargetOptions.value.find((item) => item.value === targetId)
    controlDraft.value.controlTargetType = target?.type ?? ''
  },
)

watch(
  senseDataSourceOptions,
  () => {
    applySenseDataSourceDefault()
  },
)

watch(
  () => [senseDraft.value.algoKey, senseDraft.value.typeName],
  () => {
    const scene = selectedSenseScene.value
    if (scene && store.workspaceMode === 'remote') {
      store.scheduleSenseDraftViewRefresh(scene.id)
    }
  },
  { immediate: true },
)

watch(
  () => senseDraft.value.paramPreset,
  () => {
    store.applySenseParameterPresetDefaults()
  },
)

watch(
  () => [...senseDraft.value.deviceIds],
  () => {
    const scene = selectedSenseScene.value
    if (scene && store.workspaceMode === 'remote') {
      store.scheduleSenseDraftViewRefresh(scene.id)
    }
  },
)

watch(
  () => senseDraft.value.dataSource,
  () => {
    const scene = selectedSenseScene.value
    if (scene && store.workspaceMode === 'remote') {
      store.scheduleSenseDraftViewRefresh(scene.id)
    }
  },
)

function updateSenseParameterValue(key: string, value: string) {
  store.updateSenseParameterValue(key, value)
}

function updateControlParameterValue(key: string, value: string) {
  store.updateControlParameterValue(key, value)
}

function applySenseDataSourceDefault() {
  if (senseDataSourceOptions.value.some((item) => item.label === senseDraft.value.dataSource)) return
  senseDraft.value.dataSource = senseDataSourceOptions.value[0]?.label ?? ''
}

function onOverlayClick(event: MouseEvent) {
  if (event.target === event.currentTarget) {
    store.closeModal()
  }
}

function onRoadnetFileChange(event: Event) {
  const input = event.target as HTMLInputElement | null
  const file = input?.files?.[0] ?? null
  store.setSceneDraftRoadnetFile(file)
}

function onSumoPackageFileChange(event: Event) {
  const input = event.target as HTMLInputElement | null
  const file = input?.files?.[0] ?? null
  store.setSceneDraftSumoPackageFile(file)
}

function clearSelectedFile() {
  if (roadnetFileInputRef.value) {
    roadnetFileInputRef.value.value = ''
  }
  store.clearSceneDraftRoadnetFile()
}

function pickRoadnetFile() {
  roadnetFileInputRef.value?.click()
}

function clearSumoPackageFile() {
  if (sumoPackageInputRef.value) {
    sumoPackageInputRef.value.value = ''
  }
  store.clearSceneDraftSumoPackageFile()
}

function pickSumoPackageFile() {
  sumoPackageInputRef.value?.click()
}

function inspectSumoPackageDraft() {
  if (!canInspectSumo.value) return
  void store.inspectSceneDraftSumoPackage()
}

function inferDeviceDataMode(value: string | undefined) {
  return String(value ?? '').includes('在线') ? 'online' : 'offline'
}

function setDeviceDataMode(mode: 'offline' | 'online') {
  activeDeviceDataMode.value = mode
  deviceDraft.value.dataConfig = mode === 'online' ? onlineDataName.value : offlineDataName.value
}

function onDeviceDataModeChange(event: Event) {
  const value = (event.target as HTMLSelectElement | null)?.value ?? ''
  activeDeviceDataMode.value = inferDeviceDataMode(value)
  deviceDraft.value.dataConfig = value
}

function applyOfflineData() {
  const name = offlineDataName.value.trim() || '离线数据'
  const path = offlineDataPath.value.trim()
  activeDeviceDataMode.value = 'offline'
  deviceDraft.value.dataConfig = path ? `${name} · ${path}` : name
}

function applyOnlineData() {
  const name = onlineDataName.value.trim() || '在线数据'
  const address = onlineDataAddress.value.trim()
  activeDeviceDataMode.value = 'online'
  deviceDraft.value.dataConfig = address ? `${name} · ${address}` : name
}

function applySelectedDeviceData() {
  if (activeDeviceDataMode.value === 'online') {
    applyOnlineData()
  } else {
    applyOfflineData()
  }
}

async function addTempDevice() {
  if (isObuDeviceDraft.value) {
    ensureObuDeviceDefaults()
  }
  if (!(await store.addTempDevice())) return
  selectedTempDeviceIndex.value = Math.max(tempDevices.value.length - 1, 0)
  scenePopups.value = {
    ...scenePopups.value,
    deviceList: true,
  }
  if (isObuDeviceDraft.value) {
    ensureObuDeviceDefaults()
  }
}

function removeTempDevice(index: number) {
  store.removeTempDevice(index)
  selectedTempDeviceIndex.value = Math.max(Math.min(selectedTempDeviceIndex.value, tempDevices.value.length - 1), 0)
}

async function checkTempDeviceConnection(index: number) {
  const device = tempDevices.value[index]
  if (!device) return
  const endpoint = (device.endpoint ?? '').trim()
  if (!endpoint) {
    store.showNotice('请先填写设备地址', 'error')
    return
  }

  checkingDeviceIndexes.value = {
    ...checkingDeviceIndexes.value,
    [index]: true,
  }

  try {
    const result = await store.checkTempDevice(index)
    if (result) store.showNotice(result.check.message, result.check.ok ? 'success' : 'error')
  } catch (error) {
    store.showNotice(error instanceof Error ? error.message : '设备检查失败', 'error')
  } finally {
    checkingDeviceIndexes.value = {
      ...checkingDeviceIndexes.value,
      [index]: false,
    }
  }
}

function getDeviceConnectionLabel(status: string | undefined) {
  if (status === '已连接') return '连接成功'
  if (status === '检查中') return '检查中'
  if (status === '异常') return '连接失败'
  if (status === '无法验证') return '无法验证'
  return '待检查'
}

function getDeviceConnectionTone(status: string | undefined) {
  if (status === '已连接') return 'ok'
  if (status === '检查中') return 'checking'
  if (status === '异常') return 'fail'
  if (status === '无法验证') return 'warn'
  return 'pending'
}

function openSceneDataPopup() {
  activeDeviceDataMode.value = inferDeviceDataMode(deviceDraft.value.dataConfig)
  scenePopups.value = {
    ...scenePopups.value,
    data: true,
  }
}

function openSceneDeviceListPopup() {
  scenePopups.value = {
    ...scenePopups.value,
    deviceList: true,
  }
}

function openSceneDeviceDetail(index: number) {
  selectedTempDeviceIndex.value = index
  scenePopups.value = {
    ...scenePopups.value,
    deviceList: true,
    deviceDetail: true,
  }
}

function closeScenePopup(key: keyof typeof scenePopups.value) {
  if (key === 'deviceList') {
    scenePopups.value = {
      ...scenePopups.value,
      deviceList: false,
      deviceDetail: false,
    }
    return
  }

  scenePopups.value = {
    ...scenePopups.value,
    [key]: false,
  }
}

function openTaskPopup(key: keyof typeof taskPopups.value) {
  const blankPopups = {
    senseAlgo: false,
    senseParam: false,
    senseScene: false,
    senseData: false,
    senseDevice: false,
    controlAlgo: false,
    controlParam: false,
    controlScene: false,
  }

  taskPopups.value = {
    ...blankPopups,
    [key]: true,
  }
}

function closeTaskPopup(key: keyof typeof taskPopups.value) {
  taskPopups.value = {
    ...taskPopups.value,
    [key]: false,
  }
}

function toggleSenseDevice(deviceId: string) {
  const selected = new Set(senseDraft.value.deviceIds)
  if (selected.has(deviceId)) {
    selected.delete(deviceId)
  } else {
    selected.add(deviceId)
  }
  senseDraft.value.deviceIds = [...selected]
}

async function save() {
  if (activeModal.value === 'scene') {
    await store.addScene()
    return
  }

  if (activeModal.value === 'sense') {
    await store.addTask('sense')
    return
  }

  if (activeModal.value === 'control') {
    await store.addTask('control')
  }
}
</script>

<template>
  <div v-if="activeModal" class="modal-overlay show" @click="onOverlayClick">
    <section
      v-draggable-dialog="'.modal-card-head'"
      class="modal-card"
      :class="{
        'scene-modal-card': activeModal === 'scene',
        'sense-modal-card': activeModal === 'sense',
        'control-modal-card': activeModal === 'control',
      }"
      role="dialog"
      aria-modal="true"
      :aria-label="currentTitle"
    >
      <header class="modal-card-head">
        <strong>{{ currentTitle }}</strong>
        <button class="modal-close-btn" type="button" aria-label="关闭弹窗" @click="store.closeModal()">×</button>
      </header>

      <div class="modal-card-body">
        <template v-if="activeModal === 'scene'">
          <div class="scene-access-modal">
            <div class="scene-access-main">
              <label class="scene-form-row">
                <span>场景名称:</span>
                <input v-model="sceneDraft.name" class="scene-form-control" type="text" placeholder="请输入场景名称" />
              </label>

              <section class="scene-form-section">
                <div class="scene-form-section-title">导入路网</div>
                <label class="scene-form-row">
                  <span>路网类型</span>
                  <select v-model="roadnetTypeValue" class="scene-form-control">
                    <option value="builtin">使用已有路网</option>
                    <option v-for="item in store.sceneRoadnetFormatOptions" :key="item.value" :value="item.value">
                      {{ item.label }}
                    </option>
                  </select>
                </label>

                <label v-if="sceneDraft.roadnetSourceType === 'builtin'" class="scene-form-row">
                  <span>文件位置</span>
                  <select
                    :value="sceneDraft.builtinRoadnetId"
                    class="scene-form-control"
                    @change="
                      store.updateSceneDraft(
                        'builtinRoadnetId',
                        ($event.target as HTMLSelectElement).value as typeof sceneDraft.builtinRoadnetId,
                      )
                    "
                  >
                    <option v-for="item in store.sceneRoadnetOptions" :key="item.key" :value="item.key">
                      {{ item.label }}
                    </option>
                  </select>
                </label>

                <template v-else-if="sceneDraft.roadnetFormat === 'sumo'">
                  <label class="scene-form-row">
                    <span>接入方式</span>
                    <select
                      :value="sceneDraft.sumoImportMode"
                      class="scene-form-control"
                      @change="
                        store.updateSceneDraftSumoImportMode(
                          ($event.target as HTMLSelectElement).value as typeof sceneDraft.sumoImportMode,
                        )
                      "
                    >
                      <option value="package-path">服务器目录</option>
                      <option value="package-zip">上传 zip</option>
                      <option value="net-file">单 net.xml</option>
                    </select>
                  </label>

                  <label v-if="sceneDraft.sumoImportMode === 'package-path'" class="scene-form-row">
                    <span>包路径</span>
                    <input
                      v-model="sceneDraft.sumoPackagePath"
                      class="scene-form-control"
                      type="text"
                      placeholder="D:\Research\... 或 /data/ClawTLC/..."
                    />
                  </label>

                  <div v-else-if="sceneDraft.sumoImportMode === 'package-zip'" class="scene-form-row">
                    <span>zip 文件</span>
                    <div class="scene-file-picker">
                      <button class="scene-form-control scene-file-btn" type="button" @click="pickSumoPackageFile">
                        {{ sceneDraft.sumoPackageFileName || '选择 SUMO zip' }}
                      </button>
                      <button
                        v-if="sceneDraft.sumoPackageFileName"
                        class="scene-mini-btn ghost"
                        type="button"
                        @click="clearSumoPackageFile"
                      >
                        清空
                      </button>
                    </div>
                  </div>

                  <div v-else class="scene-form-row">
                    <span>net.xml</span>
                    <div class="scene-file-picker">
                      <button class="scene-form-control scene-file-btn" type="button" @click="pickRoadnetFile">
                        {{ sceneDraft.roadnetFileName || '选择 .net.xml' }}
                      </button>
                      <button
                        v-if="sceneDraft.roadnetFileName"
                        class="scene-mini-btn ghost"
                        type="button"
                        @click="clearSelectedFile"
                      >
                        清空
                      </button>
                    </div>
                  </div>

                  <div v-if="sceneDraft.sumoImportMode !== 'net-file'" class="sumo-inspect-card">
                    <div>
                      <strong>{{ sumoManifestSummary }}</strong>
                      <span v-if="sumoPrimaryScenario">
                        {{ sumoPrimaryScenario.name }} · {{ sumoPrimaryScenario.time.begin }}-{{ sumoPrimaryScenario.time.end || '结束' }}s
                      </span>
                      <span v-else>解析后自动生成场景路网、数据源和 TraCI 契约</span>
                    </div>
                    <button class="scene-mini-btn success" type="button" :disabled="!canInspectSumo" @click="inspectSumoPackageDraft">
                      解析
                    </button>
                  </div>

                  <div v-if="sceneDraft.sumoSummary?.metrics?.length" class="sumo-metric-grid">
                    <div v-for="metric in sceneDraft.sumoSummary.metrics" :key="metric.key">
                      <span>{{ metric.label }}</span>
                      <strong>{{ metric.value }}</strong>
                    </div>
                  </div>
                </template>

                <div v-else class="scene-form-row">
                  <span>文件位置</span>
                  <div class="scene-file-picker">
                    <button class="scene-form-control scene-file-btn" type="button" @click="pickRoadnetFile">
                      {{ sceneDraft.roadnetFileName || '选择文件' }}
                    </button>
                    <button
                      v-if="sceneDraft.roadnetFileName"
                      class="scene-mini-btn ghost"
                      type="button"
                      @click="clearSelectedFile"
                    >
                      清空
                    </button>
                  </div>
                </div>

                <label v-if="sceneDraft.roadnetSourceType === 'imported' && sceneDraft.roadnetFormat !== 'sumo'" class="scene-form-row">
                  <span>坐标模式</span>
                  <select
                    :value="sceneDraft.coordinateMode"
                    class="scene-form-control"
                    @change="
                      store.updateSceneDraft(
                        'coordinateMode',
                        ($event.target as HTMLSelectElement).value as typeof sceneDraft.coordinateMode,
                      )
                    "
                  >
                    <option value="auto">自动识别</option>
                    <option value="wgs84">WGS84 经纬度</option>
                    <option value="local">局部工程坐标</option>
                  </select>
                </label>
                <label
                  v-if="sceneDraft.roadnetSourceType === 'imported' && sceneDraft.roadnetFormat !== 'sumo' && sceneDraft.coordinateMode === 'wgs84'"
                  class="scene-form-row"
                >
                  <span>源坐标系</span>
                  <input
                    :value="sceneDraft.sourceCrs"
                    class="scene-form-control"
                    type="text"
                    placeholder="EPSG:4326"
                    @input="store.updateSceneDraft('sourceCrs', ($event.target as HTMLInputElement).value)"
                  />
                </label>

                <input
                  ref="roadnetFileInputRef"
                  class="scene-hidden-file"
                  type="file"
                  :accept="store.availableRoadnetAccept"
                  @change="onRoadnetFileChange"
                />
                <input
                  ref="sumoPackageInputRef"
                  class="scene-hidden-file"
                  type="file"
                  accept=".zip,application/zip,application/x-zip-compressed"
                  @change="onSumoPackageFileChange"
                />
                <div class="scene-adapter-summary">{{ sceneDraftCheckSummary }}</div>
              </section>

              <section class="scene-form-section">
                <div class="scene-form-section-title">运行环境配置</div>
                <label class="scene-form-row">
                  <span>环境类型</span>
                  <div class="scene-checklist-toggle" role="group" aria-label="环境类型">
                    <label
                      v-for="option in environmentOptions"
                      :key="option.value"
                      class="scene-check-option"
                      :class="{ active: sceneDraft.environmentType === option.value }"
                    >
                      <input
                        type="checkbox"
                        :checked="sceneDraft.environmentType === option.value"
                        @change="selectEnvironmentType(option.value)"
                      />
                      <span>{{ option.label }}</span>
                    </label>
                  </div>
                </label>
                <div class="scene-adapter-summary">{{ environmentSummary }}</div>
              </section>

              <section class="scene-form-section">
                <div class="scene-form-section-title">场景设备配置</div>
                <div class="scene-form-row">
                  <span>设备列表</span>
                  <div class="task-config-entry">
                    <strong>{{ sceneDeviceSummary }}</strong>
                    <button class="scene-subtle-btn" type="button" @click="openSceneDeviceListPopup">
                      新增设备
                    </button>
                  </div>
                </div>
              </section>

              <section class="scene-form-section">
                <div class="scene-form-section-title">空间绑定</div>
                <div class="scene-adapter-summary">
                  保存场景后可在场景详情中把设备、数据源、信号机、站点或区段绑定到路网元素。
                </div>
              </section>
            </div>
          </div>
        </template>

        <template v-else-if="activeModal === 'sense'">
          <div class="sense-task-modal-form">
            <label class="sense-modal-row">
              <span>任务类型</span>
              <select v-model="senseDraft.typeName" class="sense-modal-control">
                <option value="">请选择…</option>
                <option v-for="item in senseTaskTypeOptions" :key="item.value" :value="item.label">
                  {{ item.label }}
                </option>
              </select>
            </label>

            <label class="sense-modal-row">
              <span>感知算法</span>
              <div class="task-config-entry">
                <strong>{{ senseAlgoSummary }}</strong>
                <button class="scene-subtle-btn" type="button" @click="openTaskPopup('senseAlgo')">配置</button>
              </div>
            </label>

            <label class="sense-modal-row">
              <span>感知参数</span>
              <div class="task-config-entry">
                <strong>{{ senseDraft.paramPreset }}</strong>
                <button class="scene-subtle-btn" type="button" @click="openTaskPopup('senseParam')">配置</button>
              </div>
            </label>

            <label class="sense-modal-row">
              <span>感知场景</span>
              <div class="task-config-entry">
                <strong>{{ senseSceneSummary }}</strong>
                <button class="scene-subtle-btn" type="button" @click="openTaskPopup('senseScene')">选择</button>
              </div>
            </label>

            <label class="sense-modal-row">
              <span>感知数据</span>
              <div class="task-config-entry">
                <strong>{{ senseDataSummary }}</strong>
                <button class="scene-subtle-btn" type="button" @click="openTaskPopup('senseData')">配置</button>
              </div>
            </label>

            <label class="sense-modal-row">
              <span>感知设备</span>
              <div class="task-config-entry">
                <strong>{{ selectedSenseDeviceSummary }}</strong>
                <button class="scene-subtle-btn" type="button" @click="openTaskPopup('senseDevice')">配置</button>
              </div>
            </label>
            <div class="scene-adapter-summary">{{ senseDraftCheckSummary }}</div>
          </div>
        </template>

        <template v-else-if="activeModal === 'control'">
          <div class="sense-task-modal-form">
            <label class="sense-modal-row">
              <span>任务类型</span>
              <select v-model="controlDraft.typeName" class="sense-modal-control">
                <option value="">请选择…</option>
                <option v-for="item in controlTaskTypeOptions" :key="item.value" :value="item.label">
                  {{ item.label }}
                </option>
              </select>
            </label>

            <label class="sense-modal-row">
              <span>控制算法</span>
              <div class="task-config-entry">
                <strong>{{ controlAlgoSummary }}</strong>
                <button class="scene-subtle-btn" type="button" @click="openTaskPopup('controlAlgo')">配置</button>
              </div>
            </label>

            <label class="sense-modal-row">
              <span>控制参数</span>
              <div class="task-config-entry">
                <strong>{{ controlParameterSummary }}</strong>
                <button class="scene-subtle-btn" type="button" @click="openTaskPopup('controlParam')">配置</button>
              </div>
            </label>

            <label class="sense-modal-row">
              <span>控制场景</span>
              <div class="task-config-entry">
                <strong>{{ controlSceneSummary }}</strong>
                <button class="scene-subtle-btn" type="button" @click="openTaskPopup('controlScene')">选择</button>
              </div>
            </label>
            <div class="scene-adapter-summary">{{ controlDraftCheckSummary }}</div>
          </div>
        </template>

        <div v-if="modalError" class="modal-error-banner">{{ modalError }}</div>
      </div>

      <footer class="modal-card-foot">
        <button class="modal-btn ghost" type="button" @click="store.closeModal()">取消</button>
        <button
          class="modal-btn primary"
          type="button"
          :disabled="saveDisabled"
          @click="save"
        >
          {{ store.workspaceSaving ? '保存中…' : '确认添加' }}
        </button>
      </footer>
    </section>

    <section
      v-if="activeModal === 'scene' && scenePopups.data"
      v-draggable-dialog="'.scene-pop-head'"
      class="scene-pop-card scene-submodal scene-data-pop"
      role="dialog"
      aria-label="数据设置弹窗"
    >
      <header class="scene-pop-head">
        <div class="scene-pop-title">数据设置弹窗</div>
        <button class="scene-submodal-close" data-no-dialog-drag type="button" aria-label="关闭数据设置" @click="closeScenePopup('data')">×</button>
      </header>
      <div class="scene-data-mode-tabs" role="radiogroup" aria-label="设备数据类型">
        <button
          class="scene-mini-btn"
          :class="{ ghost: activeDeviceDataMode !== 'offline' }"
          type="button"
          @click="setDeviceDataMode('offline')"
        >
          离线数据
        </button>
        <button
          class="scene-mini-btn"
          :class="{ ghost: activeDeviceDataMode !== 'online' }"
          type="button"
          @click="setDeviceDataMode('online')"
        >
          在线数据
        </button>
      </div>
      <template v-if="activeDeviceDataMode === 'offline'">
        <label class="scene-pop-row">
          <span>离线数据名称</span>
          <input v-model="offlineDataName" class="scene-form-control" type="text" />
        </label>
        <label class="scene-pop-row">
          <span>离线数据文件地址</span>
          <input v-model="offlineDataPath" class="scene-form-control" type="text" />
        </label>
      </template>
      <template v-else>
        <label class="scene-pop-row">
          <span>在线数据名称</span>
          <input v-model="onlineDataName" class="scene-form-control" type="text" />
        </label>
        <label class="scene-pop-row">
          <span>配置在线数据流地址</span>
          <input v-model="onlineDataAddress" class="scene-form-control" type="text" />
        </label>
      </template>
      <button class="scene-mini-btn" type="button" @click="applySelectedDeviceData">添加数据</button>
    </section>

    <section
      v-if="activeModal === 'scene' && scenePopups.deviceList"
      v-draggable-dialog="'.scene-pop-head'"
      class="scene-pop-card scene-submodal scene-device-list-pop"
      :class="{ 'scene-device-list-pop-stacked': scenePopups.data }"
      role="dialog"
      aria-label="设备列表"
    >
      <header class="scene-pop-head">
        <div class="scene-pop-title">设备列表</div>
        <button class="scene-submodal-close" data-no-dialog-drag type="button" aria-label="关闭设备列表" @click="closeScenePopup('deviceList')">×</button>
      </header>
      <div class="scene-device-rows">
        <article
          v-for="(device, index) in tempDevices"
          :key="`${device.name}-${index}`"
          class="scene-device-row"
          :class="{ active: selectedTempDeviceIndex === index }"
        >
          <button class="scene-device-name" type="button" @click="selectedTempDeviceIndex = index">
            设备{{ index + 1 }}
          </button>
          <span>{{ device.name }}</span>
          <b :class="getDeviceConnectionTone(device.status)">
            {{ getDeviceConnectionLabel(device.status) }}
          </b>
          <button class="scene-mini-btn ghost" type="button" @click="openSceneDeviceDetail(index)">查看</button>
        </article>
        <div v-if="!tempDevices.length" class="scene-empty-line">暂无设备</div>
      </div>

      <div class="scene-device-list-form">
        <label class="scene-form-row">
          <span>设备类型</span>
          <select v-model="deviceDraft.type" class="scene-form-control">
            <option v-for="item in store.sceneDeviceTypeOptions" :key="item.value" :value="item.label">
              {{ item.label }}
            </option>
          </select>
        </label>
        <label class="scene-form-row">
          <span>设备名称</span>
          <input v-model="deviceDraft.name" class="scene-form-control" type="text" placeholder="请输入设备名称" />
        </label>
        <label class="scene-form-row">
          <span>设备IP</span>
          <input
            v-model="deviceDraft.endpoint"
            class="scene-form-control"
            type="text"
            :placeholder="isObuDeviceDraft ? '真实 OBU IP / 仿真 OBU 标识' : '请输入设备IP'"
          />
        </label>
        <label v-if="isObuDeviceDraft" class="scene-form-row">
          <span>车辆ID</span>
          <input v-model="deviceObuVehicleId" class="scene-form-control" type="text" placeholder="例如 v3_target_bus_01" />
        </label>
        <label class="scene-form-row">
          <span>设备厂商</span>
          <input v-model="deviceDraft.vendor" class="scene-form-control" type="text" placeholder="请输入设备厂商" />
        </label>
        <label v-if="!isObuDeviceDraft" class="scene-form-row">
          <span>添加设备数据</span>
          <div class="scene-data-picker">
            <select
              v-model="deviceDraft.dataConfig"
              class="scene-form-control"
              @change="onDeviceDataModeChange"
            >
              <option value="">请选择</option>
              <option v-for="item in sceneDeviceDataOptions" :key="item.value" :value="item.label">
                {{ item.label }}
              </option>
            </select>
            <button class="scene-subtle-btn" type="button" @click="openSceneDataPopup">配置</button>
          </div>
        </label>
        <button class="scene-join-device" type="button" :disabled="!store.canAddDevice" @click="addTempDevice">
          加入设备
        </button>
      </div>
    </section>

    <section
      v-if="activeModal === 'scene' && scenePopups.deviceDetail && selectedTempDevice"
      v-draggable-dialog="'.scene-pop-head'"
      class="scene-pop-card scene-submodal scene-device-detail"
      role="dialog"
      aria-label="设备详情"
    >
      <header class="scene-pop-head">
        <div class="scene-pop-title">{{ selectedTempDevice.name }}</div>
        <button class="scene-submodal-close" data-no-dialog-drag type="button" aria-label="关闭设备详情" @click="closeScenePopup('deviceDetail')">×</button>
      </header>
      <div class="scene-detail-row"><span>设备类型</span><strong>{{ selectedTempDevice.type }}</strong></div>
      <div class="scene-detail-row"><span>设备名称</span><strong>{{ selectedTempDevice.name }}</strong></div>
      <div class="scene-detail-row"><span>设备IP</span><strong>{{ selectedTempDevice.endpoint || '-' }}</strong></div>
      <div class="scene-detail-row"><span>设备厂商</span><strong>{{ selectedTempDevice.vendor || '-' }}</strong></div>
      <div class="scene-detail-row"><span>使用数据类型</span><strong>{{ selectedTempDevice.dataConfig || '-' }}</strong></div>
      <div class="scene-detail-actions">
        <button
          class="scene-mini-btn success"
          type="button"
          :disabled="checkingDeviceIndexes[selectedTempDeviceIndex]"
          @click="checkTempDeviceConnection(selectedTempDeviceIndex)"
        >
          {{ checkingDeviceIndexes[selectedTempDeviceIndex] ? '检查中' : '检查连接' }}
        </button>
        <button class="scene-mini-btn danger" type="button" @click="removeTempDevice(selectedTempDeviceIndex)">
          删除设备
        </button>
      </div>
    </section>

    <section
      v-if="activeModal === 'sense' && taskPopups.senseAlgo"
      v-draggable-dialog="'.scene-pop-head'"
      class="scene-pop-card scene-submodal task-submodal task-submodal-primary"
      role="dialog"
      aria-label="感知算法配置"
    >
      <header class="scene-pop-head">
        <div class="scene-pop-title">感知算法配置</div>
        <button class="scene-submodal-close" data-no-dialog-drag type="button" aria-label="关闭感知算法配置" @click="closeTaskPopup('senseAlgo')">×</button>
      </header>
      <label class="scene-pop-row">
        <span>算法选择</span>
        <select v-model="senseDraft.algoKey" class="scene-form-control">
          <option value="">请选择…</option>
          <option v-for="item in senseAlgoOptions" :key="item.key" :value="item.key">
            {{ item.name }}
          </option>
        </select>
      </label>
      <div v-if="selectedSenseAlgo" class="task-pop-summary">
        <strong>{{ selectedSenseAlgo.name }}</strong>
        <span>输入：{{ selectedSenseAlgo.input }}</span>
        <span>输出：{{ selectedSenseAlgo.output }}</span>
        <span>指标：{{ selectedSenseAlgo.metric }}</span>
      </div>
      <div v-else class="scene-empty-line">请选择感知算法</div>
    </section>

    <section
      v-if="activeModal === 'sense' && taskPopups.senseParam"
      v-draggable-dialog="'.scene-pop-head'"
      class="scene-pop-card scene-submodal task-submodal task-submodal-secondary"
      role="dialog"
      aria-label="感知参数配置"
    >
      <header class="scene-pop-head">
        <div class="scene-pop-title">感知参数配置</div>
        <button class="scene-submodal-close" data-no-dialog-drag type="button" aria-label="关闭感知参数配置" @click="closeTaskPopup('senseParam')">×</button>
      </header>
      <label class="scene-pop-row">
        <span>参数模板</span>
        <select v-model="senseDraft.paramPreset" class="scene-form-control">
          <option v-for="item in senseParameterPresets" :key="item.key" :value="item.label">
            {{ item.label }}
          </option>
        </select>
      </label>
      <div class="task-pop-summary">
        <strong>{{ selectedSenseParameterPreset?.label ?? '参数模板' }}</strong>
        <span v-if="selectedSenseParameterPreset?.description">{{ selectedSenseParameterPreset.description }}</span>
        <span v-if="!senseParameterSchema">后端参数 schema 暂不可用，使用本地默认模板。</span>
      </div>
      <label v-for="field in senseParameterSchema?.fields ?? []" :key="field.key" class="scene-pop-row">
        <span>{{ field.label }}</span>
        <input
          class="scene-form-control"
          type="number"
          :min="field.min"
          :max="field.max"
          :step="field.step"
          :value="senseDraft.parameterValues[field.key] ?? selectedSenseParameterPreset?.defaults?.[field.key] ?? 0"
          @input="updateSenseParameterValue(field.key, ($event.target as HTMLInputElement).value)"
        />
      </label>
    </section>

    <section
      v-if="activeModal === 'sense' && taskPopups.senseScene"
      v-draggable-dialog="'.scene-pop-head'"
      class="scene-pop-card scene-submodal task-submodal task-submodal-tertiary"
      role="dialog"
      aria-label="感知场景选择"
    >
      <header class="scene-pop-head">
        <div class="scene-pop-title">感知场景选择</div>
        <button class="scene-submodal-close" data-no-dialog-drag type="button" aria-label="关闭感知场景选择" @click="closeTaskPopup('senseScene')">×</button>
      </header>
      <label class="scene-pop-row">
        <span>感知场景</span>
        <select v-model.number="senseDraft.sceneId" class="scene-form-control" @change="senseDraft.sceneBinding = 'select'">
          <option :value="null">请选择…</option>
          <option v-for="scene in store.taskDraftSceneOptions" :key="scene.id" :value="scene.id">
            {{ scene.name }}
          </option>
        </select>
      </label>
      <div class="task-pop-summary">
        <strong>{{ selectedSenseScene?.name ?? '未绑定场景' }}</strong>
        <span>选择场景后，感知数据和设备会按该场景重新匹配。</span>
      </div>
    </section>

    <section
      v-if="activeModal === 'sense' && taskPopups.senseData"
      v-draggable-dialog="'.scene-pop-head'"
      class="scene-pop-card scene-submodal task-submodal task-submodal-quaternary"
      role="dialog"
      aria-label="感知数据配置"
    >
      <header class="scene-pop-head">
        <div class="scene-pop-title">感知数据配置</div>
        <button class="scene-submodal-close" data-no-dialog-drag type="button" aria-label="关闭感知数据配置" @click="closeTaskPopup('senseData')">×</button>
      </header>
      <label class="scene-pop-row">
        <span>数据来源</span>
        <select v-model="senseDraft.dataSource" class="scene-form-control">
          <option value="">请选择</option>
          <option v-for="item in senseDataSourceOptions" :key="item.value" :value="item.label">
            {{ item.detail ? `${item.label} · ${item.detail}` : item.label }}
          </option>
        </select>
      </label>
      <div class="task-pop-summary">
        <strong>{{ senseDataSourceCheck?.issue ? '数据源不可用' : '数据源就绪' }}</strong>
        <span>当前场景：{{ selectedSenseScene?.name ?? '未绑定场景' }}</span>
        <span>{{ senseDataSourceCheckSummary }}</span>
      </div>
    </section>

    <section
      v-if="activeModal === 'sense' && taskPopups.senseDevice"
      v-draggable-dialog="'.scene-pop-head'"
      class="scene-pop-card scene-submodal task-submodal task-submodal-device"
      role="dialog"
      aria-label="感知设备配置"
    >
      <header class="scene-pop-head">
        <div class="scene-pop-title">感知设备配置</div>
        <button class="scene-submodal-close" data-no-dialog-drag type="button" aria-label="关闭感知设备配置" @click="closeTaskPopup('senseDevice')">×</button>
      </header>
      <div class="sense-device-scene-line">
        <span>绑定场景</span>
        <strong>{{ selectedSenseScene?.name ?? '未绑定场景' }}</strong>
      </div>
      <div class="sense-device-group-list">
        <section v-for="group in senseDeviceGroups" :key="group.key" class="sense-device-group">
          <div class="sense-device-group-head">
            <strong>{{ group.label }}</strong>
            <span>{{ group.devices.length }} 台</span>
          </div>
          <div v-if="group.devices.length" class="sense-device-option-list">
            <button
              v-for="device in group.devices"
              :key="device.id"
              class="sense-device-option"
              :class="{ active: senseDraft.deviceIds.includes(device.id) }"
              type="button"
              @click="toggleSenseDevice(device.id)"
            >
              <span>{{ device.name }}</span>
              <small>{{ device.status }} · {{ device.endpoint || device.proto }}</small>
            </button>
          </div>
          <div v-else class="scene-empty-line">暂无{{ group.label }}</div>
        </section>
      </div>
    </section>

    <section
      v-if="activeModal === 'control' && taskPopups.controlAlgo"
      v-draggable-dialog="'.scene-pop-head'"
      class="scene-pop-card scene-submodal task-submodal task-submodal-primary"
      role="dialog"
      aria-label="控制算法配置"
    >
      <header class="scene-pop-head">
        <div class="scene-pop-title">控制算法配置</div>
        <button class="scene-submodal-close" data-no-dialog-drag type="button" aria-label="关闭控制算法配置" @click="closeTaskPopup('controlAlgo')">×</button>
      </header>
      <label class="scene-pop-row">
        <span>算法选择</span>
        <select v-model="controlDraft.algoKey" class="scene-form-control">
          <option value="">请选择…</option>
          <option v-for="item in controlAlgoOptions" :key="item.key" :value="item.key">
            {{ item.name }}
          </option>
        </select>
      </label>
      <div v-if="selectedControlAlgo" class="task-pop-summary">
        <strong>{{ selectedControlAlgo.name }}</strong>
        <span>输入：{{ selectedControlAlgo.input }}</span>
        <span>输出：{{ selectedControlAlgo.output }}</span>
        <span>指标：{{ selectedControlAlgo.metric }}</span>
      </div>
      <div v-else class="scene-empty-line">请选择控制算法</div>
    </section>

    <section
      v-if="activeModal === 'control' && taskPopups.controlParam"
      v-draggable-dialog="'.scene-pop-head'"
      class="scene-pop-card scene-submodal task-submodal task-submodal-secondary"
      role="dialog"
      aria-label="控制参数配置"
    >
      <header class="scene-pop-head">
        <div class="scene-pop-title">控制参数配置</div>
        <button class="scene-submodal-close" data-no-dialog-drag type="button" aria-label="关闭控制参数配置" @click="closeTaskPopup('controlParam')">×</button>
      </header>
      <label class="scene-pop-row">
        <span>参数模板</span>
        <select v-model="controlDraft.paramPreset" class="scene-form-control">
          <option v-for="item in controlParameterPresets" :key="item.key" :value="item.label">
            {{ item.label }}
          </option>
        </select>
      </label>
        <label v-for="field in activeControlParameterFields" :key="field.key" class="scene-pop-row">
        <span :title="field.description || undefined">
          {{ field.label }}<small v-if="field.unit">（{{ field.unit }}）</small>
        </span>
        <input
          class="scene-form-control"
          type="number"
          :min="field.min"
          :max="field.max"
          :step="field.step"
          :value="controlDraft.parameterValues[field.key] ?? selectedControlParameterPreset?.defaults?.[field.key] ?? field.defaultValue"
          @input="updateControlParameterValue(field.key, ($event.target as HTMLInputElement).value)"
        />
      </label>
      <div class="task-pop-summary">
        <strong>{{ selectedControlParameterPreset?.label ?? '控制参数' }}</strong>
        <span v-if="selectedControlParameterPreset?.description">{{ selectedControlParameterPreset.description }}</span>
        <span v-if="selectedControlAlgo?.output">输出：{{ selectedControlAlgo.output }}</span>
        <span v-if="selectedControlAlgo?.metric">指标：{{ selectedControlAlgo.metric }}</span>
        <span>参数摘要：{{ controlParameterSummary }}</span>
      </div>
    </section>

    <section
      v-if="activeModal === 'control' && taskPopups.controlScene"
      v-draggable-dialog="'.scene-pop-head'"
      class="scene-pop-card scene-submodal task-submodal task-submodal-tertiary"
      role="dialog"
      aria-label="控制场景选择"
    >
      <header class="scene-pop-head">
        <div class="scene-pop-title">控制场景选择</div>
        <button class="scene-submodal-close" data-no-dialog-drag type="button" aria-label="关闭控制场景选择" @click="closeTaskPopup('controlScene')">×</button>
      </header>
      <label class="scene-pop-row">
        <span>控制场景</span>
        <select v-model.number="controlDraft.sceneId" class="scene-form-control" @change="controlDraft.sceneBinding = 'select'">
          <option :value="null">请选择…</option>
          <option v-for="scene in store.taskDraftSceneOptions" :key="scene.id" :value="scene.id">
            {{ scene.name }}
          </option>
        </select>
      </label>
      <div class="task-pop-summary">
        <strong>{{ selectedControlScene?.name ?? '未绑定场景' }}</strong>
        <span>选择场景后，控制设备、信号接口和任务校验会按该场景重新匹配。</span>
      </div>
    </section>
  </div>
</template>
