<script setup lang="ts">
import { computed } from 'vue'
import { useMonitorStore } from '../stores/monitor'
import { getMonitorApiBaseUrl } from '../lib/workspaceApi'

const store = useMonitorStore()
const backendLabel = computed(() => (store.workspaceMode === 'local' ? '本地持久化' : getMonitorApiBaseUrl() || '同源 API'))
const workspaceStatus = computed(() => {
  if (!store.workspaceReady) return '工作区加载中'
  if (store.workspaceSaving) return '正在保存'
  if (store.workspaceMode === 'local') return '本地工作区'
  if (store.workspaceError) return '保存通道异常'
  return '工作区已连接'
})

function onSearch(event: Event) {
  const target = event.target as HTMLInputElement
  store.setQuery(target.value)
}
</script>

<template>
  <header class="header">
    <div class="nav-wrap">
      <nav class="nav">
        <button
          v-for="tab in store.navTabs"
          :key="tab.key"
          class="nav-btn"
          :class="{ active: store.activeTab === tab.key }"
          type="button"
          @click="store.setActiveTab(tab.key)"
        >
          <span class="tab-num">{{ tab.order }}</span>
          <span class="tab-text">
            <span class="tab-main">{{ tab.label }}</span>
            <span class="tab-sub">{{ tab.sub }}</span>
          </span>
        </button>
      </nav>
    </div>
    <h1>边缘交通节点车路协同控制平台</h1>
    <div
      class="workspace-status"
      :class="{ saving: store.workspaceSaving, error: !!store.workspaceError && store.workspaceMode !== 'local' }"
    >
      {{ workspaceStatus }}
    </div>
    <div class="backend-status">{{ backendLabel }}</div>
    <div class="search-wrap" aria-label="search">
      <span class="search-icon" aria-hidden="true"></span>
      <input
        class="search-input"
        type="search"
        :value="store.query"
        placeholder="搜索场景 / 设备 / 任务…"
        @input="onSearch"
      />
    </div>
  </header>
</template>
