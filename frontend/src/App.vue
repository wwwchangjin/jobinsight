<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { RouterLink, RouterView, useRoute, useRouter } from 'vue-router'
import AiSettings from './components/AiSettings.vue'
import { configureAI } from './aiSession'
import { browserMode } from './browserApi'
import { api } from './api'
import type { Health } from './types'
import Glyph from './components/Glyph.vue'
import { authState, clearSession } from './auth'

const router = useRouter()
const route = useRoute()
const open = ref(false)
const searchText = ref('')
function searchJobs() {
  const search = searchText.value.trim()
  void router.push({name:'jobs', query:search ? {search} : {}})
  searchText.value = ''
}
const health = ref<Health | null>(null)
const offline = ref(false)
const navigation = [
  {
    label: '探索市场',
    links: [
      { to: '/', name: '数据概览', icon: 'grid' },
      { to: '/jobs', name: '岗位库', icon: 'job' },
      { to: '/skills', name: '技能关联', icon: 'graph' },
      { to: '/ask', name: '岗位问答', icon: 'chat' },
    ],
  },
  {
    label: '我的求职',
    links: [
      { to: '/resume', name: '简历匹配', icon: 'resume' },
      { to: '/career-advice', name: '就业建议', icon: 'spark' },
      { to: '/assessments', name: '技能评估', icon: 'audit' },
      { to: '/career-plans', name: '学习计划', icon: 'book' },
      { to: '/profile', name: '个人档案', icon: 'user' },
    ],
  },
  {
    label: '数据工程',
    links: [
      { to: '/lab', name: '采集实验室', icon: 'flask' },
      { to: '/quality', name: '数据质量', icon: 'stack' },
    ],
  },
]
const group = computed(() => navigation.find((g) => g.links.some(active)))
const title = computed(() => {
  if (route.name === 'job-detail') return '岗位详情'
  if (route.name === 'register') return '注册'
  if (route.name === 'login') return '登录'
  return group.value?.links.find(active)?.name || 'JobInsight'
})
function active(link: { to: string }) {
  return link.to === route.path || (link.to === '/jobs' && route.name === 'job-detail')
}
watch(
  () => route.fullPath,
  () => {
    open.value = false
    document.title = title.value + ' · JobInsight'
  },
  { immediate: true },
)
function focusMain() {
  document.getElementById('main')?.focus()
}
function expired() {
  configureAI()
  clearSession()
  void router.replace({ name: 'login', query: { redirect: router.currentRoute.value.fullPath } })
}
async function logout() {
  configureAI()
  try {
    await api.auth.logout()
  } catch {
    /* Even offline, clear local data. */
  }
  clearSession()
  await router.push('/')
}
async function check() {
  try {
    health.value = await api.health()
    offline.value = false
  } catch {
    offline.value = true
  }
}
function escape(event: KeyboardEvent) {
  if (event.key === 'Escape') open.value = false
}
onMounted(() => {
  window.addEventListener('jobinsight:unauthorized', expired)
  window.addEventListener('keydown', escape)
  void check()
})
onUnmounted(() => {
  window.removeEventListener('jobinsight:unauthorized', expired)
  window.removeEventListener('keydown', escape)
})
</script>

