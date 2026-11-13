<script setup lang="ts">
import type { EChartsOption } from 'echarts'
import { computed, onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'
import { api } from '../api'
import DatasetNotice from '../components/DatasetNotice.vue'
import EChart from '../components/EChart.vue'
import type { DistributionItem, Overview, SkillCoverage } from '../types'

const overview = ref<Overview | null>(null)
const skills = ref<DistributionItem[]>([])
const softSkills = ref<DistributionItem[]>([])
const skillCategories = ref<DistributionItem[]>([])
const skillsByOccupation = ref<Array<{ occupation: string; sample_size: number; skills: DistributionItem[] }>>([])
const skillCoverage = ref<SkillCoverage | null>(null)
const selectedOccupation = ref('')
const skillSampleSize = ref(0)
const education = ref<DistributionItem[]>([])
const experience = ref<DistributionItem[]>([])
const occupations = ref<DistributionItem[]>([])
const datasetType = ref('loading')
const isDemo = ref(false)
const loading = ref(true)
const error = ref('')
const palette = ['#ef8354', '#4f7cac', '#6b8f71', '#f2c14e', '#7f6a93', '#5c8d89']

const skillOption = computed<EChartsOption>(() => ({
  tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
  grid: { left: 22, right: 28, top: 16, bottom: 14, containLabel: true },
  xAxis: { type: 'value', splitLine: { lineStyle: { color: '#edf0f4' } }, axisLabel: { color: '#748092' } },
  yAxis: {
    type: 'category',
    data: [...skills.value].reverse().map((item) => item.label),
    axisLabel: { color: '#748092' },
    axisLine: { lineStyle: { color: '#dbe1e8' } },
  },
  series: [{
    type: 'bar', data: [...skills.value].reverse().map((item) => item.count),
    itemStyle: { color: '#ef8354', borderRadius: [0, 7, 7, 0] }, barWidth: 16,
  }],
}))

const softSkillOption = computed<EChartsOption>(() => ({
  tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
  grid: { left: 22, right: 28, top: 16, bottom: 14, containLabel: true },
  xAxis: { type: 'value', minInterval: 1, splitLine: { lineStyle: { color: '#edf0f4' } } },
  yAxis: { type: 'category', data: [...softSkills.value].reverse().map((item) => item.label) },
  series: [{ type: 'bar', data: [...softSkills.value].reverse().map((item) => item.count), itemStyle: { color: '#6b8f71', borderRadius: [0, 7, 7, 0] }, barWidth: 16 }],
}))

const occupationSkillOption = computed<EChartsOption>(() => {
  const rows = skillsByOccupation.value.flatMap((group) =>
    group.skills.slice(0, 1).map((skill) => ({ label: `${group.occupation} · ${skill.label}`, count: skill.count })),
  )
  return {
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    grid: { left: 28, right: 30, top: 16, bottom: 14, containLabel: true },
    xAxis: { type: 'value', minInterval: 1, splitLine: { lineStyle: { color: '#edf0f4' } } },
    yAxis: { type: 'category', data: [...rows].reverse().map((item) => item.label), axisLabel: { width: 180, overflow: 'truncate' } },
    series: [{ type: 'bar', data: [...rows].reverse().map((item) => item.count), itemStyle: { color: '#4f7cac', borderRadius: [0, 7, 7, 0] } }],
  }
})

const donut = (items: DistributionItem[]): EChartsOption => ({
  tooltip: { trigger: 'item' },
  legend: { bottom: 0, textStyle: { color: '#697586' } },
  color: palette,
  series: [{
    type: 'pie', radius: ['46%', '70%'], center: ['50%', '43%'], padAngle: 2,
    itemStyle: { borderRadius: 6, borderColor: '#fff', borderWidth: 2 },
    label: { color: '#445065', formatter: '{b}\n{c}' },
    data: items.map((item) => ({ name: item.label, value: item.count })),
  }],
})
const educationOption = computed(() => donut(education.value))
const experienceOption = computed(() => donut(experience.value))
const skillCategoryOption = computed(() => donut(skillCategories.value))
const occupationOption = computed<EChartsOption>(() => ({
  tooltip: { trigger: 'axis' },
  grid: { left: 30, right: 20, top: 18, bottom: 58, containLabel: true },
  xAxis: {
    type: 'category', data: occupations.value.map((item) => item.label),
    axisLabel: { color: '#748092', rotate: 28 }, axisLine: { lineStyle: { color: '#dbe1e8' } },
  },
  yAxis: { type: 'value', minInterval: 1, splitLine: { lineStyle: { color: '#edf0f4' } }, axisLabel: { color: '#748092' } },
  series: [{
    type: 'bar', barMaxWidth: 34, itemStyle: { borderRadius: [7, 7, 0, 0] },
    data: occupations.value.map((item, index) => ({ value: item.count, itemStyle: { color: palette[index % palette.length] } })),
  }],
}))

const loadSkillAnalytics = async () => {
  const occupation = selectedOccupation.value || undefined
  const [professionalData, softData, categoryData] = await Promise.all([
    api.skills({ occupation, skill_type: 'professional', limit: 15 }),
    api.skills({ occupation, skill_type: 'soft', limit: 15 }),
    api.skillCategories(selectedOccupation.value),
  ])
  skills.value = professionalData.data
  softSkills.value = softData.data
  skillCategories.value = categoryData.data
  skillSampleSize.value = professionalData.sample_size || 0
}

onMounted(async () => {
  try {
    const [overviewData, educationData, experienceData, occupationData, coverageData, byOccupationData] = await Promise.all([
      api.overview(), api.education(), api.experience(), api.occupations(), api.skillCoverage(), api.skillsByOccupation(),
    ])
    overview.value = overviewData.data
    education.value = educationData.data
    experience.value = experienceData.data
    occupations.value = occupationData.data
    skillCoverage.value = coverageData.data
    skillsByOccupation.value = byOccupationData.data
    await loadSkillAnalytics()
    datasetType.value = overviewData.dataset_type
    isDemo.value = overviewData.is_demo
  } catch { error.value = '无法加载分析数据，请确认 FastAPI 已启动。' }
  finally { loading.value = false }
})
</script>

<template>
  <section class="page dashboard-page">
    <div class="hero-grid">
      <div class="hero-copy">
        <span class="eyebrow">RECRUITMENT INTELLIGENCE</span>
        <h1>从岗位原文到<br /><em>可验证的数据洞察</em></h1>
        <p>统一岗位采集、结构化抽取与可视化分析，让每一项统计都能回到数据库记录。</p>
        <RouterLink to="/jobs" class="primary-action">浏览岗位库 <span>→</span></RouterLink>
      </div>
      <div class="hero-visual" aria-hidden="true">
        <div class="orbit orbit-one"></div><div class="orbit orbit-two"></div>
        <div class="signal-card signal-main"><strong>{{ overview?.total_jobs ?? '—' }}</strong><span>结构化岗位</span></div>
        <div class="signal-card signal-mini">SQL</div><div class="signal-card signal-mini second">LLM</div>
      </div>
    </div>
    <DatasetNotice :dataset-type="datasetType" :is-demo="isDemo" />
    <div v-if="error" class="error-panel">{{ error }}</div>
    <div v-else-if="loading" class="loading-panel">正在查询 SQLite 分析结果…</div>
    <template v-else>
      <div class="metric-grid">
        <article><span>岗位总数</span><strong>{{ overview?.total_jobs }}</strong><small>当前可展示来源</small></article>
        <article><span>完整 JD</span><strong>{{ overview?.full_jd }}</strong><small>可进入结构化抽取</small></article>
        <article><span>F3 技能覆盖</span><strong>{{ skillCoverage?.normalized_jobs ?? overview?.extracted_jobs }}</strong><small>{{ skillCoverage?.full_jd ?? overview?.full_jd }} 条完整 JD，覆盖率 {{ skillCoverage?.coverage_percent ?? 0 }}%</small></article>
        <article><span>职业领域</span><strong>{{ overview?.occupation_count }}</strong><small>跨行业覆盖</small></article>
      </div>
      <div class="chart-grid">
        <article class="panel chart-panel chart-wide">
          <header><div><span class="panel-kicker">F3 PROFESSIONAL SKILLS</span><h2>专业技能需求排行</h2></div><label class="chart-filter">职业<select v-model="selectedOccupation" @change="loadSkillAnalytics"><option value="">全部职业</option><option v-for="item in occupations" :key="item.label" :value="item.label">{{ item.label }}</option></select></label></header>
          <EChart :option="skillOption" />
          <small class="chart-note">按不同岗位数计数；当前分母为 {{ skillSampleSize }} 条有效完整 JD。仅描述当前本地采集样本。</small>
        </article>
        <article class="panel chart-panel">
          <header><div><span class="panel-kicker">F3 SOFT SKILLS</span><h2>软技能需求排行</h2></div></header>
          <EChart :option="softSkillOption" />
        </article>
        <article class="panel chart-panel">
          <header><div><span class="panel-kicker">SKILL CATEGORIES</span><h2>技能类别分布</h2></div></header>
          <EChart :option="skillCategoryOption" />
        </article>
        <article class="panel chart-panel chart-wide">
          <header><div><span class="panel-kicker">OCCUPATION SKILL COMPARISON</span><h2>八类职业专业技能 Top 5</h2></div><small>图表对比各类首位技能，下方列出 Top 5；分母采用有效抽取岗位数</small></header>
          <EChart :option="occupationSkillOption" />
          <div class="occupation-skill-grid">
            <section v-for="group in skillsByOccupation" :key="group.occupation">
              <h3>{{ group.occupation }} <small>n={{ group.sample_size }}</small></h3>
              <ol><li v-for="skill in group.skills" :key="skill.label"><span>{{ skill.label }}</span><b>{{ skill.count }} 岗</b></li></ol>
            </section>
          </div>
        </article>
        <article class="panel chart-panel"><header><div><span class="panel-kicker">EDUCATION</span><h2>标准化学历分布</h2></div></header><EChart :option="educationOption" /><small class="chart-note">学历要求根据原始招聘文本确定性归类，原始要求仍予以保留；七类数量之和等于参与统计的岗位数。</small></article>
        <article class="panel chart-panel"><header><div><span class="panel-kicker">EXPERIENCE</span><h2>经验要求</h2></div></header><EChart :option="experienceOption" /><small class="chart-note">基于 238 条岗位的可用字段；完整 JD 优先采用 v2 抽取值。</small></article>
        <article class="panel chart-panel chart-wide">
          <header><div><span class="panel-kicker">OCCUPATIONS</span><h2>职业岗位对比</h2></div><small>数据库实时聚合</small></header>
          <EChart :option="occupationOption" />
        </article>
      </div>
    </template>
  </section>
</template>
