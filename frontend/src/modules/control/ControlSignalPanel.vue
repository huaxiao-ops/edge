<script setup lang="ts">
import type { LiveSignalEvent, LiveSignalFrame } from '../../data/liveSignalData'
import type { ControlEffectCandidate, ControlTaskFeature } from './controlEffectData'

defineProps<{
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
}>()

defineEmits<{
  setFrame: [index: number]
}>()

function getCandidateToneLabel(tone: ControlEffectCandidate['tone']) {
  if (tone === 'good') return '已反馈'
  if (tone === 'warn') return '需复核'
  return '观测'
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
                {{ getCandidateToneLabel(candidate.tone) }}
              </span>
              <small>{{ candidate.result }}</small>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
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
