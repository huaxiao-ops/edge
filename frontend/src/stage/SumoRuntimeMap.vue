<script setup lang="ts">
import 'maplibre-gl/dist/maplibre-gl.css'
import type { FeatureCollection, Geometry, Point } from 'geojson'
import maplibregl, { type GeoJSONSource, type Map as MaplibreMap, type MapMouseEvent } from 'maplibre-gl'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import type {
  ControlRuntimeMapConfig,
  SumoRuntimeFrame,
} from '../lib/controlApi'
import { getMonitorApiBaseUrl, resolveMonitorAssetUrl } from '../lib/workspaceApi'

type RuntimeCollection = FeatureCollection<Geometry, Record<string, unknown>>
type FeatureClickEvent = MapMouseEvent & { features?: Array<{ geometry: Geometry; properties?: Record<string, unknown> }> }

const props = defineProps<{
  sceneId?: number | null
  controlTaskId?: number | null
  running: boolean
  mapConfig?: ControlRuntimeMapConfig | null
  fallbackUrl?: string
  title: string
  subtitle: string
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
let staleTimer: number | null = null

const hasMap = computed(() => Boolean(props.mapConfig?.webMap?.lanesUrl))
const streamStale = computed(() => props.running && lastFrameAt.value > 0 && staleClock.value - lastFrameAt.value > 1500)
const streamLabel = computed(() => {
  if (streamStale.value) return '数据中断'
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
  if (!containerRef.value || mapRef.value || !hasMap.value) return
  const map = new maplibregl.Map({
    container: containerRef.value,
    style: emptyStyle(),
    center: [0, 0],
    zoom: 15,
    maxZoom: 22,
    pitch: 0,
    attributionControl: false,
  })
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right')
  map.on('load', () => {
    mapReady.value = true
    registerSignalImages(map)
    registerVehicleImages(map)
    void renderMap()
  })
  mapRef.value = map
  resizeObserverRef.value = new ResizeObserver(() => map.resize())
  resizeObserverRef.value.observe(containerRef.value)
}

async function renderMap() {
  const map = mapRef.value
  const webMap = props.mapConfig?.webMap
  if (!map || !mapReady.value || !webMap) return
  loading.value = true
  error.value = ''
  try {
    const lanes = await fetchJson<RuntimeCollection>(webMap.lanesUrl)
    clearLayers(map)
    addOrUpdateSource(map, 'runtime-lanes', lanes)
    addOrUpdateSource(map, 'runtime-junctions', junctionCollection())
    addOrUpdateSource(map, 'runtime-signal-leaders', signalLeaderCollection())
    addOrUpdateSource(map, 'runtime-signals', signalCollection(null))
    addOrUpdateSource(map, 'runtime-vehicles', vehicleCollection(null))
    addRoadnetLayers(map)
    addRuntimeLayers(map)
    fitBounds(map, corridorBounds(lanes) ?? webMap.bounds)
    updateRuntimeSources(latestFrame.value)
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '实时地图加载失败'
  } finally {
    loading.value = false
  }
}

async function fetchJson<T>(url: string): Promise<T> {
  const response = await fetch(resolveMonitorAssetUrl(url), { cache: 'no-cache' })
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
    id: 'runtime-vehicle-density',
    type: 'heatmap',
    source: 'runtime-vehicles',
    maxzoom: 17.2,
    filter: ['==', ['get', 'targetBus'], false],
    paint: {
      'heatmap-weight': 1,
      'heatmap-intensity': ['interpolate', ['linear'], ['zoom'], 10, 0.85, 15, 1.05, 17.2, 0.8],
      'heatmap-radius': ['interpolate', ['linear'], ['zoom'], 10, 11, 15, 18, 17.2, 24],
      'heatmap-opacity': ['interpolate', ['linear'], ['zoom'], 10, 0.34, 14.5, 0.3, 17.2, 0],
      'heatmap-color': [
        'interpolate',
        ['linear'],
        ['heatmap-density'],
        0,
        'rgba(44, 149, 205, 0)',
        0.24,
        'rgba(44, 149, 205, 0)',
        0.46,
        'rgba(44, 149, 205, .22)',
        0.7,
        'rgba(38, 213, 255, .42)',
        0.88,
        'rgba(92, 232, 185, .52)',
        1,
        'rgba(250, 204, 21, .62)',
      ],
    },
  })
  map.addLayer({
    id: 'runtime-vehicles',
    type: 'symbol',
    source: 'runtime-vehicles',
    minzoom: 14.5,
    filter: ['==', ['get', 'targetBus'], false],
    layout: {
      'icon-image': 'runtime-vehicle-normal',
      'icon-size': ['interpolate', ['linear'], ['zoom'], 14.5, 0.48, 17, 0.64, 21, 0.86],
      'icon-rotate': ['get', 'angle'],
      'icon-rotation-alignment': 'map',
      'icon-pitch-alignment': 'map',
      'icon-allow-overlap': false,
      'icon-ignore-placement': false,
      'icon-padding': 2,
      'symbol-sort-key': ['get', 'displayPriority'],
    },
  })
  map.addLayer({
    id: 'runtime-target-bus-halo',
    type: 'circle',
    source: 'runtime-vehicles',
    filter: ['==', ['get', 'targetBus'], true],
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
    source: 'runtime-vehicles',
    filter: ['==', ['get', 'targetBus'], true],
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
    source: 'runtime-vehicles',
    minzoom: 15,
    filter: ['==', ['get', 'targetBus'], true],
    layout: {
      'text-field': ['concat', ['get', 'vehicleId'], '  ', ['get', 'speedLabel']],
      'text-size': ['interpolate', ['linear'], ['zoom'], 13, 9, 18, 11, 21, 13],
      'text-offset': [0, 1.3],
      'text-anchor': 'top',
      'text-allow-overlap': false,
      'text-ignore-placement': false,
    },
    paint: { 'text-color': '#fff5a6', 'text-halo-color': '#061324', 'text-halo-width': 1.5 },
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
      'text-field': ['get', 'label'],
      'text-size': ['interpolate', ['linear'], ['zoom'], 10, 10, 16, 12, 20, 14],
      'text-variable-anchor': ['top', 'right', 'bottom', 'left'],
      'text-radial-offset': 1.45,
      'text-justify': 'auto',
      'text-allow-overlap': false,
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
      'text-allow-overlap': false,
    },
    paint: {
      'text-color': '#8fdcf5',
      'text-halo-color': '#061324',
      'text-halo-width': 1.5,
    },
  })
  bindSignalPopup(map)
  bindVehiclePopup(map)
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

