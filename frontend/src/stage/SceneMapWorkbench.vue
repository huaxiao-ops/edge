<script setup lang="ts">
import 'maplibre-gl/dist/maplibre-gl.css'
import type { FeatureCollection, Geometry } from 'geojson'
import maplibregl, {
  type GeoJSONSource,
  type LngLatBoundsLike,
  type Map as MaplibreMap,
  type MapMouseEvent,
} from 'maplibre-gl'
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import type {
  SceneCoverageArea,
  SceneMapPosition,
  SceneSpatialBinding,
} from '../data/monitorData'
import type {
  SceneMapConfig,
  SceneMapFeatureCollection,
  SceneMapSource,
} from '../lib/adapterApi'
import { resolveMonitorAssetUrl } from '../lib/workspaceApi'

type WorkMode = 'browse' | 'rotate' | 'place' | 'select' | 'coverage'
type CoverageType = 'Polygon' | 'Circle' | 'Sector'
type MapCollection = FeatureCollection<Geometry, Record<string, unknown>>
const props = defineProps<{
  sceneId?: number | null
  sceneName?: string
  mapConfig?: SceneMapConfig | null
  bindingDraft?: SceneSpatialBinding | null
  editing: boolean
}>()

const emit = defineEmits<{
  'update:bindingDraft': [value: SceneSpatialBinding]
  selectBinding: [bindingId: string]
}>()

const containerRef = ref<HTMLDivElement | null>(null)
const mapRef = shallowRef<MaplibreMap | null>(null)
const popupRef = shallowRef<maplibregl.Popup | null>(null)
const mapReady = ref(false)
const loading = ref(false)
const error = ref('')
const mode = ref<WorkMode>('browse')
const coverageType = ref<CoverageType>('Circle')
const polygonPoints = ref<Array<[number, number]>>([])
const coverageCenter = ref<[number, number] | null>(null)
const layerVisibility = ref({
  roadnet: true,
  coverage: true,
  bindings: true,
  objects: true,
})
const basemapFailed = ref(false)
let renderVersion = 0
let activeBaseStyleKey = 'offline'
let rotationCanvas: HTMLCanvasElement | null = null
let rotatePointerId: number | null = null
let rotateStartX = 0
let rotateStartBearing = 0
let suppressNextMapClick = false

const coordinateLabel = computed(() => props.mapConfig?.coordinateReference.label ?? '工程坐标')
const pendingCount = computed(() => props.mapConfig?.status.unboundDeviceCount ?? 0)
const interactionHint = computed(() => {
  if (mode.value === 'rotate') return '旋转视图'
  if (mode.value === 'place') return '点击地图放置目标点位'
  if (mode.value === 'select') return '点击道路、车道或路口建立绑定'
  if (mode.value === 'coverage') {
    if (coverageType.value === 'Polygon') return '逐点绘制，双击完成覆盖区'
    return coverageCenter.value ? '点击确定半径和朝向' : '点击确定覆盖区中心'
  }
  return '点击地图对象查看接入详情'
})

function emptyCollection(): MapCollection {
  return { type: 'FeatureCollection', features: [] }
}

function createOfflineStyle(): maplibregl.StyleSpecification {
  return {
    version: 8,
    sources: {},
    layers: [
      {
        id: 'scene-background',
        type: 'background',
        paint: { 'background-color': '#061324' },
      },
    ],
    glyphs: 'https://demotiles.maplibre.org/font/{fontstack}/{range}.pbf',
  }
}

function initMap() {
  if (!containerRef.value || mapRef.value) return
  const map = new maplibregl.Map({
    container: containerRef.value,
    style: createOfflineStyle(),
    center: [0, 0],
    zoom: 13,
    pitch: 0,
    maxZoom: 22,
    attributionControl: false,
  })
  map.dragRotate.disable()
  map.touchZoomRotate.disableRotation()
  map.keyboard.disableRotation()
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right')
  map.on('load', () => {
    mapReady.value = true
    bindMapEvents(map)
    void renderConfig()
  })
  map.on('error', (event) => {
    if (!props.mapConfig?.basemap.available || basemapFailed.value) return
    const message = String(event.error?.message || '')
    if (message.includes('tile') || message.includes('style') || message.includes('source')) {
      basemapFailed.value = true
    }
  })
  mapRef.value = map
}

