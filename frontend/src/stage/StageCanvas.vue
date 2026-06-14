<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  regionFocus,
  regionRoads,
  senseHotspots,
  type PerceptionObjectItem,
  type PerceptionPoint,
  type SenseHotspot,
} from '../data/monitorData'
import {
  getRoadnetPrimaryPath,
  getRoadnetViewport,
  type RoadnetSceneAsset,
  type StagePointTuple,
} from '../lib/sceneMap'
import { useMonitorStore } from '../stores/monitor'
import { clamp, fillArea, findNearestPoint, pointOnRoad, traceLine, traceRings } from './geometry'
import { getSumoDisplayNetwork } from './sumoDisplay'
import {
  drawMarkerPin,
  drawRoadnetLineFeatures,
  drawSchematicRoad,
  drawSchematicTick,
  drawStageBackground,
} from './stageRender'

const props = defineProps<{
  mode: 'scene' | 'sense' | 'control'
}>()

const store = useMonitorStore()
const canvasRef = ref<HTMLCanvasElement | null>(null)
const isSumoScene = computed(() => store.activeScene?.roadnetFormat === 'sumo')
const stageContentScale = computed(() => 1)
const defaultZoom = computed(() => (isSumoScene.value ? 1.18 : 1))
const minZoom = computed(() => (isSumoScene.value ? 0.62 : 1))
const maxZoom = computed(() => (isSumoScene.value ? 12 : 6))
const zoomStep = computed(() => (isSumoScene.value ? 0.3 : 0.24))
const zoom = ref(1)
const renderedZoom = computed(() => zoom.value * stageContentScale.value)
const canPan = computed(() => renderedZoom.value > 1.001)
const panX = ref(0)
const panY = ref(0)
const isDragging = ref(false)
let frameId = 0
let dragPointerId: number | null = null
let dragStartClientX = 0
let dragStartClientY = 0
let dragStartPanX = 0
let dragStartPanY = 0

const zoomLabel = computed(() => `${Math.round(zoom.value * 100)}%`)

function getViewport() {
  return getRoadnetViewport(store.activeRoadnet)
}

function getFallbackPath() {
  return regionRoads[1]?.map(([x, y]) => [x, y] as StagePointTuple) ?? []
}

function getPrimaryPath() {
  const asset = store.activeRoadnet
  if (isSumoScene.value && asset) {
    const backbone = getSumoDisplayNetwork(asset).backbone
    if (backbone.length > 1) {
      return backbone
    }
  }

  if (asset?.focusPoints?.length && asset.focusPoints.length > 1) {
    const focusPoints = [...asset.focusPoints]
    const xSpan = Math.max(...focusPoints.map((point) => point.x)) - Math.min(...focusPoints.map((point) => point.x))
    const ySpan = Math.max(...focusPoints.map((point) => point.y)) - Math.min(...focusPoints.map((point) => point.y))
    const ordered = focusPoints.sort((left, right) => (xSpan >= ySpan ? left.x - right.x : left.y - right.y))
    return ordered.map((point) => [point.x, point.y] as StagePointTuple)
  }

  const roadnetPath = getRoadnetPrimaryPath(asset)
  return roadnetPath.length > 1 ? roadnetPath : getFallbackPath()
}

function drawFallbackStageMap(ctx: CanvasRenderingContext2D, time: number) {
  const viewport = getViewport()
  drawStageBackground(ctx, viewport.width, viewport.height, time)

  regionRoads.forEach((road, index) => {
    const points = road.map(([x, y]) => [x, y] as StagePointTuple)
    traceLine(ctx, points)
    ctx.strokeStyle = 'rgba(8,24,42,.98)'
    ctx.lineWidth = 12
    ctx.lineCap = 'round'
    ctx.lineJoin = 'round'
    ctx.stroke()

    traceLine(ctx, points)
    ctx.strokeStyle = index % 2 === 0 ? 'rgba(44,68,255,.96)' : 'rgba(32,92,255,.82)'
    ctx.lineWidth = 3
    ctx.stroke()
  })

  regionFocus.forEach((point, index) => {
    const pulse = 0.72 + Math.sin(time * 2 + index) * 0.12
    drawMarkerPin(ctx, point.x, point.y, index % 2 ? 'neutral' : 'cyan', index + 1, pulse)
  })
}

