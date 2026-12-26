<script setup lang="ts">
import RemoveRecord from '../components/RemoveRecord.vue'
import { resume } from '../resumeSession'
import { computed, onMounted, ref, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, apiError } from '../api'
import type { Assessment, AssessmentJob } from '../types'
import { parseProfileSkills, assessmentSummary } from '../assessmentModel.js'

const route = useRoute()
const router = useRouter()
const jobs = ref<AssessmentJob[]>([])
const target = ref<AssessmentJob>()
const skills = ref('')
const saved = ref('')
const result = ref<Assessment>()
const history = ref<Assessment[]>([])
const total = ref(0)
const offset = ref(0)
const error = ref('')
const notice = ref('')
const busy = ref(true)
const dirty = computed(() => skills.value !== saved.value)

async function run(action: () => Promise<void>) {
  error.value = notice.value = ''
  busy.value = true
  try {
    await action()
  } catch (e) {
    error.value = apiError(e)
  } finally {
    busy.value = false
  }
}

async function page(start: number) {
  const data = await api.history(start)
  history.value = data.items
  total.value = data.total
  offset.value = start
}

onMounted(() =>
  run(async () => {
    const [profile, available] = await Promise.all([api.profile(), api.assessmentJobs(), page(0)])
    skills.value = saved.value = profile.skills.join('，')
    jobs.value = available
    target.value = route.query.jobId
      ? available.find(
          (job) => job.id === route.query.jobId && (!route.query.source || job.source === route.query.source),
        )
      : available[0]
    if (route.query.jobId && !target.value) notice.value = '该岗位暂无可评估技能，请另选岗位。'
  }),
)

function choose() {
  result.value = undefined
  void router.replace({ query: { jobId: target.value?.id, source: target.value?.source } })
}

async function save() {
  const updated = await api.saveProfile(parseProfileSkills(skills.value))
  skills.value = saved.value = updated.skills.join('，')
  notice.value = '技能档案已保存。'
}

async function assess() {
  if (!target.value) return
  result.value = await api.assess(target.value.id, target.value.source)
  await page(0)
}

function onRemoved(id: string) {
  if (resume.savedId === id) resume.savedId = undefined
  if (result.value?.id === id) result.value = undefined
  void run(async () => {
    const lastOnPage = history.value.length === 1 && history.value[0]?.id === id
    await page(lastOnPage ? Math.max(0, offset.value - 20) : offset.value)
    notice.value = '已删除评估及关联记录。'
  })
}

async function open(id: string) {
  result.value = await api.assessment(id)
  await nextTick()
  document.getElementById('report')?.scrollIntoView({ behavior: 'smooth' })
}
</script>

<template>
  <section class="page workspace">
    <div class="page-heading">
      <div>
        <span class="eyebrow">SKILL ASSESSMENT</span>
        <h1>技能评估</h1>
        <p>选择一个有技能依据的岗位，与已保存的个人技能逐项比对。</p>
      </div>
    </div>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <div class="workspace-grid">
      <article class="panel block">
        <h2>我的技能</h2>
        <label
          >用逗号、分号或换行分隔
          <textarea
            v-model="skills"
            :disabled="busy"
            rows="4"
            placeholder="Python，SQL，Excel"
            maxlength="20000"
          ></textarea>
        </label>
        <button class="primary-action" :disabled="busy || !dirty" @click="run(save)">保存技能</button>
        <RouterLink to="/profile" class="text-link">完善档案</RouterLink>
        <RouterLink to="/resume" class="text-link">从简历匹配岗位</RouterLink>
      </article>
      <article class="panel block">
        <h2>目标岗位</h2>
        <label
          >可评估岗位（{{ jobs.length }}）
          <select v-model="target" :disabled="busy" @change="choose">
            <option :value="undefined" disabled>请选择岗位</option>
            <option v-for="job in jobs" :key="job.source + job.id" :value="job">
              {{ job.title }} · {{ job.company || job.city }}
            </option>
          </select>
        </label>
        <template v-if="target">
          <div class="tag-row">
            <span v-for="s in target.skills" :key="s.canonicalKey">{{ s.name }}</span>
          </div>
          <button class="primary-action" :disabled="busy || dirty || !saved" @click="run(assess)">
            评估已保存技能
          </button>
          <RouterLink
            class="text-link"
            :to="{ name: 'job-detail', params: { jobId: target.id }, query: { source: target.source } }"
            >查看岗位</RouterLink
          >
          <p v-if="dirty || !saved">请先保存至少一项技能。</p>
        </template>
        <p v-else-if="!busy && !jobs.length">当前岗位库暂无具备技能依据的岗位。</p>
      </article>
    </div>
    <div id="report" style="scroll-margin-top: 90px">
      <article v-if="result" class="panel block">
        <span class="eyebrow">{{ new Date(result.createdAt).toLocaleString() }}</span>
        <h2>
          {{ result.targetJob.title
          }}<template v-if="result.targetJob.source === 'personal_target'"> · 自定义岗位</template
          ><template v-else-if="result.targetJob.company"> · {{ result.targetJob.company }}</template>
        </h2>
        <p v-if="result.inputSource === 'resume'">简历匹配 · 技能覆盖率 {{ result.coverage }}%</p>
        <p v-if="result.prioritySkills?.length">优先练习　{{ result.prioritySkills.join(' → ') }}</p>
        <p>评估时的技能：{{ result.inputSkills.join('、') }}</p>
        <h3>已匹配（{{ result.matchedSkills.length }}）</h3>
        <div class="tag-row">
          <span v-for="s in result.matchedSkills" :key="s">{{ s }}</span>
        </div>
        <h3>未匹配（{{ result.missingSkills.length }}）</h3>
        <div class="tag-row review-tags">
          <span v-for="s in result.missingSkills" :key="s">{{ s }}</span>
        </div>
        <p>{{ result.explanation }}</p>
        <RouterLink class="primary-action" :to="{ name: 'plans', query: { assessmentId: result.id } }"
          >制定学习计划 →</RouterLink
        >
        <RemoveRecord
          :key="result.id"
          scope="assessment"
          :record-id="result.id"
          :title="result.targetJob.title"
          :disabled="busy"
          @removed="onRemoved"
        />
      </article>
    </div>
    <article class="panel block">
      <h2>历史评估</h2>
      <p v-if="!total">{{ busy ? '读取中…' : '完成首次评估后，可在这里回看结果。' }}</p>
      <button
        class="history-line"
        v-for="item in history"
        :key="item.id"
        :disabled="busy"
        @click="run(() => open(item.id))"
      >
        {{ item.targetJob.title }} · {{ assessmentSummary(item) }} ·
        {{ new Date(item.createdAt).toLocaleString() }}
      </button>
      <div v-if="total > 20" class="pagination-bar">
        <button :disabled="busy || !offset" @click="run(() => page(offset - 20))">上一页</button>
        <button :disabled="busy || offset + 20 >= total" @click="run(() => page(offset + 20))">下一页</button>
      </div>
    </article>
  </section>
</template>
