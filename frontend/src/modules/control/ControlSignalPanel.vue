<script setup lang="ts">
import { computed, ref } from 'vue'
import type {
  ControlEffectCandidate,
  ControlPipelineRow,
  ControlTaskFeature,
  ControlVisualCue,
  LiveSignalEvent,
  LiveSignalFrame,
  SectionControlSummary,
  StationControlCommandRow,
  StationControlEffectRow,
  StationControlSummary,
} from '../../lib/controlApi'

const props = defineProps<{
  feature: ControlTaskFeature
  currentFrame: LiveSignalFrame
  lampLabel: string
  phaseLabel: string
  signalHeads: Array<{ label: string; state: 'r' | 'g' | 'y' }>
  frames: LiveSignalFrame[]
  frameIndex: number
  summaryRows: Array<{ label: string; value: string; note: string }>
  candidates: ControlEffectCandidate[]
  events: LiveSignalEvent[]
  commandRows: StationControlCommandRow[]
  effectRows: StationControlEffectRow[]
  stationControl?: StationControlSummary | null
  sectionControl?: SectionControlSummary | null
  activeCue?: ControlVisualCue | null
  taskId?: number | null
  baselineBusy?: boolean
}>()

defineEmits<{
  setFrame: [index: number]
  calibrateBaseline: [cycleCount: 1 | 3]
}>()

const stationResultScope = ref<'current' | 'all'>('current')
const activePipelineStage = ref<'candidates' | 'decisions' | 'commands' | 'executions' | 'feedback' | 'signalSupply'>('candidates')
const selectedPipelineKey = ref('')
const pipelineStages = [
  { key: 'candidates', label: '候选' },
  { key: 'decisions', label: '决策' },
  { key: 'commands', label: '命令' },
  { key: 'executions', label: '执行' },
  { key: 'feedback', label: '反馈' },
  { key: 'signalSupply', label: '信号供给' },
] as const
const stationPipeline = computed(() => props.stationControl?.controlPipeline ?? null)
const hasStationPipeline = computed(() =>
  pipelineStages.some((stage) => (stationPipeline.value?.[stage.key]?.length ?? 0) > 0),
)
const activePipelineRows = computed(() => {
  const rows = stationPipeline.value?.[activePipelineStage.value] ?? []
  if (!selectedPipelineKey.value) return rows
  return rows.filter((row) =>
    [row.sourceDecisionId, row.commandId, row.pairId, row.busId, row.entityId].some(
      (value) => value && String(value).includes(selectedPipelineKey.value),
    ),
  )
})

function pipelineTraceKey(row: { sourceDecisionId?: string; commandId?: string; pairId?: string; busId?: string }) {
  return row.sourceDecisionId || row.commandId || row.pairId || row.busId || ''
}

function selectPipelineRow(row: { sourceDecisionId?: string; commandId?: string; pairId?: string; busId?: string }) {
  selectedPipelineKey.value = pipelineTraceKey(row)
}

function pipelineObjectLabel(row: { busId?: string; pairId?: string; entityId?: string }) {
  return row.busId || row.pairId || row.entityId || '-'
}

function pipelineValueLabel(row: ControlPipelineRow) {
  const requested = Number(row.requested_extension_s ?? row.requestedExtensionS)
  const executed = Number(row.executed_extension_s ?? row.executedExtensionS)
  const speed = Number(row.actual_speed_mps ?? row.target_speed_mps)
  const duration = Number(row.actual_duration_s ?? row.duration_s)
  if (Number.isFinite(executed) && executed > 0) return `实际绿延 ${executed.toFixed(1)}s`
  if (Number.isFinite(requested) && requested > 0) return `请求绿延 ${requested.toFixed(1)}s`
  if (Number.isFinite(speed) && speed > 0) return `速度 ${(speed * 3.6).toFixed(1)}km/h`
  if (Number.isFinite(duration) && duration > 0) return `时长 ${duration.toFixed(1)}s`
  return String(row.reasonLabel || row.reason || row.reject_reason || row.stageLabel || '-')
}
const classificationGroups = computed(() => {
  if (stationResultScope.value === 'all' && props.stationControl?.allClassificationGroups?.length) {
    return props.stationControl.allClassificationGroups
  }
  return props.stationControl?.classificationGroups ?? []
})
const hasClassificationGroups = computed(() => classificationGroups.value.some((group) => group.count > 0))
const allCommandRows = computed(() => props.stationControl?.allCommands ?? [])
const allEffectRows = computed(() => props.stationControl?.allEffects ?? [])
const stationCommandRows = computed(() => {
  if (stationResultScope.value === 'all' && allCommandRows.value.length) return allCommandRows.value
  return props.stationControl?.commands ?? props.commandRows
})
const stationEffectRows = computed(() => {
  if (stationResultScope.value === 'all' && allEffectRows.value.length) return allEffectRows.value
  return props.stationControl?.effects ?? props.effectRows
})
const stationEffectsUseHeadway = computed(() =>
  stationEffectRows.value.some(
    (row) => typeof row.expectedHeadwayS === 'number' || typeof row.actualHeadwayS === 'number',
  ),
)

