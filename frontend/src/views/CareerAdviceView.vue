<script setup lang="ts">
import { requireAI } from '../aiSession'
import { browserMode } from '../browserApi'
import { useRoute } from 'vue-router'
import { resume } from '../resumeSession'
import { apiError, api } from '../api'
import { getPlanningKey } from '../planningKeyStorage'
import { authState } from '../auth'
import LearningLibrary from '../components/LearningLibrary.vue'
import Glyph from '../components/Glyph.vue'
import ResourceLinks from '../components/ResourceLinks.vue'
import axios from 'axios'
import { computed, onMounted, ref, watch } from 'vue'
import { careerSkillCategoryLabel, filterCareerSkills, visibleCareerSkills } from '../careerSkills.js'
import DatasetNotice from '../components/DatasetNotice.vue'
import type { CareerAdviceData, CareerSkillStatistic, DistributionItem } from '../types'
type CareerSkillFilter = 'all' | 'professional' | 'soft' | 'other'

const route = useRoute()
const library = ref<InstanceType<typeof LearningLibrary>>()
const importNote = ref('')
const useOwnKey = ref(false)
const personalKey = ref('')
const useSaved = ref(false)
const canUseSaved = computed(() => !!getPlanningKey(authState.user?.id ?? ''))
const directoryFilter = ref('')
const directory = computed(() =>
  Object.entries(result.value?.learning_resources ?? {}).filter(([skill, links]) => {
    const needle = directoryFilter.value.trim().toLowerCase()
    return (
      links.length &&
      [skill, ...links.map((item) => item.publisher + ' ' + item.title)].some((label) =>
        label.toLowerCase().includes(needle),
      )
    )
  }),
)
watch(useOwnKey, (enabled) => {
  if (!enabled) {
    personalKey.value = ''
    useSaved.value = false
  }
})
function useSkills(values: string[]) {
  const kept = values.filter((v) => v.length <= 60).slice(0, 20)
  skillsInput.value = kept.join('、')
  importNote.value =
    '已带入 ' +
    kept.length +
    ' 项技能。' +
    (values.length > kept.length ? '受输入长度限制，请核对遗漏项。' : '可以编辑后再分析。')
}
async function useProfile() {
  try {
    useSkills((await api.profile()).skills)
  } catch (e) {
    error.value = apiError(e)
  }
}
const occupations = ref<DistributionItem[]>([])
const occupation = ref('')
const eligible = computed(() => occupations.value.filter((item) => (item.sample_size ?? item.count) > 0))
const canAnalyze = computed(() => eligible.value.some((item) => item.label === occupation.value))
const skillsInput = ref('')
const datasetType = ref('')
const isDemo = ref(false)
const loadingOccupations = ref(true)
const submitting = ref(false)
const error = ref('')
const result = ref<CareerAdviceData | null>(null)
const skillFilter = ref<CareerSkillFilter>('all')
const skillsExpanded = ref(false)

const skills = computed(() =>
  skillsInput.value
    .split(/[,，;；、\n]+/)
    .map((item) => item.trim())
    .filter(Boolean),
)

const unmatchedStatistics = computed<CareerSkillStatistic[]>(() =>
  (result.value?.skill_statistics || []).filter((item) => !item.matched),
)
const matchedStatistics = computed<CareerSkillStatistic[]>(() =>
  (result.value?.skill_statistics || []).filter((item) => item.matched),
)
const filteredUnmatchedStatistics = computed(() =>
  filterCareerSkills(unmatchedStatistics.value, skillFilter.value),
)
const visibleUnmatchedStatistics = computed(() =>
  visibleCareerSkills(unmatchedStatistics.value, skillFilter.value, skillsExpanded.value),
)
const skillTabs: Array<{ value: CareerSkillFilter; label: string }> = [
  { value: 'all', label: '全部' },
  { value: 'professional', label: '专业技能' },
  { value: 'soft', label: '软技能' },
  { value: 'other', label: '其他/待分类' },
]
const categoryCount = (category: CareerSkillFilter) =>
  filterCareerSkills(unmatchedStatistics.value, category).length