function closeCoordinateRing(points: number[][]) {
  if (!points.length) return points
  const first = points[0]
  const last = points[points.length - 1]
  if (first[0] === last[0] && first[1] === last[1]) return points
  return [...points, [...first]]
}

function signalCollection(frame: SumoRuntimeFrame | null): RuntimeCollection {
  const dynamic = new Map((frame?.signals ?? []).map((item) => [item.tlLogicId, item]))
  return {
    type: 'FeatureCollection',
    features: (props.mapConfig?.junctions ?? []).map((junction) => {
      const signal = dynamic.get(junction.tlLogicId)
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
          nextSwitchSimTimeS: signal?.nextSwitchSimTimeS ?? -1,
          extensionS: extension,
          simTimeS: signal?.simTimeS ?? -1,
          updatedAt: frame?.timestamp ?? 0,
        },
      }
    }),
  }
}

function vehicleCollection(frame: SumoRuntimeFrame | null): RuntimeCollection {
  return {
    type: 'FeatureCollection',
    features: (frame?.vehicles ?? []).map((vehicle) => ({
      type: 'Feature',
      id: vehicle.id,
      geometry: { type: 'Point', coordinates: [vehicle.position.lng, vehicle.position.lat] },
      properties: {
        ...vehicle,
        position: undefined,
        targetBus: Boolean(vehicle.targetBus),
        speedLabel: `${Number(vehicle.speedKph ?? 0).toFixed(1)} km/h`,
        simTimeS: frame?.simTimeS ?? -1,
        displayPriority: stableVehiclePriority(vehicle.vehicleId || vehicle.id),
      },
    })),
  }
}

function stableVehiclePriority(vehicleId: string) {
  let hash = 0
  for (let index = 0; index < vehicleId.length; index += 1) {
    hash = (hash * 31 + vehicleId.charCodeAt(index)) >>> 0
  }
  return hash
}

function updateRuntimeSources(frame: SumoRuntimeFrame | null) {
  const map = mapRef.value
  if (!map || !mapReady.value) return
  ;(map.getSource('runtime-signal-leaders') as GeoJSONSource | undefined)?.setData(signalLeaderCollection())
  ;(map.getSource('runtime-signals') as GeoJSONSource | undefined)?.setData(signalCollection(frame))
  ;(map.getSource('runtime-vehicles') as GeoJSONSource | undefined)?.setData(vehicleCollection(frame))
}

function addOrUpdateSource(map: MaplibreMap, id: string, data: RuntimeCollection) {
  const source = map.getSource(id) as GeoJSONSource | undefined
  if (source) source.setData(data)
  else map.addSource(id, { type: 'geojson', data })
}

