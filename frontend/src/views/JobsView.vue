<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '../api'
import { insight, type Market } from '../insight'
import type { JobDetail, JobSummary } from '../types'
import Glyph from '../components/Glyph.vue'

const route = useRoute()
const router = useRouter()
const jobs = ref<JobSummary[]>([])
const market = ref<Market>()
const total = ref(0)
const search = ref('')
const occupation = ref('')
const city = ref('')
const education = ref('')
const assessable = ref(false)
const fullOnly = ref(false)
const origin = ref('')
const entry = ref(false)
const sort = ref('default')
const skill = ref('')
const hybrid = ref(false)
const mode = ref('')
const loading = ref(false)
const error = ref('')
const pageSize = 20
const offset = ref(0)
const checked = ref<JobSummary[]>([])
const comparing = ref(false)
const comparison = ref<JobDetail[]>([])
const comparisonError = ref('')
const modal = ref<HTMLDialogElement>()
const jointSkills = computed(
  () =>
    comparison.value[0]?.skill_evidence?.filter((skill) =>
      comparison.value.every((j) => j.skill_evidence.some((s) => s.canonicalKey === skill.canonicalKey)),
    ) ?? [],
)
let active: AbortController | undefined
let disposed = false

function param(name: string) {
  const value = route.query[name]
  return typeof value === 'string' ? value : ''
}
async function load() {
  active?.abort()
  const controller = (active = new AbortController())
  loading.value = true
  error.value = mode.value = ''
  search.value = param('search')
  occupation.value = param('occupation')
  city.value = param('city')
  education.value = param('education')
  skill.value = param('skill')
  hybrid.value = param('hybrid') === '1'
  assessable.value = param('assessable') === '1'
  origin.value = ['boss', 'beijing'].includes(param('origin')) ? param('origin') : ''
  fullOnly.value = param('full_only') === '1'
  entry.value = param('entry') === '1'
  sort.value = ['salary', 'skills', 'recent'].includes(param('sort')) ? param('sort') : 'default'
  offset.value = Math.max(0, Math.min(1000000, parseInt(param('offset')) || 0))
  try {
    const result = await api.jobs(
      {
        search: search.value || undefined,
        occupation: occupation.value || undefined,
        city: city.value || undefined,
        skill: skill.value || undefined,
        education: education.value || undefined,
        entry: entry.value,
        assessable: assessable.value,
        full_only: fullOnly.value,
        origin: origin.value || undefined,
        sort: sort.value,
        limit: pageSize,
        offset: offset.value,
        hybrid: hybrid.value,
      },
      controller.signal,
    )
    if (controller !== active) return
    jobs.value = result.items
    total.value = result.total
    mode.value = result.searchMode
    if (offset.value && offset.value >= total.value)
      await router.replace({ query: { ...route.query, offset: undefined } })
  } catch {
    if (!controller.signal.aborted) error.value = '岗位数据加载失败，请检查本地服务连接或清除筛选条件。'
  } finally {
    if (controller === active) loading.value = false
  }
}
watch(
  () => route.fullPath,
  () => {
    if (route.name === 'jobs') void load()
  },
  { immediate: true },
)
onBeforeUnmount(() => {
  disposed = true
  active?.abort()
})
onMounted(async () => {
  try {
    market.value = await insight.market()
  } catch {
    /* List search is still available. */
  }
})
function clearSkill() {
  skill.value = ''
  submitSearch()
}

