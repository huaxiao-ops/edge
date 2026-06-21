<script setup lang="ts">
import type { TaskRecord } from '../../data/monitorData'
import type { ControlStagePoint, ControlTaskFeature } from '../../lib/controlApi'

defineProps<{
  task: TaskRecord | null
  feature: ControlTaskFeature
  points: ControlStagePoint[]
}>()
</script>

<template>
  <div class="control-stage-overlay">
    <div class="control-stage-strip">
      <span>{{ task?.typeName ?? '控制任务' }}</span>
      <strong>{{ feature.label }}</strong>
    </div>

    <div class="control-stage-metrics">
      <article v-for="metric in feature.metrics" :key="metric.label" class="control-stage-metric">
        <span>{{ metric.label }}</span>
        <strong>{{ metric.value }}</strong>
        <small>{{ metric.note }}</small>
      </article>
    </div>

    <div class="control-stage-flow" aria-label="控制链路">
      <article v-for="point in points" :key="point.label" class="control-stage-node" :class="{ active: point.active }">
        <span>{{ point.label }}</span>
        <div>
          <strong>{{ point.title }}</strong>
          <small>{{ point.detail }}</small>
        </div>
      </article>
    </div>
  </div>
</template>
