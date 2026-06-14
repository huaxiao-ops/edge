<script setup lang="ts">
import MonitorShell from '../../components/MonitorShell.vue'
</script>

<template>
  <MonitorShell page-key="algo" left-cap="算法" right-cap="接入">
    <template #stage>
      <div class="monitor-stage algo-stage">
        <div class="algo-stage-head">
          <span class="algo-domain-pill">E-computer</span>
          <strong>算法模块</strong>
          <span class="algo-stage-note">算法注册、版本、能力和执行接口会在这里统一管理。</span>
          <div class="algo-stage-badges">
            <span>当前状态 待接入</span>
            <span>执行服务 未配置</span>
          </div>
        </div>

        <div class="algo-empty-stage">
          <strong>暂无算法内容</strong>
          <span>平台先保留算法模块入口，当前版本不展示算法库和执行结果。</span>
        </div>

        <div class="stage-footer">
          <span>模块 E-computer</span>
          <span>接口已预留</span>
          <span>服务待接入</span>
        </div>
      </div>
    </template>

    <template #left>
      <div class="section-card">
        <div class="section-title">模块边界</div>
        <div class="info-list">
          <div class="info-item">
            <strong>算法注册</strong>
            <span>维护算法类型、版本和输入输出能力。</span>
          </div>
          <div class="info-item">
            <strong>执行接口</strong>
            <span>为感知和控制任务提供统一调用入口。</span>
          </div>
        </div>
      </div>
    </template>

    <template #right>
      <div class="section-card">
        <div class="section-title">接入状态</div>
        <div class="metric-grid-compact">
          <div class="metric-chip">
            <strong>0</strong>
            <span>在线服务</span>
          </div>
          <div class="metric-chip">
            <strong>待接入</strong>
            <span>执行状态</span>
          </div>
        </div>
      </div>
    </template>
  </MonitorShell>
</template>