<template>
  <a class="skip-link" href="#main" @click.prevent="focusMain">跳转至主要内容</a>
  <div class="shell" :class="{ expanded: open }">
    <button v-if="open" class="nav-shade" aria-label="关闭菜单" @click="open = false"></button>
    <aside class="sidebar" id="sidebar">
      <RouterLink to="/" class="ji-brand">
        <svg width="34" height="34" viewBox="0 0 36 36" aria-hidden="true">
          <rect width="36" height="36" rx="10" fill="#17243d" />
          <path stroke="#fff" stroke-linecap="round" stroke-width="4" d="M9 23v-5m8 7V12m8 9v-4" />
          <circle cx="25" cy="9.5" r="2.6" fill="#f28652" /></svg
        >JobInsight
      </RouterLink>
      <nav class="ji-nav" aria-label="主导航">
        <div v-for="g in navigation" :key="g.label">
          <h2>{{ g.label }}</h2>
          <RouterLink
            v-for="item in g.links"
            :key="item.to"
            :to="item.to"
            :class="{ current: active(item) }"
            @click="open = false"
          >
            <Glyph :name="item.icon" :size="18" /><span>{{ item.name }}</span>
          </RouterLink>
        </div>
      </nav>
      <div class="side-bottom">
        <RouterLink v-if="authState.user" to="/profile" class="user-summary">
          <span>{{ authState.user.displayName.slice(0, 1) }}</span>
          <b>{{ authState.user.displayName }}</b
          ><Glyph name="right" :size="14" />
        </RouterLink>
        <div v-else class="side-label"><Glyph name="protect" :size="16" />{{ browserMode ? '记录仅保留在本标签页' : '个人数据独立保存' }}</div>
      </div>
    </aside>
    <div class="shell-body">
      <div class="ji-top">
        <div class="ji-crumb">
          <button
            class="menu-btn"
            :aria-expanded="open"
            aria-controls="sidebar"
            aria-label="打开菜单"
            @click="open = true"
          >
            <Glyph name="menu" :size="21" />
          </button>
          <span>{{ group?.label || '账号' }}</span>
          <Glyph name="right" :size="14" /><strong>{{ title }}</strong>
        </div>
        <form class="nav-search" role="search" @submit.prevent="searchJobs">
          <Glyph name="search" :size="17" />
          <input v-model="searchText" type="search" maxlength="100" placeholder="搜索岗位、公司或技能" aria-label="搜索岗位、公司或技能" />
        </form>
        <div class="ji-account">
          <AiSettings v-if="browserMode" />
          <button
            class="health-light"
            :class="{ warn: offline, demo: health?.is_demo }"
            @click="check"
            title="点击刷新服务状态"
          >
            <i></i
            >{{ offline ? '连接失败 · 重试' : !health ? '连接中' : health.is_demo ? '合成数据' : health.database === 'classroom.db' ? '课堂数据' : '本地数据' }}
          </button>
          <template v-if="authState.user">
            <RouterLink class="name-link" to="/profile">{{ authState.user.displayName }}</RouterLink>
            <button class="ji-link" @click="logout"><Glyph name="exit" :size="15" />退出</button>
          </template>
          <template v-else>
            <RouterLink class="name-link" to="/login">登录</RouterLink>
            <RouterLink to="/register" class="ji-btn primary">注册</RouterLink>
          </template>
        </div>
      </div>
      <main id="main" tabindex="-1">
        <p v-if="health?.database === 'classroom.db' && !browserMode" class="ji-hint">
          仅供课堂展示 · 数据来自 BOSS 直聘岗位摘要和北京市公共数据开放平台 2025 年快照。请使用示例简历和测试账号，勿提交个人信息或密钥。
        </p>
        <p v-else-if="!browserMode && health?.sources?.includes('beijing_open_20251201') && ['/', '/quality', '/jobs', '/ask'].includes(route.path) && !route.query.origin"
          class="ji-hint">
          样本含北京市公共数据开放平台 2025 年历史招聘记录，统计结果不代表当前在招情况。
          <RouterLink class="ji-link" to="/jobs?origin=boss">只看 BOSS 直聘</RouterLink>
        </p>
        <RouterView />
      </main>
      <footer class="ji-footer">
        <span>{{ browserMode ? '课堂样本 · BOSS 直聘摘要与北京公共招聘数据（2025）' : 'JobInsight · 招聘数据洞察' }}</span
        ><span>{{ health?.is_demo ? '合成样本仅用于功能演示' : '查询结果仅反映已收录样本' }}</span>
      </footer>
    </div>
  </div>
</template>