function bindMapEvents(map: MaplibreMap) {
  map.on('click', handleMapClick)
  map.on('dblclick', handleMapDoubleClick)
  bindRotationGesture(map)
  map.on('mousemove', (event) => {
    if (mode.value === 'rotate') {
      map.getCanvas().style.cursor = rotatePointerId === null ? 'ew-resize' : 'grabbing'
      return
    }
    if (mode.value === 'select') {
      const features = map.queryRenderedFeatures(event.point, {
        layers: selectableLayers().filter((id) => !!map.getLayer(id)),
      })
      map.getCanvas().style.cursor = features.length ? 'pointer' : 'crosshair'
      return
    }
    map.getCanvas().style.cursor = mode.value === 'browse' ? '' : 'crosshair'
  })
}

function bindRotationGesture(map: MaplibreMap) {
  rotationCanvas = map.getCanvas()
  rotationCanvas.addEventListener('pointerdown', handleRotatePointerDown)
  rotationCanvas.addEventListener('pointermove', handleRotatePointerMove)
  rotationCanvas.addEventListener('pointerup', handleRotatePointerEnd)
  rotationCanvas.addEventListener('pointercancel', handleRotatePointerEnd)
}

function unbindRotationGesture() {
  if (!rotationCanvas) return
  rotationCanvas.removeEventListener('pointerdown', handleRotatePointerDown)
  rotationCanvas.removeEventListener('pointermove', handleRotatePointerMove)
  rotationCanvas.removeEventListener('pointerup', handleRotatePointerEnd)
  rotationCanvas.removeEventListener('pointercancel', handleRotatePointerEnd)
  rotationCanvas = null
}

function handleRotatePointerDown(event: PointerEvent) {
  const map = mapRef.value
  if (!map || mode.value !== 'rotate' || event.button !== 0 || event.pointerType === 'touch') return
  event.preventDefault()
  rotatePointerId = event.pointerId
  rotateStartX = event.clientX
  rotateStartBearing = map.getBearing()
  suppressNextMapClick = false
  rotationCanvas?.setPointerCapture?.(event.pointerId)
  map.getCanvas().style.cursor = 'grabbing'
}

function handleRotatePointerMove(event: PointerEvent) {
  const map = mapRef.value
  if (!map || rotatePointerId !== event.pointerId) return
  event.preventDefault()
  const deltaX = event.clientX - rotateStartX
  if (Math.abs(deltaX) > 2) suppressNextMapClick = true
  map.setBearing(rotateStartBearing + deltaX * 0.35)
}

function handleRotatePointerEnd(event: PointerEvent) {
  if (rotatePointerId !== event.pointerId) return
  if (rotationCanvas?.hasPointerCapture(event.pointerId)) {
    rotationCanvas.releasePointerCapture(event.pointerId)
  }
  rotatePointerId = null
  const map = mapRef.value
  if (map) map.getCanvas().style.cursor = mode.value === 'rotate' ? 'ew-resize' : ''
  window.setTimeout(() => {
    suppressNextMapClick = false
  }, 0)
}

async function renderConfig() {
  const map = mapRef.value
  const config = props.mapConfig
  if (!map || !mapReady.value || !config) return
  const version = ++renderVersion
  loading.value = true
  error.value = ''
  popupRef.value?.remove()
  popupRef.value = null
  resetDrawing()
  try {
    const [roads, areas, nodes] = await Promise.all([
      loadSource(config.sources.roads, 'lane'),
      loadSource(config.sources.areas, 'area'),
      loadSource(config.sources.nodes, 'junction'),
    ])
    if (version !== renderVersion) return
    await ensureBaseStyle(map, config)
    if (version !== renderVersion) return
    clearWorkbenchLayers(map)
    addOrUpdateSource(map, 'scene-roads', roads)
    addOrUpdateSource(map, 'scene-areas', areas)
    addOrUpdateSource(map, 'scene-nodes', nodes)
    addOrUpdateSource(map, 'scene-coverage', asCollection(config.features.coverage))
    addOrUpdateSource(map, 'scene-bindings', asCollection(config.features.bindings))
    addOrUpdateSource(map, 'scene-devices', asCollection(config.features.devices))
    addOrUpdateSource(map, 'scene-data-sources', asCollection(config.features.dataSources))
    addOrUpdateSource(map, 'scene-semantic', asCollection(config.features.semanticObjects))
    addOrUpdateSource(map, 'scene-draft', emptyCollection())
    addBasemapLayer(map, config)
    addWorkbenchLayers(map, config)
    applyLayerVisibility()
    fitConfiguredBounds()
    updateDraftLayer()
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '地图配置加载失败'
  } finally {
    if (version === renderVersion) loading.value = false
  }
}

