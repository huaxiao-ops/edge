<script setup lang="ts">
import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import MonitorShell from '../../components/MonitorShell.vue'
import { useMonitorStore } from '../../stores/monitor'

const store = useMonitorStore()
const { activeAlgoEntry, filteredAlgoEntries, filteredControlTasks, filteredSenseTasks } = storeToRefs(store)

const senseAlgorithms = computed(() => filteredAlgoEntries.value.filter((entry) => entry.domain === 'sense'))
const controlAlgorithms = computed(() => filteredAlgoEntries.value.filter((entry) => entry.domain === 'control'))

const relatedTasks = computed(() => {
  if (!activeAlgoEntry.value) return []
  const source = activeAlgoEntry.value.domain === 'sense' ? filteredSenseTasks.value : filteredControlTasks.value
  return source.filter((task) => task.algoKey === activeAlgoEntry.value?.key)
})

const domainLabel = computed(() => {
  if (!activeAlgoEntry.value) return '算法目录'
  return activeAlgoEntry.value.domain === 'sense' ? '感知算法' : '控制算法'
})

const stagePathText = computed(() => {
  if (!activeAlgoEntry.value) return '请调整搜索词后再查看算法舞台。'
  return activeAlgoEntry.value.domain === 'sense'
    ? '从设备输入到结构化感知结果，再回投到感知舞台与事件摘要。'
    : '从场景状态到控制策略生成，再下发到信号机与执行记录。'
})
</script>

<template>
  <MonitorShell page-key="algo" left-cap="算法目录" right-cap="算法详情">
    <template #stage>
      <div class="monitor-stage algo-stage">
        <div class="algo-stage-head">
          <span class="algo-domain-pill">{{ domainLabel }}</span>
          <strong>{{ activeAlgoEntry?.name ?? '暂无匹配算法' }}</strong>
          <span class="algo-stage-note">{{ stagePathText }}</span>
          <div class="algo-stage-badges">
            <span>{{ activeAlgoEntry ? `指标 ${activeAlgoEntry.metric}` : '指标 -' }}</span>
            <span>{{ activeAlgoEntry ? `关联 ${relatedTasks.length} 项任务` : '关联 0 项任务' }}</span>
          </div>
        </div>

        <div class="algo-stage-flow" v-if="activeAlgoEntry">
          <article class="algo-stage-card">
            <small>输入</small>
            <strong>{{ activeAlgoEntry.input }}</strong>
            <p>当前验证版先承载结构化输入、算法选择和结果回写的页面位置。</p>
          </article>
          <div class="algo-stage-arrow"><span>特征汇聚</span></div>
          <article class="algo-stage-card focus">
            <small>算法处理</small>
            <strong>{{ activeAlgoEntry.name }}</strong>
            <p>这里后续可替换成真实推理状态、耗时、日志和版本信息。</p>
          </article>
          <div class="algo-stage-arrow"><span>结果回写</span></div>
          <article class="algo-stage-card">
            <small>输出</small>
            <strong>{{ activeAlgoEntry.output }}</strong>
            <p>输出结果会继续回投到感知结果、控制方案和执行记录。</p>
          </article>
        </div>

        <div v-else class="algo-empty-stage">
          当前搜索条件下没有匹配算法。
        </div>

        <div class="algo-task-strip">
          <div v-if="relatedTasks.length" v-for="task in relatedTasks" :key="task.id" class="algo-task-chip">
            <strong>{{ task.typeName }}</strong>
            <span>{{ task.status === 'done' ? '已完成' : task.status === 'running' ? '运行中' : '待运行' }}</span>
          </div>
          <div v-else class="algo-task-chip empty">当前没有任务引用该算法。</div>
        </div>

        <div class="stage-footer">
          <span>关联任务 {{ relatedTasks.length }}</span>
          <span>运行中 {{ relatedTasks.filter((task) => task.status === 'running').length }}</span>
          <span>{{ activeAlgoEntry ? `输出 ${activeAlgoEntry.output}` : '输出 -' }}</span>
        </div>
      </div>
    </template>

    <template #left>
      <div class="section-card">
        <div class="section-title">感知算法</div>
        <div class="algo-list">
          <button
            v-for="item in senseAlgorithms"
            :key="item.key"
            class="algo-list-item"
            :class="{ active: activeAlgoEntry?.key === item.key && activeAlgoEntry?.domain === item.domain }"
            type="button"
            @click="store.setActiveAlgo(item.domain, item.key)"
          >
            <strong>{{ item.name }}</strong>
            <span>{{ item.input }}</span>
            <small>{{ item.metric }}</small>
          </button>
        </div>
      </div>

      <div class="section-card">
        <div class="section-title">控制算法</div>
        <div class="algo-list">
          <button
            v-for="item in controlAlgorithms"
            :key="item.key"
            class="algo-list-item"
            :class="{ active: activeAlgoEntry?.key === item.key && activeAlgoEntry?.domain === item.domain }"
            type="button"
            @click="store.setActiveAlgo(item.domain, item.key)"
          >
            <strong>{{ item.name }}</strong>
            <span>{{ item.input }}</span>
            <small>{{ item.metric }}</small>
          </button>
        </div>
      </div>
    </template>

    <template #right>
      <div class="section-card">
        <div class="section-title">接入摘要</div>
        <div class="metric-grid-compact">
          <div class="metric-chip">
            <strong>{{ domainLabel }}</strong>
            <span>所属域</span>
          </div>
          <div class="metric-chip">
            <strong>{{ activeAlgoEntry?.metric ?? '-' }}</strong>
            <span>核心指标</span>
          </div>
          <div class="metric-chip">
            <strong>{{ relatedTasks.length }}</strong>
            <span>关联任务</span>
          </div>
          <div class="metric-chip">
            <strong>{{ relatedTasks.filter((task) => task.status === 'running').length }}</strong>
            <span>运行中</span>
          </div>
        </div>
      </div>

      <div class="section-card">
        <div class="section-title">任务挂接</div>
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>任务</th>
                <th>状态</th>
                <th>页面</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="!relatedTasks.length">
                <td colspan="3">暂无关联任务</td>
              </tr>
              <tr v-for="task in relatedTasks" :key="task.id">
                <td>{{ task.typeName }}</td>
                <td>{{ task.status === 'done' ? '已完成' : task.status === 'running' ? '运行中' : '待运行' }}</td>
                <td>{{ activeAlgoEntry?.domain === 'sense' ? '感知页' : '控制页' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div class="section-card">
        <div class="section-title">输出说明</div>
        <div class="info-list">
          <div class="info-item">
            <strong>当前定位</strong>
            <span>{{ activeAlgoEntry ? `${activeAlgoEntry.name} 当前输出为 ${activeAlgoEntry.output}。` : '当前没有可展示的算法条目。' }}</span>
          </div>
          <div class="info-item">
            <strong>编排位置</strong>
            <span>{{ activeAlgoEntry ? (activeAlgoEntry.domain === 'sense' ? '该算法服务于感知任务编排，并把结果同步到感知结果面板。' : '该算法服务于控制任务编排，并把结果同步到控制方案和执行记录面板。') : '清空搜索后可恢复完整算法目录。' }}</span>
          </div>
          <div class="info-item">
            <strong>任务挂接</strong>
            <span>{{ relatedTasks.length ? relatedTasks.map((task) => task.typeName).join('、') : '当前尚未挂接任务。' }}</span>
          </div>
        </div>
      </div>
    </template>
  </MonitorShell>
</template>
