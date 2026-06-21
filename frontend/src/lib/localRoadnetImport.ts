import type { RoadnetId, SupportedRoadnetFormat } from '../data/monitorData'
import type {
  RoadnetAreaFeature,
  RoadnetFocusPoint,
  RoadnetLineFeature,
  RoadnetSceneAsset,
  RoadnetTriggerArea,
  StagePointTuple,
} from './sceneMap'

type RawPoint = [number, number]

interface RawLineFeature {
  id: string
  lane_id: string | null
  kind: string
  points: RawPoint[]
}

interface RawAreaFeature {
  id: string
  lane_id: string | null
  kind: string
  name?: string
  rings: RawPoint[][]
}

interface RawTriggerArea {
  id: string
  name: string
  source: string
  center: RawPoint
  rings: RawPoint[][]
}

interface RawFocusPoint {
  id: string
  name: string
  pin?: number
  x: number
  y: number
}

interface ParsedRoadnetPayload {
  lines: RawLineFeature[]
  areas: RawAreaFeature[]
  triggers: RawTriggerArea[]
  focusHints: RawFocusPoint[]
  primaryPathHint: RawPoint[]
}

interface SumoLaneSeed {
  id: string
  lane_id: string
  laneIndex: number
  width: number
  points: RawPoint[]
}

interface ImportRoadnetOptions {
  key: RoadnetId
  name: string
  fileName: string
  format: SupportedRoadnetFormat
  text: string
}

const WIDTH = 1100
const HEIGHT = 620
const PADDING = 54
const SUMO_DEFAULT_LANE_WIDTH = 3.5

export async function importLocalRoadnetSceneFromFile(
  file: File,
  options: Omit<ImportRoadnetOptions, 'fileName' | 'text'>,
) {
  const text = await file.text()
  return importRoadnetScene({
    ...options,
    fileName: file.name,
    text,
  })
}

export function importRoadnetScene(options: ImportRoadnetOptions): RoadnetSceneAsset {
  const parsed = parseRoadnetSource(options)
  return buildSceneAsset(options.key, options.name, parsed)
}

function parseRoadnetSource(options: ImportRoadnetOptions): ParsedRoadnetPayload {
  if (options.format === 'geojson') {
    return parseGeoJSONRoadnet(options.text, options.fileName)
  }

  if (options.format === 'sumo') {
    return parseSumoRoadnet(options.text, options.fileName)
  }

  return parseOpenNetRoadnet(options.text, options.fileName)
}

function parseGeoJSONRoadnet(text: string, sourceName: string): ParsedRoadnetPayload {
  const data = safeParseJson(text, 'GeoJSON')
  if (data?.type !== 'FeatureCollection' || !Array.isArray(data.features)) {
    throw new Error('GeoJSON 文件必须是 FeatureCollection。')
  }

  const payload: ParsedRoadnetPayload = {
    lines: [],
    areas: [],
    triggers: [],
    focusHints: [],
    primaryPathHint: [],
  }

  let lineIndex = 1
  let areaIndex = 1
  let triggerIndex = 1
  let focusIndex = 1

  data.features.forEach((feature: any) => {
    const geometry = feature?.geometry
    if (!geometry?.type) return

    const props = feature?.properties ?? {}
    const laneId = normalizeString(props.lane_id ?? props.laneId ?? props.id)
    const rawKind = normalizeString(props.kind ?? props.type ?? props.role ?? props.category)
    const name = normalizeString(props.name ?? props.label ?? props.id)

    if (geometry.type === 'LineString' || geometry.type === 'MultiLineString') {
      const groups = geometry.type === 'LineString' ? [geometry.coordinates] : geometry.coordinates
      groups.forEach((group: any) => {
        const points = readPointList(group)
        if (points.length < 2) return
        payload.lines.push({
          id: `geo-line-${lineIndex}`,
          lane_id: laneId,
          kind: resolveLineKind(rawKind),
          points,
        })
        lineIndex += 1
      })
      return
    }

    if (geometry.type === 'Polygon' || geometry.type === 'MultiPolygon') {
      const polygons = geometry.type === 'Polygon' ? [geometry.coordinates] : geometry.coordinates
      polygons.forEach((polygon: any) => {
        const rings = readPolygonRings(polygon)
        if (!rings.length) return

        if (isTriggerKind(rawKind, props)) {
          payload.triggers.push({
            id: `geo-trigger-${triggerIndex}`,
            name: name ?? `监测点 ${triggerIndex}`,
            source: sourceName,
            center: readPoint(props.center) ?? computePolygonCenter(rings),
            rings,
          })
          triggerIndex += 1
          return
        }

        payload.areas.push({
          id: `geo-area-${areaIndex}`,
          lane_id: laneId,
          kind: resolveAreaKind(rawKind),
          name: name ?? laneId ?? `区域 ${areaIndex}`,
          rings,
        })
        areaIndex += 1
      })
      return
    }

    if (geometry.type === 'Point' || geometry.type === 'MultiPoint') {
      const points = geometry.type === 'Point' ? [geometry.coordinates] : geometry.coordinates
      points.forEach((item: any) => {
        const point = readPoint(item)
        if (!point) return
        payload.focusHints.push({
          id: `geo-focus-${focusIndex}`,
          name: name ?? `关注点 ${focusIndex}`,
          x: point[0],
          y: point[1],
        })
        focusIndex += 1
      })
    }
  })

  return payload
}

