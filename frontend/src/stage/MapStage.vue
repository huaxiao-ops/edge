<script setup lang="ts">
import 'maplibre-gl/dist/maplibre-gl.css'
import type { Feature, FeatureCollection, Geometry, Point } from 'geojson'
import maplibregl, {
  type GeoJSONSource,
  type LngLatBoundsLike,
  type Map as MaplibreMap,
  type MapMouseEvent,
} from 'maplibre-gl'
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { resolveMonitorAssetUrl } from '../lib/workspaceApi'
import type { RoadnetSceneAsset, RoadnetWebMapAsset } from '../lib/sceneMap'
import { useMonitorStore } from '../stores/monitor'

type RoadnetFeatureCollection = FeatureCollection<Geometry, Record<string, unknown>>
type FeatureClickEvent = MapMouseEvent & { features?: Array<Feature<Geometry, Record<string, unknown>>> }

const props = defineProps<{
  mode: 'scene' | 'sense' | 'control'
}>()

const store = useMonitorStore()
const { activeRoadnet, activeScene } = storeToRefs(store)
const containerRef = ref<HTMLDivElement | null>(null)
const mapRef = shallowRef<MaplibreMap | null>(null)
const popupRef = shallowRef<maplibregl.Popup | null>(null)
const loading = ref(false)
const error = ref('')
const mapReady = ref(false)

const stageTitle = computed(() => {
  if (props.mode === 'scene') return activeScene.value?.name ?? '场景路网'
  if (props.mode === 'sense') return '感知路网'
  return '控制路网'
})

function createEmptyStyle(): maplibregl.StyleSpecification {
  return {
    version: 8,
    sources: {},
    layers: [
      {
        id: 'background',
        type: 'background',
        paint: {
          'background-color': '#061324',
        },
      },
    ],
    glyphs: 'https://demotiles.maplibre.org/font/{fontstack}/{range}.pbf',
  }
}

function initMap() {
  if (!containerRef.value || mapRef.value) return
  const map = new maplibregl.Map({
    container: containerRef.value,
    style: createEmptyStyle(),
    center: [0, 0],
    zoom: 13,
    attributionControl: false,
    pitch: 0,
    maxZoom: 22,
  })
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right')
  map.on('load', () => {
    mapReady.value = true
    void renderRoadnet()
  })
  mapRef.value = map
}

async function renderRoadnet() {
  const map = mapRef.value
  const asset = activeRoadnet.value
  if (!map || !mapReady.value || !asset) return

  loading.value = true
  error.value = ''
  try {
    const bundle = asset.webMap ? await loadWebMapBundle(asset.webMap) : buildLocalBundle(asset)
    applySources(map, bundle)
    fitBounds(map, bundle.bounds)
  } catch (err) {
    error.value = err instanceof Error ? err.message : '路网加载失败'
  } finally {
    loading.value = false
  }
}

async function loadWebMapBundle(webMap: RoadnetWebMapAsset) {
  const [lanes, nodes, devices] = await Promise.all([
    fetchJson<RoadnetFeatureCollection>(webMap.lanesUrl),
    fetchJson<RoadnetFeatureCollection>(webMap.nodesUrl),
    fetchJson<{ devices: Array<Record<string, unknown>> }>(webMap.devicesUrl),
  ])
  return {
    lanes,
    nodes,
    devices: devicesToFeatureCollection(devices.devices ?? []),
    bounds: webMap.bounds,
  }
}

async function fetchJson<T>(url: string): Promise<T> {
  const response = await fetch(resolveMonitorAssetUrl(url), { cache: 'no-cache' })
  if (!response.ok) {
    throw new Error(`资源加载失败: ${response.status}`)
  }
  return (await response.json()) as T
}

function buildLocalBundle(asset: RoadnetSceneAsset) {
  const lanes: RoadnetFeatureCollection = {
    type: 'FeatureCollection',
    features: asset.laneLines.map((line) => ({
      type: 'Feature',
      id: line.id,
      geometry: {
        type: 'LineString',
        coordinates: line.points.map((point) => localPointToLngLat(asset, point)),
      },
      properties: {
        laneId: line.lane_id ?? line.id,
        edgeId: line.lane_id ?? line.id,
        function: line.kind,
        width: 3.5,
      },
    })),
  }
  const nodes: RoadnetFeatureCollection = {
    type: 'FeatureCollection',
    features: asset.focusPoints.map((point) => ({
      type: 'Feature',
      id: point.id,
      geometry: {
        type: 'Point',
        coordinates: localPointToLngLat(asset, [point.x, point.y]),
      },
      properties: {
        junctionId: point.id,
        type: point.id.toLowerCase().includes('virtual') ? 'virtual-station' : 'focus',
        tlLogicId: '',
        phaseCount: 0,
        name: point.name,
      },
    })),
  }
  const devices = devicesToFeatureCollection(
    asset.focusPoints.map((point) => ({
      id: point.id,
      name: point.name,
      type: '路网点位',
      status: 'ready',
      position: pointToPosition(localPointToLngLat(asset, [point.x, point.y])),
      roadnetBinding: { type: 'focus', id: point.id },
    })),
  )
  return {
    lanes,
    nodes,
    devices,
    bounds: collectionBounds([lanes, nodes, devices]),
  }
}

