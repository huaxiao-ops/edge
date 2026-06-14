import type { RoadnetSceneAsset, StagePointTuple } from '../lib/sceneMap'
import { strokeLine, traceLine } from './geometry'
import type { SchematicSegment, SchematicTick } from './sumoDisplay'

export function drawRoadnetLineFeatures(ctx: CanvasRenderingContext2D, lines: RoadnetSceneAsset['laneLines']) {
  lines.forEach((line) => {
    if (line.kind === 'center_line') {
      strokeLine(ctx, line.points, {
        strokeStyle: 'rgba(166,241,255,.94)',
        lineWidth: 2.8,
      })
    } else if (line.kind.startsWith('boundary')) {
      strokeLine(ctx, line.points, {
        strokeStyle: 'rgba(98,182,255,.82)',
        lineWidth: 2,
      })
    } else {
      strokeLine(ctx, line.points, {
        strokeStyle: 'rgba(52,146,255,.5)',
        lineWidth: 1.8,
      })
    }
  })
}

export function drawMarkerPin(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  kind: 'cyan' | 'amber' | 'neutral',
  _label: number,
  pulse: number,
) {
  const palette =
    kind === 'amber'
      ? ['#f8aa25', 'rgba(248,170,37,.42)']
      : kind === 'neutral'
        ? ['#dceafb', 'rgba(220,234,251,.28)']
        : ['#27d5ff', 'rgba(39,213,255,.45)']

  ctx.save()
  ctx.translate(x, y)
  ctx.shadowColor = palette[1]
  ctx.shadowBlur = 16
  ctx.fillStyle = palette[1]
  ctx.beginPath()
  ctx.arc(0, 0, 10 * pulse, 0, Math.PI * 2)
  ctx.fill()
  ctx.beginPath()
  ctx.moveTo(0, 12)
  ctx.lineTo(-4, 4)
  ctx.arc(0, 0, 8, Math.PI * 0.78, Math.PI * 2.22)
  ctx.lineTo(4, 4)
  ctx.closePath()
  ctx.fillStyle = palette[0]
  ctx.fill()
  ctx.restore()
}

export function drawStageBackground(
  ctx: CanvasRenderingContext2D,
  width: number,
  height: number,
  time: number,
  variant: 'default' | 'sumo' = 'default',
) {
  if (variant === 'sumo') {
    ctx.fillStyle = '#061221'
    ctx.fillRect(0, 0, width, height)

    const wash = ctx.createRadialGradient(width * 0.56, height * 0.44, 0, width * 0.56, height * 0.44, width * 0.48)
    wash.addColorStop(0, 'rgba(36,178,255,.18)')
    wash.addColorStop(0.42, 'rgba(19,120,214,.1)')
    wash.addColorStop(1, 'rgba(0,0,0,0)')
    ctx.fillStyle = wash
    ctx.fillRect(0, 0, width, height)

    ctx.save()
    ctx.globalAlpha = 0.18
    ctx.strokeStyle = 'rgba(116,196,244,.09)'
    ctx.lineWidth = 1
    ctx.setLineDash([2, 28])
    ctx.lineDashOffset = -(time * 6)
    for (let x = 42; x <= width; x += 124) {
      ctx.beginPath()
      ctx.moveTo(x, 0)
      ctx.lineTo(x, height)
      ctx.stroke()
    }
    for (let y = 36; y <= height; y += 124) {
      ctx.beginPath()
      ctx.moveTo(0, y)
      ctx.lineTo(width, y)
      ctx.stroke()
    }
    ctx.restore()
    return
  }

  ctx.fillStyle = '#06101d'
  ctx.fillRect(0, 0, width, height)

  const glow = ctx.createRadialGradient(width * 0.54, height * 0.5, 0, width * 0.54, height * 0.5, width * 0.36)
  glow.addColorStop(0, 'rgba(0,180,255,.18)')
  glow.addColorStop(0.5, 'rgba(0,140,220,.08)')
  glow.addColorStop(1, 'rgba(0,180,255,0)')
  ctx.fillStyle = glow
  ctx.fillRect(0, 0, width, height)

  ctx.save()
  ctx.globalAlpha = 0.16
  ctx.strokeStyle = 'rgba(0,180,255,.18)'
  ctx.lineWidth = 1
  ctx.setLineDash([2, 20])
  ctx.lineDashOffset = -(time * 10)
  for (let x = 0; x <= width; x += 56) {
    ctx.beginPath()
    ctx.moveTo(x, 0)
    ctx.lineTo(x, height)
    ctx.stroke()
  }
  for (let y = 0; y <= height; y += 56) {
    ctx.beginPath()
    ctx.moveTo(0, y)
    ctx.lineTo(width, y)
    ctx.stroke()
  }
  ctx.restore()
}

export function drawSchematicStroke(
  ctx: CanvasRenderingContext2D,
  points: StagePointTuple[],
  style: {
    color: string
    width: number
    shadowColor?: string
    shadowBlur?: number
    alpha?: number
  },
) {
  if (points.length < 2) return
  ctx.save()
  traceLine(ctx, points)
  ctx.strokeStyle = style.color
  ctx.lineWidth = style.width
  ctx.lineCap = 'round'
  ctx.lineJoin = 'round'
  ctx.globalAlpha = style.alpha ?? 1
  if (style.shadowColor) {
    ctx.shadowColor = style.shadowColor
    ctx.shadowBlur = style.shadowBlur ?? 16
  }
  ctx.stroke()
  ctx.restore()
}

export function drawSchematicRoad(ctx: CanvasRenderingContext2D, points: StagePointTuple[], kind: SchematicSegment['kind']) {
  const isTrunk = kind === 'trunk'
  drawSchematicStroke(ctx, points, {
    color: isTrunk ? 'rgba(18,110,188,.4)' : 'rgba(16,96,170,.32)',
    width: isTrunk ? 9.5 : 7.2,
    shadowColor: isTrunk ? 'rgba(34,178,255,.18)' : 'rgba(34,168,255,.12)',
    shadowBlur: isTrunk ? 24 : 18,
  })
  drawSchematicStroke(ctx, points, {
    color: isTrunk ? 'rgba(104,214,255,.96)' : 'rgba(88,202,255,.84)',
    width: isTrunk ? 4.2 : 3.1,
  })
  drawSchematicStroke(ctx, points, {
    color: isTrunk ? 'rgba(232,248,255,.92)' : 'rgba(214,242,255,.86)',
    width: isTrunk ? 1.5 : 1.15,
  })
}

export function drawSchematicTick(ctx: CanvasRenderingContext2D, tick: SchematicTick) {
  drawSchematicStroke(ctx, [tick.start, tick.end], {
    color: 'rgba(82,198,248,.78)',
    width: 2.2,
  })
  drawSchematicStroke(ctx, [tick.start, tick.end], {
    color: 'rgba(232,247,255,.9)',
    width: 0.92,
  })
}