function parseSumoRoadnet(text: string, sourceName: string): ParsedRoadnetPayload {
  const parser = new DOMParser()
  const xml = parser.parseFromString(text, 'application/xml')
  const parseError = firstElementByTagName(xml, 'parsererror')
  if (parseError) {
    throw new Error('SUMO XML 解析失败，请确认文件内容完整。')
  }

  const net = firstElementByTagName(xml, 'net')
  if (!net) {
    throw new Error('SUMO 文件必须包含 net 根节点。')
  }

  const payload: ParsedRoadnetPayload = {
    lines: [],
    areas: [],
    triggers: [],
    focusHints: [],
    primaryPathHint: [],
  }

  let longestExternalPath: RawPoint[] = []

  Array.from(net.getElementsByTagName('edge') as HTMLCollectionOf<Element>).forEach((edge) => {
    const edgeId = edge.getAttribute('id') ?? ''
    const edgeFunction = (edge.getAttribute('function') ?? '').toLowerCase()
    if (edgeFunction === 'crossing' || edgeFunction === 'walkingarea') {
      return
    }

    const laneSeeds: SumoLaneSeed[] = []

    Array.from(edge.getElementsByTagName('lane') as HTMLCollectionOf<Element>).forEach((lane, laneIndex) => {
      const laneId = lane.getAttribute('id') ?? `${edgeId}_${laneIndex}`
      const points = parseSumoShape(lane.getAttribute('shape'))
      if (points.length < 2) return
      const laneWidth = toFiniteNumber(lane.getAttribute('width')) ?? SUMO_DEFAULT_LANE_WIDTH
      const parsedLaneIndex = Math.round(toFiniteNumber(lane.getAttribute('index')) ?? laneIndex)

      laneSeeds.push({
        id: laneId,
        lane_id: laneId,
        laneIndex: parsedLaneIndex,
        width: laneWidth,
        points,
      })

      const laneArea = buildLaneAreaFromCenterLine(points, laneWidth)
      if (laneArea.length) {
        payload.areas.push({
          id: `${laneId}-area`,
          lane_id: laneId,
          kind: 'lane_area',
          name: laneId,
          rings: laneArea,
        })
      }

      if (!edgeId.startsWith(':') && edgeFunction !== 'internal' && pathLengthRaw(points) > pathLengthRaw(longestExternalPath)) {
        longestExternalPath = points
      }
    })

    payload.lines.push(...buildSumoBoundaryLineFeatures(edgeId, laneSeeds))
  })

  payload.primaryPathHint = longestExternalPath

  Array.from(net.getElementsByTagName('junction') as HTMLCollectionOf<Element>).forEach((junction, index) => {
    const junctionId = junction.getAttribute('id') ?? `junction-${index + 1}`
    const junctionType = (junction.getAttribute('type') ?? '').toLowerCase()
    if (junctionId.startsWith(':') || junctionType === 'internal') {
      return
    }

    const shapePoints = parseSumoShape(junction.getAttribute('shape'))
    const center =
      readPoint([junction.getAttribute('x'), junction.getAttribute('y')]) ??
      (shapePoints.length ? computePolygonCenter([shapePoints]) : null)

    if (shapePoints.length >= 3) {
      payload.areas.push({
        id: `${junctionId}-area`,
        lane_id: null,
        kind: 'junction_area',
        name: junctionId,
        rings: [closeRing(shapePoints)],
      })
      payload.triggers.push({
        id: junctionId,
        name: junctionId,
        source: sourceName,
        center: center ?? computePolygonCenter([shapePoints]),
        rings: [closeRing(shapePoints)],
      })
      return
    }

    if (center) {
      payload.focusHints.push({
        id: junctionId,
        name: junctionId,
        x: center[0],
        y: center[1],
      })
    }
  })

  return payload
}