function drawSumoRoadnetStageMap(ctx: CanvasRenderingContext2D, asset: RoadnetSceneAsset, time: number) {
  drawStageBackground(ctx, asset.viewport.width, asset.viewport.height, time, 'sumo')
  const network = getSumoDisplayNetwork(asset)
  network.segments.forEach((segment) => drawSchematicRoad(ctx, segment.points, segment.kind))
  network.ticks.forEach((tick) => drawSchematicTick(ctx, tick))
}

function drawRoadnetStageMap(ctx: CanvasRenderingContext2D, asset: RoadnetSceneAsset, time: number) {
  if (isSumoScene.value) {
    drawSumoRoadnetStageMap(ctx, asset, time)
    return
  }

  drawStageBackground(ctx, asset.viewport.width, asset.viewport.height, time)
  asset.laneAreas.forEach((area, index) => {
    fillArea(ctx, area.rings, {
      fillStyle: index % 2 === 0 ? 'rgba(18,56,94,.56)' : 'rgba(12,40,70,.46)',
      strokeStyle: 'rgba(88,196,255,.3)',
      lineWidth: 1.6,
      globalAlpha: 0.48,
    })
  })

  drawRoadnetLineFeatures(ctx, asset.laneLines)

  if (props.mode !== 'scene') {
    ctx.save()
    ctx.setLineDash([10, 10])
    asset.triggerAreas.forEach((area, index) => {
      traceRings(ctx, area.rings)
      ctx.strokeStyle = index === store.regionPulse ? 'rgba(39,213,255,.18)' : 'rgba(255,182,82,.12)'
      ctx.lineWidth = 1
      ctx.stroke()
    })
    ctx.restore()
  }
}

function drawBaseStageMap(ctx: CanvasRenderingContext2D, time: number) {
  const asset = store.activeRoadnet
  if (asset) {
    drawRoadnetStageMap(ctx, asset, time)
    return
  }
  drawFallbackStageMap(ctx, time)
}

function getSceneFocusPoints() {
  const asset = store.activeRoadnet
  if (asset?.focusPoints?.length) {
    return asset.focusPoints
  }

  return regionFocus.map((point, index) => ({
    id: `fallback-scene-${index + 1}`,
    name: point.name,
    pin: index + 1,
    x: point.x,
    y: point.y,
  }))
}

function drawSceneOverlay(ctx: CanvasRenderingContext2D, time: number) {
  const focusPoints = getSceneFocusPoints()
  if (!focusPoints.length) return

  const focus = focusPoints[store.regionPulse % focusPoints.length]
  const beat = 0.82 + Math.sin(time * 2.4) * 0.16

  focusPoints.forEach((point, index) => {
    const pulse = 0.76 + Math.sin(time * 1.8 + index) * 0.1
    drawMarkerPin(ctx, point.x, point.y, index === store.regionPulse % focusPoints.length ? 'amber' : 'neutral', point.pin, pulse)
  })

  ctx.strokeStyle = 'rgba(39,213,255,.84)'
  ctx.lineWidth = 2
  ctx.beginPath()
  ctx.arc(focus.x, focus.y, 18 + beat * 8, 0, Math.PI * 2)
  ctx.stroke()
  ctx.strokeStyle = 'rgba(39,213,255,.24)'
  ctx.beginPath()
  ctx.arc(focus.x, focus.y, 34 + beat * 16, 0, Math.PI * 2)
  ctx.stroke()
}