function localPointToLngLat(asset: RoadnetSceneAsset, point: [number, number]) {
  const viewport = asset.viewport
  const lng = (point[0] / Math.max(viewport.width, 1) - 0.5) * 0.02
  const lat = (0.5 - point[1] / Math.max(viewport.height, 1)) * 0.012
  return [Number(lng.toFixed(8)), Number(lat.toFixed(8))]
}

function pointToPosition(point: number[]) {
  return { lng: point[0], lat: point[1] }
}

function devicesToFeatureCollection(devices: Array<Record<string, unknown>>): RoadnetFeatureCollection {
  const features: Array<Feature<Point, Record<string, unknown>>> = []
  devices.forEach((device) => {
    const position = device.position as { lng?: number; lat?: number } | undefined
    if (!Number.isFinite(position?.lng) || !Number.isFinite(position?.lat)) return
    features.push({
      type: 'Feature',
      id: String(device.id ?? device.name ?? 'device'),
      geometry: {
        type: 'Point',
        coordinates: [Number(position?.lng), Number(position?.lat)],
      },
      properties: {
        id: String(device.id ?? ''),
        name: String(device.name ?? ''),
        type: String(device.type ?? ''),
        proto: String(device.proto ?? ''),
        status: String(device.status ?? ''),
        binding: JSON.stringify(device.roadnetBinding ?? {}),
      },
    })
  })
  return {
    type: 'FeatureCollection',
    features,
  }
}

function applySources(
  map: MaplibreMap,
  bundle: {
    lanes: RoadnetFeatureCollection
    nodes: RoadnetFeatureCollection
    devices: RoadnetFeatureCollection
  },
) {
  clearRoadnetLayers(map)
  addOrUpdateSource(map, 'lanes', bundle.lanes)
  addOrUpdateSource(map, 'nodes', bundle.nodes)
  addOrUpdateSource(map, 'devices', bundle.devices)

  map.addLayer({
    id: 'lane-glow',
    type: 'line',
    source: 'lanes',
    paint: {
      'line-color': 'rgba(37, 152, 255, .36)',
      'line-width': ['interpolate', ['linear'], ['zoom'], 10, 2, 14, 5, 18, 13, 21, 22],
      'line-opacity': 0.72,
      'line-blur': 1.4,
    },
  })
  map.addLayer({
    id: 'lane-core',
    type: 'line',
    source: 'lanes',
    paint: {
      'line-color': ['case', ['==', ['get', 'function'], 'internal'], '#56a9e8', '#bdefff'],
      'line-width': ['interpolate', ['linear'], ['zoom'], 10, 0.8, 14, 2.2, 18, 5.8, 21, 10],
      'line-opacity': ['case', ['==', ['get', 'function'], 'internal'], 0.52, 0.9],
    },
  })
  map.addLayer({
    id: 'node-points',
    type: 'circle',
    source: 'nodes',
    filter: ['==', ['geometry-type'], 'Point'],
    paint: {
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 11, 2.5, 16, 5, 20, 9],
      'circle-color': ['match', ['get', 'type'], 'virtual-station', '#facc15', '#26d5ff'],
      'circle-opacity': 0.8,
      'circle-stroke-color': '#e9fbff',
      'circle-stroke-width': 1,
    },
  })
  map.addLayer({
    id: 'node-labels',
    type: 'symbol',
    source: 'nodes',
    layout: {
      'text-field': ['get', 'name'],
      'text-size': ['interpolate', ['linear'], ['zoom'], 10, 10, 16, 13, 20, 16],
      'text-offset': [0, 1.2],
      'text-anchor': 'top',
      'text-allow-overlap': false,
      'text-ignore-placement': false,
    },
    paint: {
      'text-color': '#dff8ff',
      'text-halo-color': '#061324',
      'text-halo-width': 1.6,
      'text-halo-blur': 0.4,
    },
  })
  map.addLayer({
    id: 'device-points',
    type: 'circle',
    source: 'devices',
    paint: {
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 11, 4, 16, 7, 20, 12],
      'circle-color': [
        'match',
        ['get', 'type'],
        '信号机',
        '#f8aa25',
        '检测器',
        '#4fe39a',
        'TraCI 接口',
        '#58d8ff',
        '公交站',
        '#a8c7ff',
        '#dceafb',
      ],
      'circle-opacity': 0.9,
      'circle-stroke-color': '#061324',
      'circle-stroke-width': 2,
    },
  })
  bindDevicePopup(map)
}