function parseOpenNetRoadnet(text: string, sourceName: string): ParsedRoadnetPayload {
  const data = safeParseJson(text, 'OpenNet')
  const root = typeof data === 'object' && data ? data : {}
  const lanes = findFirstArray(root, ['lanes', 'laneList', 'laneInfos']) ?? (Array.isArray(root) ? root : [])

  const payload: ParsedRoadnetPayload = {
    lines: [],
    areas: [],
    triggers: [],
    focusHints: [],
    primaryPathHint: readGeometryPoints(root.primaryPath ?? root.primary_path),
  }

  lanes.forEach((lane: any, index: number) => {
    const laneId = normalizeString(lane?.id ?? lane?.lane_id ?? lane?.laneId) ?? `lane-${index + 1}`
    const centerLine = readGeometryPoints(
      lane?.centerLine ?? lane?.center_line ?? lane?.centerline ?? lane?.geometry ?? lane?.shape,
    )
    if (centerLine.length >= 2) {
      payload.lines.push({
        id: `${laneId}-center`,
        lane_id: laneId,
        kind: 'center_line',
        points: centerLine,
      })
    }

    readBoundarySegments(lane?.leftBoundary ?? lane?.left_boundary).forEach((segment, segmentIndex) => {
      payload.lines.push({
        id: `${laneId}-left-${segmentIndex + 1}`,
        lane_id: laneId,
        kind: 'boundary_left',
        points: segment,
      })
    })

    readBoundarySegments(lane?.rightBoundary ?? lane?.right_boundary).forEach((segment, segmentIndex) => {
      payload.lines.push({
        id: `${laneId}-right-${segmentIndex + 1}`,
        lane_id: laneId,
        kind: 'boundary_right',
        points: segment,
      })
    })

    const laneRings = readPolygonRings(lane?.polygon ?? lane?.laneArea ?? lane?.area ?? lane?.rings)
    if (laneRings.length) {
      payload.areas.push({
        id: `${laneId}-area`,
        lane_id: laneId,
        kind: 'lane_area',
        name: normalizeString(lane?.name) ?? laneId,
        rings: laneRings,
      })
    }
  })

  const triggerCandidates = findFirstArray(root, [
    'triggerAreas',
    'trigger_areas',
    'triggers',
    'regions',
    'junctions',
    'conflictAreas',
  ])

  triggerCandidates?.forEach((item: any, index: number) => {
    const rings = readPolygonRings(item?.rings ?? item?.polygon ?? item?.geometry ?? item?.shape ?? item?.coordinates)
    const center = readPoint(item?.center) ?? (rings.length ? computePolygonCenter(rings) : null)

    if (rings.length && center) {
      payload.triggers.push({
        id: normalizeString(item?.id) ?? `trigger-${index + 1}`,
        name: normalizeString(item?.name ?? item?.label) ?? `监测点 ${index + 1}`,
        source: sourceName,
        center,
        rings,
      })
      return
    }

    if (center) {
      payload.focusHints.push({
        id: normalizeString(item?.id) ?? `focus-${index + 1}`,
        name: normalizeString(item?.name ?? item?.label) ?? `关注点 ${index + 1}`,
        x: center[0],
        y: center[1],
      })
    }
  })

  const focusCandidates = findFirstArray(root, ['focusPoints', 'focus_points', 'hotspots', 'intersections'])
  focusCandidates?.forEach((item: any, index: number) => {
    const point = readPoint(item)
    if (!point) return
    payload.focusHints.push({
      id: normalizeString(item?.id) ?? `focus-hint-${index + 1}`,
      name: normalizeString(item?.name ?? item?.label) ?? `关注点 ${index + 1}`,
      pin: normalizePin(item?.pin),
      x: point[0],
      y: point[1],
    })
  })

  return payload
}

function buildSceneAsset(key: RoadnetId, name: string, parsed: ParsedRoadnetPayload): RoadnetSceneAsset {
  const networkBounds = collectBounds(parsed.lines, parsed.areas)
  const fallbackBounds = collectExtendedBounds(parsed.lines, parsed.areas, parsed.triggers, parsed.focusHints)
  const bounds = expandBounds(networkBounds ?? fallbackBounds)

  const laneLines = parsed.lines.map((line) => ({
    ...line,
    points: line.points.map((point) => projectPoint(point, bounds)),
  })) satisfies RoadnetLineFeature[]

  const laneAreas = parsed.areas.map((area) => ({
    ...area,
    rings: area.rings.map((ring) => ring.map((point) => projectPoint(point, bounds))),
  })) satisfies RoadnetAreaFeature[]

  const triggerAreas = parsed.triggers.map((area) => ({
    ...area,
    center: projectPoint(area.center, bounds),
    rings: area.rings.map((ring) => ring.map((point) => projectPoint(point, bounds))),
  })) satisfies RoadnetTriggerArea[]

  const explicitFocusPoints = dedupeFocusPoints(
    parsed.focusHints.map((point, index) => ({
      id: point.id,
      name: point.name,
      pin: point.pin ?? index + 1,
      ...toPointObject(projectPoint([point.x, point.y], bounds)),
    })),
  )

  const primaryPath =
    parsed.primaryPathHint.length >= 2
      ? parsed.primaryPathHint.map((point) => projectPoint(point, bounds))
      : selectPrimaryPath(laneLines)

  const focusPoints = explicitFocusPoints.length
    ? explicitFocusPoints
    : deriveFocusPoints(triggerAreas, primaryPath)

  if (!laneLines.length && !laneAreas.length && !triggerAreas.length) {
    throw new Error('导入失败：没有读到可渲染的车道线、区域或路口。')
  }

  return {
    key,
    name,
    viewport: {
      width: WIDTH,
      height: HEIGHT,
      padding: PADDING,
    },
    sourceBounds: {
      min_lng: round(bounds.minX, 9),
      max_lng: round(bounds.maxX, 9),
      min_lat: round(bounds.minY, 9),
      max_lat: round(bounds.maxY, 9),
    },
    stats: {
      lane_line_count: laneLines.length,
      lane_area_count: laneAreas.length,
      trigger_area_count: triggerAreas.length,
      focus_count: focusPoints.length,
    },
    laneLines,
    laneAreas,
    triggerAreas,
    focusPoints,
    primaryPath,
  }
}