function drawSenseOverlay(ctx: CanvasRenderingContext2D, time: number) {
  drawPerceptionResultLayer(ctx, time)

  const hotspots = store.activeSenseHotspots.length ? store.activeSenseHotspots : senseHotspots

  hotspots.forEach((point, index) => {
    const pulse = 0.88 + Math.sin(time * 2 + index) * 0.1
    const active = store.activeSenseHotspotId === point.id
    drawMarkerPin(ctx, point.x, point.y, active ? 'amber' : index % 2 ? 'neutral' : 'cyan', point.pin, pulse)
    if (!active) return
    ctx.strokeStyle = 'rgba(39,213,255,.86)'
    ctx.lineWidth = 2
    ctx.beginPath()
    ctx.arc(point.x, point.y + 6, 18 + Math.sin(time * 3) * 3, 0, Math.PI * 2)
    ctx.stroke()
    ctx.strokeStyle = 'rgba(39,213,255,.26)'
    ctx.beginPath()
    ctx.arc(point.x, point.y + 6, 34 + Math.sin(time * 2.4) * 5, 0, Math.PI * 2)
    ctx.stroke()
  })
}

function getPerceptionObjects() {
  const layer = store.activePerceptionFrame?.layers.find((item) => item.type === 'objects')
  return layer?.type === 'objects' ? layer.items : []
}

function getPerceptionEvents() {
  const layer = store.activePerceptionFrame?.layers.find((item) => item.type === 'events')
  return layer?.type === 'events' ? layer.items : []
}

function getObjectStagePoint(object: PerceptionObjectItem, point: PerceptionPoint) {
  const viewport = getViewport()
  const bounds = object.worldBounds
  if (
    bounds &&
    Number.isFinite(bounds.min_x) &&
    Number.isFinite(bounds.max_x) &&
    Number.isFinite(bounds.min_y) &&
    Number.isFinite(bounds.max_y) &&
    bounds.max_x > bounds.min_x &&
    bounds.max_y > bounds.min_y
  ) {
    const pad = Math.max(viewport.padding, 42)
    const x = pad + ((point.x - bounds.min_x) / (bounds.max_x - bounds.min_x)) * (viewport.width - pad * 2)
    const y = viewport.height - pad - ((point.y - bounds.min_y) / (bounds.max_y - bounds.min_y)) * (viewport.height - pad * 2)
    return { x, y }
  }

  if (point.x >= 0 && point.x <= viewport.width && point.y >= 0 && point.y <= viewport.height) {
    return point
  }

  return null
}

function drawPerceptionObject(ctx: CanvasRenderingContext2D, object: PerceptionObjectItem, index: number, time: number) {
  const palette = object.type === 'pedestrian' ? '#f8aa25' : object.type === 'bus' ? '#6fe0ff' : '#27d5ff'
  const polygon = object.polygons?.[0] ?? []
  const stagePolygon = polygon
    .map((point) => getObjectStagePoint(object, point))
    .filter((point): point is PerceptionPoint => !!point)

  ctx.save()
  ctx.shadowColor = 'rgba(39,213,255,.22)'
  ctx.shadowBlur = 12
  if (stagePolygon.length >= 3) {
    ctx.beginPath()
    ctx.moveTo(stagePolygon[0].x, stagePolygon[0].y)
    stagePolygon.slice(1).forEach((point) => ctx.lineTo(point.x, point.y))
    ctx.closePath()
    ctx.fillStyle = object.type === 'pedestrian' ? 'rgba(248,170,37,.18)' : 'rgba(39,213,255,.14)'
    ctx.strokeStyle = palette
    ctx.lineWidth = 2.2
    ctx.fill()
    ctx.stroke()
  }

  const center = object.center ? getObjectStagePoint(object, object.center) : null
  if (center) {
    const pulse = 0.82 + Math.sin(time * 2.2 + index) * 0.12
    ctx.beginPath()
    ctx.fillStyle = palette
    ctx.arc(center.x, center.y, 4.5 + pulse * 1.6, 0, Math.PI * 2)
    ctx.fill()
    ctx.fillStyle = '#eaf8ff'
    ctx.font = '700 10px Bahnschrift, sans-serif'
    ctx.textAlign = 'center'
    ctx.textBaseline = 'bottom'
    ctx.fillText(object.label ?? object.id, center.x, center.y - 8)
  }
  ctx.restore()
}

