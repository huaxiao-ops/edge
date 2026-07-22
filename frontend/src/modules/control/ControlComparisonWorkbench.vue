<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import type { TaskRecord } from '../../data/monitorData'
import {
  cancelControlExperiment,
  createControlExperiment,
  fetchControlAlgorithmManifest,
  fetchControlComparison,
  fetchControlExperiments,
  fetchControlRunAnalytics,
  fetchControlTaskRuns,
  type ControlComparison,
  type ControlAlgorithmManifest,
  type ControlExperiment,
  type ControlRunAnalytics,
  type ControlRunEvaluation,
} from '../../lib/controlApi'

const props = defineProps<{
  task: TaskRecord | null
  tasks: Array<{ id: number; sceneId: number | null; algoName: string }>
}>()

const loading = ref(false)
const error = ref('')
const runs = ref<ControlRunEvaluation[]>([])
const selectedRunIds = ref<string[]>([])
const referenceRunId = ref('')
const comparison = ref<ControlComparison | null>(null)
const previewAnalytics = ref<ControlRunAnalytics | null>(null)
const previewLoading = ref(false)
const previewRequestId = ref(0)
const selectedBusId = ref('')
const metricKey = ref<'maeS' | 'p90AbsErrorS' | 'biasS' | 'coverage'>('maeS')
const showExperiment = ref(false)
const experiment = ref<ControlExperiment | null>(null)
const experimentCycles = ref<1 | 3>(1)
const experimentName = ref('')
const variantLabels = ref(['参考参数', '实验参数'])
const variantValues = ref<Array<Record<string, number | string>>>([{}, {}])
const variantSourceTaskIds = ref<number[]>([])
const algorithmManifest = ref<ControlAlgorithmManifest | null>(null)

const completedRuns = computed(() => runs.value.filter((run) => run.complete))
const previewRuns = computed(() => runs.value.filter((run) => !run.complete))
const selectedRuns = computed(() => runs.value.filter((run) => selectedRunIds.value.includes(run.runId)))
const checkpointLabels = computed(() => {
  const keys = new Set<string>()
  comparison.value?.runs.forEach((run) => run.metrics.checkpoints?.forEach((row) => keys.add(row.checkpointKey)))
  return [...keys]
})
const checkpointLabelMap = computed(() => new Map(
  (algorithmManifest.value?.evaluation?.checkpoints ?? []).map((item) => [item.key, item.label]),
))
const parameterKeys = computed(() => {
  const keys = new Set<string>()
  selectedRuns.value.forEach((run) => Object.keys(run.parameters).forEach((key) => keys.add(key)))
  return [...keys]
})
const parameterLabels = computed(() => {
  const result = new Map<string, string>()
  selectedRuns.value.forEach((run) => run.parameterMetadata.forEach((field) => result.set(field.key, field.label)))
  return result
})
const busOptions = computed(() => {
  const ids = new Set<string>()
  comparison.value?.analytics.forEach((item) => item.checkpointResults.forEach((row) => ids.add(row.busId)))
  return [...ids]
})
const selectedBusSeries = computed(() => {
  const busId = selectedBusId.value || busOptions.value[0]
  return (comparison.value?.analytics ?? []).map((analytics) => ({
    run: analytics.run,
    points: analytics.samples
      .filter((row) => row.busId === busId && row.predictedArrivalSimTimeS !== null)
      .map((row) => {
        const actual = analytics.checkpointResults.find(
          (result) => result.busId === busId && result.checkpointKey === row.checkpointKey,
        )?.actualArrivalSimTimeS
        return {
          checkpointKey: row.checkpointKey,
          simTimeS: row.simTimeS,
          errorS: actual === undefined ? null : Number(row.predictedArrivalSimTimeS) - actual,
        }
      })
      .filter((row) => row.errorS !== null),
  }))
})
const compatibleTaskOptions = computed(() => props.tasks.filter((task) => (
  task.sceneId === props.task?.sceneId && task.algoName === props.task?.algoName
)))
const baseParameterMetadata = computed(() => {
  const fromRun = completedRuns.value[0]?.parameterMetadata ?? []
  if (fromRun.length) return fromRun
  return (algorithmManifest.value?.parameterFields ?? []).map((field) => ({
    ...field,
    description: field.description ?? '',
    unit: field.unit ?? '',
    value: field.defaultValue,
  }))
})

const controlCostRows = computed(() => (comparison.value?.runs ?? []).map((run, index) => ({
  run,
  index,
  cost: run.metrics.controlCost ?? {},
})))