function deriveFocusPoints(triggerAreas: RoadnetTriggerArea[], primaryPath: StagePointTuple[]): RoadnetFocusPoint[] {
  if (triggerAreas.length) {
    return triggerAreas
      .map((area) => ({
        id: area.id,
        name: area.name,
        pin: 0,
        x: area.center[0],
        y: area.center[1],
        score: polygonArea(area.rings[0] ?? []),
      }))
      .sort((left, right) => right.score - left.score)
      .slice(0, 8)
      .map((item, index) => ({
        id: item.id,
        name: item.name,
        pin: index + 1,
        x: item.x,
        y: item.y,
      }))
  }

  if (primaryPath.length >= 2) {
    return [0.18, 0.38, 0.62, 0.82].map((ratio, index) => {
      const point = pointOnPath(primaryPath, ratio)
      return {
        id: `focus-${index + 1}`,
        name: `路口 ${index + 1}`,
        pin: index + 1,
        x: point[0],
        y: point[1],
      }
    })
  }

  return []
}

function selectPrimaryPath(laneLines: RoadnetLineFeature[]) {
  return laneLines.reduce<StagePointTuple[]>(
    (best, current) => (pathLength(current.points) > pathLength(best) ? current.points : best),
    [],
  )
}

function dedupeFocusPoints(points: RoadnetFocusPoint[]) {
  const deduped: RoadnetFocusPoint[] = []
  points.forEach((point) => {
    const duplicated = deduped.some((existing) => Math.hypot(existing.x - point.x, existing.y - point.y) < 18)
    if (!duplicated) {
      deduped.push({
        ...point,
        pin: deduped.length + 1,
      })
    }
  })
  return deduped.slice(0, 8)
}

function collectBounds(lines: RawLineFeature[], areas: RawAreaFeature[]) {
  const points: RawPoint[] = []
  lines.forEach((line) => {
    points.push(...line.points)
  })
  areas.forEach((area) => {
    area.rings.forEach((ring) => points.push(...ring))
  })

  if (!points.length) return null
  return pointsToBounds(points)
}

function collectExtendedBounds(
  lines: RawLineFeature[],
  areas: RawAreaFeature[],
  triggers: RawTriggerArea[],
  focusHints: RawFocusPoint[],
) {
  const points: RawPoint[] = []
  lines.forEach((line) => {
    points.push(...line.points)
  })
  areas.forEach((area) => {
    area.rings.forEach((ring) => points.push(...ring))
  })
  triggers.forEach((trigger) => {
    trigger.rings.forEach((ring) => points.push(...ring))
    points.push(trigger.center)
  })
  focusHints.forEach((point) => {
    points.push([point.x, point.y])
  })

  if (!points.length) {
    throw new Error('导入失败：文件中没有找到任何可解析的坐标。')
  }

  return pointsToBounds(points)
}

function pointsToBounds(points: RawPoint[]) {
  const xs = points.map((point) => point[0])
  const ys = points.map((point) => point[1])
  return {
    minX: Math.min(...xs),
    maxX: Math.max(...xs),
    minY: Math.min(...ys),
    maxY: Math.max(...ys),
  }
}

function expandBounds(bounds: { minX: number; maxX: number; minY: number; maxY: number }) {
  const spanX = Math.max(bounds.maxX - bounds.minX, 1e-9)
  const spanY = Math.max(bounds.maxY - bounds.minY, 1e-9)
  const padX = spanX * 0.08
  const padY = spanY * 0.08

  return {
    minX: bounds.minX - padX,
    maxX: bounds.maxX + padX,
    minY: bounds.minY - padY,
    maxY: bounds.maxY + padY,
  }
}

function projectPoint(
  point: RawPoint,
  bounds: { minX: number; maxX: number; minY: number; maxY: number },
): StagePointTuple {
  const spanX = Math.max(bounds.maxX - bounds.minX, 1e-9)
  const spanY = Math.max(bounds.maxY - bounds.minY, 1e-9)
  const scale = Math.min((WIDTH - 2 * PADDING) / spanX, (HEIGHT - 2 * PADDING) / spanY)
  const offsetX = (WIDTH - spanX * scale) / 2
  const offsetY = (HEIGHT - spanY * scale) / 2

  return [
    round(offsetX + (point[0] - bounds.minX) * scale, 3),
    round(offsetY + (bounds.maxY - point[1]) * scale, 3),
  ]
}