function drawPerceptionEventRibbon(ctx: CanvasRenderingContext2D, time: number) {
  const events = getPerceptionEvents()
  if (!events.length) return

  const viewport = getViewport()
  const width = Math.min(360, viewport.width - 96)
  const x = 48
  const y = 46
  const pulse = 0.78 + Math.sin(time * 2.8) * 0.12

  ctx.save()
  ctx.fillStyle = 'rgba(4,16,28,.74)'
  ctx.strokeStyle = events.some((item) => item.level === 'high') ? 'rgba(248,170,37,.7)' : 'rgba(39,213,255,.42)'
  ctx.lineWidth = 1.4
  ctx.beginPath()
  ctx.roundRect(x, y, width, 42, 10)
  ctx.fill()
  ctx.stroke()
  ctx.fillStyle = events.some((item) => item.level === 'high') ? '#f8aa25' : '#6fe0ff'
  ctx.globalAlpha = pulse
  ctx.beginPath()
  ctx.arc(x + 20, y + 21, 5.5, 0, Math.PI * 2)
  ctx.fill()
  ctx.globalAlpha = 1
  ctx.fillStyle = '#eaf8ff'
  ctx.font = '800 12px Bahnschrift, sans-serif'
  ctx.textAlign = 'left'
  ctx.textBaseline = 'middle'
  ctx.fillText(events[0]?.label ?? '感知事件', x + 34, y + 21)
  ctx.restore()
}

function drawPerceptionResultLayer(ctx: CanvasRenderingContext2D, time: number) {
  const frame = store.activePerceptionFrame
  if (!frame) return

  const hasMediaResult = !!frame.media.cameraUrl && !!frame.media.bevUrl
  if (!hasMediaResult) {
    getPerceptionObjects().forEach((object, index) => {
      drawPerceptionObject(ctx, object, index, time)
    })
  }
  drawPerceptionEventRibbon(ctx, time)
}

function drawControlOverlay(ctx: CanvasRenderingContext2D, time: number) {
  const corridor = getPrimaryPath()
  if (corridor.length < 2) return

  const junctions = [0.22, 0.5, 0.78].map((ratio) => pointOnRoad(corridor, ratio))
  const pulse = pointOnRoad(corridor, (time * 0.08) % 1)

  const strokeRoad = () => {
    traceLine(ctx, corridor)
  }

  ctx.save()
  ctx.shadowColor = 'rgba(40,192,255,.24)'
  ctx.shadowBlur = 18
  ctx.strokeStyle = 'rgba(28,116,188,.2)'
  ctx.lineWidth = 14
  ctx.lineCap = 'round'
  ctx.lineJoin = 'round'
  strokeRoad()
  ctx.stroke()
  ctx.shadowBlur = 0
  ctx.strokeStyle = 'rgba(92,214,255,.78)'
  ctx.lineWidth = 4
  strokeRoad()
  ctx.stroke()
  ctx.strokeStyle = 'rgba(232,248,255,.78)'
  ctx.lineWidth = 1.6
  ctx.setLineDash([12, 12])
  ctx.lineDashOffset = -(time * 28)
  strokeRoad()
  ctx.stroke()
  ctx.setLineDash([])
  ctx.restore()

  junctions.forEach((point, index) => {
    const beat = 0.84 + Math.sin(time * 2.1 + index) * 0.12
    ctx.beginPath()
    ctx.fillStyle = '#f6ad2f'
    ctx.arc(point.x, point.y, 7.5, 0, Math.PI * 2)
    ctx.fill()
    ctx.strokeStyle = 'rgba(255,255,255,.84)'
    ctx.lineWidth = 2
    ctx.stroke()
    ctx.beginPath()
    ctx.strokeStyle = 'rgba(68,214,255,.32)'
    ctx.lineWidth = 2
    ctx.arc(point.x, point.y, 16 + beat * 6, 0, Math.PI * 2)
    ctx.stroke()
  })

  ctx.beginPath()
  ctx.fillStyle = '#28c8ff'
  ctx.arc(pulse.x, pulse.y, 6.5, 0, Math.PI * 2)
  ctx.fill()
  ctx.strokeStyle = 'rgba(240,255,244,.92)'
  ctx.lineWidth = 2
  ctx.stroke()
}

