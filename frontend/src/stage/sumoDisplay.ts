import { getRoadnetPrimaryPath, type RoadnetSceneAsset, type StagePointTuple } from '../lib/sceneMap'
import {
  averagePoint,
  dedupePolyline,
  extendLineEnd,
  findNearestPoint,
  getDistance,
  getNearestPointOnPolyline,
  getPolylineLength,
  pointOnRoad,
  samplePolyline,
} from './geometry'

export interface SchematicSegment {
  points: StagePointTuple[]
  kind: 'trunk' | 'spur'
}

export interface SchematicTick {
  start: StagePointTuple
  end: StagePointTuple
}

export interface SumoDisplayNetwork {
  segments: SchematicSegment[]
  ticks: SchematicTick[]
  backbone: StagePointTuple[]
}

const sumoDisplayCache = new Map<string, SumoDisplayNetwork>()

function buildSchematicTicks(points: StagePointTuple[], kind: SchematicSegment['kind']) {
  const total = getPolylineLength(points)
  if (total < 72) return []

  const spacing = kind === 'trunk' ? 52 : 60
  const startOffset = kind === 'trunk' ? 30 : 36
  const reach = kind === 'trunk' ? 16 : 12
  const lift = kind === 'trunk' ? 6 : 4
  const ticks: SchematicTick[] = []

  for (let cursor = startOffset, index = 0; cursor < total - 18; cursor += spacing, index += 1) {
    const sample = samplePolyline(points, cursor)
    if (!sample) continue

    const nx = -sample.tangent.y
    const ny = sample.tangent.x
    const bias = index % 2 === 0 ? 1 : -1
    const anchorX = sample.point[0] + nx * bias * lift
    const anchorY = sample.point[1] + ny * bias * lift
    ticks.push({
      start: [anchorX - nx * reach * 0.18, anchorY - ny * reach * 0.18],
      end: [anchorX + nx * reach, anchorY + ny * reach],
    })
  }

  return ticks
}

function buildAngleClusters(points: RoadnetSceneAsset['focusPoints'], root: StagePointTuple) {
  if (!points.length) return []

  const polar = points
    .map((point) => ({
      ...point,
      angle: Math.atan2(point.y - root[1], point.x - root[0]),
    }))
    .sort((left, right) => left.angle - right.angle)

  let splitIndex = 0
  let widestGap = -1

  polar.forEach((point, index) => {
    const next = polar[(index + 1) % polar.length]
    const gap = (index === polar.length - 1 ? next.angle + Math.PI * 2 : next.angle) - point.angle
    if (gap > widestGap) {
      widestGap = gap
      splitIndex = (index + 1) % polar.length
    }
  })

  const rotated = [...polar.slice(splitIndex), ...polar.slice(0, splitIndex)]
  const threshold = Math.PI / 5.6
  const clusters: typeof rotated[] = [[rotated[0]]]

  for (let index = 1; index < rotated.length; index += 1) {
    const prev = rotated[index - 1]
    const current = rotated[index]
    if (current.angle - prev.angle > threshold && clusters.length < 4) {
      clusters.push([])
    }
    clusters[clusters.length - 1].push(current)
  }

  return clusters.map((cluster) => cluster.map(({ angle, ...point }) => point))
}