function pointOnPath(path: StagePointTuple[], ratio: number): StagePointTuple {
  if (path.length < 2) return path[0] ?? [WIDTH / 2, HEIGHT / 2]

  const lengths = path.slice(1).map((point, index) => distance(point, path[index]))
  const total = lengths.reduce((sum, value) => sum + value, 0)
  let cursor = total * ratio

  for (let index = 0; index < lengths.length; index += 1) {
    const length = lengths[index]
    if (cursor <= length) {
      const start = path[index]
      const end = path[index + 1]
      const local = length === 0 ? 0 : cursor / length
      return [start[0] + (end[0] - start[0]) * local, start[1] + (end[1] - start[1]) * local]
    }
    cursor -= length
  }

  return path[path.length - 1]
}

function parseSumoShape(shape: string | null) {
  if (!shape) return []
  return shape
    .trim()
    .split(/\s+/)
    .map((item) => item.split(',').map((part) => Number(part)))
    .filter((item) => item.length >= 2 && Number.isFinite(item[0]) && Number.isFinite(item[1]))
    .map((item) => [item[0], item[1]] as RawPoint)
}

function buildSumoBoundaryLineFeatures(edgeId: string, lanes: SumoLaneSeed[]) {
  if (!lanes.length) return []

  const profiles = lanes.map((lane) => ({
    ...lane,
    center: pointOnRawPath(lane.points, 0.5),
    direction: getRawPathDirection(lane.points),
  }))

  const reference = profiles[0]?.direction ?? { x: 1, y: 0 }
  let sumDirX = 0
  let sumDirY = 0
  let sumCenterX = 0
  let sumCenterY = 0

  profiles.forEach((profile) => {
    const aligned =
      profile.direction.x * reference.x + profile.direction.y * reference.y < 0
        ? { x: -profile.direction.x, y: -profile.direction.y }
        : profile.direction

    sumDirX += aligned.x
    sumDirY += aligned.y
    sumCenterX += profile.center[0]
    sumCenterY += profile.center[1]
  })

  const dirLength = Math.hypot(sumDirX, sumDirY) || 1
  const tangent = {
    x: sumDirX / dirLength,
    y: sumDirY / dirLength,
  }
  const normal = {
    x: -tangent.y,
    y: tangent.x,
  }
  const groupCenter: RawPoint = [sumCenterX / profiles.length, sumCenterY / profiles.length]

  const ordered = profiles
    .map((profile) => ({
      ...profile,
      offset: (profile.center[0] - groupCenter[0]) * normal.x + (profile.center[1] - groupCenter[1]) * normal.y,
    }))
    .sort((left, right) => {
      if (Math.abs(left.offset - right.offset) > 1e-6) {
        return left.offset - right.offset
      }
      return left.laneIndex - right.laneIndex
    })

  const features: RawLineFeature[] = []
  const first = ordered[0]
  if (!first) return features

  const firstBoundary = offsetPolyline(first.points, -first.width / 2)
  if (firstBoundary.length >= 2) {
    features.push({
      id: `${edgeId || first.id}-boundary-0`,
      lane_id: first.lane_id,
      kind: 'boundary_left',
      points: firstBoundary,
    })
  }

  ordered.forEach((profile, index) => {
    const boundary = offsetPolyline(profile.points, profile.width / 2)
    if (boundary.length < 2) return
    features.push({
      id: `${edgeId || profile.id}-boundary-${index + 1}`,
      lane_id: profile.lane_id,
      kind: index === ordered.length - 1 ? 'boundary_right' : 'boundary_inner',
      points: boundary,
    })
  })

  return mergeRawLineFeatures(features)
}

function buildLaneAreaFromCenterLine(points: RawPoint[], width: number): RawPoint[][] {
  if (points.length < 2 || width <= 0) return []
  const halfWidth = width / 2
  const leftSide = offsetPolyline(points, halfWidth)
  const rightSide = offsetPolyline(points, -halfWidth)
  if (leftSide.length < 2 || rightSide.length < 2) return []
  const ring = closeRing([...leftSide, ...rightSide.slice().reverse()])
  return ring.length >= 4 ? [ring] : []
}

function offsetPolyline(points: RawPoint[], offset: number): RawPoint[] {
  return points.map((point, index) => {
    const prevNormal = getSegmentNormal(points[index - 1], point)
    const nextNormal = getSegmentNormal(point, points[index + 1])
    const normal = combineOffsetNormal(prevNormal, nextNormal)
    return [point[0] + normal[0] * offset, point[1] + normal[1] * offset]
  })
}