function draw() {
  const canvas = canvasRef.value
  if (!canvas) return

  const rect = canvas.getBoundingClientRect()
  if (!rect.width || !rect.height) return

  const dpr = window.devicePixelRatio || 1
  const width = Math.round(rect.width * dpr)
  const height = Math.round(rect.height * dpr)

  if (canvas.width !== width || canvas.height !== height) {
    canvas.width = width
    canvas.height = height
  }

  const ctx = canvas.getContext('2d')
  if (!ctx) return

  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  ctx.clearRect(0, 0, rect.width, rect.height)

  const transform = getStageTransform(rect)
  const time = performance.now() / 1000

  ctx.save()
  ctx.translate(transform.offsetX, transform.offsetY)
  ctx.scale(transform.scale, transform.scale)
  drawBaseStageMap(ctx, time)

  if (props.mode === 'scene') {
    drawSceneOverlay(ctx, time)
  } else if (props.mode === 'sense') {
    drawSenseOverlay(ctx, time)
  } else {
    drawControlOverlay(ctx, time)
  }
  ctx.restore()
}

function animate() {
  draw()
  frameId = window.requestAnimationFrame(animate)
}

function getStageTransform(rect: { width: number; height: number }) {
  const viewport = getViewport()
  const baseScale = Math.min(rect.width / viewport.width, rect.height / viewport.height)
  const scale = baseScale * renderedZoom.value
  const baseOffsetX = (rect.width - viewport.width * scale) / 2
  const baseOffsetY = (rect.height - viewport.height * scale) / 2
  const clampedPan = clampPan(rect.width, rect.height, viewport.width * scale, viewport.height * scale)

  return {
    baseScale,
    scale,
    offsetX: baseOffsetX + clampedPan.x,
    offsetY: baseOffsetY + clampedPan.y,
  }
}

function clampPan(containerWidth: number, containerHeight: number, contentWidth: number, contentHeight: number) {
  const limitX = Math.max(0, (contentWidth - containerWidth) / 2)
  const limitY = Math.max(0, (contentHeight - containerHeight) / 2)

  const nextX = limitX > 0 ? clamp(panX.value, -limitX, limitX) : 0
  const nextY = limitY > 0 ? clamp(panY.value, -limitY, limitY) : 0

  if (nextX !== panX.value) {
    panX.value = nextX
  }

  if (nextY !== panY.value) {
    panY.value = nextY
  }

  return { x: nextX, y: nextY }
}

function getCanvasMapHit(event: MouseEvent | PointerEvent) {
  const canvas = canvasRef.value
  if (!canvas) return null

  const rect = canvas.getBoundingClientRect()
  if (!rect.width || !rect.height) return null

  const transform = getStageTransform(rect)

  return {
    point: {
      x: (event.clientX - rect.left - transform.offsetX) / transform.scale,
      y: (event.clientY - rect.top - transform.offsetY) / transform.scale,
    },
    transform,
  }
}

function handleClick(event: MouseEvent) {
  if (isDragging.value) return
  const hitInfo = getCanvasMapHit(event)

  if (props.mode === 'sense') {
    const threshold = hitInfo ? 34 / hitInfo.transform.scale : 0
    const hit = findNearestPoint<SenseHotspot>(store.activeSenseHotspots, hitInfo?.point ?? null, threshold)
    store.setActiveSenseHotspot(hit ? hit.id : null)
  }
}

