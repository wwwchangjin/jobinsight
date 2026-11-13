<script setup lang="ts">
defineProps<{ datasetType: string; isDemo: boolean }>()
</script>

<template>
  <div :class="['dataset-notice', { demo: isDemo }]">
    <span class="notice-dot"></span>
    <div>
      <strong>{{ isDemo ? '合成演示数据' : '真实招聘数据（本地展示）' }}</strong>
      <p v-if="isDemo">当前页面仅用于验证系统能力，不代表真实就业市场。</p>
      <p v-else>当前数据集标识：{{ datasetType }}。统计描述当前本地样本，不代表整体招聘市场。</p>
    </div>
  </div>
</template>