function stationEffectStatus(row: StationControlEffectRow) {
  const hasFinalResult =
    typeof row.actualHeadwayS === 'number' ||
    typeof row.actualDownstreamArrivalSimTimeS === 'number' ||
    Boolean(row.actualDownstreamArrivalTime)
  const result = String(row.result || '').trim()
  if (result && result !== '待复核') return result
  if (!hasFinalResult) return '评估中'
  return row.effective ? '有效' : '未恢复'
}

function stationEffectTone(row: StationControlEffectRow) {
  const status = stationEffectStatus(row)
  if (status === '有效') return 'good'
  if (status === '评估中') return 'normal'
  return 'warn'
}

function headwayText(value: number | null | undefined, pendingText: string) {
  return typeof value === 'number' && Number.isFinite(value) ? `${value.toFixed(1)}s` : pendingText
}
const currentClassificationCount = computed(
  () => props.stationControl?.currentClassificationCount ?? props.stationControl?.classifications?.length ?? 0,
)
const totalClassificationCount = computed(
  () => props.stationControl?.totalClassificationCount ?? props.stationControl?.allClassifications?.length ?? currentClassificationCount.value,
)
const currentCommandCount = computed(() => props.stationControl?.currentCommandCount ?? props.commandRows.length)
const totalCommandCount = computed(
  () => props.stationControl?.totalCommandCount ?? (allCommandRows.value.length || currentCommandCount.value),
)
const currentEffectCount = computed(() => props.stationControl?.currentEffectCount ?? props.effectRows.length)
const totalEffectCount = computed(
  () => props.stationControl?.totalEffectCount ?? (allEffectRows.value.length || currentEffectCount.value),
)
const stationResultStats = computed(() => [
  {
    key: 'classification',
    label: '公交分类',
    value: stationResultScope.value === 'all' ? totalClassificationCount.value : currentClassificationCount.value,
    total: totalClassificationCount.value,
  },
  {
    key: 'command',
    label: '控制指令',
    value: stationResultScope.value === 'all' ? totalCommandCount.value : currentCommandCount.value,
    total: totalCommandCount.value,
  },
  {
    key: 'effect',
    label: '效果评估',
    value: stationResultScope.value === 'all' ? totalEffectCount.value : currentEffectCount.value,
    total: totalEffectCount.value,
  },
])
const sectionResultScope = ref<'current' | 'all'>('current')
const sectionCommandRows = computed(() => {
  if (sectionResultScope.value === 'all' && props.sectionControl?.allCommands?.length) return props.sectionControl.allCommands
  return props.sectionControl?.commands ?? props.commandRows
})
const sectionEffectRows = computed(() => {
  if (sectionResultScope.value === 'all' && props.sectionControl?.allEffects?.length) return props.sectionControl.allEffects
  return props.sectionControl?.effects ?? props.effectRows
})
const sectionMetrics = computed(() => props.sectionControl?.metrics ?? null)
const sectionSegmentLabel = computed(() => sectionMetrics.value?.segmentLabel || 'J11-J12')
const sectionVehicleSpeedRows = computed(() => props.sectionControl?.currentVehicleSpeeds ?? [])
const sectionLaneSpeedRows = computed(() => props.sectionControl?.currentLaneSpeeds ?? [])
const sectionFrameTimeLabel = computed(() => {
  const value = props.sectionControl?.currentSimTimeS ?? props.sectionControl?.simTimeS
  if (typeof value !== 'number' || !Number.isFinite(value)) return '当前帧'
  return `仿真 ${value.toFixed(1)}s`
})
const sectionStats = computed(() => [
  { key: 'speed', label: '当前区段均速', value: sectionMetrics.value ? `${(sectionMetrics.value.currentAverageSpeedKph ?? 0).toFixed(2)} km/h` : '-' },
  { key: 'vehicles', label: '当前车辆', value: sectionMetrics.value ? `${sectionMetrics.value.currentVehicleCount ?? 0} 辆` : '-' },
  { key: 'queued', label: '排队车辆', value: sectionMetrics.value ? `${sectionMetrics.value.currentQueueVehicleCount ?? 0} 辆` : '-' },
  { key: 'stopped', label: '停车车辆', value: sectionMetrics.value ? `${sectionMetrics.value.currentStoppedVehicleCount ?? 0} 辆` : '-' },
])
const sectionBaselineStats = computed(() => {
  const metrics = sectionMetrics.value
  const lastCycle = metrics?.lastCompletedCycle
  const baseline = Number(metrics?.baselineAvgKph)
  const control = Number(lastCycle?.controlAverageSpeedKph)
  const improvement = Number(lastCycle?.improvementPct)
  const hasBaseline = Number.isFinite(baseline) && baseline > 0
  const hasCompleted = lastCycle?.status === 'completed' && Number.isFinite(control) && control > 0
  const hasImprovement = hasCompleted && Number.isFinite(improvement)
  return [
    {
      key: 'baseline',
      label: '实测基线均速',
      value: hasBaseline ? `${baseline.toFixed(2)} km/h` : '待校准',
      tone: 'baseline',
    },
    {
      key: 'priority',
      label: '最近完整控制轮',
      value: hasCompleted ? `${control.toFixed(2)} km/h` : '-',
      tone: 'priority',
    },
    {
      key: 'improvement',
      label: '完整轮较基线',
      value: hasImprovement ? `${improvement >= 0 ? '+' : ''}${improvement.toFixed(2)}%` : '-',
      tone: !hasImprovement ? 'neutral' : improvement >= 0 ? 'positive' : 'negative',
    },
    {
      key: 'samples',
      label: metrics?.cycleResultStatus === 'calibrating' ? '校准轮进度' : '当前控制轮进度',
      value: metrics ? `${metrics.completedBusCount ?? 0} / ${metrics.expectedBusCount ?? 0} 辆` : '-',
      tone: 'samples',
    },
  ]
})
const sectionBaselineStatus = computed(() => {
  const metrics = sectionMetrics.value
  const status = metrics?.baselineStatus || 'missing'
  if (status === 'completed' && metrics?.baselineCalibrationStatus === 'invalid') {
    return '最近校准无效 · 已保留上次基线'
  }
  const labels: Record<string, string> = {
    missing: '尚无实测基线',
    stale: '基线已过期',
    pending: `已安排下一轮校准 · ${Math.max(1, Number(metrics?.baselineRequestedCycles || 1))}轮`,
    calibrating: `基线校准中 ${metrics?.baselineCompletedCycles ?? 0}/${metrics?.baselineRequestedCycles || 1} 轮`,
    invalid: '最近校准轮不完整',
    completed: `已用 ${metrics?.baselineCycleCount || 1} 个完整无控制轮校准`,
  }
  return labels[status] || status
})
const sectionBaselineTime = computed(() => {
  const value = Number(sectionMetrics.value?.baselineCalibratedAt)
  if (!Number.isFinite(value) || value <= 0) return ''
  return new Date(value).toLocaleString('zh-CN', { hour12: false })
})
const sectionCompletedCycleRows = computed(
  () => props.sectionControl?.completedCycleVehicles ?? sectionMetrics.value?.lastCompletedCycle?.vehicleResults ?? [],
)
const sectionTotalCommandCount = computed(() => props.sectionControl?.totalCommandCount ?? sectionCommandRows.value.length)
const sectionTotalEffectCount = computed(() => props.sectionControl?.totalEffectCount ?? sectionEffectRows.value.length)
const collapsedSections = ref<Record<string, boolean>>(loadCollapsedSections())