function submitSearch() {
  const query = {
    search: search.value.trim() || undefined,
    occupation: occupation.value || undefined,
    city: city.value || undefined,
    education: education.value || undefined,
    skill: skill.value || undefined,
    entry: entry.value ? '1' : undefined,
    assessable: assessable.value ? '1' : undefined,
    origin: origin.value || undefined,
    full_only: fullOnly.value ? '1' : undefined,
    sort: sort.value !== 'default' ? sort.value : undefined,
    hybrid: hybrid.value ? '1' : undefined,
  }
  if (router.resolve({ name: 'jobs', query }).fullPath === route.fullPath) void load()
  else void router.push({ name: 'jobs', query })
}
function reset() {
  if (Object.keys(route.query).length) void router.push('/jobs')
  else void load()
}
function page(step: number) {
  void router.push({ query: { ...route.query, offset: offset.value + step * pageSize || undefined } })
}
function key(j: JobSummary) {
  return JSON.stringify([j.source, j.job_id])
}
function isSelected(j: JobSummary) {
  return checked.value.some((k) => key(k) === key(j))
}
function toggle(j: JobSummary) {
  if (isSelected(j)) checked.value = checked.value.filter((k) => key(k) !== key(j))
  else if (checked.value.length < 3) checked.value.push(j)
}
async function compare() {
  comparisonError.value = ''
  comparing.value = true
  comparison.value = []
  modal.value?.showModal()
  try {
    const details = await Promise.all(checked.value.map((j) => api.job(j.job_id, j.source)))
    if (!disposed) comparison.value = details
  } catch {
    comparisonError.value = '读取岗位信息失败，请稍后重试。'
  } finally {
    comparing.value = false
  }
}
function unique(j: JobDetail) {
  return j.skill_evidence.filter((s) => !jointSkills.value.some((t) => s.canonicalKey === t.canonicalKey))
}
function detail(j: JobSummary) {
  return { name: 'job-detail', params: { jobId: j.job_id }, query: { ...route.query, source: j.source } }
}
function match(j: JobSummary) {
  return { name: 'resume', query: { jobId: j.job_id, source: j.source } }
}
</script>
<template>
  <section class="page ji-page">
    <header class="ji-heading">
      <div>
        <h1>岗位库</h1>
        <p>搜索岗位名称、公司、行业和已核验技能，最多可选择三个岗位并排比较。</p>
      </div>
      <RouterLink class="ji-btn primary" to="/resume"><Glyph name="resume" :size="17" />上传简历匹配</RouterLink>
    </header>
    <form class="ji-card job-filter" @submit.prevent="submitSearch">
      <div class="job-fields">
        <label
          >关键词<input
            class="ji-field"
            type="search"
            maxlength="100"
            v-model="search"
            placeholder="例如 Python、会计、交互设计"
        /></label>
        <label
          >职业方向<select v-model="occupation" class="ji-field" @change="submitSearch">
            <option value="">全部方向</option>
            <option v-for="c in market?.categories" :key="c.label">{{ c.label }}</option>
          </select></label
        >
        <label
          >城市<select v-model="city" class="ji-field" @change="submitSearch">
            <option value="">全部城市</option>
            <option v-for="c in market?.cities" :key="c.label">{{ c.label }}</option>
          </select></label
        >
        <label
          >学历要求<select v-model="education" class="ji-field" @change="submitSearch">
            <option value="">全部学历</option>
            <option v-for="c in market?.education" :key="c.label">{{ c.label }}</option>
          </select></label
        >
        <button class="ji-btn primary"><Glyph name="search" :size="16" />查询岗位</button>
      </div>
      <div class="ji-row">
        <div class="filters-more">
          <label>数据来源
            <select class="ji-field source-select" v-model="origin" @change="submitSearch">
              <option value="">全部来源</option>
              <option value="boss">BOSS 直聘</option>
              <option value="beijing">北京公开招聘 · 2025 历史</option>
            </select>
          </label>
          <button
            v-if="skill"
            class="ji-pill"
            type="button"
            @click="clearSkill"
          >
            {{ skill }} <Glyph name="close" :size="14" />
          </button>
          <label><input type="checkbox" v-model="fullOnly" @change="submitSearch" />{{ market?.datasets.includes('classroom_boss') ? '仅看有正文或摘要的岗位' : '仅看完整描述' }}</label>
          <label><input type="checkbox" v-model="assessable" @change="submitSearch" />仅可匹配</label>
          <label title="经验不限、在校或应届、1年以内，排除标注冲突"
            ><input type="checkbox" v-model="entry" @change="submitSearch" />应届友好</label
          >
          <label><input type="checkbox" v-model="hybrid" />混合搜索（向千问发送关键词）</label>
        </div>
        <button class="ji-link" type="button" @click="reset">清除条件</button>
      </div>
      <p class="ji-hint" v-if="mode === 'keyword-fallback'" role="status">
        向量服务或索引不可用，已显示本地关键词结果。<button type="button" class="ji-link" @click="load">
          重试
        </button>
      </p>
      <p v-if="mode === 'hybrid'" role="status">已启用关键词与向量混合检索。</p>
    </form>
    <div class="ji-row results-header">
      <div>
        <b>{{ total }} 个岗位</b>
        <small v-if="total">· 第 {{ offset + 1 }} 至 {{ offset + jobs.length }} 条</small>
      </div>
      <select class="ji-field" aria-label="排序方式" v-model="sort" @change="submitSearch">
        <option value="default">默认排序</option>
        <option value="recent">最新入库优先</option>
        <option value="salary">月薪中点从高到低</option>
        <option value="skills">核验技能数从多到少</option>
      </select>
    </div>
    <p v-if="entry" class="ji-hint">
      应届友好包含标注经验不限、在校或应届、1 年以内的岗位，已排除要求冲突的记录。
    </p>
    <p v-if="sort === 'salary'" class="ji-hint">有效月薪区间按中点比较。其他计薪周期和未标注记录排在其后。</p>
    <div v-if="checked.length" class="ji-card ji-row comparison-bar">
      <div class="ji-chips">
        <b aria-live="polite">已选 {{ checked.length }} / 3</b>
        <button
          v-for="j in checked"
          :key="key(j)"
          class="ji-pill"
          :aria-label="'取消对比 ' + j.job_title"
          :title="j.job_title ?? '未命名岗位'"
          @click="toggle(j)"
        >
          {{ j.job_title }}<Glyph name="close" :size="14" />
        </button>
      </div>
      <div class="ji-inline">
        <button class="ji-link" @click="checked = []">清空</button>
        <button class="ji-btn primary" :disabled="checked.length < 2 || comparing" @click="compare">
          对比岗位
        </button>
      </div>
    </div>
    <div v-if="error" class="ji-error" role="alert">
      {{ error }} <button class="ji-link" @click="load">重试</button>
    </div>
    <div v-else-if="loading" class="ji-card ji-empty"><i class="ji-spinner" />正在查询…</div>
    <div class="job-list" v-else>
      <article v-for="j in jobs" :key="key(j)" class="ji-card posting" :class="{ chosen: isSelected(j) }">
        <div class="posting-body">
          <div class="ji-chips">
            <RouterLink class="title-link" :to="detail(j)">{{ j.job_title || '未命名岗位' }}</RouterLink>
            <span v-if="j.source === 'beijing_open_20251201'" class="ji-pill warm">北京公开招聘 · 2025 历史</span>
            <span v-else-if="j.source === 'boss_zhipin'" class="ji-pill neutral">BOSS 直聘</span>
            <span class="ji-pill neutral">{{ j.occupation_category || '未分类' }}</span>
            <span class="ji-pill" v-if="j.assessable">{{ j.skill_count }} 项技能可匹配</span>
          </div>
          <p>
            {{ j.company_name || '公司未标注' }} · {{ j.city || '城市未标注' }} · {{ j.education_label }} ·
            {{ j.experience_label }}
          </p>
          <div class="ji-chips">
            <RouterLink
              class="ji-pill neutral"
              v-for="s in j.professional_skills.slice(0, 5)"
              :key="s"
              :to="{ name: 'skills', query: { skill: s } }"
              >{{ s }}</RouterLink
            >
            <small v-if="!j.assessable">{{
              j.detail_status === 'full_jd' ? '未取得可靠的技能证据' : '仅收录列表信息'
            }}</small>
          </div>
        </div>
        <div class="posting-actions">
          <strong>{{ j.salary_raw || '薪资未标注' }}</strong>
          <div class="ji-chips">
            <label
              ><input
                type="checkbox"
                :aria-label="'对比 ' + (j.job_title || '未命名岗位')"
                :checked="isSelected(j)"
                :disabled="checked.length >= 3 && !isSelected(j)"
                @change="toggle(j)"
              />对比</label
            >
            <RouterLink v-if="j.assessable" class="ji-btn" :to="match(j)">匹配简历</RouterLink>
            <RouterLink class="ji-link" :to="detail(j)">详情 <Glyph name="right" :size="14" /></RouterLink>
          </div>
        </div>
      </article>
      <div v-if="!jobs.length" class="ji-card ji-empty">
        没有符合条件的岗位。<button class="ji-link" @click="reset">重置筛选</button>
      </div>
    </div>
    <div v-if="total > pageSize" class="pagination-bar">
      <button :disabled="offset === 0 || loading" @click="page(-1)">上一页</button>
      <span>第 {{ Math.floor(offset / pageSize) + 1 }} / {{ Math.ceil(total / pageSize) }} 页</span>
      <button :disabled="offset + pageSize >= total || loading" @click="page(1)">下一页</button>
    </div>
    <dialog class="compare-dialog" ref="modal" aria-labelledby="compare-title" @click.self="modal?.close()">
      <div class="comparison-wrap">
        <div class="ji-row">
          <h2 id="compare-title">对比岗位</h2>
          <button class="ji-btn" aria-label="关闭对比" @click="modal?.close()"><Glyph name="close" /></button>
        </div>
        <p v-if="comparing" role="status">正在核对技能…</p>
        <p v-else-if="comparisonError" class="ji-error">{{ comparisonError }}</p>
        <template v-else-if="comparison.length">
          <h3>全部岗位共有的技能</h3>
          <div class="ji-chips">
            <span class="ji-pill" v-for="s in jointSkills" :key="s.canonicalKey">{{ s.name }}</span>
            <p v-if="!jointSkills.length">没有找到所有岗位都已核验的共同技能。缺少描述的岗位会影响结果。</p>
          </div>
          <div class="compare-list">
            <article v-for="j in comparison" :key="key(j)" class="ji-card">
              <RouterLink class="title-link" :to="detail(j)">{{ j.job_title }}</RouterLink>
              <p>{{ j.city || '城市未标注' }} · {{ j.company_name || '公司未标注' }}</p>
              <b>{{ j.salary_raw || '薪资未标注' }}</b>
              <p>学历 · {{ j.education_conflict ? '标注冲突' : j.education_normalized }}</p>
              <p>经验 · {{ j.experience_check?.conflict ? '标注冲突' : j.experience_check?.label }}</p>
              <h3>其余技能</h3>
              <div class="ji-chips">
                <span class="ji-pill neutral" v-for="s in unique(j)" :key="s.canonicalKey">{{ s.name }}</span>
                <small v-if="!unique(j).length">{{ j.assessable ? '没有其他技能' : '技能依据不足' }}</small>
              </div>
              <RouterLink v-if="j.assessable" class="ji-link" :to="match(j)"
                >用简历匹配 <Glyph name="arrow" :size="15"
              /></RouterLink>
            </article>
          </div>
        </template>
      </div>
    </dialog>
  </section>
