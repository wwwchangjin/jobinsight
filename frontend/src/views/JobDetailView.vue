<script setup lang="ts">
import { computed, ref, watch, nextTick } from 'vue'
import { useRoute } from 'vue-router'
import { api } from '../api'
import { insight, type Resource } from '../insight'
import type { JobDetail } from '../types'
import Glyph from '../components/Glyph.vue'
import ResourceLinks from '../components/ResourceLinks.vue'
const route = useRoute()
const backQuery = computed(() =>
  Object.fromEntries(Object.entries(route.query).filter(([key]) => key !== 'source')),
)
const job = ref<JobDetail>()
const error = ref('')
const selected = ref('')
const resources = ref<Record<string, Resource[]>>({})
const focus = computed(() => job.value?.skill_evidence.find((s) => s.canonicalKey === selected.value))
const highlight = ref<HTMLElement>()
const parts = computed(() => {
  const body = job.value?.job_description ?? ''
  const term = focus.value?.mention
  if (!term) return { before: body, hit: '', after: '' }
  const start = body.toLowerCase().indexOf(term.toLowerCase())
  if (start < 0) return { before: body, hit: '', after: '' }
  return {
    before: body.slice(0, start),
    hit: body.slice(start, start + term.length),
    after: body.slice(start + term.length),
  }
})
let id = 0
async function load() {
  const rev = ++id
  job.value = undefined
  error.value = selected.value = ''
  resources.value = {}
  try {
    const data = await api.job(
      String(route.params.jobId),
      typeof route.query.source === 'string' ? route.query.source : undefined,
    )
    if (id !== rev) return
    job.value = data
    const keys = data.skill_evidence.map((s) => s.name).slice(0, 30)
    if (keys.length) {
      const links = await insight.resources(keys).catch(() => ({}))
      if (id === rev) resources.value = links
    }
  } catch {
    if (id === rev) error.value = '未找到该岗位，或其来源不允许展示。'
  }
}
async function choose(key: string) {
  selected.value = key === selected.value ? '' : key
  await nextTick()
  if (focus.value && highlight.value) {
    const rect = highlight.value.getBoundingClientRect()
    if (rect.top < 85 || rect.bottom > window.innerHeight) highlight.value.scrollIntoView({ block: 'center' })
  }
}
watch(
  () => route.fullPath,
  () => {
    if (route.name === 'job-detail') void load()
  },
  { immediate: true },
)
</script>
<template>
  <section class="page ji-page">
    <RouterLink :to="{ name: 'jobs', query: backQuery }" class="ji-link"
      ><Glyph name="back" :size="15" />返回岗位库</RouterLink
    >
    <div v-if="error" class="ji-error" role="alert">{{ error }}</div>
    <p v-else-if="!job" class="ji-empty">正在读取岗位…</p>
    <div v-else class="ji-stack job-details">
      <div class="ji-card ji-row job-header">
        <div>
          <span class="ji-pill">{{ job.occupation_category || '未分类' }}</span>
          <span v-if="job.source === 'beijing_open_20251201'" class="ji-pill warm">2025 年历史样本 · 不代表当前在招</span>
          <h1>{{ job.job_title || '未命名岗位' }}</h1>
          <p>{{ job.company_name }} · {{ job.city }} · {{ job.industry || '行业未标注' }}</p>
        </div>
        <div class="actions">
          <strong>{{ job.salary_raw || '薪资未标注' }}</strong>
          <div class="ji-chips" v-if="job.assessable">
            <RouterLink
              class="ji-btn"
              :to="{ name: 'assessments', query: { jobId: job.job_id, source: job.source } }"
              >用档案评估</RouterLink
            >
            <RouterLink
              class="ji-btn primary"
              :to="{ name: 'resume', query: { jobId: job.job_id, source: job.source } }"
              ><Glyph name="resume" :size="16" />用简历匹配</RouterLink
            >
          </div>
          <small v-else>暂无可用于匹配的技能证据</small>
        </div>
      </div>
      <div class="detail-columns">
        <div class="ji-stack">
          <article class="ji-card">
            <div class="ji-row">
              <h2>{{ job.classroom_url ? '课堂岗位摘要' : '岗位原文' }}</h2>
              <span class="ji-pill neutral">{{
                job.classroom_url ? 'BOSS 直聘 · 仅供课堂' : job.description_source === 'f1_cleaned'
                  ? '已清洗和脱敏'
                  : job.description_source === 'synthetic_fixture'
                    ? '合成样本'
                    : '列表字段'
              }}</span>
            </div>
            <div v-if="job.job_description" class="description">
              {{ parts.before }}<mark ref="highlight" v-if="parts.hit">{{ parts.hit }}</mark
              >{{ parts.after }}
            </div>
            <p v-else-if="job.classroom_url" class="ji-note">这条岗位只收录了列表信息，可到原站查看职位状态。</p>
            <p v-else class="ji-note">当前记录没有通过清洗的岗位正文。未提取到技能并不说明岗位没有要求。</p>
            <button v-if="focus" @click="selected = ''" class="ji-link">
              清除高亮 <Glyph name="close" :size="14" />
            </button>
          </article>
          <article class="ji-card">
            <h2>数据来源</h2>
            <p v-if="job.classroom_url">
              <a class="ji-link" :href="job.classroom_url" target="_blank" rel="noopener noreferrer">在 BOSS 直聘查看原岗位 ↗</a>
              <br />摘要根据已收录字段整理，原岗位可能已下线或需要登录。
            </p>
            <p v-else-if="job.source === 'beijing_open_20251201'">
              <a class="ji-link" href="https://data.beijing.gov.cn/zyml/ajg/srlsbj/466e22a6b0314b4298864dcfb1a50803.htm"
                target="_blank" rel="noopener noreferrer">北京市公共数据开放平台 · 单位招聘岗位信息</a>
              <br />2025-12-01 快照，正文取自公开的“岗位要求”字段。
            </p>
            <p v-else>
              {{ job.source }} ·
              {{ job.dataset_type === 'synthetic_demo' ? '自制合成数据，用于演示' : '已收录的本地样本' }}
            </p>
            <p>
              抽取方式 · {{ job.model_response === 'local-rules' ? '本地规则' : job.model_response || '未抽取' }}
              <span v-if="job.normalization_version"> · {{ job.normalization_version }}</span>
            </p>
            <div class="ji-chips">
              <RouterLink class="ji-link" to="/quality">处理流程 <Glyph name="arrow" :size="15" /></RouterLink>
              <RouterLink
                v-if="job.occupation_category"
                class="ji-link"
                :to="{ name: 'ask', query: { occupation: job.occupation_category } }"
                >向同方向岗位提问 <Glyph name="arrow" :size="15"
              /></RouterLink>
            </div>
          </article>
        </div>
        <aside class="ji-stack">
          <article class="ji-card">
            <h2>任职条件</h2>
            <dl>
              <div>
                <dt>学历</dt>
                <dd>{{ job.education_conflict ? '标注冲突' : job.education_normalized || '未标注' }}</dd>
              </div>
              <div>
                <dt>经验</dt>
                <dd>{{ job.experience_check?.label || job.experience || '未标注' }}</dd>
              </div>
              <div>
                <dt>证书</dt>
                <dd>{{ job.certificates.join('、') || '未标注' }}</dd>
              </div>
            </dl>
            <p class="ji-note" v-if="job.education_conflict">
              列表学历为 {{ job.education }}，正文标注为 {{ job.extracted_education }}，建议向招聘方核实。
            </p>
            <p class="ji-note" v-if="job.experience_check?.conflict">
              列表与提取的最低工作年限 {{ job.experience_check.extracted }} 年不一致，建议核实。
            </p>
            <details class="ji-details">
              <summary>原始标注</summary>
              <p>
                列表学历 · {{ job.education || '未标注' }}<br />正文学历 · {{ job.extracted_education || '未标注'
                }}<br />列表经验 · {{ job.experience || '未标注' }}
              </p>
            </details>
          </article>
          <article class="ji-card">
            <h2>已核验技能 · {{ job.skill_evidence.length }}</h2>
            <p v-if="job.assessable">点击技能，在正文中定位原词并查看学习资料。</p>
            <p v-else>仅有足够的岗位依据时才开启简历匹配。</p>
            <div class="ji-chips">
              <button
                class="ji-pill"
                v-for="s in job.skill_evidence"
                :key="s.canonicalKey"
                @click="choose(s.canonicalKey)"
                :class="{ neutral: s.type === 'soft', active: selected === s.canonicalKey }"
                :aria-pressed="selected === s.canonicalKey"
              >
                {{ s.name }}
              </button>
            </div>
            <div class="focus" v-if="focus">
              <b>{{ focus.name }} · {{ focus.type === 'soft' ? '通用能力' : focus.group }}</b>
              <p>{{ parts.hit ? '原词 · ' + parts.hit : '结构化记录暂无逐字引文' }}</p>
              <RouterLink class="ji-link" :to="{ name: 'skills', query: { skill: focus.name } }"
                >查看技能关联 <Glyph name="arrow" :size="15"
              /></RouterLink>
              <ResourceLinks :items="resources[focus.name]" />
            </div>
            <details class="ji-details" v-if="job.review_skills.length">
              <summary>待确认 · {{ job.review_skills.length }}</summary>
              <p>以下内容未参与匹配。</p>
              <div class="ji-chips">
                <span class="ji-pill warm" v-for="(s, index) in job.review_skills" :key="index">{{
                  s.original_skill
                }}</span>
              </div>
            </details>
            <details class="ji-details" v-if="job.extraction_status">
              <summary>查看原始抽取结果</summary>
              <p>专业技能 · {{ job.original_professional_skills.join('、') || '未提取' }}</p>
              <p>通用能力 · {{ job.original_soft_skills.join('、') || '未提取' }}</p>
            </details>
          </article>
        </aside>
      </div>
    </div>
  </section>