watch([occupation, skillsInput], () => {
  result.value = null
  error.value = ''
  directoryFilter.value = ''
})
watch(skillFilter, () => {
  skillsExpanded.value = false
})

onMounted(async () => {
  try {
    const response = await api.occupations()
    occupations.value = response.data
    datasetType.value = response.dataset_type
    isDemo.value = response.is_demo
    occupation.value = eligible.value[0]?.label ?? ''
    if (route.query.from === 'resume' && resume.result?.selected) {
      const category = resume.result.selected.job.category
      occupation.value = eligible.value.find((item) => item.label === category)?.label ?? ''
      useSkills(resume.form.skills)
      if (!occupation.value) importNote.value += '目标职业暂无分析样本，请手动选择其他方向。'
    }
  } catch {
    error.value = '职业列表加载失败，请确认 FastAPI 服务已启动。'
  } finally {
    loadingOccupations.value = false
  }
})

function errorMessage(reason: unknown) {
  if (axios.isAxiosError(reason)) {
    const detail = reason.response?.data?.detail
    if (typeof detail === 'string') return detail
    if (Array.isArray(detail)) return detail.map((item) => item.msg).join('；')
  }
  return apiError(reason)
}

async function analyze(generateAI: boolean) {
  error.value = ''
  if (!canAnalyze.value) {
    error.value = '请选择目标职业。'
    return
  }
  if (skills.value.length === 0) {
    error.value = '请至少输入一项已经掌握的技能。'
    return
  }
  if (skills.value.length > 20 || skills.value.some((s) => s.length > 60)) {
    error.value = '请保留最多 20 项技能，每项不超过 60 个字符。'
    return
  }
  if (browserMode && generateAI && !requireAI()) return
  let key = browserMode && generateAI ? 'browser' : ''
  if (generateAI && useOwnKey.value) {
    key = useSaved.value ? getPlanningKey(authState.user?.id ?? '') : personalKey.value.trim()
    if (!/^[!-~]{1,512}$/.test(key) || key.includes('=')) {
      error.value = '请填写有效的个人密钥，或取消勾选以使用服务端配置。'
      return
    }
    personalKey.value = ''
  }
  if (generateAI && skills.value.some((value) => /@|https?:|(?:\d[ -]?){7}|\bsk-[a-z0-9-]{6,}/i.test(value))) {
    error.value = '请先移除技能中的联系方式、网址或密钥，再发起模型请求。'
    return
  }
  submitting.value = true
  const payload = { occupation: occupation.value, user_skills: skills.value, generate_ai_advice: false }
  try {
    if (generateAI && (browserMode || !result.value)) {
      const preliminary = await api.careerAdvice(payload)
      result.value = preliminary.data
    }
    const response = await api.careerAdvice({ ...payload, generate_ai_advice: generateAI }, key)
    result.value = response.data
    skillFilter.value = 'all'
    skillsExpanded.value = false
    datasetType.value = response.data.dataset_type
    isDemo.value = response.data.is_demo
  } catch (reason) {
    error.value = browserMode ? apiError(reason) : errorMessage(reason)
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <section class="page career-page ji-page">
    <LearningLibrary ref="library" />
    <header class="ji-heading">
      <div>
        <h1>就业建议</h1>
        <p>对照同方向的岗位样本，了解常见要求并选择学习资料。</p>
      </div>
      <div class="ji-chips">
        <button class="ji-btn" type="button" @click="library?.open()">
          <Glyph name="book" :size="16" />学习资料库
        </button>
        <button
          class="ji-btn"
          v-if="resume.form.skills.length"
          :disabled="submitting"
          @click="useSkills(resume.form.skills)"
        >
          使用简历技能
        </button>
        <RouterLink class="ji-btn" v-else to="/resume">从简历开始</RouterLink>
        <button class="ji-btn" v-if="authState.user" :disabled="submitting" @click="useProfile">
          使用档案技能
        </button>
      </div>
    </header>

    <DatasetNotice v-if="datasetType" :dataset-type="datasetType" :is-demo="isDemo" />

    <form class="panel career-form" @submit.prevent="analyze(false)">
      <label>
        <span>目标职业</span>
        <select v-model="occupation" :disabled="loadingOccupations || submitting">
          <option value="" disabled>{{ loadingOccupations ? '正在加载职业…' : '请选择职业' }}</option>
          <option v-for="item in occupations" :key="item.label" :value="item.label" :disabled="item.sample_size === 0">
            {{ item.label }}（{{ item.sample_size === 0 ? '暂无分析样本' : (item.sample_size ?? item.count) + ' 个有效样本' }}）
          </option>
        </select>
        <small v-if="!loadingOccupations && !error && !eligible.length">暂无可分析的职业，请先完成岗位技能抽取。</small>
      </label>
      <label class="skill-input-field">
        <span>已掌握技能</span>
        <textarea
          v-model="skillsInput"
          :disabled="submitting"
          maxlength="1000"
          placeholder="例如：Python、MySQL、Git（使用逗号或换行分隔）"
        ></textarea>
        <small>{{ importNote }} 最多 20 项，每项不超过 60 个字符。</small>
      </label>
      <div v-if="!browserMode" class="key-choice">
        <label
          ><input type="checkbox" v-model="useOwnKey" :disabled="submitting" /> 本次 AI 建议使用个人 DeepSeek
          密钥</label
        >
        <div class="key-line" v-if="useOwnKey">
          <label v-if="canUseSaved"
            ><input type="checkbox" v-model="useSaved" :disabled="submitting" />
            使用本标签页学习计划中保存的密钥</label
          >
          <input
            v-if="!useSaved"
            v-model="personalKey"
            type="password"
            class="ji-field"
            aria-label="个人 DeepSeek 密钥"
            maxlength="512"
            :disabled="submitting"
            autocomplete="off"
            spellcheck="false"
            placeholder="仅本次请求使用，提交后清空"
          />
        </div>
      </div>
      <div class="career-actions">
        <span v-if="browserMode" class="advice-privacy">AI 建议会发送职业、技能差距和样本量，按个人密钥计费。</span>
        <span v-else class="advice-privacy"
          >本地分析不调用模型。AI 建议会将职业、输入技能和岗位统计发送至 DeepSeek，可能产生费用。{{
            useOwnKey ? '' : '默认使用服务端配置。'
          }}</span
        >
        <button type="submit" class="ji-btn" :disabled="submitting || !canAnalyze">本地分析与资料</button>
        <button type="button" class="ji-btn primary" @click="analyze(true)" :disabled="submitting || !canAnalyze">
          <span v-if="submitting" class="button-spinner"></span>
          {{ submitting ? '正在分析…' : '分析并生成 AI 建议' }}
        </button>
      </div>
    </form>

    <div v-if="error" class="error-panel career-error" role="alert">{{ error }}</div>

    <template v-if="result">
      <section class="career-summary">
        <article class="sample-card">
          <span>目标职业</span><strong>{{ result.occupation }}</strong
          ><small>{{ result.is_demo ? '合成演示数据' : '本地岗位样本' }}</small>
        </article>
        <article class="sample-card">
          <span>有效样本</span><strong>{{ result.sample_size }}</strong
          ><small>按不同岗位计数</small>
        </article>
        <article class="sample-card">
          <span>已掌握技能项</span><strong>{{ matchedStatistics.length }}</strong
          ><small>用户声明且岗位样本提及</small>
        </article>
        <article class="sample-card">
          <span>未声明掌握的技能项</span><strong>{{ unmatchedStatistics.length }}</strong
          ><small>去重技能数量，不代表岗位数量</small>
        </article>
      </section>

      <div v-if="result.sample_warning" class="sample-warning">
        <strong>样本提示</strong>{{ result.sample_warning }} 仅反映当前岗位样本。
      </div>

      <section class="career-grid">
        <article class="panel gap-panel">
          <h2>技能对比</h2>
          <p>点击技能标签，查看相关课程和使用指南。</p>
          <div class="gap-group matched">
            <h3>已掌握技能项</h3>
            <div class="career-tags">
              <button
                type="button"
                @click="library?.open(item.skill)"
                :aria-label="'查找 ' + item.skill + ' 学习资料'"
                v-for="item in matchedStatistics"
                :key="item.skill"
              >
                ✓ {{ item.skill }} · {{ item.job_count }} 岗 <Glyph name="book" :size="13" /></button
              ><em v-if="matchedStatistics.length === 0">暂无匹配项</em>
            </div>
          </div>
          <div class="gap-group missing">
            <h3>未声明掌握的技能项</h3>
            <p class="skill-semantics">
              指当前职业样本中提取到、但用户尚未声明掌握的去重技能数量，不代表岗位数量。“其他/待分类”保留供人工复核，不作为
              AI 优先学习推荐依据。
            </p>
            <div class="skill-filter-tabs" role="tablist" aria-label="技能分类">
              <button
                v-for="tab in skillTabs"
                :key="tab.value"
                type="button"
                :class="{ active: skillFilter === tab.value }"
                @click="skillFilter = tab.value"
              >
                {{ tab.label }} · {{ categoryCount(tab.value) }}
              </button>
            </div>
            <div class="career-tags demand-tags">
              <button
                type="button"
                @click="library?.open(item.skill)"
                :aria-label="'查找 ' + item.skill + ' 学习资料'"
                v-for="item in visibleUnmatchedStatistics"
                :key="`${item.category}-${item.skill}`"
              >
                {{ item.skill }} · {{ item.job_count }} 岗 <Glyph name="book" :size="13" /></button
              ><em v-if="filteredUnmatchedStatistics.length === 0">当前分类没有未声明掌握的技能项</em>
            </div>
            <button
              v-if="filteredUnmatchedStatistics.length > 20"
              type="button"
              class="skills-expand"
              @click="skillsExpanded = !skillsExpanded"
            >
              {{ skillsExpanded ? '收起' : `展开全部（剩余 ${filteredUnmatchedStatistics.length - 20} 项）` }}
            </button>
          </div>
          <div class="skill-frequency">
            <h3>当前分类技能出现岗位数</h3>
            <div
              v-for="item in visibleUnmatchedStatistics"
              :key="`${item.category}-${item.skill}`"
              class="frequency-row"
            >
              <div>
                <span>{{ item.skill }}</span
                ><small>{{ careerSkillCategoryLabel(item.category) }}</small>
              </div>
              <div class="frequency-track">
                <i :style="{ width: `${(item.job_count / item.sample_size) * 100}%` }"></i>
              </div>
              <b>{{ item.job_count }}/{{ item.sample_size }}</b>
            </div>
          </div>
        </article>

        <article class="panel advice-panel">
          <div class="advice-title">
            <div><h2>个性化学习建议</h2></div>
            <span v-if="result.ai_model" class="model-pill">{{ result.ai_model }}</span>
          </div>
          <p v-if="submitting" role="status" class="ji-hint">正在请求 AI 建议，可以先查看本地练习。</p>
          <p v-else-if="result.ai_advice_status === 'not_requested'" class="ji-hint">
            以下练习按技能出现的岗位数安排，最多推荐三项。
          </p>
          <div v-else-if="result.ai_error" class="advice-unavailable">
            <strong>{{
              result.ai_advice_status === 'unavailable' ? 'AI 建议暂不可用' : 'AI 建议生成失败'
            }}</strong>
            <p>{{ result.ai_error }}</p>
            <small>仍可使用本地练习和学习资料。</small>
          </div>
          <template v-else-if="result.ai_advice">
            <p class="advice-summary">{{ result.ai_advice.summary }}</p>
            <div class="priority-list">
              <h3>优先学习</h3>
              <div v-for="item in result.ai_advice.learning_priorities" :key="item.skill">
                <strong>{{ item.skill }}</strong>
                <p>{{ item.reason }}</p>
                <ResourceLinks :items="result.learning_resources[item.skill]" />
              </div>
              <em v-if="result.ai_advice.learning_priorities.length === 0">当前没有新增的优先技能。</em>
            </div>
            <div class="learning-steps">
              <h3>执行步骤</h3>
              <ol>
                <li v-for="item in result.ai_advice.learning_steps" :key="item.step">
                  <span>{{ String(item.step).padStart(2, '0') }}</span>
                  <p>{{ item.action }}</p>
                </li>
              </ol>
            </div>
            <div class="project-card">
              <span>建议练习项目</span><strong>{{ result.ai_advice.practice_project }}</strong>
            </div>
            <small v-if="result.ai_usage" class="token-note"
              >本次模型用量：{{ result.ai_usage.total_tokens }} tokens</small
            >
          </template>
          <div v-if="!result.ai_advice && result.local_practice.length" class="practice-list">
            <details
              v-for="(step, index) in result.local_practice"
              :key="step.skill"
              :open="index === 0"
              class="ji-details"
            >
              <summary>
                {{ index + 1 }}. {{ step.review ? '巩固' : '练习' }} {{ step.skill }}
                <small>· {{ step.jobs }} / {{ result.sample_size }} 岗</small>
              </summary>
              <p>{{ step.action }}</p>
              <p><b>交付物</b>　{{ step.deliverable }}</p>
              <p><b>验收标准</b>　{{ step.check }}</p>
              <ResourceLinks :items="result.learning_resources[step.skill]" />
            </details>
          </div>
          <div v-if="Object.keys(result.learning_resources).length" class="study-directory">
            <h3>按技能查学习资料</h3>
            <p>标记为“搜索”的入口会打开 B 站搜索结果。课程的开放时间和登录要求以学习平台为准。</p>
            <input
              class="ji-field"
              type="search"
              v-model="directoryFilter"
              aria-label="查找学习资料"
              placeholder="输入技能、课程名称或发布方"
            />
            <p v-if="!directory.length">
              本次建议没有匹配项。<button
                type="button"
                class="ji-link"
                @click="library?.open(directoryFilter.slice(0, 160))"
              >
                在全部资料中查找
              </button>
            </p>
            <details
              v-for="([skill, items], index) in directory"
              :key="skill"
              :open="index === 0 && !!directoryFilter"
            >
              <summary>
                {{ skill }} <small> · {{ items.length }} 个入口</small>
              </summary>
              <ResourceLinks :items="items" />
            </details>
          </div>
        </article>
      </section>
    </template>
  </section>
</template>

<style scoped>
.career-tags button {
  display: inline-flex;
  gap: 5px;
  align-items: center;
  max-width: 100%;
  text-align: left;
  overflow-wrap: anywhere;
  padding: 6px 9px;
  border: 1px solid transparent;
  background: #ffffffdc;
  font-size: 12px;
  border-radius: 7px;
}
.career-tags button:hover {
  border-color: currentColor;
}
.career-tags button svg {
  flex: none;
}
.matched .career-tags button {
  color: #306a4c;
}
.missing .career-tags button {
  color: #90552e;
}
.key-choice {
  grid-column: 1/-1;
  font-size: 13px;
}
.key-choice label {
  display: flex;
  gap: 6px;
  align-items: center;
  color: var(--muted);
  cursor: pointer;
}
.key-choice input[type='checkbox'] {
  accent-color: var(--teal);
  flex: none;
}
.key-line {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
  align-items: center;
  margin-top: 10px;
}
.key-line .ji-field {
  width: min(360px, 100%);
}
.practice-list p {
  font-size: 13px;
}
.practice-list b {
  color: var(--ink);
}
.study-directory .ji-field {
  margin: 6px 0;
  font-size: 13px;
}
.advice-privacy {
  font-size: 12px;
  line-height: 1.8;
  color: var(--muted);
  max-width: 465px;
  flex: 1;
  min-width: 185px;
}
.career-actions {
  align-items: center;
  flex-wrap: wrap;
}
.career-actions .ji-btn {
  font-size: 13px;
  min-height: 40px;
}
.career-page .career-grid {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}
.career-page .advice-title {
  flex-wrap: wrap;
}
.career-page .advice-title h2,
.career-page .gap-panel h2 {
  margin: 2px 0 12px;
}
@media (max-width: 1080px) {
  .career-page .career-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .career-page .career-summary {
    grid-template-columns: 1fr 1fr;
  }
}
@media (max-width: 650px) {
  .career-actions {
    flex-direction: column;
    align-items: stretch;
  }
  .advice-privacy {
    min-width: 0;
  }
}
</style>
