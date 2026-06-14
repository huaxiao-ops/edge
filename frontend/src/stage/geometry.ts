import type { StagePointTuple } from '../lib/sceneMap'

export function clamp(value: number, min: number, max: number) {
  return Math.min(Math.max(value, min), max)
}

export function findNearestPoint<T extends { x: number; y: number }>(
  points: T[],
  point: { x: number; y: number } | null,
  threshold: number,
): T | null {
  if (!point) return null
  let best: T | null = null
  let bestDistance = threshold

  points.forEach((item) => {
    const distance = Math.hypot(item.x - point.x, item.y - point.y)
    if (distance <= bestDistance) {
      best = item
      bestDistance = distance
    }
  })

  return best
}

export function pointOnRoad(road: StagePointTuple[], ratio: number) {
  if (road.length < 2) return { x: 0, y: 0 }
  const lengths = road.slice(1).map((point, index) => {
    const prev = road[index]
    return Math.hypot(point[0] - prev[0], point[1] - prev[1])
  })
  const total = lengths.reduce((sum, value) => sum + value, 0)
  let cursor = total * ratio

  for (let index = 0; index < lengths.length; index += 1) {
    const length = lengths[index]
    if (cursor <= length) {
      const start = road[index]
      const end = road[index + 1]
      const local = length === 0 ? 0 : cursor / length
      return {
        x: start[0] + (end[0] - start[0]) * local,
        y: start[1] + (end[1] - start[1]) * local,
      }
    }
    cursor -= length
  }

  const last = road[road.length - 1]
  return { x: last[0], y: last[1] }
}

export function traceLine(ctx: CanvasRenderingContext2D, points: StagePointTuple[]) {
  if (!points.length) return
  ctx.beginPath()
  ctx.moveTo(points[0][0], points[0][1])
  points.slice(1).forEach((point) => ctx.lineTo(point[0], point[1]))
}

export function traceRings(ctx: CanvasRenderingContext2D, rings: StagePointTuple[][]) {
  ctx.beginPath()
  rings.forEach((ring) => {
    if (!ring.length) return
    ctx.moveTo(ring[0][0], ring[0][1])
    ring.slice(1).forEach((point) => ctx.lineTo(point[0], point[1]))
    ctx.closePath()
  })
}

export function strokeLine(
  ctx: CanvasRenderingContext2D,
  points: StagePointTuple[],
  style: {
    strokeStyle: string
    lineWidth: number
    lineDash?: number[]
    lineCap?: CanvasLineCap
    lineJoin?: CanvasLineJoin
    globalAlpha?: number
  },
) {
  if (points.length < 2) return
  ctx.save()
  traceLine(ctx, points)
  ctx.strokeStyle = style.strokeStyle
  ctx.lineWidth = style.lineWidth
  ctx.lineCap = style.lineCap ?? 'round'
  ctx.lineJoin = style.lineJoin ?? 'round'
  ctx.globalAlpha = style.globalAlpha ?? 1
  ctx.setLineDash(style.lineDash ?? [])
  ctx.stroke()
  ctx.restore()
}

export function fillArea(
  ctx: CanvasRenderingContext2D,
  rings: StagePointTuple[][],
  style: {
    fillStyle: string
    strokeStyle?: string
    lineWidth?: number
    globalAlpha?: number
  },
) {
  if (!rings.length) return
  ctx.save()
  traceRings(ctx, rings)
  ctx.fillStyle = style.fillStyle
  ctx.globalAlpha = style.globalAlpha ?? 1
  ctx.fill()
  if (style.strokeStyle && style.lineWidth) {
    ctx.strokeStyle = style.strokeStyle
    ctx.lineWidth = style.lineWidth
    ctx.stroke()
  }
  ctx.restore()
}

export function getDistance(left: StagePointTuple, right: StagePointTuple) {
  return Math.hypot(right[0] - left[0], right[1] - left[1])
}

export function getPolylineLength(points: StagePointTuple[]) {
  return points.slice(1).reduce((sum, point, index) => sum + getDistance(points[index], point), 0)
}

export function averagePoint(points: StagePointTuple[]) {
  if (!points.length) return null
  const sum = points.reduce(
    (acc, point) => ({
      x: acc.x + point[0],
      y: acc.y + point[1],
    }),
    { x: 0, y: 0 },
  )
  return [sum.x / points.length, sum.y / points.length] as StagePointTuple
}

export function dedupePolyline(points: StagePointTuple[], minGap = 12) {
  return points.reduce<StagePointTuple[]>((result, point) => {
    const prev = result[result.length - 1]
    if (!prev || getDistance(prev, point) >= minGap) {
      result.push(point)
    }
    return result
  }, [])
}

export function extendLineEnd(prev: StagePointTuple, last: StagePointTuple, distance: number) {
  const dx = last[0] - prev[0]
  const dy = last[1] - prev[1]
  const length = Math.hypot(dx, dy) || 1
  return [last[0] + (dx / length) * distance, last[1] + (dy / length) * distance] as StagePointTuple
}

export function projectPointOnSegment(point: StagePointTuple, start: StagePointTuple, end: StagePointTuple) {
  const dx = end[0] - start[0]
  const dy = end[1] - start[1]
  const lengthSquared = dx * dx + dy * dy
  const ratio =
    lengthSquared === 0
      ? 0
      : clamp(((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) / lengthSquared, 0, 1)
  const projected = [start[0] + dx * ratio, start[1] + dy * ratio] as StagePointTuple
  const length = Math.hypot(dx, dy) || 1

  return {
    point: projected,
    distance: getDistance(point, projected),
    tangent: {
      x: dx / length,
      y: dy / length,
    },
  }
}

export function getNearestPointOnPolyline(point: StagePointTuple, points: StagePointTuple[]) {
  if (points.length < 2) return null
  let best: { point: StagePointTuple; distance: number } | null = null

  for (let index = 1; index < points.length; index += 1) {
    const current = projectPointOnSegment(point, points[index - 1], points[index])
    if (!best || current.distance < best.distance) {
      best = {
        point: current.point,
        distance: current.distance,
      }
    }
  }

  return best ? best.point : null
}

export function samplePolyline(points: StagePointTuple[], distance: number) {
  if (points.length < 2) return null
  let remaining = distance

  for (let index = 1; index < points.length; index += 1) {
    const start = points[index - 1]
    const end = points[index]
    const length = getDistance(start, end)

    if (remaining <= length) {
      const ratio = length === 0 ? 0 : remaining / length
      return {
        point: [start[0] + (end[0] - start[0]) * ratio, start[1] + (end[1] - start[1]) * ratio] as StagePointTuple,
        tangent: {
          x: (end[0] - start[0]) / (length || 1),
          y: (end[1] - start[1]) / (length || 1),
        },
      }
    }

    remaining -= length
  }

  const prev = points[points.length - 2]
  const last = points[points.length - 1]
  const length = getDistance(prev, last) || 1
  return {
    point: last,
    tangent: {
      x: (last[0] - prev[0]) / length,
      y: (last[1] - prev[1]) / length,
    },
  }
}
