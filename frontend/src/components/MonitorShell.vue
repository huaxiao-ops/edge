<script setup lang="ts">
import { computed } from 'vue'
import { useMonitorStore } from '../stores/monitor'
import type { SideKey, TabKey } from '../data/monitorData'

const props = defineProps<{
  pageKey: TabKey
  leftCap: string
  rightCap: string
  hideRight?: boolean
}>()

const store = useMonitorStore()

const sideState = computed(() => store.collapsed[props.pageKey])

const pageClasses = computed(() => ({
  [`monitor-page-${props.pageKey}`]: true,
  'left-collapsed': sideState.value.left,
  'right-collapsed': sideState.value.right,
  'right-hidden': !!props.hideRight,
}))

function toggle(side: SideKey) {
  store.toggleSide(props.pageKey, side)
}

function getIcon(side: SideKey) {
  const collapsed = sideState.value[side]
  if (side === 'left') {
    return collapsed ? '›' : '‹'
  }
  return collapsed ? '‹' : '›'
}

function getLabel(side: SideKey) {
  const collapsed = sideState.value[side]
  const sideLabel = side === 'left' ? '左侧' : '右侧'
  return `${collapsed ? '展开' : '收起'}${sideLabel}面板`
}
</script>

<template>
  <div class="page monitor-page active" :class="pageClasses" :data-page="pageKey">
    <section class="monitor-stage-shell">
      <slot name="stage" />
    </section>

    <section class="monitor-float" data-side="left">
      <button
        class="side-toggle"
        type="button"
        :aria-expanded="!sideState.left"
        :aria-label="getLabel('left')"
        @click="toggle('left')"
      >
        <span class="side-toggle-icon">{{ getIcon('left') }}</span>
      </button>
      <div class="monitor-cap">{{ leftCap }}</div>
      <div class="side-rail-label">{{ leftCap }}</div>
      <div class="monitor-scroll">
        <slot name="left" />
      </div>
    </section>

    <section v-if="!hideRight" class="monitor-float" data-side="right">
      <button
        class="side-toggle"
        type="button"
        :aria-expanded="!sideState.right"
        :aria-label="getLabel('right')"
        @click="toggle('right')"
      >
        <span class="side-toggle-icon">{{ getIcon('right') }}</span>
      </button>
      <div class="monitor-cap">{{ rightCap }}</div>
      <div class="side-rail-label">{{ rightCap }}</div>
      <div class="monitor-scroll">
        <slot name="right" />
      </div>
    </section>
  </div>
</template>