function collapseKey(section: string) {
  return `${props.taskId ?? 0}:${section}`
}

function isSectionCollapsed(section: string) {
  return Boolean(collapsedSections.value[collapseKey(section)])
}

function toggleSection(section: string) {
  const key = collapseKey(section)
  collapsedSections.value = { ...collapsedSections.value, [key]: !collapsedSections.value[key] }
  try {
    window.sessionStorage.setItem('clawtlc-control-collapsed-sections', JSON.stringify(collapsedSections.value))
  } catch {
    // Session persistence is optional; the panel remains functional without storage access.
  }
}

function loadCollapsedSections() {
  try {
    const value = JSON.parse(window.sessionStorage.getItem('clawtlc-control-collapsed-sections') || '{}')
    return value && typeof value === 'object' ? value as Record<string, boolean> : {}
  } catch {
    return {}
  }
}

function isActiveCommand(row: StationControlCommandRow) {
  return Boolean(
    props.activeCue
    && (
      row.commandId === props.activeCue.commandId
      || props.activeCue.relatedCommandIds?.includes(row.commandId)
    ),
  )
}

function isActiveBus(value?: string) {
  return Boolean(props.activeCue?.busId && value === props.activeCue.busId)
}

</script>

<template>
  <div v-if="feature.resultPanel === 'phase'" class="section-card control-signal-card">
    <div class="section-head">
      <h3>相位回放</h3>
      <span class="phase-label">{{ phaseLabel }}</span>
    </div>
    <div class="live-signal-status">
      <div>
        <strong>{{ currentFrame.time }}</strong>
        <span>{{ currentFrame.note }}</span>
      </div>
      <div class="live-lamp-badge" :class="currentFrame.lamp">{{ lampLabel }}</div>
    </div>
    <div class="signal-panel">
      <div v-for="signal in signalHeads" :key="signal.label" class="signal-head">
        <div class="label">{{ signal.label }}</div>
        <div class="signal-lights">
          <div class="light" :class="signal.state === 'r' ? 'r-on' : 'off'"></div>
          <div class="light" :class="signal.state === 'y' ? 'y-on' : 'off'"></div>
          <div class="light" :class="signal.state === 'g' ? 'g-on' : 'off'"></div>
        </div>
      </div>
    </div>
    <div class="live-frame-strip">
      <button
        v-for="(frame, index) in frames"
        :key="frame.seq"
        class="live-frame-dot"
        :class="[frame.lamp, { active: index === frameIndex }]"
        :title="`${frame.time} ${frame.note}`"
        type="button"
        @click="$emit('setFrame', index)"
      >
        <span>{{ frame.phase ?? '-' }}</span>
      </button>
    </div>
  </div>

  <div v-if="feature.resultPanel === 'verify'" class="section-card control-validation-card">
    <div class="section-title">绿延验证</div>
    <div class="control-validation-grid">
      <article v-for="row in summaryRows" :key="row.label" class="control-validation-item">
        <span>{{ row.label }}</span>
        <strong>{{ row.value }}</strong>
        <small>{{ row.note }}</small>
      </article>
    </div>
  </div>

  <div v-if="feature.resultPanel === 'candidate'" class="section-card">
    <div class="section-title">候选片段</div>
    <div class="table-wrap control-candidate-table">
      <table class="data-table">
        <thead>
          <tr>
            <th>ID</th>
            <th>相位</th>
            <th>触发</th>
            <th>请求</th>
            <th>反馈</th>
            <th>结果</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="candidate in candidates" :key="candidate.id">
            <td><span class="control-candidate-id">{{ candidate.id }}</span></td>
            <td>{{ candidate.phase }}</td>
            <td>{{ candidate.trigger }}</td>
            <td>{{ candidate.request }}</td>
            <td>{{ candidate.feedback }}</td>
            <td>
              <span class="control-candidate-tone" :class="candidate.tone">
                {{ candidate.toneLabel }}
              </span>
              <small>{{ candidate.result }}</small>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>

  <div v-if="feature.resultPanel === 'command-table'" class="section-card station-control-combined-card">
    <div class="section-title">
      <span>进出站保障控制结果</span>
      <div class="control-result-tabs" aria-label="控制结果范围">
        <button
          type="button"
          :class="{ active: stationResultScope === 'current' }"
          @click="stationResultScope = 'current'"
        >
          当前
        </button>
        <button
          type="button"
          :class="{ active: stationResultScope === 'all' }"
          @click="stationResultScope = 'all'"
        >
          全部
        </button>
      </div>
    </div>
    <div
      v-if="activeCue"
      :key="activeCue.commandId"
      class="control-sync-cue"
      :class="activeCue.kind"
    >
      <span>地图联动 · 仿真 {{ activeCue.triggerSimTimeS.toFixed(1) }}s</span>
      <strong>{{ activeCue.label }}</strong>
      <small>{{ activeCue.detail }}</small>
    </div>
    <div class="station-control-stack">
      <section
        class="station-control-block station-control-classification-block"
        :class="{ collapsed: isSectionCollapsed('station-strategy') }"
      >
        <div class="station-control-block-head">
          <strong>公交分类与策略判断 <em>策略说明，非已下发指令</em></strong>
          <span>{{ stationResultScope === 'all' ? totalClassificationCount : currentClassificationCount }} / {{ totalClassificationCount }} 辆/对</span>
          <button
            class="station-control-collapse-btn"
            type="button"
            :title="isSectionCollapsed('station-strategy') ? '展开策略判断' : '收起策略判断'"
            :aria-expanded="!isSectionCollapsed('station-strategy')"
            @click="toggleSection('station-strategy')"
          >{{ isSectionCollapsed('station-strategy') ? '▸' : '▾' }}</button>
        </div>
        <div class="bus-priority-kpis flow">
          <article v-for="stat in stationResultStats" :key="stat.key" :class="{ good: stat.value > 0 }">
            <span>{{ stat.label }}</span>
            <strong>{{ stat.value }} / {{ stat.total }}</strong>
          </article>
        </div>
        <div v-if="hasClassificationGroups" class="station-control-class-grid">
          <article
            v-for="group in classificationGroups"
            :key="group.key"
            class="station-control-class-card"
            :class="group.tone"
          >
            <div class="station-control-class-head">
              <strong>{{ group.label }}</strong>
              <span>{{ group.count }} 辆</span>
            </div>
            <div class="station-control-class-policy">{{ group.policy }}</div>
            <div v-if="group.rows.length" class="station-control-class-list">
              <div
                v-for="row in group.rows"
                :key="row.caseId"
                class="station-control-class-row"
                :class="{ 'control-object-flash': isActiveBus(row.busId) }"
              >
                <div>
                  <strong>{{ row.busId }}</strong>
                  <span>{{ row.pairId || row.frontBusId || '-' }} · {{ row.headwayText }}</span>
                </div>
                <div>
                  <span class="control-candidate-tone" :class="row.tone">策略判断 · {{ row.actionLabel }}</span>
                  <small>{{ row.policy || row.reason }}</small>
                </div>
              </div>
            </div>
            <div v-else class="empty-panel compact">当前时刻暂无该类公交。</div>
          </article>
        </div>
        <div v-else class="empty-panel compact">启动进出站保障任务后显示准点、早到、晚到分类。</div>
      </section>

      <section class="station-control-block" :class="{ collapsed: isSectionCollapsed('station-pipeline') }">
        <div class="station-control-block-head">
          <strong>控制决策链路 <em>候选不等于已下发</em></strong>
          <span>{{ stationPipeline?.controlRunId || '等待本轮运行' }}</span>
          <button
            class="station-control-collapse-btn"
            type="button"
            title="展开或收起控制决策链路"
            :aria-expanded="!isSectionCollapsed('station-pipeline')"
            @click="toggleSection('station-pipeline')"
          >{{ isSectionCollapsed('station-pipeline') ? '▸' : '▾' }}</button>
        </div>
        <template v-if="hasStationPipeline">
          <div class="control-pipeline-tabs" aria-label="控制算法六表">
            <button
              v-for="stage in pipelineStages"
              :key="stage.key"
              type="button"
              :class="{ active: activePipelineStage === stage.key }"
              @click="activePipelineStage = stage.key"
            >
              <span>{{ stage.label }}</span>
              <strong>{{ stationPipeline?.[stage.key]?.length ?? 0 }}</strong>
            </button>
            <button v-if="selectedPipelineKey" class="pipeline-clear" type="button" @click="selectedPipelineKey = ''">
              清除追踪
            </button>
          </div>
          <p v-if="stationPipeline?.truncated?.[activePipelineStage]" class="control-pipeline-limit-note">
            当前阶段仅显示最近 {{ stationPipeline.stageLimit ?? 120 }} 条，完整记录保留在审计数据库。
          </p>
          <div v-if="activePipelineRows.length" class="table-wrap station-control-table control-pipeline-table">
            <table class="data-table">
              <thead>
                <tr>
                  <th>仿真时刻</th>
                  <th>对象 / 公交对</th>
                  <th>算法动作</th>
                  <th>阶段状态</th>
                  <th>关键数值 / 原因</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="row in activePipelineRows"
                  :key="row.logId"
                  :class="{ selected: selectedPipelineKey && pipelineTraceKey(row) === selectedPipelineKey }"
                  @click="selectPipelineRow(row)"
                >
                  <td>仿真 {{ row.simTimeS.toFixed(1) }}s</td>
                  <td>
                    <span class="control-candidate-id">{{ pipelineObjectLabel(row) }}</span>
                    <small>{{ row.classificationLabel }}</small>
                  </td>
                  <td>
                    {{ row.actionLabel }}
                    <small>{{ row.actionType || '无原始动作代码' }}</small>
                  </td>
                  <td>
                    <span class="control-candidate-tone" :class="row.statusCode === 'rejected' ? 'warn' : 'normal'">
                      {{ row.stageLabel }}
                    </span>
                    <small>{{ row.statusLabel }}</small>
                  </td>
                  <td>
                    {{ pipelineValueLabel(row) }}
                    <small>{{ row.sourceDecisionId || row.commandId || row.pairId }}</small>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <div v-else class="empty-panel compact">当前追踪条件下，该阶段暂无记录。</div>
        </template>
        <div v-else class="empty-panel compact">控制任务运行后，按候选、决策、命令、执行、反馈和信号供给展示真实算法链路。</div>
      </section>

      <section class="station-control-block" :class="{ collapsed: isSectionCollapsed('station-commands') }">
        <div class="station-control-block-head">
          <strong>控制指令</strong>
          <span>{{ stationCommandRows.length }} / {{ totalCommandCount }} 条</span>
          <button
            class="station-control-collapse-btn"
            type="button"
            title="展开或收起控制指令"
            :aria-expanded="!isSectionCollapsed('station-commands')"
            @click="toggleSection('station-commands')"
          >{{ isSectionCollapsed('station-commands') ? '▸' : '▾' }}</button>
        </div>
        <div v-if="stationCommandRows.length" class="table-wrap station-control-table">
          <table class="data-table">
            <thead>
              <tr>
                <th>车辆ID</th>
                <th>分类</th>
                <th>触发站台</th>
                <th>指令</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="row in stationCommandRows"
                :key="row.commandId"
                :class="{ 'control-command-flash': isActiveCommand(row) }"
              >
                <td><span class="control-candidate-id">{{ row.busId }}</span></td>
                <td>
                  <span class="control-candidate-tone" :class="row.tone || 'normal'">{{ row.classificationLabel || '-' }}</span>
                  <small>{{ row.pairId || row.frontBusId }}</small>
                </td>
                <td>
                  {{ row.stationName }}
                  <small>{{ row.triggerTime }}</small>
                </td>
                <td>
                  {{ row.command }}
                  <div v-if="row.commandItems?.length" class="station-command-chips">
                    <span
                      v-for="item in row.commandItems"
                      :key="`${row.commandId}-${item.label}`"
                      class="control-candidate-tone"
                      :class="item.tone || 'normal'"
                    >
                      {{ item.label }} {{ item.value }}
                    </span>
                  </div>
                  <small>{{ row.instruction }}</small>
                  <small>{{ row.reason }}</small>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-else class="empty-panel compact">当前仿真时刻暂无已触发控制指令。</div>
      </section>

      <section class="station-control-block" :class="{ collapsed: isSectionCollapsed('station-effects') }">
        <div class="station-control-block-head">
          <strong>控制效果</strong>
          <span>{{ stationEffectRows.length }} / {{ totalEffectCount }} 条</span>
          <button
            class="station-control-collapse-btn"
            type="button"
            title="展开或收起控制效果"
            :aria-expanded="!isSectionCollapsed('station-effects')"
            @click="toggleSection('station-effects')"
          >{{ isSectionCollapsed('station-effects') ? '▸' : '▾' }}</button>
        </div>
        <div v-if="stationEffectRows.length" class="table-wrap station-control-table">
          <table class="data-table">
            <thead>
              <tr>
                <th>车辆ID</th>
                <th>{{ stationEffectsUseHeadway ? '预计控制后时距' : '预计到达下游站时间' }}</th>
                <th>{{ stationEffectsUseHeadway ? '实际控制后时距' : '实际到达时间' }}</th>
                <th>{{ stationEffectsUseHeadway ? '预测偏差' : '优化时间' }}</th>
                <th>评估状态</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in stationEffectRows" :key="`${row.commandId}-${row.busId}`">
                <td><span class="control-candidate-id">{{ row.busId }}</span></td>
                <td>
                  {{ stationEffectsUseHeadway ? headwayText(row.expectedHeadwayS, '算法未提供') : (row.expectedDownstreamArrivalTime ?? '-') }}
                  <small>{{ stationEffectsUseHeadway ? '算法预测值' : (row.downstreamStationName || 'J9下游虚拟站') }}</small>
                </td>
                <td>
                  {{ stationEffectsUseHeadway ? headwayText(row.actualHeadwayS, '评估中') : (row.actualDownstreamArrivalTime ?? '-') }}
                  <small>{{ stationEffectsUseHeadway ? '目标区间 150-210s' : '车辆到达后生成' }}</small>
                </td>
                <td>
                  {{ row.optimizationTime ?? '-' }}
                </td>
                <td>
                  <span class="control-candidate-tone" :class="stationEffectTone(row)">{{ stationEffectStatus(row) }}</span>
                  <small>{{ row.evidence }}</small>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-else class="empty-panel compact">当前仿真时刻暂无已完成效果评估。</div>
      </section>
    </div>
  </div>

  <div v-if="feature.resultPanel === 'section-command-table'" class="section-card station-control-combined-card">
    <div class="section-title">
      <span>区段保障控制结果</span>
      <div class="control-result-tabs" aria-label="区段保障结果范围">
        <button
          type="button"
          :class="{ active: sectionResultScope === 'current' }"
          @click="sectionResultScope = 'current'"
        >
          当前
        </button>
        <button
          type="button"
          :class="{ active: sectionResultScope === 'all' }"
          @click="sectionResultScope = 'all'"
        >
          全部
        </button>
      </div>
    </div>
    <div
      v-if="activeCue"
      :key="activeCue.commandId"
      class="control-sync-cue"
      :class="activeCue.kind"
    >
      <span>地图联动 · 仿真 {{ activeCue.triggerSimTimeS.toFixed(1) }}s</span>
      <strong>{{ activeCue.label }}</strong>
      <small>{{ activeCue.detail }}</small>
    </div>
    <div class="station-control-stack">
      <section class="station-control-block" :class="{ collapsed: isSectionCollapsed('section-overview') }">
        <div class="station-control-block-head">
          <strong>{{ sectionSegmentLabel }} 区段实时检测与优化</strong>
          <span>{{ sectionControl?.strategy || sectionMetrics?.selectedStrategy || '区段保障策略' }}</span>
          <button
            class="station-control-collapse-btn"
            type="button"
            title="展开或收起区段优化效果"
            :aria-expanded="!isSectionCollapsed('section-overview')"
            @click="toggleSection('section-overview')"
          >{{ isSectionCollapsed('section-overview') ? '▸' : '▾' }}</button>
        </div>
        <div class="bus-priority-kpis flow section-live-kpis">
          <article v-for="stat in sectionStats" :key="stat.key" :class="{ good: stat.key === 'speed' }">
            <span>{{ stat.label }}</span>
            <strong>{{ stat.value }}</strong>
          </article>
        </div>
        <div class="section-baseline-compare">
          <div class="section-baseline-compare-head">
            <div>
              <strong>完整轮次效果评估</strong>
              <span>J11-J12 同车辆、同区段实测口径</span>
            </div>
            <div class="section-baseline-actions">
              <span class="section-baseline-status">{{ sectionBaselineStatus }}</span>
              <button
                type="button"
                :disabled="baselineBusy || !taskId"
                title="从下一轮 SUMO 开始执行一个无控制校准轮"
                @click="$emit('calibrateBaseline', 1)"
              >校准 1 轮</button>
              <button
                type="button"
                :disabled="baselineBusy || !taskId"
                title="连续执行三个无控制校准轮，并按车辆取均值"
                @click="$emit('calibrateBaseline', 3)"
              >校准 3 轮</button>
            </div>
          </div>
          <div class="section-baseline-compare-grid">
            <article v-for="stat in sectionBaselineStats" :key="stat.key" :class="stat.tone">
              <span>{{ stat.label }}</span>
              <strong>{{ stat.value }}</strong>
            </article>
          </div>
          <div class="section-baseline-note">
            <span v-if="sectionMetrics?.cycleResultStatus === 'calibrating'">当前为无控制校准轮，区段算法和控制命令均已暂停。</span>
            <span v-else>当前 cycle 未完成前仅显示进度，不计算阶段性提升率。</span>
            <small v-if="sectionBaselineTime">最近校准 {{ sectionBaselineTime }}</small>
          </div>
          <div v-if="sectionCompletedCycleRows.length" class="table-wrap station-control-table section-cycle-comparison-table">
            <table class="data-table">
              <thead>
                <tr>
                  <th>目标公交</th>
                  <th>实测基线</th>
                  <th>控制轮均速</th>
                  <th>较基线</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in sectionCompletedCycleRows" :key="row.vehicleId">
                  <td><span class="control-candidate-id">{{ row.vehicleId }}</span></td>
                  <td>{{ row.baselineAverageSpeedKph?.toFixed?.(2) ?? '-' }} km/h</td>
                  <td>{{ row.averageSpeedKph?.toFixed?.(2) ?? '-' }} km/h</td>
                  <td :class="Number(row.improvementPct) >= 0 ? 'good' : 'warn'">
                    {{ typeof row.improvementPct === 'number' ? `${row.improvementPct >= 0 ? '+' : ''}${row.improvementPct.toFixed(2)}%` : '-' }}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
        <div class="section-cumulative-summary">
          <span>当前轮完成 <strong>{{ sectionMetrics?.completedBusCount ?? 0 }}/{{ sectionMetrics?.expectedBusCount ?? 0 }}</strong> 辆</span>
          <span>实际控制指令 <strong>{{ sectionTotalCommandCount }}</strong> 条</span>
          <span>优化结果 <strong>{{ sectionTotalEffectCount }}</strong> 条</span>
        </div>
      </section>

      <section class="station-control-block" :class="{ collapsed: isSectionCollapsed('section-vehicles') }">
        <div class="station-control-block-head">
          <strong>当前帧车辆速度</strong>
          <span>{{ sectionFrameTimeLabel }} · {{ sectionVehicleSpeedRows.length }} 辆</span>
          <button
            class="station-control-collapse-btn"
            type="button"
            title="展开或收起当前帧车辆速度"
            :aria-expanded="!isSectionCollapsed('section-vehicles')"
            @click="toggleSection('section-vehicles')"
          >{{ isSectionCollapsed('section-vehicles') ? '▸' : '▾' }}</button>
        </div>
        <div v-if="sectionVehicleSpeedRows.length" class="table-wrap station-control-table">
          <table class="data-table">
            <thead>
              <tr>
                <th>车辆ID</th>
                <th>位置</th>
                <th>速度</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="row in sectionVehicleSpeedRows"
                :key="`${row.vehicleId}-${row.laneId}`"
                :class="{ 'control-object-flash': isActiveBus(row.vehicleId || row.busId) }"
              >
                <td><span class="control-candidate-id">{{ row.vehicleId || row.busId }}</span></td>
                <td>
                  {{ row.edgeId || '-' }}
                  <small>{{ row.laneId || '-' }} · {{ row.lanePositionM?.toFixed?.(1) ?? '-' }}m</small>
                </td>
                <td>
                  {{ row.speedKph?.toFixed?.(2) ?? '-' }} km/h
                  <small>{{ row.speedMps?.toFixed?.(2) ?? '-' }} m/s</small>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-else class="empty-panel compact">当前仿真时刻暂无进入 {{ sectionSegmentLabel }} 检测区段的车辆。</div>
      </section>

      <section class="station-control-block" :class="{ collapsed: isSectionCollapsed('section-lanes') }">
        <div class="station-control-block-head">
          <strong>车道平均速度</strong>
          <span>{{ sectionFrameTimeLabel }} · 动态帧</span>
          <button
            class="station-control-collapse-btn"
            type="button"
            title="展开或收起车道平均速度"
            :aria-expanded="!isSectionCollapsed('section-lanes')"
            @click="toggleSection('section-lanes')"
          >{{ isSectionCollapsed('section-lanes') ? '▸' : '▾' }}</button>
        </div>
        <div v-if="sectionLaneSpeedRows.length" class="table-wrap station-control-table">
          <table class="data-table">
            <thead>
              <tr>
                <th>车道</th>
                <th>均速</th>
                <th>车辆/排队</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in sectionLaneSpeedRows" :key="row.laneId">
                <td><span class="control-candidate-id">{{ row.laneId }}</span></td>
                <td>{{ row.averageSpeedKph?.toFixed?.(2) ?? '-' }} km/h</td>
                <td>
                  {{ row.vehicleCount ?? 0 }} 辆
                  <small>排队 {{ row.queueCount ?? 0 }} · 停车 {{ row.stoppedCount ?? 0 }}</small>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-else class="empty-panel compact">当前仿真时刻暂无车道速度帧。</div>
      </section>

      <section class="station-control-block" :class="{ collapsed: isSectionCollapsed('section-commands') }">
        <div class="station-control-block-head">
          <strong>控制指令</strong>
          <span>{{ sectionCommandRows.length }} / {{ sectionTotalCommandCount }} 条</span>
          <button
            class="station-control-collapse-btn"
            type="button"
            title="展开或收起控制指令"
            :aria-expanded="!isSectionCollapsed('section-commands')"
            @click="toggleSection('section-commands')"
          >{{ isSectionCollapsed('section-commands') ? '▸' : '▾' }}</button>
        </div>
        <div v-if="sectionCommandRows.length" class="table-wrap station-control-table">
          <table class="data-table">
            <thead>
              <tr>
                <th>车辆ID</th>
                <th>指令类型</th>
                <th>触发点</th>
                <th>控制内容</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="row in sectionCommandRows"
                :key="row.commandId"
                :class="{ 'control-command-flash': isActiveCommand(row) }"
              >
                <td><span class="control-candidate-id">{{ row.busId }}</span></td>
                <td>
                  <span class="control-candidate-tone" :class="row.kind === 'green-extension' ? 'good' : 'normal'">
                    {{ row.kindLabel || row.actionLabel || '控制指令' }}
                  </span>
                  <small>{{ row.routeId || row.phase || '-' }}</small>
                </td>
                <td>
                  {{ row.triggerTime }}
                  <small>{{ row.target }}</small>
                </td>
                <td>
                  {{ row.command }}
                  <div v-if="row.commandItems?.length" class="station-command-chips">
                    <span
                      v-for="item in row.commandItems"
                      :key="`${row.commandId}-${item.label}`"
                      class="control-candidate-tone"
                      :class="item.tone || 'normal'"
                    >
                      {{ item.label }} {{ item.value }}
                    </span>
                  </div>
                  <small>{{ row.instruction }}</small>
                  <small>{{ row.reason }}</small>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-else class="empty-panel compact">当前仿真时刻暂无区段保障控制指令。</div>
      </section>

      <section class="station-control-block" :class="{ collapsed: isSectionCollapsed('section-effects') }">
        <div class="station-control-block-head">
          <strong>优化后效果</strong>
          <span>{{ sectionEffectRows.length }} / {{ sectionTotalEffectCount }} 条</span>
          <button
            class="station-control-collapse-btn"
            type="button"
            title="展开或收起优化后效果"
            :aria-expanded="!isSectionCollapsed('section-effects')"
            @click="toggleSection('section-effects')"
          >{{ isSectionCollapsed('section-effects') ? '▸' : '▾' }}</button>
        </div>
        <div v-if="sectionEffectRows.length" class="table-wrap station-control-table">
          <table class="data-table">
            <thead>
              <tr>
                <th>车辆ID</th>
                <th>通行时间</th>
                <th>平均速度</th>
                <th>优化效果</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in sectionEffectRows" :key="`${row.commandId}-${row.busId}`">
                <td><span class="control-candidate-id">{{ row.busId }}</span></td>
                <td>
                  {{ row.travelTime || row.delayAfter }}
                  <small>{{ row.enterTime }} - {{ row.leaveTime }}</small>
                </td>
                <td>
                  {{ row.speedAfter }}
                  <small>基线 {{ row.speedBefore }}</small>
                </td>
                <td>
                  <span class="control-candidate-tone" :class="row.effective ? 'good' : 'warn'">
                    {{ row.result || (row.effective ? '有效' : '待复核') }}
                  </span>
                  <small>红灯等待 {{ row.redWait || '-' }} · {{ row.evidence }}</small>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-else class="empty-panel compact">当前仿真时刻暂无已完成区段效果评估。</div>
      </section>
    </div>
  </div>

  <div v-if="feature.resultPanel === 'effect-table'" class="section-card">
    <div class="section-title">控制效果表</div>
    <div v-if="effectRows.length" class="table-wrap station-control-table">
      <table class="data-table">
        <thead>
          <tr>
            <th>车辆ID</th>
            <th>{{ stationEffectsUseHeadway ? '预计控制后时距' : '预计到达下游站时间' }}</th>
            <th>{{ stationEffectsUseHeadway ? '实际控制后时距' : '实际到达时间' }}</th>
            <th>{{ stationEffectsUseHeadway ? '预测偏差' : '优化时间' }}</th>
            <th>评估状态</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in effectRows" :key="`${row.commandId}-${row.busId}`">
            <td><span class="control-candidate-id">{{ row.busId }}</span></td>
            <td>
              {{ stationEffectsUseHeadway ? headwayText(row.expectedHeadwayS, '算法未提供') : (row.expectedDownstreamArrivalTime ?? '-') }}
              <small>{{ stationEffectsUseHeadway ? '算法预测值' : (row.downstreamStationName || 'J9下游虚拟站') }}</small>
            </td>
            <td>
              {{ stationEffectsUseHeadway ? headwayText(row.actualHeadwayS, '评估中') : (row.actualDownstreamArrivalTime ?? '-') }}
              <small>{{ stationEffectsUseHeadway ? '目标区间 150-210s' : '车辆到达后生成' }}</small>
            </td>
            <td>
              {{ row.optimizationTime ?? '-' }}
            </td>
            <td>
              <span class="control-candidate-tone" :class="stationEffectTone(row)">{{ stationEffectStatus(row) }}</span>
              <small>{{ row.evidence }}</small>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-else class="empty-panel">当前仿真时刻暂无已完成效果评估。</div>
  </div>

  <div v-if="feature.resultPanel === 'event'" class="section-card">
    <div class="section-title">{{ feature.key === 'chain' ? '执行链路' : '实测事件' }}</div>
    <div class="info-list live-event-list">
      <div
        v-for="event in events"
        :key="`${event.time}-${event.title}`"
        class="info-item live-event"
        :class="event.tone"
      >
        <div class="live-event-time">{{ event.time }}</div>
        <strong>{{ event.title }}</strong>
        <span>{{ event.detail }}</span>
      </div>
    </div>
  </div>
</template>
