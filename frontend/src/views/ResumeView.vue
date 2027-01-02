<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { browserMode } from '../browserApi'
import { api, apiError } from '../api'
import type { AssessmentJob } from '../types'
import { insight, jobLink, type Criterion, type JobCard, type PersonalTarget, type TargetHint } from '../insight'
import { clearResume, resume as state } from '../resumeSession'
import { authState } from '../auth'
import Glyph from '../components/Glyph.vue'
import ResourceLinks from '../components/ResourceLinks.vue'
import ResumeEvidence from '../components/ResumeEvidence.vue'
import BatchTargets from '../components/BatchTargets.vue'
import TargetEditor from '../components/TargetEditor.vue'
import { simulateCoverage } from '../coverageModel.js'

const route = useRoute()
const router = useRouter()
const fileInput = ref<HTMLInputElement>()
const batch = ref<InstanceType<typeof BatchTargets>>()
const editor = ref<InstanceType<typeof TargetEditor>>()
const personal = computed(() => state.form.personal)
const mode = ref<'file' | 'text'>('file')
const raw = ref('')
const draft = ref('')
const dragging = ref(false)
const busy = ref('')
const error = ref('')
const jobs = ref<AssessmentJob[]>([])
const filter = ref('')
const sufficient = ref(false)
const selected = computed(() => state.result?.selected)
const categories = computed(() => [
  ...new Set(jobs.value.map((j) => j.category).filter((name): name is string => !!name)),
])
const options = computed(() =>
  jobs.value.filter((job) => !state.form.occupation || job.category === state.form.occupation),
)
const target = computed(() =>
  jobs.value.find((job) => job.id === state.form.jobId && job.source === state.form.source),
)
const ranking = computed(
  () =>
    state.result?.ranking.filter(
      ({ job, sparse }) =>
        (!sufficient.value || !sparse) &&
        [job.title, job.company, job.city, job.category].some((value) =>
          value?.toLowerCase().includes(filter.value.trim().toLowerCase()),
        ),
    ) ?? [],
)
const scenario = computed(() => selected.value && simulateCoverage(selected.value, state.priority))
const priorityNames = computed(() =>
  state.priority.map((key) => selected.value?.gaps.find((s) => s.key === key)?.name ?? key),
)
function resetPriority() {
  state.priority = []
  state.savedId = undefined
}
const status: Record<Criterion, string> = {
  met: '满足',
  below: '低于要求',
  open: '不限',
  review: '建议核实',
  unknown: '信息不足',
}
const sample = [
  '示例简历 · 数据与软件方向',
  '教育背景  计算机科学与技术 本科',
  '工作经验  2 年',
  '专业技能  Python、Excel、SQL、MySQL、Git、Linux',
  '项目经历  使用 Python 和 Pandas 清理订单明细，用 MySQL 完成销售数据分析，和测试人员进行团队协作。',
  '学习计划  计划学习 Docker 和 Redis。',
].join('\n')
let pending: AbortController | undefined
let disposed = false
const stepNames = ['导入简历', '核对信息', '匹配结果']
function go(stage: number) {
  state.stage = stage
  error.value = ''
  window.scrollTo({ top: 0 })
}
function openBatch() {
  if (busy.value) return
  error.value = ''
  if (draft.value.trim()) {
    add()
    if (error.value) return
  }
  if (!state.form.skills.length) {
    error.value = '请先确认至少一项简历技能。'
    return
  }
  if (state.form.years !== null && (state.form.years < 0 || state.form.years > 60)) {
    error.value = '请填写 0 到 60 之间的工作年限。'
    return
  }
  batch.value?.open()
}
function reviewBatchItem(target: PersonalTarget, hints: TargetHint[]) {
  editor.value?.open(target, hints)
}
function clear() {
  batch.value?.reset()
  pending?.abort()
  clearResume()
  sufficient.value = false
  mode.value = 'file'
  busy.value = raw.value = error.value = draft.value = filter.value = ''
  if (fileInput.value) fileInput.value.value = ''
  if (route.query.jobId) void router.replace('/resume')
  go(0)
}
async function parse(kind: string, file: Blob) {
  if (busy.value) return
  if (browserMode && !['pdf', 'docx', 'txt', 'md'].includes(kind)) {
    error.value = '浏览器版支持文字版 PDF、DOCX、TXT 和 MD。图片或扫描件请先转成文本。'
    return
  }
  if (!['pdf', 'docx', 'txt', 'md', 'jpg', 'jpeg', 'png', 'webp'].includes(kind)) {
    error.value = '请使用 PDF、DOCX、TXT、MD 或图片。旧版 DOC 可先另存为 DOCX。'
    return
  }
  if (file.size > 8 * 1024 * 1024) {
    error.value = '文件超过 8 MB，请选择更小的文件。'
    return
  }
  if (!file.size) {
    error.value = '没有可解析的内容。'
    return
  }
  const task = new AbortController()
  pending = task
  busy.value = '正在读取简历，如需文字识别可能需要几十秒…'
  error.value = ''
  try {
    const facts = await insight.parse(kind, file, task.signal)
    if (task.signal.aborted) return
    batch.value?.reset()
    state.facts = facts
    state.form = {
      skills: facts.skills.map((item) => item.name),
      years: facts.years,
      education: facts.education,
      graduate: facts.graduate ?? null,
      jobId: state.form.jobId,
      source: state.form.source,
      occupation: state.form.occupation,
      personal: state.form.personal,
    }
    state.result = state.savedId = undefined
    raw.value = draft.value = ''
    go(1)
  } catch (e) {
    if (!task.signal.aborted) error.value = apiError(e)
  } finally {
    if (pending === task) busy.value = ''
  }
}
function upload(files?: FileList | null) {
  dragging.value = false
  const file = files?.item(0)
  if (file && files?.length === 1) void parse(file.name.split('.').pop()?.toLowerCase() ?? '', file)
  else if (files?.length) error.value = '请一次选择一份简历。'
  if (fileInput.value) fileInput.value.value = ''
}
function parseText() {
  void parse('txt', new Blob([raw.value]))
}
function useSample() {
  mode.value = 'text'
  raw.value = sample
  void parse('txt', new Blob([sample]))
}
function add() {
  error.value = ''
  const fresh = draft.value
    .split(/[,，;；、\n]/)
    .map((s) => s.trim())
    .filter(Boolean)
  const known = new Map([...state.form.skills, ...fresh].map((x) => [x.normalize('NFKC').toLowerCase(), x]))
  if (known.size > 200 || fresh.some((s) => s.length > 160 || /@|https?:|[0-9]{7}/i.test(s))) {
    error.value = '请只填写技能名称，最多 200 项，每项不超过 160 字。'
    return
  }
  state.form.skills = [...known.values()]
  draft.value = ''
}
function selectTarget(job?: Pick<JobCard, 'id' | 'source'>) {
  state.hints = []
  state.form.personal = undefined
  if (route.query.jobId && (job?.id !== route.query.jobId || job.source !== route.query.source)) {
    void router.replace('/resume')
  }
  state.form.jobId = job?.id
  state.form.source = job?.source
}
function confirmTarget(job: PersonalTarget, hints: TargetHint[]) {
  selectTarget()
  state.form.occupation = undefined
  state.form.personal = job
  state.hints = hints
  state.result = state.savedId = undefined
  error.value = ''
}
function choose(event: Event) {
  selectTarget(options.value[Number((event.target as HTMLSelectElement).value)])
}
function sourceOf(name: string, key?: string) {
  const info = state.facts?.skills.find((s) => s.name === name || s.key === key)
  return info ? '第 ' + info.line + ' 行 · 提及 ' + info.mentions + ' 次' : '手动添加'
}
async function match(job?: Pick<JobCard, 'id' | 'source'>) {
  if (busy.value) return
  if (draft.value.trim()) {
    add()
    if (error.value) return
  }
  if (!state.form.skills.length) {
    error.value = '请至少保留一项技能。'
    return
  }
  if (state.form.years !== null && (state.form.years < 0 || state.form.years > 60)) {
    error.value = '请填写 0 到 60 之间的年数。'
    return
  }
  const task = new AbortController()
  pending = task
  busy.value = '正在逐岗比对…'
  error.value = ''
  try {
    const input = { ...state.form }
    if (job) {
      input.jobId = job.id
      input.source = job.source
    }
    const result = await insight.match(input, task.signal)
    if (task.signal.aborted) return
    if (!result.selected) {
      error.value = '该领域暂无带有技能证据的岗位。'
      return
    }
    if (job) selectTarget(job)
    else filter.value = ''
    if (input.personal && result.selected) {
      for (const skill of [...result.selected.matched, ...result.selected.gaps]) {
        const hint = state.hints.find((h) => h.name === skill.name)
        skill.quote = hint?.sourceRow
          ? '识别自岗位表第 ' + hint.sourceRow + ' 条，请对照原文件核实。'
          : (hint?.quote ?? '')
      }
    }
    state.result = result
    resetPriority()
    if (!job) sufficient.value = false
    state.stage = 2
    await nextTick()
    if (!job) window.scrollTo({ top: 0 })
    else document.getElementById('match-selection')?.scrollIntoView({ block: 'start' })
  } catch (e) {
    if (!task.signal.aborted) error.value = apiError(e)
  } finally {
    if (pending === task) busy.value = ''
  }
}
async function save() {
  if (!selected.value || busy.value) return
  busy.value = '正在保存评估…'
  error.value = ''
  try {
    if (!state.savedId) {
      const result = await insight.save(
        selected.value.job,
        state.form.skills,
        priorityNames.value,
        personal.value,
      )
      if (disposed) return
      state.savedId = result.id
    }
    await router.push({ name: 'plans', query: { assessmentId: state.savedId } })
  } catch (e) {
    error.value = apiError(e)
  } finally {
    busy.value = ''
  }
}
async function syncTarget() {
  if (!route.query.jobId) return
  const job = jobs.value.find(
    (j) => j.id === route.query.jobId && (!route.query.source || j.source === route.query.source),
  )
  if (!job) {
    error.value = '该岗位暂时没有可用于匹配的技能。可改选其他岗位。'
    return
  }
  if (state.stage === 2 && selected.value?.job.id === job.id && selected.value?.job.source === job.source) return
  state.form.occupation = undefined
  selectTarget(job)
  if (state.stage === 2) await match(job)
}
watch(
  () => [route.query.jobId, route.query.source],
  () => {
    if (route.name === 'resume') void syncTarget()
  },
)
onMounted(async () => {
  try {
    jobs.value = await api.assessmentJobs()
    if (!disposed) await syncTarget()
  } catch (e) {
    error.value = apiError(e)
  }
})
onBeforeUnmount(() => {
  disposed = true
  pending?.abort()
})
</script>