async function ensureBaseStyle(map: MaplibreMap, config: SceneMapConfig) {
  const styleUrl =
    config.coordinateReference.kind === 'wgs84' && config.basemap.enabled && !basemapFailed.value
      ? config.basemap.styleUrl
      : ''
  const nextKey = styleUrl ? `remote:${styleUrl}` : 'offline'
  if (nextKey === activeBaseStyleKey) return
  try {
    map.setStyle(styleUrl || createOfflineStyle())
    await waitForStyleLoad(map)
    activeBaseStyleKey = nextKey
  } catch {
    basemapFailed.value = !!styleUrl
    map.setStyle(createOfflineStyle())
    await waitForStyleLoad(map)
    activeBaseStyleKey = 'offline'
  }
}

function waitForStyleLoad(map: MaplibreMap) {
  return new Promise<void>((resolve, reject) => {
    const timeout = window.setTimeout(() => finish(new Error('底图样式加载超时')), 5000)
    const onLoad = () => finish()
    const onError = () => finish(new Error('底图样式加载失败'))
    const finish = (cause?: Error) => {
      window.clearTimeout(timeout)
      map.off('style.load', onLoad)
      map.off('error', onError)
      if (cause) reject(cause)
      else resolve()
    }
    map.on('style.load', onLoad)
    map.on('error', onError)
  })
}

async function loadSource(
  source: SceneMapSource,
  defaultElementType: 'lane' | 'area' | 'junction',
): Promise<MapCollection> {
  let collection: MapCollection
  if (source.url) {
    const response = await fetch(resolveMonitorAssetUrl(source.url), { cache: 'no-cache' })
    if (!response.ok) throw new Error(`路网资源加载失败: ${response.status}`)
    collection = asCollection((await response.json()) as SceneMapFeatureCollection)
  } else if (source.data) {
    collection = asCollection(source.data)
  } else if (source.type === 'FeatureCollection') {
    collection = asCollection(source as SceneMapFeatureCollection)
  } else {
    collection = emptyCollection()
  }
  return normalizeCollectionProperties(collection, defaultElementType)
}

function normalizeCollectionProperties(
  collection: MapCollection,
  defaultElementType: 'lane' | 'area' | 'junction',
): MapCollection {
  return {
    ...collection,
    features: collection.features.map((feature, index) => {
      const properties = feature.properties ?? {}
      const sourceId = String(
        properties.sourceId ||
          properties.laneId ||
          properties.lane_id ||
          properties.edgeId ||
          properties.junctionId ||
          feature.id ||
          `${defaultElementType}-${index + 1}`,
      )
      return {
        ...feature,
        properties: {
          ...properties,
          featureId: String(properties.featureId || `${defaultElementType}:${sourceId}`),
          elementType: String(properties.elementType || defaultElementType),
          sourceId,
          label: String(properties.label || properties.name || sourceId),
        },
      }
    }),
  }
}

function asCollection(collection: SceneMapFeatureCollection): MapCollection {
  return collection as unknown as MapCollection
}

function addBasemapLayer(map: MaplibreMap, config: SceneMapConfig) {
  if (!config.basemap.enabled || !config.basemap.tileUrl || config.coordinateReference.kind !== 'wgs84') return
  if (!map.getSource('scene-basemap')) {
    map.addSource('scene-basemap', {
      type: 'raster',
      tiles: [config.basemap.tileUrl],
      tileSize: 256,
      attribution: '',
    })
  }
  if (!map.getLayer('scene-basemap')) {
    map.addLayer({ id: 'scene-basemap', type: 'raster', source: 'scene-basemap', paint: { 'raster-opacity': 0.62 } })
  }
}

