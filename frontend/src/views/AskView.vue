<script setup lang="ts">
import { requireAI } from '../aiSession'
import { browserMode } from '../browserApi'
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { apiError } from '../api'
import { insight, jobLink, resumeLink, type Answer, type Market } from '../insight'
import { authState } from '../auth'
import { getPlanningKey } from '../planningKeyStorage'
import Glyph from '../components/Glyph.vue'
import ResourceLinks from '../components/ResourceLinks.vue'

const route = useRoute()
const market = ref<Market>()
const draft = ref('')
const city = ref('')
const occupation = ref('')
const busy = ref(false)
const useAI = ref(false)
const error = ref('')
const selected = ref(0)
const past = ref<{ question: string; answer: Answer; occupation: string; city: string }[]>([])
const entry = computed(() => past.value[selected.value])
const result = computed(() => entry.value?.answer)
const messages: Record<string, string> = {
  insufficient: '没有可引用的岗位正文，已使用本地统计。',
  missing_key: '缺少个人密钥，已使用本地统计。',
  restricted: '检索范围包含未许可外部处理的岗位，已使用本地统计。',
  ungrounded: '模型引文无法与原文逐字核对，已舍弃该次输出。',
  unavailable: '模型暂不可用，仍可查看本地统计和岗位证据。',
}
const examples = [
  '软件开发最常见的技能有哪些？',
  '哪些岗位同时要求 Python 和 MySQL？',
  '不同职业方向的月薪怎么样？',
  '有两年工作经验，哪些岗位月薪至少 15K？',
  '哪些岗位适合应届生？',
  '岗位的学历要求如何分布？',
]
const peak = computed(() => Math.max(1, ...(result.value?.points.map((p) => p.value) ?? [])))
function recall(index: number) {
  selected.value = index
  city.value = entry.value.city
  occupation.value = entry.value.occupation
  draft.value = entry.value.question
  error.value = ''
}
async function ask(example?: string) {
  if (busy.value) return
  if (example) draft.value = example
  const question = draft.value.trim()
  if (!question) return
  busy.value = true
  error.value = ''
  try {
    if (browserMode && useAI.value && !requireAI()) return
    const key = useAI.value ? browserMode ? 'browser' : getPlanningKey(authState.user?.id ?? '') : ''
    if (useAI.value && !key) {
      error.value = '请登录并在学习计划中设置个人 DeepSeek 密钥，或取消勾选后使用本地问答。'
      return
    }
    const answer = await insight.ask(question, occupation.value || undefined, city.value || undefined, key)
    past.value = [{ question, answer, occupation: occupation.value, city: city.value }, ...past.value].slice(0, 8)
    selected.value = 0
    draft.value = ''
  } catch (e) {
    if (browserMode && useAI.value) {
      try {
        const answer = await insight.ask(question, occupation.value || undefined, city.value || undefined)
        past.value = [{ question, answer, occupation: occupation.value, city: city.value }, ...past.value].slice(0, 8)
        selected.value = 0
      } catch { /* Show the original error. */ }
    }
    error.value = apiError(e)
  } finally {
    busy.value = false
  }
}
function reset() {
  selected.value = 0
  past.value = []
  draft.value = occupation.value = city.value = error.value = ''
  useAI.value = false
}
onMounted(async () => {
  try {
    market.value = await insight.market()
    if (typeof route.query.occupation === 'string') occupation.value = route.query.occupation
    if (typeof route.query.skill === 'string') {
      draft.value = '哪些岗位需要 ' + route.query.skill.slice(0, 80) + '？'
      await ask()
    }
  } catch (e) {
    error.value = apiError(e)
  }
})
</script>
<template>
  <section class="page ji-page">
    <header class="ji-heading">
      <div>
        <h1>岗位问答</h1>
        <p>基于本地岗位库提问。每个回答都能查看统计范围和对应岗位。</p>
      </div>
      <button v-if="past.length" class="ji-btn" @click="reset" :disabled="busy">
        <Glyph name="refresh" :size="15" />清空记录
      </button>
    </header>
    <div class="ask-layout">
      <div class="ji-stack">
        <form class="ji-card ask-box" @submit.prevent="ask()">
          <div class="ji-row">
            <div class="ji-inline">
              <span class="ji-icon"><Glyph name="chat" :size="21" /></span>
              <h2>查询岗位知识库</h2>
            </div>
            <span class="ji-pill">{{ market?.total ?? '—' }} 个岗位 · 本地检索</span>
          </div>
          <textarea
            class="ji-field"
            maxlength="240"
            rows="3"
            :disabled="busy"
            v-model="draft"
            aria-label="输入岗位问题"
            @keydown.enter.exact="
              ($event) => {
                if (!$event.isComposing) {
                  $event.preventDefault()
                  ask()
                }
              }
            "
            placeholder="例如，哪些岗位同时要求 Python 和 MySQL？"
          />
          <div class="ji-row ask-controls">
            <div class="ji-chips">
              <select class="ji-field" v-model="occupation" :disabled="busy" aria-label="职业范围">
                <option value="">全部方向</option>
                <option v-for="c in market?.categories" :key="c.label">{{ c.label }}</option>
              </select>
              <select class="ji-field" v-model="city" :disabled="busy" aria-label="城市范围">
                <option value="">全部城市</option>
                <option v-for="c in market?.cities" :key="c.label">{{ c.label }}</option>
              </select>
            </div>
            <button class="ji-btn primary" :disabled="busy || !draft.trim()">
              {{ busy ? '检索中…' : '提问' }}<Glyph name="send" :size="16" />
            </button>
          </div>
          <label class="ai-option"
            ><input v-model="useAI" type="checkbox" :disabled="busy" />{{ browserMode ? '用 DeepSeek 解读统计结果' : '请 DeepSeek 从岗位原文中精选证据' }}</label
          >
          <p v-if="useAI && browserMode" class="ji-note">发送问题、筛选条件和统计数字，按个人密钥计费。请勿填写个人信息。</p>
          <p v-else-if="useAI" class="ji-note">
            会向 DeepSeek 发送问题、本地统计和获许可的岗位片段，使用<RouterLink class="ji-link" to="/career-plans"
              >学习计划</RouterLink
            >里设置的个人密钥，可能产生费用。请勿填写个人信息。
          </p>
          <p v-if="error" class="ji-error" role="alert">{{ error }}</p>
        </form>
        <div v-if="busy" class="ji-card ji-empty" role="status">
          <i class="ji-spinner"></i> 正在核对岗位条件与引用…
        </div>
        <template v-else-if="result && entry">
          <article class="ji-card answer" aria-live="polite">
            <div class="ji-row">
              <span class="ji-pill neutral">{{
                result.status === 'answered' ? '本地统计 · ' + result.matched + ' 个岗位' : '证据不足'
              }}</span>
              <small>{{ result.criteria || '全部样本' }}</small>
            </div>
            <h2>{{ entry.question }}</h2>
            <p class="answer-body">{{ result.answer }}</p>
            <div v-if="result.aiSummary" class="ji-hint"><b>DeepSeek 解读</b><p>{{ result.aiSummary }}</p></div>
            <div class="answer-bars" v-if="result.points.length">
              <div v-for="point in result.points" :key="point.label">
                <span>{{ point.label }}</span>
                <div><i :style="{ width: (point.value / peak) * 100 + '%' }"></i></div>
                <strong
                  >{{ point.value.toLocaleString() }} {{ point.unit }}
                  <small v-if="point.unit === '元'">· {{ point.size }} 岗</small></strong
                >
              </div>
            </div>
            <p>{{ result.note }} <span v-if="result.matched">样本规模有限，仅反映当前收录结果。</span></p>
            <p v-if="messages[result.aiStatus]" class="ji-note">{{ messages[result.aiStatus] }}</p>
            <div v-if="result.highlights.length">
              <h3>DeepSeek 精选引文 · 已逐字核对</h3>
              <a v-for="(p, i) in result.highlights" :key="i" class="highlight" :href="'#cite-' + p.ref"
                >[{{ p.ref }}] {{ p.topic }} · {{ p.quote }}</a
              >
            </div>
            <details class="ji-details">
              <summary>查看检索过程</summary>
              <p>
                本地索引 {{ result.signature }} 覆盖 {{ result.documents }} 个岗位，共
                {{ result.dimensions.toLocaleString() }} 个词项。先按明确条件筛选，再融合 BM25 关键词排名和 TF-IDF
                向量余弦排名。技能频次问题优先保留能说明高频技能的例子。
              </p>
              <p>
                统计使用全部命中岗位，下方最多列举 {{ result.citations.length }} 个岗位。相似度只用于检索排序。
              </p>
            </details>
          </article>
          <article class="ji-card" v-if="result.citations.length">
            <h2>
              岗位依据 <small>· {{ result.citations.length }} 条</small>
            </h2>
            <div class="evidence-row" v-for="c in result.citations" :key="c.ref" :id="'cite-' + c.ref">
              <div class="ji-row">
                <RouterLink :to="jobLink(c.job)" class="ji-link"
                  >[{{ c.ref }}] {{ c.job.title }} <Glyph name="arrow" :size="15"
                /></RouterLink>
                <strong>{{ c.job.salary || '薪资未标注' }}</strong>
              </div>
              <p>
                {{ c.job.company }} · {{ c.job.city }} ·
                {{ c.educationConflict ? '学历标注冲突' : c.job.education }} · {{ c.job.experience.label }}
              </p>
              <blockquote v-if="c.quote">{{ c.quote }}</blockquote>
              <div v-if="c.skills.length" class="ji-chips">
                <span class="ji-pill" v-for="s in c.skills" :key="s">{{ s }}</span>
              </div>
              <div class="ji-row score-line">
                <small>{{ c.sourceLabel }} · BM25 {{ c.metrics.bm25 }} · 余弦 {{ c.metrics.cosine }}</small>
                <RouterLink v-if="c.skills.length" :to="resumeLink(c.job)" class="ji-link">用简历匹配</RouterLink>
              </div>
            </div>
          </article>
        </template>
        <article v-else class="ji-card">
          <h2>可以这样问</h2>
          <div class="suggestions">
            <button v-for="q in examples" :key="q" @click="ask(q)">
              {{ q }}<Glyph name="arrow" :size="16" />
            </button>
          </div>
        </article>
      </div>
      <aside class="ji-stack">
        <div class="ji-card" v-if="past.length">
          <h2>本页提问</h2>
          <p>只保留最近 8 条，离开此页清空。</p>
          <div class="suggestions">
            <button
              v-for="(history, i) in past"
              :key="i"
              @click="recall(i)"
              :disabled="busy"
              :class="{ selected: i === selected }"
            >
              {{ history.question }}
            </button>
          </div>
        </div>
        <div class="ji-card" v-if="result?.learning.length">
          <h2>相关学习入口</h2>
          <div v-for="item in result.learning" :key="item.skill">
            <h3>{{ item.skill }}</h3>
            <ResourceLinks :items="item.resources" />
          </div>
        </div>
        <div class="ji-card">
          <h2>问答范围</h2>
          <p>
            支持城市、方向、技能组合、学历和经验筛选。写“月薪至少
            15K”会按月薪下限筛选，写“12–18K”会按月薪中点筛选。暂不支持年薪换算和趋势预测。
          </p>
          <div class="scope" v-if="market">
            <div>
              <span>有技能证据</span><b>{{ market.assessable }} 岗</b>
            </div>
            <div>
              <span>有可比月薪</span><b>{{ market.monthly }} 岗</b>
            </div>
            <div>
              <span>有清洗正文</span><b>{{ market.clean }} 岗</b>
            </div>
          </div>
          <RouterLink class="ji-link" to="/quality">查看数据质量 <Glyph name="arrow" :size="15" /></RouterLink>
        </div>
        <div v-if="past.length" class="ji-card">
          <h2>换个问题</h2>
          <div class="suggestions">
            <button v-for="q in examples" :disabled="busy" :key="q" @click="ask(q)">{{ q }}</button>
          </div>
        </div>
      </aside>
    </div>
  </section>
