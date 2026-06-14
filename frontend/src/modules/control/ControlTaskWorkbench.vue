<script setup lang="ts">
import type { TaskRecord } from '../../data/monitorData'
import { getControlTaskFeatures, type ControlFeatureKey } from './controlEffectData'

defineProps<{
  tasks: TaskRecord[]
  activeTaskId: number | null
  activeFeatureKey: ControlFeatureKey
  getStatusLabel: (status: string) => string
}>()

defineEmits<{
  selectTaskFeature: [taskId: number, featureKey: ControlFeatureKey]
  deleteTask: [taskId: number, name: string]
  addTask: []
}>()
</script>

<template>
  <div class="section-card control-workbench">
    <div class="section-head">
      <h3>任务编排</h3>
      <div class="section-head-actions">
        <span class="section-stat">{{ tasks.length }} 项</span>
        <button class="panel-action-btn" type="button" @click="$emit('addTask')">新增任务</button>
      </div>
    </div>

    <div v-if="tasks.length" class="control-task-list">
      <article v-for="task in tasks" :key="task.id" class="control-task-row" :class="{ active: activeTaskId === task.id }">
        <div class="control-task-row-head">
          <button class="control-task-main" type="button" @click="$emit('selectTaskFeature', task.id, 'chain')">
            <strong>{{ task.typeName }}</strong>
            <span>{{ task.algoName }}{{ task.sceneName ? ` · ${task.sceneName}` : '' }}</span>
          </button>
          <span class="status-chip" :class="task.status">{{ getStatusLabel(task.status) }}</span>
          <button class="task-delete-btn" type="button" @click="$emit('deleteTask', task.id, task.typeName)">删除</button>
        </div>
        <div class="control-task-feature-grid" aria-label="任务功能">
          <button
            v-for="feature in getControlTaskFeatures(task)"
            :key="`${task.id}-${feature.key}`"
            class="control-feature-btn"
            :class="{ active: activeTaskId === task.id && activeFeatureKey === feature.key }"
            type="button"
            @click="$emit('selectTaskFeature', task.id, feature.key)"
          >
            {{ feature.label }}
          </button>
        </div>
      </article>
    </div>
    <div v-else class="empty-panel">当前搜索条件下没有控制任务。</div>
  </div>
</template>
