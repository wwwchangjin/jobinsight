<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { RouterLink, RouterView } from 'vue-router'
import { api } from './api'
import type { Health } from './types'

const health = ref<Health | null>(null)
const offline = ref(false)
onMounted(async () => {
  try { health.value = await api.health() } catch { offline.value = true }
})
</script>

<template>
  <div class="app-shell">
    <header class="topbar">
      <RouterLink to="/" class="brand">
        <span class="brand-mark">JI</span>
        <span><strong>JobInsight</strong><small>招聘数据洞察</small></span>
      </RouterLink>
      <nav aria-label="主导航">
        <RouterLink to="/">数据概览</RouterLink>
        <RouterLink to="/jobs">岗位库</RouterLink>
        <RouterLink to="/career-advice">就业建议</RouterLink>
      </nav>
      <div :class="['api-state', { offline }]">
        <span></span>{{ offline ? 'API 未连接' : health?.is_demo ? '演示数据' : 'API 已连接' }}
      </div>
    </header>
    <main><RouterView /></main>
    <footer>
      <span>JobInsight 2.0 · 数据从 SQLite API 实时查询</span>
      <span>尊重来源许可与岗位文本处理边界</span>
    </footer>
  </div>
</template>