</template>
<style scoped>
.ask-layout {
  display: grid;
  grid-template-columns: minmax(0, 2.45fr) minmax(270px, 1fr);
  gap: 20px;
  align-items: start;
}
.ask-box textarea {
  padding: 15px;
  margin: 18px 0 10px;
  resize: vertical;
  background: #fbfcfd;
  font-size: 15px;
}
.ask-controls select {
  width: auto;
  max-width: 155px;
  padding: 7px;
  font-size: 13px;
}
.ai-option {
  margin: 16px 0 0;
  display: flex;
  gap: 7px;
  align-items: center;
  font-size: 12px;
  color: var(--muted);
}
.ai-option input {
  accent-color: var(--teal);
}
.suggestions {
  display: grid;
  gap: 6px;
  margin-top: 12px;
}
.suggestions button {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px;
  font-size: 13px;
  text-align: left;
  background: #f6f8fb;
  border: 1px solid transparent;
  border-radius: 9px;
  overflow-wrap: anywhere;
  gap: 10px;
}
.suggestions button:hover,
.suggestions .selected {
  border-color: #c2e1da;
  background: #e9f7f4;
  color: #0e685e;
}
.scope {
  display: grid;
  margin: 12px 0 18px;
}
.scope > div {
  border-top: 1px solid var(--line);
  display: flex;
  justify-content: space-between;
  padding: 12px 0;
  font-size: 13px;
  color: var(--muted);
}
.scope b {
  color: var(--ink);
}
.answer h2 {
  font-size: 20px;
  margin: 17px 0 8px;
}
.answer .answer-body {
  font-size: 15px;
  color: var(--ink);
}
.answer-bars {
  margin: 20px 0;
  display: grid;
  gap: 12px;
}
.answer-bars > div {
  display: grid;
  grid-template-columns: minmax(82px, 24%) 1fr minmax(54px, auto);
  gap: 14px;
  font-size: 13px;
  align-items: center;
}
.answer-bars > div > div {
  background: #eff3f5;
  border-radius: 6px;
  overflow: hidden;
}
.answer-bars i {
  display: block;
  background: #30a193;
  height: 9px;
  border-radius: 6px;
}
.answer-bars strong {
  text-align: right;
}
.evidence-row {
  margin-top: 18px;
  padding-top: 17px;
  border-top: 1px solid var(--line);
  scroll-margin-top: 85px;
}
.evidence-row .ji-link {
  font-size: 15px;
}
.evidence-row strong {
  color: var(--warm);
}
.evidence-row blockquote,
.highlight {
  display: block;
  background: #f6f8fa;
  border-left: 3px solid #86bcb4;
  padding: 13px 16px;
  margin: 10px 0 12px;
  border-radius: 0 9px 9px 0;
  line-height: 1.85;
  font-size: 13px;
}
.evidence-row .score-line {
  margin-top: 14px;
}
.score-line .ji-link {
  font-size: 13px;
}
@media (max-width: 1070px) {
  .ask-layout {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 550px) {
  .answer-bars > div {
    gap: 9px;
    font-size: 12px;
  }
  .answer-bars small {
    display: block;
  }
  .ask-controls select {
    max-width: 115px;
  }
}
</style>