function buildSumoDisplayNetwork(asset: RoadnetSceneAsset): SumoDisplayNetwork {
  const fallbackPath = dedupePolyline(getRoadnetPrimaryPath(asset), 16)
  if (!asset.focusPoints.length) {
    return {
      segments: fallbackPath.length > 1 ? [{ points: fallbackPath, kind: 'trunk' }] : [],
      ticks: fallbackPath.length > 1 ? buildSchematicTicks(fallbackPath, 'trunk') : [],
      backbone: fallbackPath,
    }
  }

  const midpoint = asset.primaryPath.length > 1 ? pointOnRoad(asset.primaryPath, 0.5) : null
  const triggerCenter = averagePoint(asset.triggerAreas.map((area) => area.center))
  const anchor = midpoint ?? {
    x: triggerCenter?.[0] ?? asset.viewport.width / 2,
    y: triggerCenter?.[1] ?? asset.viewport.height / 2,
  }
  const rootFocus = findNearestPoint(asset.focusPoints, anchor, Number.POSITIVE_INFINITY) ?? asset.focusPoints[0]
  const root = [rootFocus.x, rootFocus.y] as StagePointTuple
  const clusters = buildAngleClusters(
    asset.focusPoints.filter((point) => point.id !== rootFocus.id),
    root,
  )
  const segments: SchematicSegment[] = []
  const ticks: SchematicTick[] = []
  const trunks: StagePointTuple[][] = []

  clusters.forEach((cluster) => {
    if (!cluster.length) return

    const directionSeed = cluster.reduce(
      (acc, point) => ({
        x: acc.x + (point.x - root[0]),
        y: acc.y + (point.y - root[1]),
      }),
      { x: 0, y: 0 },
    )
    const directionLength = Math.hypot(directionSeed.x, directionSeed.y) || 1
    const direction = {
      x: directionSeed.x / directionLength,
      y: directionSeed.y / directionLength,
    }
    const scored = cluster
      .map((point) => {
        const dx = point.x - root[0]
        const dy = point.y - root[1]
        return {
          point,
          projection: dx * direction.x + dy * direction.y,
          offset: dx * -direction.y + dy * direction.x,
        }
      })
      .sort((left, right) => left.projection - right.projection)

    let trunkItems = scored.filter(
      (item, index) => cluster.length <= 2 || Math.abs(item.offset) <= 32 || index === scored.length - 1,
    )
    if (!trunkItems.length) {
      trunkItems = [scored[scored.length - 1]]
    }

    const trunkIds = new Set(trunkItems.map((item) => item.point.id))
    const trunkPoints = dedupePolyline(
      [
        root,
        ...trunkItems.map((item, index) => {
          const projected = [
            root[0] + direction.x * item.projection,
            root[1] + direction.y * item.projection,
          ] as StagePointTuple
          const blend = index === trunkItems.length - 1 ? 0.42 : 0.28
          return [
            projected[0] * (1 - blend) + item.point.x * blend,
            projected[1] * (1 - blend) + item.point.y * blend,
          ] as StagePointTuple
        }),
      ],
      18,
    )

    if (trunkPoints.length > 1) {
      const end = trunkPoints[trunkPoints.length - 1]
      const prev = trunkPoints[trunkPoints.length - 2]
      trunkPoints.push(extendLineEnd(prev, end, Math.min(76, Math.max(28, getDistance(prev, end) * 0.26))))
      segments.push({ points: trunkPoints, kind: 'trunk' })
      ticks.push(...buildSchematicTicks(trunkPoints, 'trunk'))
      trunks.push(trunkPoints)
    }

    scored.forEach((item) => {
      if (trunkIds.has(item.point.id) || trunkPoints.length < 2) return
      const anchorPoint = getNearestPointOnPolyline([item.point.x, item.point.y], trunkPoints)
      if (!anchorPoint) return

      const dx = item.point.x - anchorPoint[0]
      const dy = item.point.y - anchorPoint[1]
      const length = Math.hypot(dx, dy) || 1
      const tip = [item.point.x + (dx / length) * 16, item.point.y + (dy / length) * 16] as StagePointTuple
      const spur = dedupePolyline([anchorPoint, [item.point.x, item.point.y], tip], 10)

      if (spur.length > 1) {
        segments.push({ points: spur, kind: 'spur' })
        ticks.push(...buildSchematicTicks(spur, 'spur'))
      }
    })
  })

  if (!segments.length) {
    return {
      segments: fallbackPath.length > 1 ? [{ points: fallbackPath, kind: 'trunk' }] : [],
      ticks: fallbackPath.length > 1 ? buildSchematicTicks(fallbackPath, 'trunk') : [],
      backbone: fallbackPath,
    }
  }

  const dominantTrunks = [...trunks].sort((left, right) => getPolylineLength(right) - getPolylineLength(left)).slice(0, 2)
  dominantTrunks.sort((left, right) => left[left.length - 1][0] - right[right.length - 1][0])

  let backbone =
    dominantTrunks.length >= 2
      ? dedupePolyline([...dominantTrunks[0].slice().reverse(), ...dominantTrunks[1].slice(1)], 12)
      : dominantTrunks[0] ?? segments[0]?.points ?? []

  if (!backbone.length && fallbackPath.length > 1) {
    backbone = fallbackPath
  }

  return {
    segments,
    ticks,
    backbone,
  }
}

export function getSumoDisplayNetwork(asset: RoadnetSceneAsset) {
  const cached = sumoDisplayCache.get(asset.key)
  if (cached) return cached

  const network = buildSumoDisplayNetwork(asset)
  sumoDisplayCache.set(asset.key, network)
  return network
}