function addWorkbenchLayers(map: MaplibreMap, config: SceneMapConfig) {
  const selectionOnlyNodes = config.capabilities.nodeDisplayMode === 'selection-only'
  map.addLayer({
    id: 'scene-area-fill',
    type: 'fill',
    source: 'scene-areas',
    paint: { 'fill-color': '#147faa', 'fill-opacity': 0.13 },
  })
  map.addLayer({
    id: 'scene-road-glow',
    type: 'line',
    source: 'scene-roads',
    paint: {
      'line-color': '#197fc2',
      'line-width': ['interpolate', ['linear'], ['zoom'], 10, 3, 16, 9, 20, 18],
      'line-opacity': 0.42,
      'line-blur': 1.2,
    },
  })
  map.addLayer({
    id: 'scene-road-core',
    type: 'line',
    source: 'scene-roads',
    paint: {
      'line-color': '#aeeaff',
      'line-width': ['interpolate', ['linear'], ['zoom'], 10, 0.8, 16, 2.4, 20, 6],
      'line-opacity': 0.88,
    },
  })
  map.addLayer({
    id: 'scene-node-points',
    type: 'circle',
    source: 'scene-nodes',
    paint: {
      'circle-radius': selectionOnlyNodes ? ['interpolate', ['linear'], ['zoom'], 11, 2, 17, 4] : ['interpolate', ['linear'], ['zoom'], 11, 3, 17, 6],
      'circle-color': selectionOnlyNodes ? '#6f8795' : '#25d2ff',
      'circle-opacity': selectionOnlyNodes ? 0.58 : 1,
      'circle-stroke-color': selectionOnlyNodes ? '#9eb5c0' : '#dffaff',
      'circle-stroke-width': selectionOnlyNodes ? 0.6 : 1,
    },
  })
  map.addLayer({
    id: 'scene-node-labels',
    type: 'symbol',
    source: 'scene-nodes',
    minzoom: selectionOnlyNodes ? 16 : 13,
    layout: {
      'text-field': ['get', 'label'],
      'text-size': selectionOnlyNodes ? 9 : 11,
      'text-anchor': 'top',
      'text-offset': [0, 1],
      'text-allow-overlap': false,
      'text-letter-spacing': 0,
    },
    paint: {
      'text-color': selectionOnlyNodes ? '#9eb5c0' : '#dffaff',
      'text-halo-color': '#061324',
      'text-halo-width': 1.5,
    },
  })
  map.addLayer({
    id: 'scene-coverage-fill',
    type: 'fill',
    source: 'scene-coverage',
    paint: { 'fill-color': '#25d2ff', 'fill-opacity': 0.14, 'fill-outline-color': '#53ddff' },
  })
  map.addLayer({
    id: 'scene-binding-lines',
    type: 'line',
    source: 'scene-draft',
    filter: ['==', ['geometry-type'], 'LineString'],
    paint: { 'line-color': '#ffd45f', 'line-width': 2, 'line-dasharray': [2, 2] },
  })
  map.addLayer({
    id: 'scene-binding-points',
    type: 'circle',
    source: 'scene-bindings',
    paint: {
      'circle-radius': 7,
      'circle-color': '#0b2940',
      'circle-stroke-color': '#5ee7ff',
      'circle-stroke-width': 2,
    },
  })
  addObjectLayer(map, 'scene-device-points', 'scene-devices', '#4fe39a')
  addObjectLayer(map, 'scene-data-source-points', 'scene-data-sources', '#b6c7ff')
  map.addLayer({
    id: 'scene-semantic-points',
    type: 'circle',
    source: 'scene-semantic',
    paint: {
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 11, 6, 17, 10],
      'circle-color': [
        'match',
        ['get', 'semanticRole'],
        'signal-junction', '#26d5ff',
        'virtual-bus-stop', '#f6b84b',
        '#d9b7ff',
      ],
      'circle-stroke-color': '#e8fbff',
      'circle-stroke-width': 1.8,
    },
  })
  map.addLayer({
    id: 'scene-semantic-labels',
    type: 'symbol',
    source: 'scene-semantic',
    minzoom: 12,
    layout: {
      'text-field': ['get', 'label'],
      'text-size': 11,
      'text-anchor': 'top',
      'text-offset': [0, 1.25],
      'text-allow-overlap': false,
      'text-letter-spacing': 0,
    },
    paint: { 'text-color': '#f2fbff', 'text-halo-color': '#061324', 'text-halo-width': 1.5 },
  })
  map.addLayer({
    id: 'scene-object-labels',
    type: 'symbol',
    source: 'scene-devices',
    minzoom: 14,
    layout: {
      'text-field': ['get', 'label'],
      'text-size': 11,
      'text-anchor': 'top',
      'text-offset': [0, 1.2],
      'text-allow-overlap': false,
      'text-letter-spacing': 0,
    },
    paint: { 'text-color': '#e8fbff', 'text-halo-color': '#061324', 'text-halo-width': 1.4 },
  })
  map.addLayer({
    id: 'scene-draft-fill',
    type: 'fill',
    source: 'scene-draft',
    filter: ['==', ['geometry-type'], 'Polygon'],
    paint: { 'fill-color': '#ffd45f', 'fill-opacity': 0.17, 'fill-outline-color': '#ffd45f' },
  })
  map.addLayer({
    id: 'scene-draft-point',
    type: 'circle',
    source: 'scene-draft',
    filter: ['==', ['geometry-type'], 'Point'],
    paint: { 'circle-radius': 8, 'circle-color': '#ffd45f', 'circle-stroke-color': '#071827', 'circle-stroke-width': 2 },
  })
}

function addObjectLayer(map: MaplibreMap, id: string, source: string, color: string) {
  map.addLayer({
    id,
    type: 'circle',
    source,
    paint: {
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 11, 5, 17, 9],
      'circle-color': [
        'case',
        ['in', ['get', 'status'], ['literal', ['已连接', '在线', '已加载', 'ready']]],
        color,
        '#738695',
      ],
      'circle-stroke-color': '#071827',
      'circle-stroke-width': 2,
    },
  })
}