</template>
<style scoped>
.job-details {
  margin-top: 17px;
}
.job-header h1 {
  font-size: 26px;
  margin: 10px 0 0;
  line-height: 1.45;
}
.job-header p {
  margin: 5px 0 0;
}
.actions {
  display: grid;
  gap: 12px;
  justify-items: end;
}
.actions strong {
  font-size: 23px;
  color: var(--teal);
}
.detail-columns {
  display: grid;
  align-items: start;
  grid-template-columns: minmax(0, 1.65fr) minmax(0, 1fr);
  gap: 18px;
}
.description {
  white-space: pre-wrap;
  font-size: 15px;
  line-height: 2.05;
  margin: 17px 0;
  color: #384f65;
}
mark {
  background: #fce6a6;
  border-bottom: 2px solid #e2af54;
  border-radius: 3px;
}
dl {
  margin: 10px 0;
}
dl div {
  display: flex;
  justify-content: space-between;
  gap: 15px;
  padding: 10px 0;
  align-items: baseline;
}
dt {
  color: var(--muted);
  flex: none;
}
dd {
  margin: 0;
  text-align: right;
  font-weight: 500;
}
button.ji-pill {
  border: 1px solid transparent;
}
button.ji-pill:hover {
  border-color: var(--teal);
}
button.ji-pill.active {
  background: var(--teal);
  color: white;
}
.focus {
  margin: 19px 0;
  border-top: 1px solid var(--line);
  padding-top: 15px;
}
@media (max-width: 1000px) {
  .detail-columns {
    grid-template-columns: minmax(0, 1fr);
  }
  .actions {
    justify-items: start;
  }
  .detail-columns > div.ji-stack {
    display: contents;
  }
  .detail-columns > div.ji-stack > article:last-child {
    order: 3;
  }
}
@media (max-width: 600px) {
  .job-header h1 {
    font-size: 21px;
  }
  .description {
    font-size: 14px;
  }
}
</style>