function pointOnRawPath(path: RawPoint[], ratio: number): RawPoint {
  if (path.length < 2) return path[0] ?? [0, 0]

  const lengths = path.slice(1).map((point, index) => rawDistance(point, path[index]))
  const total = lengths.reduce((sum, value) => sum + value, 0)
  let cursor = total * ratio

  for (let index = 0; index < lengths.length; index += 1) {
    const length = lengths[index]
    if (cursor <= length) {
      const start = path[index]
      const end = path[index + 1]
      const local = length === 0 ? 0 : cursor / length
      return [start[0] + (end[0] - start[0]) * local, start[1] + (end[1] - start[1]) * local]
    }
    cursor -= length
  }

  return path[path.length - 1]
}

function getRawPathDirection(points: RawPoint[]) {
  if (points.length < 2) {
    return { x: 1, y: 0 }
  }

  const from = pointOnRawPath(points, 0.32)
  const to = pointOnRawPath(points, 0.68)
  const dx = to[0] - from[0]
  const dy = to[1] - from[1]
  const length = Math.hypot(dx, dy)

  if (length < 1e-6) {
    const first = points[0]
    const last = points[points.length - 1]
    const fallbackDx = last[0] - first[0]
    const fallbackDy = last[1] - first[1]
    const fallbackLength = Math.hypot(fallbackDx, fallbackDy)
    if (fallbackLength < 1e-6) {
      return { x: 1, y: 0 }
    }
    return {
      x: fallbackDx / fallbackLength,
      y: fallbackDy / fallbackLength,
    }
  }

  return {
    x: dx / length,
    y: dy / length,
  }
}

function pathLengthRaw(points: RawPoint[]) {
  let total = 0
  for (let index = 1; index < points.length; index += 1) {
    total += rawDistance(points[index], points[index - 1])
  }
  return total
}

function rawDistance(left: RawPoint, right: RawPoint) {
  return Math.hypot(left[0] - right[0], left[1] - right[1])
}

function mergeRawLineFeatures(lines: RawLineFeature[]) {
  const merged = lines
    .filter((line) => line.points.length >= 2)
    .map((line) => ({
      ...line,
      points: [...line.points],
    }))

  let changed = true
  while (changed) {
    changed = false
    for (let leftIndex = 0; leftIndex < merged.length; leftIndex += 1) {
      for (let rightIndex = leftIndex + 1; rightIndex < merged.length; rightIndex += 1) {
        if (merged[leftIndex].kind !== merged[rightIndex].kind) {
          continue
        }

        const next = tryMergeRawPointSeries(merged[leftIndex].points, merged[rightIndex].points)
        if (!next) {
          continue
        }

        merged[leftIndex] = {
          ...merged[leftIndex],
          points: next,
        }
        merged.splice(rightIndex, 1)
        changed = true
        break
      }

      if (changed) {
        break
      }
    }
  }

  return merged.filter((line) => pathLengthRaw(line.points) >= 1)
}

function tryMergeRawPointSeries(left: RawPoint[], right: RawPoint[]) {
  const threshold = 0.8
  const alignment = 0.94
  const leftStart = left[0]
  const leftEnd = left[left.length - 1]
  const rightStart = right[0]
  const rightEnd = right[right.length - 1]
  const leftStartDir = getRawDirectionAtStart(left)
  const leftEndDir = getRawDirectionAtEnd(left)
  const rightStartDir = getRawDirectionAtStart(right)
  const rightEndDir = getRawDirectionAtEnd(right)

  if (rawDistance(leftEnd, rightStart) <= threshold && dotRawDirection(leftEndDir, rightStartDir) >= alignment) {
    return [...left, ...right.slice(1)]
  }

  if (
    rawDistance(leftEnd, rightEnd) <= threshold &&
    dotRawDirection(leftEndDir, { x: -rightEndDir.x, y: -rightEndDir.y }) >= alignment
  ) {
    const reversed = [...right].reverse()
    return [...left, ...reversed.slice(1)]
  }

  if (
    rawDistance(leftStart, rightEnd) <= threshold &&
    dotRawDirection({ x: -leftStartDir.x, y: -leftStartDir.y }, rightEndDir) >= alignment
  ) {
    return [...right, ...left.slice(1)]
  }

  if (
    rawDistance(leftStart, rightStart) <= threshold &&
    dotRawDirection({ x: -leftStartDir.x, y: -leftStartDir.y }, { x: -rightStartDir.x, y: -rightStartDir.y }) >= alignment
  ) {
    const reversedLeft = [...left].reverse()
    return [...right, ...reversedLeft.slice(1)]
  }

  return null
}

function getRawDirectionAtStart(points: RawPoint[]) {
  for (let index = 1; index < points.length; index += 1) {
    const dx = points[index][0] - points[0][0]
    const dy = points[index][1] - points[0][1]
    const length = Math.hypot(dx, dy)
    if (length > 1e-6) {
      return { x: dx / length, y: dy / length }
    }
  }
  return { x: 1, y: 0 }
}

