<script setup lang="ts">
import 'maplibre-gl/dist/maplibre-gl.css'
import type { FeatureCollection, Geometry, Point } from 'geojson'
import maplibregl, { type GeoJSONSource, type Map as MaplibreMap, type MapMouseEvent } from 'maplibre-gl'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import type {
  ControlVisualCue,
  ControlRuntimeMapConfig,
  SumoRuntimeFrame,
  SumoRuntimeSignal,
  SumoRuntimeVehicle,
} from '../lib/controlApi'
import {
  fetchSumoRuntimeSettings,
  updateSumoRuntimeSettings,
} from '../lib/controlApi'
import { getMonitorApiBaseUrl, resolveMonitorAssetUrl } from '../lib/workspaceApi'

type RuntimeCollection = FeatureCollection<Geometry, Record<string, unknown>>
type FeatureClickEvent = MapMouseEvent & { features?: Array<{ geometry: Geometry; properties?: Record<string, unknown> }> }
const CONTROL_CUE_DURATION_MS = 3600
const BACKGROUND_VEHICLE_MIN_ZOOM = 17
const BACKGROUND_VEHICLE_MIN_MISSING_GRACE_MS = 1800
const BACKGROUND_VEHICLE_MAX_MISSING_GRACE_MS = 5000
const BACKGROUND_VEHICLE_STALE_MS = 1500
const BACKGROUND_VEHICLE_TELEPORT_M = 50
const BACKGROUND_VEHICLE_MIN_TRANSITION_MS = 100
const BACKGROUND_VEHICLE_MAX_TRANSITION_MS = 1800
const BACKGROUND_VEHICLE_RENDER_INTERVAL_MS = 1000 / 20
const BACKGROUND_VEHICLE_VIEWPORT_PADDING_RATIO = 0.18
const STREAM_DELAYED_AFTER_MS = 5000
const STREAM_INTERRUPTED_AFTER_MS = 15000

interface BackgroundVehicleTrack {
  vehicle: SumoRuntimeVehicle
  from: { lng: number; lat: number; angle: number }
  target: { lng: number; lat: number; angle: number }
  transitionStartedAt: number
  transitionDurationMs: number
  lastSeenAt: number
  lastSeenSequence: number
}

const props = defineProps<{
  sceneId?: number | null
  controlTaskId?: number | null
  running: boolean
  mapConfig?: ControlRuntimeMapConfig | null
  fallbackUrl?: string
  title: string
  subtitle: string
  activeControlCue?: ControlVisualCue | null
}>()

const emit = defineEmits<{
  frame: [frame: SumoRuntimeFrame]
}>()

const containerRef = ref<HTMLDivElement | null>(null)
const mapRef = shallowRef<MaplibreMap | null>(null)
const popupRef = shallowRef<maplibregl.Popup | null>(null)
const eventSourceRef = shallowRef<EventSource | null>(null)
const resizeObserverRef = shallowRef<ResizeObserver | null>(null)
const latestFrame = ref<SumoRuntimeFrame | null>(null)
const loading = ref(false)
const error = ref('')
const mapReady = ref(false)
const lastFrameAt = ref(0)
const staleClock = ref(Date.now())
const streamRecovering = ref(false)
const speedRate = ref<1 | 2 | 4>(2)
const speedRateBusy = ref(false)
const signalCache = new Map<string, { signal: SumoRuntimeSignal; receivedAt: number }>()
let signalSourceFingerprint = ''
let staleTimer: number | null = null
let controlCueAnimationFrame: number | null = null
let backgroundVehicleAnimationFrame: number | null = null
let backgroundVehicleFrameKey = ''
let backgroundVehicleRunId = ''
let backgroundVehicleLastFrameAt = 0
let backgroundVehicleLastRenderAt = 0
let backgroundVehicleObservedFrameMs = 250
const backgroundVehicleTracks = new Map<string, BackgroundVehicleTrack>()
let mapRenderRequestId = 0
let lastMapRenderAttemptAt = 0
let mapFetchController: AbortController | null = null
let mapRetryTimer: number | null = null
let eventSourceKey = ''
let eventSourceGeneration = 0
let mapResizeRequest: number | null = null
const MAP_RETRY_DELAYS_MS = [500, 1500, 3000]

const hasMap = computed(() => Boolean(props.mapConfig?.webMap?.lanesUrl))
const streamAgeMs = computed(() => lastFrameAt.value > 0 ? Math.max(0, staleClock.value - lastFrameAt.value) : 0)
const streamDelayed = computed(() => props.running && lastFrameAt.value > 0 && streamAgeMs.value > STREAM_DELAYED_AFTER_MS)
const streamInterrupted = computed(() => props.running && lastFrameAt.value > 0 && streamAgeMs.value > STREAM_INTERRUPTED_AFTER_MS)
const streamLabel = computed(() => {
  if (streamInterrupted.value) return '数据中断'
  if (streamDelayed.value) return '数据延迟，控制已保持'
  if (streamRecovering.value && !latestFrame.value) return '连接实时流'
  if (props.running && latestFrame.value) return 'TraCI 实时'
  if (props.running) return '连接实时流'
  return '静态配时预览'
})

function emptyStyle(): maplibregl.StyleSpecification {
  return {
    version: 8,
    sources: {},
    layers: [{ id: 'background', type: 'background', paint: { 'background-color': '#061324' } }],
    glyphs: 'https://demotiles.maplibre.org/font/{fontstack}/{range}.pbf',
  }
}

function initMap() {
  const container = containerRef.value
  if (!container || !hasMap.value) return
  if (mapRef.value) {
    if (mapRef.value.getContainer() === container) return
    disposeMap()
  }
  const map = new maplibregl.Map({
    container,
    style: emptyStyle(),
    center: [0, 0],
    zoom: 15,
    maxZoom: 22,
    pitch: 0,
    attributionControl: false,
  })
  map.dragRotate.enable()
  map.touchZoomRotate.enableRotation()
  map.addControl(new maplibregl.NavigationControl({ showCompass: true }), 'top-right')
  map.on('load', () => {
    mapReady.value = true
    registerSignalImages(map)
    registerVehicleImages(map)
    map.on('zoom', handleBackgroundVehicleZoom)
    map.on('moveend', handleBackgroundVehicleZoom)
    void renderMap()
  })
  mapRef.value = map
  resizeObserverRef.value = new ResizeObserver(() => scheduleMapResize(map))
  resizeObserverRef.value.observe(container)
}

function scheduleMapResize(map = mapRef.value) {
  if (!map || mapResizeRequest !== null) return
  mapResizeRequest = window.requestAnimationFrame(() => {
    mapResizeRequest = null
    if (mapRef.value !== map || !mapReady.value) return
    try {
      map.resize()
    } catch {
      // A panel can collapse while MapLibre is disposing the previous map.
    }
  })
}

function disposeMap() {
  mapRenderRequestId += 1
  resetBackgroundVehicles()
  mapFetchController?.abort()
  mapFetchController = null
  if (mapRetryTimer !== null) window.clearTimeout(mapRetryTimer)
  mapRetryTimer = null
  if (mapResizeRequest !== null) window.cancelAnimationFrame(mapResizeRequest)
  mapResizeRequest = null
  resizeObserverRef.value?.disconnect()
  resizeObserverRef.value = null
  popupRef.value?.remove()
  popupRef.value = null
  mapRef.value?.remove()
  mapRef.value = null
  mapReady.value = false
}