function addOrUpdateSource(map: MaplibreMap, id: string, data: MapCollection) {
  const source = map.getSource(id) as GeoJSONSource | undefined
  if (source) {
    source.setData(data)
    return
  }
  map.addSource(id, { type: 'geojson', data })
}

function clearWorkbenchLayers(map: MaplibreMap) {
  for (const id of [
    'scene-draft-point',
    'scene-draft-fill',
    'scene-object-labels',
    'scene-semantic-labels',
    'scene-semantic-points',
    'scene-data-source-points',
    'scene-device-points',
    'scene-binding-points',
    'scene-binding-lines',
    'scene-coverage-fill',
    'scene-node-labels',
    'scene-node-points',
    'scene-road-core',
    'scene-road-glow',
    'scene-area-fill',
    'scene-basemap',
  ]) {
    if (map.getLayer(id)) map.removeLayer(id)
  }
  if (map.getSource('scene-basemap')) map.removeSource('scene-basemap')
}

function selectableLayers() {
  return [
    'scene-binding-points',
    'scene-device-points',
    'scene-data-source-points',
    'scene-semantic-points',
    'scene-node-points',
    'scene-road-core',
    'scene-area-fill',
  ]
}

function handleMapClick(event: MapMouseEvent) {
  const map = mapRef.value
  const config = props.mapConfig
  if (!map || !config) return
  if (mode.value === 'rotate' || suppressNextMapClick) return
  const displayPoint: [number, number] = [event.lngLat.lng, event.lngLat.lat]
  const sourcePoint = toSource(displayPoint)

  if (mode.value === 'place' && props.editing) {
    emitDraft({ position: positionFromSource(sourcePoint), roadnetElementType: 'coordinate', roadnetElementId: '' })
    return
  }
  if (mode.value === 'coverage' && props.editing) {
    handleCoverageClick(sourcePoint)
    return
  }
  const features = map.queryRenderedFeatures(event.point, {
    layers: selectableLayers().filter((id) => !!map.getLayer(id)),
  })
  const feature = features[0]
  if (!feature) {
    popupRef.value?.remove()
    return
  }
  const properties = feature.properties ?? {}
  if (mode.value === 'select' && props.editing) {
    const elementType = normalizeElementType(String(properties.elementType || 'coordinate'))
    const sourceId = String(properties.sourceId || '')
    emitDraft({
      roadnetElementType: elementType,
      roadnetElementId: sourceId,
      position: positionFromSource(sourcePoint),
    })
    return
  }
  if (String(properties.elementType || '') === 'binding') {
    emit('selectBinding', String(properties.sourceId || ''))
  }
  showPopup(event.lngLat, properties)
}

function handleMapDoubleClick(event: MapMouseEvent) {
  if (mode.value !== 'coverage' || coverageType.value !== 'Polygon' || !props.editing) return
  event.originalEvent.preventDefault()
  if (polygonPoints.value.length >= 3) {
    emitCoverage({
      type: 'Polygon',
      coordinateSystem: coordinateKind(),
      coordinates: [[...polygonPoints.value, polygonPoints.value[0]]],
    })
  }
  polygonPoints.value = []
  updateDraftLayer()
}

function handleCoverageClick(point: [number, number]) {
  if (coverageType.value === 'Polygon') {
    polygonPoints.value = [...polygonPoints.value, point]
    updateDraftLayer()
    return
  }
  if (!coverageCenter.value) {
    coverageCenter.value = point
    updateDraftLayer()
    return
  }
  const radiusM = Math.max(1, distanceMeters(coverageCenter.value, point))
  if (coverageType.value === 'Circle') {
    emitCoverage({
      type: 'Circle',
      coordinateSystem: coordinateKind(),
      center: positionFromSource(coverageCenter.value),
      radiusM: Number(radiusM.toFixed(1)),
    })
  } else {
    emitCoverage({
      type: 'Sector',
      coordinateSystem: coordinateKind(),
      center: positionFromSource(coverageCenter.value),
      radiusM: Number(radiusM.toFixed(1)),
      bearingDeg: Number(bearingDegrees(coverageCenter.value, point).toFixed(1)),
      angleDeg: 60,
    })
  }
  coverageCenter.value = null
  updateDraftLayer()
}

function emitCoverage(coverageArea: SceneCoverageArea) {
  emitDraft({ coverageArea })
}

