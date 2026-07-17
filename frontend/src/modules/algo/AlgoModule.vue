<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted } from 'vue'
import { storeToRefs } from 'pinia'
import MonitorShell from '../../components/MonitorShell.vue'
import { useMonitorStore } from '../../stores/monitor'
import type { ComputerRunner } from '../../lib/computerApi'

const store = useMonitorStore()
const {
  computerAlgorithms: algorithms,
  computerResources: resources,
  computerRunners: runners,
  computerJobs: jobs,
  computerPageView,
  computerLoading: loading,
  computerError: error,
  runningComputerRunnerKey: runningRunnerKey,
} = storeToRefs(store)
let refreshTimer: number | null = null
const pageView = computed(() => computerPageView.value)
const stageView = computed(() => pageView.value.stage)
const metricItems = computed(() => pageView.value.metrics)
const algorithmRows = computed(() =>
  pageView.value.algorithms.length
    ? pageView.value.algorithms
    : algorithms.value.map((algorithm) => ({
        ...algorithm,
        summary: `${algorithm.domain === 'sense' ? '感知' : '控制'} · ${algorithm.input} → ${algorithm.output}`,
        detail: `${algorithm.metric} · ${algorithm.status}`,
      })),
)
const resourceRows = computed(() =>
  pageView.value.resources.length
    ? pageView.value.resources
    : resources.value.map((resource) => ({
        ...resource,
        summary: resource.detail,
        detail: `${resource.status} · ${resource.used}/${resource.capacity}`,
      })),
)
const runnerRows = computed(() =>
  pageView.value.runners.length
    ? pageView.value.runners
    : runners.value.map((runner) => ({
        ...runner,
        summary: `${runner.kind === 'perception' ? '感知 Runner' : '控制 Runner'} · ${runner.paramsHint.input}`,
        detail: `${runner.status} · ${runner.implementation}`,
      })),
)
const jobRows = computed(() =>
  pageView.value.jobs.length
    ? pageView.value.jobs
    : jobs.value.map((job) => ({
        ...job,
        title: job.algorithm?.name || job.algorithmKey,
        summary: job.message || job.result?.summary || '等待 Computer runtime 调度',
        detail: `${job.status} · ${job.jobId}`,
      })),
)
const workerView = computed(() => pageView.value.worker)

onMounted(() => {
  void store.refreshComputerView()
  refreshTimer = window.setInterval(() => {
    void store.refreshComputerView()
  }, 5000)
})

onBeforeUnmount(() => {
  if (refreshTimer !== null) {
    window.clearInterval(refreshTimer)
    refreshTimer = null
  }
})

const runRunner = store.createComputerJobForRunner

function runnerActionLabel(runner: ComputerRunner) {
  if (runningRunnerKey.value === runner.key) return '准备中'
  if (runner.runnerMode === 'sensor-stream') return '创建感知任务'
  if (runner.runnerMode === 'control-stream') return '创建控制任务'
  return '运行批处理'
}
</script>

<template>
  <MonitorShell page-key="algo" left-cap="算法" right-cap="接入">
    <template #stage>
      <div class="monitor-stage algo-stage">
        <div class="algo-stage-head">
          <span class="algo-domain-pill">E-computer</span>
          <strong>{{ stageView.title }}</strong>
          <span class="algo-stage-note">{{ stageView.note }}</span>
          <div class="algo-stage-badges">
            <span v-for="badge in stageView.badges" :key="badge">{{ badge }}</span>
          </div>
        </div>

        <div class="algo-empty-stage" :class="{ fail: error }">
          <strong>{{ error ? 'Computer 接口异常' : loading ? '正在加载算法库' : stageView.statusTitle }}</strong>
          <span v-if="error">{{ error }}</span>
          <span v-else>{{ stageView.statusSummary }}</span>
        </div>

        <div class="stage-footer">
          <span v-for="item in stageView.footerItems" :key="item">{{ item }}</span>
        </div>
      </div>
    </template>

    <template #left>
      <div class="section-card">
        <div class="section-title">算法注册</div>
        <div class="info-list">
          <div v-for="algorithm in algorithmRows" :key="algorithm.key" class="info-item">
            <div class="algo-title-row">
              <strong>{{ algorithm.name }}</strong>
              <span>{{ algorithm.status }} · v{{ algorithm.version || '-' }}</span>
            </div>
            <span>{{ algorithm.summary }}</span>
            <small>
              {{ algorithm.taskTypes?.map((item) => item.label).join(' / ') || '批处理' }}
              · {{ algorithm.resultContracts?.join(' / ') || algorithm.detail }}
            </small>
          </div>
          <div v-if="!algorithmRows.length && !loading" class="info-item">
            <strong>{{ pageView.emptyAlgorithmText }}</strong>
            <span>后端算法注册表为空。</span>
          </div>
        </div>
      </div>
    </template>

    <template #right>
      <div class="section-card">
        <div class="section-title">接入状态</div>
        <div class="metric-grid-compact">
          <div v-for="metric in metricItems" :key="metric.key" class="metric-chip">
            <strong>{{ metric.value }}</strong>
            <span>{{ metric.label }}</span>
          </div>
        </div>
        <div class="info-list">
          <div class="info-item">
            <strong>{{ workerView.title }}</strong>
            <span>{{ workerView.detail }}</span>
            <small>{{ workerView.note }}</small>
          </div>
          <div v-for="resource in resourceRows" :key="resource.id" class="info-item">
            <strong>{{ resource.name }}</strong>
            <span>{{ resource.summary }}</span>
            <small>{{ resource.detail }}</small>
          </div>
          <div v-for="runner in runnerRows" :key="runner.key" class="info-item">
            <div class="algo-runner-row">
              <strong>{{ runner.name }}</strong>
              <button
                class="algo-runner-btn"
                type="button"
                :disabled="runner.status !== 'available' || runningRunnerKey === runner.key"
                @click="runRunner(runner)"
              >
                {{ runnerActionLabel(runner) }}
              </button>
            </div>
            <span>{{ runner.summary }}</span>
            <small>{{ runner.health?.message || runner.detail }}</small>
          </div>
          <div v-for="job in jobRows" :key="job.jobId" class="info-item">
            <strong>{{ job.title }}</strong>
            <span>{{ job.summary }}</span>
            <small>{{ job.detail }}</small>
          </div>
          <div v-if="!resourceRows.length && !runnerRows.length && !jobRows.length" class="info-item">
            <strong>{{ pageView.emptyRuntimeText }}</strong>
            <span>资源、Runner 和任务列表当前没有匹配项。</span>
          </div>
        </div>
      </div>
    </template>
  </MonitorShell>
</template>

<style scoped>
.algo-runner-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.algo-title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.algo-title-row span {
  flex: 0 0 auto;
  color: rgba(160, 210, 235, 0.72);
  font-size: 0.68rem;
}

.algo-runner-row strong {
  min-width: 0;
}

.algo-runner-btn {
  flex: 0 0 auto;
  min-width: 92px;
  height: 28px;
  border: 1px solid rgba(62, 207, 142, 0.36);
  border-radius: 6px;
  background: rgba(27, 132, 88, 0.22);
  color: #c8ffe0;
  font-size: 0.74rem;
  font-weight: 700;
}

.algo-runner-btn:disabled {
  border-color: rgba(126, 165, 194, 0.18);
  background: rgba(126, 165, 194, 0.08);
  color: rgba(210, 232, 248, 0.42);
  cursor: not-allowed;
}
</style>
