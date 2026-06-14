<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted } from 'vue'
import { storeToRefs } from 'pinia'
import AppHeader from './components/AppHeader.vue'
import ActionModal from './modules/workspace/ActionModal.vue'
import ScenePage from './pages/ScenePage.vue'
import SensePage from './pages/SensePage.vue'
import ControlPage from './pages/ControlPage.vue'
import AlgoPage from './pages/AlgoPage.vue'
import { useMonitorStore } from './stores/monitor'

const store = useMonitorStore()
const { uiNotice, workspaceError, workspaceReady } = storeToRefs(store)

const pageMap = {
  scene: ScenePage,
  sense: SensePage,
  control: ControlPage,
  algo: AlgoPage,
} as const

const currentPage = computed(() => pageMap[store.activeTab])

onMounted(() => {
  void store.initWorkspace()
  store.startClock()
})

onBeforeUnmount(() => {
  store.stopClock()
})
</script>

<template>
  <div class="shell">
    <AppHeader />
    <div v-if="!workspaceReady" class="workspace-banner">正在加载展示工作区…</div>
    <div v-else-if="workspaceError" class="workspace-banner error">{{ workspaceError }}</div>
    <component :is="currentPage" />
    <ActionModal />
    <button
      v-if="uiNotice"
      class="app-notice"
      :class="uiNotice.tone"
      type="button"
      @click="store.clearNotice"
    >
      {{ uiNotice.message }}
    </button>
  </div>
</template>
