<script setup lang="ts">
import type { ControlFeatureKey, ControlPageView } from '../../lib/controlApi'

defineProps<{
  taskRows: ControlPageView['tasks']
  activeTaskId: number | null
  activeFeatureKey: ControlFeatureKey
  emptyText: string
  taskBusy: Record<number, boolean>
}>()

defineEmits<{
  selectTaskFeature: [taskId: number, featureKey: ControlFeatureKey]
  startTask: [taskId: number]
  completeTask: [taskId: number]
  stopTask: [taskId: number]
  deleteTask: [taskId: number, name: string]
  addTask: []
}>()

function actionButtonClass(actionKey: string) {
  return actionKey === 'stop' ? 'task-delete-btn' : 'panel-action-btn'
}
</script>

<template>
  <div class="section-card control-workbench">
    <div class="section-head">
      <h3>任务编排</h3>
      <div class="section-head-actions">
        <span class="section-stat">{{ taskRows.length }} 项</span>
        <button class="panel-action-btn" type="button" @click="$emit('addTask')">新增任务</button>
      </div>
    </div>

    <div v-if="taskRows.length" class="control-task-list">
      <article v-for="task in taskRows" :key="task.id" class="control-task-row" :class="{ active: activeTaskId === task.id }">
        <div class="control-task-row-head">
          <button class="control-task-main" type="button" @click="$emit('selectTaskFeature', task.id, 'chain')">
            <strong>{{ task.typeName }}</strong>
            <span>{{ task.algoName }}{{ task.sceneName ? ` · ${task.sceneName}` : '' }}</span>
          </button>
          <span class="status-chip" :class="task.status">{{ task.statusLabel }}</span>
          <button class="task-delete-btn" type="button" @click="$emit('deleteTask', task.id, task.typeName)">删除</button>
        </div>
        <div class="control-task-feature-grid" aria-label="任务功能">
          <button
            v-for="feature in task.features"
            :key="`${task.id}-${feature.key}`"
            class="control-feature-btn"
            :class="{ active: activeTaskId === task.id && activeFeatureKey === feature.key }"
            type="button"
            @click="$emit('selectTaskFeature', task.id, feature.key)"
          >
            {{ feature.label }}
          </button>
        </div>
        <div class="control-task-actions">
          <span v-if="task.issue" class="control-task-issue">{{ task.issue }}</span>
          <button
            v-for="action in task.actions"
            :key="`${task.id}-${action.key}`"
            :class="actionButtonClass(action.key)"
            type="button"
            :disabled="!action.enabled || taskBusy[task.id]"
            :title="action.disabledReason"
            @click="
              action.key === 'start'
                ? $emit('startTask', task.id)
                : action.key === 'complete'
                  ? $emit('completeTask', task.id)
                  : $emit('stopTask', task.id)
            "
          >
            {{ action.label }}
          </button>
        </div>
      </article>
    </div>
    <div v-else class="empty-panel">{{ emptyText }}</div>
  </div>
</template>