const actualTimelineRows = computed(() => (comparison.value?.analytics ?? []).flatMap((analytics, index) => {
  const byCheckpoint = new Map<string, number[]>()
  analytics.checkpointResults.forEach((result) => {
    const values = byCheckpoint.get(result.checkpointKey) ?? []
    values.push(result.actualArrivalSimTimeS)
    byCheckpoint.set(result.checkpointKey, values)
  })
  return [...byCheckpoint].map(([checkpointKey, values]) => ({
    run: analytics.run,
    index,
    checkpointKey,
    actual: values.reduce((sum, value) => sum + value, 0) / values.length,
  }))
}))
const actualTimelineMax = computed(() => Math.max(1, ...actualTimelineRows.value.map((row) => row.actual)))
const comparisonMetricRows = computed(() => {
  const operational = props.task?.algoKey === 'station-priority-control'
    ? [
        { key: 'headwayDeviationS', label: '下游车头时距偏差', unit: 's', direction: 'minimize' as const },
        { key: 'recoveryRate', label: '准点恢复率', unit: '%', direction: 'maximize' as const },
        { key: 'travelTimeS', label: '通行时间', unit: 's', direction: 'minimize' as const },
      ]
    : [
        { key: 'averageSpeedKph', label: 'J11-J12 平均速度', unit: 'km/h', direction: 'maximize' as const },
        { key: 'travelTimeS', label: '区段通行时间', unit: 's', direction: 'minimize' as const },
        { key: 'queueTimeS', label: '排队时间', unit: 's', direction: 'minimize' as const },
        { key: 'laneChangeHitRate', label: '车道诱导命中率', unit: '%', direction: 'maximize' as const },
        { key: 'laneChangeBenefit', label: '平均换道收益', unit: '', direction: 'maximize' as const },
      ]
  return operational.map((metric) => {
    const values = (comparison.value?.runs ?? []).map((run) => Number(run.metrics.outcome?.[metric.key as keyof NonNullable<ControlRunEvaluation['metrics']['outcome']>]))
    const valid = values.filter(Number.isFinite)
    const best = valid.length ? (metric.direction === 'minimize' ? Math.min(...valid) : Math.max(...valid)) : null
    return { ...metric, values, best }
  })
})
const matrixColumns = computed(() => `minmax(170px, 1.3fr) repeat(${Math.max(1, comparison.value?.runs.length ?? 1)}, minmax(120px, 1fr))`)
const previewCheckpointRows = computed(() => {
  const analytics = previewAnalytics.value
  if (!analytics) return []
  const grouped = new Map<string, typeof analytics.samples>()
  analytics.samples.forEach((sample) => {
    const rows = grouped.get(sample.checkpointKey) ?? []
    rows.push(sample)
    grouped.set(sample.checkpointKey, rows)
  })
  return [...grouped].map(([checkpointKey, samples]) => {
    const latest = [...samples].sort((left, right) => right.simTimeS - left.simTimeS)[0]
    return {
      checkpointKey,
      sampleCount: samples.length,
      busCount: new Set(samples.map((sample) => sample.busId)).size,
      latestSimTimeS: latest.simTimeS,
      latestPredictionS: latest.predictedArrivalSimTimeS,
      remainingS: latest.predictedArrivalSimTimeS == null
        ? null
        : Math.max(0, latest.predictedArrivalSimTimeS - latest.simTimeS),
    }
  })
})

function runLabel(run: ControlRunEvaluation) {
  const labels: Record<string, string> = {
    running: '进行中', interrupted: '已中断', stopped: '已停止', error: '失败', cancelled: '已取消',
  }
  const progress = run.status === 'running'
    ? ` · ${run.metrics.completedBusCount ?? 0}/${run.metrics.expectedBusCount ?? run.expectedBusIds.length}`
    : ''
  const suffix = run.complete ? '完整' : `${labels[run.status] ?? run.status}${progress}`
  return `${run.parameterPreset || run.runId.slice(-10)} · ${suffix}`
}

function metricValue(run: ControlRunEvaluation, checkpoint: string) {
  return run.metrics.checkpoints?.find((row) => row.checkpointKey === checkpoint)?.[metricKey.value] ?? null
}

function formatMetric(value: unknown, key = metricKey.value) {
  const number = Number(value)
  if (!Number.isFinite(number)) return '-'
  return key === 'coverage' ? `${(number * 100).toFixed(1)}%` : `${number.toFixed(2)}s`
}

function formatComparisonValue(value: number, unit: string) {
  if (!Number.isFinite(value)) return '-'
  if (unit === '%') return `${(value * 100).toFixed(1)}%`
  return `${value.toFixed(2)}${unit}`
}

