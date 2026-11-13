<script setup lang="ts">
import axios from 'axios'
import { computed, onMounted, ref, watch } from 'vue'
import { api } from '../api'
import {
  careerSkillCategoryLabel,
  filterCareerSkills,
  visibleCareerSkills,
} from '../careerSkills.js'
import DatasetNotice from '../components/DatasetNotice.vue'
import type { CareerAdviceData, CareerSkillStatistic, DistributionItem } from '../types'
type CareerSkillFilter = 'all' | 'professional' | 'soft' | 'other'

const occupations = ref<DistributionItem[]>([])
const occupation = ref('')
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
    .split(/[,，;；\n]+/)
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
  visibleCareerSkills(
    unmatchedStatistics.value,
    skillFilter.value,
    skillsExpanded.value,
  ),
)
const skillTabs: Array<{ value: CareerSkillFilter; label: string }> = [
  { value: 'all', label: '全部' },
  { value: 'professional', label: '专业技能' },
  { value: 'soft', label: '软技能' },
  { value: 'other', label: '其他/待分类' },
]
const categoryCount = (category: CareerSkillFilter) =>
  filterCareerSkills(unmatchedStatistics.value, category).length

watch(skillFilter, () => { skillsExpanded.value = false })

onMounted(async () => {
  try {
    const response = await api.occupations()
    occupations.value = response.data
    datasetType.value = response.dataset_type
    isDemo.value = response.is_demo
    if (response.data.length > 0) occupation.value = response.data[0].label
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
  return '请求失败，请稍后重试。技能输入不会被保存。'
}

async function analyze(generateAI: boolean) {
  error.value = ''
  if (!occupation.value) {
    error.value = '请选择目标职业。'
    return
  }
  if (skills.value.length === 0) {
    error.value = '请至少输入一项已经掌握的技能。'
    return
  }
  submitting.value = true
  try {
    const response = await api.careerAdvice({
      occupation: occupation.value,
      user_skills: skills.value,
      generate_ai_advice: generateAI,
    })
    result.value = response.data
    skillFilter.value = 'all'
    skillsExpanded.value = false
    datasetType.value = response.data.dataset_type
    isDemo.value = response.data.is_demo
  } catch (reason) {
    error.value = errorMessage(reason)
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <section class="page career-page">
    <header class="career-heading">
      <div>
        <span class="eyebrow">CAREER COMPASS</span>
        <h1>把技能差距<br><em>变成学习路线</em></h1>
        <p>选择一个目标职业，基于当前可展示岗位的最新结构化抽取，查看已匹配与尚未声明掌握的需求技能。</p>
      </div>
      <div class="career-index" aria-hidden="true"><strong>01</strong><span>选择职业</span><strong>02</strong><span>输入技能</span><strong>03</strong><span>生成路线</span></div>
    </header>

    <DatasetNotice v-if="datasetType" :dataset-type="datasetType" :is-demo="isDemo" />

    <form class="panel career-form" @submit.prevent="analyze(true)">
      <label>
        <span>目标职业</span>
        <select v-model="occupation" :disabled="loadingOccupations || submitting">
          <option value="" disabled>{{ loadingOccupations ? '正在加载职业…' : '请选择职业' }}</option>
          <option v-for="item in occupations" :key="item.label" :value="item.label">
            {{ item.label }}（{{ item.count }} 个样本）
          </option>
        </select>
      </label>
      <label class="skill-input-field">
        <span>已掌握技能</span>
        <textarea v-model="skillsInput" :disabled="submitting" maxlength="1000" placeholder="例如：Python、MySQL、Git（使用逗号或换行分隔）"></textarea>
        <small>不会保存个人技能；最多提交 20 项，每项不超过 60 个字符。</small>
      </label>
      <div class="career-actions">
        <button type="button" class="secondary-button" :disabled="submitting" @click="analyze(false)">仅分析差距</button>
        <button type="submit" class="career-submit" :disabled="submitting">
          <span v-if="submitting" class="button-spinner"></span>
          {{ submitting ? '正在分析并生成…' : '分析并生成 AI 建议' }}
        </button>
      </div>
    </form>

    <div v-if="error" class="error-panel career-error" role="alert">{{ error }}</div>

    <template v-if="result">
      <section class="career-summary">
        <article class="sample-card"><span>目标职业</span><strong>{{ result.occupation }}</strong><small>{{ result.dataset_type }}</small></article>
        <article class="sample-card"><span>有效样本</span><strong>{{ result.sample_size }}</strong><small>按不同岗位计数</small></article>
        <article class="sample-card"><span>已掌握技能项</span><strong>{{ matchedStatistics.length }}</strong><small>用户声明且岗位样本提及</small></article>
        <article class="sample-card"><span>未声明掌握的技能项</span><strong>{{ unmatchedStatistics.length }}</strong><small>去重技能数量，不代表岗位数量</small></article>
      </section>

      <div v-if="result.sample_warning" class="sample-warning"><strong>样本提示</strong>{{ result.sample_warning }} 当前比例不可解释为真实市场需求率。</div>

      <section class="career-grid">
        <article class="panel gap-panel">
          <span class="panel-kicker">SKILL GAP</span><h2>技能对比</h2>
          <div class="gap-group matched"><h3>已掌握技能项</h3><div class="career-tags"><span v-for="item in matchedStatistics" :key="item.skill">✓ {{ item.skill }} · {{ item.job_count }} 岗</span><em v-if="matchedStatistics.length === 0">暂无匹配项</em></div></div>
          <div class="gap-group missing">
            <h3>未声明掌握的技能项</h3>
            <p class="skill-semantics">指当前职业样本中提取到、但用户尚未声明掌握的去重技能数量，不代表岗位数量。“其他/待分类”保留供人工复核，不作为 AI 优先学习推荐依据。</p>
            <div class="skill-filter-tabs" role="tablist" aria-label="技能分类">
              <button v-for="tab in skillTabs" :key="tab.value" type="button" :class="{ active: skillFilter === tab.value }" @click="skillFilter = tab.value">{{ tab.label }} · {{ categoryCount(tab.value) }}</button>
            </div>
            <div class="career-tags demand-tags"><span v-for="item in visibleUnmatchedStatistics" :key="`${item.category}-${item.skill}`">{{ item.skill }} · {{ item.job_count }} 岗</span><em v-if="filteredUnmatchedStatistics.length === 0">当前分类没有未声明掌握的技能项</em></div>
            <button v-if="filteredUnmatchedStatistics.length > 20" type="button" class="skills-expand" @click="skillsExpanded = !skillsExpanded">{{ skillsExpanded ? '收起' : `展开全部（剩余 ${filteredUnmatchedStatistics.length - 20} 项）` }}</button>
          </div>
          <div class="skill-frequency">
            <h3>当前分类技能出现岗位数</h3>
            <div v-for="item in visibleUnmatchedStatistics" :key="`${item.category}-${item.skill}`" class="frequency-row">
              <div><span>{{ item.skill }}</span><small>{{ careerSkillCategoryLabel(item.category) }}</small></div>
              <div class="frequency-track"><i :style="{ width: `${(item.job_count / item.sample_size) * 100}%` }"></i></div>
              <b>{{ item.job_count }}/{{ item.sample_size }}</b>
            </div>
          </div>
        </article>

        <article class="panel advice-panel">
          <div class="advice-title"><div><span class="panel-kicker">AI LEARNING PLAN</span><h2>个性化学习建议</h2></div><span v-if="result.ai_model" class="model-pill">{{ result.ai_model }}</span></div>
          <div v-if="result.ai_advice_status === 'not_requested'" class="advice-placeholder">已完成本地规则分析。本次未调用 DeepSeek；如需学习路线，可点击“分析并生成 AI 建议”。</div>
          <div v-else-if="result.ai_error" class="advice-unavailable"><strong>{{ result.ai_advice_status === 'unavailable' ? 'AI 建议暂不可用' : 'AI 建议生成失败' }}</strong><p>{{ result.ai_error }}</p><small>上方技能差距仍来自数据库规则分析，可以正常使用。</small></div>
          <template v-else-if="result.ai_advice">
            <p class="advice-summary">{{ result.ai_advice.summary }}</p>
            <div class="priority-list"><h3>优先学习</h3><div v-for="item in result.ai_advice.learning_priorities" :key="item.skill"><strong>{{ item.skill }}</strong><p>{{ item.reason }}</p></div><em v-if="result.ai_advice.learning_priorities.length === 0">当前没有新增的优先技能。</em></div>
            <div class="learning-steps"><h3>执行步骤</h3><ol><li v-for="item in result.ai_advice.learning_steps" :key="item.step"><span>{{ String(item.step).padStart(2, '0') }}</span><p>{{ item.action }}</p></li></ol></div>
            <div class="project-card"><span>建议练习项目</span><strong>{{ result.ai_advice.practice_project }}</strong></div>
            <small v-if="result.ai_usage" class="token-note">本次模型用量：{{ result.ai_usage.total_tokens }} tokens</small>
          </template>
        </article>
      </section>
    </template>
  </section>
</template>