function getRawDirectionAtEnd(points: RawPoint[]) {
  for (let index = points.length - 2; index >= 0; index -= 1) {
    const dx = points[points.length - 1][0] - points[index][0]
    const dy = points[points.length - 1][1] - points[index][1]
    const length = Math.hypot(dx, dy)
    if (length > 1e-6) {
      return { x: dx / length, y: dy / length }
    }
  }
  return { x: 1, y: 0 }
}

function dotRawDirection(left: { x: number; y: number }, right: { x: number; y: number }) {
  return left.x * right.x + left.y * right.y
}

function getSegmentNormal(start: RawPoint | undefined, end: RawPoint | undefined): RawPoint | null {
  if (!start || !end) return null
  const dx = end[0] - start[0]
  const dy = end[1] - start[1]
  const length = Math.hypot(dx, dy)
  if (length < 1e-9) return null
  return [-dy / length, dx / length]
}

function combineOffsetNormal(prevNormal: RawPoint | null, nextNormal: RawPoint | null): RawPoint {
  if (prevNormal && nextNormal) {
    const merged: RawPoint = [prevNormal[0] + nextNormal[0], prevNormal[1] + nextNormal[1]]
    const mergedLength = Math.hypot(merged[0], merged[1])
    if (mergedLength > 1e-9) {
      const unit: RawPoint = [merged[0] / mergedLength, merged[1] / mergedLength]
      const dot = Math.max(0.35, Math.abs(unit[0] * nextNormal[0] + unit[1] * nextNormal[1]))
      return [unit[0] / dot, unit[1] / dot]
    }
  }

  return prevNormal ?? nextNormal ?? [0, 0]
}

function findFirstArray(root: any, keys: string[]) {
  for (const key of keys) {
    if (Array.isArray(root?.[key])) {
      return root[key]
    }
  }
  return null
}

function firstElementByTagName(root: any, tagName: string) {
  if (!root || typeof root.getElementsByTagName !== 'function') {
    return null
  }

  const collection = root.getElementsByTagName(tagName)
  if (!collection) {
    return null
  }

  if (typeof collection.item === 'function') {
    return collection.item(0)
  }

  return Array.isArray(collection) ? collection[0] ?? null : collection[0] ?? null
}

function readGeometryPoints(value: any): RawPoint[] {
  const unwrapped = maybeParseJson(value)
  if (Array.isArray(unwrapped)) {
    if (unwrapped.every((item) => !!readPoint(item))) {
      return readPointList(unwrapped)
    }
  }

  if (!unwrapped || typeof unwrapped !== 'object') {
    return []
  }

  const geometry = findFirstArray(unwrapped, ['geometry', 'points', 'coordinates', 'path', 'shape'])
  return geometry ? readPointList(geometry) : []
}

function readBoundarySegments(value: any): RawPoint[][] {
  const unwrapped = maybeParseJson(value)
  if (!unwrapped) return []

  if (Array.isArray(unwrapped)) {
    if (unwrapped.every((item) => !!readPoint(item))) {
      const points = readPointList(unwrapped)
      return points.length >= 2 ? [points] : []
    }

    return unwrapped
      .map((segment) => readPointList(segment))
      .filter((points) => points.length >= 2)
  }

  if (typeof unwrapped === 'object' && Array.isArray(unwrapped.segmentsList)) {
    return unwrapped.segmentsList
      .map((segment: any) => readGeometryPoints(segment?.geometry ?? segment?.points ?? segment?.coordinates ?? segment))
      .filter((points: RawPoint[]) => points.length >= 2)
  }

  const direct = readGeometryPoints(unwrapped)
  return direct.length >= 2 ? [direct] : []
}

function readPolygonRings(value: any): RawPoint[][] {
  if (!value) return []

  if (Array.isArray(value)) {
    if (value.every((item) => !!readPoint(item))) {
      const ring = closeRing(readPointList(value))
      return ring.length >= 4 ? [ring] : []
    }

    return value
      .map((ring) => closeRing(readPointList(ring)))
      .filter((ring) => ring.length >= 4)
  }

  const unwrapped = maybeParseJson(value)
  if (!unwrapped || typeof unwrapped !== 'object') {
    return []
  }

  if (Array.isArray(unwrapped.coordinates)) {
    if (Array.isArray(unwrapped.coordinates[0]) && Array.isArray(unwrapped.coordinates[0][0])) {
      return unwrapped.coordinates
        .map((ring: any) => closeRing(readPointList(ring)))
        .filter((ring: RawPoint[]) => ring.length >= 4)
    }

    const ring = closeRing(readPointList(unwrapped.coordinates))
    return ring.length >= 4 ? [ring] : []
  }

  if (Array.isArray(unwrapped.rings)) {
    return unwrapped.rings
      .map((ring: any) => closeRing(readPointList(ring)))
      .filter((ring: RawPoint[]) => ring.length >= 4)
  }

  return []
}