function relativeImprovement(value: number, reference: number, direction: 'minimize' | 'maximize') {
  if (!Number.isFinite(value) || !Number.isFinite(reference) || Math.abs(reference) < 1e-9) return '-'
  const ratio = direction === 'minimize' ? (reference - value) / Math.abs(reference) : (value - reference) / Math.abs(reference)
  return `${ratio >= 0 ? '+' : ''}${(ratio * 100).toFixed(1)}%`
}

function referenceMetricValue(values: number[]) {
  const index = comparison.value?.runs.findIndex((run) => run.runId === comparison.value?.referenceRunId) ?? -1
  return values[index]
}

function metricBar(value: unknown) {
  const values = comparison.value?.runs.flatMap((run) => (
    run.metrics.checkpoints?.map((row) => Math.abs(Number(row[metricKey.value] ?? 0))) ?? []
  )) ?? []
  const max = Math.max(1, ...values)
  return `${Math.min(100, Math.abs(Number(value ?? 0)) / max * 100)}%`
}

function colorFor(index: number) {
  return ['#25d0b1', '#f4c45e', '#5ea8ff', '#ff7e8a'][index % 4]
}

async function loadRuns() {
  if (!props.task?.id) {
    runs.value = []
    previewAnalytics.value = null
    return
  }
  loading.value = true
  error.value = ''
  comparison.value = null
  previewAnalytics.value = null
  try {
    algorithmManifest.value = await fetchControlAlgorithmManifest(props.task.algoKey)
    const taskIds = compatibleTaskOptions.value.map((task) => task.id)
    const groups = await Promise.all((taskIds.length ? taskIds : [props.task.id]).map(fetchControlTaskRuns))
    runs.value = groups.flat().sort((left, right) => right.startedAt - left.startedAt)
    const experiments = await fetchControlExperiments(props.task.sceneId ?? 0, props.task.algoKey)
    experiment.value = experiments.find((item) => ['pending', 'running'].includes(item.status)) ?? experiments[0] ?? null
    const defaults = runs.value.filter((run) => run.complete).slice(0, 2).map((run) => run.runId)
    selectedRunIds.value = defaults
    referenceRunId.value = defaults[0] ?? ''
    initializeVariants()
    const livePreview = previewRuns.value.find((run) => run.status === 'running') ?? previewRuns.value[0]
    if (livePreview) await openPreview(livePreview)
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '运行列表读取失败。'
  } finally {
    loading.value = false
  }
}

async function openPreview(run: ControlRunEvaluation) {
  const requestId = ++previewRequestId.value
  previewLoading.value = true
  error.value = ''
  comparison.value = null
  try {
    const analytics = await fetchControlRunAnalytics(run.runId)
    if (requestId === previewRequestId.value) previewAnalytics.value = analytics
  } catch (cause) {
    if (requestId === previewRequestId.value) {
      error.value = cause instanceof Error ? cause.message : '趋势预览读取失败。'
    }
  } finally {
    if (requestId === previewRequestId.value) previewLoading.value = false
  }
}

async function buildComparison() {
  if (selectedRunIds.value.length < 2 || !referenceRunId.value) return
  loading.value = true
  error.value = ''
  try {
    comparison.value = await fetchControlComparison(selectedRunIds.value, referenceRunId.value)
    selectedBusId.value = comparison.value.analytics[0]?.checkpointResults[0]?.busId ?? ''
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '对比生成失败。'
  } finally {
    loading.value = false
  }
}

function toggleRun(runId: string) {
  selectedRunIds.value = selectedRunIds.value.includes(runId)
    ? selectedRunIds.value.filter((id) => id !== runId)
    : [...selectedRunIds.value, runId].slice(-4)
  if (!selectedRunIds.value.includes(referenceRunId.value)) {
    referenceRunId.value = selectedRunIds.value[0] ?? ''
  }
}

function initializeVariants() {
  const defaults = Object.fromEntries(
    (algorithmManifest.value?.parameterFields ?? []).map((field) => [field.key, field.defaultValue ?? 0]),
  )
  const rawValues = {
    ...defaults,
    ...(props.task?.binding?.parameterValues ?? {}),
    ...(completedRuns.value[0]?.parameters ?? {}),
  }
  const values = Object.fromEntries(
    Object.entries(rawValues).filter((entry): entry is [string, string | number] => (
      typeof entry[1] === 'string' || typeof entry[1] === 'number'
    )),
  )
  variantValues.value = [{ ...values }, { ...values }]
  variantLabels.value = ['参考参数', '实验参数']
  variantSourceTaskIds.value = [props.task?.id ?? 0, props.task?.id ?? 0]
  experimentName.value = `${props.task?.typeName ?? '控制'}参数对比`
}

function addVariant() {
  if (variantValues.value.length >= 4) return
  variantValues.value.push({ ...(variantValues.value[0] ?? {}) })
  variantLabels.value.push(`实验参数 ${variantValues.value.length}`)
  variantSourceTaskIds.value.push(props.task?.id ?? 0)
}