async function renderMap(attempt = 0) {
  const map = mapRef.value
  const webMap = props.mapConfig?.webMap
  if (!map || !mapReady.value || !webMap) return
  const requestId = ++mapRenderRequestId
  mapFetchController?.abort()
  const controller = new AbortController()
  mapFetchController = controller
  if (mapRetryTimer !== null) window.clearTimeout(mapRetryTimer)
  mapRetryTimer = null
  lastMapRenderAttemptAt = Date.now()
  loading.value = true
  error.value = ''
  try {
    const lanes = await fetchJson<RuntimeCollection>(webMap.lanesUrl, controller.signal)
    if (requestId !== mapRenderRequestId || mapRef.value !== map || !mapReady.value) return
    if (!lanes.features.length) throw new Error('路网资源为空')
    clearLayers(map)
    addOrUpdateSource(map, 'runtime-lanes', lanes)
    addOrUpdateSource(map, 'runtime-junctions', junctionCollection())
    addOrUpdateSource(map, 'runtime-stations', stationCollection(null))
    addOrUpdateSource(map, 'runtime-signal-leaders', signalLeaderCollection())
    addOrUpdateSource(map, 'runtime-signals', signalCollection(null))
    addOrUpdateSource(map, 'runtime-background-vehicles', emptyRuntimeCollection())
    addOrUpdateSource(map, 'runtime-target-vehicles', emptyRuntimeCollection())
    addOrUpdateSource(map, 'runtime-control-cues', controlCueCollection(null))
    addRoadnetLayers(map)
    addRuntimeLayers(map)
    updateRuntimeSources(latestFrame.value)
    window.requestAnimationFrame(() => {
      if (requestId !== mapRenderRequestId || mapRef.value !== map) return
      scheduleMapResize(map)
      fitBounds(map, corridorBounds(lanes) ?? webMap.bounds)
    })
  } catch (reason) {
    if (requestId !== mapRenderRequestId) return
    if (reason instanceof DOMException && reason.name === 'AbortError') return
    const message = reason instanceof Error ? reason.message : '实时地图加载失败'
    if (attempt < MAP_RETRY_DELAYS_MS.length) {
      error.value = `${message}，正在重试`
      mapRetryTimer = window.setTimeout(() => {
        mapRetryTimer = null
        void renderMap(attempt + 1)
      }, MAP_RETRY_DELAYS_MS[attempt])
    } else {
      error.value = message
    }
  } finally {
    if (requestId === mapRenderRequestId && mapRetryTimer === null) loading.value = false
  }
}

async function fetchJson<T>(url: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(resolveMonitorAssetUrl(url), { cache: 'no-cache', signal })
  if (!response.ok) throw new Error(`路网资源加载失败: ${response.status}`)
  return (await response.json()) as T
}

function addRoadnetLayers(map: MaplibreMap) {
  map.addLayer({
    id: 'runtime-lane-glow',
    type: 'line',
    source: 'runtime-lanes',
    paint: {
      'line-color': 'rgba(37, 152, 255, .28)',
      'line-width': ['interpolate', ['linear'], ['zoom'], 10, 2, 15, 6, 20, 16],
      'line-blur': 1.2,
    },
  })
  map.addLayer({
    id: 'runtime-lane-core',
    type: 'line',
    source: 'runtime-lanes',
    paint: {
      'line-color': ['case', ['in', ['get', 'edgeId'], ['literal', props.mapConfig?.corridor.edges ?? []]], '#76d8ff', '#5180a3'],
      'line-width': ['interpolate', ['linear'], ['zoom'], 10, 0.8, 15, 2.5, 20, 7],
      'line-opacity': ['case', ['in', ['get', 'edgeId'], ['literal', props.mapConfig?.corridor.edges ?? []]], 0.96, 0.5],
    },
  })
  map.addLayer({
    id: 'runtime-junction-areas',
    type: 'fill',
    source: 'runtime-junctions',
    paint: {
      'fill-color': '#153e58',
      'fill-opacity': ['interpolate', ['linear'], ['zoom'], 10, 0.24, 17, 0.4, 21, 0.5],
    },
  })
  map.addLayer({
    id: 'runtime-junction-outlines',
    type: 'line',
    source: 'runtime-junctions',
    paint: {
      'line-color': '#78dfff',
      'line-width': ['interpolate', ['linear'], ['zoom'], 10, 0.8, 17, 1.8, 21, 3],
      'line-opacity': 0.72,
    },
  })
  map.addLayer({
    id: 'runtime-junction-centers',
    type: 'circle',
    source: 'runtime-junctions',
    filter: ['==', ['geometry-type'], 'Point'],
    paint: {
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 10, 3, 17, 6, 21, 9],
      'circle-color': '#153e58',
      'circle-stroke-color': '#78dfff',
      'circle-stroke-width': 1.5,
    },
  })
}