function readPointList(value: any): RawPoint[] {
  if (!Array.isArray(value)) return []
  return value.map(readPoint).filter((item): item is RawPoint => !!item)
}

function readPoint(value: any): RawPoint | null {
  if (Array.isArray(value)) {
    const x = toFiniteNumber(value[0])
    const y = toFiniteNumber(value[1])
    return x !== null && y !== null ? [x, y] : null
  }

  if (typeof value === 'object' && value) {
    const xCandidate = firstDefined(value.x, value.lng, value.lon, value.longitude)
    const yCandidate = firstDefined(value.y, value.lat, value.latitude)
    const x = xCandidate === undefined ? null : toFiniteNumber(xCandidate)
    const y = yCandidate === undefined ? null : toFiniteNumber(yCandidate)
    return x !== null && y !== null ? [x, y] : null
  }

  return null
}

function maybeParseJson(value: any) {
  if (typeof value !== 'string') return value
  const trimmed = value.trim()
  if (!trimmed) return null
  if (!(trimmed.startsWith('{') || trimmed.startsWith('['))) {
    return value
  }
  try {
    return JSON.parse(trimmed)
  } catch {
    return value
  }
}

function safeParseJson(text: string, formatName: string) {
  try {
    return JSON.parse(text)
  } catch {
    throw new Error(`${formatName} 文件不是合法的 JSON。`)
  }
}

function normalizeString(value: any) {
  return typeof value === 'string' && value.trim() ? value.trim() : null
}

function normalizePin(value: any) {
  const parsed = Number(value)
  return Number.isFinite(parsed) && parsed > 0 ? Math.round(parsed) : undefined
}

function toFiniteNumber(value: any) {
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : null
}

function firstDefined<T>(...values: T[]) {
  return values.find((value) => value !== undefined && value !== null)
}

function resolveLineKind(kind: string | null) {
  if (!kind) return 'lane_line'
  const value = kind.toLowerCase()
  if (value.includes('center')) return 'center_line'
  if (value.includes('left') && value.includes('bound')) return 'boundary_left'
  if (value.includes('right') && value.includes('bound')) return 'boundary_right'
  if (value.includes('bound')) return 'boundary'
  return 'lane_line'
}

function resolveAreaKind(kind: string | null) {
  if (!kind) return 'lane_area'
  const value = kind.toLowerCase()
  if (value.includes('lane')) return 'lane_area'
  if (value.includes('conflict')) return 'conflict_area'
  return 'lane_area'
}

function isTriggerKind(kind: string | null, props: Record<string, any>) {
  if (kind) {
    const value = kind.toLowerCase()
    if (
      value.includes('trigger') ||
      value.includes('conflict') ||
      value.includes('junction') ||
      value.includes('intersection') ||
      value.includes('monitor')
    ) {
      return true
    }
  }

  const name = normalizeString(props.name ?? props.label)
  return !!name && /(监测|冲突|路口|intersection|junction)/i.test(name)
}

function computePolygonCenter(rings: RawPoint[][]): RawPoint {
  const ring = rings[0] ?? []
  if (!ring.length) return [0, 0]

  let area = 0
  let x = 0
  let y = 0

  for (let index = 0; index < ring.length - 1; index += 1) {
    const current = ring[index]
    const next = ring[index + 1]
    const cross = current[0] * next[1] - next[0] * current[1]
    area += cross
    x += (current[0] + next[0]) * cross
    y += (current[1] + next[1]) * cross
  }

  if (Math.abs(area) < 1e-9) {
    const xs = ring.map((point) => point[0])
    const ys = ring.map((point) => point[1])
    return [(Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2]
  }

  return [x / (3 * area), y / (3 * area)]
}

function polygonArea(ring: StagePointTuple[]) {
  if (ring.length < 3) return 0
  let area = 0
  for (let index = 0; index < ring.length - 1; index += 1) {
    area += ring[index][0] * ring[index + 1][1] - ring[index + 1][0] * ring[index][1]
  }
  return Math.abs(area) / 2
}

function closeRing(points: RawPoint[]) {
  if (points.length < 3) return points
  const first = points[0]
  const last = points[points.length - 1]
  if (first[0] === last[0] && first[1] === last[1]) {
    return points
  }
  return [...points, first]
}

function toPointObject(point: StagePointTuple) {
  return {
    x: point[0],
    y: point[1],
  }
}

function pathLength(points: StagePointTuple[]) {
  let total = 0
  for (let index = 1; index < points.length; index += 1) {
    total += distance(points[index], points[index - 1])
  }
  return total
}

function distance(left: StagePointTuple, right: StagePointTuple) {
  return Math.hypot(left[0] - right[0], left[1] - right[1])
}

function round(value: number, digits = 0) {
  const factor = 10 ** digits
  return Math.round(value * factor) / factor
}