function emitDraft(patch: Partial<SceneSpatialBinding>) {
  if (!props.bindingDraft) return
  emit('update:bindingDraft', { ...props.bindingDraft, ...patch })
}

function positionFromSource(point: [number, number]): SceneMapPosition {
  return coordinateKind() === 'wgs84'
    ? { coordinateSystem: 'wgs84', lng: point[0], lat: point[1] }
    : { coordinateSystem: 'local', x: point[0], y: point[1] }
}

function coordinateKind() {
  return props.mapConfig?.coordinateReference.kind ?? 'local'
}

function toSource(point: [number, number]): [number, number] {
  const transform = props.mapConfig?.displayTransform
  if (!transform || transform.type === 'identity') return point
  const source = transform.sourceBounds
  const display = transform.displayBounds
  const x = source[0] + ((point[0] - display[0]) / Math.max(display[2] - display[0], 1e-12)) * (source[2] - source[0])
  const y = source[1] + ((point[1] - display[1]) / Math.max(display[3] - display[1], 1e-12)) * (source[3] - source[1])
  return [Number(x.toFixed(6)), Number(y.toFixed(6))]
}

function toDisplay(point: [number, number]): [number, number] {
  const transform = props.mapConfig?.displayTransform
  if (!transform || transform.type === 'identity') return point
  const source = transform.sourceBounds
  const display = transform.displayBounds
  const x = display[0] + ((point[0] - source[0]) / Math.max(source[2] - source[0], 1e-12)) * (display[2] - display[0])
  const y = display[1] + ((point[1] - source[1]) / Math.max(source[3] - source[1], 1e-12)) * (display[3] - display[1])
  return [x, y]
}

function updateDraftLayer() {
  const map = mapRef.value
  const source = map?.getSource('scene-draft') as GeoJSONSource | undefined
  if (!source) return
  const features: MapCollection['features'] = []
  const position = props.bindingDraft?.position
  const point = position ? positionTuple(position) : null
  if (point) {
    features.push({
      type: 'Feature',
      geometry: { type: 'Point', coordinates: toDisplay(point) },
      properties: { kind: 'binding-draft' },
    })
  }
  const coverage = props.bindingDraft?.coverageArea
  const coverageGeometry = coverage ? coverageToGeometry(coverage) : null
  if (coverageGeometry) {
    features.push({ type: 'Feature', geometry: coverageGeometry, properties: { kind: 'coverage-draft' } })
  }
  if (polygonPoints.value.length) {
    const points = polygonPoints.value.map(toDisplay)
    features.push({
      type: 'Feature',
      geometry:
        points.length >= 3
          ? { type: 'Polygon', coordinates: [[...points, points[0]]] }
          : { type: 'LineString', coordinates: points },
      properties: { kind: 'coverage-drawing' },
    })
  }
  if (coverageCenter.value) {
    features.push({
      type: 'Feature',
      geometry: { type: 'Point', coordinates: toDisplay(coverageCenter.value) },
      properties: { kind: 'coverage-center' },
    })
  }
  source.setData({ type: 'FeatureCollection', features })
}

function coverageToGeometry(coverage: SceneCoverageArea): Geometry | null {
  if (coverage.type === 'Polygon') {
    return { type: 'Polygon', coordinates: coverage.coordinates.map((ring) => ring.map((point) => toDisplay([point[0], point[1]]))) }
  }
  const center = positionTuple(coverage.center)
  if (!center) return null
  const sweep = coverage.type === 'Sector' ? coverage.angleDeg : 360
  const start = coverage.type === 'Sector' ? coverage.bearingDeg - sweep / 2 : 0
  const steps = Math.max(24, Math.ceil(sweep / 6))
  const arc = Array.from({ length: steps + 1 }, (_, index) =>
    toDisplay(offsetPoint(center, coverage.radiusM, start + (sweep * index) / steps)),
  )
  return {
    type: 'Polygon',
    coordinates: [[...(coverage.type === 'Sector' ? [toDisplay(center)] : []), ...arc, ...(coverage.type === 'Sector' ? [toDisplay(center)] : [arc[0]])]],
  }
}

function positionTuple(position: SceneMapPosition): [number, number] | null {
  return position.coordinateSystem === 'wgs84' ? [position.lng, position.lat] : [position.x, position.y]
}

function offsetPoint(center: [number, number], radiusM: number, bearingDeg: number): [number, number] {
  const radians = (bearingDeg * Math.PI) / 180
  if (coordinateKind() === 'local') {
    return [center[0] + Math.sin(radians) * radiusM, center[1] + Math.cos(radians) * radiusM]
  }
  const latScale = 111_320
  const lngScale = Math.max(1, latScale * Math.cos((center[1] * Math.PI) / 180))
  return [center[0] + (Math.sin(radians) * radiusM) / lngScale, center[1] + (Math.cos(radians) * radiusM) / latScale]
}