<template>
  <section class="page ji-page resume-page">
    <BatchTargets ref="batch" :profile="state.form" :status="status" @review="reviewBatchItem" />
    <TargetEditor ref="editor" :categories="categories" @confirm="confirmTarget" />
    <header class="ji-heading">
      <div>
        <h1>简历匹配</h1>
        <p>可对照岗位库、粘贴一条招聘要求，或在核对简历后批量导入 CSV 和 JSON 岗位表。</p>
      </div>
      <button
        v-if="state.facts || raw || busy"
        class="ji-btn"
        :disabled="busy === '正在保存评估…'"
        @click="clear"
      >
        <Glyph name="refresh" :size="15" />清除本次内容
      </button>
    </header>
    <div class="ji-card resume-steps">
      <button
        v-for="(label, idx) in stepNames"
        :key="label"
        :aria-current="idx === state.stage ? 'step' : undefined"
        :class="{ current: idx === state.stage, done: idx < state.stage }"
        :disabled="!!busy || idx >= state.stage"
        @click="go(idx)"
      >
        <b
          ><Glyph v-if="idx < state.stage" name="check" :size="15" /><template v-else>{{ idx + 1 }}</template></b
        >{{ label }}
      </button>
    </div>
    <p v-if="error" class="ji-error" role="alert">{{ error }}</p>
    <p v-if="busy" class="ji-hint" role="status"><i class="ji-spinner" /> {{ busy }}</p>
    <div v-if="state.stage === 0" class="resume-grid">
      <article class="ji-card upload-card">
        <div class="ji-row">
          <h2>导入简历</h2>
          <div class="ji-tabs">
            <button :class="{ active: mode === 'file' }" :disabled="!!busy" @click="mode = 'file'">
              上传文件
            </button>
            <button :class="{ active: mode === 'text' }" :disabled="!!busy" @click="mode = 'text'">
              粘贴文字
            </button>
          </div>
        </div>
        <div v-if="target" class="ji-hint">
          <Glyph name="target" />目标岗位 · {{ target.title }} {{ target.city }}
          <button class="ji-link" @click="selectTarget()">取消指定</button>
        </div>
        <template v-if="mode === 'file'">
          <input
            ref="fileInput"
            type="file"
            hidden
            :accept="browserMode ? '.pdf,.docx,.txt,.md' : '.pdf,.docx,.txt,.md,.png,.jpg,.jpeg,.webp'"
            @change="upload(fileInput?.files)"
          />
          <button
            :disabled="!!busy"
            class="drop-field"
            :class="{ dragging }"
            @click="fileInput?.click()"
            @dragover.prevent="dragging = true"
            @dragleave.prevent="dragging = false"
            @drop.prevent="upload($event.dataTransfer?.files)"
          >
            <span class="drop-symbol"><Glyph name="upload" :size="29" /></span>
            <strong>将简历拖到这里，或<span>选择文件</span></strong>
            <small v-if="browserMode">文字版 PDF、DOCX、TXT、MD · 仅在浏览器内解析</small><small v-else>PDF、DOCX、TXT、MD、PNG、JPG、WebP</small>
            <small>单份最多 8 MB · PDF 最多 8 页，{{ browserMode ? '不支持扫描件' : '其中扫描页不超过 4 页' }}</small>
          </button>
        </template>
        <div v-else class="paste-zone">
          <textarea
            class="ji-field"
            v-model="raw"
            maxlength="80000"
            rows="10"
            :disabled="!!busy"
            aria-label="简历文本"
            placeholder="粘贴教育背景、专业技能和项目经历即可。请先去掉姓名、电话和住址。"
          />
          <div class="ji-row">
            <small>{{ raw.length.toLocaleString() }} / 80,000 字</small>
            <button class="ji-btn primary" :disabled="!!busy || !raw.trim()" @click="parseText()">
              识别简历 <Glyph name="arrow" />
            </button>
          </div>
        </div>
        <div class="demo-entry">
          <span>还没准备好简历？</span>
          <button class="ji-link" :disabled="!!busy" @click="useSample">
            用示例简历体验 <Glyph name="arrow" :size="15" />
          </button>
        </div>
        <button v-if="state.facts" class="ji-link" @click="go(1)">继续核对上一份简历</button>
      </article>
      <aside class="ji-card resume-note">
        <span class="ji-icon"><Glyph name="protect" :size="23" /></span>
        <h2>你能控制留下哪些信息</h2>
        <p>文件交给当前部署的 JobInsight 服务，在内存中解析。原文件和全文不入库，也不发送给大模型。</p>
        <ul>
          <li><b>可核对</b>每项技能标出首次出现的行号，支持删除、补录。{{ browserMode ? '图片和扫描件请先转成文本。' : '图片和扫描页依赖服务器的 Windows OCR。' }}</li>
          <li><b>可追溯</b>只匹配有技能证据的岗位。当前可比较 {{ jobs.length || '—' }} 个岗位。</li>
          <li><b>可清除</b>可随时清除本次分析。登录后主动保存的评估会单独保留。</li>
        </ul>
      </aside>
    </div>
    <div v-if="state.stage === 1 && state.facts" class="resume-grid">
      <article class="ji-card">
        <div class="ji-row">
          <h2>核对识别结果</h2>
          <span class="ji-pill"
            >{{ state.facts.format }} · {{ state.facts.pages }} 页 · {{ state.facts.characters }} 字</span
          >
        </div>
        <p v-if="state.facts.ocrPages" class="ji-note">
          其中 {{ state.facts.ocrPages }} 页使用了 Windows OCR，请仔细核对英文缩写和数字。
        </p>
        <p v-if="state.facts.truncated" class="ji-note">检测到超过 200 个技能，先展示前 200 项。</p>
        <h3>简历技能 · {{ state.form.skills.length }}</h3>
        <p>提及技能不代表熟练。请移除与你的实际经历不符的项目。</p>
        <div class="skill-review">
          <button
            v-for="(skill, index) in state.form.skills"
            :key="skill"
            :aria-label="'移除 ' + skill"
            :title="sourceOf(skill)"
            :disabled="!!busy"
            @click="state.form.skills.splice(index, 1)"
          >
            <span
              >{{ skill }}<small>{{ sourceOf(skill) }}</small></span
            ><Glyph name="close" :size="14" />
          </button>
          <p v-if="!state.form.skills.length" class="ji-note">
            未找到可用技能，可以手动添加，也可以补充具体项目经历后再识别。
          </p>
        </div>
        <form class="ji-inline" @submit.prevent="add">
          <input
            class="ji-field"
            aria-label="手动补充技能"
            placeholder="补充技能，用逗号分开"
            v-model="draft"
            :disabled="!!busy"
          />
          <button class="ji-btn" :disabled="!!busy || !draft.trim()">
            <Glyph name="plus" :size="15" /> 添加
          </button>
        </form>
        <p v-if="state.facts.excluded.length" class="ji-hint">
          以下技能出现在否定或计划学习的语境中，暂未计入。{{ state.facts.excluded.join('、') }}
        </p>
        <h3>学历与经验</h3>
        <div class="resume-fields">
          <label
            >最高学历<select class="ji-field" v-model="state.form.education" :disabled="!!busy">
              <option :value="null">未填写</option>
              <option v-for="s in ['高中', '中专', '大专', '本科', '硕士', '博士']" :key="s">{{ s }}</option>
            </select></label
          >
          <label
            >工作年限<input
              class="ji-field"
              :value="state.form.years ?? ''"
              type="number"
              min="0"
              max="60"
              step="0.5"
              placeholder="未填写"
              :disabled="!!busy"
              @input="
                state.form.years =
                  ($event.target as HTMLInputElement).value === ''
                    ? null
                    : Number(($event.target as HTMLInputElement).value)
              "
          /></label>
          <label
            >在校或应届<select class="ji-field" v-model="state.form.graduate" :disabled="!!busy">
              <option :value="null">未填写</option>
              <option :value="true">是</option>
              <option :value="false">否</option>
            </select></label
          >
        </div>
        <p>选填，仅与岗位条件对照，不影响技能得分。</p>
      </article>
      <aside class="ji-card resume-note">
        <h2>选择目标岗位</h2>
        <button type="button" class="ji-btn wide batch-trigger" :disabled="!!busy" @click="openBatch">
          <Glyph name="stack" :size="16" />批量对比岗位表
        </button>
        <div v-if="personal" class="target-summary">
          <div class="ji-row">
            <span class="ji-pill">自定义岗位</span
            ><button class="ji-link" :disabled="!!busy" @click="selectTarget()">改用岗位库</button>
          </div>
          <h3>{{ personal.title }}</h3>
          <p>{{ personal.education }} · {{ personal.experience }}</p>
          <p>{{ personal.skills.map((s) => s.name).join('、') }}</p>
          <button class="ji-link" :disabled="!!busy" @click="editor?.open(personal, state.hints)">
            修改岗位要求
          </button>
        </div>
        <template v-else>
          <button
            class="ji-btn wide personal-trigger"
            :disabled="!!busy"
            @click="editor?.open(undefined, [], state.form.occupation)"
          >
            <Glyph name="plus" :size="16" />粘贴自己的岗位描述
          </button>
          <label
            >职业方向<select
              v-model="state.form.occupation"
              class="ji-field"
              :disabled="!!busy"
              @change="selectTarget()"
            >
              <option :value="undefined">全部方向</option>
              <option v-for="cat in categories" :key="String(cat)" :value="cat">{{ cat }}</option>
            </select></label
          >
          <label
            >指定岗位<select
              class="ji-field"
              :disabled="!!busy"
              :value="target ? options.indexOf(target) : -1"
              @change="choose"
            >
              <option :value="-1">按技能覆盖率推荐</option>
              <option v-for="(job, n) in options" :key="job.source + job.id" :value="n">
                {{ job.title }} · {{ job.company || job.city }}
              </option>
            </select></label
          >
        </template>
        <div class="match-rule">
          <strong>覆盖率怎么算？</strong>
          <p>专业技能每项 2 分，通用能力每项 1 分。匹配分值除以岗位全部技能分值，得到覆盖率。</p>
        </div>
        <button
          class="ji-btn primary wide"
          :disabled="!!busy || (!state.form.skills.length && !draft.trim()) || (!personal && !options.length)"
          @click="match()"
        >
          {{ personal ? '匹配自定义岗位' : target ? '匹配指定岗位' : '匹配 ' + options.length + ' 个岗位' }}
          <Glyph name="arrow" />
        </button>
        <p v-if="!personal && !options.length">当前范围暂无带技能依据的岗位，请更换方向。</p>
      </aside>
    </div>
    <div v-if="state.stage === 2 && state.result && selected" class="resume-result">
      <aside v-if="personal" class="ji-card personal-overview">
        <div class="ji-row">
          <h2>自定义岗位</h2>
          <span class="ji-pill">仅本次使用</span>
        </div>
        <h3>{{ personal.title }}</h3>
        <p>{{ personal.skills.length }} 项已核对要求 · {{ personal.category || '未选参考方向' }}</p>
        <div class="ji-chips">
          <span v-for="item in personal.skills" :key="item.name" class="ji-pill">{{ item.name }}</span>
        </div>
        <p>自定义岗位不参与岗位库排名。可在核对页继续修改条件或更换目标。</p>
        <button class="ji-btn wide" @click="go(1)">修改匹配条件</button>
      </aside>
      <aside v-else class="ji-card match-list">
        <h2>
          岗位对比 <small>· {{ state.result.assessable }}</small>
        </h2>
        <p>
          {{ state.result.total }} 个岗位中，{{ state.result.withMatch }} 个有技能交集。仅列出有技能证据的岗位。
        </p>
        <input
          class="ji-field"
          type="search"
          placeholder="筛选岗位、公司或城市"
          aria-label="筛选匹配结果"
          v-model="filter"
        />
        <label v-if="state.result.ranking.some((r) => r.sparse)" class="sample-filter"
          ><input type="checkbox" v-model="sufficient" />至少有 3 项技能证据
          <small>显示 {{ ranking.length }} 个</small></label
        >
        <div class="ranked">
          <button
            v-for="row in ranking"
            :key="row.job.source + row.job.id"
            :disabled="!!busy"
            @click="match(row.job)"
            :class="{ chosen: row.job.id === selected.job.id && row.job.source === selected.job.source }"
          >
            <span
              ><b>{{ row.job.title }}</b
              ><small
                >{{ row.job.city }} · 匹配 {{ row.matched }}/{{ row.total }} 项{{
                  row.sparse ? ' · 证据少' : ''
                }}</small
              ></span
            >
            <strong>{{ row.score }}%</strong>
          </button>
          <p v-if="!ranking.length">没有符合条件的岗位。</p>
        </div>
      </aside>
      <div id="match-selection" class="ji-stack">
        <article class="ji-card">
          <div class="ji-row">
            <span v-if="personal" class="ji-pill">按本人确认的要求计算</span>
            <span v-else class="ji-pill">技能覆盖率排名 {{ selected.rank }} / {{ state.result.assessable }}</span>
            <RouterLink v-if="!personal" :to="jobLink(selected.job)" class="ji-link"
              >岗位详情 <Glyph name="arrow" :size="16"
            /></RouterLink>
          </div>
          <div class="result-summary">
            <div class="score-ring" :style="{ '--score': selected.score + '%' }">
              <div>
                <strong>{{ selected.score }}<small>%</small></strong
                ><small>技能覆盖率</small>
              </div>
            </div>
            <div>
              <h2>{{ selected.job.title }}</h2>
              <p v-if="!personal">
                {{
                  [selected.job.company, selected.job.city, selected.job.salary || '薪资未标注']
                    .filter(Boolean)
                    .join(' · ')
                }}
              </p>
              <strong>匹配 {{ selected.matched.length }} 项，未体现 {{ selected.gaps.length }} 项</strong>
              <p>
                专业技能 2 分，通用能力 1 分。获得 {{ selected.earned }} /
                {{ selected.possible }} 分，仅衡量简历覆盖度。
              </p>
            </div>
          </div>
          <p v-if="selected.sparse" class="ji-note">
            该岗位可核对的技能少于 3 项，分数容易偏高或偏低，请结合岗位职责判断。
          </p>
          <div class="result-checks">
            <div>
              <span>学历 · {{ selected.job.education }}</span
              ><b :class="selected.checks.education">{{ status[selected.checks.education] }}</b>
            </div>
            <div>
              <span>经验 · {{ selected.job.experience.label }}</span
              ><b :class="selected.checks.experience">{{ status[selected.checks.experience] }}</b>
            </div>
          </div>
          <p v-if="selected.checks.education === 'review'">
            学历标注不一致。列表为 {{ selected.listedEducation }}，正文为 {{ selected.jdEducation }}。
          </p>
          <p v-if="selected.job.experience.conflict">列表要求与正文提取的最低年限不一致，建议向招聘方核实。</p>
          <div
            class="requirement-group"
            v-for="group in [
              { name: '已匹配', items: selected.matched, ok: true },
              { name: '简历未体现', items: selected.gaps, ok: false },
            ]"
            :key="group.name"
          >
            <h3>
              {{ group.name }} <small>· {{ group.items.length }}</small>
            </h3>
            <div class="ji-chips">
              <span v-for="s in group.items" :key="s.key" :class="group.ok ? 'ji-pill' : 'ji-pill warm'">
                {{ s.name }} · {{ s.weight }} 分
              </span>
              <p v-if="!group.items.length">
                {{
                  group.ok
                    ? '未发现直接交集，可以核对技能别名或尝试其他岗位。'
                    : '已覆盖本岗位全部可核对技能，可继续完善项目成果。'
                }}
              </p>
            </div>
          </div>
          <details class="ji-details">
            <summary>
              {{
                state.hints.some((h) => h.sourceRow)
                  ? '查看岗位表来源与简历行号'
                  : '查看每项技能的岗位原文与简历行号'
              }}
            </summary>
            <div v-for="s in [...selected.matched, ...selected.gaps]" :key="s.key" class="quote-block">
              <strong>{{ s.name }}</strong>
              <small>{{
                selected.matched.some((t) => t.key === s.key) ? sourceOf(s.name, s.key) : '简历未体现'
              }}</small>
              <p>{{ s.quote || (personal ? '本人补充的岗位要求。' : '来自岗位结构化字段，暂无逐字引文。') }}</p>
            </div>
          </details>
          <section v-if="selected.gaps.length && scenario" class="skill-simulator">
            <div class="ji-row">
              <h3>模拟补齐技能</h3>
              <button v-if="state.priority.length" class="ji-link" :disabled="!!busy" @click="resetPriority()">
                重置模拟
              </button>
            </div>
            <p>按想学的顺序勾选，最多六项。保存评估时会记下学习顺序，原始得分保持不变。</p>
            <div class="ji-chips">
              <label v-for="s in selected.gaps" :key="s.key" :class="{ picked: state.priority.includes(s.key) }">
                <input
                  type="checkbox"
                  v-model="state.priority"
                  :value="s.key"
                  :aria-label="'优先学习 ' + s.name"
                  :disabled="!!busy || (state.priority.length >= 6 && !state.priority.includes(s.key))"
                  @change="state.savedId = undefined"
                />
                {{ s.name }} <small>+{{ s.weight }} 分</small>
              </label>
            </div>
            <div class="sim-readout" aria-live="polite">
              <div class="ji-row">
                <span>当前 {{ selected.score }}%</span><strong>模拟 {{ scenario.projected }}%</strong>
              </div>
              <div class="sim-bar" aria-hidden="true">
                <i :style="{ width: selected.score + '%' }"></i
                ><b :style="{ width: scenario.projected - selected.score + '%' }"></b>
              </div>
              <template v-if="state.priority.length">
                <p>优先顺序　{{ priorityNames.join(' → ') }}</p>
                <p v-if="scenario.total">
                  同方向 {{ scenario.total }} 个可评估岗位里，{{ scenario.improved }} 个岗位的覆盖率会提高，新增
                  {{ scenario.complete }} 个技能全部覆盖的岗位。
                </p>
              </template>
            </div>
          </section>
          <div class="save-band">
            <div>
              <h3>把评估转成学习计划</h3>
              <p>
                {{
                  personal
                    ? '仅保存已核对的技能、岗位名称、方向和评估。支持本地计划。'
                    : '只保存本次技能和岗位评估，保留原有档案。'
                }}
              </p>
            </div>
            <button v-if="authState.user" class="ji-btn primary" :disabled="!!busy" @click="save">
              {{ state.savedId ? '继续制定计划' : '保存评估并制定计划' }} <Glyph name="arrow" />
            </button>
            <RouterLink v-else class="ji-btn primary" :to="{ name: 'login', query: { redirect: '/resume' } }"
              >登录后保存评估 <Glyph name="arrow"
            /></RouterLink>
          </div>
        </article>
        <article class="ji-card">
          <h2>下一步怎么准备</h2>
          <ResumeEvidence :matched="selected.matched" :facts="state.facts" />
          <p v-if="selected.gaps.length">
            如果已经用过以下技能，可以补充对应经历后重新匹配。尚未掌握的技能可从这些资料开始练习。
          </p>
          <details
            class="ji-details"
            v-for="(s, i) in selected.gaps"
            :key="s.key"
            :open="state.priority.length ? state.priority[0] === s.key : i === 0"
          >
            <summary>
              {{ s.name }} <small> · {{ s.type === 'professional' ? '专业技能' : '通用能力' }}</small>
            </summary>
            <p>
              若补上这一项，当前岗位的技能覆盖率将从 {{ selected.score }}% 变为 {{ s.projected }}%。<template
                v-if="s.peerTotal"
                >同方向 {{ s.peerTotal }} 个可评估岗位中，{{ s.peers }} 个要求这项技能。</template
              >
            </p>
            <ResourceLinks :items="s.resources" />
          </details>
          <div class="ji-chips">
            <RouterLink
              v-if="!personal"
              class="ji-btn primary"
              :to="{ name: 'career-advice', query: { from: 'resume' } }"
              >用本次技能查看就业建议 <Glyph name="arrow" :size="15"
            /></RouterLink>
            <button class="ji-btn" @click="go(1)" :disabled="!!busy">
              <Glyph name="back" :size="15" />返回核对
            </button>
          </div>
        </article>
      </div>
    </div>
  </section>
</template>

<style scoped src="./resume.css"></style>