function addRuntimeLayers(map: MaplibreMap) {
  map.addLayer({
    id: 'runtime-vehicles',
    type: 'symbol',
    source: 'runtime-background-vehicles',
    minzoom: BACKGROUND_VEHICLE_MIN_ZOOM,
    layout: {
      'icon-image': 'runtime-vehicle-normal',
      'icon-size': ['interpolate', ['linear'], ['zoom'], 17, 0.64, 21, 0.86],
      'icon-rotate': ['get', 'angle'],
      'icon-rotation-alignment': 'map',
      'icon-pitch-alignment': 'map',
      'icon-allow-overlap': true,
      'icon-ignore-placement': true,
      'icon-padding': 0,
      'symbol-sort-key': ['get', 'displayPriority'],
    },
    paint: {
      'icon-opacity': ['interpolate', ['linear'], ['zoom'], 17, 0.58, 21, 0.72],
    },
  })
  map.addLayer({
    id: 'runtime-target-bus-halo',
    type: 'circle',
    source: 'runtime-target-vehicles',
    paint: {
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 11, 4, 18, 10, 21, 15],
      'circle-color': 'rgba(250, 204, 21, .18)',
      'circle-stroke-color': '#facc15',
      'circle-stroke-width': 1.4,
    },
  })
  map.addLayer({
    id: 'runtime-target-vehicles',
    type: 'symbol',
    source: 'runtime-target-vehicles',
    layout: {
      'icon-image': 'runtime-vehicle-target',
      'icon-size': ['interpolate', ['linear'], ['zoom'], 10, 0.5, 16, 0.72, 21, 0.96],
      'icon-rotate': ['get', 'angle'],
      'icon-rotation-alignment': 'map',
      'icon-pitch-alignment': 'map',
      'icon-allow-overlap': true,
      'icon-ignore-placement': true,
    },
  })
  map.addLayer({
    id: 'runtime-bus-labels',
    type: 'symbol',
    source: 'runtime-target-vehicles',
    minzoom: 15,
    layout: {
      'text-field': ['concat', ['get', 'vehicleId'], '  ', ['get', 'displaySpeedLabel']],
      'text-size': ['interpolate', ['linear'], ['zoom'], 13, 9, 18, 11, 21, 13],
      'text-offset': [0, 1.3],
      'text-anchor': 'top',
      'text-allow-overlap': false,
      'text-ignore-placement': false,
    },
    paint: { 'text-color': '#fff5a6', 'text-halo-color': '#061324', 'text-halo-width': 1.5 },
  })
  map.addLayer({
    id: 'runtime-station-halos',
    type: 'circle',
    source: 'runtime-stations',
    filter: ['==', ['get', 'recent'], true],
    paint: {
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 11, 9, 18, 17, 21, 22],
      'circle-color': 'rgba(250, 204, 21, .12)',
      'circle-stroke-color': '#facc15',
      'circle-stroke-width': 2,
      'circle-blur': 0.2,
    },
  })
  map.addLayer({
    id: 'runtime-station-markers',
    type: 'circle',
    source: 'runtime-stations',
    paint: {
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 10, 4, 16, 6, 21, 9],
      'circle-color': ['case', ['==', ['get', 'recent'], true], '#facc15', '#26d5ff'],
      'circle-stroke-color': '#e8fbff',
      'circle-stroke-width': 1.4,
    },
  })
  map.addLayer({
    id: 'runtime-station-labels',
    type: 'symbol',
    source: 'runtime-stations',
    minzoom: 13,
    layout: {
      'text-field': ['get', 'name'],
      'text-size': ['interpolate', ['linear'], ['zoom'], 13, 9, 18, 11, 21, 13],
      'text-offset': [0, 1.1],
      'text-anchor': 'top',
      'text-allow-overlap': false,
    },
    paint: {
      'text-color': '#d8f7ff',
      'text-halo-color': '#061324',
      'text-halo-width': 1.5,
    },
  })
  map.addLayer({
    id: 'runtime-signal-leaders',
    type: 'line',
    source: 'runtime-signal-leaders',
    paint: {
      'line-color': '#78a8bc',
      'line-width': ['interpolate', ['linear'], ['zoom'], 11, 0.8, 18, 1.6],
      'line-opacity': 0.72,
      'line-dasharray': [2, 1.5],
    },
  })
  map.addLayer({
    id: 'runtime-signal-extension',
    type: 'circle',
    source: 'runtime-signals',
    filter: ['>', ['get', 'extensionS'], 0],
    paint: {
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 11, 12, 18, 22, 21, 28],
      'circle-color': 'rgba(38, 213, 255, .08)',
      'circle-stroke-color': '#26d5ff',
      'circle-stroke-width': 2,
      'circle-blur': 0.15,
    },
  })
  map.addLayer({
    id: 'runtime-signal-heads',
    type: 'symbol',
    source: 'runtime-signals',
    layout: {
      'icon-image': ['concat', 'runtime-signal-', ['get', 'aspect']],
      'icon-size': ['interpolate', ['linear'], ['zoom'], 10, 0.58, 15, 0.8, 19, 1.08],
      'icon-allow-overlap': true,
      'icon-ignore-placement': true,
    },
  })
  map.addLayer({
    id: 'runtime-control-signal-flash',
    type: 'symbol',
    source: 'runtime-control-cues',
    filter: ['all', ['==', ['get', 'targetType'], 'signal'], ['==', ['get', 'kind'], 'green-extension']],
    layout: {
      'icon-image': ['concat', 'runtime-signal-', ['get', 'aspect']],
      'icon-size': ['interpolate', ['linear'], ['zoom'], 10, 0.72, 15, 0.98, 19, 1.32],
      'icon-allow-overlap': true,
      'icon-ignore-placement': true,
    },
    paint: {
      'icon-opacity': 1,
      'icon-halo-color': '#9affca',
      'icon-halo-width': 2,
      'icon-halo-blur': 1,
    },
  })
  map.addLayer({
    id: 'runtime-signal-labels',
    type: 'symbol',
    source: 'runtime-signals',
    layout: {
      'text-field': ['get', 'label'],
      'text-size': ['interpolate', ['linear'], ['zoom'], 10, 10, 16, 12, 20, 14],
      'text-anchor': 'top',
      'text-offset': [0, 1.8],
      'text-justify': 'center',
      'text-allow-overlap': true,
      'text-ignore-placement': true,
    },
    paint: {
      'text-color': '#e8fbff',
      'text-halo-color': '#061324',
      'text-halo-width': 2,
      'text-halo-blur': 0.5,
    },
  })
  map.addLayer({
    id: 'runtime-signal-details',
    type: 'symbol',
    source: 'runtime-signals',
    minzoom: 17,
    layout: {
      'text-field': ['get', 'detailLabel'],
      'text-size': 10,
      'text-offset': [0, 3.1],
      'text-anchor': 'top',
      'text-allow-overlap': true,
      'text-ignore-placement': true,
    },
    paint: {
      'text-color': '#8fdcf5',
      'text-halo-color': '#061324',
      'text-halo-width': 1.5,
    },
  })
  map.addLayer({
    id: 'runtime-control-cue-pulse',
    type: 'circle',
    source: 'runtime-control-cues',
    paint: {
      'circle-radius': 16,
      'circle-color': [
        'match',
        ['get', 'kind'],
        'green-extension', 'rgba(53, 226, 139, .16)',
        'speed-guidance', 'rgba(250, 204, 21, .16)',
        'lane-guidance', 'rgba(38, 213, 255, .16)',
        'station-hold', 'rgba(251, 146, 60, .16)',
        'rgba(232, 251, 255, .16)',
      ],
      'circle-stroke-color': [
        'match',
        ['get', 'kind'],
        'green-extension', '#35e28b',
        'speed-guidance', '#facc15',
        'lane-guidance', '#26d5ff',
        'station-hold', '#fb923c',
        '#e8fbff',
      ],
      'circle-stroke-width': 3,
      'circle-opacity': 0.9,
      'circle-stroke-opacity': 1,
    },
  })
  map.addLayer({
    id: 'runtime-control-cue-label',
    type: 'symbol',
    source: 'runtime-control-cues',
    layout: {
      'text-field': ['get', 'cueLabel'],
      'text-size': ['interpolate', ['linear'], ['zoom'], 12, 10, 18, 12, 21, 14],
      'text-offset': [0, -1.8],
      'text-anchor': 'bottom',
      'text-allow-overlap': true,
      'text-ignore-placement': true,
    },
    paint: {
      'text-color': '#ffffff',
      'text-halo-color': '#061324',
      'text-halo-width': 2,
      'text-halo-blur': 0.5,
    },
  })
  bindSignalPopup(map)
  bindVehiclePopup(map)
  bindStationPopup(map)
}

function registerSignalImages(map: MaplibreMap) {
  for (const aspect of ['red', 'yellow', 'green', 'unknown'] as const) {
    const name = `runtime-signal-${aspect}`
    if (map.hasImage(name)) continue
    const canvas = document.createElement('canvas')
    canvas.width = 84
    canvas.height = 38
    const context = canvas.getContext('2d')
    if (!context) continue
    context.fillStyle = '#07131f'
    context.strokeStyle = '#8bb4c5'
    context.lineWidth = 2
    context.beginPath()
    context.roundRect(1, 1, 82, 36, 9)
    context.fill()
    context.stroke()
    const colors = { red: '#ff4f59', yellow: '#facc15', green: '#35e28b' }
    ;(['red', 'yellow', 'green'] as const).forEach((color, index) => {
      const active = color === aspect
      context.beginPath()
      context.arc(20 + index * 22, 19, active ? 7.5 : 6.4, 0, Math.PI * 2)
      context.fillStyle = active ? colors[color] : '#1d3441'
      context.shadowColor = active ? colors[color] : 'transparent'
      context.shadowBlur = active ? 10 : 0
      context.fill()
      context.shadowBlur = 0
      context.strokeStyle = active ? '#eaffff' : '#35505e'
      context.lineWidth = 1
      context.stroke()
    })
    map.addImage(name, context.getImageData(0, 0, canvas.width, canvas.height), { pixelRatio: 2 })
  }
}

function registerVehicleImages(map: MaplibreMap) {
  for (const variant of [
    { name: 'runtime-vehicle-normal', body: '#4fd6ff', window: '#c9f7ff' },
    { name: 'runtime-vehicle-target', body: '#facc15', window: '#fff5a6' },
  ]) {
    if (map.hasImage(variant.name)) continue
    const canvas = document.createElement('canvas')
    canvas.width = 32
    canvas.height = 56
    const context = canvas.getContext('2d')
    if (!context) continue

    context.beginPath()
    context.moveTo(16, 2)
    context.lineTo(27, 16)
    context.lineTo(27, 47)
    context.quadraticCurveTo(27, 53, 21, 53)
    context.lineTo(11, 53)
    context.quadraticCurveTo(5, 53, 5, 47)
    context.lineTo(5, 16)
    context.closePath()
    context.fillStyle = variant.body
    context.fill()
    context.strokeStyle = '#061324'
    context.lineWidth = 3
    context.stroke()

    context.beginPath()
    context.moveTo(10, 18)
    context.lineTo(16, 9)
    context.lineTo(22, 18)
    context.closePath()
    context.fillStyle = variant.window
    context.fill()
    context.beginPath()
    context.roundRect(9, 27, 14, 13, 3)
    context.fillStyle = '#17415a'
    context.fill()
    context.strokeStyle = 'rgba(255,255,255,.55)'
    context.lineWidth = 1.5
    context.stroke()

    map.addImage(variant.name, context.getImageData(0, 0, canvas.width, canvas.height), { pixelRatio: 2 })
  }
}

