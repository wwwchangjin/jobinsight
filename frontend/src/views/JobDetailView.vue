<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { api } from '../api'
import DatasetNotice from '../components/DatasetNotice.vue'
import type { JobDetail } from '../types'

const route = useRoute()
const job = ref<JobDetail | null>(null)
const error = ref('')
onMounted(async () => {
  try { job.value = await api.job(String(route.params.jobId)) }
  catch { error.value = '未找到该岗位，或其来源不允许展示。' }
})
</script>

<template>
  <section class="page detail-page">
    <RouterLink to="/jobs" class="back-link">← 返回岗位库</RouterLink>
    <div v-if="error" class="error-panel">{{ error }}</div>
    <div v-else-if="!job" class="loading-panel">正在加载岗位详情…</div>
    <template v-else>
      <DatasetNotice :dataset-type="job.dataset_type" :is-demo="job.dataset_type === 'synthetic_demo'" />
      <div class="detail-hero">
        <div><span class="eyebrow">{{ job.occupation_category || '未分类岗位' }}</span><h1>{{ job.job_title }}</h1><p>{{ job.company_name }} · {{ job.city }}</p></div>
        <div class="salary-block"><strong>{{ job.salary_raw || '薪资未标注' }}</strong><span>{{ job.detail_status === 'full_jd' ? '完整 JD' : '列表信息' }}</span></div>
      </div>
      <div class="detail-grid">
        <article class="panel detail-content"><span class="panel-kicker">JOB DESCRIPTION</span><h2>岗位说明</h2><p class="jd-text">{{ job.job_description || '暂无完整岗位描述。列表信息不代表岗位没有技能要求。' }}</p><small v-if="job.description_source">展示文本来源：F1 清洗结果</small></article>
        <aside>
          <article class="panel fact-card">
            <span class="panel-kicker">STRUCTURED FACTS</span><h2>结构化信息</h2>
            <dl>
              <div><dt>标准学历</dt><dd>{{ job.education_normalized || '未标注' }}</dd></div>
              <div><dt>原始学历要求</dt><dd>{{ job.extracted_education || job.education || '未明确' }}</dd></div>
              <div><dt>经验</dt><dd>{{ job.experience_years_min !== null ? `${job.experience_years_min} 年以上` : job.experience || '未明确' }}</dd></div>
              <div><dt>行业</dt><dd>{{ job.industry || '未标注' }}</dd></div>
              <div><dt>抽取模型</dt><dd>{{ job.model_response || '未抽取' }}</dd></div>
            </dl>
          </article>
          <article v-if="job.detail_status === 'full_jd'" class="panel skill-card">
            <h3>F3 标准化专业技能</h3><div class="tag-row"><span v-for="skill in job.normalized_professional_skills" :key="skill">{{ skill }}</span><em v-if="job.normalized_professional_skills.length === 0">未发现通过规则校验的技能</em></div>
            <h3>F3 标准化软技能</h3><div class="tag-row"><span v-for="skill in job.normalized_soft_skills" :key="skill">{{ skill }}</span><em v-if="job.normalized_soft_skills.length === 0">未发现通过规则校验的软技能</em></div>
            <h3>待人工复核</h3><div class="tag-row review-tags"><span v-for="skill in job.review_skills" :key="`${skill.original_skill}-${skill.reason}`">{{ skill.normalized_skill }}（待复核）</span><em v-if="job.review_skills.length === 0">无</em></div>
            <details><summary>查看 DeepSeek v2 原始抽取技能</summary><h3>原始专业技能</h3><div class="tag-row"><span v-for="skill in job.original_professional_skills" :key="skill">{{ skill }}</span></div><h3>原始软技能</h3><div class="tag-row"><span v-for="skill in job.original_soft_skills" :key="skill">{{ skill }}</span></div></details>
            <h3>证书资格</h3><div class="tag-row"><span v-for="item in job.certificates" :key="item">{{ item }}</span><em v-if="job.certificates.length === 0">未明确</em></div>
          </article>
          <article v-else class="panel skill-card"><h3>结构化技能</h3><p>暂无完整岗位描述，因此未执行技能抽取；空结果不表示岗位不要求技能。</p></article>
        </aside>
      </div>
    </template>
  </section>
</template>
