<script setup lang="ts">
import { computed, onUnmounted, ref } from 'vue'
import { apiError } from '../api'
import { insight, type LibraryChannel, type LibraryPage } from '../insight'
import ResourceLinks from './ResourceLinks.vue'
import Glyph from './Glyph.vue'

const channels: { id: LibraryChannel; label: string }[] = [
  { id: 'all', label: '全部' },
  { id: 'videos', label: 'B 站视频' },
  { id: 'courses', label: '中国大学 MOOC' },
  { id: 'sites', label: '文档与网站' },
]
const limit = 8
const modal = ref<HTMLDialogElement>()
const query = ref('')
const channel = ref<LibraryChannel>('all')
const offset = ref(0)
const panel = ref<HTMLDivElement>()
const results = ref<LibraryPage>()
const total = computed(() => results.value?.counts[channel.value] || 0)
const error = ref('')
const pending = ref(false)
let timer: ReturnType<typeof setTimeout> | undefined
let controller: AbortController | undefined

function cancel() {
  clearTimeout(timer)
  controller?.abort()
  pending.value = false
}
async function find(start = 0) {
  cancel()
  const request = new AbortController()
  controller = request
  pending.value = true
  error.value = ''
  try {
    const data = await insight.library(query.value, channel.value, start, limit, request.signal)
    if (request.signal.aborted) return
    results.value = data
    offset.value = start
    panel.value?.scrollTo({ top: 0 })
  } catch (e) {
    if (!request.signal.aborted) {
      results.value = undefined
      error.value = apiError(e)
    }
  } finally {
    if (controller === request) pending.value = false
  }
}
function schedule() {
  cancel()
  results.value = undefined
  pending.value = true
  error.value = ''
  timer = setTimeout(() => find(), 240)
}
function browse(id: LibraryChannel) {
  if (id === channel.value) return
  channel.value = id
  void find()
}
function open(skill = '') {
  query.value = skill
  channel.value = 'all'
  results.value = undefined
  offset.value = 0
  modal.value?.showModal()
  void find()
}
onUnmounted(cancel)
defineExpose({ open })
</script>

<template>
  <dialog class="library" ref="modal" aria-labelledby="library-title" @close="cancel">
    <div class="library-layout">
      <header>
        <div class="ji-row">
          <h2 id="library-title"><Glyph name="book" /> 学习资料库</h2>
          <button type="button" class="ji-btn close" aria-label="关闭资料库" @click="modal?.close()">
            <Glyph name="close" />
          </button>
        </div>
        <p>可按技能、课程名或发布方查找。仅当你点击链接时，浏览器才会打开外部平台。</p>
        <form class="ji-inline" @submit.prevent="find()">
          <input
            class="ji-field"
            v-model="query"
            type="search"
            aria-label="搜索全部学习资料"
            placeholder="试试 Docker、普通话或机械设计"
            maxlength="160"
            autofocus
            @input="schedule"
          />
          <button class="ji-btn primary" type="submit"><Glyph name="search" :size="16" /> 查询</button>
        </form>
        <div class="ji-chips">
          <button
            v-for="item in channels"
            class="chip"
            type="button"
            :key="item.id"
            :aria-pressed="item.id === channel"
            @click="browse(item.id)"
          >
            {{ item.label }}<small v-if="results">{{ results.counts[item.id] }}</small>
          </button>
        </div>
      </header>
      <div class="library-results" ref="panel" :aria-busy="pending">
        <p v-if="pending" role="status" class="ji-hint">正在查询本地目录…</p>
        <p v-else-if="error" class="ji-error" role="alert">{{ error }}</p>
        <template v-else-if="results">
          <ResourceLinks v-if="total" :items="results.items" />
          <div v-else class="no-results">
            <template v-if="results.counts.all">
              <p>此来源没有匹配项，其他来源有 {{ results.counts.all }} 条资料。</p>
              <button type="button" class="ji-link" @click="browse('all')">显示所有来源</button>
            </template>
            <template v-else>
              <p>本地目录没有匹配的直达资料，请换个关键词。</p>
              <p v-if="results.fallback.length">也可在 B 站搜索。点击后，B 站会收到以上关键词。</p>
              <ResourceLinks :items="results.fallback" />
            </template>
          </div>
        </template>
      </div>
      <footer class="ji-row">
        <small aria-live="polite">{{
          pending
            ? '查询中…'
            : total
              ? offset + 1 + '–' + Math.min(offset + limit, total) + ' / ' + total + ' 条'
              : '课程开放时间以平台为准'
        }}</small>
        <div v-if="total > limit" class="ji-chips">
          <button class="ji-btn" type="button" :disabled="pending || !offset" @click="find(offset - limit)">
            上一页
          </button>
          <button
            class="ji-btn"
            type="button"
            :disabled="pending || offset + limit >= total"
            @click="find(offset + limit)"
          >
            下一页
          </button>
        </div>
      </footer>
    </div>
  </dialog>
</template>

<style scoped>
.library {
  color: var(--ink);
  margin: auto;
  padding: 0;
  border: 1px solid var(--line);
  border-radius: 18px;
  width: min(650px, calc(100% - 32px));
  max-height: 94dvh;
  box-shadow: 0 25px 70px #142d3533;
}
.library::backdrop {
  background: #1023287f;
}
.library-layout {
  display: flex;
  flex-direction: column;
  height: min(745px, 90dvh);
}
.library header,
.library-results,
.library footer {
  padding: 18px 24px;
}
.library header {
  border-bottom: 1px solid var(--line);
}
.library h2 {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0;
}
.library .ji-btn.close {
  padding: 6px;
  min-height: 32px;
}
.library form {
  gap: 8px;
  flex-wrap: nowrap;
}
.library .ji-field {
  flex: 1;
  min-width: 0;
}
.library header .ji-chips {
  margin-top: 14px;
}
.library .chip {
  border: 1px solid var(--line);
  border-radius: 18px;
  background: white;
  color: var(--muted);
  font-size: 12px;
  padding: 6px 11px;
}
.library .chip small {
  margin-left: 5px;
  font-size: 12px;
}
.library .chip[aria-pressed='true'] {
  border-color: var(--teal);
  color: var(--teal);
  background: var(--mint);
}
.library-results {
  overflow: auto;
  flex: 1;
  overscroll-behavior: contain;
  min-height: 105px;
}
.library-results :deep(.resource-list) {
  margin-top: 0;
  gap: 10px;
}
.library-results :deep(.resource-list a) {
  min-height: 44px;
}
.no-results {
  margin: 20px 0;
}
.library footer {
  border-top: 1px solid var(--line);
  color: var(--muted);
  min-height: 60px;
  padding-block: 10px;
  font-size: 14px;
}
.library footer .ji-btn {
  padding: 6px 10px;
  min-height: 32px;
  font-size: 13px;
}
@media (max-width: 570px) {
  .library header,
  .library-results,
  .library footer {
    padding: 14px;
  }
  .library .chip {
    padding: 5px 8px;
  }
  .library .ji-row {
    gap: 6px;
  }
  .library header p {
    font-size: 12px;
  }
}
</style>
