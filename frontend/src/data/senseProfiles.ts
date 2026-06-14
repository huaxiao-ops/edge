import type { SceneRecord, SenseHotspot } from './monitorData'
import { busDemoSenseProfile } from './generatedBusDemoSense'

export interface SenseScenarioSummaryCard {
  label: string
  value: string
}

export interface SenseScenarioProfile {
  id: string
  roadnetFileName: string
  roadnetFormat: string
  title: string
  subtitle: string
  summaryCards: SenseScenarioSummaryCard[]
  overview: {
    signalCount: number
    hotspotCount: number
    busLineCount: number
    busStopCount: number
    routeCount: number
    entryFlowTotalVph: number
    busDeparturesPerHour: number
  }
  hotspots: SenseHotspot[]
}

const senseProfiles: SenseScenarioProfile[] = [busDemoSenseProfile]

export function resolveSenseScenarioProfile(scene: SceneRecord | null | undefined) {
  if (!scene?.roadnetFileName) return null

  return (
    senseProfiles.find(
      (profile) =>
        profile.roadnetFileName === scene.roadnetFileName && profile.roadnetFormat === scene.roadnetFormat,
    ) ?? null
  )
}

export function formatLineLabel(line: string) {
  const match = /^([a-z0-9]+)_(0|1)$/i.exec(line)
  if (!match) return line

  const direction = match[2] === '0' ? '上行' : '下行'
  return `${match[1].toUpperCase()} ${direction}`
}

export function formatLineList(lines: string[] | undefined, limit = 4) {
  if (!lines?.length) return '未匹配'

  const labels = lines.map((line) => formatLineLabel(line))
  if (labels.length <= limit) return labels.join(' / ')
  return `${labels.slice(0, limit).join(' / ')} 等 ${labels.length} 条`
}

export function formatTurnRatio(
  turnRatios: SenseHotspot['turnRatios'] | undefined,
  fallback = '待补充',
) {
  if (!turnRatios) return fallback
  return `左 ${turnRatios.left}% / 直 ${turnRatios.through}% / 右 ${turnRatios.right}%`
}

export function formatDemand(value: number | undefined, fallback = '待补充') {
  if (typeof value !== 'number') return fallback
  return `${value} veh/h`
}