function removeVariant(index: number) {
  if (variantValues.value.length <= 2) return
  variantValues.value.splice(index, 1)
  variantLabels.value.splice(index, 1)
  variantSourceTaskIds.value.splice(index, 1)
}

async function submitExperiment() {
  if (!props.task?.id) return
  loading.value = true
  error.value = ''
  try {
    experiment.value = await createControlExperiment({
      name: experimentName.value,
      baseTaskId: props.task.id,
      cyclesPerVariant: experimentCycles.value,
      variants: variantValues.value.map((parameterValues, index) => ({
        label: variantLabels.value[index] || `参数组 ${index + 1}`,
        sourceTaskId: variantSourceTaskIds.value[index] || props.task?.id,
        parameterValues,
      })),
    })
    showExperiment.value = false
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '参数实验创建失败。'
  } finally {
    loading.value = false
  }
}

async function cancelExperiment() {
  if (!experiment.value) return
  loading.value = true
  try {
    experiment.value = await cancelControlExperiment(experiment.value.experimentId)
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '参数实验取消失败。'
  } finally {
    loading.value = false
  }
}

watch(() => props.task?.id, loadRuns)
onMounted(loadRuns)
</script>

<template>
  <section class="comparison-workbench">
    <header class="comparison-head">
      <div>
        <strong>参数实验与运行对比</strong>
        <span>完整 cycle 才参与正式排名；未完成运行仅供趋势预览。</span>
      </div>
      <div class="comparison-actions">
        <button type="button" :disabled="loading" @click="loadRuns">刷新</button>
        <button type="button" :disabled="!task" @click="showExperiment = !showExperiment">新建参数实验</button>
      </div>
    </header>

    <p v-if="error" class="comparison-error">{{ error }}</p>
    <p v-if="experiment" class="experiment-status">
      <strong>{{ experiment.name }}</strong>
      <span>{{ experiment.message }}</span>
      <button v-if="['pending', 'running'].includes(experiment.status)" type="button" @click="cancelExperiment">取消实验</button>
    </p>

    <div v-if="showExperiment" class="experiment-editor">
      <div class="experiment-editor-head">
        <label>实验名称<input v-model="experimentName"></label>
        <label>每组完整轮次
          <select v-model.number="experimentCycles"><option :value="1">1 轮</option><option :value="3">3 轮均值</option></select>
        </label>
        <button type="button" :disabled="variantValues.length >= 4" @click="addVariant">增加参数组</button>
      </div>
      <div class="variant-grid">
        <article v-for="(values, index) in variantValues" :key="index" class="variant-editor">
          <div><input v-model="variantLabels[index]" aria-label="参数组名称"><button type="button" :disabled="variantValues.length <= 2" @click="removeVariant(index)">移除</button></div>
          <label>
            <span>来源任务</span>
            <select v-model.number="variantSourceTaskIds[index]">
              <option v-for="option in compatibleTaskOptions" :key="option.id" :value="option.id">任务 {{ option.id }} · {{ option.algoName }}</option>
            </select>
          </label>
          <label v-for="field in baseParameterMetadata" :key="field.key">
            <span :title="field.description">{{ field.label }} <small>{{ field.unit }}</small></span>
            <input v-model.number="values[field.key]" type="number" :min="field.min" :max="field.max" :step="field.step || 1">
          </label>
        </article>
      </div>
      <footer><button type="button" @click="showExperiment = false">取消</button><button type="button" :disabled="loading" @click="submitExperiment">排入下一自然 cycle</button></footer>
    </div>

    <div class="comparison-layout">
      <aside class="run-selector">
        <div class="aside-title"><strong>历史完整运行</strong><span>{{ completedRuns.length }} 轮</span></div>
        <button
          v-for="run in completedRuns"
          :key="run.runId"
          type="button"
          class="run-option"
          :class="{ selected: selectedRunIds.includes(run.runId) }"
          @click="toggleRun(run.runId)"
        >
          <span>{{ runLabel(run) }}</span><small>{{ run.algorithmVersion }} · {{ new Date(run.startedAt).toLocaleString() }}</small>
        </button>
        <div v-if="previewRuns.length" class="aside-title preview"><strong>趋势预览</strong><span>不排名</span></div>
        <button
          v-for="run in previewRuns.slice(0, 5)"
          :key="run.runId"
          type="button"
          class="run-preview"
          :class="{ selected: previewAnalytics?.run.runId === run.runId }"
          @click="openPreview(run)"
        >
          <span>{{ runLabel(run) }}</span><small>{{ new Date(run.startedAt).toLocaleString() }}</small>
        </button>
        <label class="reference-select">参考运行
          <select v-model="referenceRunId"><option v-for="run in selectedRuns" :key="run.runId" :value="run.runId">{{ runLabel(run) }}</option></select>
        </label>
        <button class="compare-button" type="button" :disabled="selectedRunIds.length < 2 || loading" @click="buildComparison">生成正式对比</button>
      </aside>

      <main class="comparison-main">
        <section v-if="!comparison && previewAnalytics" class="comparison-section preview-panel">
          <header>
            <div>
              <strong>当前运行 ETA 趋势</strong>
              <span>{{ previewAnalytics.run.etaSource === 'platform-evaluator' ? '平台独立评价，不参与算法决策' : '算法原生 ETA' }}</span>
            </div>
            <b>{{ previewLoading ? '刷新中' : `仿真 ${Math.max(0, ...previewAnalytics.samples.map((row) => row.simTimeS)).toFixed(1)}s` }}</b>
          </header>
          <div class="preview-summary">
            <article><span>ETA 样本</span><strong>{{ previewAnalytics.samples.length }}</strong></article>
            <article><span>已锁定 checkpoint</span><strong>{{ previewAnalytics.checkpointResults.length }}</strong></article>
            <article><span>涉及公交</span><strong>{{ new Set(previewAnalytics.samples.map((row) => row.busId)).size }}</strong></article>
            <article><span>运行状态</span><strong>{{ runLabel(previewAnalytics.run).split(' · ').slice(-1)[0] }}</strong></article>
          </div>
          <div v-if="previewCheckpointRows.length" class="preview-checkpoints">
            <article v-for="row in previewCheckpointRows" :key="row.checkpointKey">
              <div><strong>{{ checkpointLabelMap.get(row.checkpointKey) || row.checkpointKey }}</strong><span>{{ row.busCount }} 辆 · {{ row.sampleCount }} 次预测</span></div>
              <b>{{ row.remainingS == null ? '-' : `最新预计还需 ${row.remainingS.toFixed(1)}s` }}</b>
              <i><span :style="{ width: `${Math.min(100, Math.max(3, row.sampleCount * 4))}%` }"></span></i>
            </article>
          </div>
          <div v-else class="preview-waiting">目标公交尚未进入首个评价 checkpoint，运行继续后会自动出现 ETA 趋势。</div>
        </section>

        <div v-else-if="!comparison" class="comparison-empty">
          <strong>{{ loading ? '正在读取评价数据' : '选择 2-4 个完整运行' }}</strong>
          <span>运行必须属于同场景、同算法版本、同 SUMO 指纹和同 checkpoint 定义。</span>
        </div>

        <template v-else>
          <section class="comparison-section parameter-matrix">
            <header><strong>参数差异矩阵</strong><span>运行开始时固化，不受后续任务编辑影响</span></header>
            <div class="matrix-table">
              <div class="matrix-row matrix-header" :style="{ gridTemplateColumns: matrixColumns }"><b>参数</b><b v-for="run in comparison.runs" :key="run.runId">{{ run.parameterPreset || run.runId.slice(-8) }}</b></div>
              <div v-for="key in parameterKeys" :key="key" class="matrix-row" :style="{ gridTemplateColumns: matrixColumns }">
                <span>{{ parameterLabels.get(key) || key }}</span>
                <span v-for="run in comparison.runs" :key="run.runId" :class="{ changed: run.parameters[key] !== comparison.runs[0]?.parameters[key] }">{{ run.parameters[key] ?? '-' }}</span>
              </div>
            </div>
          </section>

          <section class="comparison-section metric-heatmap">
            <header><strong>参数组 × 业务指标</strong><span>绿色标记本项最优；变化值均相对用户指定参考组</span></header>
            <div class="heat-table">
              <div class="heat-row heat-header" :style="{ gridTemplateColumns: matrixColumns }">
                <b>指标</b>
                <b v-for="run in comparison.runs" :key="run.runId">{{ run.parameterPreset || run.runId.slice(-8) }}</b>
              </div>
              <div v-for="row in comparisonMetricRows" :key="row.key" class="heat-row" :style="{ gridTemplateColumns: matrixColumns }">
                <span>{{ row.label }}</span>
                <span
                  v-for="(value, index) in row.values"
                  :key="comparison.runs[index].runId"
                  :class="{ best: row.best !== null && value === row.best, reference: comparison.runs[index].runId === comparison.referenceRunId }"
                >
                  <strong>{{ formatComparisonValue(value, row.unit) }}</strong>
                  <small>{{ comparison.runs[index].runId === comparison.referenceRunId ? '参考' : relativeImprovement(value, referenceMetricValue(row.values), row.direction) }}</small>
                </span>
              </div>
            </div>
          </section>

          <section class="comparison-section eta-chart">
            <header>
              <div><strong>Checkpoint ETA 精度</strong><span>{{ comparison.runs[0]?.etaSource === 'platform-evaluator' ? '平台独立评价，不参与算法决策' : '算法原生 ETA' }}</span></div>
              <select v-model="metricKey"><option value="maeS">MAE</option><option value="p90AbsErrorS">P90</option><option value="biasS">平均偏差</option><option value="coverage">覆盖率</option></select>
            </header>
            <div class="checkpoint-chart">
              <article v-for="checkpoint in checkpointLabels" :key="checkpoint">
                <strong>{{ checkpointLabelMap.get(checkpoint) || checkpoint }}</strong>
                <div v-for="(run, index) in comparison.runs" :key="run.runId" class="metric-bar-row">
                  <span>{{ run.parameterPreset || `参数组 ${index + 1}` }}</span>
                  <i :style="{ width: metricBar(metricValue(run, checkpoint)), background: colorFor(index) }"></i>
                  <b>{{ formatMetric(metricValue(run, checkpoint)) }}</b>
                </div>
              </article>
            </div>
          </section>

          <section class="comparison-section timeline-chart">
            <header><strong>Checkpoint 实际通过时间轴</strong><span>按公交平均实际通过时刻，对齐比较各参数组推进节奏</span></header>
            <div class="timeline-list">
              <div v-for="row in actualTimelineRows" :key="`${row.run.runId}-${row.checkpointKey}`" class="timeline-row">
                <span>{{ checkpointLabelMap.get(row.checkpointKey) || row.checkpointKey }}</span>
                <i :style="{ width: `${Math.max(2, row.actual / actualTimelineMax * 100)}%`, background: colorFor(row.index) }"></i>
                <b>{{ row.actual.toFixed(1) }}s</b>
              </div>
            </div>
          </section>

          <section class="comparison-section control-cost-chart">
            <header><strong>控制成本</strong><span>命令、接受率与实际绿延分别呈现，不生成综合分数</span></header>
            <div class="cost-table">
              <article v-for="item in controlCostRows" :key="item.run.runId">
                <h4><i :style="{ background: colorFor(item.index) }"></i>{{ item.run.parameterPreset || item.run.runId.slice(-8) }}</h4>
                <dl>
                  <div><dt>实际命令</dt><dd>{{ item.cost.commandCount ?? 0 }}</dd></div>
                  <div><dt>接受率</dt><dd>{{ item.cost.acceptanceRate == null ? '-' : `${(item.cost.acceptanceRate * 100).toFixed(1)}%` }}</dd></div>
                  <div><dt>绿延总量</dt><dd>{{ Number(item.cost.greenExtensionTotalS ?? 0).toFixed(1) }}s</dd></div>
                  <div><dt>速度引导</dt><dd>{{ item.cost.speedGuidance ?? 0 }}</dd></div>
                  <div><dt>驻站等待</dt><dd>{{ item.cost.stationHold ?? 0 }}</dd></div>
                  <div><dt>车道诱导</dt><dd>{{ item.cost.laneChange ?? 0 }}</dd></div>
                </dl>
              </article>
            </div>
          </section>

          <section class="comparison-section convergence-chart">
            <header>
              <div><strong>单车 ETA 收敛</strong><span>误差趋近 0 表示预测逐步收敛到实际通过时刻</span></div>
              <select v-model="selectedBusId"><option v-for="busId in busOptions" :key="busId" :value="busId">{{ busId }}</option></select>
            </header>
            <div class="convergence-lines">
              <div class="zero-line"></div>
              <div v-for="(series, index) in selectedBusSeries" :key="series.run.runId" class="series-block">
                <strong :style="{ color: colorFor(index) }">{{ series.run.parameterPreset || series.run.runId.slice(-8) }}</strong>
                <span v-for="point in series.points.slice(-20)" :key="`${point.checkpointKey}-${point.simTimeS}`" :title="`${point.checkpointKey} · 仿真 ${point.simTimeS}s`" :style="{ height: `${Math.min(90, Math.abs(Number(point.errorS))) + 4}px`, background: colorFor(index) }"></span>
              </div>
            </div>
          </section>

          <section class="comparison-section evidence-grid">
            <header><strong>运行证据与控制成本</strong><span>不合并为不透明综合分数</span></header>
            <article v-for="(analytics, index) in comparison.analytics" :key="analytics.run.runId">
              <h4><i :style="{ background: colorFor(index) }"></i>{{ analytics.run.parameterPreset || analytics.run.runId.slice(-8) }}</h4>
              <dl>
                <div><dt>完整公交</dt><dd>{{ analytics.run.metrics.completedBusCount }}/{{ analytics.run.metrics.expectedBusCount }}</dd></div>
                <div><dt>ETA 样本</dt><dd>{{ analytics.samples.length }}</dd></div>
                <div><dt>Checkpoint</dt><dd>{{ analytics.checkpointResults.length }}</dd></div>
                <div><dt>仿真时长</dt><dd>{{ analytics.run.simTimeS.toFixed(1) }}s</dd></div>
              </dl>
            </article>
          </section>
        </template>
      </main>
    </div>
  </section>