function distanceMeters(first: [number, number], second: [number, number]) {
  if (coordinateKind() === 'local') return Math.hypot(second[0] - first[0], second[1] - first[1])
  const latScale = 111_320
  const lngScale = latScale * Math.cos((((first[1] + second[1]) / 2) * Math.PI) / 180)
  return Math.hypot((second[0] - first[0]) * lngScale, (second[1] - first[1]) * latScale)
}

function bearingDegrees(first: [number, number], second: [number, number]) {
  const x = second[0] - first[0]
  const y = second[1] - first[1]
  return ((Math.atan2(x, y) * 180) / Math.PI + 360) % 360
}

function normalizeElementType(value: string): SceneSpatialBinding['roadnetElementType'] {
  if (['lane', 'junction', 'edge', 'stop', 'area', 'coordinate'].includes(value)) {
    return value as SceneSpatialBinding['roadnetElementType']
  }
  return 'coordinate'
}

function showPopup(lngLat: maplibregl.LngLat, properties: Record<string, unknown>) {
  const map = mapRef.value
  if (!map) return
  popupRef.value?.remove()
  popupRef.value = new maplibregl.Popup({ closeButton: false, className: 'scene-workbench-popup' })
    .setLngLat(lngLat)
    .setHTML(
      `<strong>${escapeHtml(String(properties.label || properties.sourceId || '地图对象'))}</strong>` +
        `<span>${escapeHtml(String(properties.elementType || '对象'))} · ${escapeHtml(String(properties.status || '已接入'))}</span>` +
        `<small>${escapeHtml(String(properties.sourceId || ''))}</small>`,
    )
    .addTo(map)
}

function fitConfiguredBounds() {
  const map = mapRef.value
  const bounds = props.mapConfig?.bounds
  if (!map || !bounds?.every(Number.isFinite)) return
  const padding = stageSafePadding()
  if (bounds[0] === bounds[2] || bounds[1] === bounds[3]) {
    map.easeTo({
      center: [bounds[0], bounds[1]],
      zoom: 17,
      bearing: 0,
      pitch: 0,
      duration: 300,
    })
    return
  }
  map.fitBounds(bounds as LngLatBoundsLike, {
    padding,
    maxZoom: 18,
    bearing: 0,
    pitch: 0,
    duration: 450,
  })
}

function rotateMap(delta: number | null) {
  const map = mapRef.value
  if (!map) return
  map.easeTo({
    bearing: delta === null ? 0 : map.getBearing() + delta,
    duration: 220,
  })
}

function stageSafePadding() {
  const container = containerRef.value
  const page = container?.closest('.monitor-page')
  const left = page?.querySelector<HTMLElement>('.monitor-float[data-side="left"]')
  const right = page?.querySelector<HTMLElement>('.monitor-float[data-side="right"]')
  const viewportWidth = container?.getBoundingClientRect().width ?? window.innerWidth
  return {
    top: 74,
    bottom: 54,
    left: left ? Math.ceil(left.getBoundingClientRect().right + 22) : 68,
    right: right ? Math.ceil(viewportWidth - right.getBoundingClientRect().left + 22) : 68,
  }
}

function setMode(nextMode: WorkMode) {
  if (rotatePointerId !== null) {
    if (rotationCanvas?.hasPointerCapture(rotatePointerId)) {
      rotationCanvas.releasePointerCapture(rotatePointerId)
    }
    rotatePointerId = null
  }
  mode.value = nextMode
  syncMapInteractionMode()
  resetDrawing()
  applyLayerVisibility()
}

function syncMapInteractionMode() {
  const map = mapRef.value
  if (!map) return
  if (mode.value === 'rotate') {
    map.dragPan.disable()
    map.touchZoomRotate.enableRotation()
    map.keyboard.enableRotation()
    map.getCanvas().style.cursor = 'ew-resize'
    return
  }
  map.dragPan.enable()
  map.dragRotate.disable()
  map.touchZoomRotate.disableRotation()
  map.keyboard.disableRotation()
  map.getCanvas().style.cursor = mode.value === 'browse' ? '' : 'crosshair'
}

function resetDrawing() {
  polygonPoints.value = []
  coverageCenter.value = null
  updateDraftLayer()
}