function signalLeaderCollection(): RuntimeCollection {
  return {
    type: 'FeatureCollection',
    features: (props.mapConfig?.junctions ?? []).map((junction) => ({
      type: 'Feature',
      id: `leader-${junction.junctionId}`,
      geometry: {
        type: 'LineString',
        coordinates: [
          [junction.position.lng, junction.position.lat],
          [junction.signalAnchor.lng, junction.signalAnchor.lat],
        ],
      },
      properties: { junctionId: junction.junctionId },
    })),
  }
}

function junctionCollection(): RuntimeCollection {
  return {
    type: 'FeatureCollection',
    features: (props.mapConfig?.junctions ?? []).map((junction) => {
      const polygon = junction.polygon ?? []
      const coordinates = polygon.length >= 3
        ? closeCoordinateRing(polygon.map((point) => [Number(point[0]), Number(point[1])]))
        : null
      return {
        type: 'Feature',
        id: junction.junctionId,
        geometry: coordinates
          ? { type: 'Polygon', coordinates: [coordinates] }
          : { type: 'Point', coordinates: [junction.position.lng, junction.position.lat] },
        properties: {
          junctionId: junction.junctionId,
          tlLogicId: junction.tlLogicId,
        },
      }
    }),
  }
}

function stationCollection(frame: SumoRuntimeFrame | null): RuntimeCollection {
  const recentEvents = new Map(
    (frame?.events ?? []).map((item) => [String(item.stationId ?? ''), item]),
  )
  return {
    type: 'FeatureCollection',
    features: (props.mapConfig?.stations ?? []).map((station) => {
      const event = recentEvents.get(station.stationId)
      return {
        type: 'Feature',
        id: station.stationId,
        geometry: { type: 'Point', coordinates: [station.position.lng, station.position.lat] },
        properties: {
          ...station,
          position: undefined,
          recent: Boolean(event),
          eventLabel: event?.fieldLabel ?? '',
          eventBusId: event?.busId ?? '',
          eventSimTimeS: event?.simTimeS ?? -1,
        },
      }
    }),
  }
}

function closeCoordinateRing(points: number[][]) {
  if (!points.length) return points
  const first = points[0]
  const last = points[points.length - 1]
  if (first[0] === last[0] && first[1] === last[1]) return points
  return [...points, [...first]]
}

function signalCollection(frame: SumoRuntimeFrame | null): RuntimeCollection {
  // Staleness is a transport health concern, so measure it from local receipt
  // instead of comparing clocks between the browser and the SUMO host.
  const receivedAt = Date.now()
  for (const signal of frame?.signals ?? []) {
    signalCache.set(signal.tlLogicId, { signal, receivedAt })
  }
  return {
    type: 'FeatureCollection',
    features: (props.mapConfig?.junctions ?? []).map((junction) => {
      const cached = signalCache.get(junction.tlLogicId)
      // Keep the last authoritative TraCI value visible during a short stream
      // gap. The stream status reports staleness; the countdown freezes instead
      // of flashing between a valid value and "--s".
      const signal = cached?.signal
      const aspect = signal?.corridorAspect ?? 'unknown'
      const countdown = signal ? `${signal.remainingS}s` : '--s'
      const extension = Number(signal?.extensionS ?? 0)
      return {
        type: 'Feature',
        id: junction.tlLogicId,
        geometry: { type: 'Point', coordinates: [junction.signalAnchor.lng, junction.signalAnchor.lat] },
        properties: {
          junctionId: junction.junctionId,
          tlLogicId: junction.tlLogicId,
          aspect,
          label: `${junction.junctionId} · ${countdown}${extension > 0 ? `  +${extension}s` : ''}`,
          detailLabel: signal ? `P${signal.phaseIndex} · ${signal.rawState}` : '等待实时相位',
          remainingS: signal?.remainingS ?? -1,
          phaseIndex: signal?.phaseIndex ?? -1,
          programId: signal?.programId ?? '-',
          rawState: signal?.rawState ?? '-',
          movementLabel: junction.movementLabel ?? 'J9→J12 走廊方向灯态',
          controlledLinks: JSON.stringify(junction.controlledLinks ?? []),
          nextSwitchSimTimeS: signal?.nextSwitchSimTimeS ?? -1,
          extensionS: extension,
          simTimeS: signal?.simTimeS ?? -1,
          updatedAt: cached?.receivedAt ?? 0,
        },
      }
    }),
  }
}

function activeSpeedGuidance(frame: SumoRuntimeFrame | null, vehicleId: string) {
  const control = (frame?.control ?? {}) as {
    commands?: Array<Record<string, unknown>>
    allCommands?: Array<Record<string, unknown>>
  }
  const rows = [...(control.allCommands ?? []), ...(control.commands ?? [])]
    .filter((item) => String(item.busId ?? '') === vehicleId && Number.isFinite(Number(item.targetSpeedKph)))
    .filter((item) => ['accepted', 'applied', 'assumed_accepted', 'done'].includes(String(item.executionStatus ?? item.status ?? '')))
    .filter((item) => Number(item.triggerSimTimeS ?? 0) <= Number(frame?.simTimeS ?? 0))
    .sort((left, right) => Number(right.triggerSimTimeS ?? 0) - Number(left.triggerSimTimeS ?? 0))
  const command = rows[0]
  if (!command) return null
  const triggerSimTimeS = Number(command.triggerSimTimeS ?? 0)
  const durationS = Math.max(0, Number(command.durationS ?? 0))
  if (durationS <= 0 || Number(frame?.simTimeS ?? 0) > triggerSimTimeS + durationS) return null
  return {
    targetSpeedKph: Number(command.targetSpeedKph),
    status: String(command.statusLabel ?? '执行中'),
    triggerSimTimeS,
    durationS,
  }
}

function vehicleCollection(
  frame: SumoRuntimeFrame | null,
  vehicles: SumoRuntimeVehicle[] = frame?.vehicles ?? [],
): RuntimeCollection {
  return {
    type: 'FeatureCollection',
    features: vehicles.map((vehicle) => {
      const guidance = activeSpeedGuidance(frame, vehicle.vehicleId || vehicle.id)
      const speedLabel = `${Number(vehicle.speedKph ?? 0).toFixed(1)} km/h`
      return {
        type: 'Feature',
        id: vehicle.id,
        geometry: { type: 'Point', coordinates: [vehicle.position.lng, vehicle.position.lat] },
        properties: {
          ...vehicle,
          position: undefined,
          targetBus: Boolean(vehicle.targetBus),
          speedLabel,
          displaySpeedLabel: guidance ? `${speedLabel} → ${guidance.targetSpeedKph.toFixed(1)} km/h` : speedLabel,
          guidanceTargetKph: guidance?.targetSpeedKph ?? -1,
          guidanceStatus: guidance?.status ?? '',
          guidanceTriggerSimTimeS: guidance?.triggerSimTimeS ?? -1,
          guidanceDurationS: guidance?.durationS ?? 0,
          simTimeS: frame?.simTimeS ?? -1,
          displayPriority: stableVehiclePriority(vehicle.vehicleId || vehicle.id),
        },
      }
    }),
  }
}

function controlCueCollection(frame: SumoRuntimeFrame | null): RuntimeCollection {
  const cue = props.activeControlCue
  if (!cue) return emptyRuntimeCollection()
  const features: RuntimeCollection['features'] = []
  if (cue.busId) {
    const vehicle = frame?.vehicles.find((row) => (row.vehicleId || row.id) === cue.busId)
    if (vehicle) {
      features.push({
        type: 'Feature',
        id: `${cue.commandId}-vehicle`,
        geometry: { type: 'Point', coordinates: [vehicle.position.lng, vehicle.position.lat] },
        properties: {
          commandId: cue.commandId,
          kind: cue.kind,
          targetType: 'vehicle',
          cueLabel: cue.kind === 'green-extension'
            ? `${cue.busId} 触发绿延`
            : cue.label,
        },
      })
    }
  }
  if (cue.junctionId) {
    const junction = props.mapConfig?.junctions.find(
      (row) => row.junctionId === cue.junctionId || row.tlLogicId === cue.junctionId,
    )
    if (junction) {
      const signal = frame?.signals.find(
        (row) => row.junctionId === junction.junctionId || row.tlLogicId === junction.tlLogicId,
      ) ?? signalCache.get(junction.tlLogicId)?.signal
      features.push({
        type: 'Feature',
        id: `${cue.commandId}-signal`,
        geometry: { type: 'Point', coordinates: [junction.signalAnchor.lng, junction.signalAnchor.lat] },
        properties: {
          commandId: cue.commandId,
          kind: cue.kind,
          targetType: 'signal',
          cueLabel: cue.detail,
          aspect: signal?.corridorAspect ?? 'unknown',
        },
      })
    }
  }
  return { type: 'FeatureCollection', features }
}