</template>
<style scoped>
.job-fields {
  display: grid;
  grid-template-columns: minmax(160px, 2fr) repeat(3, minmax(105px, 1fr)) auto;
  gap: 12px;
  align-items: end;
  margin-bottom: 18px;
}
.job-fields label {
  display: grid;
  gap: 7px;
  color: var(--muted);
  font-size: 12px;
}
.job-fields .ji-field,
.job-fields .ji-btn {
  height: 42px;
  font-size: 13px;
}
.filters-more {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
}
.filters-more label,
.posting-actions label {
  display: flex;
  align-items: center;
  gap: 5px;
  cursor: pointer;
  font-size: 13px;
  color: #506276;
}
.filters-more .source-select {
  width: auto;
  font-size: 13px;
  min-height: 34px;
}
.filters-more input,
.ji-page input[type='checkbox'] {
  accent-color: var(--teal);
  width: 15px;
  height: 15px;
  margin: 0;
}
.ji-chips button,
.filters-more button {
  border: 0;
}
.results-header {
  margin: 19px 0 13px;
}
.results-header .ji-field {
  width: auto;
  padding: 8px 12px;
  font-size: 13px;
}
.posting {
  display: flex;
  justify-content: space-between;
  gap: 22px;
  padding: 19px 22px;
  align-items: stretch;
}
.posting.chosen,
.posting:focus-within {
  border-color: #6bb9ab;
}
.posting-body {
  min-width: 0;
}
.title-link {
  font-size: 17px;
  font-weight: 650;
}
.title-link:hover,
.posting-body a.ji-pill:hover {
  color: var(--teal);
  text-decoration: underline;
}
.posting-actions {
  text-align: right;
  display: flex;
  align-items: flex-end;
  flex-direction: column;
  justify-content: space-between;
  gap: 8px;
  flex: none;
}
.posting-actions strong {
  color: var(--teal);
  font-size: 17px;
}
.posting-actions .ji-chips {
  gap: 16px;
}
.posting-actions .ji-btn {
  padding: 5px 10px;
  min-height: 32px;
}
.comparison-bar {
  position: sticky;
  top: 69px;
  background: #fff;
  box-shadow: 0 5px 15px #15385412;
  border-color: #8fbbb4;
  padding: 9px 16px;
  margin: 0 0 14px;
  z-index: 5;
}
.comparison-bar .ji-chips {
  min-width: 0;
  flex: 1;
  flex-wrap: nowrap;
}
.comparison-bar .ji-chips b,
.comparison-bar .ji-inline {
  flex: none;
  white-space: nowrap;
}
.comparison-bar .ji-chips button {
  white-space: nowrap;
  display: block;
  text-overflow: ellipsis;
  overflow: hidden;
  max-width: 28%;
}
.comparison-bar .ji-chips button svg {
  vertical-align: middle;
}
.posting input,
.posting a {
  scroll-margin-block: 152px 25px;
}
@media (max-width: 960px) {
  .comparison-bar {
    top: 62px;
  }
}
@media (max-width: 790px) {
  .comparison-bar .ji-chips button {
    display: none;
  }
}
.compare-dialog {
  margin: auto;
  color: var(--ink);
  width: min(1000px, 95vw);
  max-height: 84vh;
  border: none;
  border-radius: 16px;
  padding: 0;
}
.compare-dialog::backdrop {
  background: #10283c71;
}
.comparison-wrap {
  padding: 24px;
}
.compare-list {
  margin-top: 20px;
  display: flex;
  gap: 12px;
}
.compare-list article {
  flex: 1;
  min-width: 0;
  padding: 18px;
  overflow-wrap: anywhere;
}
.compare-list article > b {
  color: var(--teal);
  font-size: 16px;
}
.compare-list .ji-link {
  margin-top: 17px;
}
@media (max-width: 1080px) {
  .job-fields {
    grid-template-columns: 1fr 1fr 1fr;
  }
  .job-fields label:first-child {
    grid-column: 1/3;
  }
  .posting {
    flex-direction: column;
    gap: 14px;
  }
  .posting-actions {
    flex-direction: row;
    align-items: center;
    flex-wrap: wrap;
  }
}
@media (max-width: 730px) {
  .compare-list {
    flex-direction: column;
  }
  .comparison-wrap {
    padding: 18px;
  }
}
@media (max-width: 620px) {
  .job-fields {
    grid-template-columns: 1fr 1fr;
  }
  .job-fields label:first-child {
    grid-column: 1/-1;
  }
  .posting {
    padding: 16px;
  }
  .results-header .ji-field {
    max-width: 148px;
  }
  .results-header small {
    display: none;
  }
  .comparison-bar {
    padding: 7px 12px;
    gap: 6px;
    font-size: 13px;
  }
  .comparison-bar .ji-btn {
    min-height: 34px;
    padding: 7px 12px;
  }
  .job-filter {
    padding: 15px;
  }
}
</style>