function applyLayerVisibility() {
  const map = mapRef.value
  if (!map) return
  const groups: Record<keyof typeof layerVisibility.value, string[]> = {
    roadnet: ['scene-area-fill', 'scene-road-glow', 'scene-road-core'],
    coverage: ['scene-coverage-fill'],
    bindings: ['scene-binding-points'],
    objects: ['scene-device-points', 'scene-data-source-points', 'scene-semantic-points', 'scene-semantic-labels', 'scene-object-labels'],
  }
  Object.entries(groups).forEach(([key, ids]) => {
    const visibility = layerVisibility.value[key as keyof typeof layerVisibility.value] ? 'visible' : 'none'
    ids.forEach((id) => {
      if (map.getLayer(id)) map.setLayoutProperty(id, 'visibility', visibility)
    })
  })
  const rawNodeVisibility =
    layerVisibility.value.roadnet &&
    (props.mapConfig?.capabilities.nodeDisplayMode !== 'selection-only' || mode.value === 'select')
      ? 'visible'
      : 'none'
  for (const id of ['scene-node-points', 'scene-node-labels']) {
    if (map.getLayer(id)) map.setLayoutProperty(id, 'visibility', rawNodeVisibility)
  }
}

function toggleLayer(key: keyof typeof layerVisibility.value) {
  layerVisibility.value = { ...layerVisibility.value, [key]: !layerVisibility.value[key] }
  applyLayerVisibility()
}

function escapeHtml(value: string) {
  return value.replace(/[&<>"']/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char] ?? char)
}

watch(
  () => [props.sceneId, props.mapConfig],
  () => void renderConfig(),
  { deep: false },
)
watch(
  () => props.bindingDraft,
  () => updateDraftLayer(),
  { deep: true },
)
watch(
  () => props.editing,
  (editing) => {
    if (!editing) setMode('browse')
  },
)

onMounted(initMap)
onBeforeUnmount(() => {
  renderVersion += 1
  popupRef.value?.remove()
  unbindRotationGesture()
  mapRef.value?.remove()
})
</script>

<template>
  <div class="scene-map-workbench">
    <div ref="containerRef" class="scene-map-canvas"></div>

    <div class="scene-map-toolbar" role="toolbar" aria-label="场景地图工具">
      <div class="scene-map-mode-group">
        <button type="button" :class="{ active: mode === 'browse' }" @click="setMode('browse')">浏览</button>
        <button
          type="button"
          title="旋转地图（拖动地图或触屏双指旋转）"
          :class="{ active: mode === 'rotate' }"
          :aria-pressed="mode === 'rotate'"
          @click="setMode('rotate')"
        >
          <span aria-hidden="true">↻</span> 旋转
        </button>
        <button type="button" :disabled="!editing" :class="{ active: mode === 'place' }" @click="setMode('place')">放置点位</button>
        <button type="button" :disabled="!editing" :class="{ active: mode === 'select' }" @click="setMode('select')">选择路网</button>
        <button type="button" :disabled="!editing" :class="{ active: mode === 'coverage' }" @click="setMode('coverage')">覆盖区</button>
      </div>
      <select v-if="mode === 'coverage'" v-model="coverageType" aria-label="覆盖区类型" @change="resetDrawing">
        <option value="Circle">圆形</option>
        <option value="Sector">扇形</option>
        <option value="Polygon">多边形</option>
      </select>
      <div class="scene-map-bearing-controls" aria-label="地图方向">
        <button type="button" title="向左旋转 15 度" aria-label="向左旋转 15 度" @click="rotateMap(-15)">↶</button>
        <button type="button" title="恢复北向" aria-label="恢复北向" @click="rotateMap(null)">N</button>
        <button type="button" title="向右旋转 15 度" aria-label="向右旋转 15 度" @click="rotateMap(15)">↷</button>
      </div>
      <button class="scene-map-reset" type="button" title="复位视图" @click="fitConfiguredBounds">复位</button>
    </div>

    <div class="scene-map-layer-switches" aria-label="地图图层">
      <button v-for="(_, key) in layerVisibility" :key="key" type="button" :class="{ active: layerVisibility[key] }" @click="toggleLayer(key)">
        {{ { roadnet: '路网', coverage: '覆盖区', bindings: '绑定', objects: '对象' }[key] }}
      </button>
    </div>

    <div class="scene-map-meta">
      <strong>{{ sceneName || '场景地图' }}</strong>
      <span>{{ coordinateLabel }} · {{ interactionHint }}</span>
    </div>
    <div v-if="pendingCount" class="scene-map-pending">待放置设备 {{ pendingCount }}</div>
    <div v-if="loading" class="scene-map-status">地图配置加载中</div>
    <div v-else-if="error" class="scene-map-status error">{{ error }}</div>
    <div v-else-if="basemapFailed" class="scene-map-status subtle">底图不可用，已保留工程地图</div>
  </div>
</template>