function addOrUpdateSource(map: MaplibreMap, id: string, data: RoadnetFeatureCollection) {
  const source = map.getSource(id) as GeoJSONSource | undefined
  if (source) {
    source.setData(data)
    return
  }
  map.addSource(id, { type: 'geojson', data })
}

function clearRoadnetLayers(map: MaplibreMap) {
  for (const layerId of ['device-points', 'node-labels', 'node-points', 'lane-core', 'lane-glow']) {
    if (map.getLayer(layerId)) {
      map.removeLayer(layerId)
    }
  }
  popupRef.value?.remove()
  popupRef.value = null
}

function bindDevicePopup(map: MaplibreMap) {
  map.off('click', 'device-points', handleDeviceClick)
  map.on('click', 'device-points', handleDeviceClick)
  map.on('mouseenter', 'device-points', () => {
    map.getCanvas().style.cursor = 'pointer'
  })
  map.on('mouseleave', 'device-points', () => {
    map.getCanvas().style.cursor = ''
  })
}

function handleDeviceClick(event: FeatureClickEvent) {
  const map = mapRef.value
  const feature = event.features?.[0]
  if (!map || !feature || feature.geometry.type !== 'Point') return
  const props = feature.properties ?? {}
  const coordinates = (feature.geometry as Point).coordinates as [number, number]
  popupRef.value?.remove()
  popupRef.value = new maplibregl.Popup({ closeButton: false, className: 'stage-device-popup' })
    .setLngLat(coordinates)
    .setHTML(
      `<strong>${escapeHtml(String(props.name || props.id || '设备'))}</strong>` +
        `<span>${escapeHtml(String(props.type || '-'))} · ${escapeHtml(String(props.status || '-'))}</span>` +
        `<small>${escapeHtml(String(props.id || ''))}</small>`,
    )
    .addTo(map)
}

function fitBounds(map: MaplibreMap, bounds: [number, number, number, number]) {
  if (!bounds.every(Number.isFinite)) return
  const [minLng, minLat, maxLng, maxLat] = bounds
  if (minLng === maxLng || minLat === maxLat) {
    map.setCenter([minLng, minLat])
    map.setZoom(17)
    return
  }
  map.fitBounds([minLng, minLat, maxLng, maxLat] as LngLatBoundsLike, {
    padding: 72,
    duration: 500,
    maxZoom: activeScene.value?.roadnetFormat === 'sumo' ? 18 : 16,
  })
}

function collectionBounds(collections: RoadnetFeatureCollection[]): [number, number, number, number] {
  const points: number[][] = []
  collections.forEach((collection) =>
    collection.features.forEach((feature) => collectGeometryCoordinates(feature.geometry, points)),
  )
  if (!points.length) return [-0.01, -0.006, 0.01, 0.006]
  const lngs = points.map((item) => item[0])
  const lats = points.map((item) => item[1])
  return [Math.min(...lngs), Math.min(...lats), Math.max(...lngs), Math.max(...lats)]
}

function collectGeometryCoordinates(geometry: Geometry, points: number[][]) {
  if (geometry.type === 'GeometryCollection') {
    geometry.geometries.forEach((item) => collectGeometryCoordinates(item, points))
    return
  }
  collectCoordinates(geometry.coordinates, points)
}

function collectCoordinates(value: unknown, points: number[][]) {
  if (
    Array.isArray(value) &&
    value.length >= 2 &&
    typeof value[0] === 'number' &&
    typeof value[1] === 'number'
  ) {
    points.push([value[0], value[1]])
    return
  }
  if (Array.isArray(value)) {
    value.forEach((item) => collectCoordinates(item, points))
  }
}

function escapeHtml(value: string) {
  return value.replace(/[&<>"']/g, (char) => {
    const map: Record<string, string> = {
      '&': '&amp;',
      '<': '&lt;',
      '>': '&gt;',
      '"': '&quot;',
      "'": '&#39;',
    }
    return map[char] ?? char
  })
}

watch(
  () => [activeRoadnet.value?.key, activeRoadnet.value?.webMap?.lanesUrl],
  () => {
    void renderRoadnet()
  },
)

onMounted(() => {
  initMap()
})

onBeforeUnmount(() => {
  popupRef.value?.remove()
  mapRef.value?.remove()
})
</script>

<template>
  <div class="map-stage">
    <div ref="containerRef" class="map-stage-canvas"></div>
    <div class="map-stage-label">
      <strong>{{ stageTitle }}</strong>
      <span>{{ activeScene?.roadnetFmt ?? '路网' }}</span>
    </div>
    <div v-if="loading" class="map-stage-status">加载中</div>
    <div v-if="error" class="map-stage-status error">{{ error }}</div>
  </div>
</template>