</template>

<style scoped>
.comparison-workbench { height: 100%; min-height: 0; display: flex; flex-direction: column; gap: 10px; padding: 10px; color: #dcebf3; background: #061723; overflow: hidden; }
.comparison-head, .comparison-section > header, .experiment-editor-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.comparison-head { padding: 10px 12px; border: 1px solid #19536b; background: #092536; }
.comparison-head > div:first-child, .comparison-section header > div { display: flex; align-items: baseline; gap: 10px; }
.comparison-head strong { color: #fff; font-size: 14px; }.comparison-head span, header span { color: #7ea9ba; font-size: 11px; }
button, select, input { min-height: 28px; border: 1px solid #23627c; border-radius: 3px; color: #dcebf3; background: #0b2b3d; }
button { padding: 0 10px; cursor: pointer; } button:disabled { cursor: not-allowed; opacity: .45; }.comparison-actions { display: flex; gap: 6px; }
.comparison-layout { flex: 1; min-height: 0; display: grid; grid-template-columns: minmax(220px, 260px) 1fr; gap: 10px; }
.run-selector { min-height: 0; overflow: auto; padding: 8px; border: 1px solid #17465b; background: #071e2c; }
.aside-title { display: flex; justify-content: space-between; padding: 7px 4px; color: #9ddbe8; }.aside-title.preview { margin-top: 8px; border-top: 1px solid #17465b; }
.run-option { width: 100%; height: auto; padding: 8px; margin-bottom: 6px; text-align: left; display: flex; flex-direction: column; gap: 4px; }.run-option.selected { border-color: #28c9d8; background: #0c4157; }.run-option small, .run-preview { color: #759cac; font-size: 10px; }.run-preview { width: 100%; height: auto; margin-bottom: 5px; padding: 7px; display: flex; flex-direction: column; align-items: flex-start; gap: 3px; text-align: left; }.run-preview.selected { color: #d8f8ff; border-color: #28c9d8; background: #0b3548; }.run-preview small { color: #658b9b; }
.reference-select { display: grid; gap: 5px; margin-top: 12px; font-size: 11px; }.compare-button { width: 100%; margin-top: 8px; color: #00181f; font-weight: 700; background: #36c8d8; }
.comparison-main { min-width: 0; min-height: 0; overflow: auto; display: grid; align-content: start; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
.comparison-empty { grid-column: 1 / -1; min-height: 260px; display: grid; place-content: center; gap: 8px; text-align: center; border: 1px dashed #275568; color: #78a4b6; }.comparison-empty strong { color: #dcebf3; }
.comparison-section { min-width: 0; border: 1px solid #1b5268; background: #092332; }.comparison-section > header { min-height: 38px; padding: 0 10px; border-bottom: 1px solid #1b5268; background: #0c3042; }
.preview-panel { grid-column: 1 / -1; }.preview-panel > header b { color: #8fbbc9; font-size: 10px; }.preview-summary { display: grid; grid-template-columns: repeat(4, minmax(120px, 1fr)); gap: 8px; padding: 10px; }.preview-summary article { padding: 10px; border-left: 3px solid #25b7c9; background: #071d2a; }.preview-summary span { display: block; color: #769eae; font-size: 10px; }.preview-summary strong { display: block; margin-top: 4px; color: #effbff; font-size: 17px; }.preview-checkpoints { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 8px; padding: 0 10px 10px; }.preview-checkpoints article { padding: 9px; background: #061b28; }.preview-checkpoints article > div { display: flex; justify-content: space-between; gap: 8px; }.preview-checkpoints span, .preview-checkpoints b { color: #759cab; font-size: 10px; }.preview-checkpoints b { display: block; margin: 7px 0; color: #b9e8ef; }.preview-checkpoints i { display: block; height: 5px; background: #123443; }.preview-checkpoints i span { display: block; height: 100%; background: #29c9b0; }.preview-waiting { padding: 28px; text-align: center; color: #789dab; }
.parameter-matrix, .metric-heatmap, .eta-chart { grid-column: 1 / -1; }.matrix-table, .heat-table { overflow: auto; }.matrix-row, .heat-row { display: grid; grid-template-columns: minmax(170px, 1.3fr) repeat(4, minmax(120px, 1fr)); border-bottom: 1px solid #133c4d; }.matrix-row > *, .heat-row > * { padding: 7px 9px; border-right: 1px solid #133c4d; }.matrix-header, .heat-header { color: #9ad8e5; background: #061b28; }.matrix-row .changed { color: #ffd16d; background: #3c3218; }.heat-row > span:not(:first-child) { display: flex; justify-content: space-between; gap: 6px; }.heat-row .best { color: #b9f4dc; background: #123e35; }.heat-row .reference { box-shadow: inset 0 0 0 1px #3f8399; }.heat-row small { color: #82a9b8; }
.checkpoint-chart { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 8px; padding: 10px; }.checkpoint-chart article { padding: 8px; background: #061b28; }.checkpoint-chart article > strong { display: block; margin-bottom: 7px; color: #a8dce8; }.metric-bar-row { display: grid; grid-template-columns: 100px 1fr 58px; align-items: center; gap: 7px; min-height: 24px; font-size: 10px; }.metric-bar-row i { display: block; min-width: 2px; height: 8px; }.metric-bar-row b { text-align: right; }
.timeline-list { padding: 10px; display: grid; gap: 6px; background: #061b28; }.timeline-row { display: grid; grid-template-columns: 120px 1fr 58px; align-items: center; gap: 8px; font-size: 10px; }.timeline-row i { display: block; min-width: 2px; max-width: 100%; height: 7px; }.timeline-row b { text-align: right; }
.cost-table { padding: 8px; display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 8px; }.cost-table article { padding: 8px; background: #061b28; }.cost-table h4 { margin: 0 0 8px; display: flex; align-items: center; gap: 6px; }.cost-table h4 i { width: 8px; height: 8px; }.cost-table dl { margin: 0; display: grid; grid-template-columns: repeat(3, 1fr); gap: 5px; }.cost-table dl div { padding: 6px; background: #0a2b3d; }.cost-table dt { color: #7199aa; font-size: 9px; }.cost-table dd { margin: 2px 0 0; font-weight: 700; }
.convergence-lines { position: relative; min-height: 220px; padding: 14px; display: flex; align-items: flex-end; gap: 18px; overflow: auto; background: #061b28; }.zero-line { position: absolute; left: 10px; right: 10px; bottom: 28px; border-top: 1px dashed #6c8c99; }.series-block { z-index: 1; min-width: 220px; display: flex; align-items: flex-end; gap: 3px; }.series-block strong { align-self: flex-start; width: 80px; font-size: 10px; }.series-block span { display: block; width: 5px; opacity: .8; }
.evidence-grid { padding-bottom: 8px; }.evidence-grid > article { margin: 8px; padding: 8px; background: #061b28; }.evidence-grid h4 { margin: 0 0 8px; display: flex; gap: 6px; align-items: center; }.evidence-grid h4 i { width: 8px; height: 8px; }.evidence-grid dl { display: grid; grid-template-columns: repeat(2, 1fr); gap: 5px; margin: 0; }.evidence-grid dl div { padding: 6px; background: #0a2b3d; }.evidence-grid dt { color: #7199aa; font-size: 10px; }.evidence-grid dd { margin: 2px 0 0; font-weight: 700; }
.experiment-editor { padding: 10px; border: 1px solid #2b7189; background: #082536; max-height: 55vh; overflow: auto; }.experiment-editor-head label { display: flex; align-items: center; gap: 6px; }.variant-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(250px, 1fr)); gap: 8px; margin-top: 9px; }.variant-editor { padding: 8px; border: 1px solid #194e63; background: #061b28; }.variant-editor > div { display: flex; gap: 5px; margin-bottom: 7px; }.variant-editor > div input { flex: 1; }.variant-editor label { display: grid; grid-template-columns: 1fr 120px; align-items: center; gap: 8px; min-height: 31px; font-size: 11px; }.variant-editor small { color: #7097a8; }.variant-editor input, .variant-editor select { width: 100%; min-width: 0; box-sizing: border-box; }.experiment-editor footer { display: flex; justify-content: flex-end; gap: 6px; margin-top: 9px; }
.comparison-error, .experiment-status { margin: 0; padding: 8px 10px; border: 1px solid #7e4d37; background: #3e241c; color: #ffd0b3; }.experiment-status { display: flex; gap: 10px; align-items: center; border-color: #356b62; background: #173a35; color: #bce8da; }.experiment-status button { margin-left: auto; }
@media (max-width: 1000px) { .comparison-layout { grid-template-columns: 1fr; overflow: auto; }.run-selector { max-height: 260px; }.comparison-main { overflow: visible; grid-template-columns: 1fr; }.comparison-section { grid-column: 1; } }
</style>