function setZoom(nextZoom: number, anchor?: { clientX: number; clientY: number }) {
  const canvas = canvasRef.value
  if (!canvas) {
    zoom.value = clamp(nextZoom, minZoom.value, maxZoom.value)
    return
  }

  const rect = canvas.getBoundingClientRect()
  const viewport = getViewport()
  const baseScale = Math.min(rect.width / viewport.width, rect.height / viewport.height)
  const fromZoom = zoom.value
  const toZoom = clamp(nextZoom, minZoom.value, maxZoom.value)
  if (Math.abs(toZoom - fromZoom) < 1e-6) return

  if (!anchor) {
    zoom.value = toZoom
    if (toZoom === defaultZoom.value) {
      panX.value = 0
      panY.value = 0
    }
    return
  }

  const fromScale = baseScale * fromZoom * stageContentScale.value
  const toScale = baseScale * toZoom * stageContentScale.value
  const fromOffsetX = (rect.width - viewport.width * fromScale) / 2 + panX.value
  const fromOffsetY = (rect.height - viewport.height * fromScale) / 2 + panY.value
  const mapX = (anchor.clientX - rect.left - fromOffsetX) / fromScale
  const mapY = (anchor.clientY - rect.top - fromOffsetY) / fromScale

  zoom.value = toZoom

  const toOffsetX = (rect.width - viewport.width * toScale) / 2
  const toOffsetY = (rect.height - viewport.height * toScale) / 2
  panX.value = anchor.clientX - rect.left - toOffsetX - mapX * toScale
  panY.value = anchor.clientY - rect.top - toOffsetY - mapY * toScale
}

function zoomIn() {
  setZoom(zoom.value + zoomStep.value)
}

function zoomOut() {
  setZoom(zoom.value - zoomStep.value)
}

function resetView() {
  zoom.value = defaultZoom.value
  panX.value = 0
  panY.value = 0
}

function handleWheel(event: WheelEvent) {
  event.preventDefault()
  const direction = event.deltaY > 0 ? -1 : 1
  setZoom(zoom.value + direction * zoomStep.value, event)
}

function handlePointerDown(event: PointerEvent) {
  if (!canPan.value) return
  const canvas = canvasRef.value
  if (!canvas) return

  dragPointerId = event.pointerId
  dragStartClientX = event.clientX
  dragStartClientY = event.clientY
  dragStartPanX = panX.value
  dragStartPanY = panY.value
  isDragging.value = false
  canvas.setPointerCapture(event.pointerId)
}

function handlePointerMove(event: PointerEvent) {
  if (dragPointerId !== event.pointerId) return
  const nextPanX = dragStartPanX + (event.clientX - dragStartClientX)
  const nextPanY = dragStartPanY + (event.clientY - dragStartClientY)
  if (Math.abs(event.clientX - dragStartClientX) > 4 || Math.abs(event.clientY - dragStartClientY) > 4) {
    isDragging.value = true
  }
  panX.value = nextPanX
  panY.value = nextPanY
}

function finishPointerDrag(event: PointerEvent) {
  const canvas = canvasRef.value
  if (dragPointerId !== event.pointerId) return
  if (canvas?.hasPointerCapture(event.pointerId)) {
    canvas.releasePointerCapture(event.pointerId)
  }
  dragPointerId = null
  window.setTimeout(() => {
    isDragging.value = false
  }, 0)
}

watch(
  () => store.activeScene?.roadnetId,
  () => {
    resetView()
  },
  { immediate: true },
)

onMounted(() => {
  animate()
})

onBeforeUnmount(() => {
  window.cancelAnimationFrame(frameId)
})
</script>

<template>
  <div class="stage-canvas-shell">
    <div class="stage-zoom-toolbar">
      <button class="stage-zoom-btn" type="button" aria-label="放大" @click="zoomIn">+</button>
      <span class="stage-zoom-value">{{ zoomLabel }}</span>
      <button class="stage-zoom-btn" type="button" aria-label="缩小" @click="zoomOut">-</button>
      <button class="stage-zoom-reset" type="button" @click="resetView">复位</button>
    </div>
    <canvas
      ref="canvasRef"
      class="stage-canvas"
      :class="{ clickable: mode === 'sense', dragging: isDragging, pannable: canPan }"
      @click="handleClick"
      @wheel="handleWheel"
      @pointerdown="handlePointerDown"
      @pointermove="handlePointerMove"
      @pointerup="finishPointerDrag"
      @pointercancel="finishPointerDrag"
      @pointerleave="finishPointerDrag"
    ></canvas>
  </div>
</template>
