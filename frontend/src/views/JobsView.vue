<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'
import { api } from '../api'
import DatasetNotice from '../components/DatasetNotice.vue'
import type { DistributionItem, JobSummary } from '../types'

const jobs = ref<JobSummary[]>([])
const total = ref(0)
const search = ref('')
const occupation = ref('')
const occupations = ref<DistributionItem[]>([])
const datasetType = ref('loading')
const isDemo = ref(false)
const loading = ref(false)
const error = ref('')
const pageSize = 50
const offset = ref(0)

const load = async () => {
  loading.value = true
  error.value = ''
  try {
    const result = await api.jobs({ search: search.value || undefined, occupation: occupation.value || undefined, limit: pageSize, offset: offset.value })
    jobs.value = result.items
    total.value = result.total
    datasetType.value = result.dataset_type
    isDemo.value = result.is_demo
  } catch { error.value = '岗位数据加载失败，请检查 API 服务。' }
  finally { loading.value = false }
}
onMounted(async () => {
  await load()
  try { occupations.value = (await api.occupations()).data } catch { occupations.value = [] }
})
const submitSearch = async () => { offset.value = 0; await load() }
const previousPage = async () => { offset.value = Math.max(0, offset.value - pageSize); await load() }
const nextPage = async () => { if (offset.value + pageSize < total.value) { offset.value += pageSize; await load() } }
</script>

<template>
  <section class="page jobs-page">
    <div class="page-heading">
      <div><span class="eyebrow">SEARCH THE DATASET</span><h1>岗位库</h1><p>搜索标题、公司或职业类别，进入详情查看结构化抽取结果。</p></div>
      <div class="result-count"><strong>{{ total }}</strong><span>条可展示岗位</span></div>
    </div>
    <DatasetNotice :dataset-type="datasetType" :is-demo="isDemo" />
    <form class="search-bar" @submit.prevent="submitSearch">
      <label><span>关键词</span><input v-model="search" type="search" placeholder="例如：会计、设计、Excel" /></label>
      <label><span>职业领域</span><select v-model="occupation"><option value="">全部领域</option><option v-for="item in occupations" :key="item.label" :value="item.label">{{ item.label }}</option></select></label>
      <button type="submit">查询岗位</button>
    </form>
    <div v-if="error" class="error-panel">{{ error }}</div>
    <div v-else-if="loading" class="loading-panel">正在查询岗位…</div>
    <div v-else class="job-list">
      <RouterLink v-for="job in jobs" :key="job.job_id" :to="`/jobs/${job.job_id}`" class="job-row">
        <div class="job-main">
          <div class="job-title-line"><h2>{{ job.job_title || '未命名岗位' }}</h2><span>{{ job.occupation_category || '未分类' }}</span></div>
          <p>{{ job.company_name || '公司未标注' }} · {{ job.city || '城市未标注' }}</p>
          <div class="tag-row">
            <span v-if="job.education">{{ job.education }}</span>
            <span v-if="job.experience_years_min !== null">{{ job.experience_years_min }} 年以上</span><span v-else-if="job.experience">{{ job.experience }}</span>
            <span v-for="skill in job.professional_skills.slice(0, 3)" :key="skill">{{ skill }}</span>
          </div>
        </div>
        <div class="job-side"><strong>{{ job.salary_raw || '薪资未标注' }}</strong><small>{{ job.detail_status === 'full_jd' ? '完整 JD' : '列表信息' }}</small><b>查看详情 →</b></div>
      </RouterLink>
      <div v-if="jobs.length === 0" class="empty-state">没有符合条件的岗位。</div>
    </div>
    <div v-if="total > pageSize" class="pagination-bar">
      <button :disabled="offset === 0 || loading" @click="previousPage">上一页</button>
      <span>第 {{ Math.floor(offset / pageSize) + 1 }} / {{ Math.ceil(total / pageSize) }} 页</span>
      <button :disabled="offset + pageSize >= total || loading" @click="nextPage">下一页</button>
    </div>
  </section>
</template>
