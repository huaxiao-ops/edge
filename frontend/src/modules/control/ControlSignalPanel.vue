<script setup lang="ts">
import { computed } from 'vue'
import type {
  ControlEffectCandidate,
  ControlTaskFeature,
  LiveSignalEvent,
  LiveSignalFrame,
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
}>()

defineEmits<{
  setFrame: [index: number]
}>()

const classificationGroups = computed(() => props.stationControl?.classificationGroups ?? [])
const hasClassificationGroups = computed(() => classificationGroups.value.some((group) => group.count > 0))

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
    <div class="section-title">进出站保障控制结果</div>
    <div class="station-control-stack">
      <section class="station-control-block station-control-classification-block">
        <div class="station-control-block-head">
          <strong>公交分类与控制策略</strong>
          <span>{{ stationControl?.classifications?.length ?? 0 }} 辆/对</span>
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
              <div v-for="row in group.rows" :key="row.caseId" class="station-control-class-row">
                <div>
                  <strong>{{ row.busId }}</strong>
                  <span>{{ row.pairId || row.frontBusId || '-' }} · {{ row.headwayText }}</span>
                </div>
                <div>
                  <span class="control-candidate-tone" :class="row.tone">{{ row.commandSummary }}</span>
                  <small>{{ row.instruction }}</small>
                </div>
              </div>
            </div>
            <div v-else class="empty-panel compact">当前时刻暂无该类公交。</div>
          </article>
        </div>
        <div v-else class="empty-panel compact">启动进出站保障任务后显示准点、早到、晚到分类。</div>
      </section>

      <section class="station-control-block">
        <div class="station-control-block-head">
          <strong>控制指令</strong>
          <span>{{ commandRows.length }} 条</span>
        </div>
        <div v-if="commandRows.length" class="table-wrap station-control-table">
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
              <tr v-for="row in commandRows" :key="row.commandId">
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

      <section class="station-control-block">
        <div class="station-control-block-head">
          <strong>控制效果</strong>
          <span>{{ effectRows.length }} 条</span>
        </div>
        <div v-if="effectRows.length" class="table-wrap station-control-table">
          <table class="data-table">
            <thead>
              <tr>
                <th>车辆ID</th>
                <th>预计到达下游站时间</th>
                <th>实际到达时间</th>
                <th>优化时间</th>
                <th>优化有效</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in effectRows" :key="`${row.commandId}-${row.busId}`">
                <td><span class="control-candidate-id">{{ row.busId }}</span></td>
                <td>
                  {{ row.expectedDownstreamArrivalTime ?? '-' }}
                  <small>{{ row.downstreamStationName || 'J9下游虚拟站' }}</small>
                </td>
                <td>
                  {{ row.actualDownstreamArrivalTime ?? '-' }}
                  <small>车辆到达后生成</small>
                </td>
                <td>
                  {{ row.optimizationTime ?? '-' }}
                </td>
                <td>
                  <span class="control-candidate-tone" :class="row.effective ? 'good' : 'warn'">{{ row.effective ? '有效' : '待复核' }}</span>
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

  <div v-if="feature.resultPanel === 'effect-table'" class="section-card">
    <div class="section-title">控制效果表</div>
    <div v-if="effectRows.length" class="table-wrap station-control-table">
      <table class="data-table">
        <thead>
          <tr>
            <th>车辆ID</th>
            <th>预计到达下游站时间</th>
            <th>实际到达时间</th>
            <th>优化时间</th>
            <th>优化有效</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in effectRows" :key="`${row.commandId}-${row.busId}`">
            <td><span class="control-candidate-id">{{ row.busId }}</span></td>
            <td>
              {{ row.expectedDownstreamArrivalTime ?? '-' }}
              <small>{{ row.downstreamStationName || 'J9下游虚拟站' }}</small>
            </td>
            <td>
              {{ row.actualDownstreamArrivalTime ?? '-' }}
              <small>车辆到达后生成</small>
            </td>
            <td>
              {{ row.optimizationTime ?? '-' }}
            </td>
            <td>
              <span class="control-candidate-tone" :class="row.effective ? 'good' : 'warn'">{{ row.effective ? '有效' : '待复核' }}</span>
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