function clearLayers(map: MaplibreMap) {
  for (const id of [
    'runtime-signal-details', 'runtime-signal-heads', 'runtime-signal-extension', 'runtime-signal-leaders',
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
      `<span>相位 ${escapeHtml(String(properties.phaseIndex ?? '-'))} · 剩余 ${escapeHtml(String(properties.remainingS ?? '-'))}s</span>` +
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
  const targetLabel = properties.targetBus === true || properties.targetBus === 'true' ? '目标公交' : '仿真车辆'
  popupRef.value?.remove()
  popupRef.value = new maplibregl.Popup({ closeButton: true, className: 'runtime-signal-popup', offset: 14 })
    .setLngLat(coordinates)
    .setHTML(
      `<strong>${escapeHtml(vehicleId)}</strong>` +
      `<span>${targetLabel} · ${Number.isFinite(speed) ? speed.toFixed(1) : '-'} km/h</span>` +
      `<small>线路 ${escapeHtml(String(properties.routeId ?? '-'))}</small>` +
      `<small>边 ${escapeHtml(String(properties.edgeId ?? '-'))} · 车道 ${escapeHtml(String(properties.laneId ?? '-'))}</small>` +
      `<small>仿真 ${escapeHtml(String(properties.simTimeS ?? '-'))}s</small>`,
    )
    .addTo(map)
}

function formatTimestamp(value: number) {
  if (!Number.isFinite(value) || value <= 0) return '-'
  return new Date(value).toLocaleTimeString('zh-CN', { hour12: false })
}

function openStream() {
  closeStream()
  if (!props.running || !props.sceneId || document.hidden) return
  const params = new URLSearchParams()
  if (props.controlTaskId) params.set('controlTaskId', String(props.controlTaskId))
  const base = getMonitorApiBaseUrl()
  const url = `${base}/api/sensor/scenes/${props.sceneId}/runtime/stream?${params}`
  const source = new EventSource(url)
  source.addEventListener('frame', (event) => {
    try {
      const frame = JSON.parse((event as MessageEvent).data) as SumoRuntimeFrame
      if (frame.sceneId !== props.sceneId) return
      latestFrame.value = frame
      lastFrameAt.value = Date.now()
      staleClock.value = lastFrameAt.value
      error.value = ''
      updateRuntimeSources(frame)
      emit('frame', frame)
    } catch {
      error.value = '实时帧解析失败'
    }
  })
  source.onerror = () => {
    if (props.running && !document.hidden) error.value = '实时连接恢复中'
  }
  eventSourceRef.value = source
}

function closeStream() {
  eventSourceRef.value?.close()
  eventSourceRef.value = null
}

function handleVisibility() {
  if (document.hidden) closeStream()
  else openStream()
}

function escapeHtml(value: string) {
  return value.replace(/[&<>"']/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char] ?? char)
}

watch(
  [() => props.mapConfig?.webMap?.lanesUrl, () => props.sceneId],
  async () => {
    latestFrame.value = null
    lastFrameAt.value = 0
    closeStream()
    if (!mapRef.value && hasMap.value) {
      await nextTick()
      initMap()
    } else {
      await renderMap()
    }
    openStream()
  },
)

watch([() => props.running, () => props.controlTaskId], () => openStream())

onMounted(async () => {
  await nextTick()
  initMap()
  openStream()
  document.addEventListener('visibilitychange', handleVisibility)
  staleTimer = window.setInterval(() => { staleClock.value = Date.now() }, 500)
})

onBeforeUnmount(() => {
  closeStream()
  document.removeEventListener('visibilitychange', handleVisibility)
  if (staleTimer !== null) window.clearInterval(staleTimer)
  resizeObserverRef.value?.disconnect()
  popupRef.value?.remove()
  mapRef.value?.remove()
})
</script>

<template>
  <article class="sense-visual-card camera control-simulation-card runtime-map-card">
    <div class="sense-visual-card-head">
      <strong>{{ title }}</strong>
      <span>{{ subtitle }}</span>
      <i :class="['runtime-stream-state', { stale: streamStale }]">{{ streamLabel }}</i>
    </div>
    <div class="sense-visual-media control-simulation-media runtime-map-media">
      <div v-if="hasMap" ref="containerRef" class="runtime-map-canvas"></div>
      <img v-else-if="fallbackUrl" :src="fallbackUrl" :alt="title" />
      <div v-else class="sense-result-empty">
        <strong>暂无仿真地图</strong>
        <span>启动 SUMO 感知流后显示实时车辆与信号灯。</span>
      </div>
      <div v-if="loading" class="runtime-map-status">加载路网</div>
      <div v-if="error" class="runtime-map-status error">{{ error }}</div>
      <div v-if="latestFrame" class="runtime-map-clock">仿真 {{ latestFrame.simTimeS.toFixed(1) }}s</div>
    </div>
  </article>
</template>