function emptyRuntimeCollection(): RuntimeCollection {
  return { type: 'FeatureCollection', features: [] }
}

function stableVehiclePriority(vehicleId: string) {
  let hash = 0
  for (let index = 0; index < vehicleId.length; index += 1) {
    hash = (hash * 31 + vehicleId.charCodeAt(index)) >>> 0
  }
  return hash
}

function targetVehicleCollection(frame: SumoRuntimeFrame | null) {
  return vehicleCollection(frame, (frame?.vehicles ?? []).filter((vehicle) => Boolean(vehicle.targetBus)))
}

function shouldRenderBackgroundVehicles() {
  const map = mapRef.value
  return Boolean(map && mapReady.value && !document.hidden && map.getZoom() >= BACKGROUND_VEHICLE_MIN_ZOOM)
}

function clearBackgroundVehicleSource() {
  const map = mapRef.value
  if (!map || !mapReady.value) return
  ;(map.getSource('runtime-background-vehicles') as GeoJSONSource | undefined)?.setData(emptyRuntimeCollection())
}

function cancelBackgroundVehicleAnimation() {
  if (backgroundVehicleAnimationFrame !== null) {
    window.cancelAnimationFrame(backgroundVehicleAnimationFrame)
    backgroundVehicleAnimationFrame = null
  }
}

function resetBackgroundVehicles(clearSource = true) {
  cancelBackgroundVehicleAnimation()
  backgroundVehicleTracks.clear()
  backgroundVehicleFrameKey = ''
  backgroundVehicleRunId = ''
  backgroundVehicleLastFrameAt = 0
  backgroundVehicleLastRenderAt = 0
  backgroundVehicleObservedFrameMs = 250
  if (clearSource) clearBackgroundVehicleSource()
}

function shortestAngle(from: number, target: number) {
  return ((target - from + 540) % 360) - 180
}

function interpolateBackgroundVehicle(track: BackgroundVehicleTrack, now: number): SumoRuntimeVehicle {
  const progress = Math.min(1, Math.max(0, (now - track.transitionStartedAt) / track.transitionDurationMs))
  return {
    ...track.vehicle,
    angle: track.from.angle + shortestAngle(track.from.angle, track.target.angle) * progress,
    position: {
      lng: track.from.lng + (track.target.lng - track.from.lng) * progress,
      lat: track.from.lat + (track.target.lat - track.from.lat) * progress,
    },
  }
}

function vehicleDistanceMeters(left: SumoRuntimeVehicle, right: SumoRuntimeVehicle) {
  const latitudeScale = 111_320
  const longitudeScale = latitudeScale * Math.cos(((left.position.lat + right.position.lat) / 2) * Math.PI / 180)
  const dx = (right.position.lng - left.position.lng) * longitudeScale
  const dy = (right.position.lat - left.position.lat) * latitudeScale
  return Math.hypot(dx, dy)
}

function backgroundVehicleMissingGraceMs() {
  return Math.min(
    BACKGROUND_VEHICLE_MAX_MISSING_GRACE_MS,
    Math.max(BACKGROUND_VEHICLE_MIN_MISSING_GRACE_MS, backgroundVehicleObservedFrameMs * 4),
  )
}

function vehicleInsidePaddedViewport(vehicle: SumoRuntimeVehicle, map: MaplibreMap) {
  const bounds = map.getBounds()
  const lngPadding = Math.abs(bounds.getEast() - bounds.getWest()) * BACKGROUND_VEHICLE_VIEWPORT_PADDING_RATIO
  const latPadding = Math.abs(bounds.getNorth() - bounds.getSouth()) * BACKGROUND_VEHICLE_VIEWPORT_PADDING_RATIO
  return vehicle.position.lng >= bounds.getWest() - lngPadding
    && vehicle.position.lng <= bounds.getEast() + lngPadding
    && vehicle.position.lat >= bounds.getSouth() - latPadding
    && vehicle.position.lat <= bounds.getNorth() + latPadding
}

function acceptBackgroundVehicleFrame(frame: SumoRuntimeFrame | null) {
  if (!frame) return
  const frameKey = `${frame.runId}:${frame.sequence}`
  if (frameKey === backgroundVehicleFrameKey) {
    startBackgroundVehicleAnimation()
    return
  }
  if (backgroundVehicleRunId && backgroundVehicleRunId !== frame.runId) resetBackgroundVehicles()

  const now = performance.now()
  const observedFrameMs = backgroundVehicleLastFrameAt ? now - backgroundVehicleLastFrameAt : 250
  if (observedFrameMs > 0 && observedFrameMs < BACKGROUND_VEHICLE_MAX_MISSING_GRACE_MS) {
    backgroundVehicleObservedFrameMs = backgroundVehicleObservedFrameMs * 0.7 + observedFrameMs * 0.3
  }
  const transitionDurationMs = Math.min(
    BACKGROUND_VEHICLE_MAX_TRANSITION_MS,
    Math.max(
      BACKGROUND_VEHICLE_MIN_TRANSITION_MS,
      observedFrameMs,
      backgroundVehicleObservedFrameMs * 1.15,
    ),
  )
  for (const vehicle of frame.vehicles) {
    if (vehicle.targetBus) continue
    const vehicleId = vehicle.vehicleId || vehicle.id
    const previous = backgroundVehicleTracks.get(vehicleId)
    const rendered = previous ? interpolateBackgroundVehicle(previous, now) : vehicle
    const teleported = previous && vehicleDistanceMeters(rendered, vehicle) > BACKGROUND_VEHICLE_TELEPORT_M
    const from = teleported ? vehicle : rendered
    backgroundVehicleTracks.set(vehicleId, {
      vehicle,
      from: {
        lng: from.position.lng,
        lat: from.position.lat,
        angle: Number(from.angle ?? vehicle.angle ?? 0),
      },
      target: {
        lng: vehicle.position.lng,
        lat: vehicle.position.lat,
        angle: Number(vehicle.angle ?? from.angle ?? 0),
      },
      transitionStartedAt: now,
      transitionDurationMs: teleported ? 1 : transitionDurationMs,
      lastSeenAt: now,
      lastSeenSequence: Number(frame.sequence || 0),
    })
  }
  const missingGraceMs = backgroundVehicleMissingGraceMs()
  for (const [vehicleId, track] of backgroundVehicleTracks.entries()) {
    const missedSequences = Math.max(0, Number(frame.sequence || 0) - track.lastSeenSequence)
    if (missedSequences >= 3 && now - track.lastSeenAt > missingGraceMs) {
      backgroundVehicleTracks.delete(vehicleId)
    }
  }
  backgroundVehicleFrameKey = frameKey
  backgroundVehicleRunId = frame.runId
  backgroundVehicleLastFrameAt = now
  startBackgroundVehicleAnimation()
}

