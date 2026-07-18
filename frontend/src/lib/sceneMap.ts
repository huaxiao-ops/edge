import type { RoadnetId, SenseHotspot } from '../data/monitorData'
import { resolveMonitorAssetUrl } from './workspaceApi'

export type StagePointTuple = [number, number]

export interface RoadnetViewport {
  width: number
  height: number
  padding: number
}

export interface RoadnetLineFeature {
  id: string
  lane_id: string | null
  kind: string
  points: StagePointTuple[]
}

export interface RoadnetAreaFeature {
  id: string
  lane_id: string | null
  kind: string
  name?: string
  rings: StagePointTuple[][]
}

export interface RoadnetTriggerArea {
  id: string
  name: string
  source: string
  center: StagePointTuple
  rings: StagePointTuple[][]
}

export interface RoadnetFocusPoint {
  id: string
  name: string
  pin: number
  x: number
  y: number
}

export interface RoadnetWebMapAsset {
  engine: 'maplibre'
  coordinateSystem: 'wgs84' | 'local'
  lanesUrl: string
  nodesUrl: string
  devicesUrl: string
  bounds: [number, number, number, number]
  projection?: {
    source: 'sumo-location' | 'manual-source-crs' | string
    sourceCrs?: string
    netOffset?: [number, number] | number[]
    projParameter?: string
  }
  stats?: Record<string, number>
}

export interface RoadnetSceneAsset {
  schemaVersion?: 2
  key: RoadnetId
  name: string
  coordinateReference?: {
    kind: 'wgs84' | 'local'
    units: string
    sourceCrs?: string
    label?: string
  }
  displayTransform?: {
    type: 'identity' | 'affine'
    sourceBounds: [number, number, number, number]
    displayBounds?: [number, number, number, number]
  }
  mapSources?: Record<string, GeoJsonFeatureCollection>
  viewport: RoadnetViewport
  sourceBounds?: {
    min_lng: number
    max_lng: number
    min_lat: number
    max_lat: number
  }
  stats?: {
    lane_line_count: number
    lane_area_count: number
    trigger_area_count: number
    focus_count: number
  }
  laneLines: RoadnetLineFeature[]
  laneAreas: RoadnetAreaFeature[]
  triggerAreas: RoadnetTriggerArea[]
  focusPoints: RoadnetFocusPoint[]
  primaryPath: StagePointTuple[]
  webMap?: RoadnetWebMapAsset
}

export interface GeoJsonFeatureCollection {
  type: 'FeatureCollection'
  features: Array<Record<string, unknown>>
}

export const FALLBACK_STAGE_VIEWPORT: RoadnetViewport = {
  width: 1100,
  height: 620,
  padding: 54,
}

const ROADNET_URLS: Record<string, string> = {
  gaosubei: '/roadnets/gaosubei.json',
  shuiyangjiang: '/roadnets/shuiyangjiang.json',
  'jiading-platform-flow': '/roadnets/jiading-platform-flow.json',
  'roadside-video-flow': '/roadnets/roadside-video-flow.json',
}

const roadnetPromiseCache = new Map<RoadnetId, Promise<RoadnetSceneAsset>>()

export function isBuiltinRoadnet(key: RoadnetId) {
  return key in ROADNET_URLS
}

export async function loadRoadnetScene(key: RoadnetId) {
  if (!isBuiltinRoadnet(key)) {
    throw new Error(`Roadnet ${key} is not a builtin asset`)
  }

  const cached = roadnetPromiseCache.get(key)
  if (cached) return cached

  const request = fetch(resolveMonitorAssetUrl(ROADNET_URLS[key]), { cache: 'no-cache' })
    .then(async (response) => {
      if (!response.ok) {
        throw new Error(`Failed to load roadnet ${key}: ${response.status}`)
      }
      return (await response.json()) as RoadnetSceneAsset
    })
    .catch((error) => {
      roadnetPromiseCache.delete(key)
      throw error
    })

  roadnetPromiseCache.set(key, request)
  return request
}

export function buildRoadnetHotspots(sceneKey: RoadnetId, focusPoints: RoadnetFocusPoint[]): SenseHotspot[] {
  return focusPoints.map((point) => ({
    id: `${sceneKey}:${point.id}`,
    sceneKey,
    x: point.x,
    y: point.y,
    name: point.name,
    pin: point.pin,
    camera: '当前图像',
    bev: 'BEV 场景图',
  }))
}

export function getRoadnetViewport(asset: RoadnetSceneAsset | null | undefined) {
  return asset?.viewport ?? FALLBACK_STAGE_VIEWPORT
}

export function getRoadnetPrimaryPath(asset: RoadnetSceneAsset | null | undefined) {
  if (asset?.primaryPath?.length && asset.primaryPath.length > 1) {
    return asset.primaryPath
  }

  if (!asset?.laneLines.length) {
    return []
  }

  return asset.laneLines.reduce((longest, current) =>
    current.points.length > longest.points.length ? current : longest,
  ).points
}
