<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { ControlFeatureKey, ControlPageView } from '../../lib/controlApi'

const props = defineProps<{
  taskRows: ControlPageView['tasks']
  activeTaskId: number | null
  activeFeatureKey: ControlFeatureKey
  emptyText: string
  taskBusy: Record<number, boolean>
  taskTypes: ControlPageView['taskTypes']
  sceneOptions: Array<{ id: number; name: string }>
  activeSceneId: number | null
}>()

defineEmits<{
  selectTaskFeature: [taskId: number, featureKey: ControlFeatureKey]
  startTask: [taskId: number]
  completeTask: [taskId: number]
  stopTask: [taskId: number]
  deleteTask: [taskId: number, name: string]
  addTask: []
  selectScene: [sceneId: number]
}>()

function actionButtonClass(actionKey: string) {
  return actionKey === 'stop' ? 'task-delete-btn' : 'panel-action-btn'
}

const activeControlCategory = ref('进出站保障')

const controlTaskTabs = computed(() => {
  const labels = props.taskTypes.map((item) => normalizeControlTaskCategory(item.label))
  for (const task of props.taskRows) labels.push(getControlTaskCategory(task.typeName))
  return [...new Set(labels.filter(Boolean))]
})

const controlCategoryCounts = computed(() =>
  controlTaskTabs.value.map((label) => {
    const rows = props.taskRows.filter((task) => getControlTaskCategory(task.typeName) === label)
    const running = rows.filter(isRunningControlTask).length
    return {
      label,
      count: `${running}/${rows.length}`,
    }
  }),
)

const controlListSummary = computed(() =>
  props.taskRows.filter((task) => getControlTaskCategory(task.typeName) === activeControlCategory.value),
)

const controlTaskEmptyText = computed(() =>
  props.taskRows.length ? `暂无${activeControlCategory.value}任务` : props.emptyText,
)

function getControlTaskCategory(typeName: string) {
  if (typeName.includes('区段')) return '区段保障'
  if (typeName.includes('节点') || typeName.includes('站点')) return '节点保障'
  if (typeName.includes('综合')) return '综合保障'
  return '进出站保障'
}

function normalizeControlTaskCategory(label: string) {
  return ['站点保障', 'site-priority'].includes(label) ? '节点保障' : label
}

watch(
  controlTaskTabs,
  (tabs) => {
    if (!tabs.length) return
    if (!tabs.includes(activeControlCategory.value)) activeControlCategory.value = tabs[0]
  },
  { immediate: true },
)

function isRunningControlTask(task: { status?: string; statusLabel?: string }) {
  return task.status === 'running' || task.statusLabel === '运行中'
}

watch(
  () => props.activeTaskId,
  (taskId) => {
    const task = props.taskRows.find((item) => item.id === taskId)
    if (!task) return
    activeControlCategory.value = getControlTaskCategory(task.typeName)
  },
  { immediate: true },
)
</script>

<template>
  <div class="section-card control-workbench">
    <label class="task-scene-selector">
      <span>当前场景</span>
      <select :value="activeSceneId ?? ''" @change="$emit('selectScene', Number(($event.target as HTMLSelectElement).value))">
        <option v-for="scene in sceneOptions" :key="scene.id" :value="scene.id">{{ scene.name }}</option>
      </select>
    </label>
    <div class="sense-task-panel-head">
      <div class="panel-count-title">
        <strong>{{ taskRows.length }}</strong>
        <span>项</span>
      </div>
      <button class="sense-task-add" type="button" @click="$emit('addTask')">新增任务</button>
    </div>

    <div class="sense-category-tabs" aria-label="控制任务类型">
      <button
        v-for="item in controlCategoryCounts"
        :key="item.label"
        type="button"
        :class="{ active: activeControlCategory === item.label }"
        @click="activeControlCategory = item.label"
      >
        <strong>{{ item.label }}</strong>
        <span>{{ item.count }}</span>
      </button>
    </div>

    <div v-if="controlListSummary.length" class="control-task-list">
      <article v-for="task in controlListSummary" :key="task.id" class="control-task-row" :class="{ active: activeTaskId === task.id }">
        <div class="control-task-row-head">
          <button
            class="control-task-main"
            type="button"
            @click="$emit('selectTaskFeature', task.id, task.features[0]?.key ?? 'chain')"
          >
            <strong>{{ task.typeName }}</strong>
            <span>{{ task.algoName }}{{ task.sceneName ? ` · ${task.sceneName}` : '' }}</span>
          </button>
          <span class="status-chip" :class="task.status">{{ task.statusLabel }}</span>
          <button class="task-delete-btn" type="button" @click="$emit('deleteTask', task.id, task.typeName)">删除</button>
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
    <div v-else class="empty-panel">{{ controlTaskEmptyText }}</div>
  </div>
</template>