function renderBackgroundVehicles(now: number) {
  backgroundVehicleAnimationFrame = null
  if (!shouldRenderBackgroundVehicles()) {
    return
  }
  if (Date.now() - lastFrameAt.value > BACKGROUND_VEHICLE_STALE_MS) return
  if (now - backgroundVehicleLastRenderAt < BACKGROUND_VEHICLE_RENDER_INTERVAL_MS) {
    backgroundVehicleAnimationFrame = window.requestAnimationFrame(renderBackgroundVehicles)
    return
  }
  backgroundVehicleLastRenderAt = now
  const rendered: SumoRuntimeVehicle[] = []
  let needsAnotherFrame = false
  const missingGraceMs = backgroundVehicleMissingGraceMs()
  const map = mapRef.value
  if (!map) return
  for (const [vehicleId, track] of backgroundVehicleTracks.entries()) {
    const missingForMs = now - track.lastSeenAt
    if (missingForMs > missingGraceMs) {
      backgroundVehicleTracks.delete(vehicleId)
      continue
    }
    const vehicle = interpolateBackgroundVehicle(track, now)
    if (vehicleInsidePaddedViewport(vehicle, map)) rendered.push(vehicle)
    const transitionEndsAt = track.transitionStartedAt + track.transitionDurationMs
    if (now < transitionEndsAt || missingForMs < missingGraceMs) needsAnotherFrame = true
  }
  ;(map.getSource('runtime-background-vehicles') as GeoJSONSource | undefined)
    ?.setData(vehicleCollection(latestFrame.value, rendered))
  if (needsAnotherFrame) backgroundVehicleAnimationFrame = window.requestAnimationFrame(renderBackgroundVehicles)
}

function startBackgroundVehicleAnimation() {
  if (!shouldRenderBackgroundVehicles()) {
    cancelBackgroundVehicleAnimation()
    return
  }
  if (backgroundVehicleAnimationFrame === null) {
    backgroundVehicleAnimationFrame = window.requestAnimationFrame(renderBackgroundVehicles)
  }
}

function handleBackgroundVehicleZoom() {
  if (shouldRenderBackgroundVehicles()) startBackgroundVehicleAnimation()
  else cancelBackgroundVehicleAnimation()
  openStream()
}

function shouldAcceptStreamFrame(frame: SumoRuntimeFrame, expectedSceneId: number) {
  if (frame.sceneId !== expectedSceneId) return false
  const current = latestFrame.value
  if (!current) return true
  const candidateEpoch = Number(frame.executionEpoch ?? 0)
  const currentEpoch = Number(current.executionEpoch ?? 0)
  if (candidateEpoch > 0 && currentEpoch > 0 && candidateEpoch !== currentEpoch) {
    return candidateEpoch > currentEpoch
  }
  const candidateTimestamp = Number(frame.timestamp ?? 0)
  const currentTimestamp = Number(current.timestamp ?? 0)
  if (frame.runId !== current.runId) return candidateTimestamp > currentTimestamp
  if (frame.sequence !== current.sequence) return frame.sequence > current.sequence
  return candidateTimestamp > currentTimestamp
}

function updateRuntimeSources(frame: SumoRuntimeFrame | null) {
  acceptBackgroundVehicleFrame(frame)
  const map = mapRef.value
  if (!map || !mapReady.value) return
  if (
    !map.getLayer('runtime-lane-core')
    && !loading.value
    && Date.now() - lastMapRenderAttemptAt >= 1500
  ) {
    void renderMap()
    return
  }
  ;(map.getSource('runtime-stations') as GeoJSONSource | undefined)?.setData(stationCollection(frame))
  updateSignalSource(frame)
  ;(map.getSource('runtime-target-vehicles') as GeoJSONSource | undefined)?.setData(targetVehicleCollection(frame))
  ;(map.getSource('runtime-control-cues') as GeoJSONSource | undefined)?.setData(controlCueCollection(frame))
}

function startControlCueAnimation(cue: ControlVisualCue | null) {
  if (controlCueAnimationFrame !== null) {
    window.cancelAnimationFrame(controlCueAnimationFrame)
    controlCueAnimationFrame = null
  }
  const map = mapRef.value
  if (map?.getLayer('runtime-control-signal-flash')) {
    map.setPaintProperty('runtime-control-signal-flash', 'icon-opacity', 1)
  }
  if (!cue || !map || !mapReady.value) return
  const startedAt = performance.now()
  const animate = (now: number) => {
    if (props.activeControlCue?.commandId !== cue.commandId || !map.getLayer('runtime-control-cue-pulse')) {
      if (map.getLayer('runtime-control-signal-flash')) {
        map.setPaintProperty('runtime-control-signal-flash', 'icon-opacity', 1)
      }
      controlCueAnimationFrame = null
      return
    }
    const elapsed = Math.max(0, now - startedAt)
    if (elapsed >= CONTROL_CUE_DURATION_MS) {
      if (map.getLayer('runtime-control-signal-flash')) {
        map.setPaintProperty('runtime-control-signal-flash', 'icon-opacity', 1)
      }
      controlCueAnimationFrame = null
      return
    }
    const wave = Math.min(1, Math.max(0, (elapsed % 600) / 600))
    const fade = Math.min(1, Math.max(0, 1 - wave))
    map.setPaintProperty('runtime-control-cue-pulse', 'circle-radius', 14 + wave * 20)
    map.setPaintProperty('runtime-control-cue-pulse', 'circle-opacity', 0.32 * fade)
    map.setPaintProperty('runtime-control-cue-pulse', 'circle-stroke-opacity', fade)
    if (map.getLayer('runtime-control-signal-flash')) {
      const flash = Math.floor(elapsed / 300) % 2 === 0
      map.setPaintProperty('runtime-control-signal-flash', 'icon-opacity', flash ? 1 : 0.38)
    }
    controlCueAnimationFrame = window.requestAnimationFrame(animate)
  }
  controlCueAnimationFrame = window.requestAnimationFrame(animate)
}

function updateSignalSource(frame: SumoRuntimeFrame | null) {
  const map = mapRef.value
  if (!map || !mapReady.value) return
  const signals = signalCollection(frame)
  const nextSignalFingerprint = signals.features
    .map((feature) => {
      const properties = feature.properties ?? {}
      return [
        properties.tlLogicId,
        properties.aspect,
        properties.remainingS,
        properties.phaseIndex,
        properties.rawState,
        properties.extensionS,
      ].join(':')
    })
    .join('|')
  if (nextSignalFingerprint !== signalSourceFingerprint) {
    signalSourceFingerprint = nextSignalFingerprint
    ;(map.getSource('runtime-signals') as GeoJSONSource | undefined)?.setData(signals)
  }
}

function addOrUpdateSource(map: MaplibreMap, id: string, data: RuntimeCollection) {
  const source = map.getSource(id) as GeoJSONSource | undefined
  if (source) source.setData(data)
  else map.addSource(id, { type: 'geojson', data })
}

function clearLayers(map: MaplibreMap) {
  for (const id of [
    'runtime-control-cue-label', 'runtime-control-cue-pulse',
    'runtime-control-signal-flash',
    'runtime-signal-details', 'runtime-signal-labels', 'runtime-signal-heads', 'runtime-signal-extension', 'runtime-signal-leaders',
    'runtime-station-labels', 'runtime-station-markers', 'runtime-station-halos',
    'runtime-bus-labels', 'runtime-target-vehicles', 'runtime-target-bus-halo', 'runtime-vehicles',
    'runtime-vehicle-density', 'runtime-junction-centers', 'runtime-junction-outlines', 'runtime-junction-areas',
    'runtime-lane-core', 'runtime-lane-glow',
  ]) {
    if (map.getLayer(id)) map.removeLayer(id)
  }
  popupRef.value?.remove()
  popupRef.value = null
}

function fitBounds(map: MaplibreMap, bounds: [number, number, number, number]) {
  if (!bounds?.every(Number.isFinite)) return
  map.fitBounds([[bounds[0], bounds[1]], [bounds[2], bounds[3]]], { padding: 54, duration: 450, maxZoom: 18 })
}

function corridorBounds(lanes: RuntimeCollection): [number, number, number, number] | null {
  const corridorEdges = new Set(props.mapConfig?.corridor.edges ?? [])
  const points: number[][] = []
  lanes.features.forEach((feature) => {
    const edgeId = String(feature.properties?.edgeId ?? feature.properties?.laneId ?? '').replace(/_\d+$/, '')
    if (!corridorEdges.has(edgeId)) return
    collectCoordinates(feature.geometry, points)
  })
  ;(props.mapConfig?.junctions ?? []).forEach((junction) => {
    points.push([junction.position.lng, junction.position.lat])
    points.push([junction.signalAnchor.lng, junction.signalAnchor.lat])
  })
  ;(props.mapConfig?.stations ?? []).forEach((station) => {
    points.push([station.position.lng, station.position.lat])
  })
  if (!points.length) return null
  const lngs = points.map((point) => point[0])
  const lats = points.map((point) => point[1])
  return [Math.min(...lngs), Math.min(...lats), Math.max(...lngs), Math.max(...lats)]
}

function collectCoordinates(geometry: Geometry, points: number[][]) {
  if (geometry.type === 'GeometryCollection') {
    geometry.geometries.forEach((item) => collectCoordinates(item, points))
    return
  }
  collectNestedCoordinates(geometry.coordinates, points)
}

function collectNestedCoordinates(value: unknown, points: number[][]) {
  if (Array.isArray(value) && value.length >= 2 && typeof value[0] === 'number' && typeof value[1] === 'number') {
    points.push([value[0], value[1]])
    return
  }
  if (Array.isArray(value)) value.forEach((item) => collectNestedCoordinates(item, points))
}

function bindSignalPopup(map: MaplibreMap) {
  map.off('click', 'runtime-signal-heads', handleSignalClick)
  map.off('mouseenter', 'runtime-signal-heads', handleInteractiveEnter)
  map.off('mouseleave', 'runtime-signal-heads', handleInteractiveLeave)
  map.on('click', 'runtime-signal-heads', handleSignalClick)
  map.on('mouseenter', 'runtime-signal-heads', handleInteractiveEnter)
  map.on('mouseleave', 'runtime-signal-heads', handleInteractiveLeave)
}

function bindVehiclePopup(map: MaplibreMap) {
  for (const layerId of ['runtime-vehicles', 'runtime-target-vehicles']) {
    map.off('click', layerId, handleVehicleClick)
    map.off('mouseenter', layerId, handleInteractiveEnter)
    map.off('mouseleave', layerId, handleInteractiveLeave)
    map.on('click', layerId, handleVehicleClick)
    map.on('mouseenter', layerId, handleInteractiveEnter)
    map.on('mouseleave', layerId, handleInteractiveLeave)
  }
}

function bindStationPopup(map: MaplibreMap) {
  map.off('click', 'runtime-station-markers', handleStationClick)
  map.off('mouseenter', 'runtime-station-markers', handleInteractiveEnter)
  map.off('mouseleave', 'runtime-station-markers', handleInteractiveLeave)
  map.on('click', 'runtime-station-markers', handleStationClick)
  map.on('mouseenter', 'runtime-station-markers', handleInteractiveEnter)
  map.on('mouseleave', 'runtime-station-markers', handleInteractiveLeave)
}

function handleInteractiveEnter() {
  const map = mapRef.value
  if (map) map.getCanvas().style.cursor = 'pointer'
}

function handleInteractiveLeave() {
  const map = mapRef.value
  if (map) map.getCanvas().style.cursor = ''
}

function handleSignalClick(event: FeatureClickEvent) {
  const map = mapRef.value
  const feature = event.features?.[0]
  if (!map || !feature || feature.geometry.type !== 'Point') return
  const properties = feature.properties ?? {}
  const coordinates = (feature.geometry as Point).coordinates as [number, number]
  const extension = Number(properties.extensionS ?? 0)
  popupRef.value?.remove()
  popupRef.value = new maplibregl.Popup({ closeButton: true, className: 'runtime-signal-popup', offset: 18 })
    .setLngLat(coordinates)
    .setHTML(
      `<strong>${escapeHtml(String(properties.junctionId ?? '信号路口'))}</strong>` +
      `<span>${escapeHtml(String(properties.movementLabel ?? 'J9→J12 走廊方向灯态'))}</span>` +
      `<small>相位 ${escapeHtml(String(properties.phaseIndex ?? '-'))} · 剩余 ${escapeHtml(String(properties.remainingS ?? '-'))}s</small>` +
      `<small>Program ${escapeHtml(String(properties.programId ?? '-'))}</small>` +
      `<small>RYG ${escapeHtml(String(properties.rawState ?? '-'))}</small>` +
      `<small>下一切换 ${escapeHtml(String(properties.nextSwitchSimTimeS ?? '-'))}s${extension > 0 ? ` · 绿延 +${extension}s` : ''}</small>` +
      `<small>更新时间 ${formatTimestamp(Number(properties.updatedAt ?? 0))} · 仿真 ${escapeHtml(String(properties.simTimeS ?? '-'))}s</small>`,
    )
    .addTo(map)
}

function handleVehicleClick(event: FeatureClickEvent) {
  const map = mapRef.value
  const feature = event.features?.[0]
  if (!map || !feature || feature.geometry.type !== 'Point') return
  const properties = feature.properties ?? {}
  const coordinates = (feature.geometry as Point).coordinates as [number, number]
  const vehicleId = String(properties.vehicleId ?? properties.id ?? '车辆')
  const speed = Number(properties.speedKph ?? 0)
  const guidanceTarget = Number(properties.guidanceTargetKph ?? -1)
  const guidanceDuration = Number(properties.guidanceDurationS ?? 0)
  const targetLabel = properties.targetBus === true || properties.targetBus === 'true' ? '目标公交' : '仿真车辆'
  popupRef.value?.remove()
  popupRef.value = new maplibregl.Popup({ closeButton: true, className: 'runtime-signal-popup', offset: 14 })
    .setLngLat(coordinates)
    .setHTML(
      `<strong>${escapeHtml(vehicleId)}</strong>` +
      `<span>${targetLabel} · 当前 ${Number.isFinite(speed) ? speed.toFixed(1) : '-'} km/h</span>` +
      `${guidanceTarget >= 0 ? `<small>引导目标 ${guidanceTarget.toFixed(1)} km/h · ${escapeHtml(String(properties.guidanceStatus ?? '执行中'))}</small>` : ''}` +
      `${guidanceTarget >= 0 ? `<small>触发 仿真 ${escapeHtml(String(properties.guidanceTriggerSimTimeS ?? '-'))}s · 有效 ${guidanceDuration.toFixed(1)}s</small>` : ''}` +
      `<small>线路 ${escapeHtml(String(properties.routeId ?? '-'))}</small>` +
      `<small>边 ${escapeHtml(String(properties.edgeId ?? '-'))} · 车道 ${escapeHtml(String(properties.laneId ?? '-'))}</small>` +
      `<small>仿真 ${escapeHtml(String(properties.simTimeS ?? '-'))}s</small>`,
    )
    .addTo(map)
}

function handleStationClick(event: FeatureClickEvent) {
  const map = mapRef.value
  const feature = event.features?.[0]
  if (!map || !feature || feature.geometry.type !== 'Point') return
  const properties = feature.properties ?? {}
  const coordinates = (feature.geometry as Point).coordinates as [number, number]
  const recent = properties.recent === true || properties.recent === 'true'
  popupRef.value?.remove()
  popupRef.value = new maplibregl.Popup({ closeButton: true, className: 'runtime-signal-popup', offset: 12 })
    .setLngLat(coordinates)
    .setHTML(
      `<strong>${escapeHtml(String(properties.name ?? properties.stationId ?? '虚拟站'))}</strong>` +
      `<span>车道 ${escapeHtml(String(properties.laneId ?? '-'))}</span>` +
      `<small>范围 ${escapeHtml(String(properties.startPosM ?? '-'))}m - ${escapeHtml(String(properties.endPosM ?? '-'))}m</small>` +
      `${recent ? `<small>${escapeHtml(String(properties.eventBusId ?? '公交'))} ${escapeHtml(String(properties.eventLabel ?? '站点事件'))} · 仿真 ${escapeHtml(String(properties.eventSimTimeS ?? '-'))}s</small>` : ''}`,
    )
    .addTo(map)
}

function formatTimestamp(value: number) {
  if (!Number.isFinite(value) || value <= 0) return '-'
  return new Date(value).toLocaleTimeString('zh-CN', { hour12: false })
}

function rotateMap(delta: number | null) {
  const map = mapRef.value
  if (!map) return
  map.easeTo({
    bearing: delta === null ? 0 : map.getBearing() + delta,
    duration: 220,
  })
}

function retryMap() {
  if (!hasMap.value) return
  error.value = ''
  void renderMap()
}

async function loadRuntimeSettings() {
  if (!props.sceneId) return
  try {
    const settings = await fetchSumoRuntimeSettings(props.sceneId)
    speedRate.value = settings.speedRate
  } catch {
    // The SSE frame remains authoritative when the settings endpoint is temporarily unavailable.
  }
}

async function setSpeedRate(value: 1 | 2 | 4) {
  if (!props.sceneId || !props.running || speedRateBusy.value || speedRate.value === value) return
  speedRateBusy.value = true
  try {
    const settings = await updateSumoRuntimeSettings(props.sceneId, value)
    speedRate.value = settings.speedRate
    error.value = ''
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : 'SUMO 档位切换失败'
  } finally {
    speedRateBusy.value = false
  }
}

function openStream() {
  if (!props.running || !props.sceneId || document.hidden) {
    closeStream()
    return
  }
  const params = new URLSearchParams()
  if (props.controlTaskId) params.set('controlTaskId', String(props.controlTaskId))
  const includeBackground = shouldRenderBackgroundVehicles()
  if (includeBackground) params.set('includeBackground', '1')
  const base = getMonitorApiBaseUrl()
  const url = `${base}/api/sensor/scenes/${props.sceneId}/runtime/stream?${params}`
  const nextStreamKey = `${props.sceneId}:${props.controlTaskId ?? 0}:${includeBackground ? 1 : 0}`
  if (eventSourceRef.value && eventSourceKey === nextStreamKey) return
  closeStream()
  const generation = eventSourceGeneration
  const expectedSceneId = props.sceneId
  const source = new EventSource(url)
  eventSourceKey = nextStreamKey
  streamRecovering.value = false
  source.addEventListener('frame', (event) => {
    if (generation !== eventSourceGeneration || source !== eventSourceRef.value) return
    try {
      const frame = JSON.parse((event as MessageEvent).data) as SumoRuntimeFrame
      if (!shouldAcceptStreamFrame(frame, expectedSceneId)) return
      latestFrame.value = frame
      if ([1, 2, 4].includes(Number(frame.speedRate))) {
        speedRate.value = Number(frame.speedRate) as 1 | 2 | 4
      }
      lastFrameAt.value = Date.now()
      staleClock.value = lastFrameAt.value
      streamRecovering.value = false
      error.value = ''
      updateRuntimeSources(frame)
      emit('frame', frame)
    } catch {
      streamRecovering.value = true
    }
  })
  source.onerror = () => {
    if (generation !== eventSourceGeneration || source !== eventSourceRef.value) return
    if (props.running && !document.hidden) streamRecovering.value = true
  }
  eventSourceRef.value = source
}

function closeStream() {
  eventSourceGeneration += 1
  eventSourceRef.value?.close()
  eventSourceRef.value = null
  eventSourceKey = ''
  streamRecovering.value = false
}

function handleVisibility() {
  if (document.hidden) {
    closeStream()
    cancelBackgroundVehicleAnimation()
    clearBackgroundVehicleSource()
  } else {
    openStream()
    startBackgroundVehicleAnimation()
  }
}

function escapeHtml(value: string) {
  return value.replace(/[&<>"']/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char] ?? char)
}

watch(
  [() => props.mapConfig?.webMap?.lanesUrl, () => props.sceneId],
  async ([, sceneId], [, previousSceneId]) => {
    const sceneChanged = sceneId !== previousSceneId
    if (sceneChanged) {
      resetBackgroundVehicles()
      latestFrame.value = null
      lastFrameAt.value = 0
      signalCache.clear()
      signalSourceFingerprint = ''
    }
    await nextTick()
    if (sceneChanged && mapRef.value && mapReady.value && !hasMap.value) {
      clearLayers(mapRef.value)
    }
    if (hasMap.value) {
      initMap()
      await renderMap()
    }
  },
)

watch([() => props.running, () => props.sceneId, () => props.controlTaskId], ([, sceneId, taskId], [, previousSceneId, previousTaskId]) => {
  if (sceneId !== previousSceneId || taskId !== previousTaskId) {
    resetBackgroundVehicles()
    latestFrame.value = null
    lastFrameAt.value = 0
    signalCache.clear()
    signalSourceFingerprint = ''
  }
  if (!props.running) resetBackgroundVehicles()
  void loadRuntimeSettings()
  openStream()
})

watch(
  () => props.activeControlCue,
  (cue, previous) => {
    const map = mapRef.value
    if (map && mapReady.value) {
      ;(map.getSource('runtime-control-cues') as GeoJSONSource | undefined)?.setData(controlCueCollection(latestFrame.value))
    }
    if (cue?.commandId !== previous?.commandId) startControlCueAnimation(cue ?? null)
  },
)

onMounted(async () => {
  await nextTick()
  initMap()
  await loadRuntimeSettings()
  openStream()
  document.addEventListener('visibilitychange', handleVisibility)
  staleTimer = window.setInterval(() => {
    staleClock.value = Date.now()
    updateSignalSource(null)
  }, 500)
})

onBeforeUnmount(() => {
  closeStream()
  document.removeEventListener('visibilitychange', handleVisibility)
  if (staleTimer !== null) window.clearInterval(staleTimer)
  if (controlCueAnimationFrame !== null) window.cancelAnimationFrame(controlCueAnimationFrame)
  disposeMap()
})
</script>

<template>
  <article class="sense-visual-card camera control-simulation-card runtime-map-card">
    <div class="sense-visual-card-head">
      <strong>{{ title }}</strong>
      <span>{{ subtitle }}</span>
      <div class="runtime-map-toolbar">
        <div class="runtime-speed-switch" aria-label="SUMO 仿真速度">
          <button
            v-for="rate in ([1, 2, 4] as const)"
            :key="rate"
            type="button"
            :class="{ active: speedRate === rate }"
            :disabled="!running || speedRateBusy"
            :title="`切换到 ${rate} 倍仿真速度`"
            @click="setSpeedRate(rate)"
          >
            {{ rate }}x
          </button>
        </div>
        <div class="runtime-bearing-controls" aria-label="地图方向" title="可右键拖动或双指旋转地图">
          <button type="button" title="向左旋转 15 度" aria-label="向左旋转 15 度" @click="rotateMap(-15)">↶</button>
          <button type="button" title="恢复北向" aria-label="恢复北向" @click="rotateMap(null)">N</button>
          <button type="button" title="向右旋转 15 度" aria-label="向右旋转 15 度" @click="rotateMap(15)">↷</button>
        </div>
      </div>
      <i :class="['runtime-stream-state', { delayed: streamDelayed && !streamInterrupted, interrupted: streamInterrupted }]">{{ streamLabel }}</i>
    </div>
    <div class="sense-visual-media control-simulation-media runtime-map-media">
      <div ref="containerRef" class="runtime-map-canvas"></div>
      <img v-if="!hasMap && fallbackUrl" class="runtime-map-fallback" :src="fallbackUrl" :alt="title" />
      <div v-else-if="!hasMap" class="sense-result-empty">
        <strong>暂无仿真地图</strong>
        <span>启动 SUMO 感知流后显示实时车辆与信号灯。</span>
      </div>
      <div v-if="loading" class="runtime-map-status">加载路网</div>
      <div v-if="error" class="runtime-map-status error">
        <span>{{ error }}</span>
        <button v-if="!loading && hasMap" type="button" @click="retryMap">重试</button>
      </div>
      <div v-if="latestFrame" class="runtime-map-clock">仿真 {{ latestFrame.simTimeS.toFixed(1) }}s</div>
    </div>
  </article>
</template>
